"""A greeted connection to a service, for whoever calls one: layer 4's service client, and what runs of a
service in a process of its own (a session's holder). It looks the service up by its name (SVC-71), does the handshake
with the key its token gives there (sealed.py), by which the service proves that it holds that key too (SEC-97), and
says `hello`. What answers there and is not the user's has been sent nothing of a request (SEC-98), nor is it
ever tried in another way.

    conn = greet("sandbox", token)     conn.sock, conn.lines, conn.hello (its answer: the ops)
    conn.send(op, args)                a request
    conn.answer(op)                    the next answer's result, or Error
    conn.tunnel(op, args)              the tunnel that op opens (SVC-87), or Error, where the connection is as it was

A service that is not there, or does no handshake, is tried again for `wait` seconds (SVC-08): by default WAIT, or, from a run's
container, NAMED. The standard library alone.
"""
from __future__ import annotations

import socket
import time

from . import sealed, wire
from .wire import Error

WAIT = 10.0  # seconds a service has to answer at its address from the first try (SVC-08)
NAMED = 30.0  # and where it is known by its name on a run's network, which one made anew is on only once the sandbox service has connected it (NET-06)
AGAIN = 0.2  # seconds between two tries
STEP = 10.0  # seconds one try may take, its connect, its handshake and its hello (SEC-98)
LAST = 1.0  # seconds a try has at least, however little of the wait is left


class Unreachable(Error):
    """The service does not answer at its address (SVC-08), or what does is not the user's (SEC-98): its kind
    is failed. Nothing was sent it, so a caller that waits on it may ask again."""


class Gone(Unreachable):
    """The service went after a request was sent it and before it answered (SVC-80): the op may have been
    carried out. A caller that knows its op harmless twice may ask again."""


class TimedOut(Error):
    """The service did not answer a request in time (SVC-81)."""

    def __init__(self, message: str):
        super().__init__("timeout", message)


def look(service: str) -> str:
    """The commands that say more of a service that does not answer (SVC-08): what Docker Compose says of the stack's containers, and the service's own lines in the host's journal."""
    return f"sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all, sudo journalctl -t claude-sandbox-{service}"


class Connection:
    """A connection to `service` that has proved itself, sealed (`sock`)."""

    def __init__(self, service: str, sock: sealed.Sealed, hello: dict, lines: wire.Lines, timeout: float | None):
        self.service, self.sock, self.hello, self.lines, self.timeout = service, sock, hello, lines, timeout

    def send(self, op: str, args: dict) -> None:
        try:
            self.sock.settimeout(self.timeout)
            self.sock.sendall(wire.request(op, args))
        except socket.timeout:
            raise self.late(op) from None
        except OSError as e:
            raise self.gone(op, e) from None

    def answer(self, op: str):
        """The next answer's result, Error where it is one."""
        try:
            line = self.lines.readline()
        except socket.timeout:
            raise self.late(op) from None
        except OSError as e:
            raise self.gone(op, e) from None
        if not line.endswith(b"\n"):
            raise self.gone(op)
        return result(line, f"the {self.service} service's {op}")

    def tunnel(self, op: str, args: dict) -> sealed.Tunnel:
        if (self.hello.get("ops") or {}).get(op, {}).get("tunnel") is not True:  # SVC-49
            raise Error("failed", f"the {self.service} service has no tunnel {op}: it is of another version")
        self.send(op, args)
        self.answer(op)
        wire.unhurried(self.sock.sock)
        self.sock.settimeout(None)  # from here on it may be silent for as long as it likes (SVC-81)
        return sealed.Tunnel(self.sock, self.lines)

    def gone(self, op: str, e: OSError | None = None) -> Gone:
        return Gone("failed", f"the {self.service} service went before it answered {op}{f' ({e.strerror or e})' if e else ''}: "
                              "it may have been carried out")

    def late(self, op: str) -> TimedOut:
        return TimedOut(f"the {self.service} service did not answer {op} within {self.timeout:g} s")

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # whoever reads it hears of it too
        except OSError:
            pass
        self.sock.close()


def result(line: bytes, what: str):
    """What an answer's line says: its result, or its Error raised."""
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


def greet(service: str, token: str, env=None, wait: float | None = None, timeout: float | None = None) -> Connection:
    """A connection to `service`, once it has proved itself: Unreachable after `wait` seconds without one."""
    where = wire.address(service, env)
    if wait is None:
        wait = NAMED if where.host == service else WAIT
    began = time.monotonic()
    deadline = began + wait
    while True:
        try:  # a try's end is the first's at the latest, or the wait's (SVC-08)
            return _greeted(service, token, where, timeout, max(min(time.monotonic() + STEP, began + max(wait, STEP)), time.monotonic() + LAST))
        except Unreachable as e:
            if time.monotonic() >= deadline:
                raise e from None
        time.sleep(AGAIN)


def _greeted(service: str, token: str, where: wire.Address, timeout: float | None, until: float) -> Connection:
    """One try, over by `until`. Whatever answers there may not be the user's, and says what it likes: nothing that comes
    of it is raised as anything but Unreachable, which who connects again takes for a service that is away (JOB-13)."""
    conn = None
    try:
        conn = wire.kept_alive(socket.create_connection(where, timeout=wire.left(until)))
        try:
            conn = sealed.client(conn, service, token, until)
        except OSError as e:  # SEC-98: nothing of a request was sent
            raise Unreachable("failed", f"what answers at {where} is not the user's {service} service: it does not do the handshake "
                                        f"that proves it ({e.strerror or e}); see {look(service)}") from None
        conn.sendall(wire.request("hello", {}))
        lines = wire.Lines(conn)
        line = lines.readline(16 * wire.MAX_LINE, until)
        if not line:
            raise ConnectionResetError("it hung up")
        hello = result(line, f"the {service} service's hello")
        if not isinstance(hello, dict):
            raise Error("failed", f"it is {type(hello).__name__}, not an object")
        conn.settimeout(timeout)
        return Connection(service, conn, hello, lines, timeout)
    except BaseException as e:
        if conn is not None:
            conn.close()
        if isinstance(e, OSError):
            raise Unreachable("failed", f"the {service} service does not answer at {where} ({e.strerror or e}): "
                                        f"see {look(service)}") from None
        if isinstance(e, Exception) and not isinstance(e, Unreachable):  # the user's own, by its key: of another version, say
            raise Unreachable("failed", f"the {service} service at {where} does not say hello as this checkout's does "
                                        f"({ascii(str(e)[:200])}): see {look(service)}") from None
        raise
