# M23 検証レポート（オープン issue 31 件の実行検証クローズアウト＋トップレベル文書の復旧）

対象ブランチ: `arena/b7f10cc2-llmsearch`（develop `fb34efd` から分岐）
日付: 2026-11-29
検証手法: **実行による検証**（主張ではなく実際のバイナリ出力）。実サイトには一切アクセスせず、
`127.0.0.1` ループバック HTTP スタブ（`reports/m23-evidence/server.py`）＋ 実バイナリのみ。

本マイルストーンは 2 部構成である。

1. **31 件のオープン issue のクローズアウト**（§3）。いずれも修正は develop にマージ済みであり、
   残作業は「実バイナリでの動作確認」と「issue の手動クローズ（ユーザー作業）」であった。
   本マイルストーンは後者の前提となる実行エビデンスを、1 台のループバックスタブと
   実バイナリだけで 31 件すべてに対して再生成した。
2. **M21 回帰で失われたトップレベル文書の復旧**（§2）。M21 のマージ（`fef9139` 系、
   実際は PR #68 のマージ）が `docs/plans.md` / `docs/handoff.md` / `docs/history.md`
   のマイルストーン記録を大幅削除していた。本マイルストーンで原文復旧＋
   `verify-docs.py` に機械的整合チェック（rule-8）を追加した。

## 1. 検証環境

- ループバック スタブ: `127.0.0.1` の OS 割り当てポート（`closeout.py` が `free_port()` で取得）。
  エンドポイント（`server.py`、全リクエストを `evidence/server.requests` に記録）:
  - `/search?q=..&s=<offset>`: 10 件/ページの JSON 結果（全 20 件、`/doc/N` を href に持つ）。
  - `/search401` / `/search403` / `/r429`: 401 / 403 / 429（`Retry-After` と
    秘匿パラメータ付きヘッダ `X-RateInfo: limit=100; token=SECTOK456` を含む）。
  - `/badjson`: 200 だが `results` 無しの JSON 本文（`api_key: SECRETK123` を含む）。
  - `/searchenc`: **生バイト**の `q` を `shift_jis` でデコードして結果タイトルに返す
    （エンコーディング検証のため。UTF-8 が送られていれば復元できない）。
  - `/post` / `/form`: 受信した `Authorization` ヘッダ・本文・`Content-Type` を本文に返す。
  - `/doc/N`: 固定 HTML（H1/H2 2 節、`~~~` フェンス、`#` を含む `<pre>`、相対リンク）。
  - `/htmlsetext` / `/searchsetext`: コードフェンス内の `#` と setext 下線を含むページ。
  - `/longdoc` / `/searchlong`: 約 3 KB の長い本文（`--max-chars` 切り詰め検証）。
  - `/l/?uddg=<url>` / `/docsecret` / `/rd` / `/docuser`: リダイレクト連鎖
    （埋込シークレット URL、userinfo 付き最終 URL＋相対リンク）。
  - `/searchl` / `/searchbadurl` / `/searchrobots`: 上記シークレット系 URL を
    検索結果 href に載せる。
  - `/robots.txt`: `/disallowed` を拒否。`/slow`（8 秒遅延）/ `/flaky`（503）。
- プロファイル（`reports/m23-evidence/profiles/`）:
  - `network-stub.json`: 再試行無効・robots 無視（基本）。
  - `network-retry-default.json`: 再試行**有効**・`onStatus=[429,502,503,504]`（既定リスト。
    401/403 は含まれない＝「再試行できない」を実証するためのプローブ）。
  - `network-retry403.json`: `onStatus=[401,403,503]`（明示オプトイン用・参考）。
  - `network-stub-robots.json`: `robots.respect=true`（ドキュメントキャッシュ検証。
    仕様 `document-fetching.md` §5 は respect=false の取得はキャッシュしない）。
  - `filter-open.json` / `filter-perhost1.json`（`maxPerHost=1`）。
  - `quota-default.json`（stop・高上限）/ `quota-warn2.json`（`session.searches=2`, `onExceed=warn`）。
- 状態ディレクトリ: `reports/m23-evidence/evidence/state/<case>/`（ケースごとに再生成）。
- ドライバ: `reports/m23-evidence/closeout.py <binary>`
  → 18 ケース・全サブコマンド 30 種を含む **148 のアサーション**を実行し、
  各実行の rc / stdout / stderr / スタブ要求ログを `evidence/<case>/<n>.*` に、
  結果を `evidence/summary.json`（issue 単位で集計）に記録。**全アサーション成功時のみ exit 0**。
- バイナリ: 本ブランチ head（develop `fb34efd` ＋ 本マイルストーン変更）の
  `cargo build --locked --release` 生成 `target/release/llmsearch`
  （rustc 1.90.0 / cargo 1.90.0、`rust-toolchain.toml` 固定）。
- 再生成: `python3 reports/m23-evidence/closeout.py target/release/llmsearch`
  （所要 約 1 分。ネットワークは `127.0.0.1` のみ）。

## 2. トップレベル文書の復旧（M21 回帰の是正）

### 2.1 回帰の事実関係

M21（PR #68）のマージコミットが `docs/plans.md` から §M13〜M14 / M17 / M18 / M19 の
計画節を削除し、`docs/history.md` / `docs/handoff.md` の該当マイルストーン記録も
欠落させていた（`git show fef91c3 -- docs/plans.md` で削除内容を確認。
M21 の実作業自体は 339 ファイルの正常な変更であり、文書削除は同コミットに
巻き込まれた回帰）。結果として `docs/history.md` は M009 までで止まり、
plans/handoff の project-status SYNC ブロックも M21 前の内容で固まっていた。

### 2.2 復旧内容（すべて原文ベース、推測による記述追加なし）

| ファイル | 対応 |
|---|---|
| `docs/plans.md` | M13〜M14 / M17 / M18 / M19 の計画節を該当コミット（`0fefd79` / `3855494` 等）のテキストから原文復旧。M20 / M21 / M23 の節を新規追加。project-status SYNC ブロックを M23 まで更新（全行に `plans.md#m*` アンカー参照）。 |
| `docs/handoff.md` | project-status SYNC ブロックを plans.md と**バイト一致ミラー**に更新（verify.sh rule-7）。§2/§3 を現状（M23 進行中・次タスク）に更新。 |
| `docs/history.md` | MILESTONE エントリ 22 件（M001〜M012、M014〜M023）を揃えた。M014 は M13〜M14 を合冊。M010〜M012 / M019〜M022 は各 PR（#34/#35/#36、#66〜#69）・マージ日・マージ SHA を**補記**として追記、M014〜M018 は復旧時に「追記(M23)」注記を付与。M023 は新規（マージ待ち）。 |
| `docs/script/verify-docs.py` | **rule-8 新設**: plans.md の `<a id="m*">` アンカーと project-status SYNC ブロックの行が「1 アンカー ⇔ 1 行の `REF:docs/plans.md#m*`」で 1:1 対応することを機械チェック（アンカー有・行無、行有・アンカー無、1 行に同一アンカー 2 回のいずれもエラー）。これにより、今後は milestone の追加と SYNC 行の更新が同一編集で強制される。legacy の 2 行（`初期マイルストーン` / M1 行）もアンカー参照に修正。 |
| `docs/specifications/testing.md` / `docs/designs/testing.md` | §1.7 に本クローズアウト手法（実バイナリ＋ループバックの issue 単位クローズアウト、再生成手順、rule-8）を追記。 |

### 2.3 検証結果

- `python3 docs/script/verify-docs.py` → **OK（0 エラー、rule-1〜8 すべて通過）**。
  rule-8 により plans.md の 22 アンカーと SYNC 行の 1:1 対応を確認済み。
- `bash scripts/verify.sh --quick` → OK（SYNC ミラーのバイト一致 rule-7 を含む）。
- 各 milestone の補記内容（PR 番号・マージ日・マージ SHA）は
  `gh pr list --state merged` とローカル `git log` の照合に基づく。

## 3. issue 31 件 個別クローズアウトマトリクス

記法: **検出** = issue が立ったマイルストーン、**修正** = 修正マージ（develop へ）、
**回帰** = 常時実行される回帰テスト（`cargo test --locked --all-targets` 内）、
**M23 実行** = 本スイープのケース（`closeout.py`、アサーション件数）。
全ケースの 1 行ごとの判定は `reports/m23-evidence/evidence/summary.json`。

### 3.1 M5 再監査群（M15 / PR #46、回帰 `tests/m15.rs` 28 fn）

| issue | 内容 | M23 実行 |
|---|---|---|
| #4 | `--json` の共通フィールド（`session`/`at` 形式）・`warnings[]`・`done` | c01（4 チェック）: 全イベントが `v/event/session(str)/at=YYYY-MM-DDTHH:MM:SSZ`、search イベントに `warnings[]`、末尾が `done{command,summary}` |
| #5 | 全サブコマンドの `--json` 対応 | c01（30 チェック）: 30 種サブコマンドすべてが JSON Lines のみ＋末尾 `done`/`error`（M22 sweep と同一行列） |
| #7 | `refine` の `previousQuery`・履歴記録・`--previous` 除去 | c02（6 チェック）: refine イベントに `previousQuery`、履歴に `type=refine`、`search --help` に `--previous` 無 |
| #9 | 対象解決の `E5001`・暗黙セッション作成禁止 | c03（3 チェック）: セッション無しの `read R1` / `next` が `E5001`（`next` は search ヒント）、失敗後もセッション不生成 |
| #12 | 秘匿情報の表示・エラー詳細への漏洩 | c04（5 チェック）: エラーエラー detail の engine URL `api_key` 伏字、表示 URL の `token` パラメータ伏字（テキスト＋JSON）、`engines show --json/--raw` の literal ヘッダ伏字 |
| #21 | README クォータ誤記・GUIDE.md 残骸・仕様未実装機能 | c18（5 チェック）: README「600 秒」消滅、`GUIDE.md` 不在、`--profile` / `--with-body` が仕様から除去、bundled quota の 60 分整合 |
| #23 | エラーカタログ死にコード・hint・locale | c03+c18（4 チェック）: message は常に英語（CJK 無）、error イベントの `hint` 使用、廃止 `ui.locale` が `W1002` を伴って警告、`E2007` の「未発行」注記が errors.md に存在 |

### 3.2 M13 dogfooding 群（M14 / PR #45、回帰 `tests/m14.rs` 31 fn）

| issue | 内容 | M23 実行 |
|---|---|---|
| #37 | `next` / `--page` のラベルとセッション ID の不一致 | c05（4 チェック）: 1 ページ目 `R1..R7`（`1-7`）、`next` は `R8` 起点（`8-14`）、`read R8` が画面の R8（`/doc/8`）を解決 |
| #38 | `--limit` でのページ位置ずれ・ホスト上限の可視化・引数検証 | c06（6 チェック）: `--limit 3` → フッタ `showing 3 of 10 results; 7 beyond --limit`・`from R4 onward`、`next` は `R4` 起点（R11 飛躍なし）、`maxPerHost=1` で `9 omitted by maxPerHost`（JSON `filtered.truncatedByMaxPerHost=9`）、`--limit 0` / `--page 0` がエラー |
| #39 | セッションの扱い（phantom quota・未知 `--session`・再開） | c07（4 チェック）: セッション無しの `quota show` はセッション不生成、`quota show` は直近セッションを再開（イベント `session` 一致）、未知 `--session` → `E5001` かつ状態不生成 |
| #40 | `--state-dir` が `<state.dir>/settings.json` を読まない・doctor | c08（4 チェック）: `config path` に state-dir 候補、`search.limit=2` が適用、`doctor --no-network` rc=0・checks 表示、version 行の `rustc` 1 回 |
| #41 | `E1003` の detail/hint が原因を指さない | c03（2 チェック）: detail は缺失 ID、hint が `available: default, self-hosted, stub; ...` を列挙 |
| #42 | フッタ固定文言・`next` 履歴未記録・engine null | c06（2 チェック）: 履歴に `type=next` 記録、search エントリの `engine=stub`（フッタは #38 と同一ケースで検証） |
| #43 | `engines test` / `quota show` での sessionKey 入れ替え | c07（3 チェック）: `counters.json` の sessionKey が検索セッションのまま、実通信 `engines test` 後も不変、`session.searches` 単調 |
| #44 | `quota check` 要求量・W1001・`--help` TARGET | c10（3 チェック）: 超過メッセージに要求量 `50`、`--color --json` が独立 `W1001` warnings イベント、`read --help` に target 説明 |

### 3.3 M16 / M17 群

| issue | 内容 | 修正 | M23 実行 |
|---|---|---|---|
| #47 | 同一クエリ refine の自己矛盾 W4001 | M16 / PR #49（回帰 `tests/m16.rs`） | c02（2）: 同一クエリで W4001 無、別クエリで W4001 あり |
| #48 | JSON content/document に非信頼境界 `untrusted: true` | M16 / PR #49（回帰 `tests/m16.rs`） | c12（2）: document イベント・content イベントともに `untrusted=true`（テキスト境界 `REF:context-assembly.md` §5.2） |
| #50 | URL userinfo・埋込リダイレクト・不正 URL・robots 経路の秘匿漏れ | M17 / PR #52（回帰 `tests/m17.rs` 19 fn） | c16（5）: リダイレクト連鎖の埋込 `user:pass`/`token` 伏字、不正ポート URL は抽出時 W4001 で棄却され userinfo 非表示、robots 拒否 `E2006` の detail が `token=***`、userinfo 最終 URL の相対リンク展開でも非表示 |
| #51 | 応答ヘッダ・JSON/form body 秘匿漏れ・form テンプレート過剰変換 | M17 / PR #52（回帰 `tests/m17.rs`） | c16（6）: 抽出失敗プレビューの JSON body 秘匿伏字、429 の `E4003` でヘッダ秘匿パラメータ伏字、literal `Authorization` のサーバエコー・`engines show --raw` 非表示、form body は `q=hello` 展開（`%7B%7B` 無）・`normal=KEEP` 保持・apiKey 値伏字 |

### 3.4 M18 監査群（検出: M18 / PR #65。修正は各領域のマイルストーンへ）

| issue | 内容 | 修正 | 回帰 | M23 実行 |
|---|---|---|---|---|
| #53 | トップレベル文書と実態の不整合 | M18 / PR #65（文書同期、M22 で追補） | rule-8（新設）＋verify-docs | c18（1）: README が埋め込みアセットフォールバックを正しく記述（「起動に失敗」記述なし） |
| #54 | 設計書群の架空モジュールパス・型名 | M18 / PR #65（文書同期） | rule-8＋verify-docs | c18（1）: `designs/overview.md` に `core/view.rs` 不在 |
| #55 | `cache.searchResults` 未接続（死にフィールド群） | M21 / PR #68 | 単体 `search_cache_key` 等＋M21 evidence c1 | c11（3）: 同一クエリ 2 回目で `/search` リクエスト 0 回（キャッシュ命中）、`config show` に `searchResults` |
| #56 | 未発行エラーコード 5 件・W4002 引数逆転・doctor GET/rustc 重複 | M22 / PR #69 | `tests/m22.rs`（11 fn）＋M22 evidence d1〜d4 | c13+c14（4）: `W4002` が `ignored the definition 'dup_id' in .../b.json because it is already loaded`（ID→パス）、doctor 到達性は HEAD・1 回・503 でも再試行 0 回・rc=0（M22 d3b と一致） |
| #57 | `request.encoding` 無視・`enabled=false` 無視・body 未検証 | M20 / PR #67 | `tests/architecture.rs` 等＋M20 evidence | c14（4）: `shift_jis` クエリが生バイト単位で shift_jis 送られている（`/searchenc` 復元 `日本語` 一致）、disabled エンジンは `engines list` で `enabled:false` 表示かつ選択時エラー、body 未知変数は `engines validate` で検出 |
| #58 | 401 が `E2003`・403 再試行・onError 混同 | M20 / PR #67 | 同上 | c13（3）: 401 → `E4003`（exit 4）・再試行プロファイルでも 1 リクエスト、403 → `E4003`・1 リクエスト（`onStatus` 既定リスト）、engine `errorWhen status:401` より `E4003` が優先 |
| #59 | 埋め込み既定・`--state-dir` 非対応・起動時検証スルー | M20 / PR #67 | 同上 | c15（4）: 空状態ディレクトリでも `network list` / `filters list` が埋め込み `default` を返す、破損プロファイルは起動時 `E1003`、`config validate` が `diagnostics` を出す |
| #60 | キャッシュ読込無効化無視・ATX 誤認・`~~~` フェンス破壊・read オプション | M20 / PR #67 | 単体 `cache_entry_valid_gates_ttl_cacheable_and_expiry`・`truncates_and_closes_tilde_fence_with_tilde` 等 | c11+c12+c18（9）: ドキュメントキャッシュは 1 回目取得→2 回目 0 リクエスト、`--no-cache` はキャッシュ無視、フェンス内 `#` は見出しにならない、`~~~` 開始/終了保持、`--max-chars 500` で `truncated=true`、`read --extract-mode` が仕様に存在 |
| #61 | `onExceed=warn` 常時誤警告・`--kind` 値域・reset 空 ID | M21 / PR #68 | M21 evidence c2/c3 | c10（4）: 2/2 まで W5005 無・3 回目で W5005 かつ許可（`--session` 固定で同一セッション）、超過メッセージに要求量、`--kind bogus` がエラー |
| #62 | `history clear --before` 全件消去・件数 0 固定・refine 要約 | M19 / PR #66 | M19 evidence driver | c09（4）: `--before` で旧エントリのみ削除（`removed=1` 実測）、新エントリ保持、`delete` レコードちょうど 1 件（refine 記録は c02 で検証） |
| #63 | 対話モードの stdout 出力・ページ送り無視・4) 挙動 | M21 / PR #68 | M21 evidence c9（PTY） | c17（6）: PTY 下で session バナー・`query: ` プロンプト・メニューが **stderr**、結果 `[R1]` が **stdout**、`[R..]` が stderr へ漏れない、`q` で rc=0 終了 |
| #64 | `--json` イベント構造と仕様の乖離 | M18 / PR #65（仕様同期）＋M22 / PR #69 | `tests/m22.rs` | c15+c18（5）: `engines test`（実通信）→ `search`、`--dry-run` → `diagnostics`、`config init` → `config`、`refine` → `refine` イベント、仕様 §2.2 表に refine / config init 行 |

### 3.5 スイープ結果

`closeout.py` 最終実行（2026-11-29、`target/release/llmsearch`）:

```
c01_json           PASS  34/34    c10_quota_misc     PASS  7/7
c02_refine         PASS   8/8     c11_cache          PASS  6/6
c03_errors         PASS   8/8     c12_document_pages PASS  7/7
c04_redact         PASS   5/5     c13_network_doctor PASS  5/5
c05_labels         PASS   4/4     c14_engines        PASS  6/6
c06_limit_footer   PASS   8/8     c15_config_agent   PASS  8/8
c07_session        PASS   7/7     c16_secrets        PASS 11/11
c08_state_dir      PASS   4/4     c17_interactive    PASS  6/6
c09_history_clear  PASS   4/4     c18_docs           PASS 10/10

148 checks, 0 failed
```

**31/31 issue が実行エビデンス付きで PASS**（issue 別の内訳は
`evidence/summary.json`。case→issue の対応は `closeout.py` の `CASES` 表）。

### 3.6 実行中に確認した仕様に整合する動作（アサーション設計の根拠）

1. **401/403 は `onStatus` に明示されない限り再試行されない**（`network.md` §3/§8.3:
   `onStatus` は「再試行する HTTP ステータス」。`retry403.json` のように 403 を
   `onStatus` に含めた場合は再試行される＝利用者の明示オプトイン）。
2. **ドキュメントキャッシュは `network.robots.respect=true` のときのみ保存される**
   （`document-fetching.md` §5: 「robots 判定を迂回した取得を再利用しないため」）。
   respect=false では毎取得が 2 リクエスト（document fetch＋section load の両方が
   キャッシュを参照するため）になるが、いずれも仕様が規定する非キャッシュ経路。
3. **`search`（`--session` 無）は常に新セッションを開始する**（`session-state.md` §1。
   再開は `next` / `refine` / `quota show` / `quota check` / `quota reset` のみ）。
   クォータ閾値テストは `--session` でセッションを固定する必要がある。
4. **`doctor` の到達性 503 は再試行せず rc=0**（チェック `[warn]` として報告。
   M22 d3b の実測と一致）。
5. **`read --max-chars` の値域は 500..=100000**（`context-assembly.md` §4.1。
   範囲外は `E1004`）。切り詰め検証は値域内の最小値で実施。

## 4. 回帰・品質ゲート

- `cargo test --locked --all-targets` → 全スイート green（`tests/m14..m22` を含む）。
- `bash scripts/verify.sh --quick` → OK。
- `python3 docs/script/verify-docs.py` → OK（rule-1〜8、rule-8 は本マイルストーン新設）。
- `cargo fmt --all --check` → clean（コミット前に実行）。

## 5. 残課題・注記

1. **issue クローズはユーザー作業**（リポジトリ規則: エージェントは issue を閉じない）。
   §3 のマトリクスはクローズ根拠として十分な実行エビデンスを備えている。
   一括クローズ候補 31 件:
   `#4 #5 #7 #9 #12 #21 #23 #37 #38 #39 #40 #41 #42 #43 #44 #47 #48 #50 #51 #53 #54 #55 #56 #57 #58 #59 #60 #61 #62 #63 #64`
2. **v0.1.3 リリース候補**: 最新リリース v0.1.2（2026-11-21）は M16〜M23 を含む
   修正前。develop（本マイルストーンマージ後）が v0.1.3 の候補。
   `README.md:32` の GNU Linux x86_64 ビルド基準（glibc 2.35）の初回実行検証は
   リリース時タスク。
3. **Sandbox 依存**: ループバック検証は `127.0.0.1` のみ使用。実サイト（Brave 等）への
   アクセスは一切行っていない（リポジトリ規則遵守）。
4. M21 回帰の教訓（再プロビジョニング後の `git diff <base>..HEAD -- docs/` 事前確認、
   milestone 追加と SYNC 行の同時編集）は rule-8 により機械的に保証された。

## 6. 再現手順

```console
# 0) ツールチェーン（developers.md §2。rust-toolchain.toml 固定の 1.90.0）
. /home/user/build/env.sh            # 未導入なら §2.2 の bootstrap を実施

# 1) ビルド
cd /home/user/llmsearch
cargo build --locked --release

# 2) クローズアウトスイープ（127.0.0.1 のみ、約 1 分、exit 0 = 全 148 チェック成功）
python3 reports/m23-evidence/closeout.py target/release/llmsearch

# 3) 結果確認
python3 -m json.tool reports/m23-evidence/evidence/summary.json | less
# 各実行の生エビデンス: reports/m23-evidence/evidence/<case>/<n>.{rc,stdout,stderr,requests}
# 対話モード（PTY）のキャプチャ: reports/m23-evidence/evidence/c17_interactive/pty/

# 4) 文書ゲート
python3 docs/script/verify-docs.py   # rule-1..8
bash scripts/verify.sh --quick
cargo test --locked --all-targets
```
