# M21 検証レポート（Issue #55 / #61 / #63 対応）

対象ブランチ: `arena/b7f10cc2-llmsearch`（develop `5b6365f` から分岐）
日付: 2026-11-28
検証手法: **実行による検証**（主張ではなく実際のバイナリ出力）。実サイトには一切アクセスせず、
`127.0.0.1` ループバック HTTP スタブ（`reports/m21-evidence/server.py`）＋ 実バイナリのみ。

## 1. 検証環境

- ループバック スタブ: `127.0.0.1:8631` にバインド。エンドポイント:
  - `/search`: 10 件（タイトル 150 文字 / スニペット 180 文字、別々の `?i=N` href）。
  - `/docpage?i=N`: `NAVMARKER`（nav 内）と `MAINMARKER`（本文）を含む文書。固定の見出し構造
    （S1 h1 → S2 h2 / S3 h3 / S4 h2、S1 の子節は 3 件）。
  - `/missing`: 固定 404。
  - 全リクエストを `requests.log` に記録（リクエスト数・送信間隔の計測用）。
- 状態ディレクトリ: `reports/m21-evidence/st/<case>/`。ケースごとの設定:
  - `c3`: セッションクォータ `session.searches = 2`（`onExceed=warn`）、`c3d`: `session.searches = 10`（`onExceed=stop`）、
    `c6`: 2 エンジン `merge`（エンジン定義 `limits.minIntervalMs = 3000`、プロファイル `waitIntervalMs = 100`）、
    `c7c`: `document.extractMode = "whole"`、`c7d`: 同キー + `--extract-mode density`。
  - フィルタ `open`（`maxPerHost=10`、`diversity=false`。同梱 `default` は `maxPerHost=3` で
    ループバック 10 件の大半を隠すため、結果表示系ケースはこのフィルタを使う）。
- ドライバ: `reports/m21-evidence/driver.py <BEFORE|AFTER> <binary>`（CLI ケース c1〜c8 → `metrics-cli.json`）、
  `reports/m21-evidence/pty_c9.py <BEFORE|AFTER> <binary>`（対話モード c9、pty 経由で stdin、
  stdout / stderr を別パイプで捕捉 → `metrics-c9.json`）。
- BEFORE バイナリ: 修正前（develop `5b6365f`、v0.1.2）を再構築した `/tmp/llmsearch-m21-before`。
  `read --help` に `--extract-mode` が存在しないことを確認済み。
- AFTER バイナリ: 修正済み `target/debug/llmsearch`（`cargo build --locked` クリーン、`cargo test --locked`
  全 21 スイート green、`cargo clippy --locked --all-targets` 警告 0）。
- 生出力: `reports/m21-evidence/BEFORE/` / `AFTER/`（各ケースの rc / stdout / stderr）。

両バイナリは同一ドライバ・同一ループバックで実行し、**差分はバイナリのみ**。

## 2. BEFORE / AFTER 実行エビデンス

### 2.1 #55（設定の死フィールド・未実装挙動）

| # | 項目 | BEFORE（修正前） | AFTER（修正後） |
|---|---|---|---|
| #55-1 | 同じクエリの `search --json` 2 回（`requests.log` 差分） | **2 リクエスト**、キャッシュファイル 0 件 | **1 リクエスト**、`state/cache/search/` にエントリ 1 件 |
| #55-2 | `search --json` のタイトル / スニペット長さ（150 / 180 文字のヒット） | 150 / 180（**切り詰めなし**） | 100 / 120（`search.titleChars` / `snippetChars` 適用） |
| #55-3 | 2 エンジン merge（`limits.minIntervalMs=3000`、プロファイル 100 ms）の 2 リクエスト間隔 | **0.101 s**（エンジン上限を無視、`W2001 waited 98 ms`） | **3.001 s**（`W2001 waited 2997 ms`） |
| #55-4a | `read R1 --extract-mode whole` | rc=2（**clap: 未知のオプション**） | rc=0、NAVMARKER 含んで全文抽出 |
| #55-4b | `read R1 --extract-mode density` | rc=2 | rc=0、NAVMARKER 無し（density 抽出） |
| #55-4c | `read R1 --extract-mode bogus` | rc=2 | rc=1 `E1004 … expected density, readability, or whole (got bogus)` |
| #55-4d | 設定 `document.extractMode = "whole"` のみ | rc=0 だが **NAVMARKER 無し（キーを無視）** | rc=0、NAVMARKER 有り（キー反映） |
| #55-4e | キー `whole` + フラグ `--extract-mode density` | rc=2 | rc=0、NAVMARKER 無し（**フラグが優先**） |
| #55-5 | `read R1 --no-children --section S1` の `content` イベント / テキスト | `omittedChildren` **不在**、テキスト注記なし | `"omittedChildren":3`、テキストに `(3 child sections omitted)` |

- **#55-1**: `usecases::search` に検索結果キャッシュを追加。キーは `core::search::search_cache_key`
  （`schemaVersion|engineId|engineHash|query|position|count` の SHA-256 先頭 8 バイト、16 桁 16 進）、
  保存先は `state/cache/search/`（`ports::state::SearchCache` / `FsSearchCache`）。`cache.enabled` と
  `cache.searchResults`（**既定 `true`**）が共に有効で `ttlHours` 未経過のときのみ参照し、ヒット時は
  エンジン呼び出しを行わない。設定キーは `Settings` に既に存在したが未参照の死フィールドだった。
  ※ 設計書は既定 `false` と記述していたが、文書キャッシュ（`cache.enabled` 既定 `true`）と揃えて
  既定 `true` とし、仕様・設計書を揃えた。
- **#55-2**: title / snippet の切り詰めを `usecases::search` の正規化（`core::text::truncate_chars`）で行う
  ようにし、`--json` 出力・セッション保存・非対話出力・対話表示が同一の値を持つ。
- **#55-3**: エンジン定義の `limits.minIntervalMs` がデシリアライズのみに終わっていた。
  `usecases::search` のエンジン呼び出し前でネットワークプロファイルの `min_interval_ms` を上書きし、
  `core::http` の送信待機（`W2001` 付き）がエンジン上限を遵守する。
- **#55-4**: `ExtractMode`（`density` / `readability` / `whole`、既定 `density`）を `document.extractMode`
  設定キーとして追加し、`read` / `outline` に `--extract-mode` フラグを付加（指定時はフラグが設定キーを
  優先、1 回分メモリ上書きのみ）。従来は `usecases::document` が `Density` をハードコードしていた。
  不正値は `E1004`（許容値の提示）。
- **#55-5**: `SectionBody.omitted_children` を `read --json` の `content` イベント（`omittedChildren`）と
  テキスト出力の `(N child sections omitted)` 行として出力。また `Command::Read` の子節判定が
  `--children` を破棄して `context.includeChildren` を無視していたため、優先度
  `--no-children` > `--children` > `context.includeChildren` で判定するよう修正。
- **#55-6a/6b**（`min_section_chars` / `max_sessions`）はスコープ外（予約フィールドのまま）。
  `pendingSelections`（#55 の第 6 項目群）は実装: `read` / `outline` が結果識別子で取得する際に
  取得開始前にマークし、完了・失敗のいずれか後に外す（仕様 session-state.md §2.1）。

### 2.2 #61（クォータ判定・表示）

| # | 項目 | BEFORE（修正前） | AFTER（修正後） |
|---|---|---|---|
| #61-1 | 上限未達の `quota check --kind search --amount 1`（3 回、`onExceed=warn`） | **W5005 ×3（誤発火）**、rc=0 | W5005 **0**、rc=0、`Allowed: …` |
| #61-2 | `used+amount == limit`（2/2） | W5005（**誤発火**） | 警告なし（rc=0） |
| #61-3 | `limit < used+amount <= 2×limit`（3/2） | W5005 ×1 | W5005 ×1（**設計どおり**） |
| #61-4 | `used+amount > 2×limit`（5/4） | rc=5 `E5005` | rc=5 `E5005`（不変） |
| #61-5 | `onExceed=stop` の超過（11/10） | rc=5 `E5005` | rc=5 `E5005`（不変） |
| #61-6 | `quota check --kind read --amount 1000` | rc=1 **`E1002`（未知の kind）** | rc=0 `Allowed: chars requests (amount 1000); day.chars 0/2000000 (remaining 2000000)` |
| #61-7 | `quota reset --scope session --yes` の監査記録（履歴 `type=quota`） | `session: ""`（**空文字列**） | `session: "20261128-073555-5643"`（**再開したセッション ID**） |
| #61-8 | `quota show`（テキスト） | `session.searches  0 / 50 (remaining 50) …`（**remaining 列**） | `session.searches                  0 / 50`（仕様 §4.3 の例の書式、remaining 列なし。JSON は `remaining` を保持） |

- **#61-1..5**: `core::config::quota::check` が `onExceed=warn` 時に上限未達でも常に
  `warn: true`（→ W5005）を返していた。`used+amount > limit` のときだけ警告、
  `used+amount > 2×limit` を超える要求は `stop` と同じく `E5005` で拒否する仕様通りへ修正。
- **#61-6**: `quota check --kind` の kind マップに `read`（`chars` 計測）を追加
  （`result` / `char` 等の従来の表記も温存）。未知値は `E1002` に許容値の hint を追加。
- **#61-7**: `quota reset` がセッションを再開せず監査記録のセッション識別子が空だった。
  明示セッションが無い場合に直近の有効セッションを再開し、その識別子を履歴（仕様 quotas.md §6.1）
  に記録する。
- **#61-8**: `quota show` のテキスト出力が `(remaining N)` 列を付けていた。仕様 quotas.md §4.3 の
  例（`name  used / limit  [リセット時刻]`）に合わせて列を除去。`--json` の `remaining` は仕様の
  まま保持する。

### 2.3 #63（対話モード）

c9 は pty 経由（`pty_c9.py`）。起動後: クエリ `m21 reflow base` → `next` ×4 → `4) Edit the query`
→ 新クエリ `m21 reflow two` → 不正入力 `x`,`y` → 有効入力 `3` → 不正入力 `z` →
クエリ画面で `h` → `n` → `!foo` → 結果選択 → 取得 → `D1:S2 S4` で節 2 件 → `1) Quit`。

| # | 項目 | BEFORE（修正前） | AFTER（修正後） |
|---|---|---|---|
| #63-1a | 起動時のバナー `session …` と最初の `query:` プロンプトの送出先 | **stdout**（stdout 69,938 B / stderr 745 B） | **stderr**（stdout 34,693 B / stderr 3,907 B） |
| #63-1b | メニュー・警告・試行回数メッセージ | stdout 混在 | stderr（stdout は結果データのみ） |
| #63-2 | `next` 後の再表示ラベル数（4 回） | **20, 30, 40, 50**（R1 からの**全件再表示**） | **10, 10, 10, 10**（R11-20 / R21-30 / R31-40 / R41-50 の**新着のみ**） |
| #63-3a | `4) Edit the query` のプロンプト | `query: `（**空**） | `query: m21 reflow base`（**現在の検索語を prefilled**） |
| #63-3b | リファイン後の `W4001` / 履歴 `type=refine` | W4001 **0**、refine 履歴 **0 件** | W4001 **1**、refine 履歴 3 件（`payload.previous` に前クエリ。例: `{"query":"m21 reflow two","previous":"m21 reflow base"}`） |
| #63-4a | 有効入力（`3`）後の次の不正入力（`z`）の試行回数 | `attempt 3`（**リセットなし**、3 連続で画面切替） | `attempt 1`（**成功でリセット**） |
| #63-4b | クエリ画面の `n` | **ヘルプ表示**（無視されずカウントもされない） | `cannot parse the input (attempt 1 of 3 …)`（**不正入力としてカウント**） |
| #63-4c | クエリ画面の `!foo` | **ヘルプ表示**（`!` 先頭が未処理コマンドに落ちる） | **そのまま検索実行**（`Q: !foo`、結果表示） |
| #63-4d | 節選択 `D1:S2 S4`（空白区切り） | `cannot parse the input`（**0 件表示**） | 節 2 件表示（`--- D1:S2 …` / `--- D1:S4 …`） |
| #63-5 | 終了コード | 0 | 0（不変） |

- **#63-1**: `main.rs` が対話モードに `std::io::stdout()` を渡していた（仕様 cli-interface.md §4.1
  の乖離）。クローム（メニュー・プロンプト・警告・進捗）は `stderr` へ、結果データのみ `stdout`。
- **#63-2**: `show_results` が `start` を破棄（`let _ = start;`）して累積全件を描画していた。
  表示開始位置（セッションの連続識別子）を保持し `next` は新着のみ表示。`show_next` も
  フィルタ要約・警告を出すよう修正。
- **#63-3**: リファインが `search_uc::search` を直接呼んでいた（`EventType::Refine` なし、
  `previousQuery` なし、W4001 なし）。`usecases::search::refine` 経路に変更し、
  `W4001 changed the query from '…' to '…'` と履歴 `type=refine`（`payload.previous`）を記録。
  空入力の Enter は prefilled のままの検索語で再検索（同一クエリのため W4001 なし）。
  ※ 仕様の自己矛盾（cli-interface.md §2.1「現在の検索語を初期値として」 vs §5.1「空の `query:`」）は
  §2.1 優先で解消し §5.1 を書き換えた。
- **#63-4**: 不正入力の連続回数 `self.invalid` が成功入力でリセットされていなかった（リセットなしの
  3 連続で画面が強制切替された）。成功した入力ごとに 0 にリセット。クエリ画面のコマンド解釈を
  仕様どおりに統一（`q` 系 / `h` 系のほか 1 語トークンは不正入力、それ以外は検索語）。
  `!` 先頭をヘルプに落としていた分岐を削除。節選択の区切りがカンマのみだったため
  空白・読点も受けるよう `core::select` を修正（仕様 §2.2 通り）。

## 3. 仕様・設計書の更新

- **specifications/configuration.md**: §3.1 に `document` 行、新規 §3.9 `document`
  （`extractMode` 列挙・既定 `density`、`--extract-mode` のフラグ優先）、§3.4 に `searchResults` 行
  （既定 `true`）。
- **specifications/quotas.md**: §4.1 に `quota reset` のセッション再開（監査記録のセッション識別子）。
- **specifications/cli-interface.md**: §3.1 の `outline` / `read` 行に `--extract-mode`、
  §5.1 の prefill 矛盾を解消（prefill + 空 Enter = 同クエリ再検索）、クエリ画面の 1 語コマンド・
  `!` 先頭の入力規則、不正入力カウンタの成功時リセット。
- **specifications/context-assembly.md**: §3.2 に子節判定の優先度（`--no-children` > `--children` >
  `context.includeChildren`）と `omittedChildren`（JSON `content` イベント + テキスト
  `(N child sections omitted)` 行）。
- **specifications/agent-integration.md**: `content` イベントのキーに `omittedChildren`。
- **specifications/document-fetching.md**: §2.1 に設定キー・フラグ優先の明記。
- **designs/**: configuration（§5 キャッシュ 3 箇所の状態更新・§3.9 追加）、quotas（§1.3 W5005 文言、
  §4.3 表示書式、§4.4 kind / リセット監査）、engine-definitions（§1.3 状態、§6 `minIntervalMs`）、
  search（§2.1 切り詰め）、cli-interface（§1.2 出力先、§2.3 新着のみ表示・prefill、入力規則）、
  context-assembly（§3.2）、document-fetching（§2.1）、session-state（§2.1 `pending_selections` の
  更新タイミング）の状態行・本文を修正。
- `docs/script/verify-docs.py`: 合格（15 specifications, 15 designs、SYNC / REF 一致）。

## 4. 残課題・注記

- `enabled=false` エンジンの検索実行抑止漏れは Issue #57 のスコープ（本次外）。
- `context.minSectionChars` / `session.maxSessions` は予約フィールドのまま（スコープ外、仕様上の
  「指定値は表示のみ」記述を維持）。
- 検索結果キャッシュの既定値を `true` とした点（設計書は `false` と記述）は §2.1 #55-1 の注記の
  とおりで、仕様・設計書に揃えて明記済み。
- エビデンスの `W4002 ignored the definition … already loaded` は `--engines-dir` に
  埋め込み既定と同名の定義を置いた検証環境起因（両バイナリに共通出现。結果に影響しない）。

## 5. 再現手順

```sh
# スタブ起動
python3 reports/m21-evidence/server.py 8631 reports/m21-evidence/requests.log &
# 状態ディレクトリ生成
python3 reports/m21-evidence/setup.py
# BEFORE / AFTER の CLI ケース（c1〜c8）
python3 reports/m21-evidence/driver.py BEFORE /tmp/llmsearch-m21-before
python3 reports/m21-evidence/driver.py AFTER  /tmp/llmsearch-m21-after
# BEFORE / AFTER の対話ケース（c9）
python3 reports/m21-evidence/pty_c9.py BEFORE /tmp/llmsearch-m21-before
python3 reports/m21-evidence/pty_c9.py AFTER  /tmp/llmsearch-m21-after
```

集計: `reports/m21-evidence/{BEFORE,AFTER}/metrics-cli.json` / `metrics-c9.json`。
