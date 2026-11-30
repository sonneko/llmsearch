# セッション引き継ぎメモ（Handoff）

本書は開発を始めるにあたって必要な最小限の流動的情報（現在の進捗、作業ブランチ、直近の検証状態）を記録する。毎セッション終了時に更新する。
固定の開発環境構築手順・ドキュメント管理規則・ArenaAgent の仕様・技術的注意点は `REF:docs/developers.md`、今後の実装計画は `REF:docs/plans.md`、完了済みの履歴は `REF:docs/history.md` を参照すること。

---

## 1. 現在の進捗サマリ

<!-- SYNC:START project-status -->
| 区分 | 状態 | 対象範囲 | 参照 |
|---|---|---|---|
| 初期マイルストーン | 完了 | プロジェクトセットアップ・ドキュメント管理規則の策定 | `REF:docs/plans.md#m0-setup` |
| 仕様策定（M1） | 改訂中 | Rust・全 JSON 設定・エンジン非依存への仕様改訂（v2） | `REF:docs/plans.md#m1-spec`, `REF:docs/specifications/engine-definitions.md` |
| 実装（M2） | 完了 | ポート・`core`・アダプタ・ユースケース・UI・同梱アセット | `REF:docs/plans.md#m2-implement` |
| 品質強化（M3） | 完了 | アーキテクチャ検査・契約テスト・結合テスト・容量管理 | `REF:docs/plans.md#m3-hardening` |
| リリース準備（M4） | 完了 | README・開発者ガイド・CI・v0.1.0 のタグ付けとリリース | `REF:docs/plans.md#m4-release` |
| 使いやすさ・安全性（M5） | 完了 | Issue 洗い出し・CLI/JSON/信頼境界・プロキシ・配布互換性 | `REF:docs/plans.md#m5-usability-safety` |
| 実運用と仕様同期（M6） | 完了 | システム CA ルート・E4004 耐性・M5 残 Issue の解消・ドキュメント同期（PR #28） | `REF:docs/plans.md#m6-dogfood-sync` |
| 取得の作法と計測（M7） | 完了 | robots.txt の強制（#13）・`Retry-After`（#15）・`redirectPolicy` の 3xx（#17）・クォータ消費のずれ（#18） | `REF:docs/plans.md#m7-fetch-discipline` |
| 設定・監査・統合の適合（M8） | 完了 | `config show/path/init`（#11）・`quota reset` の履歴（#19）・設定探索順と環境変数（#20）・`search.merge` の統合（#22） | `REF:docs/plans.md#m8-config-quota-merge` |
| JSON・秘匿情報・ドキュメント（M9） | 完了 | `--json` の統一（#4/#5）・`refine` と対象解決（#7/#9）・表示 URL の伏字化（#12）・ドキュメント整理（#21/#23）（PR #32） | `REF:docs/plans.md#m9-json-and-docs` |
| 表示言語とエンジン言語（M10） | 完了 | CLI メッセージの全英語化・嘘をつく `ui.locale` の削除・`search.language` の追加 | `REF:docs/plans.md#m10-english-and-language` |
| 配布互換ゲート（M11） | 完了 | CI の Build & Distribution Compatibility の `E1003`（ステージした `assets/` の入れ子）を直し、同梱既定の解決を配布配置に依存させない | `REF:docs/plans.md#m11-distribution-assets` |
| ドキュメントとソースの同期（M12） | 完了 | docs 全 31 本の総点検・未実装仕様の切り分け・`GUIDE.md` の統合・未使用コードの削除 | `REF:docs/plans.md#m12-docs-source` |
| 実機監査と CLI・状態整合修正（M13〜M14） | 完了（PR #45 マージ済み） | Issue #37〜#44（ページング識別子・セッション再開・クォータ・doctor・表示整合）の洗い出しと修正 | `REF:docs/plans.md#m14-audit-fixes` |
| M5 棚卸し残課題の再監査（M15） | 完了（PR #46 マージ済み） | Issue #4/#5/#7/#9/#12/#21/#23 の仕様・設計・実装・回帰検証 | `REF:docs/plans.md#m15-m5-residuals` |
| 実環境検証のフォローアップ（M16） | 完了（PR #49 マージ済み） | 同一 refine の W4001 抑制（#47）・JSON 非信頼属性（#48）・Muse 検証記録 | `REF:docs/plans.md#m16-real-provider-followup` |
| 秘匿機能のスタブ検証と修正（M17） | 完了（PR #52 マージ済み） | G1 URL userinfo 成功系・埋込/不正 URL・robots 拒否（#50）と G2 応答ヘッダ・JSON/form body 秘匿・過剰変換修正（#51） | `REF:docs/plans.md#m17-secret-redaction-validation` |
| ゼロ前提の全量同期監査（M18） | 完了（PR #65 マージ済み） | 全仕様・設計・補助文書と `develop`（`0326c1a`）の再照合、Issue #53〜#64 起票、文書側の誤記・設計乖離修正 | `REF:docs/plans.md#m18-zero-assumption-sync-audit` |
| 監査指摘の実装修正（M19） | 完了（PR #66 マージ済み） | M18 の P0 Issue #62: `history clear` の全件消去と件数・`refine` 要約・永続化パス・セッション隔離 | `REF:docs/plans.md#m19-audit-remediation` |
| 監査指摘の実装修正 II（M20） | 完了（PR #67 マージ済み） | M18 の P1 Issue #57〜#60: エンジン定義・テンプレート／HTTP・ネットワーク・検索 URL／設定・プロファイル／文書・キャッシュ・コンテキスト | `REF:docs/plans.md#m20-audit-remediation-2` |
| 監査指摘の実装修正 III（M21） | 完了（PR #68 マージ済み） | M18 の P2 Issue #55/#61/#63: 検索結果キャッシュと設定／クォータ管理／対話モード | `REF:docs/plans.md#m21-audit-remediation-3` |
| 仕様・実装整合修正（M22） | 完了（PR #69 マージ済み） | 未発行コード 5 件の仕様注記と `E3003` hint 修正・`W4002` 引数順序・`W4001` の `refine` トリガ追記・`doctor` 到達性（HEAD・3 秒固定・再試行なし）と `rustc` 行の重複修正（#56）。#64 は M18/M21 で解決済みと照合確認 | `REF:docs/plans.md#m22-spec-impl-sync` |
| 未対応 Issue の closeout とトップレベル文書の状態復元（M23） | 完了（PR #70 マージ済み、`a2b549b`） | open Issue 31 件の実行検証（closeout）・M21 退行で失われた M13〜M14 / M17〜M19 の記録と `M014`〜`M018` 履歴エントリの復元・`M010`〜`M022` 欠落エントリの補記・行/アンカー整合の機械検査（rule-8）導入 | `REF:docs/plans.md#m23-closeout-docsync` |
| M21 残件の判断クローズと M23 マージ後の文書同期（M24） | 完了（PR #72 マージ済み、`45b6022`） | M21 質問パネル 3 件の検証と残余修正（#63-3 / #61-4 / #55-5）・`--no-filter` の `maxPerHost` / `maxResults` 適用は安全不変条件として保持（仕様・設計・`--help`・README）・M23 マージ後の文書同期 | `REF:docs/plans.md#m24-m21-residuals` |
| 結果セット上限の安全不変条件の境界ギャップ修正（M25） | 利用者の部分的なフィルタ設定（`maxPerHost` / `maxResults` 省略・`results` 節なし）で結果セット上限が丸ごと無効化されるギャップ（#73）を修正し、上限を「常に存在する」安全不変条件にする（省略時・節欠落時は既定集合の値を継承。明示指定は尊重） | `REF:docs/plans.md#m25-caps-invariant` |
<!-- SYNC:END project-status -->

---

## 2. 現在のブランチ・PR・直近の作業状態

- **ブランチ**: `arena/b7f10cc2-llmsearch`（base: develop `45b6022` = PR #72 マージ）。
- **状態**: M19〜M24（PR #66〜#72）はすべて develop にマージ済み。M25（結果セット上限の安全不変条件の境界ギャップ修正、Issue #73）は進行中で、develop 向け PR を作成する。マージは進行役が行う。
- **変更**: 利用者の部分的なフィルタ設定（`maxPerHost` / `maxResults` 省略・`results` 節なし）で結果セット上限が丸ごと無効化されるギャップを修正。`inherit_default_caps`（`src/core/config/filter.rs`）を追加し `resolve_filters`（`src/adapters/config/mod.rs`）の全解決パスの末端で既定集合の上限を継承。仕様 `filters.md` §2.1/§2.2/§3.1/§5.3 と設計 `filters.md` §1.2/§2.2/§3.3/§5.3 を更新。DECISION D039 と M025 を追記。
- **検証**: `REF:reports/m25-evidence/m25_verify.py`（`127.0.0.1` ループバック＋実バイナリ、7 ケース 8 アサーション）と単体テスト 5 件。全ゲート（`cargo test`・`verify.sh --quick`・`verify-docs.py`）。
- **ツールチェーン**: `/home/user/build/env.sh`。再起動時は `REF:docs/developers.md` §2.2 に従い復旧する。

## 3. 次の作業

1. M25 の PR（結果セット上限の安全不変条件の境界ギャップ修正、#73 を参照）をレビューし、マージは進行役が行う（エージェントは行わない）。
2. M25 マージ後、Issue #73 をクローズする（エージェントはクローズしない）。
3. 配布には新しいタグで `REF:.github/workflows/release.yml` を実行する（M16〜M25 の修正を含む。バージョン増分・タグ付けはリリース担当者の手順）。
4. MITM 環境での実 HTTPS 通信（Muse 等）は進行役が確認する。サンドボックス側の検証はローカルのプライベート CA まで。
5. 未計画の機能（`--profile`、`read --heading`、`--no-filter=all`、`history export --with-body` 等）は `REF:docs/plans.md#unplanned` に集約した。安全性の方針を独断で変更しない（`--no-filter` の上限維持は D038、結果セット上限の継承は D039 で安全不変条件として確定済み）。

## 4. コマンド所要時間（サンドボックス）

| コマンド | 初回 | 再実行 |
|---|---|---|
| bootstrap-rust | 約 1 分（339 MB） | 展開済みなら不要 |
| cargo build --locked | 約 74 秒 | 数秒 |
| cargo test --locked | 約 10 秒 | 数秒 |
| python3 docs/script/verify-docs.py | 1 秒未満 | 1 秒未満 |
