#!/usr/bin/env python3
"""M23 closeout loopback stub server (127.0.0.1 only).

Usage: server.py <port> <logfile>

Endpoints (each request is appended to the logfile as "METHOD PATH"):
  /search?q=<q>&s=<offset>   10 results per page, 20 total (Result N, /doc/N)
  /search401                 401
  /search403                 403
  /r429                      429 + Retry-After + secret header param
  /badjson                   200 JSON body with secret key, no "results"
  /searchenc                 decodes the RAW q bytes as shift_jis (encoding test)
  /post                      200 JSON echoing Authorization header + body
  /doc/N                     HTML document N (fences, headings, relative link)
  /htmlsetext                page with ATX-in-fence + setext constructs
  /l/?uddg=<url>             302 -> <url>   (redirect unfold, W4006 path)
  /docsecret                 302 -> /doc/1  (secret-URL redirect target)
  /rd                        302 -> http://user:pass@<host>/doc/1 (userinfo finalUrl)
  /rel-link                  200 tiny HTML
  /robots.txt                disallows /disallowed
  /slow                      8 s delay then 200
  /flaky                     503
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, unquote_to_bytes, urlparse

PORT = int(sys.argv[1])
LOGFILE = sys.argv[2]


def doc_html(n, with_rel_link=False):
    rel = '<p><a href="/rel-link">rel</a></p>' if with_rel_link else ""
    return (
        "<!DOCTYPE html><html><head><title>Doc %d</title></head><body>"
        "<h1>Doc %d</h1>"
        "<h2>Section A</h2><p>alpha alpha alpha</p>"
        "<h2>Section B</h2><p>bravo bravo bravo</p>%s"
        "<pre>~~~\ncode line one\ncode line two\n~~~</pre>"
        "<pre># Code Not Heading</pre>"
        "</body></html>" % (n, n, rel)
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _log(self):
        with open(LOGFILE, "a") as f:
            f.write("%s %s\n" % (self.command, self.path))
            f.flush()

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj, extra=None):
        self._send(code, json.dumps(obj).encode("utf-8"),
                   "application/json", extra)

    def do_HEAD(self):
        self._log()
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._log()
        u = urlparse(self.path)
        p = u.path
        if p == "/search":
            qs = {}
            for part in u.query.split("&"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    qs[unquote(k)] = unquote(v)
            offset = int(qs.get("s", 0) or 0)
            items = []
            for i in range(offset, min(offset + 10, 20)):
                items.append({"title": "Result %d" % (i + 1),
                              "href": "/doc/%d" % (i + 1),
                              "snippet": "snippet %d" % (i + 1)})
            self._json(200, {"results": items})
        elif p == "/searchl":
            host = self.headers.get("Host", "127.0.0.1:%d" % PORT)
            self._json(200, {"results": [
                {"title": "L", "snippet": "l",
                 "href": "/l/?uddg=http://user:pass@%s/docsecret?token=SECRETTOK123" % host}]})
        elif p == "/searchbadurl":
            self._json(200, {"results": [
                {"title": "B", "snippet": "b",
                 "href": "http://user:pass@127.0.0.1:99999/doc"}]})
        elif p == "/searchrobots":
            self._json(200, {"results": [
                {"title": "D", "snippet": "d",
                 "href": "/disallowed?token=SECRDIS123&normal=keep"}]})
        elif p == "/searchrd":
            self._json(200, {"results": [
                {"title": "R", "snippet": "r", "href": "/rd"}]})
        elif p == "/searchsetext":
            self._json(200, {"results": [
                {"title": "Setext", "snippet": "s", "href": "/htmlsetext"}]})
        elif p == "/searchlong":
            self._json(200, {"results": [
                {"title": "Long", "snippet": "l", "href": "/longdoc"}]})
        elif p == "/longdoc":
            para = ("lorem ipsum dolor sit amet consectetur adipiscing sed do "
                    "eiusmod tempor incididunt ut labore ") * 12
            body = ("<!DOCTYPE html><html><head><title>Long</title></head><body>"
                    "<h1>Long Doc</h1><h2>First Section</h2>"
                    + "".join("<p>%s</p>" % para for _ in range(6))
                    + "<h2>Second Section</h2><p>short tail</p></body></html>")
            self._send(200, body.encode("utf-8"))
        elif p == "/search401":
            self._json(401, {"error": "unauthorized"})
        elif p == "/search403":
            self._json(403, {"error": "forbidden"})
        elif p == "/r429":
            self._json(429, {"error": "rate limited"},
                       extra={"Retry-After": "5",
                              "X-RateInfo": "limit=100; token=SECTOK456"})
        elif p == "/badjson":
            self._json(200, {"api_key": "SECRETK123", "note": "no results key"})
        elif p == "/searchenc":
            raw_path = self.path.encode("latin-1")
            qs = {}
            for part in raw_path.split(b"?")[1].split(b"&"):
                if b"=" in part:
                    k, v = part.split(b"=", 1)
                    qs[k] = unquote_to_bytes(v)
            raw = qs.get(b"q", b"")
            try:
                decoded = raw.decode("shift_jis")
                ok = True
            except UnicodeDecodeError:
                decoded = "<decode-failed>"
                ok = False
            self._json(200, {"results": [
                {"title": decoded, "href": "/doc/1", "snippet": "enc ok=%s" % ok}]})
        elif p == "/post":
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(length).decode("utf-8", "replace")
            auth = self.headers.get("Authorization", "")
            ctype = self.headers.get("Content-Type", "")
            self._json(200, {
                "api_key": "ECHOSECRETHDR",
                "echo": {"auth": auth, "body": body, "ctype": ctype}})
        elif p.startswith("/doc/"):
            n = p.split("/")[2]
            try:
                n = int(n)
            except ValueError:
                self._send(404, b"nf", "text/plain")
                return
            self._send(200, doc_html(n).encode("utf-8"))
        elif p == "/htmlsetext":
            body = ("<!DOCTYPE html><html><head><title>Setext</title></head><body>"
                    "<h2>Real Heading</h2><p>paragraph under real heading</p>"
                    "<pre><code># Code Not Heading\n~~~\ninner fence\n~~~</code></pre>"
                    "<p>Setext Line\n===\n</p></body></html>")
            self._send(200, body.encode("utf-8"))
        elif p == "/l/":
            uddg = ""
            for part in u.query.split("&"):
                if part.startswith("uddg="):
                    uddg = unquote(part[5:])
            self.send_response(302)
            self.send_header("Location", uddg)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif p == "/docsecret":
            self.send_response(302)
            self.send_header("Location", "/doc/1")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif p == "/rd":
            host = self.headers.get("Host", "127.0.0.1:%d" % PORT)
            self.send_response(302)
            self.send_header("Location", "http://user:pass@%s/docuser" % host)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif p == "/docuser":
            self._send(200, doc_html(1, with_rel_link=True).encode("utf-8"))
        elif p == "/rel-link":
            self._send(200, b"<html><body><p>relative target</p></body></html>")
        elif p == "/robots.txt":
            self._send(200, b"User-agent: *\nDisallow: /disallowed\n",
                       "text/plain")
        elif p == "/slow":
            time.sleep(8)
            self._send(200, doc_html(1).encode("utf-8"))
        elif p == "/flaky":
            self._send(503, b"unavailable", "text/plain")
        else:
            self._send(404, b"nf", "text/plain")

    def do_POST(self):
        self._log()
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length)
        p = urlparse(self.path).path
        if p == "/post":
            auth = self.headers.get("Authorization", "")
            ctype = self.headers.get("Content-Type", "")
            self._json(200, {
                "api_key": "ECHOSECRETHDR",
                "echo": {"auth": auth,
                         "body": body.decode("utf-8", "replace"),
                         "ctype": ctype}})
        elif p == "/form":
            self._json(200, {"results": [
                {"title": "posted", "href": "/doc/1",
                 "snippet": body.decode("utf-8", "replace")}],
                "ctype": self.headers.get("Content-Type", "")})
        else:
            self._send(404, b"nf", "text/plain")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
