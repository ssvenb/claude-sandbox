"""An agent's sign-in container, played (REQUIREMENTS.md › Services › The sandbox service: SBX-57 to SBX-59; ARCHITECTURE.md › An agent's sign-in), for the tests of who asks for one: the job of the stack's executor, the
agent service, the pages. What the sandbox service makes of the request on a real Docker: test_stack_sign_in.py.

`agent_command`, the op of the sandbox service, as these tests pin it (the architecture names its fields; the encoding is `run_container`'s: every text of a program's or a file's is base64):

    args        {"command": [word, …], "env": {name: value}, "login": {"path": <below the container's home>, "data"?: base64}, "build": true | false}, asked as agent:<name>
    answers     {"ok": …}, then {"event": {"build": base64}} and {"event": {"out": base64}} each as it is printed, last {"event": {"exit": <status>, "login"?: base64}} and {"end": true};
                {"error": {kind, message}}, first or after events, where there is no image (SBX-59) or its build failed (SBX-58)
    takes       {"in": base64} lines

    Container(…)    what such a container does, by its command: `.asked` each request, {"args", "who", "said": what came in, "over": its connection has ended}
      .link         what its `signIn` prints first, in a sentence of its own; then it waits for a code: CODE leaves `.login` (bytes; None: nothing) and ends with `.status`, another is refused with status 1
      .signed(data) whether its `signedIn` takes that login file
      .shown        None; or the code that such a sign-in shows (AGT-93): it prints the link and that code, asks for none, and ends once `.typed`, an event, is set (the user typed it in at the page)
      .build        None: there is an image; a list of texts: what the build prints that comes first; `.fails` it fails then, with this message; `.go`, an event, is waited for before the build ends
    Alone(home, container)      the sandbox service's place taken by it: a service that has nothing else (a StandIn)
    Beside(home, container)     a relay before the real sandbox service of `home`, which answers `agent_command` itself and passes on every other: `.value`, the addresses a caller is to have to ask it
    signing(home, link)         the stack's executor of `home` asking such a relay: a context, the Container
    signs_in(home, agent, …)    a whole sign-in on the dashboard: when it had succeeded

The agent service's ops of a sign-in and of a login, as these tests pin them where the requirements leave them open:

    sign_in {"agent"}           a stream: {"building": text} while an image is built; then {"link": address}, the last event where the sign-in asks for a code (`"signInCode": "asked"`). Where it shows one
                                (`shown`): {"link": address, "code": the code}, and, once the command has ended and its login is kept, last {"signed_in": what failed of the after-sign-in hooks, "" for
                                nothing}, or {"error": …}; `sign_in_code` is of no use to it
    login_lock {}               a stream, the agent of a run's alone (AGS-13): {"ok": {"login": the login file's text, null for none, …}} once no other provider has the lock, which goes with the stream
    agent_login_put {"login"}   the refreshed login file's whole text kept in place of the one before (AGS-08), of whoever holds that lock; `refused` to any other
    Lock(home, identity)        a login_lock held: `.got()`, `.login`, `.let_go()`"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import socket
import threading
import time

from acceptance import sealed
from acceptance.services import ADDRESSES, AGENT, SANDBOX, Address, RunsExecutor, StandIn, Wire, addresses, address_of, ask, executors_of, greeted, token, until, value_of

CODE = "the-code"
LOGIN = json.dumps({"claudeAiOauth": {"accessToken": "of-the-new-login", "refreshToken": "r-new", "expiresAt": 4102444800000}}).encode()
JOBS = {"jobs": {"args": {"running": {"type": "array", "required": False}}, "stream": True, "callers": ["executor"]},
        "job": {"args": {"id": {"type": "string", "required": True}, "out": {"type": "string", "required": False}, "err": {"type": "string", "required": False}, "exit": {"type": "integer", "required": False},
                         "error": {"type": "object", "required": False}, "last": {"type": "boolean", "required": False}}, "stream": False, "callers": ["executor"]}}
OP = {"agent_command": {"args": {"command": {"type": "array", "required": True}, "env": {"type": "object", "required": False}, "login": {"type": "object", "required": True},
                                 "build": {"type": "boolean", "required": False}}, "stream": True, "tunnel": False, "callers": ["agent"]}}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Container:
    def __init__(self, link: str, login: bytes | None = LOGIN, status: int = 0, signed=lambda data: b"good" in data or b"of-the-new-login" in data, build: list | None = None, fails: str | None = None):
        self.link, self.login, self.status, self.signed, self.build, self.fails = link, login, status, signed, build, fails
        self.go = threading.Event()
        self.go.set()
        self.shown, self.typed = None, threading.Event()
        self.asked: list[dict] = []

    def of(self, what: str) -> list[dict]:
        """The requests whose command's last word is `what` (`login`, `status`)."""
        return [a for a in list(self.asked) if a["args"]["command"][-1] == what]

    def play(self, who: str, args: dict, send, lines) -> None:
        """One request answered: `send(dict)`, a line to the client; `lines`, those the client sends."""
        one = {"args": args, "who": who, "said": b"", "over": False}
        self.asked.append(one)

        def event(**what):
            send({"event": what})
        try:
            if self.build is not None and not args.get("build"):
                return send({"error": {"kind": "failed", "message": "there is no image of the agent's yet"}})
            send({"ok": {}})
            if self.build is not None:
                for text in self.build:
                    event(build=b64(text.encode()))
                self.go.wait(120)
                if self.fails is not None:
                    return send({"error": {"kind": "failed", "message": self.fails}})
                self.build = None  # there is one from now on
            if args["command"][-1] == "status":
                data = args["login"].get("data")
                event(exit=0 if data is not None and self.signed(base64.b64decode(data)) else 1)
            elif self.shown is not None:
                event(out=b64(f"\nTo authenticate, visit {self.link} and enter code {self.shown}\nWaiting for authorization...\n".encode()))
                while not self.typed.wait(0.1):
                    pass
                event(exit=self.status, **({} if self.login is None else {"login": b64(self.login)}))
            else:
                event(out=b64(f"If the browser didn't open, visit:\n\x1b]8;;{self.link}\x07{self.link}\x1b]8;;\x07\nPaste code here if prompted > ".encode()))
                while b"\n" not in one["said"]:
                    if not (line := lines.readline()):
                        return None
                    one["said"] += base64.b64decode(json.loads(line).get("in", ""))
                if one["said"].strip() == CODE.encode():
                    event(exit=self.status, **({} if self.login is None else {"login": b64(self.login)}))
                else:
                    event(out=b64(b"That code is not valid\n"))
                    event(exit=1)
            send({"end": True})
            return None
        finally:
            with contextlib.suppress(OSError, ValueError):
                while lines.readline():
                    pass
            one["over"] = True

    def ended(self, what: str, n: int = 0) -> bool:
        return self.of(what)[n]["over"]


class Alone(StandIn):
    def __init__(self, home, container: Container):
        super().__init__(home, SANDBOX[1], {**JOBS, **OP}, answer=lambda request: [{"ok": {}}] if request["op"] == "jobs" else {"ok": None})
        self.container = container

    def _serve(self, conn) -> None:
        with contextlib.suppress(OSError, ValueError), conn:
            named: list[str] = []
            line = sealed.server(conn, lambda identity: named.append(identity) or self.keys(identity))
            with line.makefile("rb") as f:
                while said := f.readline():
                    request = json.loads(said)
                    self.whose.append((named[-1], request))
                    if request["op"] == "agent_command":
                        self.heard.append(request)
                        return self.container.play(named[-1], request["args"], lambda one: line.sendall(json.dumps(one).encode() + b"\n"), f)
                    if not self._answered(line, conn, request):
                        return None
        return None


class Beside:
    def __init__(self, home, container: Container):
        self.home, self.container = home, container
        self.real = address_of(home, SANDBOX[1])
        self.server = socket.create_server(("127.0.0.1", 0))
        every = {**addresses(os.environ[ADDRESSES]), "sandbox": self.server.getsockname()}
        self.value = value_of({name: port for name, (_, port) in every.items()})
        self.conns: list = []

    def __enter__(self) -> "Beside":
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        for one in (self.server, *self.conns):
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):  # closed
            while True:
                conn, _ = self.server.accept()
                self.conns.append(conn)
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, plain) -> None:
        named: list[str] = []

        def key(identity: str) -> bytes:
            named.append(token(self.home, identity))
            return sealed.key(named[-1], "sandbox")
        with contextlib.suppress(OSError, ValueError), plain, sealed.server(plain, key) as conn, Wire(Address(self.real, "sandbox"), named[-1], timeout=None) as onward, conn.makefile("rb") as lines:
            line = lines.readline()
            onward.send(line)  # its hello, which names the ops the real one has
            hello = json.loads(onward.recv_raw())
            hello["ok"]["ops"].update(OP)
            conn.sendall(json.dumps(hello).encode() + b"\n")
            line = lines.readline()
            if not line:
                return
            request = json.loads(line)
            if request.get("op") == "agent_command":
                return self.container.play(named[-1].rpartition(".")[0], request["args"], lambda one: conn.sendall(json.dumps(one).encode() + b"\n"), lines)
            onward.send(line)

            def back():
                with contextlib.suppress(OSError, ValueError):
                    while said := onward.recv_raw():
                        conn.sendall(said)
                with contextlib.suppress(OSError):
                    plain.shutdown(socket.SHUT_RDWR)
            threading.Thread(target=back, daemon=True).start()
            while line := lines.readline():
                onward.send(line)


@contextlib.contextmanager
def signing(home, link: str):
    """The stack's executor of `home`, which runs, started again so that it asks a Beside for the containers of sign-ins (its container's own environment says where the services are, INST-90): the Container, played, whose link is `link`. Afterwards the executor is as it was: the web UI server has it read the settings (USR-19), to its last answer."""
    [executor] = [e for e in executors_of(home) if not isinstance(e, RunsExecutor)]
    container = Container(link)
    with Beside(home, container) as beside:
        before = executor.env.get(ADDRESSES)

        def again(where) -> None:
            """Started again, and back: a request that comes as its executor goes fails (JOB-07), so the sandbox service is asked for one until it is done."""
            executor.stop()
            executor.env.pop(ADDRESSES, None)
            executor.env.update({} if where is None else {ADDRESSES: where})
            executor.start()
            assert until(lambda: "ok" in ask(home, "settings", {"read": "projects"}, name=SANDBOX[1]), 30), f"the check itself: the stack's executor is not back: {executor.said()}"
        again(beside.value)
        try:
            yield container
        finally:
            container.go.set()
            again(before)


def said_of(home, agent: str) -> Wire:
    """`sign_in` asked for `agent` as the driver: the connection, its first answer taken."""
    w = greeted(address_of(home, AGENT[1]), token(home, "driver"), timeout=90)
    said = w.call("sign_in", {"agent": agent})
    assert isinstance(said, dict) and "ok" in said, f"AGS-11: `sign_in` of {agent} is answered {said}"
    return w


def event_of(w: Wire, name: str) -> dict:
    """The next event of a sign-in that has `name`."""
    while (said := w.recv()) is not None:
        assert "error" not in said, f"AGS-11: the sign-in ended with {said}"
        if name in (said.get("event") or {}):
            return said["event"]
    raise AssertionError(f"AGS-11: the sign-in ended without its {name}")


def signs_in(home, agent: str, login: bytes | str, code: str | None = None) -> float:
    """The user signs in to `agent` anew on the dashboard, which leaves `login`; `code`: the one that its sign-in shows, where it shows one. When it had succeeded (time.monotonic())."""
    with signing(home, "https://sign.in.example/device") as container:
        container.login, container.shown = login.encode() if isinstance(login, str) else login, code
        with said_of(home, agent) as w:
            if code is not None:
                link = event_of(w, "link")
                assert link.get("code") == code, f"WEB-344: the sign-in's code is not handed on: {link}"
                container.typed.set()
                event_of(w, "signed_in")
            else:
                event_of(w, "link")
                said = ask(home, "sign_in_code", {"agent": agent, "code": CODE}, name=AGENT[1])
                assert said == {"ok": ""}, f"USR-23: the sign-in has failed: {said}"
        return time.monotonic()


class Lock(threading.Thread):
    """`login_lock` as the agent of a run: `.first` its answer, None while there is none."""

    def __init__(self, home, identity: str):
        super().__init__(daemon=True)
        self.first = None
        self.wire = greeted(address_of(home, AGENT[1]), token(home, identity), 60)
        self.wire.send(self.wire.request("login_lock", {}))
        self.start()

    def run(self):
        try:
            self.first = self.wire.recv()
        except (OSError, ValueError, AssertionError) as e:
            self.first = {"lost": str(e)}

    def got(self, within: float = 30) -> "Lock":
        assert until(lambda: self.first is not None, within, 0.02), "AGS-13: no answer to login_lock"
        assert isinstance(self.first.get("ok"), dict) and "login" in self.first["ok"], f"AGS-13: login_lock is answered {self.first}, not the login as it is"
        return self

    @property
    def login(self) -> str | None:
        return self.first["ok"]["login"]

    def let_go(self) -> None:
        self.wire.close()


def put_login(home, identity: str, text: str) -> dict:
    """`agent_login_put` as the agent of a run: its answer."""
    return ask(home, "agent_login_put", {"login": text}, identity, AGENT[1])
