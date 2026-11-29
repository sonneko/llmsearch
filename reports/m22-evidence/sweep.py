#!/usr/bin/env python3
"""M22 #64 audit: run every subcommand with --json and record the event
sequence + per-event field sets. Usage: sweep.py <binary> <outdir>"""
import json
import os
import shutil
import subprocess
import sys

BIN = sys.argv[1]
OUT = sys.argv[2]
BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(BASE, "profiles")
ENG = os.path.join(BASE, "eng")

CASES = [
    ("search", ["search", "m22 sweep", "--json"]),
    ("next", ["next", "--json"]),
    ("refine", ["refine", "m22 sweep two", "--json"]),
    ("outline", ["outline", "R1", "--json"]),
    ("read", ["read", "R1", "--section", "S2", "--json"]),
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
    ("quota-check", ["quota", "check", "--kind", "search", "--json"]),
    ("quota-reset", ["quota", "reset", "--scope", "session", "--yes", "--json"]),
    ("history-list", ["history", "list", "--json"]),
    ("history-show", ["history", "show", "H1", "--json"]),
    ("history-grep", ["history", "grep", "sweep", "--json"]),
    ("history-export", ["history", "export", "--json"]),
    ("history-clear", ["history", "clear", "--yes", "--json"]),
]


def setup_state(out):
    st = os.path.join(out, "state", "sweep")
    if os.path.exists(st):
        shutil.rmtree(st)
    os.makedirs(st)
    cfg = {
        "schemaVersion": 2,
        "search": {"engine": "stub", "limit": 10, "maxResults": 50},
        "network": "stub",
        "filters": "open",
        "quota": "warn50",
        "cache": {"enabled": True, "ttlHours": 24, "maxSizeMb": 512},
        "ui": {"pageSize": 10, "color": "never"},
        "context": {"maxChars": 8000, "outlineDepth": 3, "includeChildren": True},
    }
    with open(os.path.join(st, "settings.json"), "w") as f:
        json.dump(cfg, f, indent=2)
    for sub in ("config/network", "config/quotas", "config/filters",
                "network", "quotas", "filters"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    shutil.copy(os.path.join(PROFILES, "network-stub.json"),
                os.path.join(st, "config", "network", "stub.json"))
    shutil.copy(os.path.join(PROFILES, "network-stub.json"),
                os.path.join(st, "network", "stub.json"))
    for q in ("quota-warn50.json",):
        for base in ("config/quotas", "quotas"):
            shutil.copy(os.path.join(PROFILES, q),
                        os.path.join(st, base, q.replace("quota-", "")))
    for base in ("config/filters", "filters"):
        shutil.copy(os.path.join(PROFILES, "filter-open.json"),
                    os.path.join(st, base, "open.json"))
    return st


def main():
    os.makedirs(OUT, exist_ok=True)
    st = setup_state(OUT)
    summary = {}
    for name, args in CASES:
        cmd = [BIN, "--state-dir", st, "--engines-dir", ENG] + args
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        events = []
        for ln in p.stdout.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except json.JSONDecodeError:
                events.append({"event": "<non-json>", "raw": ln[:100]})
                continue
            events.append({"event": d.get("event"), "fields": sorted(d.keys())})
        summary[name] = {
            "rc": p.returncode,
            "events": [e["event"] for e in events],
            "fieldsets": {e["event"]: e["fields"] for e in events if e.get("fields")},
        }
        with open(os.path.join(OUT, f"{name}.stdout.jsonl"), "w") as f:
            f.write(p.stdout)
        with open(os.path.join(OUT, f"{name}.stderr.txt"), "w") as f:
            f.write(p.stderr)
        with open(os.path.join(OUT, f"{name}.rc"), "w") as f:
            f.write(str(p.returncode))
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    for name, v in summary.items():
        print(f"{name:18} rc={v['rc']} events={v['events']}")


if __name__ == "__main__":
    main()
