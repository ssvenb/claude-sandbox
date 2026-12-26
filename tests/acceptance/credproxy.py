"""The credential proxy (REQUIREMENTS.md › Services › The credential proxy, CPX-01..CPX-10) as its
acceptance tests reach it: its daemon on the service interface (acceptance/services.py's Daemon, its
folder `credproxy` in src/services/, its directory `credproxy`), a run opened on it by the driver
(`open_run`), and a route set served for the run (`serve`) by a plugin or the agent of the run, as
`plugin:<name>@<run>` or `agent:<name>@<run>`; then HTTP requests on its routes, each connection a tunnel
(SVC-87) of a container of the run's, made with that container's key (CPX-07).

The wire, as these tests take it from the requirements and ARCHITECTURE.md's table of the services' ops:

    serve  {name, routes, env}    a route set `name`, `routes` as credential_proxy_serve takes them, `env`
                                  the environment of the run that serves it; its answer: for each kind of
                                  container (`sandbox`, `siblings`) its routes, [{name, port, brief}]
    stop   {name}                 the route set no longer served
    tunnel {name, route}          a run's agent container's (container@<run>) and one's beside it (sibling@<run>):
                                  null, then the bytes of HTTP on that route, both ways

    Door                          a route as a container of the run has it: .tunnel() a connection on it, .ask() the tunnel's
                                  answer alone, .on(wire) the same on a connection that is there; request(door, …) one HTTP request
    Closed                        an OSError: the proxy refused the tunnel; .kind, .message
    Forwarding                    the container side (src/services/credproxy/container), as a container has it: what listens on the
                                  routes' loopback ports and carries each connection there over a tunnel (CPX-08)"""
from __future__ import annotations

import contextlib
import http.client
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from support.harness import REPO

from acceptance import services
from acceptance.services import ADDRESSES, CREDPROXY, Wire, address_of, ask, greeted, manifest, manifest_file, shown, token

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


# --- a route, and a tunnel to it ------------------------------------------------------------------------

class Closed(OSError):
    """The credential proxy refused a tunnel: no connection to the route is to be had."""

    def __init__(self, error: dict):
        super().__init__(f"{error.get('kind')}: {error.get('message')}")
        self.kind, self.message = error.get("kind"), str(error.get("message"))


@dataclass(frozen=True)
class Door:
    """The route `route` of the run `run`'s route set `name`, as the run's agent's container has it, or, `who` being `sibling`, one beside that."""
    home: Path
    run: str
    name: str
    route: str
    who: str = "container"

    def but(self, **other) -> "Door":
        return replace(self, **other)

    @property
    def identity(self) -> str:
        return f"{self.who}@{self.run}"

    def wire(self, timeout: float | None = 60) -> Wire:
        """A connection of that container's to the credential proxy, hello said."""
        return greeted(address_of(self.home, NAME), token(self.home, self.identity), timeout)

    def on(self, wire: Wire) -> "Tunnel":
        """The tunnel to this route asked for on a connection that is there: the Tunnel, or Closed, on which the connection is as it was."""
        said = wire.call("tunnel", {"name": self.name, "route": self.route})
        assert isinstance(said, dict) and set(said) in ({"ok"}, {"error"}), f"SVC-87, SVC-14: `tunnel` answered {said}"
        if "error" in said:
            assert said["error"].get("kind") != "unknown_op", f"CPX-07, SVC-87: the credential proxy has no op `tunnel`, by which a container of a run reaches a route: {said}"
            raise Closed(said["error"])
        return Tunnel(wire)

    def tunnel(self, timeout: float | None = 60) -> "Tunnel":
        wire = self.wire(timeout)
        try:
            return self.on(wire)
        except BaseException:
            wire.close()
            raise

    def ask(self) -> dict:
        """What `tunnel` was answered: {"ok": …} or {"error": {"kind", "message"}}; the connection is ended."""
        try:
            self.tunnel().close()
            return {"ok": None}
        except Closed as e:
            return {"error": {"kind": e.kind, "message": e.message}}


class Tunnel:
    """A connection to a service from a tunnel op's answer on, in a socket's place: what is sent and read are the tunnel's bytes as they are. `.end()`:
    nothing more is sent, what comes is still read."""

    def __init__(self, wire: Wire):
        self.wire = wire

    def sendall(self, data) -> None:
        self.wire.sock.sendall(data)

    def recv(self, size: int = 1 << 16) -> bytes:
        return self.wire.file.read1(size)  # through the reader the answer's line was read with: it may hold what came behind it

    def rest(self) -> bytes:
        """All that comes until the other side ends."""
        return b"".join(iter(self.recv, b""))

    def end(self) -> None:
        self.wire.sock.end()

    def makefile(self, mode: str = "rb"):
        outer = self

        class Raw(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, into):
                data = outer.recv(len(into))
                into[:len(data)] = data
                return len(data)
        return io.BufferedReader(Raw())

    def settimeout(self, seconds: float | None) -> None:
        self.wire.sock.settimeout(seconds)

    def close(self) -> None:
        self.wire.close()

    def __enter__(self) -> "Tunnel":
        return self

    def __exit__(self, *_) -> None:
        self.close()


def kinds(route: dict) -> tuple:
    """Whose containers' a route is (UPX-10), as callers of the credential proxy (CPX-07)."""
    return {"sandbox": ("container",), "siblings": ("sibling",)}.get(route.get("containers"), ("container", "sibling"))


def serve(home, identity: str, name: str, routes: list, env: dict):
    """`serve` as `identity`: (its answer, {route name: a Door}, of each of the routes that a container of the run has a tunnel to from then on)."""
    run = identity.rpartition("@")[2]
    said = call(home, NAME, "serve", fill(home, NAME, "serve", {"name": name, "routes": routes, "env": env}), identity)
    made = {}
    for r in routes:
        doors = [Door(Path(home), run, name, r["name"], who) for who in ("container", "sibling")]
        if found := [d for d in doors if "ok" in d.ask()]:
            made[r["name"]] = found[0]
    return said, made


def served(home, identity: str, name: str, routes: list, env: dict) -> dict:
    """`serve` answered: {route name: its Door, the agent's container's where the route is for that}."""
    said = call(home, NAME, "serve", fill(home, NAME, "serve", {"name": name, "routes": routes, "env": env}), identity)
    ok(said, f"CPX-01: serve {name} as {identity}")
    return {r["name"]: Door(Path(home), identity.rpartition("@")[2], name, r["name"], kinds(r)[0]) for r in routes}


# --- HTTP on a route ----------------------------------------------------------------------------------------

@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes


def request(door: Door, method: str = "GET", path: str = "/", body: bytes | None = None,
            headers: dict | None = None, timeout: float = 60) -> Answer:
    """One request on the route, over a tunnel of its own."""
    with door.tunnel(timeout) as tunnel:
        return exchange(tunnel, method, path, body, headers)


def exchange(tunnel, method: str = "GET", path: str = "/", body: bytes | None = None, headers: dict | None = None) -> Answer:
    """One request over a tunnel that is open, which stays open."""
    conn = http.client.HTTPConnection("127.0.0.1")
    conn.sock = tunnel
    conn.auto_open = 0
    conn.request(method, path, body=body, headers={"Host": "127.0.0.1:18080", **(headers or {})})
    resp = conn.getresponse()
    return Answer(resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read())


# --- the container's side -------------------------------------------------------------------------------------

class Forwarding:
    """The credential proxy's container side as a container of the run has it (`who`: container or sibling), its programs run on this machine:
    `credential_proxy_forward` of src/services/credproxy/container/credential-proxy.sh, which each container's boot calls, with the container's token at
    /run/claude-sandbox/token, the credential proxy's address in CLAUDE_SANDBOX_SERVICES (SBX-36) and each route set's file
    /run/credential-proxy/<set>/routes, `sets` ({set: its text}, a line `<port> <route> <brief>` for each route). Where the two places are is said in
    variables here, as neither is a test's to write: SANDBOX_HANDED (as delegation_service.py's Container has it) and CREDENTIAL_PROXY_ROOT.
    `.done`: that boot, finished; `.ok()`: it ended well, and something listens at each route's port; `.log()`: what the program behind the ports wrote since. Used as a context."""

    def __init__(self, home, run: str, sets: dict, who: str = "container", **env):
        self.folder = Path(tempfile.mkdtemp(prefix="fw-", dir="/tmp"))
        handed, root, own = (self.folder / n for n in ("handed", "routes", "home"))
        for folder in (handed, root, own, *(root / name for name in sets)):
            folder.mkdir(mode=0o700)
        (handed / "token").write_text(token(home, f"{who}@{run}"))
        (handed / "token").chmod(0o600)
        for name, text in sets.items():
            (root / name / "routes").write_text(text)
        self.routes = [(int(port), route, brief) for text in sets.values() for port, route, brief in map(str.split, text.splitlines())]
        self.mark = f"SANDBOX_HANDED={handed}"
        kept = {k: v for k, v in os.environ.items() if k not in ("SANDBOX_SERVICE_TOKEN", "CLAUDE_SANDBOX_LOG")}
        env = {**kept, "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}", "HOME": str(own), "SANDBOX_LIB": str(REPO / "src"), "SANDBOX_HANDED": str(handed),
               "CREDENTIAL_PROXY_ROOT": str(root), ADDRESSES: f"{NAME}={shown(address_of(home, NAME))}", **env}
        self.done = subprocess.run(["sh", "-ec", '. "$SANDBOX_LIB/services/credproxy/container/credential-proxy.sh"\ncredential_proxy_forward'], env=env, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=60)

    def ok(self) -> "Forwarding":
        assert self.done.returncode == 0, f"CPX-08: credential_proxy_forward ended with {self.done.returncode}: {self.done.stdout}{self.done.stderr}"
        # Looked up, not connected to: a connection would come to the credential proxy as a tunnel of nobody's.
        # And only what its own programs listen at: another program of the machine may have the same port number.
        held = set()
        for fd in (fd for pid in self.processes() for fd in Path(f"/proc/{pid}/fd").glob("*")):
            with contextlib.suppress(OSError):
                held.add(os.readlink(fd))
        there = {int(w[1].rpartition(":")[2], 16) for w in map(str.split, Path("/proc/net/tcp").read_text().splitlines()[1:]) if w[3] == "0A" and f"socket:[{w[9]}]" in held}
        for port, name, _ in self.routes:
            assert port in there, f"CPX-08: with a token, the credential proxy's address and the routes' file, nothing listens at port {port} for the route {name}: {self.done.stdout}{self.done.stderr}"
        return self

    def log(self) -> str:
        file = self.folder / "home/.cache/credential-proxy.log"
        return file.read_text(errors="replace") if file.exists() else ""

    def processes(self) -> list[int]:
        """What of it still runs."""
        found = []
        for file in Path("/proc").glob("[0-9]*/environ"):
            with contextlib.suppress(OSError):
                if self.mark.encode() in file.read_bytes().split(b"\0") and services.alive(int(file.parent.name)):
                    found.append(int(file.parent.name))
        return found

    def __enter__(self) -> "Forwarding":
        return self

    def __exit__(self, *_) -> None:
        for pid in self.processes():
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        shutil.rmtree(self.folder, ignore_errors=True)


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
        self.doors = served(home, f"agent:{agent}@{run}", agent, routes, env)

    @property
    def said(self) -> str:
        return ""

    def request(self, route: str, method: str, path: str, body: bytes = b"{}", headers=None, timeout=60):
        got = request(self.doors[route], method, path, body, {"Content-Type": "application/json", **(headers or {})}, timeout)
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
