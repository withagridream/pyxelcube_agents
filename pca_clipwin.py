"""クリップボードウインドウの中身の計算だけを受け持つ部品。

文を桁数で折り返し、選んだ範囲・スクロール・マウスの位置から文字の位置を求める。
描くのは呼び出し側（Pyxel）の役目で、この部品は pyxel を import しない。

用語：
- pos：元の文 text の中の文字の番号（0〜len(text)）
- 桁：半角1・全角2の幅の単位。字の幅は呼び出し側が width(ch) で渡す
- 範囲：anchor と caret の2つの pos で表す。min〜max（max は含まない）
"""

from __future__ import annotations

from collections.abc import Callable

AUTO_SCROLL_EVERY: int = 3  # なぞりながら窓の外にいるとき、何回に1回スクロールするか
WHEEL_ROWS: int = 3  # マウスホイール1目盛りで動く行数
FAR_COL: int = 10**9  # 下の外をなぞったとき、行末まで選ぶための大きな桁


def layout(text: str, cols: int, width: Callable[[str], int]) -> list[tuple[int, int]]:
    """文を桁数 cols で折り返し、各行の (start, end) の一覧を返す。

    text[start:end] がその行に見える字。"\\n" は行に含めず、その字の番号で行を閉じる。
    それ以外の字は、行の幅が cols を超えるなら、その字の前で行を閉じる（行に1字以上あるとき）。
    最後の行は必ず入れる。末尾が "\\n" なら最後に空の行 (len, len) が入る。
    """
    cols = max(1, cols)
    rows: list[tuple[int, int]] = []
    start = 0  # 今の行の先頭の番号
    acc = 0  # 今の行の幅の合計（桁）
    count = 0  # 今の行の字数
    for i, ch in enumerate(text):
        if ch == "\n":
            rows.append((start, i))
            start = i + 1
            acc = 0
            count = 0
            continue
        w = width(ch)
        if acc + w > cols and count >= 1:
            rows.append((start, i))
            start = i
            acc = 0
            count = 0
        acc += w
        count += 1
    rows.append((start, len(text)))
    return rows


class ClipView:
    """クリップボードウインドウの状態（折り返し・スクロール・選択）と位置の計算。"""

    def __init__(self, text: str, cols: int, rows_visible: int, width: Callable[[str], int]) -> None:
        """文・桁数・見える行数・字の幅の関数を受け取り、全文を選んだ状態で作る。"""
        self.text: str = text
        self.cols: int = max(1, cols)
        self.rows_visible: int = max(1, rows_visible)
        self._width: Callable[[str], int] = width
        self.rows: list[tuple[int, int]] = layout(text, self.cols, width)
        self.scroll: int = 0  # 一番上に見える行の番号
        self.anchor: int = 0  # 選択の始点（ドラッグ開始の位置）
        self.caret: int = len(text)  # 選択の終点（今のマウスの位置）
        self.dragging: bool = False  # なぞっている最中か

    def selection(self) -> tuple[int, int]:
        """選んだ範囲の (min, max) を返す。max は含まない。"""
        return (min(self.anchor, self.caret), max(self.anchor, self.caret))

    def selected_text(self) -> str:
        """選んだ範囲の文字列を返す。"""
        lo, hi = self.selection()
        return self.text[lo:hi]

    def has_selection(self) -> bool:
        """範囲が1字以上選ばれているかを返す。"""
        lo, hi = self.selection()
        return lo < hi

    def select_all(self) -> None:
        """全文を選ぶ。"""
        self.anchor = 0
        self.caret = len(self.text)

    def max_scroll(self) -> int:
        """スクロールできる最大の値を返す。行が見える行数以下なら 0。"""
        return max(0, len(self.rows) - self.rows_visible)

    def scroll_by(self, n: int) -> None:
        """スクロール位置を n 行動かす。0〜max_scroll の範囲に収める。"""
        self.scroll = min(max(0, self.scroll + n), self.max_scroll())

    def wheel(self, direction: int) -> None:
        """マウスホイールの向きで動かす。direction は pyxel.mouse_wheel と同じ（上が正）。"""
        self.scroll_by(-direction * WHEEL_ROWS)

    def visible_rows(self) -> list[tuple[int, int, int]]:
        """見えている行の (画面の行番号, start, end) の一覧を返す。行が足りなければその分だけ。"""
        first = self.scroll
        last = min(self.scroll + self.rows_visible, len(self.rows))
        return [(vrow, start, end) for vrow, (start, end) in enumerate(self.rows[first:last])]

    def row_text(self, row_index: int) -> str:
        """行番号 row_index の文字列を返す。"""
        start, end = self.rows[row_index]
        return self.text[start:end]

    def col_of(self, row_index: int, pos: int) -> int:
        """行の先頭から pos までの幅の合計（桁）を返す。pos は行の範囲に収めて計算する。"""
        start, end = self.rows[row_index]
        pos = min(max(pos, start), end)
        return sum(self._width(ch) for ch in self.text[start:pos])

    def hit(self, vrow: int, col: float) -> int:
        """画面の行番号 vrow と行の左端からの桁 col から pos を求める。

        その字の幅の半分を過ぎたら次の字の位置になる。どの字でもなければ行の end を返す。
        """
        r = min(max(self.scroll + vrow, 0), len(self.rows) - 1)
        start, end = self.rows[r]
        if col < 0:
            return start
        acc = 0.0  # ここまでの字の幅の合計（桁）
        for i in range(start, end):
            w = self._width(self.text[i])
            if col < acc + w / 2:
                return i
            acc += w
        return end

    def press(self, vrow: int, col: float, shift: bool) -> None:
        """マウスを押した。shift なら終点だけ動かし、そうでなければ始点も終点もそこにする。"""
        pos = self.hit(vrow, col)
        if shift:
            self.caret = pos
        else:
            self.anchor = pos
            self.caret = pos
        self.dragging = True

    def drag(self, vrow: int, col: float, tick: int) -> None:
        """なぞっている最中の位置で終点を動かす。窓の外なら自動でスクロールする。

        上の外なら行頭、下の外なら行末まで選ぶ。
        tick は呼び出し側のフレーム数。AUTO_SCROLL_EVERY 回に1回だけスクロールする。
        """
        if not self.dragging:
            return
        if vrow < 0:
            if tick % AUTO_SCROLL_EVERY == 0:
                self.scroll_by(-1)
            col = 0
        elif vrow >= self.rows_visible:
            if tick % AUTO_SCROLL_EVERY == 0:
                self.scroll_by(1)
            col = FAR_COL
        row_in_view = min(max(vrow, 0), self.rows_visible - 1)
        self.caret = self.hit(row_in_view, col)

    def release(self) -> None:
        """マウスを離した。なぞり中の状態を終える。"""
        self.dragging = False

    def highlight_spans(self) -> list[tuple[int, int, int]]:
        """見えている各行で、選んだ範囲と重なる部分を (画面の行番号, 左の桁, 右の桁) で返す。

        範囲が行の改行をまたぐときは、右の桁に1を足して改行も選ばれていることを見せる。
        重ならない行は入れない。
        """
        lo, hi = self.selection()
        spans: list[tuple[int, int, int]] = []
        if lo >= hi:
            return spans
        for vrow, start, end in self.visible_rows():
            has_nl = end < len(self.text) and self.text[end] == "\n"
            cover_end = end + 1 if has_nl else end  # 改行も含めた行の終わり
            if not (lo < cover_end and hi > start):
                continue  # 重ならない行
            left = self.col_of(vrow + self.scroll, max(lo, start))
            right = self.col_of(vrow + self.scroll, min(hi, end))
            if has_nl and hi > end and lo <= end:
                right += 1  # 改行も選ばれている
            if right > left:
                spans.append((vrow, left, right))
        return spans
