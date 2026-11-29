//! M22: 仕様・実装整合（Issue #56）の loopback 回帰。
//!
//! 実バイナリと `127.0.0.1` の素の TCP スタブだけで検証する（外部サイト不使用）:
//! - `doctor` の到達性が HEAD・1 回・再試行なし・3 秒タイムアウト（仕様 errors.md §5.3）
//! - `doctor` の版数行が `rustc rustc ...` と二重表示しない（build.rs）
//! - `W4002` のメッセージが定義 ID→パスの順（loader.rs）
use serde_json::{Value, json};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::process::{Command, Output};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tempfile::TempDir;

type ReqLog = Arc<Mutex<Vec<String>>>;

#[derive(Clone, Copy)]
enum ProbeBehavior {
    /// 即 200 を返す（HEAD 対応）。
    Ok200,
    /// 1 要求目のみ 503、以降 200。再試行すると 2 要求目が見える。
    Flaky503Once,
    /// `secs` 秒待ってから 200。3 秒タイムアウトを検証する。
    Slow(f64),
}

struct Probe {
    address: String,
    log: ReqLog,
}

impl Probe {
    fn spawn(behavior: ProbeBehavior) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap().to_string();
        listener.set_nonblocking(true).unwrap();
        let log: ReqLog = Arc::new(Mutex::new(Vec::new()));
        let spawned_log = log.clone();
        std::thread::spawn(move || {
            let mut flaky_used = false;
            loop {
                let mut stream = match listener.accept() {
                    Ok((stream, _)) => stream,
                    Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                        std::thread::sleep(Duration::from_millis(20));
                        continue;
                    }
                    Err(_) => break,
                };
                let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
                let mut request = Vec::new();
                let mut buf = [0; 2048];
                let line = loop {
                    match stream.read(&mut buf) {
                        Ok(0) => break None,
                        Ok(n) => {
                            request.extend_from_slice(&buf[..n]);
                            if request.windows(4).any(|w| w == b"\r\n\r\n") {
                                break Some(
                                    String::from_utf8_lossy(&request)
                                        .lines()
                                        .next()
                                        .unwrap_or_default()
                                        .to_string(),
                                );
                            }
                        }
                        Err(_) => break None,
                    }
                };
                let Some(line) = line else { continue };
                spawned_log.lock().unwrap().push(line);
                let (status, delay) = match behavior {
                    ProbeBehavior::Ok200 => ("200 OK", None),
                    ProbeBehavior::Flaky503Once => {
                        if flaky_used {
                            ("200 OK", None)
                        } else {
                            flaky_used = true;
                            ("503 Service Unavailable", None)
                        }
                    }
                    ProbeBehavior::Slow(secs) => ("200 OK", Some(secs)),
                };
                if let Some(secs) = delay {
                    std::thread::sleep(Duration::from_secs_f64(secs));
                }
                // クライアントがタイムアウトで切断している可能性に備えて無視する。
                let _ = write!(
                    stream,
                    "HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                );
            }
        });
        Self { address, log }
    }

    fn requests(&self) -> Vec<String> {
        self.log.lock().unwrap().clone()
    }
}

struct Fixture {
    temp: TempDir,
}

impl Fixture {
    fn new(address: &str) -> Self {
        let temp = tempfile::tempdir().unwrap();
        std::fs::write(
            temp.path().join("config.json"),
            r#"{"schemaVersion":2,"search":{"engine":"m22probe"}}"#,
        )
        .unwrap();
        // 再試行を有効化したプロファイルを使うことで、「プロファイルの再試行に従わず
        // 診断プロファイルが 1 回で止まる」ことを検証できるようにする。
        std::fs::create_dir(temp.path().join("network")).unwrap();
        let profile = json!({
            "schemaVersion": 2, "id": "m22",
            "timeoutConnectMs": 30000, "timeoutTotalMs": 30000,
            "maxBytes": 1048576, "maxRedirects": 5, "redirectPolicy": "follow",
            "userAgent": "llmsearch-m22-test", "headers": {},
            "compression": ["gzip"], "httpVersion": "auto",
            "minIntervalMs": 0, "maxConcurrency": 1,
            "retry": {"enabled": true, "maxAttempts": 3, "backoffMs": 50,
                       "backoffFactor": 2.0, "maxBackoffMs": 500, "jitterMs": 0,
                       "onStatus": [503], "onError": ["timeout", "connect"],
                       "respectRetryAfter": true},
            "tls": {"verify": true, "caFile": ""},
            "robots": {"respect": false, "ttlMinutes": 60, "userAgentToken": "llmsearch",
                        "onError": "allow", "maxBytes": 524288}
        });
        std::fs::write(temp.path().join("network/m22.json"), profile.to_string()).unwrap();
        std::fs::create_dir(temp.path().join("engines")).unwrap();
        let engine = json!({
            "schemaVersion": 1, "id": "m22probe", "name": "M22 probe", "network": "m22",
            "request": {"method": "GET", "url": format!("http://{address}/probe")},
            "response": {"kind": "html", "items": {"selector": "li"},
              "fields": {"title": {"selector": "a"},
                         "url": {"selector": "a", "attr": "href"}}},
            "limits": {"maxResults": 10, "maxPageSize": 10}
        });
        std::fs::write(
            temp.path().join("engines/m22probe.json"),
            engine.to_string(),
        )
        .unwrap();
        Self { temp }
    }

    fn run(&self, args: &[&str]) -> Output {
        let mut c = Command::new(env!("CARGO_BIN_EXE_llmsearch"));
        // 開発者・CI 環境の設定・プロキシから隔離する（m16 と同じ手法）。
        for (key, _) in std::env::vars() {
            if key.starts_with("LLMSEARCH_") || key.to_ascii_lowercase().ends_with("_proxy") {
                c.env_remove(key);
            }
        }
        c.env("NO_PROXY", "127.0.0.1,localhost");
        c.arg("--json")
            .arg("--config")
            .arg(self.temp.path().join("config.json"))
            .args(["--state-dir"])
            .arg(self.temp.path().join("state"))
            .args(["--engines-dir"])
            .arg(self.temp.path().join("engines"))
            .args(["--network", "m22"])
            .args(args)
            .output()
            .unwrap()
    }
}

fn diagnostics(output: &Output) -> Value {
    let values: Vec<Value> = String::from_utf8_lossy(&output.stdout)
        .lines()
        .filter_map(|line| serde_json::from_str(line).ok())
        .collect();
    let event = values
        .iter()
        .find(|v| v["event"] == "diagnostics")
        .unwrap_or_else(|| panic!("no diagnostics event: {values:?}"));
    event.clone()
}

fn check(diagnostics: &Value, name: &str) -> Value {
    diagnostics["checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == name)
        .cloned()
        .unwrap_or_else(|| panic!("no check '{name}': {}", diagnostics["checks"]))
}

#[test]
fn doctor_reachability_is_a_single_head_request() {
    let probe = Probe::spawn(ProbeBehavior::Ok200);
    let f = Fixture::new(&probe.address);
    let output = f.run(&["doctor"]);
    assert!(
        output.status.success(),
        "stderr={}",
        String::from_utf8_lossy(&output.stderr)
    );
    let reach = check(&diagnostics(&output), "network.reachability");
    assert_eq!(reach["status"], "ok", "{reach}");
    assert!(
        reach["text"].as_str().unwrap().ends_with("HTTP 200"),
        "{reach}"
    );
    let requests = probe.requests();
    assert_eq!(
        requests.len(),
        1,
        "the probe must send exactly one request: {requests:?}"
    );
    assert!(
        requests[0].starts_with("HEAD /probe"),
        "the probe must use HEAD: {requests:?}"
    );
}

#[test]
fn doctor_reachability_does_not_follow_profile_retries() {
    // プロファイルは再試行 3 回まで許可しているが、診断は 1 回で止めなければならない。
    let probe = Probe::spawn(ProbeBehavior::Flaky503Once);
    let f = Fixture::new(&probe.address);
    let output = f.run(&["doctor"]);
    let reach = check(&diagnostics(&output), "network.reachability");
    assert_eq!(reach["status"], "warn", "{reach}");
    assert!(
        reach["text"].as_str().unwrap().contains("E2003"),
        "a non-retried 503 must surface as E2003: {reach}"
    );
    let requests = probe.requests();
    assert_eq!(
        requests.len(),
        1,
        "the probe must not retry (profile allows 3): {requests:?}"
    );
}

#[test]
fn doctor_reachability_times_out_at_three_seconds() {
    let probe = Probe::spawn(ProbeBehavior::Slow(8.0));
    let f = Fixture::new(&probe.address);
    let started = Instant::now();
    let output = f.run(&["doctor"]);
    let elapsed = started.elapsed();
    let reach = check(&diagnostics(&output), "network.reachability");
    assert_eq!(reach["status"], "warn", "{reach}");
    assert!(
        reach["text"].as_str().unwrap().contains("E2002"),
        "the timed-out probe must surface as E2002: {reach}"
    );
    // 8 秒待てばプロファイルの 30 秒上限までかかる。3 秒固定なら 5 秒以内で終わる。
    assert!(
        elapsed < Duration::from_secs(6),
        "the probe must time out at 3 s, took {elapsed:?}"
    );
    assert!(
        elapsed >= Duration::from_millis(2500),
        "the probe must wait for the fixed 3 s timeout, took {elapsed:?}"
    );
}

#[test]
fn doctor_version_line_prints_rustc_once() {
    let f = Fixture::new("127.0.0.1:1");
    let output = f.run(&["doctor", "--no-network"]);
    assert!(
        output.status.success(),
        "stderr={}",
        String::from_utf8_lossy(&output.stderr)
    );
    let version = check(&diagnostics(&output), "version");
    let text = version["text"].as_str().unwrap();
    assert!(text.contains("rustc "), "{text:?}");
    assert!(
        !text.contains("rustc rustc"),
        "duplicated rustc prefix: {text:?}"
    );
    assert!(!text.contains("unavailable"), "{text:?}");
}

#[test]
fn w4002_message_names_the_definition_id_then_the_path() {
    let probe = Probe::spawn(ProbeBehavior::Ok200);
    let f = Fixture::new(&probe.address);
    let dup = f.temp.path().join("dup");
    std::fs::create_dir(&dup).unwrap();
    let def = |name: &str| {
        json!({
            "schemaVersion": 1, "id": "dupid", "name": name,
            "request": {"method": "GET", "url": "https://example.com/"},
            "response": {"kind": "html", "items": {"selector": "li"},
              "fields": {"title": {"selector": "a"},
                         "url": {"selector": "a", "attr": "href"}}}
        })
        .to_string()
    };
    std::fs::write(dup.join("a.json"), def("A")).unwrap();
    std::fs::write(dup.join("b.json"), def("B")).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_llmsearch"))
        .arg("--json")
        .arg("--config")
        .arg(f.temp.path().join("config.json"))
        .args(["--state-dir"])
        .arg(f.temp.path().join("state"))
        .args(["--engines-dir"])
        .arg(f.temp.path().join("engines"))
        .args(["--engines-dir"])
        .arg(f.temp.path().join("dup"))
        .args(["--network", "m22"])
        .args(["engines", "list"])
        .output()
        .unwrap();
    let values: Vec<Value> = String::from_utf8_lossy(&output.stdout)
        .lines()
        .filter_map(|line| serde_json::from_str(line).ok())
        .collect();
    let warning = values
        .iter()
        .find_map(|v| {
            v.get("warnings")?
                .as_array()?
                .iter()
                .find(|w| w["code"] == "W4002" && w["message"].as_str().unwrap().contains("dupid"))
        })
        .cloned()
        .unwrap_or_else(|| panic!("no W4002 for dupid: {values:?}"));
    let message = warning["message"].as_str().unwrap();
    assert!(
        message.starts_with("ignored the definition 'dupid' in "),
        "id must come first: {message}"
    );
    assert!(
        message.contains("b.json") && message.ends_with("because it is already loaded"),
        "path must come after the id: {message}"
    );
}
