#!/usr/bin/env python3
"""M25 loopback stub: one endpoint, 10 JSON results on literal hostname hosts.

Usage: python3 m25_server.py <port> <request-log>

  /search   10 JSON results, hosts:
              4x http://host-a.example/a<i>   (per-host cap stress)
              3x http://host-b.example/b<i>
              3x http://host-c.example/c<i>   (deny-rule target)
  everything else 404.

No connection to the result hosts is ever made (search only lists them).
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


def results():
    return {
        "results": (
            [{"title": "A%d" % i, "href": "http://host-a.example/a%d" % i,
              "snippet": "s"} for i in range(1, 5)]
            + [{"title": "B%d" % i, "href": "http://host-b.example/b%d" % i,
                "snippet": "s"} for i in range(1, 4)]
            + [{"title": "C%d" % i, "href": "http://host-c.example/c%d" % i,
                "snippet": "s"} for i in range(1, 4)]
        )
    }


class Handler(BaseHTTPRequestHandler):
    log_path = None

    def log_message(self, fmt, *args):
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write("GET %s\n" % self.path)

    def do_GET(self):
        if self.path.startswith("/search"):
            self._send(200, json.dumps(results()).encode(), "application/json")
        else:
            self._send(404, b"nf", "text/plain")

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(sys.argv[1])
    Handler.log_path = sys.argv[2] if len(sys.argv) > 2 else None
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
