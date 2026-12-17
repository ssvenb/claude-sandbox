"""The credential proxy (REQUIREMENTS.md › Services › The credential proxy, CPX-01..CPX-05) as its
acceptance tests reach it: its daemon on the service interface (acceptance/services.py's Daemon, its
folder `credproxy` in src/services/, its directory `credproxy`), a run opened on it by the driver
(`open_run`), and a route set served for the run (`serve`) by a plugin or the agent of the run, as
`plugin:<name>@<run>` or `agent:<name>@<run>`; then HTTP requests over the route set's unix sockets
(its data plane stays HTTP, UPX-03).

The wire, as these tests take it from the requirements (CPX-01, CPX-02):

    serve  {name, routes, env}    a route set `name` (/run/credential-proxy/<name> in the run's
                                  containers), `routes` as credential_proxy_serve takes them, `env`
                                  the environment of the run that serves it
    stop   {name}                 the route set no longer served

A route set's sockets are looked for where CPX-01 puts them: in the service's directory
($HOME/.local/state/claude-sandbox/credproxy), those a `serve` made (`<route>.sock`, the files that
were not there before it)."""
from __future__ import annotations

import http.client
import os
import socket
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from acceptance.services import CREDPROXY, Wire, manifest, manifest_file, socket_of, state_dir, token

SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}
NAME = CREDPROXY[1]  # the credential proxy's directory (SVC-10)


def missing() -> str:
    return f"SVC-02: {manifest_file(CREDPROXY[0])} is missing: no credential proxy on the service interface"


def has_service(root=None) -> bool:
    return manifest(CREDPROXY[0], *(() if root is None else (root,))) is not None


def call(home, service: str, op: str, args: dict, identity: str | None = None):
    """One request to `service`'s daemon in `home` (hello first), as `identity` or the driver."""
    with Wire(socket_of(home, service), token(home, identity) if identity else None) as w:
        said = w.call("hello")
        assert isinstance(said, dict) and "ok" in said, f"SVC-15: hello answered {said}"
        return w.call(op, args)


def declared(home, service: str, op: str) -> dict:
    with Wire(socket_of(home, service)) as w:
        said = w.call("hello")
    assert isinstance(said, dict) and isinstance(said.get("ok"), dict), f"SVC-15: hello answered {said}"
    ops = said["ok"].get("ops") or {}
    assert op in ops, f"the {service} service has no op {op}: {sorted(ops)}"
    return ops[op]


def fill(home, service: str, op: str, args: dict) -> dict:
    """`args`, and a value of its declared type for each further arg `op` requires."""
    more = {n: SAMPLE[a["type"]] for n, a in (declared(home, service, op).get("args") or {}).items()
            if a.get("required") and n not in args}
    return {**more, **args}


def ok(said, what=""):
    assert isinstance(said, dict) and set(said) == {"ok"}, f"{what}: {said}"
    return said["ok"]


def open_run(home, run: str, env: dict, service: str = NAME, pid: int | None = None):
    """open_run as the driver (SVC-34): the run's id, its process (this one unless named), its environment."""
    args = fill(home, service, "open_run", {"run": run, "pid": pid or os.getpid(), "env": env})
    return ok(call(home, service, "open_run", args), f"open_run {run} on {service}")


def close_run(home, run: str, service: str = NAME):
    return ok(call(home, service, "close_run", fill(home, service, "close_run", {"run": run})), f"close_run {run}")


def sockets(home) -> set[Path]:
    """Every socket in the credential proxy's directory but its daemon's own."""
    found = set()
    for root, _dirs, files in os.walk(state_dir(home, NAME)):
        for f in files:
            p = Path(root) / f
            if p.is_socket() and p != socket_of(home, NAME):
                found.add(p)
    return found


def serve(home, identity: str, name: str, routes: list, env: dict):
    """`serve` as `identity`: (its answer, the sockets it made: {route name: [paths]})."""
    before = sockets(home)
    said = call(home, NAME, "serve", fill(home, NAME, "serve", {"name": name, "routes": routes, "env": env}), identity)
    made: dict = {}
    for p in sorted(sockets(home) - before):
        made.setdefault(p.name.removesuffix(".sock"), []).append(p)
    return said, made


def served(home, identity: str, name: str, routes: list, env: dict) -> dict:
    """`serve` answered: {route name: its sandbox socket}, each made in the service's directory."""
    said, made = serve(home, identity, name, routes, env)
    ok(said, f"CPX-01: serve {name} as {identity}")
    missing_ = [r["name"] for r in routes if r["name"] not in made]
    assert not missing_, f"CPX-01: no socket of {missing_} in {state_dir(home, NAME)} after serve: {made}"
    return {n: next((p for p in ps if p.parent.name == "sandbox"), ps[0]) for n, ps in made.items()}


# --- HTTP over a route's socket ------------------------------------------------------------------------

@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes


def request(sock: Path, method: str = "GET", path: str = "/", body: bytes | None = None,
            headers: dict | None = None, timeout: float = 60) -> Answer:
    """One request over the socket (a short link to its folder: AF_UNIX paths are capped near 108 bytes)."""
    import tempfile
    link = Path(tempfile.mkdtemp(prefix="cp-", dir="/tmp")) / "d"
    link.symlink_to(Path(sock).parent)
    conn = http.client.HTTPConnection("127.0.0.1", timeout=timeout)
    try:
        s = socket.socket(socket.AF_UNIX)
        conn.sock = s
        s.settimeout(timeout)
        s.connect(str(link / Path(sock).name))
        conn.request(method, path, body=body, headers={"Host": "127.0.0.1:18080", **(headers or {})})
        resp = conn.getresponse()
        return Answer(resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read())
    finally:
        conn.close()
        link.unlink()
        link.parent.rmdir()


class Upstream(ThreadingHTTPServer):
    """An upstream of the test's on 127.0.0.1: records each request (`seen`), answers 200 `answer`.
    Also a plain HTTP proxy: a request with an absolute target is recorded with the host it names."""
    daemon_threads = True

    def __init__(self, answer: bytes = b"{}"):
        self.seen: list[dict] = []
        self.answer = answer
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def close(self):
        self.shutdown()
        self.server_close()
        self.thread.join(5)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            host = self.path.split("/")[2] if self.path.startswith("http://") else None
            self.server.seen.append({"method": self.command, "path": self.path, "absolute_host": host, "body": body,
                                     "headers": {k.lower(): v for k, v in self.headers.items()}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(self.server.answer)))
            self.end_headers()
            self.wfile.write(self.server.answer)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _any
