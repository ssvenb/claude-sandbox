"""Layer 4, the service interface's client half (REQUIREMENTS.md › Services › The client half): the one way
the sandbox's code reaches a service (SVC-47), the standard library alone.

    client = Client("credentials", token)     token: the caller's (SVC-25); None for the driver
    client.call("put", name="vm-key", data="…")   the op's result, or Error (.kind, .message)

Each call is a connection of its own: hello first, whose ops are checked against the call before
anything else is sent (SVC-49), then the request and its answer. A service that does not answer at
its socket within 10 s of the first try fails the call, naming the service and its systemd user unit;
the client never starts a daemon itself (SVC-08). Each service offers typed wrappers on it, a
function per op (SVC-48: the modules beside this one).

    token = sign(identity)                    a caller's token, under the user's service key: what the
                                              driver interface hands each plugin's and agent's code
"""
from __future__ import annotations

import errno
import json
import os
import socket
import time
from pathlib import Path

from services.interface import wire
from services.interface.wire import RUN_ID, TOKEN_VARIABLE, Error  # noqa: F401  what a caller checks a run's id with, and finds its token in

WAIT = 10.0  # seconds a service has to answer at its socket from the first try (SVC-08)
TIMEOUT = 600.0  # seconds a call's answer may take, at most
SERVICES = Path(wire.__file__).resolve().parents[1]  # each service's folder, with its service.json


def unit(service: str) -> str:
    """The service's systemd user unit (its service.json's name, SVC-02; the folder of a service whose
    name has a '-' has a '_' there: plugin-data's is plugin_data)."""
    try:
        return str(json.loads((SERVICES / service.replace("-", "_") / "service.json").read_text())["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return f"claude-sandbox-{service}.service"


class Unreachable(Error):
    """The service does not answer at its socket (SVC-08), or hung up on a call without an answer (it
    went: a stop or restart of its unit): its kind failed. A call that waits on it may ask it again."""


def unreachable(service: str, why: str = "") -> Error:
    """SVC-08: the service does not answer, its unit named."""
    name = unit(service)
    return Unreachable("failed", f"the {service} service does not answer at {wire.directory(service) / wire.SOCKET}"
                           f"{f' ({why})' if why else ''}: see systemctl --user status {name}")


def sign(identity: str, env=None) -> str:
    """The token of the caller `identity` under the user's service key (SVC-29)."""
    file = wire.key_file(env)
    try:
        key = file.read_bytes()
    except OSError as e:
        raise Error("failed", f"no service key at {file} ({e.strerror}): run ./install.sh") from None
    if not key:
        raise Error("failed", f"the service key {file} is empty: run ./install.sh")
    return wire.sign(identity, key)


def own_token(env=None) -> str | None:
    """The token this process was handed (SVC-32): SANDBOX_SERVICE_TOKEN, else none."""
    env = os.environ if env is None else env
    return env.get(wire.TOKEN_VARIABLE) or None


def _typed(value, kind: str) -> bool:
    if isinstance(value, bool) and kind in ("integer", "number"):
        return False
    return isinstance(value, wire.TYPES.get(kind, ()))


class Client:
    """Service `service` as the caller `token` names (None: the driver), in `env`'s HOME."""

    def __init__(self, service: str, token: str | None = None, env=None, wait: float = WAIT, timeout: float = TIMEOUT):
        self.service, self.token, self.wait, self.timeout = service, token, wait, timeout
        self.env = dict(os.environ if env is None else env)
        self.folder: Path | None = None  # its directory, where not its own under the env's HOME (SVC-10)

    def _dial(self) -> socket.socket:
        """The service's socket, through its folder's descriptor (a path in an AF_UNIX address is at
        most 108 bytes), tried for `wait` seconds (SVC-08)."""
        folder = self.folder or wire.directory(self.service, self.env)
        deadline = time.monotonic() + self.wait
        why = ""
        while True:
            conn = socket.socket(socket.AF_UNIX)
            try:
                fd = os.open(folder, os.O_PATH | os.O_DIRECTORY)
                try:
                    conn.settimeout(self.wait)
                    conn.connect(f"/proc/self/fd/{fd}/{wire.SOCKET}")
                finally:
                    os.close(fd)
                conn.settimeout(self.timeout)
                return conn
            except OSError as e:
                conn.close()
                why = e.strerror or str(e)
                if e.errno not in (errno.ENOENT, errno.ECONNREFUSED, errno.EAGAIN, errno.ENOTDIR, errno.ETIMEDOUT, None):
                    raise unreachable(self.service, why) from None
            if time.monotonic() >= deadline:
                raise unreachable(self.service, why)
            time.sleep(0.2)

    @staticmethod
    def _answer(reader, what: str, fds: list | None = None):
        """The next answer's result (Error where it is one); the descriptors that came with it added
        to `fds` where given, closed otherwise."""
        if isinstance(reader, wire.Lines):
            line, came = reader.readline()
            if fds is not None:
                fds += came
            else:
                for fd in came:
                    wire.close_fd(fd)
        else:
            line = reader.readline()
        if not line:  # it went as it was asked (a stop or restart of its unit): as one that does not answer
            raise Unreachable("failed", f"{what}: the service hung up without an answer")
        try:
            said = wire.decode(line)
        except (ValueError, UnicodeDecodeError):
            raise Error("failed", f"{what}: the service's answer is not JSON") from None
        if isinstance(said, dict) and "ok" in said:
            return said["ok"]
        err = said.get("error") if isinstance(said, dict) else None
        if isinstance(err, dict):
            raise Error(str(err.get("kind")), str(err.get("message")))
        raise Error("failed", f"{what}: the service's answer is of no form the wire gives: {line[:200]!r}")

    def hello(self) -> dict:
        conn = self._dial()
        with conn, conn.makefile("rb") as reader:
            conn.sendall(wire.encode({"v": wire.VERSION, "op": "hello", "args": {}}))
            return self._answer(reader, f"the {self.service} service's hello")

    def _request(self, conn, reader, op: str, args: dict, fds=()) -> None:
        """Hello, the op checked against it (SVC-49), then the request, `fds` handed with it."""
        conn.sendall(wire.encode({"v": wire.VERSION, "op": "hello", "args": {}}))
        said = self._answer(reader, f"the {self.service} service's hello")
        self.check(said, op, args)
        request = {"v": wire.VERSION, "op": op, "args": args}
        if self.token is not None:
            request["token"] = self.token
        wire.send(conn, request, fds)

    def call(self, op: str, /, **args):
        """Op `op` with `args` (None: left out): its result. Error with the service's kind and
        message where it refused or failed; before anything is sent, where its hello does not list
        the op with those args (SVC-49)."""
        return self.exchange(op, args)[0]

    def exchange(self, op: str, args: dict, fds=()) -> tuple:
        """As call(), `fds` handed with the request: (its result, the descriptors handed with the
        answer: the caller's to close)."""
        args = {k: v for k, v in args.items() if v is not None}
        conn = self._dial()
        received: list = []
        try:
            with conn:
                reader = wire.Lines(conn)
                try:
                    self._request(conn, reader, op, args, fds)
                    return self._answer(reader, f"the {self.service} service's {op}", received), received
                finally:
                    reader.close_fds()  # what came with no answer of its own
        except BaseException as e:
            for fd in received:
                wire.close_fd(fd)
            if isinstance(e, socket.timeout):
                raise Error("timeout", f"the {self.service} service did not answer {op} within {self.timeout:g} s") from None
            if isinstance(e, OSError):  # the connection broke: the service went (Unreachable)
                raise Unreachable("failed", f"the {self.service} service's {op}: {e.strerror or e}") from None
            raise

    def stream(self, op: str, /, **args) -> "Stream":
        """Stream op `op` (SVC-17): its snapshot read (Error where it refused), the rest to come
        from the Stream."""
        args = {k: v for k, v in args.items() if v is not None}
        conn = self._dial()
        reader = wire.Lines(conn)
        try:
            conn.settimeout(None)
            self._request(conn, reader, op, args)
            first = self._answer(reader, f"the {self.service} service's {op}")
        except BaseException as e:
            reader.close_fds()
            conn.close()
            if isinstance(e, OSError):
                raise Error("failed", f"the {self.service} service's {op}: {e.strerror or e}") from None
            raise
        return Stream(conn, reader, first)

    def check(self, hello, op: str, args: dict) -> None:
        """SVC-49: the op is among those hello lists, with these args (each it takes, of its type;
        each it requires given)."""
        ops = hello.get("ops") if isinstance(hello, dict) else None
        found = ops.get(op) if isinstance(ops, dict) else None
        if not isinstance(found, dict):
            raise Error("failed", f"the {self.service} service has no op {op} (its hello does not list it): "
                                  f"it is of another version than this checkout; restart {unit(self.service)}")
        declared = found.get("args") or {}
        wrong = [a for a, v in args.items() if a not in declared or not _typed(v, declared[a].get("type"))]
        wrong += [a for a, d in declared.items() if d.get("required") and a not in args]
        if wrong:
            raise Error("failed", f"the {self.service} service's op {op} takes other args than this checkout's "
                                  f"({', '.join(sorted(set(wrong)))}): restart {unit(self.service)}")


class Stream:
    """A stream op's answer (SVC-17): iterated, {"ok": snapshot} first, then {"event": change} each,
    then {"end": true} where the service ended it; it stops where the connection ends without one
    (the daemon went). send() writes a line of the client's own to a stream that takes them (a
    terminal's keys): whether it went."""

    def __init__(self, conn, reader, first):
        self.conn, self.reader, self.first = conn, reader, first

    def send(self, value) -> bool:
        try:
            self.conn.sendall(wire.encode(value))
            return True
        except OSError:
            return False

    def __iter__(self):
        yield {"ok": self.first}
        try:
            while True:
                line, fds = self.reader.readline()
                for fd in fds:
                    wire.close_fd(fd)
                if not line:
                    return
                said = wire.decode(line)
                yield said
                if isinstance(said, dict) and ("end" in said or "error" in said):
                    return
        except (OSError, ValueError, UnicodeDecodeError):  # the daemon went: whoever reads says what that means
            return
        finally:
            self.close()

    def close(self) -> None:
        """The connection closed, and any descriptor that came on it unread: whether it was iterated to
        its end or not (a stream dropped half-read closes as it is collected, __del__)."""
        self.reader.close_fds()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:  # noqa: BLE001 - closed already, or as the interpreter ends
            pass
