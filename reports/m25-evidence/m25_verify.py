#!/usr/bin/env python3
"""M25 verification: result-set caps (maxPerHost / maxResults) as a true
safety invariant (issue #73; D039).

Usage: python3 reports/m25-evidence/m25_verify.py <path-to-llmsearch-binary>

Loopback only (127.0.0.1, OS-assigned port). No external network. The stub
returns 10 results on literal hostname hosts (4x host-a, 3x host-b,
3x host-c); no connection to those hosts is made.

Cases
  c1_default         default set (caps 3/60 + rules): baseline unchanged
  c2_partial_named   named set with `results.deny` only (caps omitted):
                     deny applies AND the default caps are inherited
  c3_nosection_inline  inline set with no `results` section (content only):
                     caps still apply (synthesized results section)
  c4_explicit_tight  explicit `maxPerHost: 2` / `maxResults: 5` respected
  c5_explicit_loose  explicit `maxPerHost: 10` / `maxResults: 100` respected
                     (users may tune; the invariant is presence, not value)
  c6_nofilter_partial  `--no-filter` + partial set: deny bypassed, inherited
                     caps still apply, disabled=true
  c7_nofilter_nosection  `--no-filter` + content-only set: caps still apply

Exit code 0 iff every check passes.
Captures: evidence/<case>/<n>.{rc,stdout,stderr,requests}
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "evidence")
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
            [sys.executable, os.path.join(BASE, "m25_server.py"),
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
    print("%-24s %-52s %s %s"
          % (case, name, "PASS" if cond else "FAIL", detail[:120]))


RUNS = {}


def make_state(case, settings, named_filters=None):
    st = os.path.join(OUT, "state", case)
    shutil.rmtree(st, ignore_errors=True)
    for sub in ("engines", "filters", "config/filters"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    open(os.path.join(st, "engines", "stub.json"), "w").write(json.dumps({
        "schemaVersion": 1, "id": "stub", "name": "M25 stub", "enabled": True,
        "request": {
            "method": "GET",
            "url": "http://127.0.0.1:%d/search" % SRV.port,
            "query": {"q": "{{query}}"},
            "headers": {"Accept": "application/json"},
            "encoding": "utf-8",
        },
        "response": {
            "kind": "json",
            "items": {"path": "results"},
            "fields": {
                "title": {"path": "title"},
                "url": {"path": "href"},
                "snippet": {"path": "snippet"},
            },
        },
        "limits": {"maxResults": 100, "requiresApiKey": False},
    }, indent=1))
    base = {
        "schemaVersion": 2,
        "search": {"engine": "stub", "limit": 10, "maxResults": 100},
        "cache": {"enabled": False},
        "ui": {"pageSize": 10, "color": "never"},
    }
    base.update(settings)
    open(os.path.join(st, "settings.json"), "w").write(json.dumps(base, indent=1))
    for fid, body in (named_filters or {}).items():
        for sub in ("filters", "config/filters"):
            open(os.path.join(st, sub, "%s.json" % fid), "w").write(
                json.dumps(body, indent=1))
    return st


def events(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def run(case, st, args):
    n = RUNS.get(case, 0) + 1
    RUNS[case] = n
    d = os.path.join(OUT, case)
    os.makedirs(d, exist_ok=True)
    off = os.path.getsize(LOG_PATH) if LOG_PATH and os.path.exists(LOG_PATH) else 0
    cmd = [BIN, "--state-dir", st, "--engines-dir", os.path.join(st, "engines")] + args
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    with open(LOG_PATH, "rb") as f:
        f.seek(off)
        reqs = f.read().decode()
    for label, data in (("rc", str(p.returncode)), ("stdout", p.stdout),
                        ("stderr", p.stderr), ("requests", reqs)):
        open(os.path.join(d, "%d.%s" % (n, label)), "w").write(data)
    return p.returncode, p.stdout, p.stderr


def search_filtered(case, st, extra=()):
    rc, out, err = run(case, st, list(extra) + ["search", "m25probe", "--json"])
    evs = [e for e in events(out) if e.get("event") == "search"]
    f = evs[0].get("filtered") if evs else None
    return rc, f, err


def caps(rc, f, err, exp):
    """Assert rc + filtered fields. exp: dict of expected values (None = skip)."""
    ok = True
    detail = []
    if exp.get("rc") is not None:
        ok = ok and rc == exp["rc"]
        detail.append("rc=%s" % rc)
    if f is None:
        return ok, "no search event: " + err.strip()[-120:]
    for key in ("kept", "removed", "truncatedByMaxPerHost",
                "truncatedByMaxResults", "disabled"):
        if exp.get(key) is not None:
            ok = ok and f.get(key) == exp[key]
            detail.append("%s=%s" % (key, f.get(key)))
    return ok, " ".join(detail)


def c1_default():
    case = "c1_default"
    st = make_state(case, {})  # no filters key -> bundled default set
    rc, f, err = search_filtered(case, st)
    ok, d = caps(rc, f, err, {"rc": 0, "kept": 9, "removed": 1,
                              "truncatedByMaxPerHost": 1, "truncatedByMaxResults": 0})
    check(case, "default set baseline (caps 3/60): kept=9, truncPerHost=1", ok, d)


def c2_partial_named():
    case = "c2_partial_named"
    st = make_state(case, {"filters": "partial"}, named_filters={
        "partial": {
            "schemaVersion": 2, "id": "partial",
            "results": {"deny": [{"host": ["host-c.example"]}]},
        }
    })
    rc, f, err = search_filtered(case, st)
    ok, d = caps(rc, f, err, {"rc": 0, "kept": 6, "removed": 4,
                              "truncatedByMaxPerHost": 1, "truncatedByMaxResults": 0})
    check(case, "partial named set: deny(3) + inherited caps", ok, d)
    if f:
        ok2 = f.get("reasons", {}).get("results.deny[0]") == 3 and \
            f.get("reasons", {}).get("maxPerHost") == 1
        check(case, "reasons: deny=3, maxPerHost=1", ok2, json.dumps(f.get("reasons")))


def c3_nosection_inline():
    case = "c3_nosection_inline"
    st = make_state(case, {
        "filters": {
            "schemaVersion": 2, "id": "content-only",
            "content": {"stripPatterns": ["NOPE"],
                        "normalize": {"collapseBlankLines": True}},
        }
    })
    rc, f, err = search_filtered(case, st)
    ok, d = caps(rc, f, err, {"rc": 0, "kept": 9, "removed": 1,
                              "truncatedByMaxPerHost": 1, "truncatedByMaxResults": 0})
    check(case, "no results section: caps still apply (inherited)", ok, d)


def c4_explicit_tight():
    case = "c4_explicit_tight"
    st = make_state(case, {
        "filters": {
            "schemaVersion": 2, "id": "tight",
            "results": {"maxPerHost": 2, "maxResults": 5},
        }
    })
    rc, f, err = search_filtered(case, st)
    ok, d = caps(rc, f, err, {"rc": 0, "kept": 5, "removed": 4,
                              "truncatedByMaxPerHost": 4, "truncatedByMaxResults": 1})
    check(case, "explicit tight caps (2/5) respected", ok, d)


def c5_explicit_loose():
    case = "c5_explicit_loose"
    st = make_state(case, {
        "filters": {
            "schemaVersion": 2, "id": "loose",
            "results": {"maxPerHost": 10, "maxResults": 100},
        }
    })
    rc, f, err = search_filtered(case, st)
    ok, d = caps(rc, f, err, {"rc": 0, "kept": 10, "removed": 0,
                              "truncatedByMaxPerHost": 0, "truncatedByMaxResults": 0})
    check(case, "explicit loose caps (10/100) respected", ok, d)


def c6_nofilter_partial():
    case = "c6_nofilter_partial"
    st = make_state(case, {"filters": "partial"}, named_filters={
        "partial": {
            "schemaVersion": 2, "id": "partial",
            "results": {"deny": [{"host": ["host-c.example"]}]},
        }
    })
    rc, f, err = search_filtered(case, st, ("--no-filter",))
    ok, d = caps(rc, f, err, {"rc": 0, "disabled": True, "kept": 9, "removed": 1,
                              "truncatedByMaxPerHost": 1, "truncatedByMaxResults": 0})
    check(case, "--no-filter + partial set: deny bypassed, caps apply", ok, d)


def c7_nofilter_nosection():
    case = "c7_nofilter_nosection"
    st = make_state(case, {
        "filters": {
            "schemaVersion": 2, "id": "content-only",
            "content": {"stripPatterns": ["NOPE"]},
        }
    })
    rc, f, err = search_filtered(case, st, ("--no-filter",))
    ok, d = caps(rc, f, err, {"rc": 0, "disabled": True, "kept": 9, "removed": 1,
                              "truncatedByMaxPerHost": 1, "truncatedByMaxResults": 0})
    check(case, "--no-filter + no results section: caps apply", ok, d)


def main():
    global BIN, SRV, OUT
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    BIN = sys.argv[1]
    if not os.path.exists(BIN):
        print("binary not found: %s" % BIN)
        return 2
    shutil.rmtree(OUT, ignore_errors=True)
    SRV = Server()
    try:
        c1_default()
        c2_partial_named()
        c3_nosection_inline()
        c4_explicit_tight()
        c5_explicit_loose()
        c6_nofilter_partial()
        c7_nofilter_nosection()
    finally:
        SRV.stop()
    failed = [c for c in CHECKS if not c[2]]
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump({"binary": BIN, "port": SRV.port,
                   "checks": [{"case": c[0], "name": c[1], "pass": c[2],
                               "detail": c[3]} for c in CHECKS],
                   "failed": len(failed)}, f, indent=1)
    print("\n%d checks, %d failed" % (len(CHECKS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
