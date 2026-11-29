//! 文書の取得・アウトライン・節の読み出し。

use crate::core::config::filter::apply_content;
use crate::core::config::quota::{Metric, Usage};
use crate::core::context;
use crate::core::errors::{AppError, Diagnostic, ErrorCode, WarningCode};
use crate::core::model::{Heading, SectionBody};
use crate::core::outline;
use crate::core::session::{DocumentRef, Selection, cache_key};
use crate::core::text;
use crate::ports::fetch::{FetchOptions, Fetcher};
use crate::usecases::App;

/// 文書取得の結果。
#[derive(Debug, Clone)]
pub struct Fetched {
    pub document: DocumentRef,
    pub new: bool,
    pub warnings: Vec<Diagnostic>,
    /// 取得した本文（`load` がキャッシュを読み直さないように持つ）。
    pub markdown: String,
}

/// 取得済み文書（本文付き）。
pub struct LoadedDocument {
    pub document: DocumentRef,
    pub markdown: String,
    /// キャッシュを使わずに取り直したか。
    pub refetched: bool,
}

/// 取得してセッションへ登録する。
pub fn fetch(app: &mut App, url: &url::Url) -> Result<Fetched, AppError> {
    let fetcher = crate::adapters::extract::HttpFetcher::new(
        std::sync::Arc::clone(&app.http),
        Some(std::sync::Arc::clone(&app.documents)),
        std::sync::Arc::clone(&app.clock),
        std::sync::Arc::clone(&app.reporter),
    )
    .with_robots(std::sync::Arc::new(
        crate::adapters::robots::RobotsGate::new(
            app.paths.robots_file(),
            std::sync::Arc::clone(&app.http),
            std::sync::Arc::clone(&app.clock),
            std::sync::Arc::clone(&app.reporter),
        )
        .with_secrets(app.redaction_list()),
    ));

    let id_hint = app.ensure_session()?;
    app.set_session(id_hint.clone());
    let mut guard = app.guard()?;
    guard.check(Metric::Fetches, 1)?;

    let options = FetchOptions {
        refresh: app.refresh,
        // `cache.enabled=false`（環境変数 `LLMSEARCH_NO_CACHE=1`）も「読み書きしない」
        no_cache: app.no_cache || !app.settings.cache.enabled,
        // 抽出方式は設定 `document.extractMode`（コマンドの `--extract-mode`
        // が指定されていればその値が先に反映されている）。仕様
        // document-fetching.md §2.1（Issue #55: 従来は Density にハードコード）。
        extract_mode: app.settings.document.extract_mode,
        ttl_hours: app.settings.cache.ttl_hours,
        profile: app.network.clone(),
        max_chars: None,
        content_filters: app.filters.content_filters().cloned(),
        tracking: app.tracking.clone(),
    };

    let fetched = fetcher.fetch(url, &options)?;
    let chars = text::chars(&fetched.markdown);

    if let Some(max) = app.settings.cache.max_size_mb.checked_mul(1024 * 1024)
        && app.documents.total_bytes().unwrap_or(0) > max
    {
        app.reporter.warn(&Diagnostic::new(
            WarningCode::W5002,
            "the state directory exceeds its size limit (delete old cache entries)".to_string(),
        ));
    }

    // `chars` は消費しない。仕様 quotas.md §3.1 は `chars` を「出力した本文の
    // 文字数（`read` の合計）」とし、`outline` は `fetches` のみを消費する。
    // 取得しただけでは本文の予算を減らさない。
    guard.consume_all(Usage {
        fetches: if fetched.cached { 0 } else { 1 },
        ..Default::default()
    })?;

    let mut session = app
        .sessions
        .load(&id_hint)?
        .unwrap_or_else(|| crate::core::session::SessionState::new(&id_hint, app.clock.now_utc()));

    let document = DocumentRef {
        id: 0,
        url: url.to_string(),
        final_url: fetched.meta.final_url.clone(),
        title: fetched.meta.title.clone(),
        fetched_at: fetched.meta.fetched_at.clone(),
        chars: fetched.meta.chars,
        headings: fetched.meta.headings,
        warnings: fetched.meta.warnings.clone(),
        cache_key: cache_key(url.as_str()),
    };
    let new = session.find_document(0).is_none();
    let id = session.register_document(document.clone());
    let mut document = document;
    document.id = id;
    session.touch(app.clock.now_utc());
    app.sessions.save(&session)?;

    // 履歴へ書く URL も、検索・表示 URL と同じ規則で伏せる。
    let redactions = app.redaction_list();
    let entry = crate::core::history::HistoryEntry::new(
        app.history.next_id().unwrap_or_else(|_| "H?".to_string()),
        app.clock.now_utc(),
        id_hint,
        crate::core::history::EventType::Fetch,
        serde_json::json!({
            // 仕様 history.md §1.1 と一致させるフィールド群（url/finalUrl/status/
            // bytes/durationMs/extractor）。document/chars/cached/robotsSkipped は
            // 実運用で有用な追加情報として併記する。
            "url": crate::core::url::redact(url, &redactions),
            "finalUrl": crate::core::url::redact_url_str(&fetched.meta.final_url, &redactions),
            "status": fetched.meta.status,
            "bytes": fetched.meta.bytes,
            "durationMs": fetched.meta.duration_ms,
            "extractor": fetched.meta.extractor,
            "document": format!("D{id}"),
            "chars": chars,
            "cached": fetched.cached,
            "robotsSkipped": !app.network.robots.respect,
        }),
    );
    let _ = app.append_history(&entry);

    let warnings: Vec<Diagnostic> = fetched.warnings.clone();
    Ok(Fetched {
        document,
        new,
        warnings,
        markdown: fetched.markdown.clone(),
    })
}

/// セッション内の文書を読み込む（キャッシュ失効時は再取得）。
///
/// キャッシュを再利用するには、`--refresh`・`--no-cache`・`cache.enabled=false`
/// がいずれも無効で、かつエントリが TTL（`expires_at`）の有効期限内であること
/// （仕様 configuration.md §5.1/§5.3、document-fetching.md §5）。従来は読込側が
/// これらをすべて無視し、古くなったキャッシュ本文を返却していた。
pub fn load(app: &mut App, document: &DocumentRef) -> Result<LoadedDocument, AppError> {
    let url = crate::core::url::parse(&document.url)?;
    let cached = app.documents.get(&url)?;
    if let Some((meta, markdown)) = cached
        && !app.refresh
        && !app.no_cache
        && app.settings.cache.enabled
        && cache_entry_valid(app.settings.cache.ttl_hours, app.clock.now_utc(), &meta)
    {
        return Ok(LoadedDocument {
            document: document.clone(),
            markdown,
            refetched: false,
        });
    }
    let fetched = fetch(app, &url)?;
    Ok(LoadedDocument {
        document: fetched.document,
        markdown: fetched.markdown,
        refetched: true,
    })
}

/// キャッシュエントリが再利用可能か（TTL・キャッシュ可能性・設定 `ttl_hours` を検査する）。
///
/// 純関数として `ttl_hours` と `now` を受け取り、単体検証できるようにする
/// （問題 #60-1: 読込側が `expires_at`・`--no-cache`・`cache.enabled=false` を
/// 無視していた。呼び出し側は `!no_cache` と `cache.enabled` を併せて検査する）。
fn cache_entry_valid(
    ttl_hours: u64,
    now: chrono::DateTime<chrono::Utc>,
    meta: &crate::core::model::DocumentMeta,
) -> bool {
    if !meta.cacheable {
        return false;
    }
    if ttl_hours == 0 {
        return false;
    }
    let Ok(expires) = chrono::DateTime::parse_from_rfc3339(&meta.expires_at) else {
        return false;
    };
    now <= expires.with_timezone(&chrono::Utc)
}

/// アウトライン（見出し一覧）。
#[derive(Debug, Clone)]
pub struct OutlineView {
    pub document: DocumentRef,
    pub headings: Vec<Heading>,
    pub depth: u8,
    pub hidden: usize,
    pub total_chars: usize,
    /// 見出しが 1 つも無い場合に本文全体を指す `S0` を出すか。
    pub whole_body: bool,
}

/// 見出しを抽出して表示用にまとめる。
pub fn outline(app: &mut App, document: &DocumentRef, depth: u8) -> Result<OutlineView, AppError> {
    let loaded = load(app, document)?;
    let markdown = filter_content(app, &loaded.markdown);
    let mut headings = outline::extract_headings(&markdown);
    // 再取得で見出し構成が変わった場合は知らせる（節 ID のずれに気付けるように）
    if loaded.refetched && loaded.document.headings != headings.len() {
        app.reporter.warn(&Diagnostic::new(
            WarningCode::W3004,
            format!(
                "refetching D{} changed the number of headings from {} to {}",
                loaded.document.id,
                loaded.document.headings,
                headings.len()
            ),
        ));
    }
    let hidden = headings.iter().filter(|h| h.level > depth).count();
    for h in headings.iter_mut() {
        if h.level > depth {
            h.hidden = true;
        }
    }
    let total_chars = text::chars(&markdown);
    let whole_body = headings.is_empty();
    let entry = crate::core::history::HistoryEntry::new(
        app.history.next_id().unwrap_or_else(|_| "H?".to_string()),
        app.clock.now_utc(),
        app.current_session_id(),
        crate::core::history::EventType::Outline,
        serde_json::json!({
            "document": format!("D{}", document.id),
            "depth": depth,
            "headings": headings.len(),
            "hidden": hidden,
        }),
    );
    let _ = app.append_history(&entry);
    Ok(OutlineView {
        document: loaded.document,
        headings,
        depth,
        hidden,
        total_chars,
        whole_body,
    })
}

/// 節を選んで本文を組み立てる。
#[derive(Debug, Clone)]
pub struct ReadOutcome {
    pub sections: Vec<SectionBody>,
    pub total_chars: usize,
    pub budget: usize,
    pub truncated: bool,
}

/// 節を読む。
pub fn read(
    app: &mut App,
    document: &DocumentRef,
    section_ids: &[u32],
    include_children: bool,
) -> Result<ReadOutcome, AppError> {
    let loaded = load(app, document)?;
    let markdown = filter_content(app, &loaded.markdown);
    let headings = outline::extract_headings(&markdown);

    let budget = app.settings.context.max_chars;
    let mut bodies: Vec<SectionBody> = Vec::new();

    if headings.is_empty() || section_ids.contains(&0) {
        let raw = outline::whole_body(&markdown);
        let (text_out, truncated, total) = context::truncate_to_budget(&raw, budget);
        bodies.push(SectionBody {
            heading_id: 0,
            level: 1,
            heading: loaded.document.title.clone(),
            text: text_out,
            chars: total,
            truncated,
            next_heading_id: None,
            omitted_children: 0,
        });
    } else {
        // 包含関係の解決: 親が選ばれたら子は省略
        let mut selected: Vec<&Heading> = Vec::new();
        for id in section_ids {
            if let Some(h) = headings.iter().find(|h| h.id == *id) {
                selected.push(h);
            }
        }
        if selected.is_empty() {
            return Err(AppError::with_detail(
                ErrorCode::E1006,
                format!(
                    "section not found (available: {})",
                    headings
                        .iter()
                        .take(10)
                        .map(|h| h.label())
                        .collect::<Vec<_>>()
                        .join(", ")
                ),
            )
            .hint("run `outline` to list the available sections"));
        }
        selected.sort_by_key(|h| h.start_line);
        let mut covered: Vec<(usize, usize)> = Vec::new();
        let mut omit: std::collections::HashMap<u32, usize> = Default::default();
        for h in &headings {
            if h.hidden {
                continue;
            }
        }
        for h in &selected {
            if covered
                .iter()
                .any(|(s, e)| h.start_line >= *s && h.start_line <= *e)
            {
                *omit.entry(h.id).or_insert(0) += 1;
                continue;
            }
            covered.push((h.start_line, h.end_line));
        }

        let sizes: Vec<usize> = selected
            .iter()
            .filter(|h| !omit.contains_key(&h.id))
            .map(|h| {
                let raw = outline::section_text(&markdown, h, include_children);
                text::chars(&raw)
            })
            .collect();
        let alloc = context::allocate(budget, &sizes);

        let mut alloc_iter = alloc.iter();
        for h in &selected {
            if omit.contains_key(&h.id) {
                continue;
            }
            let raw = outline::section_text(&markdown, h, include_children);
            let limit = alloc_iter.next().copied().unwrap_or(budget);
            let (body, truncated, total) = context::truncate_to_budget(&raw, limit);
            let children = outline::child_count(&headings, h);
            let omitted = if include_children { 0 } else { children };
            let next = next_heading_id(&headings, h);
            bodies.push(SectionBody {
                heading_id: h.id,
                level: h.level,
                heading: h.text.clone(),
                text: body,
                chars: total,
                truncated,
                next_heading_id: next,
                omitted_children: omitted,
            });
        }
    }

    let total_chars: usize = bodies.iter().map(|b| text::chars(&b.text)).sum();
    let truncated = bodies.iter().any(|b| b.truncated);

    // まず chars クォータを確定する。超過（`E5004`）で失敗した場合は履歴に
    // 成功イベントを残さない（従来は `append_history` が `consume_all` より先
    // に来たため、失敗した `read` も成功として履歴に残っていた）。
    let mut guard = app.guard()?;
    guard.consume_all(Usage {
        chars: total_chars as u64,
        ..Default::default()
    })?;

    if let Some(first) = bodies.first() {
        let entry = crate::core::history::HistoryEntry::new(
            app.history.next_id().unwrap_or_else(|_| "H?".to_string()),
            app.clock.now_utc(),
            app.current_session_id(),
            crate::core::history::EventType::Read,
            serde_json::json!({
                "document": format!("D{}", document.id),
                "section": format!("D{}:S{}", document.id, first.heading_id),
                "heading": first.heading.clone(),
                "chars": total_chars,
                "truncated": truncated,
            }),
        );
        let _ = app.append_history(&entry);
    }

    Ok(ReadOutcome {
        sections: bodies,
        total_chars,
        budget,
        truncated,
    })
}

fn next_heading_id(headings: &[Heading], current: &Heading) -> Option<u32> {
    headings
        .iter()
        .find(|h| h.start_line > current.start_line && h.level <= current.level && !h.hidden)
        .map(|h| h.id)
}

fn filter_content(app: &App, markdown: &str) -> String {
    let (text_out, _stats) = apply_content(&app.filters, markdown, app.no_filter);
    text_out
}

/// 選択を記録する。
pub fn record_selection(app: &mut App, selections: &[(u32, u32)]) -> Result<(), AppError> {
    let id = app.ensure_session()?;
    let mut session = app
        .sessions
        .load(&id)?
        .unwrap_or_else(|| crate::core::session::SessionState::new(&id, app.clock.now_utc()));
    let mut order = session
        .selections
        .iter()
        .map(|s| s.order)
        .max()
        .unwrap_or(0);
    for (document, section) in selections {
        order += 1;
        session.selections.push(Selection {
            document: *document,
            section: *section,
            order,
        });
    }
    session.touch(app.clock.now_utc());
    app.sessions.save(&session)?;
    let entry = crate::core::history::HistoryEntry::new(
        app.history.next_id().unwrap_or_else(|_| "H?".to_string()),
        app.clock.now_utc(),
        id,
        crate::core::history::EventType::Select,
        serde_json::json!({
            "items": selections
                .iter()
                .map(|(d, s)| format!("D{d}:S{s}"))
                .collect::<Vec<_>>(),
        }),
    );
    let _ = app.append_history(&entry);
    Ok(())
}

/// 節本文の出力ヘッダ。
pub fn section_header(document: &DocumentRef, body: &SectionBody) -> String {
    format!(
        "--- D{}:S{} | {} | h{} | {} chars ---",
        document.id, body.heading_id, body.heading, body.level, body.chars
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn header_contains_ids() {
        let doc = DocumentRef {
            id: 1,
            title: "t".into(),
            ..Default::default()
        };
        let body = SectionBody {
            heading_id: 3,
            level: 2,
            heading: "heading".into(),
            text: "x".into(),
            chars: 10,
            truncated: false,
            next_heading_id: None,
            omitted_children: 0,
        };
        let header = section_header(&doc, &body);
        assert!(header.contains("D1:S3"));
        assert!(header.contains("h2"));
    }

    #[test]
    fn next_heading_walks_siblings() {
        let md = "# a\n\n## b\n\ntext\n\n## c\n";
        let headings = outline::extract_headings(md);
        let next = next_heading_id(&headings, &headings[1]);
        assert_eq!(next, Some(3));
    }

    /// #60-1: キャッシュの読込側が `expires_at`（TTL）・`ttl_hours`・`cacheable` を
    /// 検査すること（`--no-cache` と `cache.enabled=false` は `load` の呼び出し側で
    /// `!app.no_cache` / `app.settings.cache.enabled` として併せて検査される）。
    #[test]
    fn cache_entry_valid_gates_ttl_cacheable_and_expiry() {
        use crate::core::model::DocumentMeta;
        let now = chrono::DateTime::parse_from_rfc3339("2026-11-28T00:00:00Z")
            .unwrap()
            .with_timezone(&chrono::Utc);
        let mut meta = DocumentMeta {
            url: "https://e.jp/".into(),
            final_url: "https://e.jp/".into(),
            title: "t".into(),
            fetched_at: "2026-11-28T00:00:00Z".into(),
            expires_at: "2026-11-29T00:00:00Z".into(),
            chars: 10,
            headings: 1,
            extractor: "density".into(),
            cacheable: true,
            ..Default::default()
        };
        // 有効期限内 & cacheable & ttl_hours>0 -> 再利用可能。
        assert!(cache_entry_valid(24, now, &meta));
        // 期限切れ（`expires_at` が過去）-> 再利用不可（再取得）。
        meta.expires_at = "2000-01-01T00:00:00Z".into();
        assert!(!cache_entry_valid(24, now, &meta));
        // `ttl_hours=0` -> 再利用不可。
        meta.expires_at = "2026-11-29T00:00:00Z".into();
        assert!(!cache_entry_valid(0, now, &meta));
        // `cacheable=false`（例: `Cache-Control: no-store`）-> 再利用不可。
        meta.cacheable = false;
        assert!(!cache_entry_valid(24, now, &meta));
    }
}
