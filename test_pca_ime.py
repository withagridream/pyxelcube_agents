"""pca_ime.py（日本語入力まわりの部品）の単体テスト。

実行: .venv/bin/python test_pca_ime.py
本物の SDL・クリップボード・fcitx5 には触らない。SDL は偽物（FakeSdl）、コマンドの実行（run）は偽の関数に差し替える。
pca_ime は pyxel を関数の中でしか import しないので、pyxel.init も要らない。
"""
import ctypes
import os
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pca_ime as M

fail: list[str] = []
n_checks = 0


def check(c, msg):
    """条件が偽なら失敗の一覧に足す。"""
    global n_checks
    n_checks += 1
    if not c:
        fail.append(msg)
        print("NG:", msg)


# ---- 偽の SDL ----


class FakeFn:
    """偽の C 関数。呼ばれた引数を calls に覚え、handler があればその値を返す。restype・argtypes は代入できる。"""

    def __init__(self, handler=None):
        self.calls: list[tuple] = []
        self.handler = handler
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        self.calls.append(args)
        return self.handler(*args) if self.handler is not None else 0


class FakeSdl:
    """どんな名前の関数も FakeFn として持つ偽の SDL。fns[名前] で handler を差し替える。"""

    def __init__(self, **handlers):
        self._fns: dict[str, FakeFn] = {}
        for name, h in handlers.items():
            self._fns[name] = FakeFn(h)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._fns:
            self._fns[name] = FakeFn()
        return self._fns[name]


# ---- 1. sanitize_paste ----
sp = M.sanitize_paste
check(sp("a\r\nb") == "a\nb", f"1: \\r\\n が \\n にならない {sp('a\r\nb')!r}")
check(sp("a\rb") == "a\nb", f"1: \\r が \\n にならない {sp('a\rb')!r}")
check(sp("a\r\r\nb") == "a\n\nb", f"1: \\r\\r\\n が改行2つにならない {sp('a\r\r\nb')!r}")
check(sp("a\tb") == "a    b", f"1: タブが空白4つにならない {sp('a\tb')!r}")
check(sp("a\x00b\x07c\x1bd\x7fe") == "abcde", f"1: 制御文字（NUL・BEL・ESC・DEL）が消えない {sp('a\x00b\x07c\x1bd\x7fe')!r}")
check(sp("a​b‍c﻿d‎e") == "abcde", f"1: ゼロ幅空白・書式の文字が消えない {sp('a​b‍c﻿d‎e')!r}")
check(sp("a\nb\n\nc") == "a\nb\n\nc", "1: 改行（\\n）が消えた")
jp = "日本語　テスト、ｱｲｳ😀 abc!"
check(sp(jp) == jp, f"1: 普通の日本語・全角空白・絵文字が変わった {sp(jp)!r}")
check(sp("") == "", "1: 空文字")
check(sp("\x00\x01\x02") == "", "1: 制御文字だけなら空")

# ---- 2. load_sdl ----


def fake_lib(was_init=0x20, with_func=True):
    """SDL_WasInit が was_init を返す偽のライブラリ。with_func が False なら関数が無い（AttributeError）。"""
    if not with_func:
        return SimpleNamespace()
    return SimpleNamespace(SDL_WasInit=FakeFn(lambda flag: was_init))


libs = {"a": None, "b": fake_lib(0), "c": fake_lib(0x20), "d": fake_lib(0x20)}
loaded: list[str] = []


def loader(name):
    """名前ごとの偽のライブラリを返す。"a" は OSError（見つからない）。"""
    loaded.append(name)
    if libs[name] is None:
        raise OSError("not found")
    return libs[name]


got = M.load_sdl(["a", "b", "c", "d"], loader)
check(got is libs["c"], "2: OSError・SDL_WasInit が 0 の候補を飛ばして、初期化済みの c を返さない")
check(loaded == ["a", "b", "c"], f"2: 返したあとの候補（d）まで読んだ／途中を飛ばした {loaded}")
check(libs["b"].SDL_WasInit.calls == [(M.SDL_INIT_VIDEO,)], f"2: SDL_WasInit を SDL_INIT_VIDEO で呼んでいない {libs['b'].SDL_WasInit.calls}")
check(libs["b"].SDL_WasInit.restype is ctypes.c_uint32, "2: SDL_WasInit の restype を c_uint32 にしていない")
loaded.clear()
libs2 = {"x": None, "y": fake_lib(0), "z": fake_lib(with_func=False)}
check(M.load_sdl(["x", "y", "z"], lambda n: libs2[n]) is None, "2: 全部だめなのに None でない")
check(M.load_sdl([], loader) is None, "2: 候補が空なのに None でない")
# 初期化済みでないものだけなら使わない
check(M.load_sdl(["y"], lambda n: libs2[n]) is None, "2: SDL_WasInit が 0 のものを使った")
# 0 でない値ならなんでも「初期化済み」
check(M.load_sdl(["w"], lambda n: fake_lib(0x1)) is not None, "2: SDL_WasInit が 1（0 でない）のものを使わなかった")
# 候補の既定（sdl_candidates）は文字列の一覧で、読み込みの関数が OSError ばかりでも None で終わる
cands = M.sdl_candidates()
check(isinstance(cands, list) and all(isinstance(c, str) for c in cands) and len(cands) >= 1, f"2: sdl_candidates が文字列の一覧でない {cands}")
check(M.load_sdl(None, lambda n: (_ for _ in ()).throw(OSError("x"))) is None, "2: 候補を省いて全部 OSError でも None で終わらない")

# ---- 3. SdlPreedit ----
sdl = FakeSdl()
pre = M.SdlPreedit(sdl, 640, 500)
check(len(sdl.SDL_AddEventWatch.calls) == 1, f"3: SDL_AddEventWatch が1回呼ばれない {sdl.SDL_AddEventWatch.calls}")
cb = sdl.SDL_AddEventWatch.calls[0][0]
check(callable(cb), "3: 見張りのコールバックを受け取っていない")
check(pre.preedit() == "" and pre.preedit_cursor() == 0 and pre.name == "sdl", "3: 最初の変換中の文字が空・カーソル 0・名前 sdl でない")


def send_edit(text: str, start: int, etype: int = M.SDL_TEXTEDITING) -> int:
    """SDL_TEXTEDITING（従来の形）のイベントを作ってコールバックを呼ぶ。"""
    ev = M._TextEditing()
    ev.type = etype
    ev.text = text.encode("utf-8")
    ev.start = start
    ev.length = 0
    return cb(None, ctypes.addressof(ev))


def send_ext(text: str | None, start: int) -> int:
    """SDL_TEXTEDITING_EXT（長い文字列の形。文字はポインタ）のイベントを作ってコールバックを呼ぶ。"""
    ev = M._TextEditingExt()
    ev.type = M.SDL_TEXTEDITING_EXT
    ev.text = text.encode("utf-8") if text is not None else None
    ev.start = start
    ev.length = 0
    return cb(None, ctypes.addressof(ev))


r = send_edit("にほん", 2)
check(r == 1, f"3: コールバックの戻り値が 1 でない {r}")
check(pre.preedit() == "にほん" and pre.preedit_cursor() == 2, f"3: 0x302 で変換中の文字・カーソルが変わらない {pre.preedit()!r} {pre.preedit_cursor()}")
send_edit("", 0)
check(pre.preedit() == "" and pre.preedit_cursor() == 0, f"3: 空の文で '' に戻らない {pre.preedit()!r} {pre.preedit_cursor()}")
send_edit("abc", 1)
send_edit("zzz", 0, etype=0x400)  # 関係ない種類（SDL_KEYDOWN 0x300 ではない別の値）
check(pre.preedit() == "abc" and pre.preedit_cursor() == 1, f"3: 関係ない種類のイベントで変わった {pre.preedit()!r} {pre.preedit_cursor()}")
for other in (0x300, 0x303, 0x304, 0x100, 0x0):
    send_edit("無関係", 3, etype=other)
check(pre.preedit() == "abc", f"3: 関係ない種類（0x300 など）のイベントで変わった {pre.preedit()!r}")
send_edit("あい", 10)
check(pre.preedit() == "あい" and pre.preedit_cursor() == 2, f"3: cursor が文字数を超えても文字数に収まらない {pre.preedit_cursor()}")
send_edit("あい", -3)
check(pre.preedit_cursor() == 0, f"3: cursor が負なら 0 に収まらない {pre.preedit_cursor()}")
# 0x305（長い文字列の形）
r = send_ext("かんじ変換", 3)
check(r == 1 and pre.preedit() == "かんじ変換" and pre.preedit_cursor() == 3, f"3: 0x305 で変換中の文字・カーソルが変わらない {pre.preedit()!r} {pre.preedit_cursor()}")
send_ext("ab", 9)
check(pre.preedit_cursor() == 2, f"3: 0x305 で cursor が文字数に収まらない {pre.preedit_cursor()}")
send_ext(None, 0)
check(pre.preedit() == "", "3: 0x305 で文字が NULL のとき '' にならない")
send_ext("x", 1)
send_ext("", 0)
check(pre.preedit() == "" and pre.preedit_cursor() == 0, "3: 0x305 の空の文で '' に戻らない")
# 壊れた UTF-8 でも例外を出さず、置き換え文字で入る
ev_bad = M._TextEditing()
ev_bad.type = M.SDL_TEXTEDITING
ev_bad.text = b"\xff\xfe"
ev_bad.start = 0
check(cb(None, ctypes.addressof(ev_bad)) == 1 and pre.preedit() != "", "3: 壊れた UTF-8 で例外・取りこぼしが出た")
# 例外は外へ出さない（event が不正でも 1 を返す）
check(pre._watch(None, None) == 1, "3: event が None でも 1 を返して例外を出さない")

# set_cursor_rect
SetRect = sdl.SDL_SetTextInputRect


def fake_window(sdl_, win=0x1234, size=(1280, 1000)):
    """偽の SDL に、キーボードの焦点の窓と窓の大きさを持たせる。"""

    def get_size(w, pw, ph):
        pw._obj.value, ph._obj.value = size
        return 0

    sdl_.SDL_GetKeyboardFocus.handler = lambda: win
    sdl_.SDL_GetWindowSize.handler = get_size


def rect_args(call):
    """SDL_SetTextInputRect の呼ばれた引数から (x, y, w, h) を取る。"""
    rc = call[0]._obj
    return (rc.x, rc.y, rc.w, rc.h)


fake_window(sdl)
pre.set_cursor_rect(10, 20, 8, 16)
check(len(SetRect.calls) == 1 and rect_args(SetRect.calls[0]) == (20, 40, 16, 32), f"3: 窓 1280×1000・画面 640×500 で座標が2倍にならない {[rect_args(c) for c in SetRect.calls]}")
pre.set_cursor_rect(10, 20, 8, 16)
check(len(SetRect.calls) == 1, f"3: 同じ値を2回送っても SDL_SetTextInputRect は1回のはず {len(SetRect.calls)} 回")
pre.set_cursor_rect(11, 20, 8, 16)
check(len(SetRect.calls) == 2 and rect_args(SetRect.calls[1]) == (22, 40, 16, 32), f"3: 値が変われば送り直さない {[rect_args(c) for c in SetRect.calls]}")
# 窓の縦横比が違うと中央そろえの余白が入る（窓 1280×1200・画面 640×500 → 拡大率2・上下に余白100）
sdl_b = FakeSdl()
pre_b = M.SdlPreedit(sdl_b, 640, 500)
fake_window(sdl_b, size=(1280, 1200))
pre_b.set_cursor_rect(10, 20, 8, 16)
check(rect_args(sdl_b.SDL_SetTextInputRect.calls[0]) == (20, 140, 16, 32), f"3: 余白（中央そろえ）を足していない {rect_args(sdl_b.SDL_SetTextInputRect.calls[0])}")
# 幅・高さは最低 1
pre_b.set_cursor_rect(0, 0, 0, 0)
check(rect_args(sdl_b.SDL_SetTextInputRect.calls[1])[2:] == (1, 1), f"3: 幅・高さが 0 のとき 1 にならない {rect_args(sdl_b.SDL_SetTextInputRect.calls[1])}")
# フォーカスが無い（0）なら送らない。窓の大きさが 0 でも送らない
sdl_c = FakeSdl()
pre_c = M.SdlPreedit(sdl_c, 640, 500)
fake_window(sdl_c, win=0)
pre_c.set_cursor_rect(1, 2, 3, 4)
check(len(sdl_c.SDL_SetTextInputRect.calls) == 0, "3: フォーカスが無い（0）のに SDL_SetTextInputRect を送った")
check(len(sdl_c.SDL_GetWindowSize.calls) == 0, "3: フォーカスが無いのに窓の大きさを聞いた")
fake_window(sdl_c, win=7, size=(0, 0))
pre_c.set_cursor_rect(1, 2, 3, 4)
check(len(sdl_c.SDL_SetTextInputRect.calls) == 0, "3: 窓の大きさが 0 なのに送った")
# close：見張りをやめる。例外が出ても外へ出さない
pre.close()
check(len(sdl.SDL_DelEventWatch.calls) == 1 and sdl.SDL_DelEventWatch.calls[0] == (pre._cb, None), f"3: close で SDL_DelEventWatch を（同じコールバックで）呼ばない {sdl.SDL_DelEventWatch.calls}")
sdl_c.SDL_DelEventWatch.handler = lambda *a: (_ for _ in ()).throw(RuntimeError("x"))
try:
    pre_c.close()
    ok_close = True
except Exception:
    ok_close = False
check(ok_close, "3: close が例外を外へ出した")
# NullPreedit
npre = M.NullPreedit()
npre.set_cursor_rect(1, 2, 3, 4)
npre.close()
check(npre.preedit() == "" and npre.preedit_cursor() == 0 and npre.name == "none", "3: NullPreedit が空・0・none でない")

# ---- 4. Fcitx5RemoteSwitcher ----


class FakeRun:
    """偽の subprocess.run。out が例外なら投げ、文字列なら stdout として返す。呼ばれた引数を覚える。"""

    def __init__(self, out="mozc\n", rc=0):
        self.out = out
        self.rc = rc
        self.calls: list[tuple] = []

    def __call__(self, args, **kw):
        self.calls.append((list(args), kw))
        if isinstance(self.out, BaseException):
            raise self.out
        return SimpleNamespace(returncode=self.rc, stdout=self.out)


for out, rc, want, tag in (
    ("mozc\n", 0, "あ", "mozc"),
    ("keyboard-us\n", 0, "A", "keyboard-us"),
    ("keyboard-jp", 0, "A", "keyboard-jp"),
    ("", 0, "?", "空"),
    ("  \n", 0, "?", "空白だけ"),
    ("mozc\n", 1, "?", "returncode 1"),
    (OSError("no such file"), 0, "?", "OSError"),
    (subprocess.TimeoutExpired("fcitx5-remote", 0.5), 0, "?", "TimeoutExpired"),
):
    fr = FakeRun(out, rc)
    sw = M.Fcitx5RemoteSwitcher(run=fr)
    got = sw.refresh()
    check(got == want, f"4: {tag} → {want!r} のはずが {got!r}")
    check(len(fr.calls) == 1 and fr.calls[0][0] == ["fcitx5-remote", "-n"], f"4: {tag} fcitx5-remote -n を呼んでいない {fr.calls}")
fr = FakeRun("mozc\n")
sw = M.Fcitx5RemoteSwitcher(run=fr)
sw.refresh()
kw = fr.calls[0][1]
check(kw.get("timeout") == M.REMOTE_TIMEOUT_SEC and kw.get("capture_output") is True and kw.get("check") is False, f"4: timeout・capture_output・check の渡し方 {kw}")
check(sw.name == "fcitx5" and sw.can_toggle is True, "4: 名前 fcitx5・can_toggle True でない")
# state：STATE_POLL_SEC たつまで聞き直さない
fr = FakeRun("mozc\n")
sw = M.Fcitx5RemoteSwitcher(run=fr)
check(sw.state(100.0) == "あ" and len(fr.calls) == 1, f"4: 最初の state で聞かない {len(fr.calls)}")
fr.out = "keyboard-us\n"
check(sw.state(100.0 + M.STATE_POLL_SEC / 2) == "あ" and len(fr.calls) == 1, f"4: 1秒たつ前に聞き直した／値が変わった {len(fr.calls)}")
check(sw.state(100.0 + M.STATE_POLL_SEC - 0.01) == "あ" and len(fr.calls) == 1, "4: 1秒の少し手前で聞き直した")
check(sw.state(100.0 + M.STATE_POLL_SEC) == "A" and len(fr.calls) == 2, f"4: 1秒たったのに聞き直さない {len(fr.calls)}")
check(sw.state(100.0 + M.STATE_POLL_SEC + 0.1) == "A" and len(fr.calls) == 2, "4: 聞き直した直後にまた聞いた")
check(M.STATE_POLL_SEC == 1.0, f"4: STATE_POLL_SEC が 1 秒でない {M.STATE_POLL_SEC}")
# toggle：-t を呼び、成功なら refresh（-n）する
fr = FakeRun("mozc\n")
sw = M.Fcitx5RemoteSwitcher(run=fr)
ok = sw.toggle()
check(ok is True and [c[0] for c in fr.calls] == [["fcitx5-remote", "-t"], ["fcitx5-remote", "-n"]], f"4: toggle が -t のあと -n で聞き直さない {[c[0] for c in fr.calls]}")
check(sw._state == "あ", "4: toggle のあとの状態を読んでいない")
for bad in (FakeRun("x", 1), FakeRun(OSError("x")), FakeRun(subprocess.TimeoutExpired("x", 1))):
    sw = M.Fcitx5RemoteSwitcher(run=bad)
    ok = sw.toggle()
    check(ok is False and [c[0] for c in bad.calls] == [["fcitx5-remote", "-t"]], f"4: toggle が失敗のとき False・聞き直しなしでない {ok} {[c[0] for c in bad.calls]}")
# 実行ファイル名を変えられる
fr = FakeRun("mozc\n")
M.Fcitx5RemoteSwitcher(exe="/x/fr", run=fr).refresh()
check(fr.calls[0][0][0] == "/x/fr", "4: exe を渡せない")
# NullSwitcher
ns = M.NullSwitcher()
check(ns.state(0.0) == "?" and ns.refresh() == "?" and ns.toggle() is False and ns.can_toggle is False and ns.name == "none", "4: NullSwitcher が ?・?・False・can_toggle False でない")

# ---- 5. SdlClipboard ----
buf = ctypes.create_string_buffer("こんにちは\nworld".encode("utf-8"))
ptr = ctypes.addressof(buf)
sdl = FakeSdl(SDL_GetClipboardText=lambda: ptr, SDL_SetClipboardText=lambda b: 0)
clip = M.SdlClipboard(sdl)
txt = clip.get_text()
check(txt == "こんにちは\nworld", f"5: get_text の文字が違う {txt!r}")
check(sdl.SDL_free.calls == [(ptr,)], f"5: get_text が SDL_free を（受け取ったポインタで）1回呼ばない {sdl.SDL_free.calls}")
check(sdl.SDL_GetClipboardText.restype is ctypes.c_void_p and sdl.SDL_free.argtypes == [ctypes.c_void_p], "5: restype・argtypes の設定が違う")
# NULL なら "" で、free は呼ばない（解放するものが無い）
sdl_n = FakeSdl(SDL_GetClipboardText=lambda: None)
clip_n = M.SdlClipboard(sdl_n)
check(clip_n.get_text() == "" and len(sdl_n.SDL_free.calls) == 0, f"5: NULL のとき '' でない／free を呼んだ {sdl_n.SDL_free.calls}")
sdl_n0 = FakeSdl(SDL_GetClipboardText=lambda: 0)
check(M.SdlClipboard(sdl_n0).get_text() == "", "5: ポインタ 0 のとき '' でない")
# 壊れた UTF-8 でも例外なしで、free は必ず呼ぶ
bad = ctypes.create_string_buffer(b"ab\xff\xfecd")
sdl_b = FakeSdl(SDL_GetClipboardText=lambda: ctypes.addressof(bad))
txt = M.SdlClipboard(sdl_b).get_text()
check(txt.startswith("ab") and txt.endswith("cd") and len(sdl_b.SDL_free.calls) == 1, f"5: 壊れた UTF-8 の扱い・free {txt!r} {sdl_b.SDL_free.calls}")
# 取り出しで例外が出ても SDL_free を呼ぶ（string_at を壊す）
orig_string_at = ctypes.string_at
ctypes.string_at = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    sdl_e = FakeSdl(SDL_GetClipboardText=lambda: ptr)
    try:
        M.SdlClipboard(sdl_e).get_text()
    except RuntimeError:
        pass
finally:
    ctypes.string_at = orig_string_at
check(sdl_e.SDL_free.calls == [(ptr,)], f"5: 途中で例外が出ても SDL_free を呼ぶはず {sdl_e.SDL_free.calls}")
# set_text は UTF-8 で渡す。0 なら True・それ以外は False
sdl_s = FakeSdl(SDL_SetClipboardText=lambda b: 0)
cs = M.SdlClipboard(sdl_s)
check(cs.set_text("あa\n") is True and sdl_s.SDL_SetClipboardText.calls == [("あa\n".encode("utf-8"),)], f"5: set_text が UTF-8 を渡さない {sdl_s.SDL_SetClipboardText.calls}")
sdl_s2 = FakeSdl(SDL_SetClipboardText=lambda b: -1)
check(M.SdlClipboard(sdl_s2).set_text("x") is False, "5: SDL が -1（失敗）なのに True")
check(sdl_s.SDL_SetClipboardText.argtypes == [ctypes.c_char_p] and sdl_s.SDL_SetClipboardText.restype is ctypes.c_int, "5: SDL_SetClipboardText の型設定が違う")
# MemoryClipboard
mc = M.MemoryClipboard()
check(mc.get_text() == "" and mc.set_text("あいう") is True and mc.get_text() == "あいう" and mc.name == "memory", "5: MemoryClipboard が覚えない")

# ---- 6. create_ime_kit ----
saved_env = os.environ.get("PCA_IME")
saved_pre = list(M.PREEDIT_BACKENDS)
saved_sw = list(M.SWITCHER_BACKENDS)
saved_cb = list(M.CLIPBOARD_BACKENDS)
saved_avail = M.Fcitx5RemoteSwitcher.__dict__["available"]
loader_calls: list[int] = []
try:
    # PCA_IME=off：何も使わない。sdl_loader は呼ばれない
    os.environ["PCA_IME"] = "off"
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: loader_calls.append(1) or FakeSdl())
    check((kit.preedit.name, kit.switcher.name, kit.clipboard.name) == ("none", "none", "memory"), f"6: PCA_IME=off で none/none/memory でない {(kit.preedit.name, kit.switcher.name, kit.clipboard.name)}")
    check(loader_calls == [], "6: PCA_IME=off なのに SDL を読み込もうとした")
    check(kit.switcher.can_toggle is False, "6: PCA_IME=off で can_toggle が True")
    os.environ.pop("PCA_IME", None)

    # SDL が無い（None）：preedit・clipboard は none/memory、switcher は fcitx5（入っていれば）か none
    M.Fcitx5RemoteSwitcher.available = classmethod(lambda cls, exe="fcitx5-remote": True)
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: None)
    check((kit.preedit.name, kit.switcher.name, kit.clipboard.name) == ("none", "fcitx5", "memory"), f"6: SDL なし・fcitx5 ありで none/fcitx5/memory でない {(kit.preedit.name, kit.switcher.name, kit.clipboard.name)}")
    M.Fcitx5RemoteSwitcher.available = classmethod(lambda cls, exe="fcitx5-remote": False)
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: None)
    check((kit.preedit.name, kit.switcher.name, kit.clipboard.name) == ("none", "none", "memory"), f"6: SDL なし・fcitx5 なしで none/none/memory でない {(kit.preedit.name, kit.switcher.name, kit.clipboard.name)}")
    # sdl_loader が例外を出しても None 扱い
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: (_ for _ in ()).throw(RuntimeError("x")))
    check((kit.preedit.name, kit.clipboard.name) == ("none", "memory"), "6: sdl_loader の例外で落ちた／部品が none/memory でない")
    # SDL がある：preedit・clipboard が sdl
    fs = FakeSdl()
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: fs)
    check((kit.preedit.name, kit.clipboard.name) == ("sdl", "sdl"), f"6: SDL ありで preedit・clipboard が sdl でない {(kit.preedit.name, kit.clipboard.name)}")
    check(len(fs.SDL_AddEventWatch.calls) == 1, "6: SDL ありで見張りを始めていない")
    kit.preedit.close()

    # 部品を作る関数が例外を出したら次の候補に進む。None を返しても次へ
    marker = M.NullPreedit()
    marker.name = "second"

    def boom(sdl_, w, h):
        raise RuntimeError("作れない")

    M.PREEDIT_BACKENDS[:] = [boom, lambda s, w, h: None, lambda s, w, h: marker]
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: None)
    check(kit.preedit is marker, "6: 例外・None のあと次の候補に進まない")
    # 全部作れなければ Null／Memory に落ちる
    M.PREEDIT_BACKENDS[:] = [boom]
    M.SWITCHER_BACKENDS[:] = [boom]
    M.CLIPBOARD_BACKENDS[:] = [boom]
    kit = M.create_ime_kit(640, 500, sdl_loader=lambda: None)
    check((kit.preedit.name, kit.switcher.name, kit.clipboard.name) == ("none", "none", "memory"), f"6: 全部の候補が例外のとき none/none/memory に落ちない {(kit.preedit.name, kit.switcher.name, kit.clipboard.name)}")
    # 画面の大きさが候補に渡る
    seen: list[tuple] = []
    M.PREEDIT_BACKENDS[:] = [lambda s, w, h: seen.append((s, w, h)) or None]
    fs2 = FakeSdl()
    M.create_ime_kit(320, 240, sdl_loader=lambda: fs2)
    check(seen == [(fs2, 320, 240)], f"6: 候補に sdl・幅・高さが渡らない {seen}")
finally:
    M.PREEDIT_BACKENDS[:] = saved_pre
    M.SWITCHER_BACKENDS[:] = saved_sw
    M.CLIPBOARD_BACKENDS[:] = saved_cb
    M.Fcitx5RemoteSwitcher.available = saved_avail
    if saved_env is None:
        os.environ.pop("PCA_IME", None)
    else:
        os.environ["PCA_IME"] = saved_env
check(M.PREEDIT_BACKENDS == saved_pre and M.SWITCHER_BACKENDS == saved_sw and M.CLIPBOARD_BACKENDS == saved_cb, "6: 差し替えた候補の一覧を元に戻せていない")

# setup_env：既に値があれば上書きしない
saved_ext = os.environ.pop("SDL_IME_SUPPORT_EXTENDED_TEXT", None)
try:
    M.setup_env()
    check(os.environ.get("SDL_IME_SUPPORT_EXTENDED_TEXT") == "1", "6: setup_env が SDL_IME_SUPPORT_EXTENDED_TEXT=1 を入れない")
    os.environ["SDL_IME_SUPPORT_EXTENDED_TEXT"] = "0"
    M.setup_env()
    check(os.environ["SDL_IME_SUPPORT_EXTENDED_TEXT"] == "0", "6: setup_env が既存の値を上書きした")
finally:
    if saved_ext is None:
        os.environ.pop("SDL_IME_SUPPORT_EXTENDED_TEXT", None)
    else:
        os.environ["SDL_IME_SUPPORT_EXTENDED_TEXT"] = saved_ext

if fail:
    print(f"\n失敗 {len(fail)} 件（全 {n_checks} 項目）:")
    for f in fail:
        print(" -", f)
    sys.exit(1)
print(f"{n_checks} 項目 全部成功")
sys.exit(0)
