//! 結果フィルタ・本文フィルタ（JSON）。

use serde::{Deserialize, Serialize};

use crate::core::errors::{AppError, ErrorCode};
use crate::core::model::SearchHit;
use crate::core::url;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct FilterSet {
    #[serde(alias = "schema_version")]
    pub schema_version: u32,
    pub id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub description: Option<String>,
    pub mode: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub results: Option<ResultFilters>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content: Option<ContentFilters>,
    #[serde(flatten)]
    pub extra: serde_json::Map<String, serde_json::Value>,
}

/// フィルタ集計。
#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct FilterStats {
    pub kept: usize,
    pub removed: usize,
    /// 規則ごとの除外件数（キーは `results.deny[0]` 形式）。
    pub reasons: std::collections::BTreeMap<String, usize>,
    pub truncated_by_max_results: usize,
    pub truncated_by_max_per_host: usize,
    pub disabled: bool,
}

impl FilterStats {
    pub fn record(&mut self, key: impl Into<String>) {
        self.record_count(key, 1);
    }

    pub fn record_count(&mut self, key: impl Into<String>, count: usize) {
        if count == 0 {
            return;
        }
        let reason = self.reasons.entry(key.into()).or_insert(0);
        *reason = reason.saturating_add(count);
        self.removed = self.removed.saturating_add(count);
    }

    pub fn summary_line(&self) -> String {
        self.summary_line_for(self.kept, 0)
    }

    /// 表示件数と `--limit` による切り捨てを含む要約。
    pub fn summary_line_for(&self, shown: usize, truncated_by_limit: usize) -> String {
        // `truncated_by_limit` is a subset of `kept`; adding it here would double-count.
        let total = self
            .kept
            .saturating_add(self.removed)
            .saturating_add(self.truncated_by_max_results);
        if self.disabled
            && self.removed == 0
            && self.truncated_by_max_results == 0
            && truncated_by_limit == 0
        {
            return "(filters: disabled)".to_string();
        }
        if !self.disabled
            && self.removed == 0
            && self.truncated_by_max_results == 0
            && truncated_by_limit == 0
        {
            return format!("(filters: all {shown} shown)");
        }

        let mut details = Vec::new();
        if self.disabled {
            details.push("disabled".to_string());
        }
        details.push(format!("showing {shown} of {total} results"));
        let duplicate_removed = self.reasons.get("duplicateUrl").copied().unwrap_or(0);
        let rule_removed = self
            .removed
            .saturating_sub(self.truncated_by_max_per_host)
            .saturating_sub(duplicate_removed);
        if rule_removed > 0 {
            details.push(format!("{rule_removed} filtered out"));
        }
        if duplicate_removed > 0 {
            details.push(format!("{duplicate_removed} duplicate URLs removed"));
        }
        if self.truncated_by_max_per_host > 0 {
            details.push(format!(
                "{} omitted by maxPerHost",
                self.truncated_by_max_per_host
            ));
        }
        if self.truncated_by_max_results > 0 {
            details.push(format!(
                "{} omitted by maxResults",
                self.truncated_by_max_results
            ));
        }
        if truncated_by_limit > 0 {
            details.push(format!("{truncated_by_limit} beyond --limit"));
        }
        format!("(filters: {})", details.join("; "))
    }
}

/// 結果フィルタ。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct ResultFilters {
    pub deny: Vec<RuleSpec>,
    pub allow: Vec<RuleSpec>,
    pub require: Vec<RuleSpec>,
    #[serde(alias = "max_results", skip_serializing_if = "Option::is_none")]
    pub max_results: Option<usize>,
    #[serde(alias = "max_per_host", skip_serializing_if = "Option::is_none")]
    pub max_per_host: Option<usize>,
    pub diversity: bool,
}

/// フィルタ規則（複数キーは AND）。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct RuleSpec {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub host: Option<OneOrMany>,
    #[serde(alias = "host_regex", skip_serializing_if = "Option::is_none")]
    pub host_regex: Option<String>,
    #[serde(alias = "url_regex", skip_serializing_if = "Option::is_none")]
    pub url_regex: Option<String>,
    #[serde(alias = "path_prefix", skip_serializing_if = "Option::is_none")]
    pub path_prefix: Option<String>,
    #[serde(alias = "title_regex", skip_serializing_if = "Option::is_none")]
    pub title_regex: Option<String>,
    #[serde(alias = "snippet_regex", skip_serializing_if = "Option::is_none")]
    pub snippet_regex: Option<String>,
    #[serde(alias = "title_contains", skip_serializing_if = "Option::is_none")]
    pub title_contains: Option<OneOrMany>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub scheme: Option<OneOrMany>,
    #[serde(alias = "older_than_days", skip_serializing_if = "Option::is_none")]
    pub older_than_days: Option<i64>,
    #[serde(alias = "newer_than_days", skip_serializing_if = "Option::is_none")]
    pub newer_than_days: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub extension: Option<OneOrMany>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub language: Option<OneOrMany>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(untagged)]
pub enum OneOrMany {
    One(String),
    Many(Vec<String>),
}

impl OneOrMany {
    pub fn iter(&self) -> impl Iterator<Item = &String> {
        match self {
            OneOrMany::One(s) => std::slice::from_ref(s).iter(),
            OneOrMany::Many(v) => v.iter(),
        }
    }
}

/// コンパイル済みの規則。
#[derive(Debug, Clone)]
pub struct CompiledRule {
    pub id: String,
    pub spec: RuleSpec,
    host_re: Option<regex::Regex>,
    url_re: Option<regex::Regex>,
    title_re: Option<regex::Regex>,
    snippet_re: Option<regex::Regex>,
}

impl CompiledRule {
    pub fn compile(id: String, spec: RuleSpec) -> Result<Self, AppError> {
        let build = |pat: &Option<String>| -> Result<Option<regex::Regex>, AppError> {
            match pat {
                None => Ok(None),
                Some(p) => regex::Regex::new(p).map(Some).map_err(|e| {
                    AppError::with_detail(ErrorCode::E1004, format!("regular expression {p}: {e}"))
                }),
            }
        };
        Ok(Self {
            id,
            host_re: build(&spec.host_regex)?,
            url_re: build(&spec.url_regex)?,
            title_re: build(&spec.title_regex)?,
            snippet_re: build(&spec.snippet_regex)?,
            spec,
        })
    }
}

fn any_match(values: &OneOrMany, f: impl Fn(&str) -> bool) -> bool {
    values.iter().any(|v| f(v))
}

/// 規則が「何も指定していない」状態か。
fn is_empty_rule(spec: &RuleSpec) -> bool {
    spec.host.is_none()
        && spec.host_regex.is_none()
        && spec.url_regex.is_none()
        && spec.path_prefix.is_none()
        && spec.title_regex.is_none()
        && spec.snippet_regex.is_none()
        && spec.title_contains.is_none()
        && spec.scheme.is_none()
        && spec.older_than_days.is_none()
        && spec.newer_than_days.is_none()
        && spec.extension.is_none()
        && spec.language.is_none()
}

impl CompiledRule {
    pub fn matches(&self, hit: &SearchHit, now: chrono::NaiveDate) -> bool {
        let spec = &self.spec;
        if is_empty_rule(spec) {
            // 空の規則は何にも一致しない（全件除外を避ける）
            return false;
        }
        let url = match url::parse(&hit.url) {
            Ok(u) => u,
            Err(_) => return spec.host.is_some() || spec.url_regex.is_some(),
        };
        let host = url.host_str().unwrap_or_default().to_ascii_lowercase();
        if let Some(patterns) = &spec.host
            && !any_match(patterns, |p| url::suffix_match(&host, p))
        {
            return false;
        }
        if let Some(re) = &self.host_re
            && !re.is_match(&host)
        {
            return false;
        }
        if let Some(re) = &self.url_re
            && !re.is_match(hit.url.as_str())
        {
            return false;
        }
        if let Some(re) = &self.title_re
            && !re.is_match(&hit.title)
        {
            return false;
        }
        if let Some(re) = &self.snippet_re {
            let snippet = hit.snippet.clone().unwrap_or_default();
            if !re.is_match(&snippet) {
                return false;
            }
        }
        if let Some(prefix) = &spec.path_prefix
            && !url.path().starts_with(prefix.as_str())
        {
            return false;
        }
        if let Some(needles) = &spec.title_contains {
            let title = hit.title.to_lowercase();
            if !any_match(needles, |n| title.contains(&n.to_lowercase())) {
                return false;
            }
        }
        if let Some(schemes) = &spec.scheme
            && !any_match(schemes, |s| s.eq_ignore_ascii_case(url.scheme()))
        {
            return false;
        }
        if let Some(exts) = &spec.extension {
            let ext = url::extension(&url).unwrap_or_default();
            if !any_match(exts, |e| e.eq_ignore_ascii_case(&ext)) {
                return false;
            }
        }
        if let Some(lang) = &spec.language {
            let actual = hit.language.clone().unwrap_or_default();
            if !any_match(lang, |l| l.eq_ignore_ascii_case(&actual)) {
                return false;
            }
        }
        if spec.older_than_days.is_some() || spec.newer_than_days.is_some() {
            let Some(published) = hit.published.as_deref().and_then(parse_date) else {
                return false;
            };
            let age = (now - published).num_days();
            if let Some(days) = spec.older_than_days
                && age <= days
            {
                return false;
            }
            if let Some(days) = spec.newer_than_days
                && age >= days
            {
                return false;
            }
        }
        true
    }
}

fn parse_date(s: &str) -> Option<chrono::NaiveDate> {
    chrono::NaiveDate::parse_from_str(s.get(..10).unwrap_or(s), "%Y-%m-%d").ok()
}

/// コンパイル済みフィルタ集合。
#[derive(Debug, Clone)]
pub struct CompiledFilters {
    pub set: FilterSet,
    pub deny: Vec<CompiledRule>,
    pub allow: Vec<CompiledRule>,
    pub require: Vec<CompiledRule>,
}

impl CompiledFilters {
    pub fn compile(set: FilterSet) -> Result<Self, AppError> {
        // 不正な `schemaVersion`（!= 2）を拒否する（仕様 configuration.md §1.3）。
        // `Settings` / `NetworkProfile` / `QuotaPolicy` は検査していたが、
        // `FilterSet` は `schema_version` フィールドを読み込むだけで値を一切
        // 検証していなかった。
        if set.schema_version != 2 {
            return Err(AppError::with_detail(
                ErrorCode::E1004,
                format!(
                    "filters.schemaVersion = {} (supported: 2)",
                    set.schema_version
                ),
            ));
        }
        let compile_list =
            |prefix: &str, rules: &[RuleSpec]| -> Result<Vec<CompiledRule>, AppError> {
                rules
                    .iter()
                    .enumerate()
                    .map(|(i, r)| CompiledRule::compile(format!("{prefix}[{i}]"), r.clone()))
                    .collect()
            };
        let (deny, allow, require) = match &set.results {
            Some(r) => (
                compile_list("results.deny", &r.deny)?,
                compile_list("results.allow", &r.allow)?,
                compile_list("results.require", &r.require)?,
            ),
            None => (Vec::new(), Vec::new(), Vec::new()),
        };
        Ok(Self {
            set,
            deny,
            allow,
            require,
        })
    }

    pub fn result_filters(&self) -> Option<&ResultFilters> {
        self.set.results.as_ref()
    }

    pub fn content_filters(&self) -> Option<&ContentFilters> {
        self.set.content.as_ref()
    }
}

/// 結果フィルタを適用する。
pub fn apply_results(
    filters: &CompiledFilters,
    hits: Vec<SearchHit>,
    now: chrono::NaiveDate,
    disabled: bool,
) -> (Vec<SearchHit>, FilterStats) {
    let mut stats = FilterStats {
        disabled,
        ..Default::default()
    };
    let Some(rf) = filters.result_filters() else {
        stats.kept = hits.len();
        return (hits, stats);
    };

    let mut kept: Vec<SearchHit> = Vec::new();
    if disabled {
        // `--no-filter` bypasses user rules, but the result-set caps remain in force.
        kept = hits;
    } else {
        for hit in hits {
            if let Some(rule) = filters.deny.iter().find(|r| r.matches(&hit, now))
                && !filters.allow.iter().any(|r| r.matches(&hit, now))
            {
                stats.record(rule.id.clone());
                continue;
            }
            if let Some(rule) = filters.require.iter().find(|r| !r.matches(&hit, now)) {
                stats.record(rule.id.clone());
                continue;
            }
            kept.push(hit);
        }
    }

    // maxPerHost は規則フィルタと独立した集約上限として常に適用する。
    if let Some(max) = rf.max_per_host {
        let mut counts: std::collections::BTreeMap<String, usize> = Default::default();
        let mut out = Vec::new();
        for hit in kept {
            let host = url::parse(&hit.url)
                .ok()
                .and_then(|u| u.host_str().map(|s| s.to_string()))
                .unwrap_or_default();
            let c = counts.entry(host).or_insert(0);
            if *c >= max {
                stats.truncated_by_max_per_host += 1;
                stats.record("maxPerHost");
                continue;
            }
            *c += 1;
            out.push(hit);
        }
        kept = out;
    }

    if rf.diversity {
        kept = interleave_by_host(kept);
    }

    if let Some(max) = rf.max_results
        && kept.len() > max
    {
        stats.truncated_by_max_results = kept.len() - max;
        kept.truncate(max);
    }

    // 識別子を振り直す（欠番を作らない）
    for (i, hit) in kept.iter_mut().enumerate() {
        hit.id = (i + 1) as u32;
        hit.rank = (i + 1) as u32;
    }
    stats.kept = kept.len();
    (kept, stats)
}

/// 結果セットの上限（`maxPerHost` / `maxResults`）を既定集合の値で継承する。
///
/// 上限は安全不変条件（仕様 `filters.md` §5.3）であり、利用者が省略しても
/// 無効化できない。明示指定された値はそのまま尊重する（引き下げ・引き上げとも可）。
/// `results` 節そのものが無い場合は、上限のみを持つ `results` を合成する
/// （規則は追加しない）。既定集合に上限が無い場合は何も変更しない。
pub fn inherit_default_caps(set: &FilterSet, defaults: &FilterSet) -> FilterSet {
    let (def_per_host, def_results) = defaults
        .results
        .as_ref()
        .map(|r| (r.max_per_host, r.max_results))
        .unwrap_or((None, None));
    if def_per_host.is_none() && def_results.is_none() {
        return set.clone();
    }
    let mut out = set.clone();
    match out.results.as_mut() {
        Some(r) => {
            if r.max_per_host.is_none() {
                r.max_per_host = def_per_host;
            }
            if r.max_results.is_none() {
                r.max_results = def_results;
            }
        }
        None => {
            out.results = Some(ResultFilters {
                max_per_host: def_per_host,
                max_results: def_results,
                ..Default::default()
            });
        }
    }
    out
}

/// ホストを分散させて並べ替える（元順序は保持）。
pub fn interleave_by_host(hits: Vec<SearchHit>) -> Vec<SearchHit> {
    use std::collections::VecDeque;
    let mut order: Vec<String> = Vec::new();
    let mut queues: std::collections::HashMap<String, VecDeque<SearchHit>> = Default::default();
    for hit in hits {
        let host = url::parse(&hit.url)
            .ok()
            .and_then(|u| u.host_str().map(|s| s.to_string()))
            .unwrap_or_default();
        if !queues.contains_key(&host) {
            order.push(host.clone());
        }
        queues.entry(host).or_default().push_back(hit);
    }
    let mut out = Vec::new();
    loop {
        let mut progressed = false;
        for host in &order {
            if let Some(q) = queues.get_mut(host)
                && let Some(hit) = q.pop_front()
            {
                out.push(hit);
                progressed = true;
            }
        }
        if !progressed {
            break;
        }
    }
    out
}

/// 本文フィルタ。
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct ContentFilters {
    #[serde(alias = "strip_selectors")]
    pub strip_selectors: Vec<String>,
    #[serde(alias = "strip_patterns")]
    pub strip_patterns: Vec<String>,
    #[serde(alias = "strip_lines")]
    pub strip_lines: Vec<LineRule>,
    #[serde(alias = "keep_only")]
    pub keep_only: Vec<LineRule>,
    pub normalize: NormalizeOptions,
    #[serde(alias = "min_section_chars", skip_serializing_if = "Option::is_none")]
    pub min_section_chars: Option<usize>,
    #[serde(alias = "drop_empty_sections")]
    pub drop_empty_sections: bool,
    #[serde(alias = "max_heading_depth", skip_serializing_if = "Option::is_none")]
    pub max_heading_depth: Option<u8>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct LineRule {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub regex: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub equals: Option<String>,
    #[serde(alias = "shorter_than", skip_serializing_if = "Option::is_none")]
    pub shorter_than: Option<usize>,
    #[serde(alias = "repeated_at_least", skip_serializing_if = "Option::is_none")]
    pub repeated_at_least: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub boilerplate: Option<Vec<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase", default)]
pub struct NormalizeOptions {
    #[serde(alias = "collapse_blank_lines")]
    pub collapse_blank_lines: bool,
    #[serde(alias = "trim_line_ends")]
    pub trim_line_ends: bool,
    #[serde(alias = "ensure_trailing_newline")]
    pub ensure_trailing_newline: bool,
    #[serde(alias = "decode_entities")]
    pub decode_entities: bool,
}

impl Default for NormalizeOptions {
    fn default() -> Self {
        Self {
            collapse_blank_lines: true,
            trim_line_ends: true,
            ensure_trailing_newline: true,
            decode_entities: true,
        }
    }
}

impl LineRule {
    pub fn matches(
        &self,
        line: &str,
        freq: Option<&std::collections::HashMap<String, usize>>,
    ) -> bool {
        if let Some(pat) = &self.regex
            && let Ok(re) = regex::Regex::new(pat)
            && !re.is_match(line)
        {
            return false;
        }
        if let Some(eq) = &self.equals
            && line.trim() != eq.trim()
        {
            return false;
        }
        if let Some(min) = self.shorter_than
            && crate::core::text::chars(line.trim()) >= min
        {
            return false;
        }
        if let Some(at_least) = self.repeated_at_least {
            let key = line.trim().to_string();
            if key.is_empty() {
                return false;
            }
            let count = freq.and_then(|f| f.get(&key)).copied().unwrap_or(0);
            if count < at_least {
                return false;
            }
        }
        if let Some(words) = &self.boilerplate {
            let lower = line.to_lowercase();
            if !words.iter().any(|w| lower.contains(&w.to_lowercase())) {
                return false;
            }
        }
        true
    }
}

/// 本文フィルタを適用する（`stripPatterns` → `stripLines` → `keepOnly` → `normalize`）。
pub fn apply_content(filters: &CompiledFilters, md: &str, disabled: bool) -> (String, FilterStats) {
    let mut stats = FilterStats {
        disabled,
        kept: 1,
        ..Default::default()
    };
    if disabled {
        return (md.to_string(), stats);
    }
    let Some(cf) = filters.content_filters() else {
        return (md.to_string(), stats);
    };

    let mut text = md.to_string();
    for (i, pat) in cf.strip_patterns.iter().enumerate() {
        if let Ok(re) = regex::Regex::new(pat) {
            let before = text.len();
            text = re.replace_all(&text, "").to_string();
            if text.len() != before {
                *stats
                    .reasons
                    .entry(format!("content.stripPatterns[{i}]"))
                    .or_insert(0) += 1;
            }
        }
    }

    // 行頻度（repeatedAtLeast 用）
    let mut freq: std::collections::HashMap<String, usize> = Default::default();
    for line in text.lines() {
        let key = line.trim().to_string();
        if !key.is_empty() {
            *freq.entry(key).or_insert(0) += 1;
        }
    }

    if !cf.strip_lines.is_empty() {
        let lines: Vec<&str> = text.lines().collect();
        let flags = crate::core::outline::fence_flags(&lines);
        let mut out = Vec::new();
        for (i, line) in lines.iter().enumerate() {
            if flags[i] {
                out.push(*line);
                continue;
            }
            if let Some((idx, _)) = cf
                .strip_lines
                .iter()
                .enumerate()
                .find(|(_, r)| r.matches(line, Some(&freq)))
            {
                *stats
                    .reasons
                    .entry(format!("content.stripLines[{idx}]"))
                    .or_insert(0) += 1;
                stats.removed += 1;
                continue;
            }
            out.push(*line);
        }
        text = out.join("\n");
    }

    if !cf.keep_only.is_empty() {
        let lines: Vec<&str> = text.lines().collect();
        let flags = crate::core::outline::fence_flags(&lines);
        let mut out = Vec::new();
        for (i, line) in lines.iter().enumerate() {
            if flags[i] || line.trim().is_empty() {
                out.push(*line);
                continue;
            }
            if cf.keep_only.iter().any(|r| r.matches(line, Some(&freq))) {
                out.push(*line);
            } else {
                stats.removed += 1;
            }
        }
        text = out.join("\n");
    }

    text = crate::core::markdown::normalize(&text, &cf.normalize);
    (text, stats)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hit(id: u32, title: &str, url_str: &str) -> SearchHit {
        SearchHit {
            id,
            rank: id,
            title: title.into(),
            url: url_str.into(),
            site: None,
            snippet: None,
            published: None,
            engine: "x".into(),
            language: None,
        }
    }

    fn compiled(json: serde_json::Value) -> CompiledFilters {
        let set: FilterSet = serde_json::from_value(json).unwrap();
        CompiledFilters::compile(set).unwrap()
    }

    #[test]
    fn denies_by_extension_and_reddens_ids() {
        let f = compiled(serde_json::json!({
            "schemaVersion": 2, "id": "t",
            "results": {"deny": [{"extension": ["pdf"]}], "maxPerHost": 3}
        }));
        let hits = vec![
            hit(1, "a", "https://example.com/a"),
            hit(2, "b", "https://example.com/b.pdf"),
            hit(3, "c", "https://example.com/c"),
        ];
        let (kept, stats) = apply_results(
            &f,
            hits,
            chrono::NaiveDate::from_ymd_opt(2026, 1, 1).unwrap(),
            false,
        );
        assert_eq!(kept.len(), 2);
        assert_eq!(kept[1].id, 2);
        assert_eq!(stats.removed, 1);
        assert_eq!(stats.reasons.get("results.deny[0]"), Some(&1));
    }

    #[test]
    fn max_per_host_truncates() {
        let f = compiled(serde_json::json!({
            "schemaVersion": 2, "id": "t",
            "results": {"maxPerHost": 1}
        }));
        let hits = vec![
            hit(1, "a", "https://example.com/a"),
            hit(2, "b", "https://example.com/b"),
            hit(3, "c", "https://other.example.org/c"),
        ];
        let (kept, stats) = apply_results(
            &f,
            hits,
            chrono::NaiveDate::from_ymd_opt(2026, 1, 1).unwrap(),
            false,
        );
        assert_eq!(kept.len(), 2);
        assert_eq!(stats.truncated_by_max_per_host, 1);
        assert_eq!(stats.removed, 1);
        assert_eq!(stats.reasons.get("maxPerHost"), Some(&1));
    }

    #[test]
    fn no_filter_keeps_user_denied_hits_but_still_counts_host_cap() {
        let f = compiled(serde_json::json!({
            "schemaVersion": 2,
            "id": "t",
            "results": {
                "deny": [{"host": "blocked.example"}],
                "maxPerHost": 1
            }
        }));
        let hits = vec![
            hit(1, "a", "https://blocked.example/a"),
            hit(2, "b", "https://blocked.example/b"),
            hit(3, "c", "https://other.example/c"),
        ];
        let (kept, stats) = apply_results(
            &f,
            hits,
            chrono::NaiveDate::from_ymd_opt(2026, 1, 1).unwrap(),
            true,
        );
        assert_eq!(kept.len(), 2);
        assert!(stats.disabled);
        assert_eq!(stats.removed, 1);
        assert_eq!(stats.reasons.get("maxPerHost"), Some(&1));
        assert!(!stats.reasons.contains_key("results.deny[0]"));
    }

    #[test]
    fn snake_case_filter_keys_are_accepted_and_normalized_to_camel_case() {
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schema_version": 2,
            "id": "legacy",
            "results": {
                "deny": [{"url_regex": "example"}],
                "max_per_host": 2
            },
            "content": {
                "strip_selectors": ["nav"],
                "strip_lines": [{"repeated_at_least": 2}],
                "normalize": {"collapse_blank_lines": false}
            }
        }))
        .unwrap();
        let normalized = serde_json::to_value(set).unwrap();
        assert_eq!(normalized["schemaVersion"], 2);
        assert_eq!(normalized["results"]["maxPerHost"], 2);
        assert_eq!(normalized["results"]["deny"][0]["urlRegex"], "example");
        assert_eq!(normalized["content"]["stripSelectors"][0], "nav");
        assert_eq!(normalized["content"]["stripLines"][0]["repeatedAtLeast"], 2);
        assert_eq!(
            normalized["content"]["normalize"]["collapseBlankLines"],
            false
        );
        assert!(normalized["results"].get("max_per_host").is_none());
    }

    #[test]
    fn summary_does_not_double_count_page_limit_truncation() {
        let stats = FilterStats {
            kept: 10,
            ..Default::default()
        };
        let line = stats.summary_line_for(3, 7);
        assert!(line.contains("showing 3 of 10 results"));
        assert!(line.contains("7 beyond --limit"));
        assert!(!line.contains("17 results"));
    }

    #[test]
    fn strips_repeated_lines() {
        let f = compiled(serde_json::json!({
            "schemaVersion": 2, "id": "t",
            "content": {"stripLines": [{"repeatedAtLeast": 2}],
                        "normalize": {"collapseBlankLines": true}}
        }));
        let md = "keep\nNAV\nbody\nNAV\n";
        let (out, _) = apply_content(&f, md, false);
        assert!(!out.contains("NAV"));
        assert!(out.contains("keep"));
    }

    #[test]
    fn boilerplate_matching_is_case_insensitive() {
        let f = compiled(serde_json::json!({
            "schemaVersion": 2, "id": "t",
            "content": {"stripLines": [{"boilerplate": ["cookie"]}]}
        }));
        let (out, _) = apply_content(&f, "body\nAbout cookie usage\n", false);
        assert!(!out.to_lowercase().contains("cookie"));
    }

    fn defaults_with_caps() -> FilterSet {
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "default",
            "results": {"maxPerHost": 3, "maxResults": 60}
        }))
        .unwrap();
        set
    }

    #[test]
    fn inherit_caps_fill_omitted_values() {
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "partial",
            "results": {"deny": [{"host": ["bad.example"]}]}
        }))
        .unwrap();
        let out = inherit_default_caps(&set, &defaults_with_caps());
        let r = out.results.as_ref().unwrap();
        assert_eq!(r.max_per_host, Some(3));
        assert_eq!(r.max_results, Some(60));
        assert_eq!(r.deny.len(), 1); // 規則は維持
    }

    #[test]
    fn inherit_caps_respect_explicit_values() {
        // 明示指定（引き下げ・引き上げとも）は尊重される。
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "explicit",
            "results": {"maxPerHost": 10, "maxResults": 100}
        }))
        .unwrap();
        let out = inherit_default_caps(&set, &defaults_with_caps());
        let r = out.results.as_ref().unwrap();
        assert_eq!(r.max_per_host, Some(10));
        assert_eq!(r.max_results, Some(100));
    }

    #[test]
    fn inherit_caps_synthesize_results_section() {
        // `results` 節が無い場合は上限のみを持つ節を合成する（規則は追加しない）。
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "content-only",
            "content": {"stripPatterns": ["x"]}
        }))
        .unwrap();
        let out = inherit_default_caps(&set, &defaults_with_caps());
        let r = out.results.as_ref().unwrap();
        assert_eq!(r.max_per_host, Some(3));
        assert_eq!(r.max_results, Some(60));
        assert!(r.deny.is_empty() && r.allow.is_empty() && r.require.is_empty());
        assert_eq!(out.content.as_ref().unwrap().strip_patterns.len(), 1);
    }

    #[test]
    fn inherit_caps_noop_when_defaults_have_no_caps() {
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "s"
        }))
        .unwrap();
        let defaults: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "default"
        }))
        .unwrap();
        let out = inherit_default_caps(&set, &defaults);
        assert!(out.results.is_none());
    }

    #[test]
    fn apply_results_caps_apply_even_with_rules_only_via_inherited_set() {
        // 継承後のセット（上限のみ＋規則）で上限が切捨てることを確認。
        let set: FilterSet = serde_json::from_value(serde_json::json!({
            "schemaVersion": 2, "id": "partial",
            "results": {"deny": []}
        }))
        .unwrap();
        let inherited = inherit_default_caps(&set, &defaults_with_caps());
        let f = CompiledFilters::compile(inherited).unwrap();
        let hits = vec![
            hit(1, "a", "https://h1.example/a"),
            hit(2, "b", "https://h1.example/b"),
            hit(3, "c", "https://h1.example/c"),
            hit(4, "d", "https://h1.example/d"),
            hit(5, "e", "https://h2.example/e"),
        ];
        let (kept, stats) = apply_results(
            &f,
            hits,
            chrono::NaiveDate::from_ymd_opt(2026, 1, 1).unwrap(),
            false,
        );
        assert_eq!(kept.len(), 4);
        assert_eq!(stats.truncated_by_max_per_host, 1);
    }
}
