# 変更履歴・意思決定アーカイブ（History — 追記専用）

本書は過去の仕様改訂履歴、アーキテクチャ・仕様の意思決定ログ（「最初は X だったが Y に変更した」等の経緯）、および達成済みマイルストーンの記録を保持する**追記専用（append-only）**ファイルである。

---

## 0. `grep` による機械検索ガイド

本書を先頭から全文読まずに目的の経緯を特定するため、すべての記録エントリは次の固定ヘッダとタグ行を持つ。

- 見出し形式: `### [HIST:<CATEGORY>:<ID>] <YYYY-MM-DD> <要約タイトル>`
- タグ行形式: `[HIST-TAG: category=<CATEGORY> id=<ID> topics=<カンマ区切りキーワード>]`
- `<CATEGORY>` の種別:
  - `SPEC-REV`: 仕様書の版改訂履歴
  - `DECISION`: アーキテクチャ・個別設計判断ログ
  - `MILESTONE`: 完了した開発マイルストーンと PR・計測結果
  - `SPEC-FIX`: 仕様の要補正点と裁定アーカイブ
  - `FUTURE`: 将来機能提案の確認アーカイブ

よく使う検索コマンド例:
```bash
# 全エントリの目次と行番号を一覧する
grep -n '^### \[HIST:' docs/history.md

# 特定のカテゴリのみを抽出する
grep -n '\[HIST-TAG: category=DECISION' docs/history.md

# キーワードで検索する
grep -n -i '\[HIST-TAG:.*topics=.*<keyword>' docs/history.md
```

---

## 1. 初期セットアップ

### [HIST:MILESTONE:M0] 2026-10-19 プロジェクト初期セットアップ完了 <a id="hist-milestone-m0"></a>
[HIST-TAG: category=MILESTONE id=M0 topics=setup,template,docs]
- リポジトリテンプレートの作成
- ドキュメント管理規則の策定
- GitHub Actions CI の設定
- 検証スクリプトの作成

---

## 2. 仕様策定

### [HIST:DECISION:D001] 2026-11-07 技術スタックを TypeScript / Node.js に決定
[HIST-TAG: category=DECISION id=D001 topics=stack,typescript,node,npm,sandbox]
- 候補は TypeScript / Rust / Python を想定したが、Arena サンドボックスの通信ホワイトリストに `registry.npmjs.org` が含まれ、Rust はツールチェーン退避（`REF:dependencies/rust/README.md`）を要するため初期導入コストが高い。
- Node.js 22 が既に導入済みであり、`fetch` / `AbortSignal.timeout` により HTTP 依存を減らせる点を重視した。
- 代替案: 単一バイナリ配布を優先して Rust を採用する案は、本フェーズでは却下（導入待ち時間が仕様検討の妨げになるため）。

### [HIST:DECISION:D002] 2026-11-07 HTML 変換パイプラインを linkedom + readability + turndown に決定
[HIST-TAG: category=DECISION id=D002 topics=html,markdown,readability,turndown,linkedom]
- jsdom は依存が重くサンドボックスでの導入が遅いため、DOM 構築は `linkedom` を採用した。
- 本文抽出は `@mozilla/readability`、Markdown 化は `turndown` + `turndown-plugin-gfm`（表・取り消し線）とし、抽出失敗時は `<body>` 全体へフォールバックする方針とした。
- 画像・リンク記法（`[text](url)` 形式）は仕様書 `REF:docs/specifications/document-fetching.md` の禁止パターン検査（Markdown 相対リンク禁止）に抵触するため、仕様書の表からは除外し、文章で表現する形に修正した。

### [HIST:DECISION:D003] 2026-11-07 仕様書を 9 本に分割
[HIST-TAG: category=DECISION id=D003 topics=spec,docs,structure]
- 単一ファイルでは肥大化するため、CLI・検索・取得変換・コンテキスト生成・状態・履歴・設定・エージェント連携・エラー・テストの単位で分割した。
- `REF:docs/designs/` は同名ファイルで 1 対 1 に対応させ、見出しを完全一致させた。

### [HIST:MILESTONE:M1] 2026-11-07 仕様書・設計書の初版完成
[HIST-TAG: category=MILESTONE id=M1 topics=spec,design,review]
- `REF:docs/specifications/` に 9 本、`REF:docs/designs/` に 9 本を作成した。
- 設計書の `状態:` 行は実装前のため `未実装・実装計画済み（REF:docs/plans.md#m2-implement）` とし、`REF:src/...` 参照は実装後に切り替える。
- ユーザーレビューで承認が得られた時点で `REF:docs/plans.md#m1-spec` を完了とする。

---

## 3. 仕様改訂 v2（Rust / 全 JSON / エンジン非依存）

### [HIST:SPEC-REV:S001] 2026-11-07 技術スタックを TypeScript から Rust へ変更
[HIST-TAG: category=SPEC-REV id=S001 topics=stack,rust,typescript,decision]
- ユーザー指示により実装言語を Rust に変更した。理由は単一バイナリ配布・型安全性・決定論的な文字列処理を重視するため。
- 影響: `REF:docs/designs/` の全 15 本を Rust 前提（`serde` / `clap` / `reqwest` / `tokio` / `scraper` / `htmd`）へ書き換えた。
- 影響: 依存導入は `crates.io` へ到達できないため、`cargo vendor` によるツールチェーン退避（`REF:scripts/bootstrap-rust.sh`, `REF:.github/workflows/toolchain-export.yml`）を前提とする。
- 却下案: TypeScript 継続（npm レジストリへ直接到達でき導入は容易）は、ユーザー要件により取り下げた。

### [HIST:SPEC-REV:S002] 2026-11-07 検索エンジンを JSON 定義で宣言する方式へ変更
[HIST-TAG: category=SPEC-REV id=S002 topics=engine,json,declarative,independence]
- 当初はプロバイダごとに実装を持つ想定（`duckduckgo` / `searxng` / `brave` を `adapters/providers/` に実装）だったが、ユーザー指示により「検索エンジンおよびネットワークをすべて JSON で切り替え可能にし、各エンジンの形式に全く依存しない」方針へ変更した。
- 変更点: 廃止した旧仕様書（プロバイダ別の実装前提だった検索仕様）を、`REF:docs/specifications/engine-definitions.md`（リクエスト定義・抽出ルール・ページング・検証コマンド）と `REF:docs/specifications/search.md`（実行・正規化）の 2 本に分割した。
- 変更点: ネットワーク挙動を `REF:docs/specifications/network.md`（プロファイル JSON）へ外部化した。
- 帰結: コアはエンジン名による分岐を持たない。新しいエンジンは JSON の追加のみで利用でき、再ビルドを要しない。この不変条件を `tests/architecture.rs` で機械検査する。

### [HIST:DECISION:D004] 2026-11-07 フィルタとクォータを JSON で宣言する方針を追加
[HIST-TAG: category=DECISION id=D004 topics=filter,quota,config,json]
- ユーザー指示「フィルタリング機能・検索回数制限なども設定できるようにする」に対し、フィルタは「結果フィルタ」「本文フィルタ」の 2 種を `REF:docs/specifications/filters.md` に、回数制限は「レート制限」と「クォータ」を分離して `REF:docs/specifications/quotas.md` に定義した。
- 設計判断: レート制限（瞬間的な頻度）とクォータ（総量）は目的が異なるため、判定を独立させた。片方が超過していれば送信しない。
- 設計判断: クォータの消費は「送信成功後」に行い、失敗時は消費しない（再試行の余地を残すため）。再試行の各試行は 1 回として数える。
- 設計判断: 日次クォータの区切りは端末のローカルタイムゾーンの 0 時とした（利用者の体感と一致させるため）。

### [HIST:DECISION:D005] 2026-11-07 設定形式を TOML から JSON へ統一
[HIST-TAG: category=DECISION id=D005 topics=config,json,toml,merge,ref]
- 当初は TOML を予定していたが、ユーザー指示によりすべて JSON とした。エンジン定義・ネットワーク・フィルタ・クォータ・全体設定の 5 種を同一の構文・マージ規則で扱える利点を重視した。
- `$ref` による分割参照を追加（相対パスのみ許可、リモート URL と循環参照は禁止）。設定の再利用と差分管理を容易にするため。
- 未知キーの温存は `serde(flatten)` で実装する方針とし、後方互換性を確保する。

### [HIST:DECISION:D006] 2026-11-07 本文抽出は密度推定の自前実装を第一候補とする
[HIST-TAG: category=DECISION id=D006 topics=extract,readability,markdown,htmd]
- `@mozilla/readability` 相当の処理は Rust では `readability` クレートが候補だが、`scraper` との型の相性に不確実性がある。
- 方針: `core/extract/` に密度推定（段落数・テキスト密度・リンク密度）を純粋関数として実装し、外部クレートの挙動に依存しない。Markdown 化は `htmd` を用いる。
- 影響: 抽出失敗の判定（`W3001` / `W3002`）を自前で行えるため、フォールバックの制御が明確になる。

### [HIST:MILESTONE:M002] 2026-11-09 M2（コア実装）完了 <a id="hist-milestone-m002"></a>
[HIST-TAG: category=MILESTONE id=M002 topics=implement,ports,core,adapters,usecases,ui,tests]

- ポート（`REF:src/ports/`）→ `core`（純粋ロジック）→ アダプタ（HTTP・取得・設定・エンジン評価・状態保存）→ ユースケース → CLI・対話 UI の順に実装し、M2 の全項目を完了した。
- 検証: `cargo test --locked --offline` で lib 111 / architecture 9 / assets 4 / contract 8 / integration 13 が通過。`cargo clippy --all-targets -- -D warnings` も通過。
- 設計判断: セッション単位のクォータは CLI 呼び出しをまたぐため、カウンタに `session_key` を持たせ、`Guard` がキーの変化時にセッション枠のみを初期化する方式にした。
- 設計判断: 警告コードの発行元を仕様（`REF:docs/specifications/errors.md` §3）どおりに固定し、`ExtractOutcome` / `Converted` / `FetchedDocument` の警告をコード付き（`Diagnostic`）に変えた。文字列だと受け取る層がコードを推測することになり、`W4001` と `W4003` の取り違えが起きたため。
- 設計判断: 文書の初回登録は警告ではないため `W4001` を出さない。`W4001` は「抽出に失敗した結果を破棄した」場合に限る。

### [HIST:SPEC-FIX:F003] 2026-11-09 警告コード W4002 / W4005 / W4006 の整理
[HIST-TAG: category=SPEC-FIX id=F003 topics=warning,errors,spec,drift]

- 仕様と実装で警告コードの意味が食い違っていたため、仕様書の表を正として実装を合わせた。
- `W4002`: 「エンジン定義の重複を無視した」。発行元は定義読込（`REF:src/adapters/engine/loader.rs`）。
- `W4005`: 「マージ時に重複 URL を除去した」。発行元は検索の正規化（`REF:src/usecases/search.rs`）。
- `W4006`: 仕様書の表に存在しない。実装でも使用していないため、コード表に追加しない。
- あわせて `W1001`（端末でないのに装飾を要求された）と `W2001`（レート制限の待機）を実際に発行するようにし、`W3004`（再取得で見出し数が変化）を追加した。宣言だけされて発行されないコードは、利用者にとって存在しないのと同じであるため。
- この不変条件は `REF:tests/architecture.rs` の `warning_codes_are_emitted_where_spec_says` で機械検査する。

### [HIST:DECISION:D007] 2026-11-09 配布は Linux x86_64 の単一バイナリ 1 種類とする
[HIST-TAG: category=DECISION id=D007 topics=release,ci,dist,binary]

- ユーザー指示により、リリース時にビルドする成果物は Linux x86_64 の実行ファイル 1 種類のみとした。
- 配布用プロファイル `release-dist`（`REF:Cargo.toml`）で LTO と `strip` を有効にし、約 9.4 MiB の単体ファイルにする。`panic = "abort"` も指定し、実行時サイズを抑える。
- リリースは `REF:.github/workflows/release.yml` がタグ push（`v*`）で実行し、`llmsearch-<version>-x86_64-unknown-linux-gnu.tar.gz` と SHA256 を添付する。リリースノートは GitHub が自動生成する。
- 却下案: 複数 OS・複数アーキテクチャのマトリクスビルドは、現時点で必要とされていないため見送った。追加する場合は同じワークフローに `strategy.matrix` を足すだけで済む。
- 削除: 用途のない Pages デプロイ用ワークフロー（旧 `deploy.yml`）は誤って走る余地があるため削除した。

### [HIST:MILESTONE:M003] 2026-11-09 M3・M4 完了と v0.1.0 の公開 <a id="hist-milestone-m003"></a>
[HIST-TAG: category=MILESTONE id=M003 topics=release,m3,m4,merge,tag,v0.1.0]

- PR #1 を `main` へマージし、`v0.1.0` をタグ付けして公開した。成果物は `llmsearch-v0.1.0-x86_64-unknown-linux-gnu.tar.gz`（3.9 MiB）と SHA256。
- リリースワークフローはタグ push で Build → Package → Smoke test（`--version` / `engines list` / `config show`）→ Upload を実行し、すべて成功した。
- M3 の残項目だった容量管理・保持期間・E2E を実装し、`tests/e2e.rs` を追加した（実ネットワークは `LLMSEARCH_E2E_LIVE=1` のときだけ。ユーザー指示により今回は未実施）。
- 教訓: サンドボックス再起動で `/home/user/build` が消えると `cargo` も消える。`git` の参照も巻き戻る場合があるため、作業前に `git fetch` してから `git reset --hard origin/<branch>` で合わせる（今回は退避したコミットを `cherry-pick` で載せ直した）。

### [HIST:SPEC-FIX:F004] 2026-11-09 検索結果 URL がエンジンのリダイレクト URL のままになる問題を修正
[HIST-TAG: category=SPEC-FIX id=F004 topics=redirect,extract,search,fetch,url]

- 症状: 検索結果の URL が `//<engine>/l/?uddg=<実 URL>` のようなエンジン側のリダイレクト URL のまま出て、`read` しても検索結果の中身を読めなかった。
- 原因 1: `unwrap_redirect` が生の `href` を `url::parse` していたため、プロトコル相対（`//host/...`）の URL を解釈できず、変換が黙って無効化されていた。`Transform::UnwrapRedirect` が基準 URL（`base_url`）を受け取るようにし、相対・プロトコル相対を絶対化してから解釈するようにした。値の二重エンコードと、リダイレクトがリダイレクトを包む入れ子（2 段）も解く。
- 原因 2: エンジン定義の書き漏らし（`unwrap_redirect` の指定漏れ）があると、抽出段階では防げなかった。`core/search.rs` の `unwrap_redirects` で全結果 URL を正規化時に再検査し、展開した場合は `W4006` を出す。判定は `core/url.rs` の `target_of_redirect`（既定キー）。
- 原因 3: 取得時、中継ページが HTTP の 3xx ではなく `<meta http-equiv="refresh">` やスクリプトの location 遷移で返ると、`read` が中継ページを「記事」として読んでいた。`adapters/extract` が `html_redirect_target` で検出し、`maxRedirects` を上限にたどり直す。
- 仕様: `REF:docs/specifications/engine-definitions.md` §4.7（リダイレクト URL の展開）を追加し、`W4006` を `REF:docs/specifications/errors.md` の警告一覧へ追加した。
- 検査: プロトコル相対・入れ子・二重エンコードの展開（`src/core/extract.rs`）、`W4006` の発行元（`tests/architecture.rs`）、中継ページの追従（`tests/integration.rs`）、同梱 HTML エンジンが `unwrap_redirect` を持つこと（`tests/contract.rs`）。

### [HIST:DECISION:D008] 2026-11-14 HTTPS の検証にシステムの CA ストアを使う
[HIST-TAG: category=DECISION id=D008 topics=tls,ca,network,https,security]

- 症状: 実運用環境（Muse）で `tls.caFile` を指定しない限り、すべての HTTPS 取得が `E2001` になった。原因は実装ではなく環境で、その VM は TLS を MITM しており、curl は `CURL_CA_BUNDLE` / `SSL_CERT_FILE` でその CA を信頼しているのに、llmsearch の reqwest（`rustls-tls`）は同梱の webpki-roots しか見ていなかった。`main` でも同じ挙動で、M5 の不具合ではない。
- 対応: `REF:src/adapters/tls.rs` を追加し、`tls.verify` が真のときだけシステムのルート証明書を読んで reqwest に追加する。参照順は `tls.caFile` → `SSL_CERT_FILE` / `CURL_CA_BUNDLE` / `REQUESTS_CA_BUNDLE` → 代表的なシステムバンドル（`/etc/ssl/certs/ca-certificates.crt` 等）→ システムの証明書ディレクトリ（`SSL_CERT_DIR` / `/etc/ssl/certs`）。
- 設計判断: `rustls-native-certs` は vendored 依存に無く（サンドボックスは crates.io へ到達できない）、追加できないため PEM / DER の読み込みを自前で実装した。読んだ証明書はプロファイルと設定値をキーにキャッシュし、送信のたびに再読込しない。
- 設計判断: `tls.caFile` は従来どおり最優先とし、読めない場合は `E2008` で停止する（黙って検証を緩めない）。システムストアの読み取り失敗は環境差が大きいため警告にとどめ、従来どおり webpki-roots で検証する。
- 設計判断: `tls.verify = false` のときはシステムストアを読まない（検証しない設定でわざわざ信頼点を増やさない）。
- 検査: ローカルのプライベート CA を使う HTTPS サーバに対する `REF:tests/tls.rs`（7 件）と、実バイナリでの 7 ケース（信頼・拒否・`caFile` 優先・`E2008`・キャッシュ・`verify=false`）。

### [HIST:SPEC-FIX:F005] 2026-11-14 抽出結果が 0 件の応答を再試行する
[HIST-TAG: category=SPEC-FIX id=F005 topics=retry,extract,e4004,w4004,spec,drift]

- 症状: `--json search` が一度だけ `E4004`（抽出規則に一致する要素が 1 件も無い）を出し、直後のテキスト再実行では成功した。
- 判断: 送出側の一時的な揺れ（中継ページ・版面の一部違い）として扱い、`REF:src/adapters/engine/eval.rs` の `evaluate` が同じ送信を `retry.maxAttempts` まで繰り返す。HTTP 層の再試行とは別系統で、応答は成功している場合にだけ動く。範囲は仕様 `network.md` §3 の `maxAttempts`（1〜5）に合わせた。
- 再試行のたびに `W4004` を記録し、成功時は結果の警告に、失敗時は `E4004` の `warnings` に含める（警告が最終的なエラーに吸われて消えないようにするため）。
- 失敗時の `detail` には応答の先頭 200 文字だけを入れ、本文全体は出さない。
- 仕様: `REF:docs/specifications/network.md` §3、`REF:docs/specifications/agent-integration.md` §3.3。
- 検査: `REF:tests/m6.rs`（「応答が揺れる」偽 HTTP で試行回数・成功時の警告・失敗時の `E4004`・`enabled=false` で再試行しないことを確認）。

### [HIST:SPEC-FIX:F006] 2026-11-14 `--json` の全コマンド統一と秘匿情報の伏字化
[HIST-TAG: category=SPEC-FIX id=F006 topics=json,cli,secret,errors,e5001,drift]

- `Renderer::envelope()`（`REF:src/ui/render.rs`）を追加し、全イベントの共通枠（`v` / `event` / `session` / `at`）を 1 か所で付与するようにした。従来はハンドラごとに書いており、書き漏らしが起きていた（`REF:docs/specifications/agent-integration.md` §2.1）。
- `engines` / `engine` / `network` / `filters` / `config` / `quota` / `history` の各サブコマンドが `--json` でイベントを出すようにした。生の設定 JSON を出していた `network show` / `filters show` / `history export` も封筒に入れる（`REF:docs/specifications/agent-integration.md` §2.2）。
- `error` イベントに `warnings` を追加。`AppError` が警告を持てるようにし、失敗に至る過程の警告を失わないようにした。
- 秘匿情報: 送信エラーの文字列（`E2001` / `E2002` / `E2004` の `details`）、`engines show` の定義値（`TmplValue::Explicit` と URL の秘匿パラメータ）、検索結果の表示 URL を伏せるようにした（`REF:src/core/secret.rs`）。`--dry-run` のヘッダも認証・Cookie 類を伏せる。取得用の URL はセッション内の実体をそのまま保持し、表示だけを伏せる。
- セッション不在時の識別子解決を `E5001` に統一した（`REF:src/ui/commands.rs` の `resolve_target`）。従来は暗黙にセッションを作ってから `E1006` を返していた。URL を直接指定した場合は従来どおり取得できる。
- `AppError::hint` を実際に表示に使い、`AppError::message()` が `ui.locale` を反映するようにした。
- `E2007` は初期リリースでは発行しないことを `REF:docs/specifications/errors.md` §2.2 に明記した（応答サイズ超過は打ち切り + `W3003`）。
- 検査: `REF:tests/m6.rs`（9 件）。

### [HIST:SPEC-FIX:F007] 2026-11-14 robots.txt を実際に強制する
[HIST-TAG: category=SPEC-FIX id=F007 topics=robots,e2006,fetch,cache,quota,issues-13]

- 症状: `REF:src/core/robots.rs` に解析ロジックがあるだけで呼び出し元が無く、`Disallow` のページも取得できていた（Issue #13）。`E2006` も発行されなかった。
- 対応: `REF:src/adapters/robots.rs` の `RobotsGate` を追加し、本文取得の前に「オリジン単位（`scheme://host[:port]`）」で robots.txt を判定する。拒否された場合は `E2006`。取得は `HttpClient::send_blocking` をそのまま使うため、プロファイルのプロキシ・TLS・レート制限・再試行が効く。
- 設計判断: 判定結果は `<state-dir>/cache/robots.json` に「オリジン → 取得時刻 + 解析結果」で保持し、`network.robots.ttlMinutes` の間は再利用する（同じホストの文書ごとに取り直さない）。取得に失敗した場合、`onError=allow` は「規則なし」を同じ保持時間だけ保持する。ファイルが壊れていれば空として扱い、取得を止めない。
- 設計判断: robots.txt の取得はクォータを消費しない。消費はユースケース層しかしないため、アダプタからの取得は自動的に 0 となる。
- 設計判断: `E2006` は `classify()` で `Fatal` のままとし、robots の拒否で別エンジンへフォールバックしない（拒否は取得先の問題であり、検索エンジンの問題ではない）。
- 設計判断: `respect=false` のときは判定もファイルの読み書きも行わず、履歴の `fetch` レコードに `robotsSkipped: true` を残す。`doctor` は `[warn]` を出す（従来どおり）。
- 副次修正: `REF:src/usecases/document.rs` の `load()` は「保存された本文」を読み直していたため、`respect=false` や `--no-cache`（保存しない経路）で必ず `E3001` になっていた。取得した本文を `Fetched.markdown` として持ち、保存の有無に関わらずその場で使うようにした（保存しない方針は変えない）。
- 仕様: `REF:docs/specifications/network.md` §6、`REF:docs/specifications/search.md` §5.3、`REF:docs/specifications/document-fetching.md` §1。
- 検査: `REF:tests/m7.rs`（拒否・取得成功・`onError=deny`・`respect=false`・キャッシュ再利用・クォータ非消費）と実バイナリでの 6 ケース。

### [HIST:SPEC-FIX:F008] 2026-11-14 `Retry-After` を再試行の待機時間に使う
[HIST-TAG: category=SPEC-FIX id=F008 topics=retry,retry-after,e4003,http,spec,issues-15]

- 症状: `Retry-After` はエラー詳細の文字列に混ぜて表示するだけで、待機時間には使われていなかった（Issue #15）。
- 対応: `REF:src/core/retry.rs` の `parse_retry_after_ms(value, now)`（純粋関数）で秒数と HTTP 日付（`RFC 1123`）を解釈し、`AppError::retry_after_ms` として運ぶ。`respectRetryAfter` が真で解釈できた場合はその値をそのまま待つ（揺らぎは加えない）。`maxBackoffMs` を超える場合は再試行せず `E4003` を返す。解釈できない値は指数バックオフへ戻す。
- 副次修正: 再試行の可否判定（`REF:src/adapters/http.rs` の `retryable`）が状態番号をエラー詳細の文字列から解析していたため、`Retry-After` が付いた応答（`HTTP 503（Retry-After: 1）`）が再試行されなかった。`AppError::status` に状態番号を持たせ、詳細文の解析に頼らないようにした。
- 設計判断: `Retry-After` が付くのは `4xx` / `5xx` 応答だけなので、抽出結果 0 件の再送（F005）には適用しない。
- 仕様: `REF:docs/specifications/network.md` §3。
- 検査: `REF:tests/m7.rs`（上限内で待機・上限超過で `E4003` ・`respectRetryAfter=false` ・解釈不能）と実バイナリでの 3 ケース（待機 1.01 秒 / 打ち切り / 無視して 0.11 秒）。

### [HIST:SPEC-FIX:F009] 2026-11-14 `redirectPolicy` ごとの 3xx の扱い
[HIST-TAG: category=SPEC-FIX id=F009 topics=redirect,3xx,e2003,e2004,http,issues-17]

- 症状: `send_once` が `status >= 400` でしかエラーにしないため、`never` でも 3xx が成功扱いになり（本文は空）、`manual` の `Location` も使われず、`maxRedirects` の `0` も HTML 中継ページの追従で無視されていた（Issue #17）。
- 対応: 3xx を `redirectPolicy` で分岐する。`never` は `E2003`（`reason = リダイレクトを許可しない`）。`manual` は `Location` を解決して `final_url` に入れ、本文を空にして `Ok` を返す（追うかどうかは呼び出し側の判断）。`follow` で追いきれなかった 3xx は `E2004`。`Location` が解決できない `manual` も `E2004`。
- 対応: HTML 中継ページの追従上限を `max_redirects.max(1)` から `max_redirects` に戻し、`0` のときは 1 hop も追わないようにした。
- 設計判断: `manual` は「追わないが行き先は返す」とした。3xx を握りつぶすと `outline` / `read` が空本文に対して「JavaScript 依存」の警告を出すだけになり、利用者が気付けないため。
- 仕様: `REF:docs/specifications/network.md` §8.3。
- 検査: `REF:tests/m7.rs`（`never` で `E2003` / `never` で 2xx は成功 / `manual` で `Location` を返す / `maxRedirects=0`）と実バイナリでの 4 ケース（`follow` で追従・`never` で `E2003` ・`manual` で空本文・`maxRedirects=0` で `E2004`）。

### [HIST:SPEC-FIX:F010] 2026-11-14 クォータの消費を仕様どおりに数える
[HIST-TAG: category=SPEC-FIX id=F010 topics=quota,metrics,chars,results,fallback,issues-18]

- 症状: 消費が仕様とずれていた（Issue #18）。`fetch` が取得した本文の文字数を `chars` に加算していた。検索の `results` がフィルタ後の `page_hits.len()` だった。フォールバックは成功した 1 回分しか `searches` を消費しなかった。
- 対応: `REF:src/usecases/document.rs` の `fetch` は `fetches` のみを消費する（`chars` は `read` が出力した分だけ）。`REF:src/usecases/search.rs` の `run` は `results` にフィルタ前の取得件数を入れ、`searches` に「送信した回数」（フォールバックで試したエンジン数 + 同一エンジン内の再送回数）を積む。
- 設計判断: 消費は `pending` に積み、**操作が成功したときだけ** `Guard::consume_all` で永続化する。全ての候補が失敗した場合は `pending` を捨てるため消費は 0 のままになる（仕様 `quotas.md` §3.2）。次に試すエンジンの判定は `guard.check(Searches, pending.searches + 1)` のように「既に送った分 + これから送る 1 回」で行う。
- 仕様: `REF:docs/specifications/quotas.md` §2.2 / §3.1 / §3.2。`history show` は本文を再出力しない（メタデータと記録のみ）ため消費しないことを明記した（従来の「`chars` のみ加算」は実装と矛盾していた）。
- 検査: `REF:tests/m7.rs`（`outline` で `chars` を消費しない / `read` で消費する / フィルタ前の件数 / フォールバックで 2 回 / 全滅で 0 回）と実バイナリでの 3 ケース（`outline` で `fetches=1, chars=0` → `read` で `chars=46` → 追加の `read` で `chars=91`）。

### [HIST:SPEC-FIX:F011] 2026-11-19 `config show/path/init` を仕様へ適合させる
[HIST-TAG: category=SPEC-FIX id=F011 topics=config,show,path,init,origin,issues-11]

- 症状: `config show` は 8 キーのみで由来（`argv` / `env` / `file` / `default`）を出さず、`config path` は状態ディレクトリと同梱 `settings.json` の 2 行のみ、`config init` は `settings.json` しか書き出さなかった（Issue #11。仕様 §7.1〜§7.3 違反）。
- 対応: `REF:src/usecases/config.rs` に `describe` / `paths` / `init` の 3 関数を置き、表示の組み立てを UI からユースケースへ移した。`ConfigRow { key, value, origin, source }` と `PathRow { label, path, used }` を返し、`REF:src/ui/render.rs` は整形だけを行う。
- 設計判断: 由来は「マージ後の値からは復元できない」ため、読み込んだ `settings.json` の生 JSON を再帰走査してキーの有無を確かめる。`--config` / `LLMSEARCH_CONFIG` は全キーについて `argv` / `env` を優先する。`$ref` の解決先も `resolved.sources` に入るため `file` の根拠になる。
- 設計判断: `config path` は「読んだファイル」と「存在しない候補」を同じ一覧に並べ、`[使用]` / `[候補]` で区別する（仕様 §7.2 の「存在しない候補もあわせて表示する」）。並びは設定 → 資源（network / filters / quota）→ エンジン → 状態ディレクトリ。
- 設計判断: `config init` は 4 ファイルのうち既存のものを飛ばして残りを書き出す（1 つの既存ファイルで全部を諦めない）。飛ばしたパスは表示し、終了コードは `0`。`--force` で全上書き。
- 仕様: `REF:docs/specifications/configuration.md` §7.1〜§7.3。
- 検査: `REF:tests/m8.rs`（由来 4 種の判定・`[候補]` の表示・4 ファイルの雛形・既存ファイルの保持）。

### [HIST:SPEC-FIX:F012] 2026-11-19 `quota reset` を履歴に記録する
[HIST-TAG: category=SPEC-FIX id=F012 topics=quota,reset,history,audit,issues-19]

- 症状: `quota reset` は `counters.reset(scope)` のみで履歴を残さず、「誰がいつ何をリセットしたか」を追えなかった（Issue #19。仕様 §6.1 違反）。
- 対応: `REF:src/ui/commands.rs` の `run_quota` に `record_quota_reset` を追加し、`EventType::Quota` のレコードを 1 件追記する。`payload` は `action=reset` / `scope` / `policy` / `note`、`cost` はリセット前、`remaining` はリセット後の消費量。
- 設計判断: リセット前の値はリセット前に `Counters` から読み、リセット後の値は読み直さずに「スコープに応じて 0 になった項目」を差分で求める（同じ読み込みを 2 回しない）。
- 設計判断: 履歴の追記に失敗してもリセットは成功として扱い、`Reporter::warn` で 1 行通知する。監査の失敗で解除を巻き戻すと、上限に張り付いたまま操作できなくなるため。
- 副次修正: リセット前後の値は「リセットした単位」の消費量を採る（`session` / `day` / `window` / `total`）。単位の違う計測値を足し合わせると、`scope=day` の記録にセッションと累積の分まで乗り、実バイナリの確認で 2 クエリ分が 6 と表示された。
- 副次修正: `cache.enabled=false`（`LLMSEARCH_NO_CACHE=1` を含む）を本文キャッシュの読み書きへ実際に反映した（従来は `--no-cache` だけが効いていた）。
- 仕様: `REF:docs/specifications/quotas.md` §6.1、`REF:docs/specifications/errors.md` §3。
- 検査: `REF:tests/m8.rs`（`quota reset` 後の履歴レコードの種別・`scope`・ポリシー ID・`cost` / `remaining`）。

### [HIST:SPEC-FIX:F013] 2026-11-19 設定探索順を直し、`LLMSEARCH_CONFIG` を実装する
[HIST-TAG: category=SPEC-FIX id=F013 topics=config,search-path,env,llmsearch-config,issues-20]

- 症状: `candidate_paths` が「利用者設定 → 状態ディレクトリ」の順で畳み込んでいたため、仕様 §2.3 と逆（状態ディレクトリが弱い）になっていた。`LLMSEARCH_CONFIG` は未実装で `--config` だけが効いた。仕様 §4 の環境変数の多くが未実装で、逆に仕様表に無い変数（`LLMSEARCH_SEARCH_LIMIT` 等）が実装されていた（Issue #20）。
- 対応: `candidate_paths` を「利用者設定 → 状態ディレクトリ」の順（後勝ちの畳み込みで状態ディレクトリが強い）に直し、`LLMSEARCH_CONFIG` を優先度 2 として追加した。指定先が存在しない場合は `E1003`（黙って既定値へ落ちない）。
- 対応: 状態ディレクトリ配下の資源（`network/` など）と `settings.json` の位置を揃え、`config init` の書き出し先と一致させた。
- 対応: 環境変数表を仕様へ反映した（`LLMSEARCH_FILTERS` と既存の `LLMSEARCH_SEARCH_*` などを追記）。解釈できない数値・真偽値は捨てずに `E1004` とした（従来は黙って無視）。
- 設計判断: 探索順の判定は「候補の並び」と「畳み込みの向き」を 1 か所（`candidate_paths` と `load`）に閉じ、ユーザー設定ディレクトリは読めた場合だけ重ねる。指示の有無（`--config` / `LLMSEARCH_CONFIG`）と存在しない状態を混同しない。
- 仕様: `REF:docs/specifications/configuration.md` §2.3 / §4。
- 検査: `REF:tests/m8.rs`（状態ディレクトリが利用者設定を上書きする・`LLMSEARCH_CONFIG` が効く・不在で `E1003`・不正値で `E1004`）。

### [HIST:SPEC-FIX:F014] 2026-11-19 `search.merge` のラウンドロビン統合を実装する
[HIST-TAG: category=SPEC-FIX id=F014 topics=search,merge,round-robin,quota,issues-22]

- 症状: `core::search::merge_round_robin` に呼び出し元が無く、`search.merge=true` でも `candidate_engines` の最初の成功で return していたため、実質フォールバックとして動いていた（Issue #22。仕様 §7.4 違反）。
- 対応: `REF:src/usecases/search.rs` を `run_fallback` / `run_merge` に分けた。`run_merge` は `search.engines` を列挙順に逐次呼び、成功した結果を `merge_round_robin` で交互に統合する。重複 URL の除去件数は `W4005`、由来エンジンは `engine` に付し、`id` / `rank` は統合後に 1 回だけ振り直す。
- 設計判断: 一部のエンジンが失敗しても 1 つでも結果があれば成功として返し、失敗はエラーコード付きの警告 1 行にする。全滅時のみ最初のエラー（無ければ `E4001`）を返す。フォールバックは適用しない（列挙が利用者の意思であるため）。
- 設計判断: クォータは送信した回数だけ `searches` を消費し、`results` は各エンジンのフィルタ前件数の合計とする。統合結果を返す以上は操作として成功であり、失敗した送信も消費に含める（`quotas.md` §3.2 の「操作が成功した場合は送った回数だけ」）。
- 設計判断: `search.merge=true` かつ `search.engines` が空の設定は `Settings::validate()` が `E1004` とする（既存の検証を維持）。`run_merge` は防御的に空なら `E4002`。
- 仕様: `REF:docs/specifications/engine-definitions.md` §7.4、`REF:docs/specifications/search.md` §1.2。フォールバックの警告コードの記述が実装（`W4003`）と食い違っていたため `W4005` から `W4003` へ直した。
- 検査: `REF:tests/m8.rs`（交互の順序・重複除去・由来エンジン・一部失敗時の継続・全滅時のエラー・クォータの送信回数）。

### [HIST:DECISION:D030] 2026-11-19 設定・状態ディレクトリ配下の配置を仕様どおりに揃える
[HIST-TAG: category=DECISION id=D030 topics=state-dir,config,layout,migration]

- 背景: 状態ディレクトリ側の `settings.json` を `config/settings.json`、資源を `config/network/` に置いていたが、仕様 `REF:docs/specifications/configuration.md` §2.3 は「状態ディレクトリの `settings.json`」、§7.3 は `network/default.json` を状態ディレクトリ直下の兄弟として書くよう求めており、`config init` の書き出し先とも食い違っていた。
- 決定: `<state.dir>/settings.json`, `<state.dir>/network/`, `<state.dir>/filters/`, `<state.dir>/quotas/`, `<state.dir>/engines/` に統一した（探索と書き出しの両方）。
- 影響: 旧配置（`<state.dir>/config/settings.json`）に置いた利用者設定は読まれなくなる。`config init` が新しい位置へ雛形を書くため、移行は「`config show` の由来が `default` になっているキーを `config init` の雛形へ移す」手順になる。リリース前（v0.1.1 未満）の開発経緯内の変更であり、旧配置を読む互換コードは残さない（探索順を二重に持つと `config path` の表示が曖昧になるため）。
- 検査: `REF:tests/m8.rs` の探索順・`config path`・`config init` の各ケースと実バイナリでの確認。

### [HIST:SPEC-FIX:F015] 2026-11-19 `--json` の生テキスト経路を無くし、`refine` と対象解決を仕様へ戻す
[HIST-TAG: category=SPEC-FIX id=F015 topics=json,refine,target,e5001,issues-4,issues-5,issues-7,issues-9]

- 経緯: M5 で起票した #4 / #5 / #7 / #9 の多くは M6 までに直っており、 Issue 本文の現状記述は古くなっていた。M9 では現行コードと実バイナリで再監査し、残っていた差分だけを直した。
- 対応（#4）: `Renderer::envelope()` が全イベントへ `v` / `event` / `session` / `at` を付け、`at` は `%Y-%m-%dT%H:%M:%SZ`。`done` / `error` にも付く。`refine` は `previousQuery` と `results[]` / `warnings[]` / `quota` を持ち、`outline` は `document` イベントを先に出す。`engines list` の `policy` は `first-wins`。
- 対応（#5）: `history clear` と `history export --format markdown` に `--json` 分岐が無く生テキストを出していたため、`history` イベント（`removed` / `format`）を出すようにした。`quota reset` は `quota` イベント（`action` / `scope` / `policy` / `metrics`）を出す。`engines list` の `apiKey` は日本語の説明文から `not-required` / `configured` / `missing` の識別子へ変え、参照する環境変数名を `apiKeyEnvs` に分けた（テキスト表示は従来どおり日本語の見出しに変換する）。
- 対応（#7）: 仕様に無い `--previous` を CLI から削除した。変更前の検索語は常にセッションの `last_query` とし、無ければ `E5001` と回復手順を返す。`search_uc::refine` が履歴に `refine` を残す。
- 対応（#9）: 識別子指定でセッションが無い場合は `E5001`（暗黙作成しない）、セッション内に無い識別子は `E1006`、`next` のセッション無しも `E5001` と hint にする。仕様 `REF:docs/specifications/cli-interface.md` §3.2 を実装に合わせて書き分けた。
- 検査: `REF:tests/m9.rs`（refine の履歴と `--previous` の拒否、対象解決の E5001 / E1006、封筒の `at`、`apiKey` の識別子、`history clear` / `quota reset` のイベント）。

### [HIST:SPEC-FIX:F016] 2026-11-19 表示 URL の伏字化を 1 か所に集約する
[HIST-TAG: category=SPEC-FIX id=F016 topics=secret,redaction,url,outline,read,issues-12]

- 症状: 検索結果の一覧は `core::url::redact` を通していたが、`outline` / `read` の見出しヘッダと `[untrusted]` 行、`document` イベントの `url` / `finalUrl`、`content` イベントの `url` は生の URL を出していた。実バイナリで `https://one.example/token=SECRETVALUE1` がそのまま表示されることを確認した。`engines test` のテキスト（`--raw` 含む）も同様だった。
- 対応: `src/ui/commands.rs` の `display_url()` を全表示経路の入口にした。`display_document()` は表示専用の複製を作り、URL と URL 由来のタイトル（`<title>` が無いページでは URL がタイトルになる）を伏せる。`read` の `S0` 見出しも同じ理由で伏せる。
- 対応: `core::url::redact` にパス中の `名前=値` の伏字化を足した。クエリ名の一覧（`token` / `key` など）と同じ基準で判定し、パス全体は置換しない（無関係な語を巻き込まないため）。環境変数から解決した秘匿値は、クエリ名に依らず URL 文字列の一致で伏せる。
- 対応: robots.txt の取得失敗理由（`E2006` の `details`）は `reqwest` のエラー文字列を含むため、`RobotsGate::with_secrets()` で受け取った秘匿値を `redact_text` で伏せてから `details` に入れる。
- 設計判断: セッションに保持する取得用 URL は実体のまま（伏字化すると再取得できない）。伏字化は表示と JSON の境界だけで行う。
- 検査: `REF:tests/m9.rs`（クエリ・パス・環境変数値の伏字化、無関係なパスの非変更）。

### [HIST:DECISION:D031] 2026-11-19 エラー文言の言語は `Renderer` が決め、設定失敗時は `ui.locale` を先読みする
[HIST-TAG: category=DECISION id=D031 topics=errors,locale,i18n,config,issues-23]

- 背景: `AppError` の `Display` は `Locale::Ja` 固定で、`message()` / `hint()` は locale を受ける。`Renderer::error()` は `self.locale()` を使うため通常経路は正しいが、設定の読み込み・検証で失敗すると `App` が無く `app.locale()` を呼べず、`ui.locale=en` でも日本語で表示されていた（実バイナリで確認）。
- 決定: `Display` は日本語固定のまま（`tests` とログの決定性を保つ）。利用者向けの文言は必ず `Renderer` か `err.message(app.locale())` を通す。`src/main.rs` は `build` の前に `config_uc::peek_locale()` で `ui.locale` だけを読み、`Renderer` に反映する。先読みの失敗は握りつぶし、本来のエラーを `build` が報告する。
- 決定: `E2007`（応答サイズ超過）は初期リリースで発行しない。仕様 `REF:docs/specifications/errors.md` §2.2 に理由（打ち切り + `W3003` で継続する）を明記済みで、コードは将来の発行に備えて残す。
- 検査: `REF:tests/m9.rs`（`message` / `hint` の locale 差）と実バイナリ（`ui.locale=en` での `E4002` / `E5001`）。

### [HIST:DECISION:D032] 2026-11-19 ドキュメントのテンプレート残骸と実装と異なる記述を片付ける
[HIST-TAG: category=DECISION id=D032 topics=docs,guide,readme,stale-path,issues-21]

- 背景: `GUIDE.md` は「テンプレートの使い方」「応用パターン（大規模プロジェクト）」「よくある課題」などテンプレート配布元の説明を残したままだった。README 末尾も「このテンプレート自身は MIT」と書いていた。`docs/designs/context-assembly.md` には TypeScript 時代のパス（`src/core/outline/extract.ts` など）が 11 か所残っていた。
- 決定: `GUIDE.md` の §7〜§9 をこのリポジトリの運用（ドキュメントの増やし方・エージェントへの指示・つまずいたときの対処）に置き換えた。`dependencies/` の移設手順は配布元の説明なので削った（実体は `REF:docs/developers.md` と `scripts/bootstrap-toolchain.sh` にある）。
- 決定: 設計書のパスはすべて実装（`src/core/outline.rs` / `src/core/context.rs` / `src/ui/render.rs` など）へ直した。仕様に残っていた未実装機能（`--profile`、`--no-filter=all`、`read --heading`、`export --with-body`）は `REF:docs/plans.md#unplanned` に移し、仕様からは外した。
- 決定: `--no-filter` は値なしの真偽フラグとし、既定の除去要素は常に残す（安全性のため無効化手段を提供しない）。設計書が `--no-filter=all` を実装済みのように書いていたのを直した。
- 検査: `REF:docs/script/verify-docs.py`（見出し一致・状態行・REF の実在・SYNC 一致）と、`docs/designs/` に `.ts` パスが残っていないことの grep。

### [HIST:DECISION:D033] 2026-11-19 表示言語を英語に固定し、エンジンへ送る言語を `search.language` に一本化する <a id="hist-decision-d033"></a>
[HIST-TAG: category=DECISION id=D033 topics=i18n,locale,language,search-language,accept-language,ui-locale]

- 背景: `ui.locale` は存在するのに実際のメッセージは日本語固定で、英語を頼んでも日本語が出ていた（M9 の監査で確認）。またエンジンへ送る言語は `defaults.locale`・ネットワークの `acceptLanguage`・各エンジン定義の直書きに散っており、同じ言語を 3 か所で別々に決めていた。
- 決定: メッセージ（エラー・警告・検証・進捗・対話 UI）は常に英語とし、`Locale` 型・カタログ・`ui.locale`・`LLMSEARCH_UI_LOCALE`・`App::locale()` / `Renderer::set_locale()` / `peek_locale()` を削除した。`AppError` の `message()` / `hint()` は locale を取らない。
- 決定: エンジンへ送る言語は `search.language`（既定 `en`、BCP 47）だけが決める。`--language` と `LLMSEARCH_SEARCH_LANGUAGE` で上書きでき、`Bootstrap.language` が `ensure_valid()` の前に設定値へ上書きする。値は `{{language}}`（主言語）/ `{{locale}}`（タグ全体）と、定義が `Accept-Language` を書いていない場合の補完ヘッダの 3 経路で同じものを使う。
- 決定: `defaults.locale`・ネットワークの `acceptLanguage`・`ui.locale` は廃止し、残っていても実行を止めず `W1002` で 1 行告知する。`W1002` は `Resolved::checks` から `Resolved::warnings` へ写して開始前に stderr（`--json` では各イベントの `warnings`）へ届ける（それまで `unknown_key_warnings()` がどこからも呼ばれず、警告が出ていなかった）。
- 決定: DuckDuckGo の `kl` は「地域と言語の固定対」しか取れないため同梱定義から外し、言語は `Accept-Language` で届ける。Brave は `search_lang={{language}}`、SearXNG は `language={{language}}` を定義側で持つ。
- 検査: `REF:tests/m10.rs`（19 件。既定 `en`、`--language` の解決と `E1004`、`Accept-Language` とクエリの配線、定義側ヘッダの優先、廃止キーの `W1002` と実行継続、英語化）と `REF:tests/architecture.rs` の `no_japanese_in_source_literals` / `no_japanese_in_bundled_display_strings`。実バイナリで `--help` 37 画面、`E1001` / `E1002` / `E1004` / `E1007` / `E4002` / `E5001`、`config show` の 29 キー、旧 `ui.locale` / `acceptLanguage` の `W1002`、疑似 tty の対話メニュー、ローカル HTTP スタブで `--language ja` / `pt-BR` / `de` がクエリと `Accept-Language` の両方に届くことを確認。

### [HIST:SPEC-FIX:F017] 2026-11-23 配布互換ゲートの `E1003` を、ステージの冪等化と埋め込み既定で直す <a id="hist-spec-fix-f017"></a>
[HIST-TAG: category=SPEC-FIX id=F017 topics=distribution,assets,ci,e1003,embedded,idempotent,m11]

- 症状: CI の Build & Distribution Compatibility が `error: E1003 cannot read configuration file / detail: network profile 'default' was not found` で失敗していた。M10 以前（run #47、develop `69e3161`）から同じ失敗で、M10 の変更とは無関係だった。
- 特定: CI ランナーへ一時的な診断ステップを入れ、ステージ後の実ツリーを GitHub API のアノテーションで読んだ。`target/compatibility-package/assets/assets/network/default.json` にだけ実体があり、`assets/network` と `assets/config` は空だった。`find target` に**ビルド前から** `target/compatibility-package` が存在しており、`Swatinem/rust-cache` が `target/` ごと復元することが原因と判明。旧ステージ手順 `cp -R assets target/compatibility-package/assets` はコピー先が既にあると `assets/assets/` へ入れ子コピーする。
- 特定（隠蔽）: 最後の砦が `env!("CARGO_MANIFEST_DIR")` だったため、ビルドした機械のソースパスが存在する CI ランナーでは検査をすり抜け、配布物だけで壊れていた。同一コミット 2f6a428 の push 回（success）と PR 回（failure）が 2 秒差で割れていたのもこれで説明できる。
- 修正: `src/assets.rs` に同梱既定（network / filters / quotas / engines）を `include_str!` で埋め込み、資源の解決でファイルが見つからない ID だけ埋め込みへ落とす。`bundled_root` は「バイナリの隣の `assets/` → 作業ディレクトリから上方探索（`assets/config/settings.json` を条件に完全なアセットだけを拾う）」の 2 段にし、`CARGO_MANIFEST_DIR` 依存を外した（`Env::current_dir` を追加）。`config show` の `source` は埋め込み解決を `embedded` と表示する。
- 修正（再発防止）: CI のステージを `rm -rf target/compatibility-package` してから行う冪等な手順にし、直後にステージ内容の完全性を検査するステップを足した。`scripts/check-release.sh` は「通常」「`assets/` 無し」「`assets/assets/` のみ（今回の事故形）」の 3 形態を検証する。
- 検証: 旧バイナリに新ゲートを当てると入れ子形態で `E1003` を再現して失敗し、新バイナリでは 3 形態すべて成功（`config show` は `default (embedded)`）。`tests/m11.rs` 7 件、全 17 スイート緑、`cargo clippy --all-targets -- -D warnings` 警告ゼロ。

### [HIST:MILESTONE:M005] 2026-11-14 M5（使いやすさと安全性）完了 <a id="hist-milestone-m005"></a>
[HIST-TAG: category=MILESTONE id=M005 topics=m5,issues,usability,safety,proxy,glibc]

- 作業範囲: Rust 搬入、build/test、`doctor`、エンジン `--dry-run` による現状確認（実検索なし）から始め、仕様・設計・コードの照合を GitHub Issues #4〜#25 と #27 に記録した。
- 修正: 主要 JSON の共通フィールド・`document`・`warnings`・`quota.metrics`（#4 一部）、CLI の limit/depth の設定値・子節除外・`refine` の履歴・`--session`（#6/#7 一部/#8/#24）、未知エンジンと method/encoding の検証・本文マーカーの無害化（#10/#16）、プロキシ適用・認証・`noProxy` のローカル回帰試験（#14）、Ubuntu 22.04 基準ビルドと glibc 互換性ゲート（#25）、隔離試験で見つかった `assets` 梱包とビルド元パス依存（#27）。
- 未対応として残したもの: JSON 全コマンド統一・robots・クォータ計測変更・リダイレクト・設定探索順などは Issues に残した。仕様の機能削除と安全方針の変更は行わない。#9 は対象不存在時の `E5001` とエラーカタログの `E1006` が矛盾するため未修正、#7 の検索結果別スロット保存と #22 の merge 統合は未対応であることをコードで確認した。
- 成果物: develop 向け Ready PR #26（マージは進行役）。

### [HIST:MILESTONE:M006] 2026-11-14 M6（実運用と仕様同期）完了 <a id="hist-milestone-m006"></a>
[HIST-TAG: category=MILESTONE id=M006 topics=m6,ca-roots,e4004,json,refine,redaction,docs]

- 作業範囲: PR #26 で `Closes` した Issue #6 / #8 / #10 / #14 / #16 / #24 / #25 / #27 を develop 上で実機確認し、手動でクローズした。
- 修正: システム CA ルートの参照（`REF:src/adapters/tls.rs`。`tls.caFile` が最優先で、TLS を検証するときだけ読む）、抽出結果 0 件の応答に対する再試行と `W4004` / `E4004` の整備（`REF:src/adapters/engine/eval.rs`）、`--json` イベントの共通枠と全サブコマンドの JSON 化（#4/#5）、`refine` の `previousQuery` と履歴記録（#7）、セッション不在時の識別子解決を `E5001` に統一（#9）、秘匿情報の伏字化（#12）、README のテンプレート残骸の除去とクォータ既定値の仕様同期・未実装機能の `REF:docs/plans.md#unplanned` への移動（#21）、`AppError::hint` の活用と `E2007` の扱いの明記（#23）。
- 決定: プロファイルに `proxy` を文字列で指定したときに環境変数 `NO_PROXY` を参照しない件は、挙動を変えず仕様・設計に明記した。
- 未対応: #11 / #13 / #15 / #17〜#20 / #22（M6 の範囲外）。
- 成果物: develop 向け PR #28。

### [HIST:MILESTONE:M007] 2026-11-18 M7（取得の作法と計測）完了 <a id="hist-milestone-m007"></a>
[HIST-TAG: category=MILESTONE id=M007 topics=m7,robots,retry-after,redirect,quota-accounting]

- #13: robots.txt の強制。`REF:src/core/robots.rs` の純粋ロジックに呼び出し元を付け、本文取得の前にオリジン単位で判定して `E2006` を返す（`REF:src/adapters/robots.rs`）。判定結果は `<state-dir>/cache/robots.json` に `ttlMinutes` で保持し、取得失敗は `onError` に従う。
- #15: `Retry-After` の解釈（`REF:src/core/retry.rs`。秒数と HTTP 日付）と再試行待機への反映。`maxBackoffMs` を超える待機は `E4003` で打ち切る。
- #17: `redirectPolicy` の 3xx 処理。`never` は `E2003`、`manual` は `Location` を解決して返し、`follow` で追いきれない 3xx は `E2004`。`maxRedirects = 0` は HTML 中継ページも追わない。
- #18: クォータ消費の訂正。`fetch` は `fetches` のみ（`chars` は `read` だけ）、`results` はフィルタ前の件数、フォールバックと同一エンジン内の再送は試行ごとに `searches` を消費し、操作全体が失敗した場合は消費しない。
- 副次修正: 再試行判定が詳細文の状態番号解析に依存していた不具合を直した（`AppError::status`。`Retry-After` が付く応答が再試行されなかった）。
- 検査: `REF:tests/m7.rs`（ローカル TCP サーバと偽 HTTP のみ。外部ネットワークは使わない）。未対応: #11 / #19 / #20 / #22。成果物: PR #30。

### [HIST:MILESTONE:M008] 2026-11-19 M8（設定・監査・統合の適合）完了 <a id="hist-milestone-m008"></a>
[HIST-TAG: category=MILESTONE id=M008 topics=m8,config-quota-merge,config-show,quota-reset,exploration-order,merge]

- #11: `config show` を全キーの由来表示（`argv` / `env` / `file` / `default`）へ拡張し、`config path` に存在しない候補を含む探索先一覧を出し、`config init` で `settings.json` / `network/default.json` / `filters/default.json` / `quotas/default.json` の 4 ファイルを書き出す。
- #19: `quota reset` を履歴（`EventType::Quota`）へ記録する。範囲・ポリシー ID・リセット前後の消費量を残し、記録失敗でも解除は巻き戻さない。
- #20: 設定探索順を「状態ディレクトリ → 利用者設定ディレクトリ」の順（後勝ちの畳み込みで前者が強い）へ直し、`LLMSEARCH_CONFIG` を実装する。環境変数表を実装に合わせて仕様へ反映し、解釈できない値は `E1004` とする。
- #22: `search.merge=true` のとき `search.engines` の全エンジンへ逐次送信し、`merge_round_robin` で交互に統合する。`W4005` の重複除去件数と `engine` 付与、送信回数分のクォータ消費を行う。
- 検査: `REF:tests/m8.rs`（4 件の Issue に対応する 9 ケース）。成果物: PR #31。

### [HIST:MILESTONE:M009] 2026-11-19 M9（JSON・秘匿情報・ドキュメントの総点検）完了 <a id="hist-milestone-m009"></a>
[HIST-TAG: category=MILESTONE id=M009 topics=m9,json,redaction,docs,exit-codes]

- #4: `--json` の共通フィールドを全イベントへ揃える。`done` / `error` にも `session` / `at` を付け、`at` は `YYYY-MM-DDTHH:MM:SSZ`、`refine` に `previousQuery`、`outline` の前に `document` イベント、検索・文書系イベントに `warnings[]`、`engines` の `policy` は安定した識別子。
- #5: `--json` 指定時に `engines show/test`・`network/filters show`・`config *`・`quota *`・`history export/clear` が生テキストを出さず、イベントと `done` を出す。
- #7: `refine` は直前のクエリを `previousQuery` として扱い、`search_uc::refine` で履歴に `refine` を残す。仕様に無い `--previous` を削除する（検索結果の別スロット保存は未対応のまま）。
- #9: セッション無しで識別子を指定した場合は `E5001`（暗黙作成なし）、セッション内に無い識別子は `E1006`、`next` のセッション無しも `E5001` と hint にする。
- #12: 検索結果・文書の表示 URL を `display_url` で一元的に伏字化する。エラー `details`（送信・robots）も伏字化する。
- #21 / #23: README のクォータ記述と `GUIDE.md` のテンプレート残骸、設計書の TypeScript 時代のパスを実装に合わせ、未実装機能は `REF:docs/plans.md#unplanned` へ移した。`E2007` を発行しない理由を仕様に明記した。
- 検査: `REF:tests/m9.rs`。成果物: PR #32。

### [HIST:DECISION:D034] 2026-11-24 M12 で docs とソースを総点検し、未実装の仕様を実装に合わせる <a id="hist-decision-d034"></a>
[HIST-TAG: category=DECISION id=D034 topics=m12,docs,source,sync,refactor,guide,unused-code]

- 背景: 「落ち着いたタイミングで docs とソースをリファクタリングし、同期を網羅チェックし、肥大化したドキュメントを整理する」という共通指示にもとづき、仕様書 15 本・設計書 15 本・補助文書をソースと突き合わせ直した。Issue #4 / #5 / #7 / #9 / #12 / #21 / #23 の現状も実バイナリで再測した。
- 決定: 未実装の機能は仕様から外し `REF:docs/plans.md#unplanned` へ移した。対象は (1) `session.ttlDays` の期限切れ自動削除と `session.maxSessions` の件数上限削除、(2) セッション削除コマンド、(3) `minSectionChars` / `dropEmptySections` / `maxHeadingDepth` のアウトライン適用（`filter.content` と `context` の双方）、(4) 残量 20% 未満の注記、(5) `Ctrl+C` の捕捉と終了コード `130`、(6) `!<n>` による検索語の再利用、(7) `W5004` の発行、(8) `quota.resetsAt` の RFC 3339 化、(9) `refine` の別スロット保存。
- 決定: 実装に合わせて直した記述は次のとおり。`cache.ttl` → `cache.ttlHours`、`session.ttl` → `session.ttlDays`、`context.max_chars` → `context.maxChars`、`state.home` → `state.dir`（解決は `--state-dir` → `LLMSEARCH_STATE_DIR` → `state.dir` → プラットフォーム既定）、`engines list --resolved` の削除、`config explain` の例の環境変数名を `LLMSEARCH_CONTEXT_MAX_CHARS` に修正、対話メニューの表示を実際の英語文言に修正（`1) Quit` / `showing: 1-7`）、`details` の `--verbose` 依存を削除、`quota` の例を `YYYY-MM-DDT00:00 local` に統一、`history clear` は `--yes` 必須で `delete` レコードを 1 件残すと明記、`session-state` §3.2 のディレクトリ構成に `counters.json` と `network/` 等を追加、`cli-interface` §1.3 に `--color` を追加。
- 決定: `docs/designs/` の実在しないパスを実装へ直した（`tests/contract/*`、`tests/support/fake_http.rs`、`tests/unit/search_order.rs`、`scripts/record_fixtures.sh`、`src/ui/render/color.rs`、`src/ui/cli/commands/`、`adapters/state/fs_*.rs` など）。`docs/designs/errors.md` の警告発行箇所の表も実際のファイルへ揃え、`W5004` は発行しないと明記した。
- 決定: `GUIDE.md`（358 行）を削除した。固有情報（`verify-docs.py` の rule 一覧、ドキュメントを増やす手順、作業サイクル、セッション引き継ぎ、PR テンプレート、CI の変更フィルタ・Draft PR・コンカレンシー）は `REF:docs/developers.md` の §4.2 / §5.1〜§5.4 / §6 へ統合し、README の参照先も差し替えた。
- 決定: 未使用コード `HistoryStore::skipped_lines` と `JsonlHistory::skipped` を削除した。`W5004` を発行する実装（挙動追加）は行わず、不正行は黙って読み飛ばす。`E2007` は仕様どおり「初期リリースでは発行しない」ため定義を残す。
- 整理: `docs/plans.md` §2 の完了マイルストーン詳細を `REF:docs/history.md` の `MILESTONE:M005`〜`M009` へ移し、`plans.md` は要約とアンカーだけにした（設計書の `状態:` 行が参照するアンカーは維持）。あわせて `docs/designs/configuration.md` §1.1 の重複段落を削除した。
- 検査: `python3 docs/script/verify-docs.py`、`bash scripts/verify.sh --quick`、`cargo test --locked --all-targets`、`cargo clippy --all-targets -- -D warnings`、実バイナリでの再測（`--help` 全画面、`config show` / `config explain` / `quota show` / `quota check` / `history` / `history export` / `engines show --raw` / `engines test` / 対話メニュー、ローカル HTTP スタブでの検索・outline・read・秘匿値の伏字化）。

### [HIST:MILESTONE:M010] 2026-11-23 M10（CLI の全英語化とエンジン言語の一本化）完了（補記） <a id="hist-milestone-m010"></a>
[HIST-TAG: category=MILESTONE id=M010 topics=m10,english,ui-locale,search-language,pr-34]

- 背景: M23（M023）のトップレベル文書状態復元で、履歴ログに M10 の `MILESTONE` 記録が未追記だったため補記する。
- 対応内容: 実効しない `ui.locale` 設定を削除し CLI メッセージを全英語化。エンジンの検索言語を指定する `search.language` 設定と `--language` フラグを追加した（PR #34）。

### [HIST:MILESTONE:M011] 2026-11-23 M11（配布互換ゲートの `E1003` 修正）完了（補記） <a id="hist-milestone-m011"></a>
[HIST-TAG: category=MILESTONE id=M011 topics=m11,release-gate,assets,embedded-defaults,pr-35]

- 背景: M23（M023）のトップレベル文書状態復元で、履歴ログに M11 の `MILESTONE` 記録が未追記だったため補記する。
- 対応内容: CI の `assets/` ステージ手順を冪等化して入れ子（`assets/assets/`）による `E1003` を解消し、埋め込み既定と `bundled_root` の 2 段探索により同梱既定の解決を配布配置への依存から切り離した（PR #35）。`REF:tests/m11.rs` で回帰固定。

### [HIST:MILESTONE:M012] 2026-11-24 M12（ドキュメントとソースのリファクタリング・同期の網羅チェック）完了（補記） <a id="hist-milestone-m012"></a>
[HIST-TAG: category=MILESTONE id=M012 topics=m12,docs,spec-triage,guide,unused-code,pr-36]

- 背景: M23（M023）のトップレベル文書状態復元で、履歴ログに M12 の `MILESTONE` 記録が未追記だったため補記する。
- 対応内容: docs 全 31 本の総点検。実バイナリで Issue #4/#5/#7/#9/#12/#21/#23 を再測し食い違い 20 件を一覧化、仕様変更案をユーザー承認（2026-11-23）のうえ同期。未実装仕様を unplanned へ移管、`GUIDE.md` を削除して `REF:docs/developers.md` へ統合、未使用コード（`W5004` 発行ループ）を削除、plans.md の完了マイルストーン詳細を履歴ログへ移した（PR #36）。

### [HIST:MILESTONE:M014] 2026-11-25 M13〜M14（実機監査 Issue #37〜#44 の一括修正）完了（補記） <a id="hist-milestone-m014"></a>
[HIST-TAG: category=MILESTONE id=M014 topics=m13,m14,paging,session,quota,doctor,cli,pr-45]

- 背景: M18 の同期監査で M13（Issue #37〜#44 起票）および M14（PR #45 マージ済み）のマイルストーン記録が `docs/history.md` に欠落していたため追記する。
- 対応内容: 次ページ・`--page` の結果識別子整合（#37）、ページ位置と `--limit`・`maxPerHost` 集計（#38）、未知 `--session` の拒否と直近セッション再開（#39）、`<state.dir>/settings.json` 探索と `doctor --no-network` 等の整理（#40）、エラー detail/hint 改善と `lastEngine` 継承（#41）、フッタ・`next` 履歴・トップレベル `engine`・フィルタ camelCase 正規化（#42）、`sessionKey` 維持（#43）、`quota check`・`--color` `W1001` 等の表示改善（#44）を実装し、`REF:tests/m14.rs` で回帰固定した（PR #45）。
- 追記（M23）: M21 コミット時の環境再プロビジョニングで本エントリが誤削除されたため、M23（M023）で原文を復元。

### [HIST:MILESTONE:M015] 2026-11-25 M15（M5 棚卸し残課題 Issue #4/#5/#7/#9/#12/#21/#23 の再監査・回帰固定）完了（補記） <a id="hist-milestone-m015"></a>
[HIST-TAG: category=MILESTONE id=M015 topics=m15,json,warnings,redaction,history,dry-run,pr-46]

- 背景: M18 の同期監査で M15（PR #46 マージ済み）の `MILESTONE` 記録が `docs/history.md` に未追記だったため補記する。
- 対応内容: 設定解決時・操作中（`Reporter::warn`）の警告を `--quiet` 時も含め JSON イベントへ伝播し、管理系全サブコマンドの `--json` 封筒化、履歴追記・出力および `engines test --dry-run` の秘匿化を補完して `REF:tests/m15.rs` で実プロセス回帰を固定した（PR #46）。
- 追記（M23）: M21 コミット時の環境再プロビジョニングで本エントリが誤削除されたため、M23（M023）で原文を復元。

### [HIST:MILESTONE:M016] 2026-11-26 M16（実環境検証フォローアップ #47 / #48）完了（補記） <a id="hist-milestone-m016"></a>
[HIST-TAG: category=MILESTONE id=M016 topics=m16,refine,w4001,untrusted,json,pr-49]

- 背景: M18 の同期監査で M16（PR #49 マージ済み）の `MILESTONE` 記録が `docs/history.md` に未追記だったため補記する。
- 対応内容: 同一検索語での `refine` 実行時に自己矛盾する変更通知 `W4001` を抑止（#47）し、JSON の `document` / `content` イベントへ明示的な非信頼境界 `untrusted: true` を追加（#48）。`REF:tests/m16.rs` と `REF:reports/m16-validation.md` で記録した（PR #49）。
- 追記（M23）: M21 コミット時の環境再プロビジョニングで本エントリが誤削除されたため、M23（M023）で原文を復元。

### [HIST:MILESTONE:M017] 2026-11-26 M17（M5 秘匿機能のローカルスタブ検証と修正）実装完了 <a id="hist-milestone-m017"></a>
[HIST-TAG: category=MILESTONE id=M017 topics=m17,redaction,userinfo,headers,json-body,form-body,robots]

- 背景: Muse のローカル検証（`develop` `5db4708`、2026-11-26）で未確認だった G1（URL userinfo 成功系を含む秘匿）と G2（ヘッダ・JSON body・form body の秘匿と過剰マスク有無）を `127.0.0.1` ループバック HTTP スタブと実バイナリで網羅検証した（外部サイトへの接続なし）。
- 起票と修正:
  - #50（G1）: `W4006` のクエリ埋込 URL 再帰秘匿化（`REF:src/core/url.rs`）、構文エラー・未展開テンプレート・非 HTTP スキーム URL の `userinfo@` / 秘匿引数マスク（`REF:src/core/secret.rs`）、`RobotsGate` `E2006` 相対パス秘匿引数のマスク（`REF:src/adapters/robots.rs`）、および `markdown::absolutize` での基底 URL 認証情報除去（`REF:src/core/markdown.rs`）。
  - #51（G2）: `REF:src/adapters/engine/eval.rs` での切り詰め前 `redact_body` 適用、JSON body・form body（非秘匿セグメントの `{{query}}` 等は無変換保持）・HTTP ヘッダ行・埋込断片の秘匿化、`Content-Type` / `Retry-After` の秘匿ヘッダパラメータマスク、エンジン定義・ネットワークプロファイルを含む `App::redaction_list` 統一、`engines::describe` 要約 URL 秘匿化、`filters show` への `redact_json` 適用。
- 検証: `REF:tests/m17.rs`（4 本の実プロセス回帰スイート）および `REF:reports/m17-validation.md`。
- 追記（M23）: M21 コミット時の環境再プロビジョニングで本エントリが誤削除されたため、M23（M023）で原文を復元。

### [HIST:MILESTONE:M018] 2026-11-26 M18（ゼロ前提の全量ドキュメント・ソース同期監査）完了 <a id="hist-milestone-m018"></a>
[HIST-TAG: category=MILESTONE id=M018 topics=m18,audit,docs,sync,designs,specifications,issues-53-64]

- 背景: M17（PR #52）マージ後の `develop`（`0326c1a`）を対象に、過去の監査結果を前提とせず全仕様書 15 本・全設計書 15 本・トップレベル文書（`REF:README.md`・`REF:docs/developers.md`・`REF:docs/plans.md`・`REF:docs/handoff.md`・`REF:docs/history.md`）と `src/`・`tests/`・`assets/`・`scripts/`・`build.rs`・CI ワークフローを全行照合し、`127.0.0.1` ループバック HTTP スタブ＋実バイナリ実行で全項目を実証した（外部サイト接続ゼロ）。
- 起票 Issue（#53〜#64）:
  - 文書同期（M18 で解消）: #53（トップレベル文書の誤記・カスタムエンジン JSON 例・M14〜M17 記録漏れ・仕様書内の生注記／他ファイル参照）、#54（全 15 設計書の架空モジュールパス・存在しない型名・古い実装説明の是正）、および #64 のイベント対応表同期分。
  - M19 実装・仕様課題（`src/` 無変更で継続追跡）: #55（`cache.searchResults` 未実装・非対話 `titleChars`/`snippetChars` 未適用・未接続フィールド群）、#56（未発行エラーコード 5 件・`W4002` 引数逆転・`doctor` の GET 送信と `rustc rustc` 重複表記）、#57（`request.encoding` 破棄・`enabled=false` 無視・`request.body` 変数未検証・`{{apiKey}}` 未配線）、#58（HTTP `401` の `E2003` 化・`403` 無条件再試行・相対 URL 自動解決・URL クエリ秘匿の部分一致誤爆・`refine` 空白比較）、#59（`network`/`filters` の埋め込み既定・`--state-dir` 非対応・起動時検証スルー・`schemaVersion` 未検査）、#60（文書キャッシュ無効化無視・`~~~` フェンス閉じ誤り・`#hashtag` 見出し誤認・画像 `alt` 保持・`read` オプション無視）、#61（`onExceed="warn"` の常時誤警告・`quota check --kind` 値域・`quota reset` 空セッション ID）、#62（`history clear` の `--before` 無視による全件消去・削除件数 0 固定・`export` 200 件上限と Markdown 秘匿漏れ・永続化パス差分）、#63（対話モード `stdout` 出力違反・ページ送り無視・`4) Edit the query` 挙動）、#64 の `omittedChildren` 出力漏れ。
- 検証と記録: `REF:reports/m18-validation.md`、`python3 docs/script/verify-docs.py`、`bash scripts/verify.sh --quick`。
- 追記（M23）: M21 コミット時の環境再プロビジョニングで本エントリが誤削除されたため、M23（M023）で原文を復元。

### [HIST:MILESTONE:M019] 2026-11-28 M19（監査指摘の実装修正 P0: Issue #62）完了 <a id="hist-milestone-m019"></a>
[HIST-TAG: category=MILESTONE id=M019 topics=m19,history,clear,state-dir,session-isolation,refine,pr-66]

- 背景: M18 監査が確定した実装修正バックログの第 1 工程（P0 の #62）。バックログ全体と分割の経緯は `REF:docs/plans.md#m19-audit-remediation`。
- 対応内容: `history clear` の `--before` 無視による全件消去と削除件数 0 固定の修正、`Refine` 履歴エントリの変更前のクエリ付き要約、セッションごとの状態ディレクトリ構造・隔離ファイル名・永続化パスの仕様適合（PR #66）。
- 検証: `REF:reports/m19-validation.md` と `REF:reports/m19-evidence/` に BEFORE/AFTER ループバック証拠。品質ゲートは `REF:scripts/verify.sh --quick`。

### [HIST:MILESTONE:M020] 2026-11-28 M20（監査指摘の実装修正 II: P1 の Issue #57〜#60）完了 <a id="hist-milestone-m020"></a>
[HIST-TAG: category=MILESTONE id=M020 topics=m20,engine-definitions,http,network,config,document,cache,context,pr-67]

- 背景: M18 監査が確定した実装修正バックログの第 2 工程（P1 の #57〜#60）。バックログ全体と分割の経緯は `REF:docs/plans.md#m19-audit-remediation`。
- 対応内容: `request.encoding` のリスペクト・`enabled=false` のスキップ・`request.body` 変数の送信前検証（#57）、HTTP `401` のエラー分類・`403` 再試行・`onError` 混同・相対 URL 自動解決・秘匿の部分一致誤爆（#58）、`network` / `filters` の埋め込み既定・`--state-dir` 対応・起動時検証・`config validate` 範囲（#59）、文書キャッシュ無効化・`~~~` フェンス閉じ・ATX 見出し誤認・`read` オプション（#60）（PR #67）。
- 検証: `REF:reports/m20-validation.md` と `REF:reports/m20-evidence/` に BEFORE/AFTER ループバック証拠。品質ゲートは `REF:scripts/verify.sh --quick`。

### [HIST:MILESTONE:M021] 2026-11-29 M21（監査指摘の実装修正 III: P2 の Issue #55/#61/#63）完了 <a id="hist-milestone-m021"></a>
[HIST-TAG: category=MILESTONE id=M021 topics=m21,search-cache,settings,quota,interactive,json,pr-68]

- 背景: M18 監査が確定した実装修正バックログの第 3 工程（P2 の #55/#61/#63）。バックログ全体と分割の経緯は `REF:docs/plans.md#m19-audit-remediation`。
- 対応内容: `cache.searchResults` 検索結果キャッシュ・title/snippet の切り詰め・`minIntervalMs`・`document.extractMode` と `--extract-mode`・`omittedChildren` 出力・`pendingSelections`（#55）、`onExceed="warn"` の警告条件（使用量+要求量 > 上限）・`quota check --kind read`・`quota reset` の最新セッション再開（#61）、対話モードの chrome を stderr / 結果を stdout への分離・ページ送りの反映・Edit the query の現在クエリ事前入力・`refine` を共通経路へ（#63）（PR #68）。
- 退行事象: このセッションのサンドボックス環境再プロビジョニングにより、古い `plans.md` / `handoff.md` / `history.md` が同コミットで上書きされ、`plans.md` の M13〜M14 / M17〜M19 の記録・SYNC 行と本履歴ログの `M014`〜`M018` エントリが失われた。M23（M023）で復元済み。
- 検証: `REF:reports/m21-validation.md` と `REF:reports/m21-evidence/` に BEFORE/AFTER ループバック証拠。品質ゲートは `REF:scripts/verify.sh --quick`。

### [HIST:MILESTONE:M022] 2026-11-29 M22（仕様・実装整合修正: Issue #56、#64 の解決確認）完了 <a id="hist-milestone-m022"></a>
[HIST-TAG: category=MILESTONE id=M022 topics=m22,error-codes,w4002,w4001,doctor,rustc,pr-69]

- 背景: M18 監査が確定した実装修正バックログの最終工程（P3 の #56）。#64 の 3 項目は M18（文書同期）と M21（`omittedChildren` 出力）で解決済みと実バイナリとの照合で確認したため、本マイルストーンは #56 の 4 項目に絞った（PR #69）。
- 対応内容: 発行箇所のない 5 コード（`E3001` / `E3003` / `E4005` / `E4006` / `E5003`）に `E2007` と同様の「現状発行しない」注記と実際の代替経路を仕様へ追加、`E3003` の hint を実在キー（`network/<id>.json` のトップレベル `charset`）へ修正、`W4002` の引数順序（定義 ID → パス）を修正、`W4001` の発生条件に `refine` による検索語変更を仕様へ追記、`doctor` 到達性を診断専用プロファイル（再試行無効・3 秒固定）と `HEAD` 1 回へ固定、`rustc --version` の `rustc ` プレフィックス除去で版数行の重複表示を解消（PR #69）。
- 検証: `REF:reports/m22-validation.md` と `REF:reports/m22-evidence/` に d1〜d4 の BEFORE/AFTER ループバック証拠、#64 の全サブコマンド sweep で差分なしを確認。品質ゲートは `REF:scripts/verify.sh --quick`。

### [HIST:MILESTONE:M023] 2026-11-29 M23（未対応 Issue の closeout とトップレベル文書の状態復元）完了（PR #70 マージ済み、`a2b549b`） <a id="hist-milestone-m023"></a>
[HIST-TAG: category=MILESTONE id=M023 topics=m23,closeout,docsync,history-restore,verify-docs-rule8]

- 背景: open な GitHub Issue 31 件（#4/#5/#7/#9/#12/#21/#23、#37〜#44、#47/#48、#50/#51、#53〜#64）はすべて修正が `develop` にマージ済みだが closeout 記録がなく、M21 の退行で `plans.md` の M13〜M14 / M17〜M19 の記録と本履歴ログの `M014`〜`M018` エントリ・`handoff.md` の現行状態記述が失われていた。
- 対応内容: `testing.md` §1.7「プロジェクト状態整合の受入基準」を新設。`REF:docs/script/verify-docs.py` に rule-8（`project-status` 行とマイルストーンアンカーの双方向一致検査）を追加。`plans.md` / `handoff.md` を現行状態へ復元・訂正し、本履歴ログに `M010`〜`M012` / `M019`〜`M023` の補記を追記して `M014`〜`M018` を復元。`REF:reports/m23-evidence/closeout.py`（`127.0.0.1` ループバック＋実バイナリ）で open Issue 各件の決定論的挙動をアサーションし、Issue 別の closeout マトリクスを `REF:reports/m23-validation.md` に記録した。
- 検証: closeout スイープ全件通過、`cargo test --locked --all-targets` 全通過、`python3 docs/script/verify-docs.py` と `bash scripts/verify.sh --quick` 通過。Issue のクローズは行わない（運用上、ユーザーが本マトリクスに基づいて実行）。

### [HIST:DECISION:D035] 2026-11-30 M21 質問パネル #63-3（対話モードのクエリ編集・プリフィル）を「prefill + §5.1 修正」で決着し、M21 の実装を検証して確定 <a id="hist-decision-d035"></a>
[HIST-TAG: category=DECISION id=D035 topics=m21,panel-63-3,interactive,prefill,w4001,issue-63]

- 背景: M21（PR #68）完了時に質問パネルで判断が保留だった項目。パネルの推奨は「prefill + §5.1 修正」（`4) Edit the query` で現在の検索語を初期値として表示し、仕様の §2.1 / §5.1 の矛盾を §2.1 優先で解消）。
- 検証（M24、`REF:reports/m24-evidence/m24_verify.py` c1 / c2、`127.0.0.1` PTY 駆動＋実バイナリ）:
  - `4) Edit the query` 選択時に `query: <現在の検索語>` を stderr で事前入力表示（prefill）すること。
  - 空入力の Enter は初期値（＝現在のクエリ）で再検索し、正規化後同一のため `W4001` を出さないこと（c1: 2 回の検索が同一クエリ、W4001 0 件）。
  - 履歴に `type=refine` 1 件（`payload.query == payload.previous == 現在のクエリ`）が記録されること。
  - クエリ画面で先頭が `!` の入力は検索語として扱う（ヘルプ表示に落ちない）。初期画面（c2a: `!bang test` がそのまま検索語）と編集画面（c2b: `!beta` が新クエリ、`W4001 changed the query from 'alpha query' to '!beta'`）の双方を確認。
- 決定: M21（PR #68）は推奨案どおり実装・仕様化済みと判定し、追加のコード変更は不要と確定した。仕様 `cli-interface.md` §2.1 / §5.1（prefill・空 Enter 再検索・`q` 終了）と実装（`src/ui/interactive.rs`、`src/ui/menu.rs`、`src/usecases/search.rs::refine`）の一致を実行で確認済み。

### [HIST:DECISION:D036] 2026-11-30 M21 質問パネル #61-4（quota show の残量列）を「§4.3 に従い残量列を削除、§4.4 表文言を調整」で決着し、残余の仕様文言を修正 <a id="hist-decision-d036"></a>
[HIST-TAG: category=DECISION id=D036 topics=m21,panel-61-4,quota,show,remaining,issue-61]

- 背景: M21（PR #68）完了時の質問パネルで、パネルの推奨は「remove the remaining column, conform to §4.3, and adjust the wording in the §4.4 table」。
- 検証（M24、`REF:reports/m24-evidence/m24_verify.py` c3）:
  - `quota show`（テキスト）は §4.3 の例の書式 `name  used / limit  [リセット時刻]` で出力し、`remaining` を一切含めないこと（実測で全行が `name  used / limit` パターンに一致）。
  - `quota show --json` は `quota` イベントの `metrics[]` の各要素に `remaining` を含めること。
- 決定: M21 はテキスト出力・JSON・設計書（`designs/quotas.md` §4.3「`(remaining N)` 列は出さない」）まで推奨案どおり実装済みと判定した。ただし**仕様 `quotas.md` §4.4 のコマンド表の `quota show` 行が「上限・消費量・残量・リセット時刻」と残量を列挙したまま**で、「§4.4 表文言を調整」の部分が未反映だったため、M24 で「全項目の上限・消費量・リセット時刻を表示する（§4.3 の例の書式。残量は `--json` 出力のみに含む）」へ修正した。

### [HIST:DECISION:D037] 2026-11-30 M21 質問パネル #55-5（omittedChildren の出力）を「JSON + text」で決着し、M21 の実装を検証して確定 <a id="hist-decision-d037"></a>
[HIST-TAG: category=DECISION id=D037 topics=m21,panel-55-5,omitted-children,read,children,issue-55]

- 背景: M21（PR #68）完了時の質問パネルで、パネルの推奨は「omittedChildren in JSON + text」（子節を省略したとき、JSON `content` イベントに `omittedChildren` を載せ、テキストに `(N child sections omitted)` 行を出す）。
- 検証（M24、`REF:reports/m24-evidence/m24_verify.py` c4、子見出し 2 節を持つループバック文書 `Top` 節）:
  - 既定（子節を含む）で `read R1 --section S1` すると子節本文を含むこと、JSON `content` イベントの `omittedChildren` が `0` であること。
  - `--no-children` で `read` すると子節本文が省略され、テキストに `(2 child sections omitted)` 行が出ること、JSON `content` イベントの `omittedChildren` が `2` であること。
- 決定: M21（PR #68）は推奨案どおり実装・仕様化済みと判定し、追加のコード変更は不要と確定した。仕様 `context-assembly.md` §3.2・`agent-integration.md`（`content` イベントのキー）と実装（`src/usecases/document.rs`、`src/ui/commands.rs`）の一致を実行で確認済み。

### [HIST:DECISION:D038] 2026-11-30 `--no-filter` でも `maxPerHost` / `maxResults` は適用する（安全不変条件として保持） <a id="hist-decision-d038"></a>
[HIST-TAG: category=DECISION id=D038 topics=no-filter,maxperhost,maxresults,safety-invariant,filters]

- 背景: `--no-filter` 指定時にフィルタ集合の結果数上限（`maxPerHost` / `maxResults`）が引き続き適用される件について、判断が保留になっていた（仕様 `filters.md` §5.3 は当初から「常に適用」と記載）。変更案（上限も含めて無効化する純粋 raw モード）との比較検討。
- 検証（M24、`REF:reports/m24-evidence/m24_verify.py` c5、`deny: host-c` + `maxPerHost: 2` + `maxResults: 3` のフィルタ集合と 10 件の多ホスト検索結果）:
  - フィルタ有効時: `deny` で 3 件除外 → `maxPerHost` で 3 件切捨て → `maxResults` で `kept=3`（`truncatedByMaxPerHost=3`, `truncatedByMaxResults=1`）。
  - `--no-filter` 時: `filtered.disabled=true` で `deny` は迂回されるが、`maxPerHost` による切捨て 4 件・`maxResults` による `kept=3`（`truncatedByMaxResults=3`）が引き続き適用されること（footer: `(filters: disabled; showing 3 of 10 results; 4 omitted by maxPerHost; 3 omitted by maxResults)`）。
- 決定: **保持**する（変更案は採用しない）。理由は安全性の不変条件であること: `--no-filter` の目的は利用者の自前 `deny` / `allow` / `require` 規則と本文後処理フィルタのバイパス（デバッグ・確認用）であり、コンテキスト消費の上限とサイトへの負荷制限（本ツールの安全方針の核心）を CLI フラグ一つで解除してはならない。本文の既定除去要素（`stripSelectors` / `DEFAULT_STRIP`）と同様に、無効化する手段は提供しない。仕様 `filters.md` §5.3 に「安全不変条件」として明記し、`--help`（`src/ui/cli.rs`）と README「制限と注意」に「`--no-filter` でも結果数上限は効く」ことを明示した。設計書 `filters.md` の `--no-filter` 節も整合済み。

### [HIST:MILESTONE:M024] 2026-11-30 M24（M21 残件の判断クローズと M23 マージ後の文書同期）完了（マージ待ち） <a id="hist-milestone-m024"></a>
[HIST-TAG: category=MILESTONE id=M024 topics=m24,m21-residuals,panel-decisions,no-filter,safety-invariant,docsync,issue-55,issue-61,issue-63]

- 背景: M23（PR #70, `a2b549b`）マージ後。M21 の質問パネルで判断が保留だった 3 件（#63-3 / #61-4 / #55-5）の決着と、`--no-filter` 上限適用件の判断（指定: 保持）が未処理だった。
- 対応内容:
  1. パネル 3 件を実バイナリ＋`127.0.0.1` PTY 駆動で批判検証し（`REF:reports/m24-evidence/m24_verify.py` c1〜c4）、#63-3 / #55-5 は M21（PR #68）で推奨案どおり実装済みと確定（D035 / D037）、#61-4 は残余の**仕様 `quotas.md` §4.4 表文言**のみ修正（D036）。
  2. `--no-filter` の `maxPerHost` / `maxResults` 適用を安全不変条件として**保持**と決定（D038）。仕様 `filters.md` §5.3・`cli-interface.md` §1.3 に明記、`--help` 文言（`src/ui/cli.rs`）と README「制限と注意」に「`--no-filter` でも結果数上限は効く」ことを追加。
  3. 文書同期: `plans.md` / `handoff.md` の SYNC 行と `history.md` で M23 を「完了（PR #70 マージ済み、`a2b549b`）」へ訂正、`handoff.md` §2 / §3 を現行（base `a2b549b`・M24 進行中）へ更新。
- 検証: `REF:reports/m24-evidence/m24_verify.py`（`127.0.0.1` ループバックスタブ＋実バイナリ、38 アサーション全件通過・再現可能）、`cargo test --locked --all-targets` 全通過、`python3 docs/script/verify-docs.py` と `bash scripts/verify.sh --quick` 通過。
- 状態: 完了（PR #72 として `develop` にマージ済み、`45b6022`、2026-11-30。#55 / #61 / #63 を参照、クローズは進行役の手順）。

### [HIST:DECISION:D039] 2026-11-30 結果セット上限（`maxPerHost` / `maxResults`）を真の安全不変条件にし、利用者定義の省略時は既定集合の値を継承する <a id="hist-decision-d039"></a>
[HIST-TAG: category=DECISION id=D039 topics=m25,caps,safety-invariant,filter-set,inheritance,issue-73]

- 背景: M24（D038）で `maxPerHost` / `maxResults` は「安全不変条件・常に適用・無効化する手段は提供しない」と確定した。M25 の候補評価で、この不変条件が `--no-filter` 経路と既定集合でのみ成立していることの実バイナリ検証（`127.0.0.1` ループバック、10 件の多ホスト結果）を行った。
- 検証（M25、develop `45b6022` 実バイナリ）:
  - 既定集合（caps 3/60＋規則）: `kept=9`、`truncatedByMaxPerHost=1`（ホスト上限が効く）。
  - **部分的な利用者集合（`results.deny` のみ、caps 省略）: `truncatedByMaxPerHost=0`・`truncatedByMaxResults=0`（上限が沈黙に無効化される）**。
  - **`results` 節の無い利用者集合（content のみ）: 同様に上限が一切適用されない**。
- 原因: `resolve_filters` が利用者集合を既定と合成せず丸ごと使うことと、`apply_results` が `results` 節 `None` で早期 return するため。
- 決定: **不変条件を「いかなる有効なフィルタ集合においても常に上限が存在する」へ拡張**し、実装は `resolve_filters` 末端の継承（`inherit_default_caps`）とした。具体的には、
  - 利用者の `results` で `maxPerHost` / `maxResults` が**省略**された場合は**既定集合（`assets/filters/default.json`、現行 `3` / `60`）の値を継承**して適用する。
  - `results` 節そのものが無い場合も、上限のみを持つ `results` を合成して同様に適用する（規則は追加しない）。
  - **明示指定された値はそのまま尊重する**（引き下げ・引き上げとも可）。
- 決定（代替案の不採用）: **floor 方式（`min(利用者値, 既定値)` で引き上げ自体を禁止する）は採用しない**。理由: 不変条件の本質は「上限が常に存在する」ことであり、値そのものは利用者が自らのコンテキスト予算・サイト負荷の判断で調整できるべきである。明示指定まで凍結すると §2.2 の置き換えセマンティクス（利用者の自己責任な設定）との整合を崩し、引き上げを望む利用者（大規模調査など）に無意味な制約をかける。
- 挙動変更: 部分的なフィルタ集合で上限除去に依存していた場合（稀で、文書化された安全な手段ではなかった）は、既定集合の上限が適用されるようになる。仕様 `filters.md` §2.1 / §2.2 / §3.1 / §5.3・設計 `filters.md`・README「制限と注意」に明記済み。Issue #73 が記録・追跡を担う。

### [HIST:MILESTONE:M025] 2026-11-30 M25（結果セット上限の安全不変条件の境界ギャップ修正）完了（マージ待ち） <a id="hist-milestone-m025"></a>
[HIST-TAG: category=MILESTONE id=M025 topics=m25,caps-invariant,inheritance,issue-73]

- 背景: M24 マージ済み（`45b6022`）。D038 の安全不変条件が利用者の部分的なフィルタ設定で無効化できるギャップを実バイナリのプローブで特定（Issue #73 起票）。
- 対応内容:
  1. `src/core/config/filter.rs` に `inherit_default_caps` を追加（上限の省略を既定値で埋める／`results` 節の欠落で上限のみ合成）。
  2. `src/adapters/config/mod.rs` の `resolve_filters` の全解決パス（インライン・ファイル・埋め込み）の末端で既定集合（埋め込み `assets/filters/default.json`）から上限を継承。
  3. 仕様 `filters.md` §2.1 / §2.2 / §3.1 / §5.3 と設計 `filters.md` §1.2 / §2.2 / §3.3 / §5.3 を更新し、README「制限と注意」に 1 行追加。
  4. D039（決定と floor 方式不採用の理由）と本エントリを記録。
- 検証: `REF:reports/m25-evidence/m25_verify.py`（`127.0.0.1` ループバックスタブ＋実バイナリ、7 ケース 8 アサーション: 既定ベースライン／部分的な命名集合／`results` 節なし／明示指定の引き下げ・引き上げ尊重／`--no-filter` 組合せ 2 種）全件通過・再現可能、単体テスト 5 件追加（`cargo test --locked --all-targets` 全通過）、`bash scripts/verify.sh --quick` と `python3 docs/script/verify-docs.py` 通過。
- 状態: 完了（develop 向け PR を作成済み、#73 を参照。マージと Issue クローズは進行役が行う）。
