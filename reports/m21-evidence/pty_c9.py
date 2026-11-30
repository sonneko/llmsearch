#!/usr/bin/env python3
"""M21 c9 interactive PTY flow (race-safe send/wait).

Usage: pty_c9.py <BEFORE|AFTER> <binary>
stdin is a pty (terminal check), stdout/stderr are separate pipes so the
channel separation (spec cli-interface.md §4.1) is observable.
"""
import fcntl
import json
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time

BASE = os.path.dirname(os.path.abspath(__file__))
MODE = sys.argv[1]
BIN = sys.argv[2]
OUT = os.path.join(BASE, "evidence", MODE)
STATE = os.path.join(BASE, "st", "c9")
MENU = "4) Edit the query"
QUERY_PROMPT = re.compile(r"query: ")
HELP = re.compile(r"commands: q=quit")
ATTEMPT = re.compile(r"cannot parse the input \(attempt (\d+)")
R_LABEL = re.compile(r"\[R(\d+)\]")
SECTION_HDR = re.compile(r"^--- D1:S\d+", re.M)


def decode(b):
    return b.decode(errors="replace")


class PtySession:
    def __init__(self, cmd):
        m, s = pty.openpty()
        fcntl.ioctl(m, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        self.proc = subprocess.Popen(
            cmd, stdin=s, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        os.close(s)
        self.master = m
        self.out = b""
        self.err = b""

    def send(self, text):
        os.write(self.master, text.encode())

    def _poll(self, dur):
        while dur > 0:
            step = min(0.05, dur)
            ready, _, _ = select.select([self.proc.stdout, self.proc.stderr], [], [], step)
            for f in ready:
                try:
                    data = os.read(f.fileno(), 65536)
                except OSError:
                    data = b""
                if data:
                    if f is self.proc.stdout:
                        self.out += data
                    else:
                        self.err += data
            dur -= step
            if self.proc.poll() is not None and not ready:
                break

    def offsets(self):
        # STRING offsets (the streams contain multi-byte characters such as
        # the ellipsis in titles; byte offsets would drift).
        return (len(decode(self.out)), len(decode(self.err)))

    def combined(self):
        return decode(self.out) + "\x00" + decode(self.err)

    def wait_for(self, patterns, timeout=25.0, since=None):
        """patterns: list of (name, compiled regex). Matches text received
        AFTER the `since` string offsets (captured BEFORE the send)."""
        o0, e0 = since or (0, 0)
        deadline = time.time() + timeout
        while True:
            out_slice = decode(self.out)[o0:]
            err_slice = decode(self.err)[e0:]
            for name, rx in patterns:
                if rx.search(err_slice):
                    return (name, "stderr")
                if rx.search(out_slice):
                    return (name, "stdout")
            if time.time() > deadline:
                self._poll(0.2)
                out_slice = decode(self.out)[o0:]
                err_slice = decode(self.err)[e0:]
                for name, rx in patterns:
                    if rx.search(err_slice):
                        return (name, "stderr")
                    if rx.search(out_slice):
                        return (name, "stdout")
                return (None, None)
            self._poll(0.05)

    def wait_menu_count(self, n, timeout=40.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.combined().count(MENU) >= n:
                return True
            self._poll(0.05)
        self._poll(0.2)
        return self.combined().count(MENU) >= n

    def close(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        try:
            os.close(self.master)
        except OSError:
            pass


def main():
    os.makedirs(os.path.join(OUT, "c9"), exist_ok=True)
    cmd = [BIN, "--state-dir", STATE, "--engines-dir", os.path.join(BASE, "engines")]
    p = PtySession(cmd)
    notes = []

    def log(msg):
        notes.append(f"{time.time() % 1000000:8.2f} {msg}")

    def step(text, patterns, timeout=25.0):
        """Capture offsets, send text, wait for first matching pattern."""
        off = p.offsets()
        p.send(text)
        return p.wait_for(patterns, timeout=timeout, since=off)

    # S1: first prompt — which channel?
    off = p.offsets()
    got, first_stream = p.wait_for([("prompt", QUERY_PROMPT)], timeout=20, since=off)
    banner_stream = "stderr" if re.search(rb"^session ", p.err, re.M) else \
                    ("stdout" if re.search(rb"^session ", p.out, re.M) else "none")
    log(f"S1 first prompt on {first_stream} (banner on {banner_stream})")

    # S2: search
    step("m21 reflow base\n", [("menu1", re.compile(re.escape(MENU)))], timeout=40)
    menus = 1
    first_display = sorted(set(int(m) for m in R_LABEL.findall(decode(p.out))))
    log(f"S2 first display: {len(first_display)} labels (R{first_display[0] if first_display else 0}..R{first_display[-1] if first_display else 0})")

    # S3: B — four 'next'; count labels shown on each re-display
    display_counts = []
    for i in range(4):
        prev_out_len = len(decode(p.out))
        off = p.offsets()
        p.send("3\n")
        log(f"S3 next #{i+1}")
        p.wait_for([("menu", re.compile(re.escape(MENU)))], timeout=40, since=off)
        p._poll(0.15)  # let the data pipe catch up before slicing
        chunk = decode(p.out)[prev_out_len:]
        labels = sorted(set(int(m) for m in R_LABEL.findall(chunk)))
        display_counts.append(labels)
        log(f"S3 display after next #{i+1}: {len(labels)} labels")

    # S4: C — edit query -> refine
    got, prompt_stream = step("4\n", [("prompt", QUERY_PROMPT)], timeout=20)
    chrome = decode(p.err) if prompt_stream == "stderr" else decode(p.out)
    m = list(re.finditer(r"query: [^\n]*", chrome))
    prompt_text = m[-1].group(0) if m else "query: "
    log(f"S4 edit prompt text: {prompt_text!r} (on {prompt_stream})")
    out_before = len(decode(p.out))
    err_before = len(decode(p.err))
    got, stream = step("m21 reflow two\n", [("menu", re.compile(re.escape(MENU)))], timeout=40)
    new_err = decode(p.err)[err_before:]
    w4001 = new_err.count("W4001")
    refine_changed = "changed the query" in new_err
    refine_labels = sorted(set(int(x) for x in R_LABEL.findall(decode(p.out)[out_before:])))
    log(f"S4 W4001={w4001} changed_query_msg={refine_changed} labels_in_chunk={refine_labels}")

    # S5: D — invalid counter: x, y, valid '3', then z
    step("x\n", [("a1", re.compile(r"attempt 1"))], timeout=15)
    step("y\n", [("a2", re.compile(r"attempt 2"))], timeout=15)
    step("3\n", [("menu", re.compile(re.escape(MENU)))], timeout=40)
    out_before_z = len(decode(p.out))
    err_before_z = len(decode(p.err))
    off = p.offsets()
    p.send("z\n")
    got, stream = p.wait_for([("attempt", ATTEMPT)], timeout=15, since=off)
    new_bytes = decode(p.out)[out_before_z:] + decode(p.err)[err_before_z:]
    am = ATTEMPT.search(new_bytes)
    attempt_after_valid = int(am.group(1)) if am else None
    log(f"S5 attempt number after a valid input: {attempt_after_valid}")

    # S6: E — query-screen commands: h=help, n=?
    step("4\n", [("prompt", QUERY_PROMPT)], timeout=20)
    got, h_stream = step("h\n", [("help", HELP)], timeout=15)
    log(f"S6 'h' -> help on {h_stream}")
    got_n, stream = step("n\n", [
        ("invalid", re.compile(r"cannot parse the input")), ("help2", HELP)], timeout=15)
    log(f"S6 'n' on query screen -> {got_n}")
    n_result = got_n

    # S7: F — '!' prefix: searched (AFTER) / help (BEFORE).
    # Screen is Query in both modes at this point.
    step("m21 after foo\n", [("menu", re.compile(re.escape(MENU)))], timeout=40)
    step("4\n", [("prompt", QUERY_PROMPT)], timeout=20)
    off = p.offsets()
    p.send("!foo\n")
    got, stream = p.wait_for(
        [("menu", re.compile(re.escape(MENU))), ("help3", HELP)], timeout=40, since=off)
    if got == "help3":
        bang = "help"
        # still on Query screen: real query to reach Results
        step("m21 after bang\n", [("menu", re.compile(re.escape(MENU)))], timeout=40)
    else:
        bang = "searched"
    log(f"S7 '!foo' -> {bang}")

    # S8: G — D-prefixed section list with space separator
    step("2\n", [("sel", re.compile(r"selection \(e\.g\."))], timeout=20)
    got, stream = step("1\n", [("outline", re.compile(r"5\) Show the history"))], timeout=60)
    log(f"S8 fetch+outline: {got}")
    step("2\n", [("sec", re.compile(r"section \(e\.g\."))], timeout=20)
    out_before = len(decode(p.out))
    err_before = len(decode(p.err))
    off = p.offsets()
    p.send("D1:S2 S4\n")
    got, stream = p.wait_for(
        [("outline2", re.compile(r"5\) Show the history")),
         ("attempt2", ATTEMPT)], timeout=30, since=off)
    # whole-stream count: no section reads happen earlier in this flow
    sections = len(SECTION_HDR.findall(decode(p.out)))
    log(f"S8 'D1:S2 S4' -> {got} sections_shown={sections}")
    if got == "attempt2":
        step("b\n", [("outline3", re.compile(r"5\) Show the history"))], timeout=30)

    # S9: quit
    off = p.offsets()
    p.send("1\n")
    try:
        rc = p.proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        rc = None
        p.proc.kill()
    log(f"S9 exit code: {rc}")
    p.close()

    # history: refine entries
    refine_hist = []
    hist_file = os.path.join(STATE, "history", "history.jsonl")
    if os.path.isfile(hist_file):
        for ln in open(hist_file):
            try:
                h = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if str(h.get("type", "")).lower() == "refine":
                refine_hist.append(h)

    open(os.path.join(OUT, "c9", "stdout.txt"), "w").write(decode(p.out))
    open(os.path.join(OUT, "c9", "stderr.txt"), "w").write(decode(p.err))
    open(os.path.join(OUT, "c9", "transcript.txt"), "w").write("\n".join(notes) + "\n")

    metrics = {
        "first_prompt_stream": first_stream,
        "banner_stream": banner_stream,
        "first_display_labels": len(first_display),
        "display_counts_after_nexts": [len(d) for d in display_counts],
        "display_ranges_after_nexts": [[d[0], d[-1]] if d else [] for d in display_counts],
        "edit_prompt_text": prompt_text,
        "refine_w4001": w4001,
        "refine_changed_query_msg": refine_changed,
        "refine_history_entries": len(refine_hist),
        "refine_history_sample": refine_hist[:1],
        "refine_new_labels": refine_labels,
        "attempt_after_valid_input": attempt_after_valid,
        "n_on_query_screen": n_result,
        "bang_foo": bang,
        "d_prefixed_space_sections": sections,
        "exit_code": rc,
        "stdout_total_bytes": len(p.out),
        "stderr_total_bytes": len(p.err),
    }
    json.dump(metrics, open(os.path.join(OUT, "metrics-c9.json"), "w"), indent=2)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
