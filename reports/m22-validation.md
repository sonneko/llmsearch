# M22 検証レポート（Issue #56 / #64 対応）

対象ブランチ: `arena/b7f10cc2-llmsearch`（develop `5355c1c` から分岐）
日付: 2026-11-29
検証手法: **実行による検証**（主張ではなく実際のバイナリ出力）。実サイトには一切アクセスせず、
`127.0.0.1` ループバック TCP/HTTP スタブ（`reports/m22-evidence/server.py`）＋ 実バイナリのみ。

## 0. Issue #64 の扱い（事前確認）

#64 の 3 項目は、着手前に develop `5355c1c` 上の実バイナリと照合した結果 **すべて解決済み** であった。
M22 の実装対象は #56 の 4 項目のみとし、#64 は本レポート §3 で「解決済みの確認」を記録する。

1. §1.4 / §2.2 のコマンド・イベント対応漏れ・誤分類 → M18（`0fefd79`「part of #64」）で
   `agent-integration.md` §2.2 に同期済み。現行表には `refine`（`refine` イベント）、
   `config init`（`config` イベント）、`engines test --dry-run` のみ `diagnostics`
   （非 dry-run は `search` イベント）の注記が含まれる。
2. M15〜M16 フィールドの未反映 → 同様に M18/M21 で同期済み。現行 §2.2 表は
   `search.warnings[]` / `filtered.truncatedBy*`（§2.5）、`document.untrusted` / `warnings[]`、
   `outline.warnings[]`、`content.untrusted`（JSON の信頼境界は boolean `untrusted: true`。
   テキスト用の境界マーカーは `context-assembly.md` §5.2 が規定）、`config explain.source`、
   `config init.written[]/skipped[]`、`quota reset.action/scope`、`quota check.usage[]` を
   すべて含む。
3. `content` イベントの `omittedChildren` 欠落 → M21（PR #68、`fef91c3`）で実装済み。
   現行 `src/ui/commands.rs:417` が `omittedChildren` をシリアライズし、
   `context-assembly.md` §3.5 にも規定あり（§3.1 の実測で確認）。

## 1. 検証環境

- ループバック スタブ: `127.0.0.1` の OS 割り当てポート（`driver.py` が `free_port()` で取得）。
  エンドポイント:
  - `/search`: 10 件の JSON 結果（GET は本文、HEAD はヘッダのみ）。
  - `/flaky`: 先頭 N 要求まで 503（`driver.py` は N=100 で常時 503）。
  - `/slow`: 8 秒待ってから 200。
  - 全リクエスト（メソッド・パス・時刻）を `requests.log` に記録。
- 状態ディレクトリ: `reports/m22-evidence/evidence/<mode>/state/<case>/`（ドライバが実行ごとに再生成）。
  - `d3*`: ネットワークプロファイル `retry`（`maxAttempts=3`, `onStatus=[503]`,
    `timeoutTotalMs=30000`）。**再試行が有効なプロファイル**を用いることで、
    「診断プロファイルが 1 回・3 秒で止まる」ことを実証する。
- ドライバ: `reports/m22-evidence/driver.py <before|after> <binary> [d1|d2|d3a|d3b|d3c|d4]`
  → 各ケースの rc / stdout / stderr / 経過時間 / スタブ要求ログを
  `reports/m22-evidence/evidence/<mode>/<case>/` に記録。
  スイープ: `reports/m22-evidence/sweep.py <binary> <outdir>`（`127.0.0.1:8631` の
  起動したスタブが必要。全サブコマンドのイベント種別・フィールド集合を記録）。
- BEFORE バイナリ: 修正前（develop `5355c1c` の clean worktree）を再構築した
  `/tmp/llmsearch-m22-before`（`rustc rustc ...`・W4002 逆順を確認済み）。
- AFTER バイナリ: 修正済み `target/debug/llmsearch`（`cargo build --locked` クリーン、
  `cargo test --locked` 全スイート green、`cargo clippy --locked --all-targets` 警告 0）。
- 再生成: `python3 driver.py before <bin> all` / `python3 driver.py after <bin> all`。
  両バイナリは同一ドライバ・同一ループバックで実行し、**差分はバイナリのみ**。

## 2. BEFORE / AFTER 実行エビデンス（#56）

### 2.1 #56-2: `W4002` のフォーマット引数順序（d1）

同一 `id`（`dup_id`）の定義 2 件（`a.json` / `b.json`）を `--engines-dir` で渡し `engines list`。

| バイナリ | `W4002` メッセージ |
|---|---|
| BEFORE | `ignored the definition '/…/evidence/before/dup_eng/b.json' in dup_id because it is already loaded`（**パス/ID 逆転**） |
| AFTER | `ignored the definition 'dup_id' in /…/evidence/after/dup_eng/b.json because it is already loaded`（**ID→パス**） |

- 生出力: `evidence/{before,after}/d1/run.stdout`（`warnings` イベント）
- 回帰固定: `src/adapters/engine/loader.rs` の `loads_and_dedups`（メッセージの ID 先頭・パス後位をアサート）。

### 2.2 #56-4b: `doctor` 版数行の `rustc` 重複（d2）

`doctor --no-network` の `version` チェック。

| バイナリ | 表示 |
|---|---|
| BEFORE | `llmsearch 0.1.2 / rustc rustc 1.90.0 (1159e78c4 2025-09-14) / linux-x86_64` |
| AFTER | `llmsearch 0.1.2 / rustc 1.90.0 (1159e78c4 2025-09-14) / linux-x86_64` |

- 修正: `build.rs` が `RUSTC_VERSION` に先頭 `"rustc "` を取り除いた版文字列を保持
  （フォールバック文字列も `version unavailable at build time` に統一）。
- 生出力: `evidence/{before,after}/d2/run.stdout`（`diagnostics` イベント）。

### 2.3 #56-4a: `doctor` 到達性の方法・再試行・タイムアウト（d3a / d3b / d3c）

`retry` プロファイル（再試行 3 回・全体 30 秒）で `doctor` を実行し、スタブの要求ログと経過時間を記録。

| ケース | BEFORE | AFTER |
|---|---|---|
| d3a `/search`（200） | 要求 1 回: `GET /search` → `ok … HTTP 200`（0.021s） | 要求 1 回: `HEAD /search` → `ok … HTTP 200`（0.021s） |
| d3b `/flaky`（常時 503） | 要求 **3 回**: `GET /flaky`×3（プロファイルの再試行に従う）→ `warn E2003`（0.324s） | 要求 **1 回**: `HEAD /flaky`（**再試行しない**）→ `warn E2003`（0.020s） |
| d3c `/slow`（8 秒遅延） | 要求 1 回: `GET /slow` → 8.022s 待って `ok … HTTP 200`（プロファイルの 30 秒上限内で成功） | 要求 1 回: `HEAD /slow` → **3.020s で打ち切り** `warn E2002: request timed out`（3 秒固定） |

- 修正: `src/usecases/doctor.rs` が `app.network` を複製した診断専用プロファイル
  （`timeoutConnectMs` / `timeoutTotalMs` = 3000、`retry` 無効・`maxAttempts=1`）と
  `timeout_ms = Some(3000)` の `HEAD` リクエストで 1 回だけ送信する。
- 生出力: `evidence/{before,after}/d3{a,b,c}/`（`requests.log` / `run.elapsed_s` / `run.stdout`）。
- 回帰固定: `tests/m22.rs`（`HEAD` 1 回・`E2003` 時の再試行なし・3 秒タイムアウト `E2002`・版数行）。

### 2.4 #56-3: `W4001` の `refine` トリガ（d4、仕様追記の実測確認）

`refine` で検索語を変更すると `W4001` が発火すること（`errors.md` §3 に追記した条件の実測確認）。
バイナリ挙動は変更なし（BEFORE/AFTER 同一）。

- 両バイナリとも: `W4001: changed the query from 'alpha query' to 'beta query'`
- 生出力: `evidence/{before,after}/d4/refine.stdout`（`refine` イベントの `warnings[]`）。

### 2.5 #56-1: 未発行エラーコード 5 件の整合（実測不能の 3 件の確認）

`E3001` / `E3003` / `E4005` / `E4006` / `E5003` は設計上の意図的な降格経路（`W3001` /
`W3003` / `W4002` / `W4001` / 後勝ち）を持つため、実装は変更せず **仕様に「現状発行しない」
注記を追加**（`E2007` の前例に倣う）。

- `E4005` の代替経路（重複 ID → `W4002` でスキップ）は §2.1 の d1 で実測済み。
- `E3001` / `E3003` / `E4006` の代替経路は既存テストが回帰固定済み:
  - 代替警告の発行元が仕様 §3 の表と一致すること
    （`W3001`→`src/core/convert.rs`、`W3003`→`src/adapters/extract/mod.rs`、
    `W4001`→`src/core/extract.rs` ＋ `src/usecases/search.rs`、`W4002`→`loader.rs`）は
    `tests/architecture.rs::warning_codes_are_emitted_where_spec_says` が検査。
  - 相対 URL（`absolutize` 無指定）の破棄は
    `src/core/extract.rs::relative_url_without_absolutize_is_dropped` が単体固定。
- `E3003` の hint（実在しないキー `network.charset` を案内）は修正:
  `set 'network.charset'` → `set 'charset' in 'network/<id>.json'`
  （`network/<id>.json` のトップレベル `charset` が実キー。`network.md` §2.1 と整合）。
  回帰固定: `src/core/errors.rs` の `e3003_hint_points_at_the_profile_charset_key`。

## 3. Issue #64 の確認（#64 は実装変更なし）

`sweep.py` で全サブコマンドを `--json` で実行し、イベント種別・フィールド集合を
BEFORE / AFTER 両バイナリで記録（`evidence/{before,after}/sweep/`）。

- **BEFORE と AFTER のイベント・フィールド・終了コードは完全に同一**（M22 のバイナリ変更が
  JSON イベントに影響しないことを確認）。
- 実測の対応関係は現行 `agent-integration.md` §2.2 の表と一致:
  - `search`→`search` / `next`→`next` / `refine`→`refine`（+ `done`）
  - `outline` / `read`→`document` + `outline` / `content`（本文出力前に必ず `document`）
  - `engines test --dry-run`→`diagnostics`、**非 dry-run の `engines test`→`search`**
  - `config init`→`config`（`written[]` / `skipped[]`）
  - `doctor`→`diagnostics`、`quota check`→`quota`（許可時は `usage[]`）、
    `quota reset`→`quota`（`action` / `scope`）
- 実測フィールドの例（AFTER、`evidence/after/sweep/summary.json`）:
  - `document`: `documentId, url, finalUrl, title, site, chars, untrusted, warnings[], quota`
  - `content`: `documentId, sectionId, heading, level, text, chars, truncated,
    nextSectionId, omittedChildren, url, untrusted, quota`（**`omittedChildren` あり** = #64-3 解消）
  - `outline`: `documentId, depth, sections[], totalChars, hidden, warnings[]`
  - `config`（explain）: `key, value, origin, source` ／（init）: `written[], skipped[]`

## 4. 回帰・品質ゲート

- `cargo test --locked --all-targets`: 全スイート green（`tests/m22.rs` 5 件追加、
  `src/core/errors.rs` / `src/adapters/engine/loader.rs` の単体テスト追加）。
- `cargo clippy --locked --all-targets`: 警告 0。
- `scripts/verify.sh --quick`: 通過（docs / release-gate / fmt-check / clippy / all-target tests）。
- 既存の `doctor` 関連テスト（`tests/m14.rs::doctor_no_network_skips_probe_and_reports_build_version`
  等）は変更なしで green。

## 5. 残課題・注記

- `doctor` の到達性は「応答が得られれば到達可能（ステータスコードを表示）」と仕様化した。
  5xx を「到達不可」と見なすかは将来の判断事項（現行実装のセマンティクスを維持）。
- `E5003` の衝突検出（楽観的排他）は未実装のまま。仕方には「現状発行しない（後勝ち）」
  と明記し、将来用途が定まった時点で発行する予定に切り替えた。
- `build.rs` の `RUSTC_VERSION` は版文字列のみを保持するようになった。外部から
  `RUSTC_VERSION="rustc 1.x"` を渡した場合も先頭 `"rustc "` を除去して同一に表示される。

## 6. 再現手順

```bash
# BEFORE / AFTER バイナリを準備（差分はバイナリのみ）
#   BEFORE: develop 5355c1c の clean worktree を cargo build --locked
#   AFTER : 本ブランチの cargo build --locked

# ドライバケース（d1〜d4。スタブは driver.py が自動起動・停止）
cd reports/m22-evidence
python3 driver.py before /tmp/llmsearch-m22-before all
python3 driver.py after  /tmp/llmsearch-m22-after  all

# #64 確認スイープ（127.0.0.1:8631 にスタブ起動が必要）
python3 server.py 8631 /tmp/requests.log 8.0 0 &
python3 sweep.py /tmp/llmsearch-m22-before evidence/before/sweep
python3 sweep.py /tmp/llmsearch-m22-after  evidence/after/sweep
```
