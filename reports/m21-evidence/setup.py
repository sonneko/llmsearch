#!/usr/bin/env python3
"""Create per-case state dirs for the M21 evidence driver."""
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(BASE, "profiles")


def settings(quota="default", search_results=False, extract_mode=None,
             merge=False, engines=None):
    s = {
        "schemaVersion": 2,
        "search": {"engine": "stub", "limit": 10, "maxResults": 50},
        "network": "stub",
        "filters": "open",
        "quota": quota,
        "cache": {"enabled": True, "ttlHours": 24, "maxSizeMb": 512,
                  "searchResults": search_results},
        "ui": {"pageSize": 10, "color": "never"},
        "context": {"maxChars": 8000, "outlineDepth": 3, "includeChildren": True},
    }
    if extract_mode:
        s["document"] = {"extractMode": extract_mode}
    if merge:
        s["search"]["merge"] = True
        s["search"]["engines"] = engines or ["stub", "stub2"]
    return s


def write_state(name, cfg):
    st = os.path.join(BASE, "st", name)
    if os.path.exists(st):
        shutil.rmtree(st)
    for sub in ("sessions", "documents", "history", "config/network",
                "config/quotas", "config/engines", "network", "quotas"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    with open(os.path.join(st, "settings.json"), "w") as f:
        json.dump(cfg, f, indent=2)
    # network + quota profiles in both base and config/ (resolution bases differ)
    shutil.copy(os.path.join(PROFILES, "network-stub.json"),
                os.path.join(st, "config", "network", "stub.json"))
    shutil.copy(os.path.join(PROFILES, "network-stub.json"),
                os.path.join(st, "network", "stub.json"))
    for q in ("quota-warn2.json", "quota-warn50.json", "quota-stop10.json"):
        for base in ("config/quotas", "quotas"):
            shutil.copy(os.path.join(PROFILES, q), os.path.join(st, base,
                        q.replace("quota-", "")))
    for base in ("config/filters", "filters"):
        d = os.path.join(st, base)
        os.makedirs(d, exist_ok=True)
        shutil.copy(os.path.join(PROFILES, "filter-open.json"),
                    os.path.join(d, "open.json"))
    # engine definitions come from --engines-dir only (state copies would
    # trigger W4002 duplicate-definition warnings)
    return st


def main():
    cases = {
        # c1: search-results cache on
        "c1": settings(quota="default", search_results=True),
        # c2: spurious W5005 (warn policy, below limit)
        "c2": settings(quota="warn50"),
        # c3: warn thresholds
        "c3": settings(quota="warn2"),
        # c3d: stop policy hard stop
        "c3d": settings(quota="stop10"),
        # c4: quota check --kind read
        "c4": settings(quota="default"),
        # c5: reset audit + show format
        "c5": settings(quota="default"),
        # c6: minIntervalMs override (merge: 2 engines, same host)
        "c6": settings(quota="default", merge=True, engines=["stub", "stub2"]),
        # c7: extractMode
        "c7a": settings(quota="default"),
        "c7c": settings(quota="default", extract_mode="whole"),
        "c7d": settings(quota="default", extract_mode="whole"),
        # c8: omittedChildren
        "c8": settings(quota="default"),
        # c9: interactive pty
        "c9": settings(quota="default", search_results=False),
    }
    for name, cfg in cases.items():
        st = write_state(name, cfg)
        print(st)


if __name__ == "__main__":
    main()
