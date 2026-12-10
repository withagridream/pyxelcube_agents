"""pca_clipwin.py（クリップボードウインドウの折り返し・選択・スクロールの計算）の単体テスト。

実行: .venv/bin/python test_pca_clipwin.py
pyxel は使わない。字の幅は半角1・全角2の関数で渡す。
"""
import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pca_clipwin as C

fail: list[str] = []
n_checks = 0


def check(c, msg):
    """条件が偽なら失敗の一覧に足す。"""
    global n_checks
    n_checks += 1
    if not c:
        fail.append(msg)
        print("NG:", msg)


def width(ch: str) -> int:
    """半角 1・全角 2。"""
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


L = lambda text, cols: C.layout(text, cols, width)  # noqa: E731

# ---- 1. layout ----
check(L("", 10) == [(0, 0)], f"1: 空の文は (0,0) の1行 {L('', 10)}")
check(L("abc", 10) == [(0, 3)], f"1: 短い文は1行 {L('abc', 10)}")
check(L("abcd", 4) == [(0, 4)], f"1: ちょうど桁数の文は1行（超えてはいない） {L('abcd', 4)}")
check(L("abcdef", 4) == [(0, 4), (4, 6)], f"1: 桁数で折り返す {L('abcdef', 4)}")
check(L("abcdefghi", 4) == [(0, 4), (4, 8), (8, 9)], f"1: 3行に折り返す {L('abcdefghi', 4)}")
check(L("a\nb", 10) == [(0, 1), (2, 3)], f"1: 改行で行を分ける（改行は行に含めない） {L('a' + chr(10) + 'b', 10)}")
check(L("a\n", 10) == [(0, 1), (2, 2)], f"1: 末尾が改行なら最後に空の行が入る {L('a' + chr(10), 10)}")
check(L("\n", 10) == [(0, 0), (1, 1)], f"1: 改行だけなら空の行が2つ {L(chr(10), 10)}")
check(L("\n\n", 10) == [(0, 0), (1, 1), (2, 2)], f"1: 改行2つなら空の行が3つ {L(chr(10) * 2, 10)}")
check(L("あいう", 4) == [(0, 2), (2, 3)], f"1: 全角は2桁で数えて折り返す {L('あいう', 4)}")
check(L("あいう", 5) == [(0, 2), (2, 3)], f"1: 全角が桁に半端に入らないとき次の行へ {L('あいう', 5)}")
check(L("aあい", 4) == [(0, 2), (2, 3)], f"1: 半角＋全角の折り返し {L('aあい', 4)}")
check(L("あい", 1) == [(0, 1), (1, 2)], f"1: 桁数より幅の広い字でも1行に1字は置く {L('あい', 1)}")
check(L("あい", 0) == [(0, 1), (1, 2)], f"1: 桁数 0 は 1 として扱う {L('あい', 0)}")
check(L("ab\ncdef", 3) == [(0, 2), (3, 6), (6, 7)], f"1: 改行と折り返しの組み合わせ {L('ab' + chr(10) + 'cdef', 3)}")
# どの形でも、行をつなぐと（改行を除いた）元の文になる
txt = "abc\ndefg\n\nあいうえお\n"
rows = L(txt, 5)
check("".join(txt[s:e] for s, e in rows) == txt.replace("\n", ""), "1: 行をつないだ文が元の文（改行を除く）と違う")
check(all(sum(width(c) for c in txt[s:e]) <= 5 for s, e in rows), "1: 桁数を超えた行がある")

# ---- 2. ClipView の基本 ----
v = C.ClipView("abcdef", 10, 3, width)
check(v.selection() == (0, 6) and v.has_selection() and v.selected_text() == "abcdef", f"2: 最初は全文が選ばれていない {v.selection()}")
check(v.scroll == 0 and v.dragging is False and v.rows == [(0, 6)], "2: 最初のスクロール・なぞり・行の状態")
v0 = C.ClipView("", 10, 3, width)
check(not v0.has_selection() and v0.selected_text() == "" and v0.rows == [(0, 0)], "2: 空の文は選択なし")
check(C.ClipView("a", 0, 0, width).cols == 1 and C.ClipView("a", 0, 0, width).rows_visible == 1, "2: 桁数・行数は最低 1")
v.anchor, v.caret = 4, 1
check(v.selection() == (1, 4) and v.selected_text() == "bcd", f"2: caret が anchor より前でも (min, max) になる {v.selection()}")
v.anchor = v.caret = 3
check(not v.has_selection() and v.selected_text() == "", "2: 始点と終点が同じなら範囲なし")
v.select_all()
check(v.selection() == (0, 6), "2: select_all で全文が選ばれない")

# ---- 3. hit（位置から文字の番号） ----
v = C.ClipView("abcdef", 10, 3, width)
check(v.hit(0, 0) == 0, "3: 左端は 0")
check(v.hit(0, 0.4) == 0, f"3: 字の幅の半分の手前は同じ字の前 {v.hit(0, 0.4)}")
check(v.hit(0, 0.5) == 1, f"3: 字の幅の半分を過ぎたら次の字の位置 {v.hit(0, 0.5)}")
check(v.hit(0, 2.6) == 3, f"3: 2.6 桁は 3 {v.hit(0, 2.6)}")
check(v.hit(0, 100) == 6, f"3: 行より右は行の end {v.hit(0, 100)}")
check(v.hit(0, -1) == 0, "3: 左の外は行の start")
vz = C.ClipView("あい", 10, 3, width)
check((vz.hit(0, 0.9), vz.hit(0, 1.0), vz.hit(0, 2.9), vz.hit(0, 3.0)) == (0, 1, 1, 2), f"3: 全角は幅 2 の半分（1 桁）で次に移る {(vz.hit(0, 0.9), vz.hit(0, 1.0), vz.hit(0, 2.9), vz.hit(0, 3.0))}")
vm = C.ClipView("ab\ncd\nef", 10, 2, width)
check(vm.hit(1, 0) == 3 and vm.hit(1, 5) == 5, f"3: 2行目の位置が元の文の番号になる {vm.hit(1, 0)} {vm.hit(1, 5)}")
check(vm.hit(99, 0) == 6, f"3: 行番号が範囲を超えたら最後の行 {vm.hit(99, 0)}")
check(vm.hit(-5, 0) == 0, f"3: 行番号が負なら最初の行 {vm.hit(-5, 0)}")
vm.scroll = 1
check(vm.hit(0, 0) == 3 and vm.hit(1, 0) == 6, f"3: スクロール中は画面の行番号にスクロールを足す {vm.hit(0, 0)} {vm.hit(1, 0)}")
# col_of・row_text・visible_rows
check(vm.row_text(1) == "cd" and vm.col_of(1, 4) == 1 and vm.col_of(1, 0) == 0 and vm.col_of(1, 99) == 2, f"3: row_text・col_of {vm.row_text(1)} {vm.col_of(1, 4)} {vm.col_of(1, 0)} {vm.col_of(1, 99)}")
check(vm.col_of(0, 99) == 2 and C.ClipView("あい", 10, 1, width).col_of(0, 1) == 2, "3: col_of が全角を 2 で数えない／範囲に収まらない")
check(vm.visible_rows() == [(0, 3, 5), (1, 6, 8)], f"3: visible_rows がスクロールを反映しない {vm.visible_rows()}")
vm.scroll = 2
check(vm.visible_rows() == [(0, 6, 8)], f"3: 行が足りないときは、その分だけ {vm.visible_rows()}")

# ---- 4. press・drag・Shift ----
v = C.ClipView("abcdef", 10, 3, width)
v.press(0, 2.6, False)
check(v.anchor == 3 and v.caret == 3 and v.dragging is True and not v.has_selection(), f"4: Shift なしの press で始点も終点も動かない {v.anchor} {v.caret}")
v.drag(0, 5.6, 0)
check(v.anchor == 3 and v.caret == 6 and v.selected_text() == "def", f"4: drag で終点だけ動かない {v.anchor} {v.caret}")
v.drag(0, 0.0, 1)
check(v.selection() == (0, 3) and v.selected_text() == "abc", f"4: 始点より左へ drag すると範囲が逆向きになる {v.selection()}")
v.release()
check(v.dragging is False, "4: release でなぞりが終わらない")
v.drag(0, 5.6, 2)
check(v.caret == 0, f"4: なぞっていない（release のあと）drag は動かさない {v.caret}")
# Shift＋クリック：終点だけ動く
v.select_all()
v.press(0, 2.6, True)
check(v.anchor == 0 and v.caret == 3 and v.dragging is True, f"4: Shift＋クリックで終点だけ動かない {v.anchor} {v.caret}")
v.release()
v.anchor, v.caret = 4, 6
v.press(0, 0.0, True)
check(v.anchor == 4 and v.caret == 0 and v.selection() == (0, 4), f"4: Shift＋クリックで始点より前に動かせない {v.anchor} {v.caret}")

# ---- 5. 自動スクロール（なぞりが窓の外） ----
many = "\n".join(f"line{i}" for i in range(20))  # 20 行
v = C.ClipView(many, 20, 5, width)
check(len(v.rows) == 20 and v.max_scroll() == 15, f"5: 前提：20 行・最大スクロール 15 {len(v.rows)} {v.max_scroll()}")
v.press(0, 0, False)
EV = C.AUTO_SCROLL_EVERY
# 下の外：AUTO_SCROLL_EVERY フレームに1行だけスクロール。終点は見えている最後の行の行末
scrolls = []
for tick in range(3 * EV):
    before = v.scroll
    v.drag(5, 0, tick)  # vrow=5 は rows_visible=5 で窓の下の外
    scrolls.append(v.scroll - before)
check(sum(scrolls) == 3 and all(s in (0, 1) for s in scrolls), f"5: {3 * EV} フレームで 3 行のはずが {sum(scrolls)} 行 {scrolls}")
check([i for i, s in enumerate(scrolls) if s] == [0, EV, 2 * EV], f"5: スクロールするフレームが tick % AUTO_SCROLL_EVERY == 0 でない {scrolls}")
last_row = v.scroll + 4
check(v.caret == v.rows[last_row][1], f"5: 下の外では見えている最後の行の行末まで選ぶ {v.caret} {v.rows[last_row]}")
check(C.AUTO_SCROLL_EVERY >= 2, f"5: AUTO_SCROLL_EVERY が 2 以上でない（間引きになっていない） {C.AUTO_SCROLL_EVERY}")
# 最大を超えない
for tick in range(0, 200):
    v.drag(7, 0, tick)
check(v.scroll == v.max_scroll(), f"5: 下へ延々なぞっても最大（{v.max_scroll()}）で止まる {v.scroll}")
# 上の外：1行ずつ戻り、行頭まで選ぶ
for tick in range(EV * 2):
    v.drag(-1, 99, tick)
check(v.scroll == v.max_scroll() - 2 and v.caret == v.rows[v.scroll][0], f"5: 上の外で2行戻り、見えている最初の行の行頭まで選ぶ {v.scroll} {v.caret}")
for tick in range(0, 300):
    v.drag(-3, 0, tick)
check(v.scroll == 0 and v.caret == 0, f"5: 上へ延々なぞると 0 で止まる {v.scroll}")
# tick が間引きの倍数でないフレームではスクロールしない
v.scroll = 5
v.drag(9, 0, EV * 4 + 1)
check(v.scroll == 5, f"5: 間引きの対象でないフレームでスクロールした {v.scroll}")
v.drag(9, 0, EV * 4)
check(v.scroll == 6, f"5: 間引きの対象のフレームでスクロールしない {v.scroll}")
# 窓の中のなぞりではスクロールしない
v.scroll = 5
v.drag(2, 1.0, 0)
check(v.scroll == 5 and v.caret == v.hit(2, 1.0), "5: 窓の中のなぞりでスクロールした／終点が合わない")

# ---- 6. スクロール・ホイール ----
v = C.ClipView(many, 20, 5, width)
v.scroll_by(-3)
check(v.scroll == 0, "6: 0 より上へ行かない")
v.scroll_by(4)
check(v.scroll == 4, "6: scroll_by が動かない")
v.scroll_by(1000)
check(v.scroll == 15, f"6: 最大（行数 − 見える行数）で止まる {v.scroll}")
short = C.ClipView("a\nb", 20, 5, width)
short.scroll_by(5)
check(short.max_scroll() == 0 and short.scroll == 0, "6: 行が見える行数以下ならスクロールしない")
exact = C.ClipView("a\nb\nc", 20, 3, width)
check(exact.max_scroll() == 0, "6: 行数＝見える行数なら 0")
v.scroll = 5
v.wheel(1)  # 上向き（pyxel.mouse_wheel の正）→ 上へ
check(v.scroll == 5 - C.WHEEL_ROWS, f"6: ホイール上（+1）で WHEEL_ROWS 行上がらない {v.scroll}")
v.wheel(-1)
check(v.scroll == 5, f"6: ホイール下（-1）で WHEEL_ROWS 行下がらない {v.scroll}")
v.wheel(-2)
check(v.scroll == 5 + 2 * C.WHEEL_ROWS, f"6: ホイールの大きさ（2）に比例しない {v.scroll}")
v.scroll = 1
v.wheel(5)
check(v.scroll == 0, "6: ホイールで 0 より上へ行った")
v.scroll = 14
v.wheel(-5)
check(v.scroll == 15, "6: ホイールで最大より下へ行った")
check(C.WHEEL_ROWS == 3, f"6: WHEEL_ROWS が 3 でない {C.WHEEL_ROWS}")

# ---- 7. highlight_spans ----
v = C.ClipView("ab\ncd", 10, 5, width)
check(v.highlight_spans() == [(0, 0, 3), (1, 0, 2)], f"7: 全部選ぶと、改行をまたぐ行は右に +1 {v.highlight_spans()}")
v.anchor, v.caret = 1, 4  # "b\nc"
check(v.highlight_spans() == [(0, 1, 3), (1, 0, 1)], f"7: 途中から途中まで {v.highlight_spans()}")
v.anchor, v.caret = 0, 2  # "ab"（改行は含まない）
check(v.highlight_spans() == [(0, 0, 2)], f"7: 改行を含まない選択は +1 しない・次の行は入れない {v.highlight_spans()}")
v.anchor, v.caret = 0, 3  # "ab\n"
check(v.highlight_spans() == [(0, 0, 3)], f"7: 改行までを選ぶと +1 で改行も見せ、次の行は入れない {v.highlight_spans()}")
v.anchor, v.caret = 2, 3  # "\n" だけ
check(v.highlight_spans() == [(0, 2, 3)], f"7: 改行だけを選ぶと改行の分の1桁 {v.highlight_spans()}")
v.anchor = v.caret = 1
check(v.highlight_spans() == [], "7: 範囲が空なら何も出ない")
ve = C.ClipView("\n", 10, 5, width)
check(ve.highlight_spans() == [(0, 0, 1)], f"7: 空の行の改行を選ぶと 1 桁 {ve.highlight_spans()}")
vw = C.ClipView("abcdef", 4, 5, width)  # 折り返し（改行ではない）
check(vw.highlight_spans() == [(0, 0, 4), (1, 0, 2)], f"7: 折り返しの行末には +1 しない {vw.highlight_spans()}")
vz = C.ClipView("あい\nう", 10, 5, width)
check(vz.highlight_spans() == [(0, 0, 5), (1, 0, 2)], f"7: 全角は2桁で数える（改行の +1 込み） {vz.highlight_spans()}")
vz.anchor, vz.caret = 1, 2
check(vz.highlight_spans() == [(0, 2, 4)], f"7: 全角の途中からの選択 {vz.highlight_spans()}")
# スクロール：見えている行だけ。画面の行番号で返す
vs = C.ClipView("a\nb\nc", 10, 2, width)
vs.scroll = 1
check(vs.highlight_spans() == [(0, 0, 2), (1, 0, 1)], f"7: スクロール中は見えている行だけを画面の行番号で返す {vs.highlight_spans()}")
vs.scroll = 0
vs.anchor, vs.caret = 4, 5  # "c" だけ。見えている 0〜1 行には重ならない
check(vs.highlight_spans() == [], f"7: 見えていない行の選択は返さない {vs.highlight_spans()}")
# 見える行数で行が切れる
vc = C.ClipView("a\nb\nc\nd", 10, 2, width)
check([s[0] for s in vc.highlight_spans()] == [0, 1], f"7: 見える行数（2）を超えて返した {vc.highlight_spans()}")

if fail:
    print(f"\n失敗 {len(fail)} 件（全 {n_checks} 項目）:")
    for f in fail:
        print(" -", f)
    sys.exit(1)
print(f"{n_checks} 項目 全部成功")
sys.exit(0)
