#!/usr/bin/env python3
"""M23 closeout evidence: execution-verified closeout of the 31 open issues.

Every case runs the REAL llmsearch binary (no mocks) against a 127.0.0.1
loopback stub server (server.py) and asserts on the observable output
(JSON events, text rendering, request log, state files).

Usage: closeout.py <binary>

Artifacts:
  evidence/<case>/<n>.{rc,stdout,stderr,requests}   raw per-run captures
  evidence/<case>/pty/...                                interactive PTY capture
  evidence/summary.json                                  per-issue results

Exit code 0 iff every assertion passes.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(BASE, "profiles")
REPO = os.path.abspath(os.path.join(BASE, "..", ".."))
OUT = os.path.join(BASE, "evidence")
BIN = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "target", "release", "llmsearch")
os.environ["TZ"] = "UTC"

CHECKS = []  # (case, issue, desc, ok)


def ck(case, issue, desc, ok):
    CHECKS.append((case, issue, desc, bool(ok)))
    return bool(ok)


# ----------------------------------------------------------------- helpers
def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server:
    def __init__(self):
        os.makedirs(OUT, exist_ok=True)
        self.port = free_port()
        self.log_path = os.path.join(OUT, "server.requests")
        open(self.log_path, "w").close()
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(BASE, "server.py"), str(self.port),
             self.log_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("stub server did not start")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def log_since(path, offset):
    if not os.path.exists(path):
        return len(b""), []
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read()
    return len(path) and os.path.getsize(path), [
        ln for ln in data.decode("utf-8", "replace").splitlines() if ln.strip()]


def make_state(name, settings=None, engines=None, profiles=None,
               filters=None, quotas=None, raw_settings=None):
    # default loopback resources (callers may override per case);
    # the merge RHS must be evaluated against the ORIGINAL parameters,
    # so each line is a single dict-comprehension merge.
    profiles = {**{"stub": os.path.join(PROFILES, "network-stub.json")},
                **(profiles or {})}
    filters = {**{"open": os.path.join(PROFILES, "filter-open.json")},
               **(filters or {})}
    quotas = {**{"default": os.path.join(PROFILES, "quota-default.json")},
              **(quotas or {})}
    st = os.path.join(OUT, "state", name)
    if os.path.exists(st):
        shutil.rmtree(st)
    for sub in ("sessions", "documents", "history", "engines", "network",
                "quotas", "filters", "cache", "config/network",
                "config/quotas", "config/filters"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    base = {
        "schemaVersion": 2,
        "search": {"engine": "stub", "limit": 7, "maxResults": 50},
        "network": "stub",
        "filters": "open",
        "quota": "default",
        "cache": {"enabled": True, "ttlHours": 24, "maxSizeMb": 512,
                  "searchResults": True},
        "ui": {"pageSize": 10, "color": "never"},
    }
    if settings:
        for k, v in settings.items():
            if isinstance(base.get(k), dict) and isinstance(v, dict):
                base[k].update(v)
            else:
                base[k] = v
    with open(os.path.join(st, "settings.json"), "w") as f:
        json.dump(raw_settings if raw_settings is not None else base, f, indent=2)
    for eid, defn in (engines or {}).items():
        with open(os.path.join(st, "engines", eid + ".json"), "w") as f:
            json.dump(defn, f, indent=1)
    for pid, src in (profiles or {}).items():
        for sub in ("network", "config/network"):
            shutil.copy(src, os.path.join(st, sub, pid + ".json"))
    for fid, src in (filters or {}).items():
        for sub in ("filters", "config/filters"):
            shutil.copy(src, os.path.join(st, sub, fid + ".json"))
    for qid, src in (quotas or {}).items():
        for sub in ("quotas", "config/quotas"):
            shutil.copy(src, os.path.join(st, sub, qid + ".json"))
    return st


def eng(url, eid="stub", network="stub", encoding=None, err_when=None,
        enabled=True, headers=None, query=None, method="GET", body=None,
        content_type=None, items_path="results", engine_id=None):
    d = {
        "schemaVersion": 1, "id": eid, "name": "M23 " + eid,
        "enabled": enabled, "tags": ["test"], "network": network,
        "request": {
            "method": method, "url": url,
            "query": query if query is not None else {"q": "{{query}}", "s": "{{offset}}"},
            "headers": {"Accept": "application/json"},
            "encoding": encoding or "utf-8",
        },
        "response": {
            "kind": "json", "items": {"path": items_path},
            "fields": {
                "title": {"path": "title"},
                "url": {"path": "href", "transform": ["absolutize"]},
                "snippet": {"path": "snippet"},
            },
        },
        "paging": {"style": "offset", "offsetParam": "s", "pageSize": 10,
                   "maxResults": 50, "offsetStep": 10},
        "limits": {"maxResults": 50, "maxPageSize": 10, "requiresApiKey": False},
    }
    if headers:
        d["request"]["headers"].update(headers)
    if err_when:
        d["errorWhen"] = err_when
    if body is not None:
        d["request"]["body"] = body
    if content_type:
        d["request"]["contentType"] = content_type
    return d


CASE_RUNS = {}


def run(case, st, args, srv, env=None, timeout=90):
    """Run the binary; capture rc/stdout/stderr + the server-log delta."""
    n = CASE_RUNS.setdefault(case, 0) + 1
    CASE_RUNS[case] = n
    d = os.path.join(OUT, case)
    os.makedirs(d, exist_ok=True)
    off = os.path.getsize(srv.log_path) if os.path.exists(srv.log_path) else 0
    cmd = [BIN, "--state-dir", st, "--engines-dir", os.path.join(st, "engines")] + args
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       env=full_env)
    elapsed = time.time() - t0
    _, reqs = log_since(srv.log_path, off)
    open(os.path.join(d, "%d.rc" % n), "w").write(str(p.returncode))
    open(os.path.join(d, "%d.stdout" % n), "w").write(p.stdout)
    open(os.path.join(d, "%d.stderr" % n), "w").write(p.stderr)
    open(os.path.join(d, "%d.requests" % n), "w").write("\n".join(reqs) + "\n")
    open(os.path.join(d, "%d.elapsed_s" % n), "w").write("%.3f" % elapsed)
    return p.returncode, p.stdout, p.stderr, reqs


def events(out):
    evs = []
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                evs.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return evs


def data_events(out):
    return [e for e in events(out) if e.get("event") != "warnings"]


def err_event(out):
    for e in events(out):
        if e.get("event") == "error":
            return e
    return None


def ev_of(out, kind):
    for e in events(out):
        if e.get("event") == kind:
            return e
    return None


def all_warnings(out):
    ws = []
    for e in events(out):
        if e.get("event") == "warnings":
            ws.extend(e.get("warnings", []))
        for w in e.get("warnings", []) or []:
            if isinstance(w, dict):
                ws.append(w)
    return ws


def warn_codes(out):
    return [w.get("code") for w in all_warnings(out)]


def reqs_to(reqs, suffix):
    return [r for r in reqs if r.endswith(suffix)]


def sessions_of(st):
    sd = os.path.join(st, "sessions")
    if not os.path.isdir(sd):
        return []
    return sorted(f for f in os.listdir(sd) if f.endswith(".json"))


# ================================================================= cases
def c01_json(srv):
    """#4 --json common fields; #5 every subcommand --json."""
    case = "c01_json"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "m23 json", "--json"], srv)
    evs = events(out)
    ck(case, 4, "search --json rc=0 and stdout is pure JSON Lines",
       rc == 0 and len(evs) > 0)
    at_rx = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    bad_common = [e for e in evs
                  if "v" not in e or "event" not in e
                  or not isinstance(e.get("session"), str)
                  or not at_rx.match(e.get("at", ""))]
    ck(case, 4, "every event has v/event/session(str)/at(YYYY-MM-DDTHH:MM:SSZ)",
       len(bad_common) == 0)
    se = [e for e in evs if e.get("event") == "search"]
    ck(case, 4, "search event carries warnings[] (JSON, not stderr-only)",
       bool(se) and isinstance(se[0].get("warnings"), list))
    last = evs[-1] if evs else {}
    ck(case, 4, "last event is done with command/summary",
       last.get("event") == "done" and last.get("command") == "search"
       and "summary" in last)

    # #5: the full subcommand sweep (same matrix as the M22 evidence sweep)
    sweep = [
        ("search", ["search", "m23 sweep", "--json"]),
        ("next", ["next", "--json"]),
        ("refine", ["refine", "m23 sweep two", "--json"]),
        ("outline", ["outline", "R1", "--json"]),
        ("read", ["read", "R1", "--section", "S1", "--json"]),
        ("engines-list", ["engines", "list", "--json"]),
        ("engines-show", ["engines", "show", "stub", "--json"]),
        ("engines-validate", ["engines", "validate", "--json"]),
        ("engines-test-dry", ["engines", "test", "stub", "--query", "x", "--dry-run", "--json"]),
        ("engines-test", ["engines", "test", "stub", "--query", "x", "--json"]),
        ("network-list", ["network", "list", "--json"]),
        ("network-show", ["network", "show", "stub", "--json"]),
        ("network-validate", ["network", "validate", "--json"]),
        ("filters-list", ["filters", "list", "--json"]),
        ("filters-show", ["filters", "show", "open", "--json"]),
        ("filters-validate", ["filters", "validate", "--json"]),
        ("config-show", ["config", "show", "--json"]),
        ("config-explain", ["config", "explain", "search.limit", "--json"]),
        ("config-path", ["config", "path", "--json"]),
        ("config-init", ["config", "init", "--json"]),
        ("config-validate", ["config", "validate", "--json"]),
        ("doctor", ["doctor", "--no-network", "--json"]),
        ("quota-show", ["quota", "show", "--json"]),
        ("quota-check", ["quota", "check", "--kind", "searches", "--amount", "1", "--json"]),
        ("quota-reset", ["quota", "reset", "--scope", "session", "--yes", "--json"]),
        ("history-list", ["history", "list", "--json"]),
        ("history-show", ["history", "show", "H1", "--json"]),
        ("history-grep", ["history", "grep", "sweep", "--json"]),
        ("history-export", ["history", "export", "--json"]),
        ("history-clear", ["history", "clear", "--yes", "--json"]),
    ]
    for name, args in sweep:
        rc, out, err, _ = run(case, st, args, srv)
        evs = events(out)
        ok = len(evs) > 0 and all(
            ln.strip().startswith("{") for ln in out.splitlines() if ln.strip())
        last = evs[-1] if evs else {}
        ok = ok and last.get("event") in ("done", "error")
        ck(case, 5, "%s --json emits structured events ending in done/error (rc=%d)" % (name, rc), ok)


def c02_refine(srv):
    """#7 refine uses previousQuery + search_uc::refine; #47 W4001 only on change."""
    case = "c02_refine"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "base", "--json"], srv)
    ck(case, 7, "setup search ok", rc == 0)

    rc, out, err, _ = run(case, st, ["refine", "base", "--json"], srv)
    evs = [e for e in events(out) if e.get("event") == "refine"]
    ck(case, 7, "refine --json emits a refine event", bool(evs))
    if evs:
        ck(case, 7, "refine event carries previousQuery == 'base'",
           evs[0].get("previousQuery") == "base")
    ck(case, 47, "same-query refine does NOT warn W4001",
       "W4001" not in warn_codes(out) and "W4001" not in err)

    rc, out, err, _ = run(case, st, ["refine", "base two", "--json"], srv)
    ck(case, 47, "changed-query refine warns W4001 exactly",
       "W4001" in warn_codes(out))
    evs = [e for e in events(out) if e.get("event") == "refine"]
    ck(case, 7, "second refine previousQuery tracks prior query",
       bool(evs) and evs[0].get("previousQuery") == "base")

    rc, out, err, _ = run(case, st, ["history", "list", "--json"], srv)
    he = ev_of(out, "history")
    ck(case, 7, "refine is recorded in history (type=refine)",
       he is not None and any(e.get("type") == "refine"
                              for e in he.get("entries", [])))

    rc, out, err, _ = run(case, st, ["search", "--help"], srv)
    ck(case, 7, "no off-spec --previous flag in search --help",
       "--previous" not in (out + err))


def c03_errors(srv):
    """#9 E5001 target/session resolution; #41 E1003 detail lists IDs;
    #23 always-English messages + hint + deprecated ui.locale -> W1002."""
    case = "c03_errors"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["read", "R1", "--json"], srv)
    e = err_event(out)
    ck(case, 9, "read R1 without session -> E5001 (spec code)",
       e is not None and e.get("code") == "E5001")
    ck(case, 9, "failed target resolution creates no session",
       len(sessions_of(st)) == 0)

    rc, out, err, _ = run(case, st, ["next", "--json"], srv)
    e = err_event(out)
    ck(case, 9, "next without session -> E5001 with a search hint",
       e is not None and e.get("code") == "E5001"
       and "search" in (e.get("hint") or ""))

    rc, out, err, _ = run(case, st, ["network", "show", "nope", "--json"], srv)
    e = err_event(out)
    ck(case, 41, "E1003 detail names the missing ID",
       e is not None and e.get("code") == "E1003"
       and "nope" in (e.get("details") or ""))
    ck(case, 41, "E1003 hint lists the available IDs and recovery",
       e is not None and "available:" in (e.get("hint") or "")
       and "stub" in (e.get("hint") or ""))
    msg = (e or {}).get("message", "")
    ck(case, 23, "error message is always English (no CJK)",
       bool(msg) and not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", msg))
    ck(case, 23, "error event uses the hint field",
       e is not None and bool(e.get("hint")))

    # deprecated ui.locale key -> W1002 (M10 fixed-English condition)
    st2 = make_state(case + "_loc",
                     settings={"ui": {"locale": "en"}},
                     engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st2, ["search", "loc", "--json"], srv)
    w1002 = [w for w in all_warnings(out) if w.get("code") == "W1002"]
    ck(case, 23, "deprecated ui.locale warns W1002 with the key path",
       bool(w1002) and "ui.locale" in (w1002[0].get("message") or ""))


def c04_redact(srv):
    """#12 secrets never reach display paths (error detail, raw def, result URL)."""
    case = "c04_redact"
    # a) engine URL with an api_key query param + connection failure
    st = make_state(case + "_a",
                    engines={"sec": eng("http://127.0.0.1:1/search?api_key=SECRETURL123",
                                        eid="sec")})
    rc, out, err, _ = run(case, st, ["search", "x", "--engine", "sec", "--json"], srv)
    ck(case, 12, "network-error detail redacts the engine URL api_key",
       rc != 0 and "SECRETURL123" not in (out + err))

    # b) result URL with a secret query param -> display redaction
    st = make_state(case + "_b",
                    engines={"stub": eng("http://127.0.0.1:%d/searchrobots" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "x"], srv)
    ck(case, 12, "displayed result URL redacts the token param (text)",
       rc == 0 and "SECRDIS123" not in (out + err))
    rc, out, err, _ = run(case, st, ["search", "x", "--json"], srv)
    ck(case, 12, "JSON results[].url redacts the token param",
       "SECRDIS123" not in out)

    # c) engines show / --raw never print the literal header secret
    st = make_state(case + "_c",
                    engines={"lit": eng("http://127.0.0.1:%d/search" % srv.port,
                                        eid="lit",
                                        headers={"X-Auth": "SECRETED123"})})
    rc, out, err, _ = run(case, st, ["engines", "show", "lit", "--json"], srv)
    ck(case, 12, "engines show --json hides the literal secret",
       "SECRETED123" not in out)
    rc, out, err, _ = run(case, st, ["engines", "show", "lit", "--raw", "--json"], srv)
    ck(case, 12, "engines show --raw hides the literal secret",
       "SECRETED123" not in out)


def c05_labels(srv):
    """#37 next/--page labels match session identifiers."""
    case = "c05_labels"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "rust"], srv)
    ck(case, 37, "first page labels R1..R7 (limit 7), no R8",
       rc == 0 and "[R1]" in out and "[R7]" in out and "[R8]" not in out)
    ck(case, 37, "header shows the displayed range 1-7", "1-7" in out)

    rc, out, err, _ = run(case, st, ["next"], srv)
    ck(case, 37, "next page labels start at R8 (8-14)",
       rc == 0 and "[R8]" in out and "8-14" in out)

    rc, out, err, _ = run(case, st, ["read", "R8", "--json"], srv)
    docs = [e for e in events(out) if e.get("event") == "document"]
    ck(case, 37, "read R8 resolves the on-screen R8 (doc 8, not doc 1)",
       bool(docs) and docs[0].get("url", "").endswith("/doc/8"))


def c06_limit_footer(srv):
    """#38 page position with --limit, per-host filtered visibility, arg
    validation; #42 footer reflects reality, history next entry + engine."""
    case = "c06_limit_footer"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "rust", "--limit", "3"], srv)
    ck(case, 38, "--limit 3 shows R1..R3 with an honest footer",
       rc == 0 and "[R3]" in out and "[R4]" not in out
       and "showing 3 of 10 results" in out
       and "7 beyond --limit" in out and "from R4 onward" in out)

    rc, out, err, _ = run(case, st, ["next"], srv)
    ck(case, 38, "next after --limit 3 continues at R4 (no skip to R11)",
       rc == 0 and "[R4]" in out and "4-10" in out and "[R11]" not in out)

    rc, out, err, _ = run(case, st, ["history", "list", "--json"], srv)
    he = ev_of(out, "history")
    entries = he.get("entries", []) if he else []
    ck(case, 42, "history records the next operation (type=next)",
       any(e.get("type") == "next" for e in entries))
    ck(case, 42, "history search entry carries the engine id (not null)",
       any(e.get("type") == "search" and e.get("engine") == "stub" for e in entries))

    st = make_state(case + "_perhost",
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)},
                    filters={"perhost1": os.path.join(PROFILES, "filter-perhost1.json")},
                    settings={"filters": "perhost1"})
    rc, out, err, _ = run(case, st, ["search", "rust"], srv)
    ck(case, 38, "per-host omissions are reported in the footer",
       rc == 0 and "9 omitted by maxPerHost" in out)
    rc, out, err, _ = run(case, st, ["search", "rust", "--json"], srv)
    se = [e for e in events(out) if e.get("event") == "search"]
    ck(case, 38, "JSON search event reports the filtered count",
       bool(se) and se[0].get("filtered", {}).get("truncatedByMaxPerHost") == 9)

    rc, out, err, _ = run(case, st, ["search", "rust", "--limit", "0", "--json"], srv)
    ck(case, 38, "--limit 0 is rejected with an error event",
       rc != 0 and err_event(out) is not None)
    rc, out, err, _ = run(case, st, ["search", "rust", "--page", "0", "--json"], srv)
    ck(case, 38, "--page 0 is rejected with an error event",
       rc != 0 and err_event(out) is not None)


def c07_session(srv):
    """#39 session handling (no phantom quota session, unknown --session,
    resume); #43 stable sessionKey + monotonic counters."""
    case = "c07_session"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["quota", "show", "--json"], srv)
    ck(case, 39, "quota show without a session creates no phantom session",
       rc == 0 and len(sessions_of(st)) == 0)

    rc, out, err, _ = run(case, st, ["search", "sess"], srv)
    ss = sessions_of(st)
    ck(case, 39, "search creates exactly one session", len(ss) == 1)
    s1 = os.path.splitext(ss[0])[0] if ss else ""
    rc, out, err, _ = run(case, st, ["quota", "show", "--json"], srv)
    evs = data_events(out)
    resumed = any(e.get("session") == s1 for e in evs)
    ck(case, 39, "quota show without --session resumes the last session",
       resumed)

    rc, out, err, _ = run(case, st, ["search", "x", "--session", "nope-xyz", "--json"], srv)
    e = err_event(out)
    ck(case, 39, "unknown --session -> E5001 and creates no state",
       e is not None and e.get("code") == "E5001" and len(sessions_of(st)) == 1)

    def counters():
        p = os.path.join(st, "counters.json")
        if not os.path.exists(p):
            return {}
        return json.load(open(p))

    def key(c):
        return c.get("sessionKey", c.get("session_key", ""))

    c0 = counters()
    ck(case, 43, "counters.json sessionKey == the search session",
       key(c0) == s1 and s1 != "")
    rc, out, err, _ = run(case, st, ["engines", "test", "stub", "--query", "t", "--json"], srv)
    c1 = counters()
    ck(case, 43, "engines test (live) does not swap the sessionKey",
       key(c1) == s1)
    s0 = (c0.get("session") or {}).get("searches", -1)
    s1c = (c1.get("session") or {}).get("searches", -1)
    ck(case, 43, "session.searches is monotonic across engines test",
       s1c >= s0 >= 1)


def c08_state_dir(srv):
    """#40 --state-dir reads <state.dir>/settings.json; doctor passes in a
    clean environment."""
    case = "c08_state_dir"
    st = make_state(case,
                    raw_settings={"schemaVersion": 2, "search": {"limit": 2}},
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["config", "path", "--json"], srv)
    ck(case, 40, "config path lists <state-dir>/settings.json",
       os.path.join(st, "settings.json") in out)
    rc, out, err, _ = run(case, st, ["config", "show", "--json"], srv)
    ce = ev_of(out, "config")
    vals = ce.get("values", []) if ce else []
    hit = [v for v in vals
           if v.get("key") == "search.limit" or v.get("path") == "search.limit"]
    ck(case, 40, "state-dir settings.json is applied (search.limit=2)",
       bool(hit) and str(hit[0].get("value")) == "2")

    rc, out, err, _ = run(case, st, ["doctor", "--no-network", "--json"], srv)
    evs = data_events(out)
    checks = evs[0].get("checks", []) if evs else []
    ck(case, 40, "doctor --no-network passes (rc=0, checks present)",
       rc == 0 and len(checks) > 0)
    ver = [c for c in checks if c.get("name") == "version"]
    ck(case, 40, "doctor version line prints rustc exactly once",
       bool(ver) and ver[0].get("text", "").count("rustc") == 1
       and "rustc rustc" not in out)


def c09_history_clear(srv):
    """#62 history clear --before deletes only older entries, reports the
    real count, appends exactly one delete record."""
    case = "c09_history_clear"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "hist a"], srv)
    time.sleep(1.2)
    rc, out, err, _ = run(case, st, ["search", "hist b"], srv)
    rc, out, err, _ = run(case, st, ["history", "list", "--json"], srv)
    he = ev_of(out, "history")
    entries = he.get("entries", []) if he else []
    newest_at = entries[0].get("at", "") if entries else ""
    ck(case, 62, "setup: two search entries in distinct seconds",
       rc == 0 and bool(newest_at))

    rc, out, err, _ = run(case, st,
                          ["history", "clear", "--before", newest_at, "--yes", "--json"],
                          srv)
    he = [e for e in events(out) if e.get("event") == "history"]
    ck(case, 62, "clear --before reports removed == 1 (real count)",
       rc == 0 and bool(he) and he[0].get("removed") == 1)

    rc, out, err, _ = run(case, st, ["history", "list", "--json"], srv)
    he = ev_of(out, "history")
    entries = he.get("entries", []) if he else []
    dels = [e for e in entries if e.get("type") == "delete"]
    kept = [e for e in entries if e.get("type") != "delete"]
    ck(case, 62, "exactly one delete record is appended", len(dels) == 1)
    ck(case, 62, "the newer entry survives, the older is gone",
       len(kept) == 1 and "hist b" in json.dumps(kept[0])
       and "hist a" not in json.dumps(kept))


def c10_quota_misc(srv):
    """#61 warn threshold + kind range + no phantom reset; #44 quota check
    amount, W1001 --color --json, help TARGET."""
    case = "c10_quota_misc"
    st = make_state(case,
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)},
                    quotas={"warn2": os.path.join(PROFILES, "quota-warn2.json")},
                    settings={"quota": "warn2"})
    # `search` without --session always starts a NEW session (session-state
    # spec); the threshold test must therefore pin the session explicitly.
    rc1, o1, e1, _ = run(case, st, ["search", "q1", "--json"], srv)
    s1 = os.path.splitext(sessions_of(st)[0])[0] if sessions_of(st) else ""
    ck(case, 61, "warn policy: 1/2 search -> no W5005",
       rc1 == 0 and "W5005" not in (o1 + e1))
    rc2, o2, e2, _ = run(case, st, ["search", "q2", "--session", s1, "--json"], srv)
    ck(case, 61, "warn policy: 2/2 search -> no W5005",
       rc2 == 0 and "W5005" not in (o2 + e2))
    rc3, o3, e3, _ = run(case, st, ["search", "q3", "--session", s1, "--json"], srv)
    ck(case, 61, "warn policy: 3rd search (2+1>2) -> W5005 but allowed",
       rc3 == 0 and "W5005" in (o3 + e3))

    rc, out, err, _ = run(case, st,
                          ["quota", "check", "--kind", "searches", "--amount", "50"],
                          srv)
    ck(case, 44, "quota check exceeded message shows the requested amount",
       "50" in (out + err))
    rc, out, err, _ = run(case, st,
                          ["quota", "check", "--kind", "bogus", "--json"], srv)
    ck(case, 61, "quota check rejects an unknown --kind",
       rc != 0 and err_event(out) is not None)

    rc, out, err, _ = run(case, st, ["search", "w", "--color", "--json"], srv)
    evs = events(out)
    w1001 = [w for e in evs if e.get("event") == "warnings"
             for w in e.get("warnings", []) if w.get("code") == "W1001"]
    ck(case, 44, "--color --json emits a standalone W1001 warnings event",
       bool(w1001))

    p = subprocess.run([BIN, "read", "--help"], capture_output=True, text=True,
                       timeout=30)
    ck(case, 44, "read --help explains the target",
       "target" in (p.stdout + p.stderr).lower())


def c11_cache(srv):
    """#55 cache.searchResults is wired; #60 document cache honours
    enabled/--no-cache."""
    case = "c11_cache"
    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, reqs = run(case, st, ["search", "cache q", "--json"], srv)
    ck(case, 55, "first search hits the stub once",
       rc == 0 and len(reqs_to(reqs, "/search?q=cache+q&s=0")) == 1)
    rc, out, err, reqs = run(case, st, ["search", "cache q", "--json"], srv)
    ck(case, 55, "identical second search is served from cache (0 requests)",
       rc == 0 and len(reqs_to(reqs, "/search?q=cache+q&s=0")) == 0)
    rc, out, err, _ = run(case, st, ["config", "show", "--json"], srv)
    ck(case, 55, "config show exposes cache.searchResults",
       "searchResults" in out)

    # document cache: the spec (document-fetching.md §5) only caches when
    # robots is respected, so use the robots-respecting profile here.
    st = make_state(case + "_doc",
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port,
                                         network="robots")},
                    profiles={"robots": os.path.join(PROFILES, "network-stub-robots.json")},
                    settings={"network": "robots"})
    run(case, st, ["search", "doc q"], srv)
    rc, out, err, reqs = run(case, st, ["read", "R1"], srv)
    ck(case, 60, "first document fetch hits the stub once",
       rc == 0 and len(reqs_to(reqs, "/doc/1")) == 1)
    rc, out, err, reqs = run(case, st, ["read", "R1"], srv)
    ck(case, 60, "second document fetch is served from cache (0 requests)",
       rc == 0 and len(reqs_to(reqs, "/doc/1")) == 0)
    rc, out, err, reqs = run(case, st, ["read", "R1", "--no-cache"], srv)
    # the read path consults the cache twice (document fetch + section load);
    # with --no-cache both must miss, i.e. at least one fresh request.
    ck(case, 60, "--no-cache bypasses the document cache (fresh request)",
       rc == 0 and len(reqs_to(reqs, "/doc/1")) >= 1)


def c12_document_pages(srv):
    """#60 ATX-in-fence not a heading; ~~~ fence intact; read --max-chars."""
    case = "c12_document_pages"
    st = make_state(case,
                    engines={"stub": eng("http://127.0.0.1:%d/searchsetext" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "setext"], srv)
    ck(case, 60, "setup search ok", rc == 0)
    rc, out, err, _ = run(case, st, ["outline", "R1", "--json"], srv)
    oe = ev_of(out, "outline")
    sections = oe.get("sections", []) if oe else []
    titles = [s.get("text", s.get("heading", "")) for s in sections]
    ck(case, 60, "outline contains the real H2", "Real Heading" in titles)
    ck(case, 60, "ATX inside a code fence is NOT a heading",
       not any("Code Not Heading" in t for t in titles))

    rc, out, err, _ = run(case, st, ["read", "R1", "--json"], srv)
    texts = json.dumps([e for e in events(out) if e.get("event") == "content"])
    ck(case, 60, "~~~ fence is kept intact (open + close)",
       texts.count("~~~") >= 2 and "inner fence" in texts)
    # #48: explicit untrusted boundary in the JSON document/content events
    doc_ev = ev_of(out, "document")
    cont_ev = ev_of(out, "content")
    ck(case, 48, "JSON document event carries untrusted=true",
       doc_ev is not None and doc_ev.get("untrusted") is True)
    ck(case, 48, "JSON content event carries untrusted=true",
       cont_ev is not None and cont_ev.get("untrusted") is True)

    # --max-chars range is 500..=100000 (context-assembly spec §4.1), so use
    # a long document and the minimum budget to force truncation.
    st = make_state(case + "_long",
                    engines={"stub": eng("http://127.0.0.1:%d/searchlong" % srv.port)})
    run(case, st, ["search", "long"], srv)
    rc, out, err, _ = run(case, st,
                          ["read", "R1", "--section", "S1", "--max-chars", "500", "--json"],
                          srv)
    cont = [e for e in events(out) if e.get("event") == "content"]
    ck(case, 60, "read --max-chars truncates (truncated=true)",
       bool(cont) and cont[0].get("truncated") is True)


def c13_network_doctor(srv):
    """#58 401/403 -> E4003, never retried, beats engine errorWhen;
    #56 doctor HEAD single probe, no retry, rustc once."""
    case = "c13_network_doctor"
    # retry enabled with the DEFAULT onStatus list (429/502/503/504):
    # 401/403 are NOT in the list and must not be retried (network.md §8.3).
    rd_profile = os.path.join(PROFILES, "network-retry-default.json")
    st = make_state(case + "_401",
                    engines={"e401": eng("http://127.0.0.1:%d/search401" % srv.port,
                                         eid="e401", network="retrydefault")},
                    profiles={"retrydefault": rd_profile},
                    settings={"network": "retrydefault"})
    rc, out, err, reqs = run(case, st, ["search", "x", "--engine", "e401", "--json"], srv)
    e = err_event(out)
    n401 = sum(1 for r in reqs if r.startswith("GET /search401"))
    ck(case, 58, "HTTP 401 -> E4003 (exit 4), no retry with a retry profile",
       e is not None and e.get("code") == "E4003" and rc == 4 and n401 == 1)

    st = make_state(case + "_403",
                    engines={"e403": eng("http://127.0.0.1:%d/search403" % srv.port,
                                         eid="e403", network="retrydefault")},
                    profiles={"retrydefault": rd_profile},
                    settings={"network": "retrydefault"})
    rc, out, err, reqs = run(case, st, ["search", "x", "--engine", "e403", "--json"], srv)
    e = err_event(out)
    n403 = sum(1 for r in reqs if r.startswith("GET /search403"))
    ck(case, 58, "HTTP 403 with retry profile -> E4003, exactly 1 request (no retry)",
       e is not None and e.get("code") == "E4003" and n403 == 1)

    st = make_state(case + "_ew",
                    engines={"ew": eng("http://127.0.0.1:%d/search401" % srv.port,
                                       eid="ew", err_when=[{"status": 401}])})
    rc, out, err, _ = run(case, st, ["search", "x", "--engine", "ew", "--json"], srv)
    e = err_event(out)
    ck(case, 58, "401 -> E4003 even when engine errorWhen maps 401 to no-results",
       e is not None and e.get("code") == "E4003")

    st = make_state(case + "_probe",
                    engines={"stub": eng("http://127.0.0.1:%d/doc/1" % srv.port)})
    rc, out, err, reqs = run(case, st, ["doctor", "--json"], srv)
    heads = [r for r in reqs if r.startswith("HEAD /doc/1")]
    ck(case, 56, "doctor reachability probe: HEAD, exactly 1 request, rc=0",
       rc == 0 and len(heads) == 1)

    st = make_state(case + "_flaky",
                    engines={"stub": eng("http://127.0.0.1:%d/flaky" % srv.port,
                                         network="retry403")},
                    profiles={"retry403": os.path.join(PROFILES, "network-retry403.json")},
                    settings={"network": "retry403"})
    rc, out, err, reqs = run(case, st, ["doctor", "--json"], srv)
    # M22 evidence (d3b): a 503 reachability failure is reported as a check
    # warning and doctor still exits 0; the point is the single HEAD probe.
    ck(case, 56, "doctor 503 probe: no retry even with a retry profile (1 request)",
       rc == 0 and len(reqs_to(reqs, "/flaky")) == 1)


def c14_engines(srv):
    """#57 encoding honoured, enabled=false honoured, body validated;
    #56 W4002 argument order."""
    case = "c14_engines"
    st = make_state(case + "_enc",
                    engines={"enc": eng("http://127.0.0.1:%d/searchenc" % srv.port,
                                        eid="enc", encoding="shift_jis",
                                        query={"q": "{{query}}"})})
    rc, out, err, _ = run(case, st, ["search", "日本語", "--engine", "enc", "--json"], srv)
    se = [e for e in events(out) if e.get("event") == "search"]
    titles = [h.get("title", "") for h in (se[0].get("results", []) if se else [])]
    ck(case, 57, "request.encoding=shift_jis: query bytes are shift_jis (roundtrip)",
       rc == 0 and titles == ["日本語"])

    st = make_state(case + "_dis",
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port),
                             "dis": eng("http://127.0.0.1:%d/search" % srv.port,
                                        eid="dis", enabled=False)})
    rc, out, err, _ = run(case, st, ["engines", "list", "--json"], srv)
    ee = ev_of(out, "engines")
    engs = ee.get("engines", []) if ee else []
    dis = [e for e in engs if e.get("id") == "dis"]
    ck(case, 57, "enabled=false is listed as disabled (not silently enabled)",
       len(dis) == 1 and dis[0].get("enabled") is False)
    rc, out, err, _ = run(case, st, ["search", "x", "--engine", "dis", "--json"], srv)
    ck(case, 57, "selecting a disabled engine errors (no search event)",
       rc != 0 and err_event(out) is not None
       and not any(e.get("event") == "search" for e in events(out)))

    st = make_state(case + "_body",
                    raw_settings={"schemaVersion": 2},
                    engines={"bad": eng("http://127.0.0.1:%d/form" % srv.port,
                                        eid="bad", method="POST",
                                        query={},
                                        body="q={{query}}&z={{unknownvar}}",
                                        content_type="application/x-www-form-urlencoded")})
    rc, out, err, _ = run(case, st, ["engines", "validate", "--json"], srv)
    ck(case, 57, "unknown template var in request.body fails engines validate",
       rc != 0 and "unknownvar" in (out + err))

    dup = os.path.join(OUT, case + "_dup")
    if os.path.exists(dup):
        shutil.rmtree(dup)
    os.makedirs(dup)
    defn = {
        "schemaVersion": 1, "id": "dup_id", "name": "Dup", "enabled": True,
        "request": {"method": "GET", "url": "http://127.0.0.1:1/x"},
        "response": {"kind": "json", "items": {"path": "results"},
                     "fields": {"title": {"path": "title"},
                                "url": {"path": "href", "transform": ["absolutize"]}}},
    }
    json.dump(defn, open(os.path.join(dup, "a.json"), "w"))
    json.dump(defn, open(os.path.join(dup, "b.json"), "w"))
    st = make_state(case + "_dup", raw_settings={"schemaVersion": 2}, engines={})
    rc, out, err, _ = run(case, st, ["--engines-dir", dup, "engines", "list", "--json"], srv)
    ws = [w for w in all_warnings(out) if w.get("code") == "W4002"]
    ck(case, 56, "duplicate engine id warns W4002", bool(ws))
    m = (ws[0].get("message") or "") if ws else ""
    ck(case, 56, "W4002 names the id first, then the path (no arg swap)",
       m.startswith("ignored the definition 'dup_id' in ")
       and "b.json" in m and m.endswith("because it is already loaded"))


def c15_config_agent(srv):
    """#59 embedded fallback + startup validation; #64 event types."""
    case = "c15_config_agent"
    st = make_state(case + "_empty", raw_settings={"schemaVersion": 2})
    rc, out, err, _ = run(case, st, ["network", "list", "--json"], srv)
    evs = data_events(out)
    ids = evs[0].get("ids", []) if evs else []
    ck(case, 59, "network list falls back to the embedded default profile",
       rc == 0 and "default" in ids)
    rc, out, err, _ = run(case, st, ["filters", "list", "--json"], srv)
    evs = data_events(out)
    ids = evs[0].get("ids", []) if evs else []
    ck(case, 59, "filters list falls back to the embedded default set",
       rc == 0 and "default" in ids)

    st = make_state(case + "_broken",
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    for sub in ("network", "config/network"):
        with open(os.path.join(st, sub, "stub.json"), "w") as f:
            f.write("not json")
    rc, out, err, _ = run(case, st, ["search", "x", "--json"], srv)
    e = err_event(out)
    ck(case, 59, "a corrupt network profile fails at startup with E1003",
       rc != 0 and e is not None and e.get("code") == "E1003")

    st = make_state(case + "_stub",
                    engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    rc, out, err, _ = run(case, st, ["config", "validate", "--json"], srv)
    evs = data_events(out)
    ck(case, 59, "config validate emits a diagnostics event",
       rc == 0 and evs and evs[0].get("event") == "diagnostics")

    rc, out, err, _ = run(case, st, ["search", "agent", "--json"], srv)
    rc, out, err, _ = run(case, st,
                          ["engines", "test", "stub", "--query", "x", "--json"], srv)
    evs = data_events(out)
    ck(case, 64, "engines test (live) emits a search event",
       bool(evs) and evs[0].get("event") == "search")
    rc, out, err, _ = run(case, st,
                          ["engines", "test", "stub", "--query", "x", "--dry-run", "--json"],
                          srv)
    evs = data_events(out)
    ck(case, 64, "engines test --dry-run emits a diagnostics event",
       bool(evs) and evs[0].get("event") == "diagnostics")
    rc, out, err, _ = run(case, st, ["config", "init", "--json"], srv)
    evs = data_events(out)
    ck(case, 64, "config init emits a config event",
       bool(evs) and evs[0].get("event") == "config")
    rc, out, err, _ = run(case, st, ["refine", "agent two", "--json"], srv)
    evs = data_events(out)
    ck(case, 64, "refine emits a refine event",
       bool(evs) and evs[0].get("event") == "refine")


def c16_secrets(srv):
    """#50 userinfo / redirect / robots / malformed-URL redaction;
    #51 header & body redaction + form template over-conversion."""
    case = "c16_secrets"

    _n = [0]

    def fresh(engine, profiles=None, settings=None, quotas=None, raw=None):
        _n[0] += 1
        name = "%s_s%d" % (case, _n[0])
        return make_state(name, engines=engine, profiles=profiles,
                          settings=settings, quotas=quotas,
                          raw_settings=raw)

    st = fresh({"stub": eng("http://127.0.0.1:%d/searchl" % srv.port)})
    run(case, st, ["search", "s"], srv)
    rc, out, err, _ = run(case, st, ["read", "R1", "--json"], srv)
    ck(case, 50, "redirect chain: embedded secret URL stays masked (W4006 path)",
       "user:pass" not in (out + err) and "SECRETTOK123" not in (out + err))

    st = fresh({"stub": eng("http://127.0.0.1:%d/searchbadurl" % srv.port)})
    rc, o_s, e_s, _ = run(case, st, ["search", "s", "--json"], srv)
    # unparseable result URLs (invalid port) are dropped at extraction with
    # W4001 — the userinfo must never reach the warning/error output.
    ck(case, 50, "malformed URL (bad port): userinfo never in search output",
       "user:pass" not in (o_s + e_s))
    rc, out, err, _ = run(case, st, ["read", "R1", "--json"], srv)
    ck(case, 50, "malformed URL: no R1 resolvable, no userinfo in error",
       rc != 0 and err_event(out) is not None and "user:pass" not in (out + err))

    st = fresh({"stub": eng("http://127.0.0.1:%d/searchrobots" % srv.port,
                            network="robots")},
               profiles={"robots": os.path.join(PROFILES, "network-stub-robots.json")},
               settings={"network": "robots"})
    run(case, st, ["search", "s"], srv)
    rc, out, err, _ = run(case, st, ["read", "R1", "--json"], srv)
    e = err_event(out)
    ck(case, 50, "robots denial (E2006) masks the secret path param",
       e is not None and e.get("code") == "E2006" and "SECRDIS123" not in (out + err))

    st = fresh({"stub": eng("http://127.0.0.1:%d/searchrd" % srv.port)})
    run(case, st, ["search", "s"], srv)
    rc, out, err, _ = run(case, st, ["read", "R1"], srv)
    ck(case, 50, "userinfo finalUrl does not leak into relative links / output",
       rc == 0 and "user:pass" not in (out + err))

    st = fresh({"stub": eng("http://127.0.0.1:%d/badjson" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "s", "--json"], srv)
    ck(case, 51, "extraction-failure preview (W4004/E4004) masks JSON body secrets",
       "SECRETK123" not in (out + err))

    st = fresh({"stub": eng("http://127.0.0.1:%d/r429" % srv.port)})
    rc, out, err, _ = run(case, st, ["search", "s", "--json"], srv)
    e = err_event(out)
    ck(case, 51, "429 -> E4003 and secret header params stay masked",
       e is not None and e.get("code") == "E4003" and "SECTOK456" not in (out + err))

    st = fresh({"ph": eng("http://127.0.0.1:%d/post" % srv.port, eid="ph",
                          method="POST", query={},
                          headers={"Authorization": "Bearer LITERALSECRET777"})},
               raw={"schemaVersion": 2})
    rc, out, err, _ = run(case, st, ["search", "s", "--engine", "ph", "--json"], srv)
    ck(case, 51, "server-echoed literal auth header never appears in output",
       "LITERALSECRET777" not in (out + err))
    rc, out, err, _ = run(case, st, ["engines", "show", "ph", "--raw", "--json"], srv)
    ck(case, 51, "engines show --raw masks the literal auth header value",
       "LITERALSECRET777" not in out)

    st = fresh({"fb": eng("http://127.0.0.1:%d/form" % srv.port, eid="fb",
                          method="POST", query={},
                          headers={"X-Env": {"value_env": "LLMSEARCH_M23_FORM_SECRET"}},
                          body="q={{query}}&api_key={{apiKey}}&normal=KEEP",
                          content_type="application/x-www-form-urlencoded")},
               raw={"schemaVersion": 2})
    rc, out, err, _ = run(case, st,
                          ["engines", "test", "fb", "--query", "hello",
                           "--dry-run", "--json"],
                          srv, env={"LLMSEARCH_M23_FORM_SECRET": "FORMSECRET999"})
    ck(case, 51, "form body: template expanded, not double-encoded",
       "q=hello" in out and "%7B%7B" not in out)
    ck(case, 51, "form body: non-secret fields intact, apiKey value masked",
       "normal=KEEP" in out and "FORMSECRET999" not in (out + err))


def c17_interactive(srv):
    """#63 interactive mode: chrome on stderr, final output on stdout."""
    case = "c17_interactive"
    import pty
    import fcntl
    import struct
    import select
    import termios

    st = make_state(case, engines={"stub": eng("http://127.0.0.1:%d/search" % srv.port)})
    m, s = pty.openpty()
    fcntl.ioctl(m, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    proc = subprocess.Popen(
        [BIN, "--state-dir", st, "--engines-dir", os.path.join(st, "engines")],
        stdin=s, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    os.close(s)
    out_b = err_b = b""
    deadline = time.time() + 30

    def pump(dur):
        nonlocal out_b, err_b
        end = time.time() + dur
        while time.time() < end:
            r, _, _ = select.select([proc.stdout, proc.stderr], [], [], 0.05)
            for f in r:
                try:
                    d = os.read(f.fileno(), 65536)
                except OSError:
                    d = b""
                if d:
                    if f is proc.stdout:
                        out_b += d
                    else:
                        err_b += d
            if proc.poll() is not None:
                return
        return

    def wait(rx, timeout=30.0):
        nonlocal out_b, err_b
        deadline = time.time() + timeout
        while time.time() < deadline:
            pump(0.05)
            o, e = out_b.decode(errors="replace"), err_b.decode(errors="replace")
            if rx.search(e):
                return "stderr"
            if rx.search(o):
                return "stdout"
        return None

    got = wait(re.compile(r"query: "))
    ck(case, 63, "query prompt goes to stderr (not stdout)", got == "stderr")
    banner = wait(re.compile(r"^session .*$", re.M), timeout=5)
    pump(1.0)
    o, e = out_b.decode(errors="replace"), err_b.decode(errors="replace")
    ck(case, 63, "session banner goes to stderr",
       re.search(r"^session .*$", e, re.M) is not None
       and re.search(r"^session .*$", o, re.M) is None)

    off_e = len(err_b)
    os.write(m, b"m23 pty\n")
    wait(re.compile(r"4\) Edit the query"), timeout=45)
    pump(1.5)
    o, e = out_b.decode(errors="replace"), err_b.decode(errors="replace")
    new_e = e[off_e:]
    ck(case, 63, "interactive search renders results on stdout",
       re.search(r"\[R1\]", o) is not None)
    ck(case, 63, "menu chrome (query edit menu) stays on stderr",
       "4) Edit the query" in new_e and "4) Edit the query" not in o)
    ck(case, 63, "no result labels leak to stderr",
       re.search(r"\[R\d+\]", e) is None)

    os.write(m, b"q\n")
    pump(5.0)
    rc = proc.wait(timeout=10)
    ck(case, 63, "q quits the interactive mode cleanly (rc=0)", rc == 0)
    try:
        os.close(m)
    except OSError:
        pass
    d = os.path.join(OUT, case, "pty")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "stdout.txt"), "w").write(o)
    open(os.path.join(d, "stderr.txt"), "w").write(e)


def c18_docs(srv):
    """#21/#53/#54/#64 spec-side + #56 spec note: doc-state audits
    (mechanical grep checks on the repository files)."""
    case = "c18_docs"

    def read(path):
        p = os.path.join(REPO, path)
        if not os.path.exists(p):
            return None
        return open(p, encoding="utf-8").read()

    readme = read("README.md") or ""
    ck(case, 21, "README quota text no longer says 600秒", "600秒" not in readme)
    ck(case, 53, "README states the embedded-asset fallback (no startup failure)",
       "埋め込まれ" in readme and "起動に失敗" not in readme)
    ck(case, 21, "GUIDE.md template residue removed",
       not os.path.exists(os.path.join(REPO, "GUIDE.md")))
    overview = read("docs/designs/overview.md") or ""
    ck(case, 54, "designs/overview.md: no phantom module core/view.rs",
       "core/view.rs" not in overview)
    cfg = read("docs/specifications/configuration.md") or ""
    ck(case, 21, "configuration.md: unimplemented --profile removed",
       "--profile" not in cfg)
    hist = read("docs/specifications/history.md") or ""
    ck(case, 21, "history.md spec: unimplemented --with-body removed",
       "--with-body" not in hist)
    err_spec = read("docs/specifications/errors.md") or ""
    ck(case, 23, "errors.md documents E2007 as unissued",
       "E2007" in err_spec and "発行しない" in err_spec)
    agent = read("docs/specifications/agent-integration.md") or ""
    ck(case, 64, "agent-integration.md event table covers refine + config init",
       re.search(r"^\| `refine` \|", agent, re.M) is not None
       and "config init" in agent)
    cli = read("docs/specifications/cli-interface.md") or ""
    ck(case, 60, "cli-interface.md documents read --extract-mode",
       "--extract-mode" in cli)
    asset = os.path.join(REPO, "assets", "quotas", "default.json")
    ok = False
    try:
        q = json.load(open(asset))
        ok = any(w.get("minutes") == 60 or w.get("seconds") == 3600
                 for w in q.get("window", []))
    except (OSError, ValueError):
        ok = False
    ck(case, 21, "bundled default quota window is 60 min (matches README)", ok)


# ------------------------------------------------------------------- main
CASES = [
    ("c01_json", (4, 5), c01_json),
    ("c02_refine", (7, 47), c02_refine),
    ("c03_errors", (9, 41, 23), c03_errors),
    ("c04_redact", (12,), c04_redact),
    ("c05_labels", (37,), c05_labels),
    ("c06_limit_footer", (38, 42), c06_limit_footer),
    ("c07_session", (39, 43), c07_session),
    ("c08_state_dir", (40,), c08_state_dir),
    ("c09_history_clear", (62,), c09_history_clear),
    ("c10_quota_misc", (44, 61), c10_quota_misc),
    ("c11_cache", (55, 60), c11_cache),
    ("c12_document_pages", (60, 48), c12_document_pages),
    ("c13_network_doctor", (58, 56), c13_network_doctor),
    ("c14_engines", (57, 56), c14_engines),
    ("c15_config_agent", (59, 64), c15_config_agent),
    ("c16_secrets", (50, 51), c16_secrets),
    ("c17_interactive", (63,), c17_interactive),
    ("c18_docs", (21, 53, 54, 64), c18_docs),
]

ISSUE_TITLES = {
    4: "--json event spec drift", 5: "--json subcommand coverage",
    7: "refine broken (previousQuery)", 9: "outline/read E5001",
    12: "secret display leakage", 21: "doc typos & template residue",
    23: "error catalog dead code", 37: "next label/session mismatch",
    38: "page position & filtered", 39: "session handling",
    40: "--state-dir settings.json", 41: "error detail/hint quality",
    42: "footer text & history next", 43: "sessionKey swap",
    44: "small display defects", 47: "same-query refine W4001",
    48: "JSON untrusted boundary", 50: "URL userinfo redaction",
    51: "header/body redaction", 53: "top-level doc divergence",
    54: "design doc divergence", 55: "cache.searchResults dead",
    56: "error/doctor divergence", 57: "engine def bugs",
    58: "401/403 mapping", 59: "config resolution gaps",
    60: "document/cache/convert bugs", 61: "quota bugs",
    62: "state dir & history clear", 63: "interactive streams",
    64: "agent event structure",
}


def main():
    if not os.path.exists(BIN):
        print("binary not found: %s" % BIN)
        sys.exit(2)
    srv = Server()
    failures = 0
    try:
        for name, issues, fn in CASES:
            t0 = time.time()
            try:
                fn(srv)
            except Exception as ex:  # noqa: BLE001 - record and continue
                import traceback
                traceback.print_exc()
                ck(name, issues[0], "case crashed: %r" % ex, False)
            dt = time.time() - t0
            passed = sum(1 for c in CHECKS if c[0] == name and c[3])
            total = sum(1 for c in CHECKS if c[0] == name)
            status = "PASS" if passed == total else "FAIL"
            print("%-20s %-8s %2d/%2d  (%.1fs)" % (name, status, passed, total, dt))
            if passed != total:
                failures += 1
    finally:
        srv.stop()

    summary = {
        "binary": os.path.abspath(BIN),
        "cases": {
            name: {
                "issues": list(issues),
                "checks": [{"issue": i, "desc": d, "ok": ok}
                            for (c, i, d, ok) in CHECKS if c == name],
            }
            for name, issues, _ in CASES
        },
        "total_checks": len(CHECKS),
        "failed_checks": sum(1 for c in CHECKS if not c[3]),
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)

    print("\nPer-issue closeout matrix:")
    for issue in sorted(ISSUE_TITLES):
        rel = [(c, d, ok) for (c, i, d, ok) in CHECKS if i == issue]
        if not rel:
            print("  #%d %-38s (doc audit only, see m23-validation.md)"
                  % (issue, ISSUE_TITLES[issue]))
            continue
        ok = all(o for (_, _, o) in rel)
        print("  #%d %-38s %s (%d checks: %s)" % (
            issue, ISSUE_TITLES[issue], "PASS" if ok else "FAIL",
            len(rel), ",".join(sorted({c for c, _, _ in rel}))))
    failed = [c for c in CHECKS if not c[3]]
    if failed:
        print("\nFAILED CHECKS:")
        for c, i, d, ok in failed:
            print("  [%s] #%d %s" % (c, i, d))
    print("\n%d checks, %d failed" % (len(CHECKS), len(failed)))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
