"""日本語入力まわりの部品。変換中の文字・日本語と英語の切り替え・クリップボードを扱う。

3つの役割は、それぞれ差し替えられるバックエンドの形にしてある。
- PreeditSource：変換中の文字（SDL のイベントを見張って取る）
- ImeSwitcher：日本語/英語の状態（今は fcitx5-remote を使う）
- Clipboard：クリップボード（今は SDL を使う）

使えないときは、何もしない部品（NullPreedit・NullSwitcher）や、アプリの中だけで覚える部品（MemoryClipboard）に落ちる。
pyxel は関数の中でだけ import する。モジュールを import しただけでは pyxel も SDL も読まない。
標準ライブラリだけを使う。
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

# ---- 定数 ----

SDL_INIT_VIDEO: int = 0x20  # SDL の映像の初期化のフラグ
SDL_TEXTEDITING: int = 0x302  # 変換中の文字のイベント（従来の形）
SDL_TEXTEDITING_EXT: int = 0x305  # 変換中の文字のイベント（長い文字列に対応した形）
STATE_POLL_SEC: float = 1.0  # 日本語/英語の状態を聞き直す間隔（秒）
REMOTE_TIMEOUT_SEC: float = 0.5  # fcitx5-remote の応答を待つ上限（秒）


# ---- 約束（バックエンドが守る形） ----


class PreeditSource(Protocol):
    """変換中の文字を渡す部品の約束。"""

    name: str

    def preedit(self) -> str:
        """変換中の文字を返す。無ければ空文字。"""
        ...

    def preedit_cursor(self) -> int:
        """変換中の文字の中のカーソル位置（文字数）を返す。"""
        ...

    def set_cursor_rect(self, x: int, y: int, w: int, h: int) -> None:
        """Pyxel の画面座標で、候補窓の位置を伝える。"""
        ...

    def close(self) -> None:
        """後片付けをする。"""
        ...


class ImeSwitcher(Protocol):
    """日本語/英語の切り替えの約束。"""

    name: str
    can_toggle: bool

    def state(self, now: float) -> str:
        """今の状態を返す。"あ"・"A"・"?"のどれか。一定間隔で聞き直す。"""
        ...

    def refresh(self) -> str:
        """今の状態を今すぐ聞き直して返す。"""
        ...

    def toggle(self) -> bool:
        """日本語/英語を切り替える。成功したら True。"""
        ...


class Clipboard(Protocol):
    """クリップボードの約束。"""

    name: str

    def get_text(self) -> str:
        """クリップボードの文字を返す。"""
        ...

    def set_text(self, text: str) -> bool:
        """クリップボードに文字を入れる。成功したら True。"""
        ...


# ---- ctypes の構造体（SDL の形と合わせる） ----


class _TextEditing(ctypes.Structure):
    """SDL_TextEditingEvent（従来の形。文字は 32 バイトの固定長）。"""

    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("text", ctypes.c_char * 32),
        ("start", ctypes.c_int32),
        ("length", ctypes.c_int32),
    ]


class _TextEditingExt(ctypes.Structure):
    """SDL_TextEditingExtEvent（長い文字列の形。文字はポインタで渡される）。"""

    _fields_ = [
        ("type", ctypes.c_uint32),
        ("timestamp", ctypes.c_uint32),
        ("windowID", ctypes.c_uint32),
        ("text", ctypes.c_char_p),
        ("start", ctypes.c_int32),
        ("length", ctypes.c_int32),
    ]


class _Rect(ctypes.Structure):
    """SDL_Rect（矩形）。"""

    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("w", ctypes.c_int),
        ("h", ctypes.c_int),
    ]


_EventFilter = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


# ---- SDL の読み込み ----


def setup_env() -> None:
    """pyxel.init の前に呼ぶ。SDL の拡張された変換文字の機能を有効にする。"""
    os.environ.setdefault("SDL_IME_SUPPORT_EXTENDED_TEXT", "1")


def _pyxel_dir() -> str | None:
    """pyxel のフォルダを返す。pyxel が import できなければ None。"""
    try:
        import pyxel
    except Exception:
        return None
    return os.path.dirname(pyxel.__file__)


def sdl_candidates() -> list[str]:
    """SDL2 の候補の名前（またはパス）を、試す順に返す。"""
    pdir = _pyxel_dir()
    libs = os.path.join(pdir, "libs") if pdir is not None else None

    if sys.platform == "win32":
        cands: list[str] = []
        if libs is not None:
            p = os.path.join(libs, "SDL2.dll")
            if os.path.exists(p):
                cands.append(p)
        cands.append("SDL2.dll")
        return cands

    if sys.platform == "darwin":
        cands = []
        if libs is not None:
            p = os.path.join(libs, "libSDL2-2.0.0.dylib")
            if os.path.exists(p):
                cands.append(p)
        cands.append("libSDL2-2.0.0.dylib")
        cands.append("libSDL2.dylib")
        return cands

    cands = ["libSDL2-2.0.so.0"]
    if libs is not None:
        p = os.path.join(libs, "libSDL2-2.0.so.0")
        if os.path.exists(p):
            cands.append(p)
    return cands


def load_sdl(
    candidates: list[str] | None = None,
    loader: Callable[[str], Any] = ctypes.CDLL,
) -> Any | None:
    """SDL2 を読み込む。Pyxel と同じ SDL（映像が初期化済み）なら返す。だめなら None。"""
    if candidates is None:
        candidates = sdl_candidates()
    for name in candidates:
        try:
            lib = loader(name)
        except OSError:
            continue
        try:
            lib.SDL_WasInit.restype = ctypes.c_uint32
            lib.SDL_WasInit.argtypes = [ctypes.c_uint32]
            if lib.SDL_WasInit(SDL_INIT_VIDEO) != 0:
                return lib
        except AttributeError:
            continue
    return None


# ---- 変換中の文字 ----


class SdlPreedit:
    """SDL のイベントを見張って、変換中の文字とカーソル位置を取る。"""

    def __init__(self, sdl: Any, screen_w: int, screen_h: int) -> None:
        """SDL の部品を作り、イベントの見張りを始める。"""
        self.name = "sdl"
        self._sdl = sdl
        self._screen_w = screen_w
        self._screen_h = screen_h
        self._text: str = ""
        self._cursor: int = 0
        self._last_rect: tuple[int, int, int, int] | None = None
        # ガベージコレクションで消えないように、self に保持する
        self._cb = _EventFilter(self._watch)

        sdl.SDL_GetKeyboardFocus.restype = ctypes.c_void_p
        sdl.SDL_GetWindowSize.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        sdl.SDL_SetTextInputRect.argtypes = [ctypes.POINTER(_Rect)]
        sdl.SDL_DelEventWatch.argtypes = [_EventFilter, ctypes.c_void_p]
        sdl.SDL_AddEventWatch.argtypes = [_EventFilter, ctypes.c_void_p]
        sdl.SDL_AddEventWatch(self._cb, None)

    def _watch(self, userdata: int | None, event: int | None) -> int:
        """SDL のイベントの見張り役。変換中の文字のイベントだけ取り込む。例外は外へ出さない。"""
        try:
            etype = ctypes.cast(event, ctypes.POINTER(ctypes.c_uint32))[0]
            if etype == SDL_TEXTEDITING:
                ev = _TextEditing.from_address(event)
                text = ev.text.decode("utf-8", errors="replace")
                start = ev.start
            elif etype == SDL_TEXTEDITING_EXT:
                ev_ext = _TextEditingExt.from_address(event)
                raw = ev_ext.text
                text = raw.decode("utf-8", errors="replace") if raw is not None else ""
                start = ev_ext.start
            else:
                return 1
            self._text = text
            self._cursor = max(0, min(start, len(text)))
        except Exception:
            pass
        return 1

    def preedit(self) -> str:
        """変換中の文字を返す。無ければ空文字。"""
        return self._text

    def preedit_cursor(self) -> int:
        """変換中の文字の中のカーソル位置（文字数）を返す。"""
        return self._cursor

    def set_cursor_rect(self, x: int, y: int, w: int, h: int) -> None:
        """Pyxel の画面座標を、窓の上の座標に直して候補窓の位置を伝える。"""
        sdl = self._sdl
        win = sdl.SDL_GetKeyboardFocus()
        if not win:
            return
        ww = ctypes.c_int(0)
        wh = ctypes.c_int(0)
        sdl.SDL_GetWindowSize(win, ctypes.byref(ww), ctypes.byref(wh))
        if ww.value <= 0 or wh.value <= 0:
            return
        # 画面を窓に収めるときの拡大率と、余白（中央そろえ）
        scale = min(ww.value / self._screen_w, wh.value / self._screen_h)
        ox = (ww.value - self._screen_w * scale) / 2
        oy = (wh.value - self._screen_h * scale) / 2
        rect = (
            int(ox + x * scale),
            int(oy + y * scale),
            max(1, int(w * scale)),
            max(1, int(h * scale)),
        )
        if rect == self._last_rect:
            return
        sdl.SDL_SetTextInputRect(ctypes.byref(_Rect(*rect)))
        self._last_rect = rect

    def close(self) -> None:
        """イベントの見張りをやめる。例外は無視する。"""
        try:
            self._sdl.SDL_DelEventWatch(self._cb, None)
        except Exception:
            pass


class NullPreedit:
    """変換中の文字を扱えないときの部品。何も入らず、何もしない。"""

    name = "none"

    def preedit(self) -> str:
        """常に空文字を返す。"""
        return ""

    def preedit_cursor(self) -> int:
        """常に 0 を返す。"""
        return 0

    def set_cursor_rect(self, x: int, y: int, w: int, h: int) -> None:
        """何もしない。"""

    def close(self) -> None:
        """何もしない。"""


# ---- 日本語/英語の切り替え ----


class Fcitx5RemoteSwitcher:
    """fcitx5-remote コマンドで日本語/英語の状態を見る・切り替える。"""

    def __init__(
        self,
        exe: str = "fcitx5-remote",
        run: Callable[..., Any] = subprocess.run,
    ) -> None:
        """コマンドの名前と実行の関数を受け取って部品を作る。"""
        self.name = "fcitx5"
        self.can_toggle = True
        self._exe = exe
        self._run = run
        self._state: str = "?"
        self._last: float | None = None

    def _call(self, *args: str) -> Any | None:
        """fcitx5-remote を呼ぶ。起動できない・時間切れなら None。"""
        try:
            return self._run(
                [self._exe, *args],
                capture_output=True,
                text=True,
                timeout=REMOTE_TIMEOUT_SEC,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

    def refresh(self) -> str:
        """今の状態を聞き直して返す。"A"（英語）・"あ"（日本語）・"?"（不明）のどれか。"""
        r = self._call("-n")
        if r is None or r.returncode != 0:
            out = ""
        else:
            out = r.stdout.strip()
        if not out:
            self._state = "?"
        elif out.startswith("keyboard-"):
            self._state = "A"
        else:
            self._state = "あ"
        return self._state

    def state(self, now: float) -> str:
        """状態を返す。前に聞いてから STATE_POLL_SEC 秒以上たっていれば聞き直す。"""
        if self._last is None or now - self._last >= STATE_POLL_SEC:
            self._last = now
            self.refresh()
        return self._state

    def toggle(self) -> bool:
        """日本語/英語を切り替える。成功したら状態を聞き直して True。"""
        r = self._call("-t")
        if r is not None and r.returncode == 0:
            self.refresh()
            return True
        return False

    @classmethod
    def available(cls, exe: str = "fcitx5-remote") -> bool:
        """コマンドが入っていれば True。"""
        return shutil.which(exe) is not None


class NullSwitcher:
    """切り替えを扱えないときの部品。状態は不明のまま。"""

    name = "none"
    can_toggle = False

    def state(self, now: float) -> str:
        """常に "?" を返す。"""
        return "?"

    def refresh(self) -> str:
        """常に "?" を返す。"""
        return "?"

    def toggle(self) -> bool:
        """切り替えは行わず False を返す。"""
        return False


# ---- クリップボード ----


class SdlClipboard:
    """SDL のクリップボードを使う。"""

    def __init__(self, sdl: Any) -> None:
        """SDL の関数の形を設定して部品を作る。"""
        self.name = "sdl"
        self._sdl = sdl
        sdl.SDL_GetClipboardText.restype = ctypes.c_void_p
        sdl.SDL_SetClipboardText.argtypes = [ctypes.c_char_p]
        sdl.SDL_SetClipboardText.restype = ctypes.c_int
        sdl.SDL_free.argtypes = [ctypes.c_void_p]

    def get_text(self) -> str:
        """クリップボードの文字を返す。無ければ空文字。"""
        p = self._sdl.SDL_GetClipboardText()
        if not p:
            return ""
        try:
            return ctypes.string_at(p).decode("utf-8", errors="replace")
        finally:
            self._sdl.SDL_free(p)

    def set_text(self, text: str) -> bool:
        """クリップボードに文字を入れる。成功したら True。"""
        return self._sdl.SDL_SetClipboardText(text.encode("utf-8")) == 0


class MemoryClipboard:
    """アプリの中だけで文字を覚えるクリップボード。OS のものとは共有しない。"""

    name = "memory"

    def __init__(self) -> None:
        """空の状態で作る。"""
        self._text: str = ""

    def get_text(self) -> str:
        """覚えている文字を返す。最初は空文字。"""
        return self._text

    def set_text(self, text: str) -> bool:
        """文字を覚えて True を返す。"""
        self._text = text
        return True


# ---- 部品の選び方 ----


@dataclass
class ImeKit:
    """日本語入力の3つの部品をまとめた入れ物。"""

    preedit: PreeditSource
    switcher: ImeSwitcher
    clipboard: Clipboard


# 候補の一覧。各要素は「sdl（None のこともある）・画面の幅・高さ」を受け取り、部品か None を返す。
# 新しい OS の部品は、ここに足すだけでよい。
PREEDIT_BACKENDS: list[Callable[[Any, int, int], PreeditSource | None]] = [
    lambda sdl, w, h: SdlPreedit(sdl, w, h) if sdl is not None else None,
]
SWITCHER_BACKENDS: list[Callable[[Any, int, int], ImeSwitcher | None]] = [
    lambda sdl, w, h: Fcitx5RemoteSwitcher() if Fcitx5RemoteSwitcher.available() else None,
]
CLIPBOARD_BACKENDS: list[Callable[[Any, int, int], Clipboard | None]] = [
    lambda sdl, w, h: SdlClipboard(sdl) if sdl is not None else None,
]


def _pick(
    backends: list[Callable[[Any, int, int], Any]],
    sdl: Any,
    screen_w: int,
    screen_h: int,
) -> Any | None:
    """一覧を先頭から試し、最初に作れた部品を返す。どれも作れなければ None。"""
    for make in backends:
        try:
            obj = make(sdl, screen_w, screen_h)
        except Exception:
            continue
        if obj is not None:
            return obj
    return None


def create_ime_kit(
    screen_w: int,
    screen_h: int,
    sdl_loader: Callable[[], Any | None] = load_sdl,
) -> ImeKit:
    """日本語入力の部品をまとめて作る。環境変数 PCA_IME が "off" なら何も使わない部品を返す。"""
    if os.environ.get("PCA_IME") == "off":
        return ImeKit(NullPreedit(), NullSwitcher(), MemoryClipboard())

    try:
        sdl = sdl_loader()
    except Exception:
        sdl = None

    preedit = _pick(PREEDIT_BACKENDS, sdl, screen_w, screen_h)
    switcher = _pick(SWITCHER_BACKENDS, sdl, screen_w, screen_h)
    clipboard = _pick(CLIPBOARD_BACKENDS, sdl, screen_w, screen_h)
    return ImeKit(
        preedit if preedit is not None else NullPreedit(),
        switcher if switcher is not None else NullSwitcher(),
        clipboard if clipboard is not None else MemoryClipboard(),
    )


# ---- 貼り付けの整形 ----


def sanitize_paste(text: str) -> str:
    """貼り付ける文字を整える。改行は "\\n" に、タブは空白4つにし、制御文字と書式の文字を捨てる。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    return "".join(
        ch
        for ch in text
        if ch == "\n" or unicodedata.category(ch) not in ("Cc", "Cf")
    )
