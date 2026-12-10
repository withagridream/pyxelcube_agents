---
name: customize-pyxelcube-agents
description: pyxelcube_agents を別の OS（macOS・Windows など）へ移す、見た目・配置（色・キャラクター・席・家具・目的地）を変える、Claude Code の版上げに合わせて画面の文字列の読み取りを直す、日本語入力・クリップボードの部品を足す、を頼まれたときに使う手引き。Customize or port pyxelcube_agents (Pyxel Cube 3D office tool wired to Claude Code via tmux): port to macOS/Windows, change layout/colors/characters/furniture, fix screen-scraping strings after a Claude Code update, add IME/clipboard backends (pca_ime.py), run the tests.
---

# pyxelcube_agents を改造するための手引き

この手引きは、AI（Claude Code など）が pyxelcube_agents を改造するときに最初に読むもの。人間が読んでもよい。

**動作を確かめたのは Raspberry Pi 5・Raspberry Pi OS（Debian 13 ARM64）だけ。ほかの OS で動くとは約束しない。** この手引きの「置き換えの方針」は、コードを読んだうえでの見立てであり、実機で確かめたものではない。確かめていないことには「未確認」と書いてある。

パスは、`pyxelcube_agents.py` が置いてあるフォルダ（リポジトリのルート）からの相対で書く。行番号は「約○行」の目安で、版が変わるとずれる。使う前に `grep -n` で実物の行を確かめること。

## 0. 作業を始める前に（AI へのお願い）

1. 6 章の「やってはいけないこと」を先に読む。重要事項と謝辞を消さないこと。
2. 改造は小さく分け、1 つ直すたびに 5 章のテストを流す。テストが落ちたら、落ちた理由が「仕様を変えたから」なのか「壊したから」なのかを分けて、人間に報告する。テストの確認値を、通すためだけに緩めない。環境に依存する確認（5.1 の例など）を直すときは、人間の了解を得る。
3. このツールは本物の Claude Code を動かし、許可を出すと実際にファイルの書き換えやコマンドの実行が行われる。動作確認に本物の Claude Code をつなぐときは、人間の了解を得る。見た目だけの確認は `--no-claude` で足りる。
4. 変更したあと、README の説明（必要なもの・引数・注意）が実物と食い違わないか確かめる。
5. OS を移す依頼のときは、2.0 から読む（人間に聞くこと・作りの方針・進める順番がある）。

## 1. 全体の仕組み

### 1.1 ファイルの役割

| ファイル | 役割 | 行数の目安 |
|---|---|---|
| `pyxelcube_agents.py` | 本体。3D の描画（Pyxel Cube）、キャラクターの動き、画面の部品（履歴・入力欄・ダイアログ）、許可の待ち受け（`PermServer`）、始業・終業、利用制限の読み取り | 約 5900 |
| `pca_bridge.py` | tmux と Claude Code の橋渡し。`TmuxControl`（tmux の操作）、`LogReader`・`LogWatcher`（会話ログを読む・見張る）、`Bridge`（まとめ役） | 約 720 |
| `pca_perm_hook.py` | Claude Code の `PermissionRequest`・`Notification` の hook。許可の依頼を本体へ渡し、返事を Claude Code に返す。標準ライブラリだけで動く | 約 230 |
| `pca_ime.py` | 日本語入力の部品。変換中の文字・日本語/英語の切り替え・クリップボードの 3 つを、差し替えられる形で持つ（2.7）。pyxel は関数の中でだけ import し、標準ライブラリだけで動く | 約 530 |
| `pca_clipwin.py` | クリップボードウインドウの計算（折り返し・選択・スクロール）。Pyxel を使わない（4.3） | 約 190 |
| `pca_i18n.py` | 日本語・英語の文言テーブル `MESSAGES`、言語の判定 `detect_lang`、取り出し `t(key)` | 約 260 |
| `pca_splash.py` | 起動時のスプラッシュ（`Splash` クラス）。Pyxel のロゴを含む | 約 160 |
| `pyxelcube_agents.toml` | 設定。利用制限の JSON の場所（`json_path`）と読み直す間隔（`reload_sec`）。Claude Code につながないときだけ使う | 6 |
| `test_*.py` 6 本 | テスト（5 章） |  |

`pca_work/`（作業フォルダの既定）は起動時に自動で作られる。`pca_hook_log.jsonl` は hook が本体と同じフォルダに追記する記録。

### 1.2 データの流れ

```
[キー入力] -> App._update_mode_keys -> App._send_input -> App._send_to_claude
      -> Bridge.send_prompt -> TmuxControl.send_prompt
         (tmux load-buffer / paste-buffer -p / send-keys Enter)
      -> tmux の中の claude

claude の会話ログ（~/.claude/projects/<作業フォルダ名>/*.jsonl）
      -> LogWatcher（inotifywait の標準出力を読むスレッド）
      -> LogReader.feed -> イベント（Prompt・Tool・Reply・TurnEnd・SubagentStart・SubagentEnd）
      -> App._update_claude が Bridge.poll で受け取り App._on_event で画面に反映

道具の許可が必要になったとき（claude -> hook -> 本体 -> hook -> claude）
      claude が pca_perm_hook.py を起動（PermissionRequest）
      -> 抽象名前空間の Unix ソケット（"\0pyxelcube_agents_perm"）で PermServer へ 1 行の JSON
      -> App._update_perm_requests が取り出し、画面に出す（Y・N・T・A）
      -> 答えを 1 行の JSON で hook へ返す -> hook が判定の JSON を標準出力へ -> claude

利用制限・モデル名（画面の文字を読む）
      -> tmux capture-pane -p -> 文字列の検索・正規表現（3 章の一覧）
```

起動からの流れは `main`（約 5858 行）→ `parse_args`（約 5800 行）→ `App.__init__`（約 2672 行）→ `pyxel.run(app.update, app.draw)`。

### 1.3 つなぎ方の要点

- `claude_command`（約 70 行）が、tmux の中で起動する文字列を作る。形は `PCA_LANG=<ja|en> claude --settings '<JSON>'`。JSON は `hook_settings_json`（約 51 行）が作る。hook のコマンドは `python3 -I <pca_perm_hook.py の絶対パス> PermissionRequest`（または `Notification`）。作業フォルダの設定ファイルは書き換えない。
- tmux の画面は `TMUX_COLS`×`TMUX_ROWS`（98×40、`pca_bridge.py` 約 35〜36 行）に固定する。コマンドウィンドウ（`/` で始まる文を送ると開く窓）の表示がこの大きさを前提にしている。
- 会話ログの置き場所は `project_log_dir`（`pca_bridge.py` 約 217 行）。作業フォルダの絶対パスの英数字以外を `-` に置き換えた名前を `~/.claude/projects/` の下に付ける。Claude Code 側の命名規則に合わせたもので、Windows のパスでも同じ規則かは未確認。
- 引数なしで起動すると office の配置・Claude Code とつなぐ状態になる（`parse_args` 約 5850 行）。`--no-claude` なら tmux も Claude Code も使わず、見た目だけが動く。**移植の最初の足がかりは `--no-claude` で窓が出て動くことの確認**（Pyxel 3.0.3 の Pyxel Cube が動くかの切り分けになる）。手順の全体は 2.0。
- 画面の文字（日本語）は `UI_FONT_PATH`（約 262 行）の Pyxel 同梱フォント PixelMplus12 で描く。パスは `Path(pyxel.__file__).parent / "examples" / "assets" / ...`。pip で入れた Pyxel の中のファイルを前提にしている。フォントに無い文字は `font_safe`・`GLYPH_SUBSTITUTES`（約 2317〜2400 行）が代わりの字に置き換える。

## 2. ほかの OS へ移すときの鬼門と置き換えの方針

OS を移すときは、まず 2.0 を読む。以下 2.1〜2.5 は部品ごとの「何に使っているか／どこにあるか／置き換えの方針」で、2.6 はその他の相違点。方針は案であり、どれも未確認。1 つずつ置き換え、5 章のテストで確かめる。

### 2.0 OS ごとの進め方（ここから読む）

「Mac 用にして」「Windows 用にして」と頼まれたら、まずここを読み、2.1〜2.6 の部品ごとの説明を順に引く。進め方はどれも案で、未確認。

**共通の最初の一歩**（OS を問わず、ここを飛ばさない）

1. 人間に、OS・その版・使うキーボード（Mac のキーボードか、Windows 用か）・使う日本語入力ソフトを聞く。
2. Pyxel 3.0.3 を入れ、`--no-claude` で起動して、窓が出て 3D が動くかを確かめる（Pyxel Cube がその OS で動くかの切り分け。1.3 参照）。動かなければ先へ進まず、人間に報告する。
3. `tmux`・`inotifywait`・`claude`・`python3` が使えるか、コマンドの有無を確かめる（`tmux -V` など）。無いものは、入れるかどうか人間に確認する（導入は AI が勝手にしない）。macOS には `inotifywait` が無いのが前提で、2.2 でポーリングに替える（入れる必要はない）。

**macOS の順番**（案）

1. tmux を入れる（入れ方は人間に任せる、または確認する）。
2. 2.1：抽象ソケットを、ファイルのソケットに替える。→ `test_pca_perm_hook.py` と `test_pyxelcube_agents.py` の許可の確認を直して流す。
3. 2.2：inotifywait をポーリングに替える（fswatch などの新しい依存は人間に確認）。→ `test_pca_bridge.py` を流す。
4. 2.6 の修飾キー（Ctrl を使う操作）を、Cmd にするか Ctrl のままにするか人間に聞いて決める。
5. 2.7・2.4：日本語入力は、まず 2.7 の手順（SDL に届くかの確認と、切り替えの部品の追加）で進める。部品が使えない部分は、人間に実機で挙動を観察してもらい、そのうえで 2.4 の推測の式を直す。
6. 2.5・2.6 の残り（python3 コマンド、言語、窓の大きさ）。最後に 6 本のテストを全部流す。

**Windows の順番**（案）。**最初に、作りの方針を人間と決める。** 決まる前にコードを触らない。

- 案 a：WSL（Windows 上の Linux）の中ですべてを動かす。利点：tmux・inotifywait・抽象ソケットがそのまま使える見込みで、コードの変更が最も少ない。難しさ：WSL から Pyxel の窓を出せるか（WSLg など）と、日本語入力が WSL の窓に効くかが環境次第（未確認）。
- 案 b：本体は Windows、Claude Code と tmux は WSL に置く。利点：窓と日本語入力は Windows のものを使える。難しさ：本体から `wsl` 経由で tmux を呼ぶ（2.3）、会話ログの場所（WSL 側の `~/.claude`）を Windows 側から読む（2.2・2.5）、hook は WSL 側で動くので許可の通信が TCP になる（2.1。WSL 側の hook から Windows 側の本体へ届くかは、WSL の通信設定〔mirrored networking にするか、Windows ホストの IP を使うか〕で変わる。WSL2 の既定の NAT では 127.0.0.1 が Windows に届かないことがあるので、先に確かめる。未確認）、と、つなぎ目が最も多い（未確認）。
- 案 c：tmux を使わず、Claude Code を子プロセスにして疑似端末で動かす。利点：WSL が要らない。難しさ：画面の読み取り（3 章の一覧）と仮想ターミナル（2.4）を作り直す大きな改造で、最も重い（2.3 参照）。
- 決まったあとの順番：a は 2.5・2.6 だけを確かめ、WSL の中で 5 章のテストを流す。b は 2.3 → 2.1（TCP）→ 2.2 → 2.5 → 2.4 → 2.6。c は 2.3 → 2.4 → 3 章の文字列の読み直し → 2.1 → 2.2 → 2.5 → 2.6。各段で関係するテストを流す。

**Linux のほかのディストリビューション**：多くはそのまま動く見込み（未確認）。日本語入力ソフト（ibus など。作者が確かめたのは fcitx5 ＋ mozc だけ。2.7・2.4）と、inotify-tools の有無を確かめる。

**人間に確かめてもらうこと**（AI だけでは確かめられない。確かめるまで「完了」にしない）

- 日本語入力の挙動（2.7・2.4）。変換中の文字が入力欄に出るか、日本語/英語の札が切り替わるか、Ctrl+V とコピーが OS のクリップボードと行き来するか。AI がコードを直しても、人間が実機で打って確かめるまで完了にしない。
- 修飾キーの好み（2.6）と、README の操作説明の直し方。
- 本物の Claude Code での許可のやりとり。本物が実際に作業するので、人間の了解を得てから動かす。
- 窓の大きさ・文字の見え方（2.6）。

### 2.1 許可の受け取り（Linux 固有の抽象名前空間の Unix ソケット）

- **何に使っているか**：hook（別プロセス）から本体へ、許可の依頼を渡し、答えを返す。本体はソケットを待ち受け、hook がつないで 1 行の JSON を送り、答えの 1 行を待つ（最大 `WAIT_SEC`=300 秒。本体側の待ちは `PERM_WAIT_SEC`=290 秒で、hook が先に切れないよう短くしてある）。
- **どこにあるか**：
  - hook 側：`pca_perm_hook.py` の `SOCKET_NAME`（約 28 行、先頭が `\0`）、`socket_name`（約 45 行）、`connect`（約 75 行、`AF_UNIX`）。環境変数 `PCA_PERM_SOCKET` で名前を変えられる。
  - 本体側：`PermServer`（`pyxelcube_agents.py` 約 2455 行）の `start`（`bind`・`listen`）、`_accept_loop`、`_read_one`、`answer`。名前は `pca_perm_hook.socket_name`（`perm_socket_name` として import、約 39 行）を共用している。
  - 使う側：`App._start_perm`（約 3633 行）、`_update_perm_requests`（約 3721 行）、`_update_perm_keys`（約 3801 行）。
- **置き換えの方針**：
  - macOS：Unix ソケットは使えるが、先頭が `\0` の抽象名前空間は Linux 固有（macOS は未対応のはず）。フォルダ内（または一時フォルダ）の**ファイルのソケット**にする案。名前（パス）は `socket_name` 1 か所に集め、hook と本体で同じものを使う。起動のたびに古いソケットファイルが残っていないか確かめて消す処理（`bind` の前）が要る。
  - Windows：Python の `AF_UNIX` は新しい Windows では使えることがあるが、版や環境による。Windows 版の Python は `socket.AF_UNIX` 自体を持たないことがある（未確認）。確実なのは **localhost の TCP**（`127.0.0.1` の空きポート）。その場合、ポート番号を hook へ環境変数（`PCA_PERM_SOCKET` のような形）で渡す。他のユーザーやプロセスから勝手につながれないよう、`127.0.0.1` だけで待ち受け（WSL をはさむ案 b では、WSL 側から届くようにする設定が別に要る。2.0 参照。この場合も、受け付ける範囲は必要最小限にする）、依頼に合言葉（起動ごとに作る乱数）を付けて照合することを勧める。
  - `PermServer.start` の「同じプロセスの前の待ち受けを止める」処理（`_active`）と、「`bind` に失敗＝別の起動が使用中」という判定（重要事項 8）は、ファイル・TCP でも同じ意味を保つこと。抽象ソケットは名前の取り合いで二重起動を防いでいる点に注意。
  - hook の `python3 -I`：Windows には `python3` コマンドが無いことが多い。`claude_command`・`hook_settings_json`（`shlex.quote` は POSIX のシェル向け）の組み立てを OS に合わせて直す。
  - テスト：`test_pca_perm_hook.py`（約 82・390 行の `FakeServer`・`AF_UNIX`）と、`test_pyxelcube_agents.py` の 146 番以降で `pm_ready`・`pm_req`・`pm_connect_refused` や `AF_UNIX`・`\0` を使う確認すべて（約 8043〜10986 行。146 番以降の多くの番号にまたがるので、`grep -n "pm_ready\|pm_req\|pm_connect_refused\|AF_UNIX" test_pyxelcube_agents.py` で洗う）が現行の方式を前提にしている。方式を変えたら、これらも同時に直す。

### 2.2 会話ログの監視（inotifywait）

- **何に使っているか**：Claude Code が会話ログ（JSONL）へ書き込んだことを知り、Prompt・Tool・Reply・TurnEnd・サブエージェントの出入りのイベントにする。
- **どこにあるか**：`pca_bridge.py` の `LogWatcher`（約 532 行）。`_command`（約 553 行）が `inotifywait -m -r -q -e create,modify,moved_to --format %w%f <フォルダ>` を作り、`start`（約 560 行）が `subprocess.Popen` で起動、`_read_loop` が標準出力を 1 行ずつ読んで `queue` に入れる。`poll`（約 592 行）が描画のループから呼ばれ、`LogReader`（クラスは約 336 行〜）の `feed`（約 416 行）でファイルの増えた部分を読む。`LogWatcher` のコンストラクタは `inotify_cmd`・`popen` を差し替えられる（テストはこれで偽物を使う）。
- **置き換えの方針**：
  - 最も単純なのは**ポーリング**：`LogWatcher` の中で、`log_dir` の下の `*.jsonl`・`subagents/agent-*.meta.json` の更新時刻・サイズを 0.2〜0.5 秒ごとに見て、変わったパスを `_queue` に入れる。`LogReader.feed` はパスを受け取って「増えた分」を読む作りなので、見張り側だけの差し替えで済む見込み。スレッドを使わず `poll` の中で見てもよい（描画のループを止めない程度の軽さに）。
  - macOS で fswatch、Windows で `ReadDirectoryChangesW`（`watchdog` など）も候補。ただし**新しい依存を増やすかは人間に確認**する。
  - `_command` は、見張るフォルダがまだ無いとき親（`~/.claude/projects`）を見張る。ポーリングでも同じ状況（作業フォルダ初回）を扱うこと。
  - `~/.claude/projects` の場所自体が OS で違わないか（`Path.home()` 基準）は未確認。

### 2.3 tmux（capture-pane・send-keys）

- **何に使っているか**：Claude Code を動かす端末の役。キー送信・貼り付け・画面の読み取りに使う。
- **どこにあるか**：`pca_bridge.py` の `TmuxControl`（約 97 行）。
  - 起動 `start`（約 138 行）：`new-session -d -s <名前> -x 98 -y 40 -c <作業フォルダ> <claude のコマンド>`、続けて `set-option window-size manual`・`resize-window`。
  - 送信：`send_keys`（キー名）、`send_literal`（`send-keys -l`）、`send_prompt`（`load-buffer`＋`paste-buffer -p`＋`Enter`。bracketed paste で改行を含む文を 1 回で送る）、`send_escape`。
  - 読み取り：`capture`（`capture-pane -p`）。存在確認 `exists`（`has-session`）、終了 `stop`（`kill-session`）。
  - コマンドウィンドウ側のキー表 `SLASH_KEYS`（`pyxelcube_agents.py` 約 524 行）が Pyxel のキーを tmux のキー名（`Up`・`Enter`・`BSpace`・`PPage` など）に変える。
- **置き換えの方針**：
  - macOS：tmux は Homebrew などで入れられるので、そのまま使える見込み。まず `TmuxControl` を変えずに動かしてみて、`capture-pane` の出力の違い（折り返し・罫線）を見る。
  - Windows：tmux はネイティブでは動かない。**WSL（Windows 上の Linux）の中で Claude Code と tmux を動かし、本体だけ Windows で動かす**案と、すべて WSL で動かす案（Pyxel の窓を出せるかは環境次第）がある。前者は、`pca_bridge.py` 約 119 行が `[self.tmux, *args]` で tmux を 1 つの文字列として呼んでいるので、`["wsl", "tmux"]` のようなリストを前置きする形への改造と、`-c` に渡す作業フォルダのパス（約 155 行）を WSL のパスに変える変換が要る。そのうえで、会話ログの場所（WSL 側の `~/.claude`）と許可のソケット（WSL と Windows の間は TCP が現実的。ただし WSL 側から Windows の 127.0.0.1 へ届くかは WSL の通信設定で変わる。2.1 参照）を合わせる必要がある。いずれも未確認。
  - tmux を使わない作り（Claude Code を直接子プロセスにして疑似端末で動かす）は、`TmuxControl` と同じメソッド（`start`・`exists`・`stop`・`send_*`・`capture`）を持つ別クラスを書き、`Bridge` に差し込む形が自然。ただし画面の読み取り（3 章）は仮想端末の描画結果が必要になり、大きな改造になる。
  - `TmuxControl` は `run` を差し替えられる（テストの偽物用）。置き換えるときも、この口を残すとテストを流用しやすい。

### 2.4 入力欄と仮想ターミナル、日本語入力（いちばん頑張りどころ）

OS ごとに仕組みが大きく違う。ここが最も壊れやすく、作者の環境（Raspberry Pi OS ＋ fcitx5 ＋ mozc）でしか確かめていない。

**2026-12-10 の変更（仕様書 5-12）**：変換中の文字を SDL から直接受け取る部品ができた（2.7）。部品から変換中の文字が一度でも届いたあとは、下の「キーの届き方からの推測」はやめて、届いた文字が空でないかで決める。また、右上の「変換中」の札はなくなり、変換中の文字は入力欄に下線付きで出る。「あ」「A」の札は、切り替えの部品（fcitx5）があるときは部品から読み、クリックで切り替える。下の推測は、部品が使えない環境（2.7 の予備の部品になる場合）と、部品から最初の文字が届くまでの間に使う。下の「表示」の項の「変換中の札」は、古い版の説明である。

- **入力欄**：`App._update_mode_keys`（`pyxelcube_agents.py` 約 3005 行）。WALK（3D の操作）と PROMPT（文字入力）の 2 モード。`pyxel.input_text` で届いた文字を `input_buf` に足し、Enter で `_send_input`（約 3094 行）。Ctrl+J で改行、Backspace、Esc（中断の送信）もここ。
- **日本語の「変換中」の推測**：今の実装は、日本語入力ソフト（fcitx5 など）の状態を OS に問い合わせているわけではない。**キーの届き方から推測している。** 該当コードと定数は次のとおり。
  - 定数（約 286〜296 行）：`IME_GRACE_FRAMES`=1、`IME_ENTER_WAIT`=2、`IME_PRINTABLE_KEYS`（英字・数字・マイナス）。上のコメントに、作者の実機で分かった事実が書いてある（日本語入力オンのとき、英字キーを押しても `pyxel.input_text` に文字が来ない／確定の Enter の次のフレームに確定した文字が届く／変換中の Enter・Backspace・Esc は Pyxel にも届く）。
  - 状態（`App.__init__` 約 2725〜2729 行）：`ime_composing`（変換中と推測しているか）、`_ime_wait_text`、`_pending_enter`、`ime_state`（`"?"`・`"あ"`・`"A"`）。
  - 推測の本体（`_update_mode_keys` 内）：①英字キーを押したのに `input_text` が空なら、`IME_GRACE_FRAMES` フレーム待ち、それでも来なければ `ime_composing=True`。②文字が届いたら変換は終わり（`ime_composing=False`）。③Enter は変換中なら送らず、そうでなければ `IME_ENTER_WAIT` フレーム待ってから送る（確定の文字が来たら送信を取り消す）。④変換中の Backspace・Ctrl+J は何もしない。変換中（または待っている間）の Esc は、変換の取り消しとみなし、`ime_composing=False`・`_ime_wait_text=0`・`ime_state="あ"` にする（約 3079〜3083 行。Claude Code への中断は送らない）。⑤`ime_state` の「あ」「A」の切り替えは **Shift＋Ctrl を押したら入れ替える**という、作者の環境の設定に合わせた決め打ち。
  - 表示：`_draw_ui`（約 5661 行）の「あ」「A」の札と、変換中の札（`t("ime_converting")`、`COMPOSING_LABEL_RIGHT`、`_composing_label_pos` 約 5712 行。**この札は 2026-12-10 になくした。上の注記と 2.7 を見る**。本体の描画からは消え、`pca_i18n.py` の文言 `ime_converting` だけが残っている）。
  - コマンドウィンドウ中は日本語を送らない：`_send_slash_keys`（約 3907 行）が `"!" <= ch <= "~"` の文字だけを tmux へ送る。
- **ほかの OS で壊れそうな点（方針）**：
  - 「日本語入力オンのとき英字キーで `input_text` が来ない」は、fcitx5 ＋ SDL の組み合わせで見た挙動。macOS の IME や Windows の IME は、SDL に「変換中の文字」を `SDL_TEXTEDITING` として渡し、確定時に `SDL_TEXTINPUT` で渡すのが一般的。ただし Pyxel の `input_text` にどう見えるかは**未確認**。実機で次を調べてから推測の式を直す：英字キーを押したフレームに `input_text` が来るか、確定の Enter のフレームとの前後関係、変換中の Enter・Esc・Backspace が Pyxel にも届くか。
  - 作者の環境の切り替えキー（Shift＋Ctrl）は、OS が変われば違う（macOS の「英数」「かな」キー、Windows の半角/全角など）。`ime_state` の札が間違っても、動作には響かず、札の表示だけが合わなくなる作り。直すか、札を消すかは人間に確認する。
  - 作業を安全に進める順序：まず `IME_*` の挙動を観察する小さなスクリプト（キーと `input_text` のフレームごとのログ）を別に書いて実機で確かめ、そのあと `_update_mode_keys` を直す。推測が外れると「Enter で送れない」「変換中に送ってしまう」が起きる。
- **仮想ターミナル（コマンドウィンドウ）**：`/` で始まる文を送ると開く窓で、tmux の画面をそのまま見せる。`App._open_slash`（約 3869 行）、`_update_slash`・`_read_slash`（約 3893・3932 行）、`_draw_slash`（約 4050 行）、`_slash_result_lines`（約 2641 行、画面の `❯` 行以降だけを取り出す）。キーを tmux へ流す `SLASH_KEYS`。文字は `GLYPH_SUBSTITUTES` で `❯`・`⎿`・罫線などを代わりの字にして描く。tmux を別の端末部品に替えるときは、`capture` が返す文字列の形（行ごと・空白の扱い）を同じにすれば、ここは変えずに済む見込み。

### 2.5 パス・python3 コマンド・フォントの場所

- **`python3` コマンド**：hook を `python3 -I` で動かす（`hook_settings_json`、約 51 行）。PATH に `python3` が無い OS では動かない。起動中の Python の絶対パス（`sys.executable`）を使う案がある（`-I` は他のフォルダの `.py` を拾わないための隔離なので残す）。`shlex.quote` は POSIX 向けなので、Windows では引用符の付け方を変える。テスト `test_pca_perm_hook.py` が `python3 -I` で hook を起動する（約 143 行）ので同時に直す。
- **`~`（ホーム）と `.claude`**：会話ログ（`project_log_dir`）、利用制限の JSON の既定（`pyxelcube_agents.toml` の `json_path`）が `~` 基準。
- **作業フォルダの既定**：`DEFAULT_PCA_WORKDIR`（`pyxelcube_agents.py` 約 428 行）は本体と同じフォルダの `pca_work`。
- **記録の追記先**：hook の `LOG_PATH`（`pca_perm_hook.py` 約 36 行）は本体と同じフォルダの `pca_hook_log.jsonl`。読み取り専用の場所に置くと書けない（hook は失敗を無視する作り）。
- **フォント**：`UI_FONT_PATH`（約 262 行）。Pyxel の配布形態（pip の wheel）に `examples/assets/PixelMplus12-Regular.ttf` が入っている前提。入っていない版では、フォントのファイルを別に用意して、ここを差し替える（ライセンスと謝辞は 6 章）。
- **`pca_bridge.py` の `DEFAULT_WORKDIR`（約 28 行）**：`TmuxControl` の引数の既定値だけ。本体は `Bridge(workdir, session, ...)` に作業フォルダを必ず渡すので、実際には使われない。移植のときは、環境依存の絶対パスが残っていないか `grep -n "/home/" *.py` で確かめること。
- **ウィンドウ**：`OFFICE_SCREEN_W`×`OFFICE_SCREEN_H`=640×500、倍率 `OFFICE_DISPLAY_SCALE`=2（約 258〜260 行）。小さな画面では倍率を下げる。

### 2.6 その他の相違点（コードを読んで見つけたもの。どれも未確認）

- **言語の判定**：`pca_i18n.py` の `detect_lang`（約 237〜245 行）は環境変数 `LC_ALL`→`LC_MESSAGES`→`LANG` の順に見て、`ja` で始まれば日本語、それ以外は英語にする。Windows では、ふつうこれらの環境変数が無いので、日本語の Windows でも英語表示になる見込み。回避は `--lang ja`。直すなら、`locale` モジュールなどで OS の表示言語を見る案がある。README の「`--lang`」の説明も合わせて直す。
- **修飾キー**：Ctrl を決め打ちしている。`_ctrl_held`（`pyxelcube_agents.py` 約 2997〜2999 行、`KEY_LCTRL`・`KEY_RCTRL`）、`_prompt_exit_pressed`（約 3001〜3003 行、Ctrl+E）、日本語入力の「あ」「A」の札（約 3033〜3035 行、Shift＋Ctrl）、Ctrl+J の改行（約 3061 行）。洗い出しは `grep -n "KEY_LCTRL\|KEY_RCTRL\|_ctrl_held\|KEY_LSHIFT" pyxelcube_agents.py`。操作を Ctrl 以外に変えるなら、`_ctrl_held` 1 か所に集めて直すのが近道。Mac の Cmd に当たるキーは、このリポジトリの Pyxel 3.0.3 で `dir(pyxel)` を調べて、`KEY_LGUI`・`KEY_RGUI`・`KEY_GUI` があることを確かめた（実際に Cmd を押して届くかは未確認）。Cmd にするか Ctrl のままにするかは、人間に聞く。README の「基本の操作」（Ctrl+E・Ctrl+J）も合わせて直す。
- **起動コマンドの書き方**：`claude_command`（約 70〜76 行）は `PCA_LANG=ja claude --settings '<JSON>'` の形で、環境変数の前置きと `shlex.quote` は POSIX のシェル（tmux の中の `sh`）向け。tmux を使わない作りや Windows のシェルでは使えない。環境変数は `subprocess` の `env` 引数で渡し、引数は文字列にせず一覧で渡す形に替える案。
- **窓の大きさ**：`OFFICE_SCREEN_W`×`OFFICE_SCREEN_H`=640×500、`OFFICE_DISPLAY_SCALE`=2（約 258〜260 行）で、窓は 1280×1000。macOS の高解像度の画面や小さな画面での見え方は未確認。合わなければ倍率を下げる。
- **ソケットの `select` と `MSG_PEEK`**：`PermServer.is_closed`（約 2538〜2548 行）が、`select.select` と `recv(1, socket.MSG_PEEK)` で相手が閉じたかを調べる。ソケットの種類を TCP やファイルのソケットに替えても同じ意味で動くか、Windows では特に確かめる（`select` は Windows ではソケットだけに使える）。
- **終了の後始末**：`atexit.register(self._atexit_shutdown)`（約 3218 行）で、窓の × で閉じたときも引き継ぎメモを待ってから tmux を閉じる。窓を閉じたときにこの後始末が走るかは OS・起動の仕方で違いうる（未確認）。確かめるときは、本物の Claude Code を動かすので人間の了解を得る。
- **パスの区切り**：本体はほぼ `pathlib.Path` で組み立てている。ただし `project_log_dir`（`pca_bridge.py` 約 217 行）の名前の規則、`_perm_cwd_ok`（約 3708 行、`Path.resolve().is_relative_to`）での作業フォルダの比べ方は、ドライブ名・大文字小文字の違う Windows で意図どおりか未確認。

### 2.7 日本語入力とクリップボードの部品（`pca_ime.py`。2026-12-10 の作り）

仕様は仕様書の 5-12。OS ごとに違う部分を、差し替えられる 3 つの部品に分けてある。本体（`pyxelcube_agents.py`）は部品の「約束」（`Protocol`）だけを使い、どの部品かは知らない。

- **何に使っているか**：変換中の文字を入力欄に下線付きで描く／候補窓を入力欄のカーソルの近くに出す／入力欄左上の「あ」「A」の札のクリックで日本語・英語を切り替える／Ctrl+V の貼り付け／クリップボードウインドウの「コピー」（4.3）。
- **3 つの部品と、今ある実装**（`pca_ime.py`）：

| 部品（約束） | 持つもの | 今の実装 | 使えないときの予備 |
|---|---|---|---|
| `PreeditSource`（変換中の文字） | `name`・`preedit()`（変換中の文字。無ければ空文字）・`preedit_cursor()`（その中のカーソル位置）・`set_cursor_rect(x, y, w, h)`（候補窓の位置。Pyxel の画面座標）・`close()` | `SdlPreedit`：`SDL_AddEventWatch` で `SDL_TEXTEDITING`（0x302）と `SDL_TEXTEDITING_EXT`（0x305）を受ける。`set_cursor_rect` は画面座標を窓の座標に直し、**変わったときだけ** `SDL_SetTextInputRect` を呼ぶ | `NullPreedit`（常に空） |
| `ImeSwitcher`（日本語/英語） | `name`・`can_toggle`・`state(now)`・`refresh()`・`toggle()` | `Fcitx5RemoteSwitcher`：`fcitx5-remote -n` の名前が `keyboard-` で始まれば `"A"`、それ以外は `"あ"`、読めなければ `"?"`。`-t` で切り替える。`state` は `STATE_POLL_SEC`（1 秒）ごとに聞き直す。応答待ちは `REMOTE_TIMEOUT_SEC`（0.5 秒） | `NullSwitcher`（`can_toggle` が `False`、状態は `"?"`） |
| `Clipboard` | `name`・`get_text()`・`set_text(text)`（成功したら `True`） | `SdlClipboard`：`SDL_GetClipboardText`・`SDL_SetClipboardText` | `MemoryClipboard`（アプリの中だけで覚える。OS のクリップボードとは共有しない） |

- **部品を増やす方法**：`PREEDIT_BACKENDS`・`SWITCHER_BACKENDS`・`CLIPBOARD_BACKENDS`（`pca_ime.py` の「部品の選び方」）の一覧に、**関数を 1 つ足すだけ**。各要素は `(sdl, screen_w, screen_h)` を受け取り、部品か `None`（その環境では使えない）を返す。例：`lambda sdl, w, h: MySwitcher() if MySwitcher.available() else None`。
- **選び方**（`create_ime_kit`）：一覧を先頭から順に試し、**最初に作れた部品**を使う。作る途中で例外が出たら、その部品は飛ばして次へ。どれも作れなければ予備の部品。環境変数 `PCA_IME=off` なら、SDL も fcitx5 も見ず、予備の 3 つ（`NullPreedit`・`NullSwitcher`・`MemoryClipboard`）にする（テストが使う。5 章）。
- **SDL の扱い**：
  - `pca_ime.setup_env()` は **`pyxel.init` の前**に呼ぶ（`SDL_IME_SUPPORT_EXTENDED_TEXT=1` を入れ、長い変換中の文字が 31 バイトで切れないようにする）。`create_ime_kit` は **`pyxel.init` のあと**に呼ぶ（どちらも `App.__init__`、約 2720・2734 行）。
  - `load_sdl` は、`sdl_candidates()` の名前（Linux は `libSDL2-2.0.so.0` と Pyxel の `libs` の中、Windows は `SDL2.dll`、macOS は `libSDL2-2.0.0.dylib` など）を順に `ctypes.CDLL` で読み、`SDL_WasInit(SDL_INIT_VIDEO)` が 0 でないものだけを使う。**0 でなければ「Pyxel と同じ SDL」**（映像がすでに初期化されている）で、変換中の文字のイベントもクリップボードも Pyxel の窓のものになる。0 なら別の SDL を読んだだけなので、使わず `None`（＝ SDL を使う部品は作られず、予備になる）。
  - 作者の環境の実験（仕様書 5-12）：Pyxel 3.0.3 は OS の SDL2 を共有しており、同じプロセスから同じ SDL を呼べる。SDL は fcitx5 と D-Bus で話す。
- **本体側のつながり**（`pyxelcube_agents.py`、約行）：
  - `App._update_ime_backend`（約 3170 行）：毎フレーム、`preedit()` が空でなければ `_preedit_seen=True`。切り替えの部品が `can_toggle` なら `ime_state` を部品から読む。
  - `_update_mode_keys` の中（約 3100 行）：`_preedit_seen` が True のあとは、変換中かを「`preedit()` が空でない、または終わって `IME_END_GRACE_FRAMES`（2）フレーム以内」で決める（確定の Enter・取り消しの Esc・Backspace を送信・中断・削除にしないため）。`_preedit_seen` が False のあいだは 2.4 の推測。Ctrl+V は `sanitize_paste`（改行を `\n` にそろえ、タブは空白 4 つ、制御文字は捨てる）を通し、`PASTE_MAX_CHARS`（20000、約 295 行）で切って入力の末尾に足す。
  - 候補窓の位置（約 2936 行）：PROMPT の間、入力欄のカーソルの位置で `set_cursor_rect` を呼ぶ。
  - 「あ」「A」の札のクリック（約 5836 行）：PROMPT にして、`can_toggle` なら `toggle()`、成功したら `refresh()` で札を更新する。
  - 変換中の文字の描画（約 5920〜5995 行）：入力の末尾に下線付きで差し込み、変換中のカーソル位置に縦線を出す。`input_buf` は変えない。

#### 別の OS へ移すときの手順（見立て。実機では未確認）

1. 人間に OS・日本語入力ソフトを聞く（2.0 の最初の一歩と同じ）。
2. **変換中の文字とクリップボードは、SDL に届く OS ならそのまま動く見込み（未確認）**。`sdl_candidates` に Windows・macOS の SDL の名前はすでに入っているが、その OS の Pyxel が SDL をどこに置くか、`SDL_WasInit` が 0 以外になるかは確かめていない。確かめ方：`PCA_IME` を付けずに `--no-claude` で起動し、PROMPT で日本語を打って下線付きの文字が出るか、Ctrl+V・「コピー」が OS のクリップボードと行き来するかを、**人間に実機で**見てもらう。出ない・動かないときは、`load_sdl` が `None` を返していないか（名前の候補が合っているか）から調べる。
3. **切り替えの部品は fcitx5 専用**（`Fcitx5RemoteSwitcher`）。ibus（Linux）・Windows・Mac では、新しい `ImeSwitcher` を作って `SWITCHER_BACKENDS` に足す。部品が持つもの：
   - `name`：部品の名前（文字列）
   - `can_toggle`：切り替えができるなら `True`
   - `state(now)`：今の状態を `"あ"`・`"A"`・`"?"` で返す。`now` は `time.monotonic()` の値。毎フレーム呼ばれるので、聞き直すのは一定間隔（今は 1 秒）にして、あいだは前の答えを返す
   - `refresh()`：今すぐ聞き直して返す（クリックの直後に呼ばれる）
   - `toggle()`：日本語と英語を切り替える。成功したら `True`（本体は、`True` のときだけ `refresh()` で札を直す）
   - 実装の案（どれも未確認）：ibus なら `ibus engine` コマンド（引数なしで今のエンジン名を出し、引数でエンジンを変えられる）を使う。Windows・Mac は OS の入力ソースの API を `ctypes` で呼ぶか、OS のコマンドを使う。新しい依存を増やすかは人間に確認する。`available()` のように「その環境で使えるか」を返すものを作り、使えなければ `None` を返す形にすると、一覧の先頭に足しても他の環境を壊さない。
4. **部品が無い環境でも動く**：切り替えの部品が無ければ `NullSwitcher` になり、札は 2.4 の推測（Shift＋Ctrl の決め打ち）で表示される。札を押しても何も切り替わらない（`can_toggle` が `False`）。変換中の文字の部品が無ければ `NullPreedit` になり、変換中かどうかは 2.4 の推測（仕様書 5-5）になる。クリップボードの部品が無ければ `MemoryClipboard` になり、コピーと貼り付けがこのアプリの中だけで行き来する。どれも動作は止まらない。
5. 札の表示が OS の実際の状態と合わなくなるのは、動作には響かない。直すか、札を消すかは人間に確認する（2.4 と同じ）。
6. テスト：新しい部品の単体テストを `test_pca_ime.py` に足す（偽の `run` や偽の SDL を渡す書き方に合わせる。5 章）。完了にするのは、人間が実機で確かめてから。

## 3. Claude Code の版が変わったら見直すところ

このツールは Claude Code の**画面の英語の文字列**と、**会話ログ（JSONL）・hook の JSON の形**に頼っている。確かめた Claude Code の版は **2.1.330**。版が変わって表示が変わったら、次を見直す。Claude Code 2.1.330 では、language 設定や OS の言語を日本語にしても、画面は英語のままだった（作者が実物で確認。変わるのは Claude の返事と許可画面の説明文だけ）。画面が翻訳される版では、許可・利用制限・モデルの表示が動かなくなるおそれがある。

### 3.1 画面の文字列（tmux の `capture-pane` の結果を読んでいる箇所）

次の一覧は `grep -n 'Do you want to\|Esc to\|Current \|Resets\|% used\|with .* effort\|Set model\|Kept model\|Set effort\|❯' pyxelcube_agents.py pca_bridge.py` と、`re.compile` の全件の確認で拾った（網羅の手順は 3.4）。

| 文字列・パターン | ファイル：定数・関数（約行） | 用途 |
|---|---|---|
| `"Do you want to"` かつ `"Esc to cancel"` | `pca_bridge.py`：`Bridge.permission_screen_open`（約 701〜709 行） | tmux に許可の画面が出ているかの判定。出ているなら、ツールからの送信を止める（`App._tmux_shows_permission` 約 3680 行、`_perm_block_send` 約 3692 行が使う） |
| `"Current session"`・`"Current week"` | `pyxelcube_agents.py`：`_parse_usage`（約 874〜898 行） | `/usage` の画面から、5 時間・週間の利用制限の見出しを探す。見出しの次の行から「% used」を探す |
| `"Current "`（前方一致で次の見出しの判定） | 同上（約 887 行） | 次の見出しに入ったら探すのをやめる |
| `USAGE_PCT_RE` = `(\d+(?:\.\d+)?)% used` | 同：定数（約 372 行）、`_parse_usage` | 使った割合（%）の取り出し |
| `"Resets"` | 同：`_parse_usage`（約 893 行） | 次のリセット時刻の行（表示には使わない） |
| `"Esc to"` | 同：`_usage_step`（約 3591・3617 行）、`_read_slash`（約 3950 行） | `/usage` の画面・コマンドウィンドウのパネルが出ているか。案内が消えたら閉じたとみなす |
| `STATE_RE` = `(Opus\|Sonnet\|Fable\|Haiku) (\d+(?:\.\d+)?)(?: with (\w+) effort)?` | 同：定数（約 480 行）、`_read_state_screen`（約 4088 行） | 画面の状態の行（例：`Opus 5.5 with medium effort`）から今のモデルと effort を読む。モデルの種類を増やす・名前が変わるときはここ |
| `STATE_DEFAULT_EFFORT` = `"medium"` | 同：定数（約 483 行） | 画面に `with ... effort` が無いときの既定 |
| `"❯ " + 送った文`（行頭）と、`─` だけの行 | 同：`_slash_result_lines`（約 2641〜2660 行） | コマンドウィンドウで、送った文の次から入力欄の上の罫線の手前までを結果として切り出す。`❯` の後ろが改行させない空白（`\xa0`）になっている点にも対応済み |
| `MENU_MODEL_CHOICES`（`"Opus 5.5"`、`"claude-opus-5-5"` など）・`MENU_EFFORT_CHOICES` | 同：定数（約 485〜498 行） | `/model`・`/effort` のメニューの選択肢（画面を読むのではなく、送る引数）。新しいモデルが出たらここへ足す |

### 3.2 会話ログに出る文字列（`/model`・`/effort` の結果。画面ではなく JSONL の中身）

| パターン | 場所 | 用途 |
|---|---|---|
| `SET_MODEL_RE` = `(?:Set model to\|Kept model as) \`([^\`]+)\`` | `pyxelcube_agents.py` 約 481 行、`App._note_state`（約 4079 行） | `/model` の結果から今のモデルを覚える |
| `SET_EFFORT_RE` = `Set effort level to (\w+)` | 約 482 行、`_note_state` | `/effort` の結果から今の effort を覚える |

### 3.3 画面の文字列ではないが、版で変わりうる形

- **会話ログ（JSONL）の形**：`pca_bridge.py` の `_parse_main_line`（約 291 行）が、行の `type`（`user`・`assistant`・`system`）、`isSidechain`・`isMeta`、`message.content`（文字列かリストか）、ブロックの `tool_use`・`text`、`system` の `subtype == "turn_duration"`（返事 1 回の終わり）を読む。`prompt_display`（約 260 行）と `_CMD_NAME_RE`・`_CMD_ARGS_RE`・`_LOCAL_OUT_RE`・`_TASK_RE`・`_SUMMARY_RE`・`_STATUS_RE`・`_TAG_RE`（約 251〜257 行）は、ログの中のタグ（`<command-name>`・`<local-command-stdout>`・`<task-notification>` など）を読んで画面に見せる形にする。
- **サブエージェントのログ**：`<作業フォルダの記録>/<セッション>/subagents/agent-*.jsonl` と `agent-*.meta.json`（`LogReader` のクラスは約 336 行〜、この読みは約 382〜513 行）。`meta.json` の `agentType`・`description`・`model`・`finished` を読む。フォルダ構成や名前（`SUBAGENT_PREFIX`="agent-"）が変わると、サブエージェントが出入りしなくなる。
- **道具の名前**：`App._on_event`（約 4498 行、約 4530 行）は道具の名前が `"Agent"` のとき「サブエージェント」と表示する。名前が変わったらここ。
- **hook の入力と出力**：入力の項目 `tool_name`・`tool_input`・`session_id`・`transcript_path`・`cwd`・`permission_suggestions`（`pca_perm_hook.py` の `ask_permission`、約 111 行）、通知の `notification_type`（`permission_prompt` を本体が見る、`pyxelcube_agents.py` 約 3733 行）。出力は `decision_output`（約 169 行）の `hookSpecificOutput`（`hookEventName`: `PermissionRequest`、`decision`: `behavior`＝allow/deny、`updatedPermissions`）。「いつも許可」の案の読み方は `_suggestion_rows`（約 2581 行）で、`setMode`・`addRules`・`addDirectories` と `destination`（`localSettings`・`projectSettings`・`userSettings`・`session`）を扱う。
- **`--settings`・hook の仕様そのもの**：`claude_command`（約 70 行）。引数の形が変わったら tmux の起動が失敗する。
- **キー操作**：許可画面や `/usage` の画面を閉じるのに Escape を送っている（`_usage_step`）。画面の閉じ方が変わったら見直す。

### 3.4 一覧の網羅のしかた（版上げのときはこの手順を繰り返す）

1. `grep -n 'Do you want to\|Esc to\|Current \|Resets\|% used\|effort\|Set model\|Kept model\|Opus\|Sonnet\|Haiku\|Fable\|❯\|─' pyxelcube_agents.py pca_bridge.py`
2. `grep -n 're\.compile\|re\.search\|re\.match\|startswith(\|endswith(\|" in line\|" in text' pyxelcube_agents.py pca_bridge.py pca_perm_hook.py`
3. 本物の Claude Code の画面を `tmux capture-pane -p -t <セッション名>` で取り、許可の画面・`/usage`・状態の行の実物と、上の表の文字列を見比べる。
4. `grep -n "2.1.330" README.md README.en.md pca_bridge.py pyxelcube_agents.py` で、確かめた版を書いてある場所を探し、新しい版で確かめたら書き換える（確かめていない版を「確かめた」と書かない）。

## 4. 見た目・配置を変えたいとき

3D の寸法の単位は 100 単位＝1m。座標は x（左右）・y（高さ）・z（奥が負）。色は Pyxel の既定パレットの番号（0〜15）で、環境の見た目は `pyxel.colors` を使う `Shading`（`App._build_scene` 約 2824 行）で陰影を付ける。

### 4.1 どこで決めているか

| 変えたいもの | 場所（`pyxelcube_agents.py`、約行） |
|---|---|
| 配置全体（床・壁・机・席・うろつき範囲・カメラ・ズーム） | `Layout`（約 541 行）、`PROTO_LAYOUT`（約 591 行）、`OFFICE_LAYOUT`（約 607 行）、`LAYOUTS`（約 627 行）。新しい配置は `Layout` を作って `LAYOUTS` に登録し、`--layout` の選択肢（`parse_args`）に出す |
| 席の数・位置・向き・色 | `_office_seats`（約 572 行）。窓際 2 席（`WINDOW_DESK_XS`・`WINDOW_SEAT_Z`）＋島 4 つ×4 席（`ISLAND_CENTERS`・`ISLAND_DESK_OFFSETS`・`ISLAND_SEAT_OFFSET`）で合計 18。yaw 180 は +Z 向き、0 は −Z 向き |
| 机の位置 | `_office_desks`（約 563 行）。机と席は同じ番号で対になる（`_build_obstacles` が `len(desks) != len(seats)` なら `ValueError`）。机の寸法・色は `DESK_SIZE`・`DESK_COLOR` など（約 115〜125 行）、椅子は `CHAIR_*`（約 134〜138 行） |
| キャラクターの色 | `OFFICE_AGENT_COLORS`（約 312 行、10 色を席の順に繰り返す）、`_office_color`（約 558 行）。肌の色 `SKIN_COLOR`、人間（自分の分身）は `HUMAN_BODY_COLOR`・`HUMAN_SKIN_COLOR`（約 230〜231 行）。色は `AgentView(agent, color)`（約 2025 行）に渡る |
| キャラクターの形・大きさ | `BODY_SIZE`・`HEAD_SIZE`・`HIP_*`・`SHOULDER_*`・`*_LEN`・`*_THICK`（約 144〜159 行）、描画は `AgentView.on_draw`（約 2046 行）。人型は箱の組み合わせ |
| 姿勢・動き | `Pose`（約 1356 行）、`stand_pose`・`walk_pose`・`sit_pose`・`drink_pose`・`shelf_pose`・`plant_pose`・`gesture_pose`（約 1393〜1500 行）。関節の角度の範囲 `SHOULDER_RANGE` など |
| 行動の仕組みと時間 | `Agent`（約 1505 行）。`WANDER`・`WORKING`・`GOING`・`AT_SPOT`・`RETURNING`・`LEAVING` の状態（約 83〜88 行）、`OUTING_*`・`ALONE_SEC`・`TALK_SEC`（約 176〜180 行）。App 側で動かすのは `_update_wanderers`・`_update_spot_groups`・`_update_talk`（約 5058〜5123 行） |
| 目的地（コーヒー・書棚・植木） | `Spot`（約 631 行）、`_office_spots`（約 643 行）、`OFFICE_SPOTS`。立つ場所は `SPOT_*_CENTER`・`SPOT_*_SLOTS`（約 198〜208 行）。種類は `KIND_COFFEE`・`KIND_SHELF`・`KIND_PLANT`。くじの重みは `SPOT_WEIGHT_*`（約 186〜188 行）。予約は `SpotManager`（約 1282 行） |
| 家具・小物の形と色 | 描画は `OfficeRoot.on_draw`（約 2141 行）と `_draw_props`（約 2242 行）。寸法・色は `BOOKSHELF_*`・`BOOK_*`（約 375〜383 行）、`PLANT_*`（約 384〜391 行）、`TABLE_*`・`COFFEE_*`（約 392〜405 行）、ドア `DOOR_*`（約 335〜348 行、`_draw_door` 約 2187 行）、掲示板と棒 `BOARD_*`・`BAR_*`・`FIVE_HOUR_BAR_*`・`WEEK_BAR_*`（約 351〜364 行、`_draw_board` 約 2203 行） |
| 壁・床 | `OFFICE_FLOOR_*`・`OFFICE_WALL_*`・`OFFICE_*_WALL_*`（約 306〜332 行）、`FLOOR_COLOR`。壁は `Layout.walls` |
| 当たり判定（家具を置いたら必ず足す） | `_build_obstacles`（約 727 行：机・椅子・壁・ドア・書棚・植木の長方形）、`_build_circles`（約 760 行：丸テーブル）。経路探索のマス目は `NavGrid`（約 976 行、`NAV_CELL`）がこの障害物から作る |
| カメラ | `OFFICE_CAMERA_EYE`（約 315 行）、`Layout.camera_eye`・`camera_target`・`zoom_min`・`zoom_max`、会話のカメラ `TALK_CAM_*`（約 246〜255 行） |
| 窓の大きさ・画面の部品の位置 | `OFFICE_SCREEN_W`・`H`・`OFFICE_DISPLAY_SCALE`（約 258〜260 行）、履歴・入力欄 `HISTORY_*`・`INPUT_*`（約 267〜279 行）、会話ダイアログ `DLG_*`（約 468〜474 行）、コマンドウィンドウ `SLASH_*`（約 502〜511 行）。描画は `_draw_ui`（約 5661 行）・`_draw_claude`（約 4677 行） |
| クリップボードウインドウ（履歴や返事の文をなぞって選び、コピーする窓） | 4.3 |
| 表示する文字 | `pca_i18n.py` の `MESSAGES`。キーごとに `"ja"`・`"en"` の両方を書く（片方だけだと言語によって `KeyError`）。言語を足すなら `LANGS` と `detect_lang`・`parse_args` の `--lang` を直す |
| 起動時のスプラッシュ | `pca_splash.py`（`Splash`、`TEXT_POWERED`、`PYXEL_LOGO`）。**Pyxel のロゴと「Powered by Pyxel」は残す**（6 章） |

注意点：
- 席の数を変えるなら、メインが 0 番、サブエージェントの席は `SUB_SLOT_FIRST`〜`SUB_SLOT_END`（約 425〜426 行、既定は 2〜17 番。`SUB_SLOT_END` はその手前まで）。`--agents` の上限は席の数。名前は席の番号から `chr(ord("A") + i)` で付く（約 2833 行）。
- 動く範囲の座標（`OFFICE_WANDER_X`・`OFFICE_WANDER_Z`、`SPOT_*`、`HUMAN_START`、`PARK_X`）は、床や壁の大きさとつながっている。壁を動かしたら、うろつき範囲・出入口（`DOOR_*`、`PARK_X`、`ENTER_INSIDE_X`）・目的地・当たり判定を一緒に確かめる。
- 家具や席を変えたら、経路探索の失敗（人が壁に引っかかる）と、立つ場所が家具に埋まっていないかを、`--no-claude` で長めに眺めて確かめる。

### 4.2 レイアウト編集の機能は無い（余白として残している）

配置はコードの定数と関数で決めており、画面上で家具や席を動かす編集機能は作っていない。作るなら次の方針が自然。

- **データを外へ出す**：`Layout`（席・机・壁）と `OFFICE_SPOTS`（目的地）、家具の位置を、`pyxelcube_agents.toml`（または新しい設定ファイル）から読めるようにする。`load_rate_settings`（約 853 行）が toml を読む既存の例。読んだ値から `Layout`・`Spot`・家具の一覧を組み立て、`LAYOUTS` に登録する。
- **家具をデータにする**：今の `_draw_props` と `_build_obstacles` は書棚・植木・丸テーブルを個別の定数で扱っている。家具を「種類・位置・向き・大きさ・色」の一覧にして、描画と当たり判定が同じ一覧から作られるようにすると、編集機能が足しやすい。
- **編集用のモード**を足すなら、`MODE_WALK`・`MODE_PROMPT`（約 282 行）に並べる第 3 のモードとして、`_update_mode_keys`（約 3005 行）、`handle_click`（約 5260 行）、`screen_ray`・`floor_hit`（約 5291・5309 行。クリックを床の座標にする）を使う。変えたあと `NavGrid` の作り直しが必要。
- 保存形式を作ったら、読み込み失敗時は既定の配置に戻す（起動できなくなるのを防ぐ）。
- 変更したら、5 章のテストと、README・`docs/method_spec.md` の説明を直す。

### 4.3 クリップボードウインドウ（2026-12-10 の作り）

履歴の行や会話のダイアログの返事をクリックすると開く窓。文をなぞって範囲を選び、「コピー」で OS のクリップボードへ入れる（仕様は仕様書 5-12）。

- **計算と描画を分けてある**：
  - `pca_clipwin.py`：**Pyxel を使わない計算だけ**。`layout(text, cols, width)` が文を桁数で折り返して各行の `(start, end)` を返す。`ClipView(text, cols, rows_visible, width)` が、折り返し・スクロール・選択の状態と、マウスの位置から文字の位置を求める計算（`hit`・`press`・`drag`・`release`・`highlight_spans` など）を持つ。最初は全文が選ばれている。字の幅（半角 1・全角 2）は、呼び出し側が関数 `width(ch)` で渡す（本体は `_char_cols(font_safe(c, self.ui_codes))`）。
  - 描くのは本体の `App._draw_clip`（約 4530 行）。全部描いたあと、一番上に重ねる（約 6088 行）。選んだ範囲は `highlight_spans` の結果の位置に、背景の色（`CLIP_SEL_COLOR`）を塗って示す。
- **開く場所**（どちらも `App._open_clip(text)`、約 4440 行を呼ぶ。空白だけの文では開かない）：
  - 履歴欄の行のクリック（約 5857 行）：その行を含む**発言まるごと**。履歴は行ごとに発言の番号 `history_msg` を持ち、発言の元の文を `history_texts` に覚える。履歴の上限 `HISTORY_MAX` で古い行を捨てるとき、行が無くなった発言の文も捨てる。スクロールバーのクリックは今までどおり。
  - 会話のダイアログ（`_click_talk_dialog`、約 4409 行）の文字のクリック：そこに出ている**返事の全文**（`_talk_clip_text`、約 4429 行）。許可の依頼を出している間は開かない。
  - 別の場所から開きたいときは、その場所のクリックから `_open_clip(text)` を呼ぶだけでよい。
- **操作**（`_update_clip`、約 4450 行）：なぞって選ぶ／Shift＋クリックで範囲の終わりだけ動かす／窓の上下の外までなぞると自動でスクロール／ホイール・PageUp・PageDown・スクロールバー／Ctrl+A で全部選ぶ／「コピー」か Ctrl+C でコピー（`_clip_copy`、約 4497 行。`ime_kit.clipboard.set_text` に入れて窓を閉じ、履歴に灰色で「コピーしました（N 文字）」と出す。範囲が空なら何もしない）／Esc か「閉じる」で閉じる。窓が開いている間は、ほかの操作（歩く・入力欄・Claude Code への Esc）を受け付けない。Esc は中断を送らない。許可の依頼が来たら、次のフレームで閉じる。
- **定数**（`CLIP_*`、約 480〜490 行）：`CLIP_X`・`CLIP_Y`・`CLIP_W`・`CLIP_H`（窓の位置と大きさ。既定は 20・8・600・280）、`CLIP_BODY_X`・`CLIP_BODY_Y`（本文の左上）、`CLIP_COLS`・`CLIP_ROWS`（本文の桁数・行数。窓の大きさと `UI_CHAR_W`・`UI_LINE_H` などから計算される）、`CLIP_BTN_Y`（ボタンの行の y）、`CLIP_BG_COLOR`（背景の色）、`CLIP_SEL_COLOR`（選んだ範囲の背景の色）。窓の大きさを変えるときは `CLIP_X`〜`CLIP_H` を直せば、桁数・行数・ボタンの位置はついてくる。
- **文言**：`pca_i18n.py` の `clip_title`・`clip_copy`・`clip_close` など（日本語・英語の両方）。
- 直したら、`test_pca_clipwin.py`（折り返し・選択・スクロールの計算）と、`test_pyxelcube_agents.py` の 175〜186 番（操作）を流す。

## 5. 変えたあとの確認（テスト）

テストは 6 本。リポジトリのルートで、**Pyxel 3.0.3 を入れた venv の python** で実行する（Pyxel 3.0 の `pyxel.cube` が必要。Python 3.11 以上）。

```
<Pyxel 3.0.3 を入れた venv の python> test_pca_bridge.py
<Pyxel 3.0.3 を入れた venv の python> test_pca_perm_hook.py
<Pyxel 3.0.3 を入れた venv の python> test_pca_splash.py
<Pyxel 3.0.3 を入れた venv の python> test_pca_ime.py
<Pyxel 3.0.3 を入れた venv の python> test_pca_clipwin.py
<Pyxel 3.0.3 を入れた venv の python> test_pyxelcube_agents.py
```

| テスト | 内容 | 窓 | 時間の目安 |
|---|---|---|---|
| `test_pca_bridge.py` | `TmuxControl`（偽の `run` で、送るコマンドの形を確認）、`project_log_dir`、`LogReader`、`LogWatcher`（偽の `popen`）、`Bridge`、`permission_screen_open`、`prompt_display` | 出ない | 短い |
| `test_pca_perm_hook.py` | hook の「写し」（一時フォルダに作る）を、本物と同じ `python3 -I <フルパス>` で起動し、偽の待ち受け（`AF_UNIX`）と往復 | 出ない | 短い |
| `test_pca_splash.py` | スプラッシュ（`SDL_VIDEODRIVER=offscreen`） | 出ない | 短い |
| `test_pca_ime.py` | `pca_ime.py` の部品。偽の SDL・偽の `run` を渡し、本物の SDL・クリップボード・fcitx5 には触らない。`pyxel.init` も要らない | 出ない | 短い |
| `test_pca_clipwin.py` | `pca_clipwin.py` の折り返し・選択・スクロールの計算。Pyxel を使わない | 出ない | 短い |
| `test_pyxelcube_agents.py` | 本体の操作テスト（番号付き。キー入力・描画・移動・許可・会話ダイアログ・`--claude` の動き）。本物の tmux・claude・hook は使わない | **開く** | 6 本合わせて約 12 分で、そのほとんどを占める |

- **待ち時間の上限（timeout）は 1500 秒にする**。6 本合わせて約 12 分かかる。上限が短い道具で流すときは、背景で実行して終わりを待つか、1 本ずつ流す。
- **`test_pyxelcube_agents.py` は、先頭で環境変数 `PCA_IME=off` を入れる**（`os.environ.setdefault`）。日本語入力の部品を予備（`NullPreedit`・`NullSwitcher`・`MemoryClipboard`）にして、テストが本物の fcitx5 や OS のクリップボードに触らないようにするため。そのうえで、175〜186 番（日本語入力とクリップボード）は、偽の部品 `FakePreedit`・`FakeSwitcher`・`FakeClipboard`（同じファイルの中に定義）を `p_fake(ap, preedit=..., switcher=..., clipboard=...)` で `app.ime_kit` に差し込み、使い終わったら `p_unfake_all()` で戻す。部品を使う新しいテストも、この書き方に合わせる。
- 一時ファイルは `.test_tmp/` に作られる（消されずに残る）。場所は環境変数で変えられる：`PCA_BRIDGE_TEST_TMP`・`PCA_HOOK_TEST_TMP`・`OFFICE3D_TEST_TMP`。
- `test_pyxelcube_agents.py` は窓を開く。画面の出ない環境（SSH だけなど）では、仮想ディスプレイが要る（作者は実機のデスクトップで実行。仮想ディスプレイでの実行は未確認）。
- 結果は、末尾の件数と `NG:` の行で見る。落ちたら、落ちた番号の `check(...)` の文を読んで、仕様を変えた結果なのか確かめる。
- **移植のときに落ちるのが正常なテスト**：許可のソケット（`test_pca_perm_hook.py`、`test_pyxelcube_agents.py` の 146 番以降の `pm_*`・`AF_UNIX` を使う確認すべて。2.1 の grep で洗う）、`inotifywait` のコマンド列の確認（`test_pca_bridge.py` 約 796 行）、`python3 -I`（`test_pca_perm_hook.py` 約 143・452 行、`test_pyxelcube_agents.py` 170 番付近）。仕組みを置き換えたら、テストの期待値を同じ変更で直す。

### 5.1 フォルダ名・置き場所に依存するテスト（調べた結果）

テストの中でフォルダ名・作業フォルダのパスに依存して、フォルダを改名したりクローンの場所が違うと落ちる確認を、コードを読んで探した（実行はしていない）。

- **落ちる確認：`test_pyxelcube_agents.py` の 134 番の最後の確認（約 7114 行）**。`str(pyxelcube_agents.DEFAULT_PCA_WORKDIR).endswith("pyxelcube_agents/pca_work")`。`DEFAULT_PCA_WORKDIR` は本体のあるフォルダの下の `pca_work` なので、**本体のあるフォルダの名前が `pyxelcube_agents` でないと落ちる**。`git clone <URL> 別の名前`、GitHub の ZIP ダウンロード（`pyxelcube_agents-main` のような名前になる）、フォルダの改名で落ちる。この確認は「既定の作業フォルダが本体の隣の `pca_work` であること」を見たいので、`DEFAULT_PCA_WORKDIR == Path(pyxelcube_agents.__file__).resolve().with_name("pca_work")` のように、フォルダ名に依存しない形に直せる（直す場合は人間の了解を得る）。134 番の冒頭（約 7053 行以降）は `--claude` なしの状態の確認で、フォルダ名には依存していない。
- 落ちない（依存して見えるが、していない）：`test_pca_bridge.py` 約 211〜225 行の `project_log_dir` の確認は、固定の文字列（ホームの下の例のパスなど）を入力にして、出てくる名前を比べるだけ。`Path.home()` の下の `.claude/projects` という親の確認はあるが、本体の置き場所には依存しない。約 694〜1330 行の作業フォルダも、実在しない偽の名前で、実在を要求しない。
- 落ちない：`HOOK_PATH` は `Path(__file__)` から作られ、テストも `__file__` 基準（`test_pca_perm_hook.py` の `HERE`、`test_pca_bridge.py` の `sys.path`、`.test_tmp` の置き場所）。`pca_work` という名前は、`test_pyxelcube_agents.py` では一時の `TMP_DIR / "pca_work_claude"`・`pca_work_new_*` として自前で作るもので、実物の `pca_work` は使わない。170 番付近の `/tmp/x y/pca_perm_hook.py` は文字列の組み立てだけの確認。
- ほかに、テストは `UI_FONT_PATH`（Pyxel に同梱のフォント）が存在し、`pyxel.cube` が使えることを前提にする。
- 注意：`pca_work/` や `.test_tmp/` は、テストや起動で中身が増える作業用の場所。これらを元にして改造の判断をしない。

## 6. やってはいけないこと

1. **重要事項（README の「重要事項」1〜10）を消さない・弱めない。** 特に次の点は、利用者の安全に関わる。改造しても、README・画面の案内・この手引きに残す。
   - このツールは**本物の Claude Code を動かす**。ツールの中で「許可（Y）」「いつも許可（A を 2 回）」を選ぶと、Claude Code はその作業（ファイルの書き換え・コマンドの実行など）を**実際に行う**。「いつも許可」は、内容によっては作業フォルダの `.claude/settings.local.json` にルールが追加され、ツールを閉じても残る。
   - 引数なしで起動すると Claude Code とつなぐ状態で開く。つながずに見るだけなら `--no-claude`。
   - 利用制限を読むために `/usage` を送る・tmux の画面を読み取る・画面の英語の文字列を読んで動く、という動作。
   - `/exit`・`/quit` は入力欄から送れない（`BLOCKED_CMDS`）。終業（F1）の引き継ぎメモ。
   - 許可を受け取れるのは 1 台につき 1 つ。
   - 非公式のツールで Anthropic とは関係がない。**無保証**で、作者は責任を負わない。
   - 許可の既定が「安全側」になっている点を保つ：待ち受けが使えないとき・ツールが動いていないとき、hook は何も出さず、通常の許可画面が tmux に出る（`pca_perm_hook.py`）。作業フォルダの外の依頼は tmux に回す（`App._perm_cwd_ok`）。許可の待ちが切れたあとに Y が押せないようにしてある（`PERM_WAIT_SEC` < `WAIT_SEC`）。ここを緩めて「何も聞かずに許可する」方向へ変えない。
2. **ライセンス表示と謝辞を残す。** このリポジトリは **MIT License**（`LICENSE`。Copyright (c) 2026 withagridream）。ライセンス文と著作権表示を、コピーや派生物にも付ける。README の「謝辞」（英語版は Acknowledgements）の 3 件を消さない。
   - **Pyxel**（Takashi Kitao さん・MIT License）：基盤。`pca_splash.py` の Pyxel のロゴには Pyxel の MIT License が適用される（`PYXEL_LOGO` の出どころを示すコメントを残す）。
   - **Pixel Agents**（Pablo De Lucca さん・MIT License）：着想の元。コードと素材は流用していない。
   - **PixelMplus**（itouhiro さん）：画面の文字は Pyxel に同梱のフォント PixelMplus12 で表示している。フォントを差し替えたら、新しいフォントのライセンスの表示と謝辞を足す。
3. **確かめていないことを「確かめた」と書かない。** 動作を確かめたのは Raspberry Pi 5・Raspberry Pi OS（Debian 13 ARM64）、Claude Code 2.1.330、Python 3.13.5、Pyxel 3.0.3、tmux 3.5a だけ。ほかの OS・版で動かして確かめたら、確かめた範囲を README の「必要なもの」に書き足す。
4. **Claude Code の画面・設定を勝手に書き換えない。** 作業フォルダの `.claude/settings.local.json` や、ユーザーの `~/.claude` の設定を、このツールの都合で書き換える処理を足さない（今は hook を `--settings` で起動時に渡し、設定ファイルを触らない作りにしてある）。
5. **個人の情報を入れない。** ユーザー名・ホームの絶対パス・認証情報・会話ログの中身を、コード・テスト・README・記録に残さない。`pca_hook_log.jsonl` には許可の依頼の中身（実行しようとしたコマンドなど）が残るので、公開しない（`.gitignore` で除く）。
6. **ファイルの削除・上書きは、人間に確かめてから。** 特に `pca_work/`・`.test_tmp/`・`pca_hook_log.jsonl`・`*_before_*.py`（古い控え）には触らない。

## 7. 改造のあとに更新するもの（チェックリスト）

- [ ] 5 章の 6 本のテストが通る（落ちる理由が仕様の変更なら、期待値を直し、理由を説明する）
- [ ] README（日本語・英語）の「必要なもの」「引数」「重要事項」「確かめた環境」
- [ ] `docs/method_spec.md`（メソッド別の仕様書。行番号が古くなりやすいので、行番号ではなく名前で探す）
- [ ] `pca_i18n.py` の文言（日本語・英語の両方）
- [ ] `APP_VERSION`（`pyxelcube_agents.py` 約 47 行）と、README・テストの版の確認（テストに `1.0` を見る確認がある。約 10687 行）
- [ ] 6 章の重要事項・MIT の表示・謝辞が残っている
