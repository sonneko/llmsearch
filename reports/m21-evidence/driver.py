#!/usr/bin/env python3
"""M21 BEFORE/AFTER evidence driver.

Usage: driver.py <BEFORE|AFTER> <binary>
Runs cases c1..c9 against the loopback stub server and writes raw
outputs + metrics under /tmp/m21/evidence/<MODE>/.
"""
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8631
REQLOG = os.path.join(BASE, "requests.log")
MODE = sys.argv[1]
BIN = sys.argv[2]
OUT = os.path.join(BASE, "evidence", MODE)
os.makedirs(OUT, exist_ok=True)


def reset_reqlog():
    open(REQLOG, "w").close()


def reqlog():
    if not os.path.exists(REQLOG):
        return []
    return [ln.rstrip("\n") for ln in open(REQLOG) if ln.strip()]


def run_case(name, args, state, env_extra=None, timeout=90):
    """Run the binary non-interactively; return (rc, stdout, stderr)."""
    env = dict(os.environ)
    env["TZ"] = "UTC"
    if env_extra:
        env.update(env_extra)
    cmd = [BIN] + args + ["--state-dir", state, "--engines-dir", os.path.join(BASE, "engines")]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        return -9, (e.stdout or b"").decode(errors="replace"), (e.stderr or b"").decode(errors="replace")


def save(name, label, rc, out, err):
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, f"{label}.stdout.txt"), "w").write(out)
    open(os.path.join(d, f"{label}.stderr.txt"), "w").write(err)
    open(os.path.join(d, f"{label}.rc"), "w").write(str(rc))


def st(name):
    return os.path.join(BASE, "st", name)


def search_json_events(out):
    """Parse JSON Lines from stdout into a list of event dicts."""
    events = []
    for ln in out.splitlines():
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                events.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return events


def w5005_count(*streams):
    return sum(s.count("W5005") for s in streams)


metrics = {}

# ---------------------------------------------------------------- c1: cache
name, state = "c1", st("c1")
reset_reqlog()
rc1a, o1a, e1a = run_case(name, ["search", "m21 cache test", "--json"], state)
rc1b, o1b, e1b = run_case(name, ["search", "m21 cache test", "--json"], state)
save(name, "run1", rc1a, o1a, e1a)
save(name, "run2", rc1b, o1b, e1b)
reqs = [l for l in reqlog() if l.endswith("/search?q=m21+cache+test&s=0")]
ev1 = [e for e in search_json_events(o1a) if e.get("event") == "search"]
titles = [h.get("title", "") for h in (ev1[0].get("results", []) if ev1 else [])]
snips = [h.get("snippet") or "" for h in (ev1[0].get("results", []) if ev1 else [])]
cache_dirs = []
doc_root = os.path.join(state, "documents")
if os.path.isdir(doc_root):
    cache_dirs = [d for d in os.listdir(doc_root)
                  if os.path.isfile(os.path.join(doc_root, d, "results.json"))]
metrics["c1"] = {
    "search_requests": len(reqs),
    "title_lens": [len(t) for t in titles][:3],
    "snippet_lens": [len(s) for s in snips][:3],
    "cached_entries": len(cache_dirs),
    "rc1": rc1a, "rc2": rc1b,
}

# ------------------------------------------------- c2: spurious W5005 below limit
# A session must exist first: `quota check` applies session.* limits only
# with an active session (quotas.md §4.1).
name, state = "c2", st("c2")
r0, o0, e0 = run_case(name, ["search", "m21 quota c2", "--json"], state)
save(name, "presearch", r0, o0, e0)
rca, oa, ea = run_case(name, ["quota", "check", "--kind", "searches", "--amount", "1"], state)
rcb, ob, eb = run_case(name, ["quota", "check", "--kind", "fetches", "--amount", "1"], state)
rcc, oc, ec = run_case(name, ["quota", "check", "--kind", "results", "--amount", "1"], state)
for label, rc, o, e in (("a", rca, oa, ea), ("b", rcb, ob, eb), ("c", rcc, oc, ec)):
    save(name, label, rc, o, e)
metrics["c2"] = {
    "w5005_checks": w5005_count(ea, eb, ec, oa, ob, oc),
    "rcs": [rca, rcb, rcc],
    "allowed_lines": sum(o.count("Allowed") for o in (oa, ob, oc)),
    "session_scope_in_output": "session.searches" in oa,
}

# ---------------------------------------------------- c3: warn thresholds
# warn2: session.searches=2. After the pre-search used=1.
# a: 1+1=2 <= 2 -> allowed, no warn. b: 1+2=3 in (2,4] -> warn.
# c: 1+4=5 > 4 (2x) -> E5005.
name, state = "c3", st("c3")
r0, o0, e0 = run_case(name, ["search", "m21 quota c3", "--json"], state)
save(name, "presearch", r0, o0, e0)
rca, oa, ea = run_case(name, ["quota", "check", "--kind", "searches", "--amount", "1"], state)
rcb, ob, eb = run_case(name, ["quota", "check", "--kind", "searches", "--amount", "2"], state)
rcc, oc, ec = run_case(name, ["quota", "check", "--kind", "searches", "--amount", "4"], state)
for label, rc, o, e in (("a", rca, oa, ea), ("b", rcb, ob, eb), ("c", rcc, oc, ec)):
    save(name, label, rc, o, e)
metrics["c3"] = {
    "a_rc": rca, "a_w5005": w5005_count(ea, oa),
    "b_rc": rcb, "b_w5005": w5005_count(eb, ob),
    "c_rc": rcc, "c_e5005": (ec + oc).count("E5005"),
}

# ------------------------------------------------- c3d: stop policy hard stop
# stop10: session.searches=10. After the pre-search used=1.
# d: 1+10=11 > 10 -> E5005 (hard stop at the limit).
name, state = "c3d", st("c3d")
r0, o0, e0 = run_case(name, ["search", "m21 quota c3d", "--json"], state)
save(name, "presearch", r0, o0, e0)
rc, o, e = run_case(name, ["quota", "check", "--kind", "searches", "--amount", "10"], state)
save(name, "d", rc, o, e)
metrics["c3d"] = {"rc": rc, "e5005": (o + e).count("E5005")}

# ---------------------------------------------- c4: quota check --kind read
name, state = "c4", st("c4")
rc, o, e = run_case(name, ["quota", "check", "--kind", "read", "--amount", "1000"], state)
save(name, "read", rc, o, e)
metrics["c4"] = {
    "rc": rc,
    "e1002": (o + e).count("E1002"),
    "allowed": "Allowed" in o,
    "chars_metric": "chars" in o,
}

# --------------------------------------- c5: reset audit session + show format
name, state = "c5", st("c5")
rcs, os_, es = run_case(name, ["search", "m21 quota test", "--json"], state)
save(name, "search", rcs, os_, es)
rcr, orr, err = run_case(name, ["quota", "reset", "--scope", "session", "--yes"], state)
save(name, "reset", rcr, orr, err)
hist_file = os.path.join(state, "history", "history.jsonl")
reset_entries = []
if os.path.isfile(hist_file):
    for ln in open(hist_file):
        try:
            h = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if "reset" in json.dumps(h).lower() and ("quota" in json.dumps(h).lower()):
            reset_entries.append(h)
rcsh, osh, esh = run_case(name, ["quota", "show"], state)
save(name, "show", rcsh, osh, esh)
sess_ids = [h.get("session", h.get("payload", {}).get("session")) for h in reset_entries]
metrics["c5"] = {
    "reset_rc": rcr,
    "reset_history_session": sess_ids,
    "reset_session_empty": any((s is None) or s == "" for s in sess_ids) or not sess_ids,
    "show_has_remaining_col": "(remaining" in osh,
    "show_rc": rcsh,
}

# -------------------------------------------------- c6: minIntervalMs override
name, state = "c6", st("c6")
reset_reqlog()
t0 = time.time()
rc, o, e = run_case(name, ["search", "m21 interval", "--json"], state, timeout=120)
save(name, "merge", rc, o, e)
reqs = [l.split()[0] for l in reqlog() if "/search" in l]
gaps = []
if len(reqs) >= 2:
    ts = [float(x) for x in reqs]
    gaps = [round(ts[i + 1] - ts[i], 3) for i in range(len(ts) - 1)]
metrics["c6"] = {
    "rc": rc,
    "requests": len(reqs),
    "min_gap_s": min(gaps) if gaps else None,
    "w2001": re.findall(r"waited (\d+) ms", e),
    "wall_s": round(time.time() - t0, 2),
}

# ------------------------------------------------- c7: extractMode
URL = "http://127.0.0.1:8631/docpage"


def extract_probe(case, args, state, label):
    rc, o, e = run_case(case, args, state, timeout=60)
    save(case, label, rc, o, e)
    evs = [x for x in search_json_events(o) if x.get("event") == "content"]
    text = "".join(x.get("text", "") for x in evs)
    return rc, o, e, text, evs


# c7a: --extract-mode whole (flag)
rca, oa, ea, ta, _ = extract_probe("c7a", ["read", URL, "--extract-mode", "whole", "--json"], st("c7a"), "flag-whole")
# c7a: --extract-mode density (flag)
rcb, ob, eb, tb, _ = extract_probe("c7a", ["read", URL, "--extract-mode", "density", "--json"], st("c7a"), "flag-density")
# c7a: invalid value
rcc, oc, ecc, tc, _ = extract_probe("c7a", ["read", URL, "--extract-mode", "bogus", "--json"], st("c7a"), "flag-bogus")
# c7c: settings key document.extractMode=whole, no flag
rce, oe, ee, te, _ = extract_probe("c7c", ["read", URL, "--json"], st("c7c"), "key-whole")
# c7d: settings key whole + flag density -> flag wins
rcf, of, ef, tf, _ = extract_probe("c7d", ["read", URL, "--extract-mode", "density", "--json"], st("c7d"), "flag-over-key")
metrics["c7"] = {
    "flag_whole_rc": rca, "flag_whole_nav": "NAVMARKER" in ta, "flag_whole_main": "MAINMARKER" in ta,
    "flag_density_rc": rcb, "flag_density_nav": "NAVMARKER" in tb, "flag_density_main": "MAINMARKER" in tb,
    "flag_bogus_rc": rcc, "flag_bogus_e1004": (oc + ecc).count("E1004"),
    "key_whole_rc": rce, "key_whole_nav": "NAVMARKER" in te,
    "flag_over_key_rc": rcf, "flag_over_key_nav": "NAVMARKER" in tf,
}

# ------------------------------------------------- c8: omittedChildren
name, state = "c8", st("c8")
rcs, os_, es = run_case(name, ["search", "m21 omit", "--json"], state)
save(name, "search", rcs, os_, es)
rcj, oj, ej = run_case(name, ["read", "R1", "--no-children", "--section", "S1", "--json"], state)
save(name, "read-json", rcj, oj, ej)
cont = [x for x in search_json_events(oj) if x.get("event") == "content"]
omitted = [c.get("omittedChildren", "ABSENT") for c in cont]
rct, ot, et = run_case(name, ["read", "R1", "--no-children", "--section", "S1"], state)
save(name, "read-text", rct, ot, et)
metrics["c8"] = {
    "content_events": len(cont),
    "omittedChildren": omitted[:4],
    "text_omitted_line": re.findall(r"\((\d+) child sections omitted\)", ot),
    "rc_json": rcj, "rc_text": rct,
}

json.dump(metrics, open(os.path.join(OUT, "metrics-cli.json"), "w"), indent=2)
print(json.dumps(metrics, indent=2))
print("CLI cases done")
