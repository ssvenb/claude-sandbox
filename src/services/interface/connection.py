"""A greeted connection to a service, for whoever calls one: layer 4's service client, and what runs of a
service in a process of its own (a session's holder). It looks the service up by its name (SVC-71), says
`hello` with its token's identity and a nonce, and hands the connection on only once the service has proved
that it holds the service key (SEC-97): what answers there and is not the user's is sent nothing else (SEC-98).

    conn = greet("sandbox", token)     conn.sock, conn.lines, conn.hello (its answer: the ops)
    conn.send(op, args)                a request, with the token
    conn.answer(op)                    the next answer's result, or Error

A service that is not there, or proves nothing, is tried again for `wait` seconds (SVC-08). The standard
library alone.
"""
from __future__ import annotations

import hmac
import secrets
import socket
import time

from . import wire
from .wire import Error

WAIT = 10.0  # seconds a service has to answer at its address from the first try (SVC-08)
AGAIN = 0.2  # seconds between two tries
STEP = 10.0  # seconds one try may take, its connect and the whole of its hello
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


def unit(service: str) -> str:
    """The service's systemd user unit (its service.json's name, SVC-02)."""
    try:
        return str(wire.manifest(service)["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return f"claude-sandbox-{service}.service"


class Connection:
    """A connection to `service` that has proved itself, its requests sent with `token`."""

    def __init__(self, service: str, token: str, sock: socket.socket, hello: dict, lines: wire.Lines, timeout: float | None):
        self.service, self.token, self.sock, self.hello, self.lines, self.timeout = service, token, sock, hello, lines, timeout

    def send(self, op: str, args: dict) -> None:
        try:
            self.sock.settimeout(self.timeout)
            self.sock.sendall(wire.request(op, args, None if op in ("hello", "ping") else self.token))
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


def greet(service: str, token: str, env=None, wait: float = WAIT, timeout: float | None = None) -> Connection:
    """A connection to `service`, once it has proved itself: Unreachable after `wait` seconds without one."""
    where = wire.address(service, env)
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
    nonce, sock = secrets.token_hex(32), None
    try:
        sock = wire.kept_alive(socket.create_connection(where, timeout=wire.left(until)))
        sock.sendall(wire.request("hello", {"identity": token.rpartition(".")[0], "nonce": nonce}))
        lines = wire.Lines(sock)
        line = lines.readline(16 * wire.MAX_LINE, until)
        if not line:
            raise ConnectionResetError("it hung up")
        try:
            hello = result(line, f"the {service} service's hello")
            why = None if isinstance(hello, dict) and isinstance(hello.get("proof"), str) \
                and hmac.compare_digest(hello["proof"].encode(errors="replace"), wire.proof(token, service, nonce).encode()) else "gave no proof that it is"
        except Error as e:
            why = f"answered hello with: {ascii(e.message[:200])}"  # printed and logged: no control character of its own
        if why:
            raise Unreachable("failed", f"what answers at {where} is not the user's {service} service: it {why}; "
                                        f"see systemctl --user status {unit(service)}")
        sock.settimeout(timeout)
        return Connection(service, token, sock, hello, lines, timeout)
    except BaseException as e:
        if sock is not None:
            sock.close()
        if isinstance(e, OSError):
            raise Unreachable("failed", f"the {service} service does not answer at {where} ({e.strerror or e}): "
                                        f"see systemctl --user status {unit(service)}") from None
        if isinstance(e, Exception) and not isinstance(e, Unreachable):
            raise Unreachable("failed", f"what answers at {where} is not the user's {service} service: its hello cannot be read "
                                        f"({type(e).__name__}); see systemctl --user status {unit(service)}") from None
        raise
