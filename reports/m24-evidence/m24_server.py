#!/usr/bin/env python3
"""M24 verification loopback stub server (127.0.0.1 only).

Usage: m24_server.py <port> <logfile>

Endpoints (each request appended to the logfile as "TAG PATH"):
  /search?q=<q>   10 JSON results, all URLs unique:
                  4x http://127.0.0.1:<port>/doc/<i> (same host),
                  3x http://host-b.example/b<i>, 3x http://host-c.example/c<i>
  /doc/<i>        HTML document: h1 "Top" with two h2 children, then
                  h1 "Next Top" (for omittedChildren verification)
  /robots.txt     allow all
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1])
LOGFILE = sys.argv[2]


def doc_html():
    return (
        "<!DOCTYPE html><html><head><title>Doc 1</title></head><body>"
        "<h1>Top</h1><p>intro body</p>"
        "<h2>Child One</h2><p>child one body</p>"
        "<h2>Child Two</h2><p>child two body</p>"
        "<h1>Next Top</h1><p>next top body</p>"
        "</body></html>"
    )


def results():
    b = "http://127.0.0.1:%d" % PORT
    return {
        "results": (
            [{"title": "Doc %d" % i, "href": b + "/doc/%d" % i, "snippet": "doc"}
             for i in range(1, 5)]
            + [{"title": "B%d" % i, "href": "http://host-b.example/b%d" % i,
                "snippet": "b"} for i in range(1, 4)]
            + [{"title": "C%d" % i, "href": "http://host-c.example/c%d" % i,
                "snippet": "c"} for i in range(1, 4)]
        )
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _log(self, tag):
        with open(LOGFILE, "a") as f:
            f.write("%s %s\n" % (tag, self.path))
            f.flush()

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/search"):
            self._log("SEARCH")
            self._send(200, json.dumps(results()).encode(),
                       "application/json")
        elif self.path.startswith("/doc/"):
            self._log("DOC")
            self._send(200, doc_html().encode())
        elif self.path == "/robots.txt":
            self._log("ROBOTS")
            self._send(200, b"User-agent: *\nAllow: /\n", "text/plain")
        else:
            self._send(404, b"not found")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
