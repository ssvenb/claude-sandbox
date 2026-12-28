"""Docker's API with somebody between it and who asks (for test_broker_networks.py, test_whose_containers.py): a unix socket that passes each request on to the real
engine, but changes a network's making as the test says (an engine that leaves out what it was asked for, as an older one does
with a gateway mode it does not know), and lists networks beside those there are; or does something of its own between two requests.

    with Between(change=…, beside=[…], before=…) as engine:     change(body) alters POST /networks/create's body in place; before(method, path) is called as each request comes, before it
                                                      is passed on, the path without the API's version
        engine.path                                   its socket
        engine.docker(folder)                         a `docker` that asks there: its path
        engine.asked                                  each (method, path) it passed on"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import socketserver
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

REAL = "/var/run/docker.sock"


class Unix(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("localhost", timeout=60)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(60)
        self.sock.connect(self.path)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class Between:
    def __init__(self, change=None, beside=(), before=lambda method, path: None):
        self.before = before
        self.change, self.beside, self.asked = change, {n["Id"]: n for n in beside}, []
        self.folder = Path(tempfile.mkdtemp(prefix="eng-", dir="/tmp"))
        self.path = str(self.folder / "docker.sock")

    def __enter__(self) -> "Between":
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.headers.get("Transfer-Encoding") == "chunked":
                    body = b""
                    while size := int(self.rfile.readline().strip() or b"0", 16):
                        body += self.rfile.read(size)
                        self.rfile.readline()
                    self.rfile.readline()
                outer.asked.append((self.command, self.path))
                status, kind, data = outer.answer(self.command, self.path, body, self.headers)
                self.send_response(status)
                self.send_header("Content-Type", kind or "application/json")
                self.send_header("Api-Version", "1.41")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
            do_GET = do_POST = do_DELETE = do_HEAD = do_PUT = handle_any

            def address_string(self):
                return "unix"

            def log_message(self, *_):
                pass
        self.server = Server(self.path, Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def docker(self) -> str:
        """A `docker` whose engine this is."""
        file = self.folder / "docker"
        file.write_text(f'#!/bin/sh\nexport DOCKER_HOST=unix://{self.path}\nexec "{shutil.which("docker")}" "$@"\n')
        file.chmod(0o755)
        return str(file)

    def answer(self, method: str, path: str, body: bytes, headers) -> tuple[int, str | None, bytes]:
        url = urllib.parse.urlsplit(path)
        what = re.sub(r"^/v[0-9.]+", "", url.path)
        self.before(method, what)
        if method == "POST" and what == "/networks/create" and self.change is not None:
            asked = json.loads(body)
            self.change(asked)
            body = json.dumps(asked).encode()
        if method == "GET" and (named := what.removeprefix("/networks/")) != what:
            found = next((n for n in self.beside.values() if named in (n["Id"], n["Name"])), None)
            if found is not None:
                return 200, None, json.dumps(found).encode()
        conn = Unix(REAL)
        conn.request(method, path, body or None, {k: v for k, v in headers.items() if k.lower() not in ("host", "transfer-encoding", "content-length", "connection")})
        said = conn.getresponse()
        data = said.read()
        conn.close()
        if method == "GET" and what == "/networks" and said.status == 200:
            data = json.dumps([*json.loads(data), *self.beside.values()]).encode()
        return said.status, said.getheader("Content-Type"), data


def network(n: int, owner: int, labels: dict | None = None) -> dict:
    """A network as Docker's API gives one, which is not there."""
    return {"Id": f"{n:064x}", "Name": f"cs-{owner}-claude-sandbox-none-{n}", "Created": "2026-12-24T00:00:00Z", "Scope": "local", "Driver": "bridge",
            "EnableIPv4": True, "EnableIPv6": False, "IPAM": {"Driver": "default", "Options": None, "Config": [
                {"Subnet": f"10.{64 + (n >> 12)}.{(n >> 4) & 255}.{(n & 15) << 4}/28"}]}, "Internal": True, "Attachable": False, "Ingress": False,
            "ConfigFrom": {"Network": ""}, "ConfigOnly": False, "Containers": {},
            "Options": {f"com.docker.network.bridge.gateway_mode_ipv{v}": "isolated" for v in (4, 6)},
            "Labels": {"claude-sandbox.owner": str(owner), **(labels or {})}}


ME = os.getuid()
