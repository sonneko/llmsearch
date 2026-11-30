#!/usr/bin/env python3
"""M21 evidence stub server: search JSON + document HTML on 127.0.0.1."""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8631
LOG = sys.argv[2] if len(sys.argv) > 2 else "/tmp/m21/requests.log"


def make_item(n):
    title = (f"m21 evidence title item {n} " + "x" * 140)[:150]
    snippet = (f"m21 evidence snippet item {n} " + "y" * 165)[:180]
    return {"title": title, "href": f"/docpage?i={n}", "snippet": snippet}


DOC_HTML = """<!doctype html><html><head><title>Stub Document</title></head>
<body>
<div id="nav">NAVMARKER navigation noise nav nav nav nav nav nav nav nav nav nav</div>
<div id="footer">FOOTMARKER footer footer footer footer footer footer footer footer</div>
<article>
<h1>Stub Document</h1>
<p>MAINMARKER opening paragraph of the stub document used by the m21 evidence runs.</p>
<h2>Section One</h2>
<p>Paragraph one with enough text to be measured for the chars quota and for truncation checks.</p>
<h3>Subsection 1.1</h3>
<p>Child section text under Section One, omitted when omittedChildren is exercised.</p>
<h2>Section Two</h2>
<p>Paragraph two of the stub document used across the m21 validation scenarios.</p>
</article>
</body></html>
"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _log(self, path):
        with open(LOG, "a") as f:
            f.write(f"{time.time():.3f} {self.command} {path}\n")

    def do_GET(self):
        u = urlparse(self.path)
        self._log(u.path + ("?" + u.query if u.query else ""))
        if u.path == "/search":
            q = parse_qs(u.query)
            s = int(q.get("s", ["0"])[0])
            body = json.dumps({"results": [make_item(s + i + 1) for i in range(10)]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/docpage":
            body = DOC_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/robots.txt":
            body = b"User-agent: *\nAllow: /\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), H).serve_forever()
