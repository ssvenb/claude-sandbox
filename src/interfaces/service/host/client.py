"""Layer 4, the service interface's client half (REQUIREMENTS.md › Services › The client half): the one way
the sandbox's code reaches a service (SVC-47), the standard library alone.

    client = Client("credentials", token)     token: the caller's (SVC-25); None for the driver, whose own
                                              it was handed (hold), or reads from its container's file (SEC-124)
    client.call("put", name="vm-key", data="…")   the op's result, or Error (.kind, .message)
    with client.line() as line: line.call(…)  several requests on one connection, in their order

Each call is a connection of its own to the service's address (SVC-71), sealed with the key the caller's token gives
there, by which the service proves that it is the user's (SEC-97, SEC-98): hello first, whose ops are checked against
the call (SVC-49), then the request and its answer. A service that does not answer there within 10 s of the first try (30 s from a run's containers) fails the call,
naming the service, its address and where to look (look); the client never starts a daemon itself (SVC-08).
One that goes before it answers fails it too, and it is not asked again (SVC-80). Each service offers typed
wrappers on it, a function per op (SVC-48: the modules beside this one).

    token_of(identity)      the token this process was handed for a caller it is (SVC-32): its own, in its
                            environment, or one of those it was given (hold): a run's job its several, run.sh the driver's
"""
from __future__ import annotations

import os
from pathlib import Path

from services.interface import wire
from services.interface.connection import Connection, Gone, TimedOut, Unreachable, greet, look, result  # noqa: F401  what a caller tells one that does not answer by
from services.interface.sealed import Tunnel  # noqa: F401  what a caller names a tunnel's connection by
from services.interface.wire import ADDRESSES, RUN_ID, SERVICES, TOKEN_VARIABLE, Error  # noqa: F401  the services' names, the variable the services' addresses are in, what a
# caller checks a run's id with, and what it finds its token in

TIMEOUT = 600.0  # seconds a call's answer may take, at most (SVC-81)
ELSEWHERE = Path("/run/stack")  # where the user's executor has its token: its home is the user's own (USR-20), and no other container's
_held: dict[str, str] = {}  # the tokens this process was handed, by their identities (hold)


def own_token(env=None) -> str | None:
    """The token this process was handed (SVC-32): SANDBOX_SERVICE_TOKEN, else, a run's executor's, that of its container's secret (SBX-32), else none."""
    env = os.environ if env is None else env
    return env.get(TOKEN_VARIABLE) or _handed("token")


def file_token(identity: str, env=None) -> str:
    """The token of the driver or of the user's executor: the one this process holds (hold), a run's process's, from its container's secret (SEC-116), or
    from the file that its container has of it (SEC-124): Error where that is not sound (SEC-100)."""
    try:
        its = wire.TOKENS[identity]
        return _held.get(identity) or _handed(identity) or wire.secret(ELSEWHERE / its if (ELSEWHERE / its).exists() else wire.state(env) / its).decode().strip()
    except wire.Unsafe as e:
        raise Error("failed", str(e)) from None


def _handed(name: str) -> str | None:
    found = wire.handed(name)
    return found.decode().strip() if found else None


def state_place(env=None) -> Path:
    """Where the services' state and keys are: what whoever reads a path for another keeps away from."""
    return wire.state(env)


def hold(tokens: dict) -> None:
    """The tokens this process was given, kept in its memory alone: a run's job's, for each of its hooks to be itself (SBX-02); the driver's, run.sh's (SEC-125)."""
    _held.update(tokens)


def token_of(identity: str, env=None) -> str:
    """The token this process has of `identity`; Error where it was handed none."""
    found = _held.get(identity)
    if found is None and (own := own_token(env)) is not None and own.rpartition(".")[0] == identity:
        found = own
    if found is None:
        raise Error("refused", f"this process was handed no token of {identity}")
    return found


def _typed(value, kind: str) -> bool:
    if isinstance(value, bool) and kind in ("integer", "number"):
        return False
    return isinstance(value, wire.TYPES.get(kind, ()))


class Client:
    """Service `service` as the caller `token` names (None: the driver), at its address in `env`; `wait`: seconds
    it has to answer there (None: as SVC-08 says), `timeout`: seconds it has for an op's answer."""

    def __init__(self, service: str, token: str | None = None, env=None, wait: float | None = None, timeout: float = TIMEOUT):
        self.service, self.token, self.wait, self.timeout = service, token, wait, timeout
        self.env = dict(os.environ if env is None else env)

    def connect(self) -> Connection:
        return greet(self.service, self.token or file_token("driver", self.env), self.env, self.wait, self.timeout)

    def hello(self) -> dict:
        conn = self.connect()
        conn.close()
        return conn.hello

    def line(self) -> "Line":
        return Line(self)

    def call(self, op: str, /, **args):
        """Op `op` with `args` (None: left out): its result. Error with the service's kind and
        message where it refused or failed; before anything is sent, where its hello does not list
        the op with those args (SVC-49)."""
        with self.line() as line:
            return line.call(op, **args)

    def stream(self, op: str, /, **args) -> "Stream":
        """Stream op `op` (SVC-17): its snapshot read (Error where it refused), the rest to come
        from the Stream, which waits for as long as it takes (SVC-81)."""
        line = self.line()
        try:
            first = line.call(op, **args)
            line.conn.sock.settimeout(None)
        except BaseException:
            line.close()
            raise
        return Stream(line.conn, first)

    def tunnel(self, op: str, /, **args) -> Tunnel:
        """Tunnel op `op` (SVC-87): once it is answered (Error where it was refused), the connection itself, for as long as it takes (SVC-81)."""
        line = self.line()
        try:
            self.check(line.conn.hello, op, args)
            return line.conn.tunnel(op, args)
        except BaseException:
            line.close()
            raise

    def check(self, hello, op: str, args: dict) -> None:
        """SVC-49: the op is among those hello lists, with these args (each it takes, of its type;
        each it requires given)."""
        ops = hello.get("ops") if isinstance(hello, dict) else None
        found = ops.get(op) if isinstance(ops, dict) else None
        if not isinstance(found, dict):
            raise Error("failed", f"the {self.service} service has no op {op} (its hello does not list it): "
                                  f"it is of another version than this checkout: run ./install.sh")
        declared = found.get("args") or {}
        wrong = [a for a, v in args.items() if a not in declared or not _typed(v, declared[a].get("type"))]
        wrong += [a for a, d in declared.items() if d.get("required") and a not in args]
        if wrong:
            raise Error("failed", f"the {self.service} service's op {op} takes other args than this checkout's "
                                  f"({', '.join(sorted(set(wrong)))}): run ./install.sh")


class Line:
    """One connection for the calls of a client, one after the other."""

    def __init__(self, client: Client):
        self.client, self.conn = client, client.connect()

    def call(self, op: str, /, **args):
        args = {k: v for k, v in args.items() if v is not None}
        self.client.check(self.conn.hello, op, args)
        self.conn.send(op, args)
        return self.conn.answer(op)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Stream:
    """A stream op's answer (SVC-17): iterated, {"ok": snapshot} first, then {"event": change} each,
    then {"end": true} where the service ended it; it stops where the connection ends without one
    (the daemon went). send() writes a line of the client's own to a stream that takes them (a
    terminal's keys): whether it went."""

    def __init__(self, conn: Connection, first):
        self.conn, self.first = conn, first

    def send(self, value) -> bool:
        try:
            self.conn.sock.sendall(wire.encode(value))
            return True
        except OSError:
            return False

    def __iter__(self):
        yield {"ok": self.first}
        try:
            while line := self.conn.lines.readline():
                said = wire.decode(line)
                yield said
                if isinstance(said, dict) and ("end" in said or "error" in said):
                    return
        except (OSError, ValueError, UnicodeDecodeError):  # the daemon went: whoever reads says what that means
            return
        finally:
            self.close()

    def close(self) -> None:
        """The connection closed, whether it was iterated to its end or not (a stream dropped half-read
        closes as it is collected, __del__)."""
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
