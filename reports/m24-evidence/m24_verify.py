#!/usr/bin/env python3
"""M24 verification: M21 question-panel closeout + `--no-filter` caps ruling.

Usage: python3 reports/m24-evidence/m24_verify.py <path-to-llmsearch-binary>

Loopback only (127.0.0.1, OS-assigned port). No external network.

Cases
  c1_prefill   #63-3  interactive `4) Edit the query` prefills the current
                     query; empty Enter re-searches the prefilled query
                     (no W4001); history gets a `refine` entry with
                     previous == query
  c2_bang      #63-3  `!`-prefixed input is treated as the query on the query
                     screen (initial screen and edit screen); W4001 fires
                     only when the query actually changed
  c3_quota     #61-4  `quota show` text has no remaining column (spec
                     quotas.md §4.3 format); `--json` keeps `remaining`
  c4_omitted   #55-5  `read` emits `omittedChildren` in the JSON `content`
                     event and `(N child sections omitted)` in text
  c5_nofilter  D038   `--no-filter` bypasses deny rules but still applies
                     `maxPerHost` / `maxResults` (safety invariant)
  c6_help      D038   `--no-filter` help text says the caps still apply

Exit code 0 iff every check passes.
Captures: evidence/<case>/<n>.{rc,stdout,stderr,requests}
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse, parse_qs, unquote

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "evidence")
M23_PROFILES = os.path.join(os.path.dirname(BASE), "m23-evidence", "profiles")
LOG_PATH = None
BIN = None
SRV = None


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
        global LOG_PATH
        LOG_PATH = os.path.join(OUT, "server.requests")
        open(LOG_PATH, "w").close()
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(BASE, "m24_server.py"),
             str(self.port), LOG_PATH],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", self.port),
                                         timeout=0.2).close()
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


CHECKS = []


def check(case, name, cond, detail=""):
    CHECKS.append((case, name, bool(cond), detail))
    print("%-22s %-52s %s %s"
          % (case, name, "PASS" if cond else "FAIL", detail[:120]))


def make_state(name, filters_id="open"):
    st = os.path.join(OUT, "state", name)
    if os.path.exists(st):
        shutil.rmtree(st)
    for sub in ("sessions", "documents", "history", "engines", "network",
                "quotas", "filters", "cache", "config/network",
                "config/quotas", "config/filters"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    settings = {
        "schemaVersion": 2,
        "search": {"engine": "stub", "limit": 7, "maxResults": 50},
        "network": "stub",
        "filters": filters_id,
        "quota": "default",
        "cache": {"enabled": False, "ttlHours": 24, "maxSizeMb": 512,
                  "searchResults": True},
        "ui": {"pageSize": 10, "color": "never"},
    }
    with open(os.path.join(st, "settings.json"), "w") as f:
        json.dump(settings, f, indent=2)
    engine = {
        "schemaVersion": 1, "id": "stub", "name": "M24 stub", "enabled": True,
        "tags": ["test"], "network": "stub",
        "request": {"method": "GET",
                    "url": "http://127.0.0.1:%d/search" % SRV.port,
                    "query": {"q": "{{query}}", "s": "{{offset}}"},
                    "headers": {"Accept": "application/json"},
                    "encoding": "utf-8"},
        "response": {"kind": "json", "items": {"path": "results"},
                     "fields": {"title": {"path": "title"},
                                "url": {"path": "href",
                                        "transform": ["absolutize"]},
                                "snippet": {"path": "snippet"}}},
        "paging": {"style": "offset", "offsetParam": "s", "pageSize": 10,
                   "maxResults": 50, "offsetStep": 10},
        "limits": {"maxResults": 50, "maxPageSize": 10,
                   "requiresApiKey": False},
    }
    with open(os.path.join(st, "engines", "stub.json"), "w") as f:
        json.dump(engine, f, indent=1)
    for fid in ("open", "cap2"):
        src = os.path.join(BASE, "filters-%s.json" % fid)
        for sub in ("filters", "config/filters"):
            shutil.copy(src, os.path.join(st, sub, fid + ".json"))
    for sub in ("network", "config/network"):
        shutil.copy(os.path.join(M23_PROFILES, "network-stub.json"),
                    os.path.join(st, sub, "stub.json"))
    for sub in ("quotas", "config/quotas"):
        shutil.copy(os.path.join(M23_PROFILES, "quota-default.json"),
                    os.path.join(st, sub, "default.json"))
    return st


CASE_RUNS = {}


def run_pty(case, st, steps, timeout=90):
    """Drive interactive mode over a PTY.

    steps: list of (write_bytes_or_None, wait_regex_or_None).
    A step waits for the regex in the combined output, then writes the
    bytes (None = no write). Returns (rc, stdout, stderr, reqs).
    """
    import fcntl
    import pty as pty_mod
    import select
    import struct
    import termios

    n = CASE_RUNS.get(case, 0) + 1
    CASE_RUNS[case] = n
    d = os.path.join(OUT, case)
    os.makedirs(d, exist_ok=True)
    off = os.path.getsize(LOG_PATH) if os.path.exists(LOG_PATH) else 0
    m, s = pty_mod.openpty()
    fcntl.ioctl(m, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    proc = subprocess.Popen(
        [BIN, "--state-dir", st, "--engines-dir",
         os.path.join(st, "engines")],
        stdin=s, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    os.close(s)
    out_b = err_b = b""
    buf = {"out": out_b, "err": err_b}

    def pump(dur):
        end = time.time() + dur
        while time.time() < end:
            r, _, _ = select.select([proc.stdout, proc.stderr], [], [], 0.05)
            for f in r:
                try:
                    data = os.read(f.fileno(), 65536)
                except OSError:
                    data = b""
                if data:
                    if f is proc.stdout:
                        buf["out"] += data
                    else:
                        buf["err"] += data
            if proc.poll() is not None:
                return

    def wait(rx, t=45.0):
        """Wait until rx (substring) appears in the combined output."""
        end = time.time() + t
        while time.time() < end:
            pump(0.05)
            if rx in (buf["out"] + buf["err"]).decode(errors="replace"):
                return True
        return False

    def wait_exit(t=30.0):
        end = time.time() + t
        while time.time() < end:
            pump(0.1)
            if proc.poll() is not None:
                return True
        return False

    for write, rx in steps:
        if write is not None:
            os.write(m, write)
            pump(0.2)
        if rx is not None:
            if not wait(rx):
                break  # expected output never appeared
        elif write is None:
            if not wait_exit():
                break
    pump(1.0)
    try:
        rc = proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        rc = -1
    buf["out"] += proc.stdout.read()
    buf["err"] += proc.stderr.read()
    try:
        os.close(m)
    except OSError:
        pass
    with open(LOG_PATH, "rb") as f:
        f.seek(off)
        reqs = f.read().decode().splitlines()
    for label, data in (("rc", str(rc)), ("stdout", buf["out"].decode(errors="replace")),
                        ("stderr", buf["err"].decode(errors="replace")),
                        ("requests", "\n".join(reqs) + "\n")):
        open(os.path.join(d, "%d.%s" % (n, label)), "w").write(data)
    return rc, buf["out"].decode(errors="replace"), buf["err"].decode(errors="replace"), reqs


def run(case, st, args, stdin=None, timeout=90):
    n = CASE_RUNS.get(case, 0) + 1
    CASE_RUNS[case] = n
    d = os.path.join(OUT, case)
    os.makedirs(d, exist_ok=True)
    off = os.path.getsize(LOG_PATH) if os.path.exists(LOG_PATH) else 0
    cmd = [BIN, "--state-dir", st, "--engines-dir",
           os.path.join(st, "engines")] + args
    p = subprocess.run(cmd, input=stdin, capture_output=True, text=True,
                       timeout=timeout)
    with open(LOG_PATH, "rb") as f:
        f.seek(off)
        reqs = f.read().decode().splitlines()
    for label, data in (("rc", str(p.returncode)), ("stdout", p.stdout),
                        ("stderr", p.stderr),
                        ("requests", "\n".join(reqs) + "\n")):
        open(os.path.join(d, "%d.%s" % (n, label)), "w").write(data)
    return p.returncode, p.stdout, p.stderr, reqs


def events(out):
    evs = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evs.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return evs


def search_session(out):
    """Session id from the event envelope (top-level `session`)."""
    for ev in events(out):
        if ev.get("session"):
            return ev["session"]
    return ""


def queries(reqs):
    """Queries actually sent to the stub, decoded, in order."""
    out = []
    for l in reqs:
        if not l.startswith("SEARCH "):
            continue
        path = l.split(" ", 1)[1]
        q = parse_qs(urlparse(path).query).get("q", [""])[0]
        out.append(unquote(q))
    return out


def main():
    global BIN, SRV
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    BIN = sys.argv[1]
    if not os.path.exists(BIN):
        print("binary not found: %s" % BIN)
        return 2
    SRV = Server()
    try:
        c1_prefill()
        c2_bang()
        c3_quota()
        c4_omitted()
        c5_nofilter()
        c6_help()
    finally:
        SRV.stop()
    failed = [c for c in CHECKS if not c[2]]
    summary = {"total": len(CHECKS), "failed": len(failed),
               "checks": [{"case": c, "name": n, "pass": ok, "detail": d}
                          for c, n, ok, d in CHECKS]}
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print("\n%d checks, %d failed" % (len(CHECKS), len(failed)))
    return 1 if failed else 0


def c1_prefill():
    case = "c1_prefill"
    st = make_state(case)
    rc, out, err, reqs = run_pty(case, st, [
        (None, "query: "),                       # initial prompt (stderr)
        (b"alpha query\n", "4) Edit the query"), # search -> results menu
        (b"4\n", "query: alpha query"),          # edit -> prefilled prompt
        (b"\n", "refined:"),                     # empty Enter: same query
        (b"1\n", None),                          # quit from results menu
    ])
    check(case, "rc=0", rc == 0, "rc=%s" % rc)
    check(case, "prefill prompt 'query: alpha query'",
          "query: alpha query" in err)
    check(case, "no W4001 on identical re-search", "W4001" not in err,
          err.strip()[-200:] if "W4001" in err else "")
    check(case, "'refined:' info line", "refined:" in err)
    q = queries(reqs)
    check(case, "exactly 2 searches, same query",
          q.count("alpha query") == 2, repr(q))
    rc2, out2, err2, _ = run(case, st, ["history", "list", "--json"])
    evs = [e for e in events(out2) if e.get("event") == "history"]
    refines = [e2 for e in evs
               for e2 in e.get("entries", []) if e2.get("type") == "refine"]
    ok = (rc2 == 0 and len(refines) == 1
          and refines[0]["payload"].get("query") == "alpha query"
          and refines[0]["payload"].get("previous") == "alpha query")
    check(case, "history: 1 refine entry, previous == query", ok,
          json.dumps(refines) if refines else "none")


def c2_bang():
    case = "c2_bang"
    st = make_state(case)
    # (a) initial query screen: "!..." must be the query, not help
    rc, out, err, reqs = run_pty(case + ".a", st, [
        (None, "query: "),
        (b"!bang test\n", "4) Edit the query"),
        (b"1\n", None),
    ])
    check(case + ".a", "rc=0", rc == 0, "rc=%s" % rc)
    check(case + ".a", "'!bang test' searched",
          queries(reqs).count("!bang test") == 1, repr(queries(reqs)))
    check(case + ".a", "no help dump on stderr",
          "Usage:" not in err and "Available commands" not in err)
    # (b) edit screen: prefill shown, "!beta" searched, W4001 (changed)
    rc, out, err, reqs = run_pty(case + ".b", st, [
        (None, "query: "),
        (b"alpha query\n", "4) Edit the query"),
        (b"4\n", "query: alpha query"),
        (b"!beta\n", "refined:"),
        (b"1\n", None),
    ])
    check(case + ".b", "rc=0", rc == 0, "rc=%s" % rc)
    check(case + ".b", "prefill prompt again", "query: alpha query" in err)
    check(case + ".b", "'!beta' searched",
          "!beta" in queries(reqs), repr(queries(reqs)))
    check(case + ".b", "W4001 names old and new query",
          "W4001" in err and "alpha query" in err and "!beta" in err)


def c3_quota():
    case = "c3_quota"
    st = make_state(case)
    rc, out, err, _ = run(case, st, ["search", "alpha"])
    check(case, "setup search rc=0", rc == 0, "rc=%s" % rc)
    rc, out, err, _ = run(case, st, ["quota", "show"])
    check(case, "quota show rc=0", rc == 0, "rc=%s" % rc)
    lines = [l for l in out.splitlines() if l.strip()]
    check(case, "text has no 'remaining'",
          all("remaining" not in l.lower() for l in lines),
          json.dumps(lines))
    pat = re.compile(r"^\S+\s+\d+ / \d+")
    check(case, "text rows match 'name  used / limit'",
          len(lines) > 0 and all(pat.match(l) for l in lines),
          json.dumps(lines))
    rc, out, err, _ = run(case, st, ["quota", "show", "--json"])
    evs = [e for e in events(out) if e.get("event") == "quota"]
    metrics = evs[0].get("metrics", []) if evs else []
    check(case, "--json quota event has metrics", len(metrics) > 0)
    check(case, "--json every metric keeps 'remaining'",
          len(metrics) > 0 and all("remaining" in m for m in metrics),
          json.dumps(metrics[:2]))


def c4_omitted():
    case = "c4_omitted"
    st = make_state(case)
    rc, out, err, _ = run(case, st, ["search", "alpha", "--json"])
    sid = search_session(out)
    check(case, "setup search + session", rc == 0 and sid != "",
          "sid=%s" % sid)
    # default: children included
    rc, out, err, _ = run(case, st, ["read", "R1", "--section", "S1", "--session", sid])
    check(case, "read R1 rc=0", rc == 0, "rc=%s" % rc)
    check(case, "default includes child body", "child one body" in out)
    # --no-children: text line, no child body
    rc, out, err, _ = run(case, st, ["read", "R1", "--section", "S1", "--session", sid,
                                     "--no-children"])
    check(case, "read --no-children rc=0", rc == 0, "rc=%s" % rc)
    check(case, "text '(2 child sections omitted)'",
          "(2 child sections omitted)" in out, out[-300:])
    check(case, "child body excluded", "child one body" not in out)
    # JSON: omittedChildren counts
    rc, out, err, _ = run(case, st, ["read", "R1", "--section", "S1", "--session", sid,
                                     "--no-children", "--json"])
    content = [e for e in events(out) if e.get("event") == "content"]
    check(case, "JSON content omittedChildren=2 (--no-children)",
          len(content) > 0 and content[0].get("omittedChildren") == 2,
          json.dumps(content[0]) if content else "none")
    rc, out, err, _ = run(case, st, ["read", "R1", "--section", "S1", "--session", sid, "--json"])
    content = [e for e in events(out) if e.get("event") == "content"]
    check(case, "JSON content omittedChildren=0 (default)",
          len(content) > 0 and content[0].get("omittedChildren") == 0)


def c5_nofilter():
    case = "c5_nofilter"
    st = make_state(case, filters_id="cap2")
    # with filter set active (deny host-c + caps)
    rc, out, err, _ = run(case, st, ["search", "cap", "--json"])
    evs = [e for e in events(out) if e.get("event") == "search"]
    f1 = evs[0].get("filtered", {}) if evs else {}
    check(case + ".on", "filter on: rc=0", rc == 0, "rc=%s" % rc)
    # 10 unique results (4x 127.0.0.1, 3x host-b, 3x host-c)
    # deny host-c -> 7; maxPerHost=2 -> kept 4, truncated 3;
    # maxResults=3 -> kept 3, truncatedByMaxResults 1
    check(case + ".on", "kept=3, removed=6 (deny 3 + maxPerHost 3)",
          f1.get("kept") == 3 and f1.get("removed") == 6
          and f1.get("truncatedByMaxPerHost") == 3
          and f1.get("truncatedByMaxResults") == 1, json.dumps(f1))
    # --no-filter: deny bypassed, caps still apply
    rc, out, err, _ = run(case, st, ["search", "cap", "--json",
                                     "--no-filter"])
    evs = [e for e in events(out) if e.get("event") == "search"]
    f2 = evs[0].get("filtered", {}) if evs else {}
    check(case + ".off", "rc=0", rc == 0, "rc=%s" % rc)
    check(case + ".off", "filtered.disabled=true",
          f2.get("disabled") is True, json.dumps(f2))
    # --no-filter: deny bypassed (10 results), maxPerHost=2 -> truncated 4,
    # maxResults=3 -> kept 3, truncatedByMaxResults 3
    check(case + ".off", "truncatedByMaxPerHost=4 (caps STILL apply)",
          f2.get("truncatedByMaxPerHost") == 4, json.dumps(f2))
    check(case + ".off", "kept=3 via maxResults=3 (cap STILL applies)",
          f2.get("kept") == 3 and f2.get("truncatedByMaxResults") == 3,
          json.dumps(f2))
    check(case + ".off", "deny rule bypassed: removed=4, no host-c reason",
          f2.get("removed") == 4
          and "host-c" not in json.dumps(f2.get("reasons", {})),
          json.dumps(f2))
    # text footer
    rc, out, err, _ = run(case, st, ["search", "cap", "--no-filter"])
    line = [l for l in out.splitlines() if "filters:" in l]
    check(case + ".off", "footer line present", bool(line),
          json.dumps(line))
    check(case + ".off", "footer shows 'disabled' + 'showing 3 of 10'",
          bool(line) and "disabled" in line[0]
          and "showing 3 of 10" in line[0], json.dumps(line))


def c6_help():
    case = "c6_help"
    rc, out, err, _ = run(case, make_state("c6"), ["--help"])
    check(case, "--help rc=0", rc == 0, "rc=%s" % rc)
    line = [l.strip() for l in out.splitlines() if "no-filter" in l]
    check(case, "--no-filter help mentions caps",
          bool(line) and ("maxPerHost" in line[0] or "caps" in line[0]),
          json.dumps(line))


if __name__ == "__main__":
    sys.exit(main())
