#!/usr/bin/env python3
"""M22 evidence stub server on 127.0.0.1.

Endpoints:
  /search        -> JSON results (GET) or 200 empty (HEAD reachability probe)
  /docpage?i=N   -> document HTML (GET)
  /slow          -> sleeps DELAY seconds then 200 (GET/HEAD) to test timeouts
  /flaky         -> first N requests 503, then 200 (retries the doctor should NOT do)

Logs every request line to LOG so BEFORE/AFTER can be diffed (method + path + count).
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8631
LOG = sys.argv[2] if len(sys.argv) > 2 else "/tmp/m22/requests.log"
SLOW_DELAY = float(sys.argv[3]) if len(sys.argv) > 3 else 8.0
FLAKY_503 = int(sys.argv[4]) if len(sys.argv) > 4 else 5  # first N -> 503

_state = {"flaky": 0}


def make_item(n):
    title = (f"m22 evidence title item {n} " + "x" * 140)[:150]
    snippet = (f"m22 evidence snippet item {n} " + "y" * 165)[:180]
    return {"title": title, "href": f"/docpage?i={n}", "snippet": snippet}


DOC_HTML = """<!doctype html><html><head><title>Stub Document</title></head>
<body>
<article>
<h1>Stub Document</h1>
<p>MAINMARKER opening paragraph of the stub document used by the m22 evidence runs.</p>
<h2>Section One</h2>
<p>Paragraph one with enough text to be measured for the chars quota.</p>
<h2>Section Two</h2>
<p>Paragraph two of the stub document used across the m22 validation scenarios.</p>
</article>
</body></html>
"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _log(self):
        with open(LOG, "a") as f:
            f.write(f"{time.time():.3f} {self.command} {self.path}\n")

    def _send(self, status, body=b"", ctype="text/plain"):
        self.send_response(status)
        if self.command != "HEAD":
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        else:
            # HEAD must not carry a body; Content-Length describes the GET shape.
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _route(self, head=False):
        u = urlparse(self.path)
        self._log()
        if u.path == "/search":
            q = parse_qs(u.query)
            s = int(q.get("s", ["0"])[0])
            if head:
                self._send(200, b"")
            else:
                body = json.dumps(
                    {"results": [make_item(s + i + 1) for i in range(10)]}
                ).encode()
                self._send(200, body, "application/json")
        elif u.path == "/docpage":
            self._send(200, DOC_HTML.encode(), "text/html; charset=utf-8")
        elif u.path == "/slow":
            time.sleep(SLOW_DELAY)
            self._send(200, b"slow-ok")
        elif u.path == "/flaky":
            _state["flaky"] += 1
            if _state["flaky"] <= FLAKY_503:
                self._send(503, b"busy")
            else:
                self._send(200, b"recovered")
        else:
            self._send(404, b"")


    def do_GET(self):
        self._route(head=False)

    def do_HEAD(self):
        self._route(head=True)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), H).serve_forever()
