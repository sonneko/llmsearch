//! 対話モードの進行。

use std::io::{BufRead, Write};

use crate::core::config::quota::Metric;
use crate::core::errors::{AppError, ErrorCode};
use crate::core::select::{self, Ref};
use crate::core::session::{DocumentRef, SessionState};
use crate::ui::menu::{self, Input, Screen};
use crate::ui::render::Renderer;
use crate::usecases::{App, document, history as history_uc, search as search_uc};

/// 対話モードの実行。
pub struct Interactive {
    app: App,
    renderer: Renderer,
    screen: Screen,
    session: SessionState,
    query: String,
    /// 現在の表示対象文書（選択順）。
    documents: Vec<DocumentRef>,
    /// 直近のアウトライン深度。
    depth: u8,
    /// 連続した不正入力の回数。
    invalid: u32,
    /// `4) Edit the query` からの再編集（`true` のとき検索語入力は
    /// `refine` として扱う。仕様 cli-interface.md §2.1）。
    editing_query: bool,
    /// 次に表示する結果一覧の開始位置（`None` は末尾ウィンドウの再表示）。
    /// 仕様 §2.1: 「取得済みの結果は再表示せず」。
    results_start: Option<usize>,
}

impl Interactive {
    pub fn new(app: App, renderer: Renderer) -> Self {
        let depth = app.settings.context.outline_depth;
        renderer.set_secrets(app.redaction_list());
        Self {
            app,
            renderer,
            screen: Screen::Query,
            session: SessionState::default(),
            query: String::new(),
            documents: Vec::new(),
            depth,
            invalid: 0,
            editing_query: false,
            results_start: None,
        }
    }

    /// 起動（`stdin` から 1 行ずつ読む）。
    pub fn run(&mut self, input: &mut dyn BufRead, out: &mut dyn Write) -> Result<(), AppError> {
        let id = self.app.ensure_session()?;
        if let Some(session) = self.app.sessions.load(&id)? {
            self.session = session;
            if !self.session.last_query.is_empty() {
                self.query = self.session.last_query.clone();
            }
        } else {
            self.session = SessionState::new(&id, self.app.clock.now_utc());
            self.app.sessions.save(&self.session)?;
        }
        self.app.set_session(&id);
        if !self.app.quiet {
            // セッション案内は標準エラー（仕様 cli-interface.md §4.1）。
            self.renderer
                .info(&format!("session {id} (resume with --session {id})"));
        }

        loop {
            match self.screen {
                Screen::Query => {
                    // 検索語の編集では現在の検索語を初期値として出す
                    // （仕様 §2.1: `4) Edit the query`）。
                    if self.editing_query && !self.query.is_empty() {
                        chrome_write(&format!("query: {}", self.query))?;
                    } else {
                        chrome_write("query: ")?;
                    }
                    let Some(line) = read_line(input)? else {
                        return Ok(());
                    };
                    match menu::parse_input(Screen::Query, &line) {
                        Input::Query(q) => {
                            self.invalid = 0;
                            let editing = self.editing_query;
                            self.editing_query = false;
                            if editing {
                                self.run_refine(&q)?;
                            } else {
                                self.query = q;
                                self.run_search()?;
                            }
                        }
                        Input::Empty => {
                            self.invalid = 0;
                            if self.editing_query {
                                // 空入力 = 初期値（現在のクエリ）のままで再検索。
                                let same = self.query.clone();
                                self.editing_query = false;
                                self.run_refine(&same)?;
                            }
                            // 初期画面では何もせず現在の画面に留まる（§5.1）。
                        }
                        Input::Command(c) if c == "quit" => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Command(c) if c == "help" => {
                            self.invalid = 0;
                            self.show_help()?;
                        }
                        // 検索語画面で無効な 1 語コマンド（`b` / `n` / `r` /
                        // `s`）は不正入力として数える（§5.1）。
                        _ => {
                            if self.invalid()? && !self.session.results.is_empty() {
                                self.screen = Screen::Results;
                            }
                        }
                    }
                }
                Screen::Results => {
                    self.show_results(out)?;
                    chrome_write(&menu::results_menu(
                        self.session.next_result_id(),
                        !self.session.page.exhausted,
                    ))?;
                    let Some(line) = read_line(input)? else {
                        return Ok(());
                    };
                    let mut next: Option<Screen> = None;
                    match menu::parse_input(Screen::Results, &line) {
                        Input::Choice(1) => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Choice(2) => {
                            self.invalid = 0;
                            next = Some(Screen::SelectResults);
                        }
                        Input::Choice(3) => {
                            self.invalid = 0;
                            self.show_next()?;
                        }
                        Input::Choice(4) => {
                            self.invalid = 0;
                            self.editing_query = true;
                            next = Some(Screen::Query);
                        }
                        Input::Command(c) if c == "quit" => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Command(c) if c == "next" => {
                            self.invalid = 0;
                            self.show_next()?;
                        }
                        Input::Command(c) if c == "refine" => {
                            self.invalid = 0;
                            self.editing_query = true;
                            next = Some(Screen::Query);
                        }
                        Input::Command(c) if c == "history" => {
                            self.invalid = 0;
                            self.show_history(out)?;
                        }
                        Input::Empty => {
                            self.invalid = 0;
                            continue;
                        }
                        _ => {
                            // 3 回で「戻る」先は結果メニュー自体（同一一覧の
                            // 再表示）。§5.1。
                            self.invalid()?;
                        }
                    }
                    if let Some(screen) = next {
                        self.screen = screen;
                    }
                }
                Screen::SelectResults => {
                    chrome_write("selection (e.g. 1,3 / 1-3 / R1): ")?;
                    let Some(line) = read_line(input)? else {
                        return Ok(());
                    };
                    match menu::parse_input(Screen::SelectResults, &line) {
                        Input::Selection(selections) => {
                            self.invalid = 0;
                            self.fetch_selected(&selections)?;
                            if self.documents.is_empty() {
                                self.screen = Screen::Results;
                            } else {
                                self.screen = Screen::Outline;
                            }
                        }
                        Input::Empty => {
                            self.invalid = 0;
                            self.screen = Screen::Results;
                        }
                        Input::Command(c) if c == "back" => {
                            self.invalid = 0;
                            self.screen = Screen::Results;
                        }
                        Input::Command(c) if c == "quit" => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Command(c) if c == "history" => {
                            self.invalid = 0;
                            self.show_history(out)?;
                        }
                        _ => {
                            if self.invalid()? {
                                self.screen = Screen::Results;
                            }
                        }
                    }
                }
                Screen::Outline => {
                    self.show_outline(out)?;
                    chrome_write(&menu::outline_menu())?;
                    let Some(line) = read_line(input)? else {
                        return Ok(());
                    };
                    let mut next: Option<Screen> = None;
                    match menu::parse_input(Screen::Outline, &line) {
                        Input::Choice(1) => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Choice(2) => {
                            self.invalid = 0;
                            next = Some(Screen::SelectSections);
                        }
                        Input::Choice(3) => {
                            self.invalid = 0;
                            chrome_write("depth (2-4): ")?;
                            if let Some(depth_line) = read_line(input)? {
                                match menu::parse_input(Screen::Outline, &depth_line) {
                                    Input::Choice(n) if (2..=4).contains(&n) => {
                                        self.depth = n;
                                        self.app.settings.context.outline_depth = n;
                                    }
                                    _ => {
                                        self.renderer.err("enter a number between 2 and 4");
                                    }
                                }
                            }
                        }
                        Input::Choice(4) => {
                            self.invalid = 0;
                            next = Some(Screen::Results);
                        }
                        Input::Choice(5) => {
                            self.invalid = 0;
                            self.show_history(out)?;
                        }
                        Input::Command(c) if c == "quit" => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        Input::Command(c) if c == "back" => {
                            self.invalid = 0;
                            next = Some(Screen::Results);
                        }
                        Input::Command(c) if c == "history" => {
                            self.invalid = 0;
                            self.show_history(out)?;
                        }
                        Input::Empty => {
                            self.invalid = 0;
                            continue;
                        }
                        _ => {
                            // 3 回で検索結果メニューへ戻る（§5.1）。
                            if self.invalid()? {
                                self.screen = Screen::Results;
                            }
                        }
                    }
                    if let Some(screen) = next {
                        self.screen = screen;
                    }
                }
                Screen::SelectSections => {
                    chrome_write("section (e.g. D1:S3 / S3): ")?;
                    let Some(line) = read_line(input)? else {
                        return Ok(());
                    };
                    match menu::parse_input(Screen::SelectSections, &line) {
                        Input::Selection(selections) => {
                            self.invalid = 0;
                            self.read_sections(out, &selections)?;
                            self.screen = Screen::Outline;
                        }
                        Input::Empty => {
                            self.invalid = 0;
                            self.screen = Screen::Outline;
                        }
                        Input::Command(c) if c == "back" => {
                            self.invalid = 0;
                            self.screen = Screen::Outline;
                        }
                        Input::Command(c) if c == "quit" => {
                            self.invalid = 0;
                            return Ok(());
                        }
                        _ => {
                            // 3 回で検索結果メニューへ戻る（§5.1）。
                            if self.invalid()? {
                                self.screen = Screen::Results;
                            }
                        }
                    }
                }
                Screen::History => {
                    self.show_history(out)?;
                    self.screen = Screen::Results;
                }
                Screen::Exit => return Ok(()),
            }
        }
    }

    fn run_search(&mut self) -> Result<(), AppError> {
        let query = self.query.clone();
        match search_uc::run(&mut self.app, &query, 1) {
            Ok(outcome) => {
                for w in &outcome.warnings {
                    self.renderer.warn(w);
                }
                self.session = search_uc::apply_to_session(&mut self.app, &outcome, &query)?;
                self.app.set_session(&self.session.session_id);
                self.documents.clear();
                self.results_start = Some(0);
                self.search_info_line("search", &outcome);
                self.screen = Screen::Results;
            }
            Err(err) => {
                self.renderer.error(&err);
                self.screen = Screen::Query;
            }
        }
        Ok(())
    }

    /// `4) Edit the query` — 直前クエリからの `refine`。
    ///
    /// `EventType::Refine` 履歴とクエリ変更警告（`W4001`）を `refine`
    /// ユースケースが発行する（仕様 cli-interface.md §2.1・§5.1、
    /// search.md）。 Issue #63: 従来は新規 `search` を呼んでいた。
    fn run_refine(&mut self, new_query: &str) -> Result<(), AppError> {
        let previous = self.query.clone();
        match search_uc::refine(&mut self.app, &previous, new_query) {
            Ok(outcome) => {
                for w in &outcome.warnings {
                    self.renderer.warn(w);
                }
                self.session = search_uc::apply_to_session(&mut self.app, &outcome, new_query)?;
                self.app.set_session(&self.session.session_id);
                self.documents.clear();
                self.query = new_query.to_string();
                self.results_start = Some(0);
                self.search_info_line("refined", &outcome);
                self.screen = Screen::Results;
            }
            Err(err) => {
                self.renderer.error(&err);
                self.screen = Screen::Query;
            }
        }
        Ok(())
    }

    /// 検索・再検索の情報行（仕様 §2.5）。進捗なので標準エラー。
    fn search_info_line(&self, verb: &str, outcome: &search_uc::SearchOutcome) {
        self.renderer.info(&format!(
            "{verb}: {} results {} / {}",
            outcome.hits.len(),
            outcome
                .filtered
                .summary_line_for(outcome.hits.len(), outcome.truncated_by_limit),
            self.quota_text(Metric::Searches)
        ));
    }

    fn show_results(&mut self, out: &mut dyn Write) -> Result<(), AppError> {
        let len = self.session.results.len();
        // 明示した開始位置（直後の検索・`next` の新規結果）を優先し、
        // 無ければ末尾 `ui.pageSize` 件のウィンドウを再表示する。
        // 仕様 §2.1: 「取得済みの結果は再表示せず」。Issue #63: 従来は
        // `let _ = start;` で開始位置を捨てて R1 から全件を再表示していた。
        let start = self
            .results_start
            .take()
            .unwrap_or(len.saturating_sub(self.app.settings.ui.page_size))
            .min(len);
        writeln!(
            out,
            "Q: {}    engine: {}",
            self.query, self.session.last_engine
        )
        .map_err(io_error)?;
        for hit in &self.session.results[start..] {
            let snippet = hit.snippet.clone().unwrap_or_default();
            let title_limit = self.app.settings.search.title_chars;
            let snippet_limit = self.app.settings.search.snippet_chars;
            writeln!(
                out,
                "[{}] {}",
                hit.label(),
                crate::core::text::truncate_display(&hit.title, title_limit)
            )
            .map_err(io_error)?;
            let secrets = self.app.redaction_list();
            writeln!(out, "     {}", display_url(&hit.url, &secrets)).map_err(io_error)?;
            if !snippet.is_empty() {
                writeln!(
                    out,
                    "     {}",
                    crate::core::text::truncate_display(&snippet, snippet_limit)
                )
                .map_err(io_error)?;
            }
        }
        Ok(())
    }

    fn show_next(&mut self) -> Result<(), AppError> {
        let query = self.query.clone();
        let page = self.session.page.clone();
        let previous_len = self.session.results.len();
        match search_uc::next(&mut self.app, &query, &page) {
            Ok(outcome) => {
                // 取得中の警告は失わない（Issue #63: 従来は表示しなかった）。
                for w in &outcome.warnings {
                    self.renderer.warn(w);
                }
                let session = search_uc::apply_to_session(&mut self.app, &outcome, &query)?;
                self.session = session;
                // 追加された結果のみを表示（取得済みは再表示しない、§2.1）。
                self.results_start = Some(previous_len);
                self.renderer.info(&format!(
                    "added {} results (page {}){}; searches {}/{}",
                    outcome.hits.len(),
                    outcome.page.page,
                    if outcome.filtered.removed == 0 && outcome.truncated_by_limit == 0 {
                        String::new()
                    } else {
                        format!(
                            " {}",
                            outcome
                                .filtered
                                .summary_line_for(outcome.hits.len(), outcome.truncated_by_limit)
                        )
                    },
                    self.quota_used(Metric::Searches),
                    self.quota_limit(Metric::Searches)
                ));
                self.screen = Screen::Results;
            }
            Err(err) => {
                self.renderer.error(&err);
                self.screen = Screen::Results;
            }
        }
        Ok(())
    }

    fn fetch_selected(&mut self, selections: &[select::Selection]) -> Result<(), AppError> {
        let mut ids: Vec<u32> = Vec::new();
        for selection in selections {
            for r in &selection.refs {
                if let Ref::Id { prefix, id } = r
                    && *prefix == 'R'
                {
                    ids.push(*id);
                }
            }
        }
        if ids.is_empty() {
            self.renderer.err("select results (e.g. 1,3)");
            return Ok(());
        }
        self.documents.clear();
        for id in ids {
            let Some(hit) = self.session.find_result(id) else {
                self.renderer.err(&format!("R{id} is not in the list"));
                continue;
            };
            let url = crate::core::url::parse(&hit.url)?;
            match document::fetch(&mut self.app, &url) {
                Ok(fetched) => {
                    for w in &fetched.warnings {
                        self.renderer.warn(w);
                    }
                    self.renderer.info(&format!(
                        "fetched D{} {} chars / {}",
                        fetched.document.id,
                        fetched.document.chars,
                        self.quota_text(Metric::Fetches)
                    ));
                    self.reload_session()?;
                    self.documents.push(fetched.document);
                }
                Err(err) => self.renderer.error(&err),
            }
        }
        Ok(())
    }

    fn show_outline(&mut self, out: &mut dyn Write) -> Result<(), AppError> {
        let documents = self.documents.clone();
        for doc in &documents {
            match document::outline(&mut self.app, doc, self.depth) {
                Ok(view) => {
                    let secrets = self.app.redaction_list();
                    let url = display_url(&view.document.final_url, &secrets);
                    let text = self.renderer.outline_lines(
                        &view.document,
                        &url,
                        &view.headings,
                        view.depth,
                    );
                    write!(out, "{text}").map_err(io_error)?;
                    if view.whole_body {
                        writeln!(
                            out,
                            "  (no headings found; the whole body is available as S0)"
                        )
                        .map_err(io_error)?;
                    }
                }
                Err(err) => self.renderer.error(&err),
            }
        }
        Ok(())
    }

    fn read_sections(
        &mut self,
        out: &mut dyn Write,
        selections: &[select::Selection],
    ) -> Result<(), AppError> {
        // 文書ごとに節をまとめる（同一文書内は出現順、文書間は指定順）
        let mut by_doc: Vec<(u32, Vec<u32>)> = Vec::new();
        let single = if self.documents.len() == 1 {
            self.documents.first().map(|d| d.id)
        } else {
            None
        };
        for selection in selections {
            let document_id = selection.document.or(single);
            let Some(document_id) = document_id else {
                self.renderer.err("specify a document (e.g. D1:S3)");
                continue;
            };
            let mut sections = Vec::new();
            for r in &selection.refs {
                match r {
                    Ref::Id { prefix: 'S', id } => sections.push(*id),
                    Ref::Id { prefix: 'D', id } => {
                        // `D1` 単独は全文
                        let _ = id;
                        sections.push(0);
                    }
                    Ref::Index(n) => sections.push(*n),
                    _ => {}
                }
            }
            match by_doc.iter_mut().find(|(d, _)| *d == document_id) {
                Some((_, list)) => list.extend(sections),
                None => by_doc.push((document_id, sections)),
            }
        }

        let mut chosen: Vec<(DocumentRef, Vec<u32>)> = Vec::new();
        for (document_id, sections) in by_doc {
            let Some(doc) = self.session.find_document(document_id).cloned() else {
                self.renderer
                    .err(&format!("D{document_id} has not been fetched"));
                continue;
            };
            chosen.push((doc, sections));
        }
        if chosen.is_empty() {
            return Ok(());
        }

        let include_children = self.app.settings.context.include_children;
        let mut record: Vec<(u32, u32)> = Vec::new();
        for (doc, sections) in chosen {
            match document::read(&mut self.app, &doc, &sections, include_children) {
                Ok(outcome) => {
                    for body in &outcome.sections {
                        let header = document::section_header(&doc, body);
                        let truncated = if body.truncated {
                            Some((crate::core::text::chars(&body.text), body.chars))
                        } else {
                            None
                        };
                        let secrets = self.app.redaction_list();
                        let block = self.renderer.section_block(
                            &header,
                            &display_url(&doc.final_url, &secrets),
                            &body.text,
                            truncated,
                        );
                        write!(out, "{block}").map_err(io_error)?;
                        record.push((doc.id, body.heading_id));
                    }
                    self.renderer.info(&format!(
                        "(output {} chars / budget {} chars / {})",
                        outcome.total_chars,
                        outcome.budget,
                        self.quota_text(Metric::Chars)
                    ));
                }
                Err(err) => self.renderer.error(&err),
            }
        }
        if !record.is_empty() {
            let _ = document::record_selection(&mut self.app, &record);
        }
        Ok(())
    }

    fn show_history(&mut self, out: &mut dyn Write) -> Result<(), AppError> {
        let session_id = self.app.current_session_id();
        let session_filter = (!session_id.is_empty()).then_some(session_id.as_str());
        match history_uc::list(&self.app, Some(20), session_filter) {
            Ok(entries) => {
                if entries.is_empty() {
                    writeln!(out, "no history entries").map_err(io_error)?;
                    return Ok(());
                }
                for entry in entries {
                    writeln!(out, "{}", self.renderer.history_line(&entry)).map_err(io_error)?;
                }
            }
            Err(err) => self.renderer.error(&err),
        }
        Ok(())
    }

    /// ヘルプ（標準エラー、§4.1）。
    fn show_help(&mut self) -> Result<(), AppError> {
        self.renderer
            .err("commands: q=quit  n=next page  r=edit query  s=history  h=help");
        Ok(())
    }

    /// 不正入力を数え、3 回で `true`（強制的に戻す）。標準エラー（§4.1）。
    /// 正常入力の各処理で `self.invalid = 0` をリセットする（Issue #63:
    /// 従来はリセットされず累積 3 回で終了していた）。
    fn invalid(&mut self) -> Result<bool, AppError> {
        self.invalid += 1;
        self.renderer.err(&format!(
            "cannot parse the input (attempt {} of 3 before returning)",
            self.invalid
        ));
        if self.invalid >= 3 {
            self.invalid = 0;
            return Ok(true);
        }
        Ok(false)
    }

    fn reload_session(&mut self) -> Result<(), AppError> {
        let id = self.session.session_id.clone();
        if let Some(session) = self.app.sessions.load(&id)? {
            self.session = session;
        }
        Ok(())
    }

    fn quota_text(&self, metric: Metric) -> String {
        match self.app.guard() {
            Ok(guard) => guard.usage_line(metric),
            Err(_) => String::new(),
        }
    }

    /// セッション内の消費量（表示用）。
    fn quota_used(&self, metric: Metric) -> u64 {
        match self.app.guard() {
            Ok(guard) => guard.session_usage().get(metric),
            Err(_) => 0,
        }
    }

    /// セッション上限（`None` は無制限なので `0`）。
    fn quota_limit(&self, metric: Metric) -> u64 {
        match self.app.guard() {
            Ok(guard) => guard
                .metrics()
                .into_iter()
                .find(|m| m.name == format!("session.{}", metric.as_str()))
                .and_then(|m| m.limit)
                .unwrap_or(0),
            Err(_) => 0,
        }
    }

    /// 画面（テスト用）。
    pub fn screen(&self) -> Screen {
        self.screen
    }

    /// 現在の文書一覧（テスト用）。
    pub fn documents(&self) -> &[DocumentRef] {
        &self.documents
    }
}

/// メニュー・プロンプトなど結果データ以外のテキストを標準エラーへ出す
/// （仕様 cli-interface.md §4.1: リダイレクトしても結果データを汚さない）。
fn chrome_write(text: &str) -> Result<(), AppError> {
    eprint!("{text}");
    let mut stderr = std::io::stderr();
    stderr.flush().map_err(io_error)
}

fn read_line(input: &mut dyn BufRead) -> Result<Option<String>, AppError> {
    let mut line = String::new();
    match input.read_line(&mut line) {
        Ok(0) => Ok(None),
        Ok(_) => Ok(Some(line)),
        Err(e) => Err(AppError::with_detail(
            ErrorCode::E1001,
            format!("failed to read the input: {e}"),
        )),
    }
}

fn io_error(e: std::io::Error) -> AppError {
    AppError::with_detail(ErrorCode::E1001, format!("failed to write the output: {e}"))
}

/// 表示用 URL（秘匿パラメータを伏字化する）。
fn display_url(url: &str, secrets: &[String]) -> String {
    match url::Url::parse(url) {
        Ok(parsed) => crate::core::url::redact(&parsed, secrets),
        Err(_) => crate::core::secret::redact_display_text(url, secrets),
    }
}
