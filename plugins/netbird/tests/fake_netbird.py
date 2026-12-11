"""A stand-in for the few NetBird REST API calls plugin.py makes, over HTTP on loopback:
groups to resolve, setup keys to create and delete, peers to find and delete. Every request is
kept, with the Authorization header it came with."""
from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAT = "nbp_FakePersonalAccessToken0123456789"


class NetBird(ThreadingHTTPServer):
    """`fail` maps "METHOD /api/path-prefix" to the HTTP status such a request is refused with;
    `truncate` lists such prefixes whose answer breaks off mid-body (the request done all the same);
    `raw` maps such prefixes to the body (bytes, any) they are answered with, status 200."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.groups = [{"id": "g-all", "name": "All"}, {"id": "g-sbx", "name": "sandboxes"},
                       {"id": "g-ci", "name": "ci"}]
        self.peers = [{"id": "p-other", "name": "laptop"}]
        self.keys: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.fail: dict[str, int] = {}
        self.truncate: list[str] = []
        self.raw: dict[str, bytes] = {}
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def calls(self) -> list[str]:
        return [f"{r['method']} {r['path']}" for r in self.requests]


class Handler(BaseHTTPRequestHandler):
    server: NetBird

    def log_message(self, *args):
        pass

    def _answer(self, status: int, body=None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        broken = any(self._called.startswith(prefix) for prefix in self.server.truncate)
        self.send_header("Content-Length", str(len(data) + 100 if broken else len(data)))
        self.end_headers()
        self.wfile.write(data)
        if broken:  # the rest never comes
            self.close_connection = True

    def _handle(self, method: str):
        s = self.server
        url = urllib.parse.urlsplit(self.path)
        self._called = f"{method} {url.path}"
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        s.requests.append({"method": method, "path": url.path, "query": urllib.parse.parse_qs(url.query),
                           "auth": self.headers.get("Authorization"), "body": body})
        for prefix, status in s.fail.items():
            if f"{method} {url.path}".startswith(prefix):
                return self._answer(status, {"message": "refused", "code": status})
        for prefix, data in s.raw.items():
            if f"{method} {url.path}".startswith(prefix):
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
        if self.headers.get("Authorization") != f"Token {PAT}":
            return self._answer(401, {"message": "token invalid", "code": 401})
        parts = url.path.split("/")[1:]  # api, collection, [id]
        if parts[:2] == ["api", "groups"] and method == "GET":
            return self._answer(200, s.groups)
        if parts[:2] == ["api", "setup-keys"]:
            if method == "POST":
                key_id = f"k{len(s.keys) + 1}"
                s.keys[key_id] = body
                return self._answer(200, {"id": key_id, "key": f"MINTED-KEY-{key_id}", **body})
            if method == "DELETE" and len(parts) == 3 and parts[2] in s.keys:
                del s.keys[parts[2]]
                return self._answer(200, {})
        if parts[:2] == ["api", "peers"]:
            if method == "GET":
                return self._answer(200, s.peers)  # like an older server: ignores ?name=
            if method == "DELETE" and len(parts) == 3:
                s.peers = [p for p in s.peers if p["id"] != parts[2]]
                return self._answer(200, {})
        return self._answer(404, {"message": "not found", "code": 404})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")
