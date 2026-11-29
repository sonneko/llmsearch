#!/usr/bin/env python3
"""M22 evidence driver: run BEFORE/AFTER binaries against a 127.0.0.1 stub.

Cases:
  d1  W4002 duplicate engine id  -> warning message argument order
  d2  doctor version line        -> `rustc` printed once (build.rs dedup)
  d3a doctor reachability 200    -> HEAD method, exactly 1 request, ok
  d3b doctor reachability 503    -> no retry (1 request) even if profile allows 3
  d3c doctor reachability slow   -> 3 s fixed timeout (E2002) vs profile 30 s

The only difference between modes is the binary. State dirs, engines, network
profiles and the stub server are identical.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILES = os.path.join(BASE, "profiles")
MODE = sys.argv[1]            # before | after
BIN = sys.argv[2]
OUT = os.path.join(BASE, "evidence", MODE)
os.makedirs(OUT, exist_ok=True)
os.environ["TZ"] = "UTC"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server:
    def __init__(self, port, slow_delay, flaky_503, log_path):
        self.port = port
        self.log_path = log_path
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(BASE, "server.py"), str(port),
             log_path, str(slow_delay), str(flaky_503)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # wait until it accepts
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("stub server did not start")

    def requests(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path) as f:
            return [ln.rstrip("\n") for ln in f if ln.strip()]

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def reset_log(path):
    with open(path, "w"):
        pass


def save(case, name, text):
    with open(os.path.join(OUT, case, name), "w") as f:
        f.write(text)


def run_case(case, args, server):
    """Run the binary; return (rc, stdout, stderr, elapsed_seconds)."""
    d = os.path.join(OUT, case)
    os.makedirs(d, exist_ok=True)
    reset_log(server.log_path)
    t0 = time.time()
    p = subprocess.run([BIN] + args, capture_output=True, text=True, timeout=120)
    elapsed = time.time() - t0
    save(case, "run.rc", str(p.returncode))
    save(case, "run.stdout", p.stdout)
    save(case, "run.stderr", p.stderr)
    save(case, "run.elapsed_s", f"{elapsed:.3f}")
    save(case, "requests.log", "\n".join(server.requests()) + "\n")
    return p.returncode, p.stdout, p.stderr, elapsed


def build_state(name, engine_id, url, network_id, profile_path, extra_settings=None):
    st = os.path.join(OUT, "state", name)
    if os.path.exists(st):
        shutil.rmtree(st)
    for sub in ("sessions", "documents", "history", "config/network",
                "config/quotas", "config/filters", "network", "quotas",
                "filters", "engines"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    settings = {
        "schemaVersion": 2,
        "search": {"engine": engine_id, "limit": 10, "maxResults": 50},
        "network": network_id,
        "filters": "open",
        "quota": "default",
        "cache": {"enabled": True, "ttlHours": 24, "maxSizeMb": 512},
        "ui": {"pageSize": 10, "color": "never"},
    }
    if extra_settings:
        settings.update(extra_settings)
    with open(os.path.join(st, "settings.json"), "w") as f:
        json.dump(settings, f, indent=2)
    for base in ("config/network", "network"):
        shutil.copy(profile_path, os.path.join(st, base, network_id + ".json"))
    for base in ("config/filters", "filters"):
        shutil.copy(os.path.join(PROFILES, "filter-open.json"),
                    os.path.join(st, base, "open.json"))
    # engine definition pointing at the stub URL
    engine = {
        "schemaVersion": 1, "id": engine_id, "name": f"M22 {engine_id}",
        "enabled": True, "tags": ["test"], "network": network_id,
        "request": {"method": "GET", "url": url, "query": {"q": "{{query}}"}},
        "response": {"kind": "json", "items": {"path": "results"},
                     "fields": {"title": {"path": "title"},
                                "url": {"path": "href", "transform": ["absolutize"]},
                                "snippet": {"path": "snippet"}}},
        "limits": {"maxResults": 50, "maxPageSize": 10, "requiresApiKey": False},
    }
    with open(os.path.join(st, "engines", engine_id + ".json"), "w") as f:
        json.dump(engine, f, indent=1)
    return st


def base_args(st):
    # --state-dir is an argv (not env), so the engine dir under the state dir is
    # not auto-discovered; pass it explicitly.
    return ["--state-dir", st, "--engines-dir", os.path.join(st, "engines"), "--quiet"]


# ---------------------------------------------------------------- d1: W4002
def d1():
    # Two engine files with the same id in one --engines-dir.
    dup = os.path.join(OUT, "dup_eng")
    os.makedirs(dup, exist_ok=True)
    defn = {
        "schemaVersion": 1, "id": "dup_id", "name": "Dup", "enabled": True,
        "request": {"method": "GET", "url": "http://127.0.0.1:1/x"},
        "response": {"kind": "json", "items": {"path": "results"},
                     "fields": {"title": {"path": "title"},
                                "url": {"path": "href", "transform": ["absolutize"]}}},
    }
    json.dump(defn, open(os.path.join(dup, "a.json"), "w"))
    json.dump(defn, open(os.path.join(dup, "b.json"), "w"))
    st = build_state("d1", "stub", "http://127.0.0.1:1/x", "stub",
                     os.path.join(PROFILES, "network-stub.json"))
    server = Server(free_port(), 8.0, 0, os.path.join(OUT, "d1", "srv.log"))
    run_case("d1", base_args(st) + ["--engines-dir", dup, "engines", "list", "--json"],
             server)
    server.stop()


# ---------------------------------------------------------------- d2: rustc
def d2():
    st = build_state("d2", "stub", "http://127.0.0.1:1/x", "stub",
                     os.path.join(PROFILES, "network-stub.json"))
    server = Server(free_port(), 8.0, 0, os.path.join(OUT, "d2", "srv.log"))
    run_case("d2", base_args(st) + ["doctor", "--no-network", "--json"], server)
    server.stop()


# ------------------------------------- d3a/d3b/d3c: doctor reachability
def d3(suffix, path, flaky_503, network_profile):
    port = free_port()
    st = build_state("d3" + suffix, "probe", f"http://127.0.0.1:{port}{path}",
                     "retry", os.path.join(PROFILES, network_profile))
    log = os.path.join(OUT, "d3" + suffix, "srv.log")
    os.makedirs(os.path.join(OUT, "d3" + suffix), exist_ok=True)
    server = Server(port, 8.0, flaky_503, log)
    run_case("d3" + suffix, base_args(st) + ["doctor", "--json"], server)
    server.stop()


# ------------------------------------------------- d4: refine W4001 (behavior)
def d4():
    """Behavioral confirmation for spec errors.md §3 W4001 (refine trigger).
    Identical before/after: refine with a changed query warns W4001."""
    port = free_port()
    log = os.path.join(OUT, "d4", "srv.log")
    os.makedirs(os.path.join(OUT, "d4"), exist_ok=True)
    st = build_state("d4", "stub", f"http://127.0.0.1:{port}/search", "stub",
                     os.path.join(PROFILES, "network-stub.json"))
    server = Server(port, 8.0, 0, log)
    args = base_args(st)

    def run_named(sub, extra):
        rc, out, err, elapsed = run_case("d4", args + extra, server)
        for suffix in ("rc", "stdout", "stderr", "elapsed_s"):
            os.replace(os.path.join(OUT, "d4", f"run.{suffix}"),
                       os.path.join(OUT, "d4", f"{sub}.{suffix}"))
        with open(os.path.join(OUT, "d4", f"{sub}.requests.log"), "w") as f:
            f.write("\n".join(server.requests()) + "\n")
        return out

    # 1) search to start a session
    out = run_named("search", ["search", "alpha query", "--json"])
    session = None
    for ln in out.splitlines():
        d = json.loads(ln)
        if d.get("event") == "search":
            session = d.get("session")
    with open(os.path.join(OUT, "d4", "search.session"), "w") as f:
        f.write(session or "")
    # 2) refine with a different query -> W4001
    run_named("refine", ["--session", session, "refine", "beta query", "--json"])
    server.stop()


def main():
    which = sys.argv[3] if len(sys.argv) > 3 else "all"
    if which in ("all", "d1"):
        d1()
    if which in ("all", "d2"):
        d2()
    if which in ("all", "d3a"):
        d3("a", "/search", 0, "network-retry.json")
    if which in ("all", "d3b"):
        # Always-503: prove the probe does not follow the profile's retries.
        d3("b", "/flaky", 100, "network-retry.json")
    if which in ("all", "d3c"):
        # Slow endpoint (8 s) vs profile 30 s: probe must cut off at 3 s.
        d3("c", "/slow", 0, "network-retry.json")
    if which in ("all", "d4"):
        d4()
    print(f"{MODE}: done")


if __name__ == "__main__":
    main()
