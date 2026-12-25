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

from acceptance import services
from acceptance.services import CREDPROXY, Wire, address_of, ask, manifest, manifest_file, state_dir, token

SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}
NAME = CREDPROXY[1]  # the credential proxy's directory (SVC-10)


def missing() -> str:
    return f"SVC-02: {manifest_file(CREDPROXY[0])} is missing: no credential proxy on the service interface"


def has_service(root=None) -> bool:
    return manifest(CREDPROXY[0], *(() if root is None else (root,))) is not None


def call(home, service: str, op: str, args: dict, identity: str | None = None):
    """One request to `service`'s daemon in `home` (hello first), as `identity` or the driver."""
    return ask(home, op, args, identity, service)


def declared(home, service: str, op: str) -> dict:
    with Wire(address_of(home, service), token(home, "driver")) as w:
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


def open_run(home, run: str, env: dict, service: str = NAME, entries=()):
    """open_run as the driver (SVC-34), the run held open from then on as its process holds it (SVC-76); on the credential proxy with `entries`, the names of the
    authentications the run's configuration names, which its routes alone may name (`user.entries`: CPX-09)."""
    return ok(services.open_run(home, run, env, service, **({"user": {"entries": list(entries)}} if service == NAME else {})), f"open_run {run} on {service}")


def entries_of(routes: list) -> list:
    """The authentications the routes name: as `auth.credential`, or in their provider's options."""
    auths = [r.get("auth") or {} for r in routes]
    return list(dict.fromkeys(n for a in auths for n in (a.get("credential"), (a.get("options") or {}).get("credential")) if n))


def close_run(home, run: str, service: str = NAME):
    return ok(services.close_run(home, run, service), f"close_run {run}")


def sockets(home) -> set[Path]:
    """Every socket in the credential proxy's directory."""
    found = set()
    for root, _dirs, files in os.walk(state_dir(home, NAME)):
        for f in files:
            p = Path(root) / f
            if p.is_socket():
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


class Proxy:
    """The credential proxy's daemon (its unit's, answering in the run's HOME: acceptance/services.py's autouse fixture, with the user's
    executor beside it), serving an agent's `routes` (each sent to `upstream`) for a run
    opened on it, on the agent service (whose agent's provider has it read and write the user's login, AGS-08, AGS-13) and
    on the sandbox service (which else refuses the run's executor for good, JOB-13), as the agent `agent` of that run serves them (`serve`, CPX-01), with the
    run's `env`. `.request(route, method, path)` a request of the container's: (status, body); `.stop()` the run over."""

    def __init__(self, home: Path, run: str, agent: str, routes: list, upstream, env: dict):
        assert has_service(), missing()
        assert services.has_executor(), f"JOB-01, CPX-03: no job executor ({services.EXECUTOR}) to run the provider's job"
        self.home, self.run = home, run
        for r in routes:
            r["upstream"] = upstream.url
        ok(services.open_run(home, run, env, services.AGENT[1], **services.agent_files(home, *[(Path(home) / f".{agent}", "directory", [])] if agent != "claude" else [])), "open_run on the agent service")
        open_run(home, run, env, entries=entries_of(routes))
        ok(services.open_run(home, run, env, services.SANDBOX[1], agent=agent, plugins=[]), "open_run on the sandbox service")
        # The run's job executor, which the sandbox service starts where open_run names its command (JOB-02): it does not here.
        self.executor = services.RunsExecutor(home, run, env).start()
        self.sockets = served(home, f"agent:{agent}@{run}", agent, routes, env)

    @property
    def said(self) -> str:
        return ""

    def request(self, route: str, method: str, path: str, body: bytes = b"{}", headers=None, timeout=60):
        got = request(self.sockets[route], method, path, body, {"Content-Type": "application/json", **(headers or {})}, timeout)
        return got.status, got.body

    def stop(self):
        self.executor.stop()
        for service in (NAME, services.AGENT[1], services.SANDBOX[1]):
            try:
                close_run(self.home, self.run, service)
            except (OSError, AssertionError):
                pass


class Upstream(ThreadingHTTPServer):
    """An upstream of the test's, at an address of this machine that is not loopback's, which no service in a container reaches (CPX-10): records each request (`seen`), answers 200 `answer`.
    Also a plain HTTP proxy: a request with an absolute target is recorded with the host it names."""
    daemon_threads = True

    def __init__(self, answer: bytes = b"{}"):
        self.seen: list[dict] = []
        self.answer = answer
        super().__init__((services.reachable(), 0), self.Handler)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return "http://%s:%s" % self.server_address[:2]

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
