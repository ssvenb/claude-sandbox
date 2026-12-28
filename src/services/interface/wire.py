"""The service interface's wire (REQUIREMENTS.md › Services › The service interface's wire): what a
client and a service daemon say to each other inside a sealed connection over TCP (sealed.py), in JSON alone, one value a
line, in UTF-8, but for what a tunnel carries (SVC-23):

    request     {"v": 2, "op": <name>, "args": {…}}
    answer      {"ok": <result>}  |  {"error": {"kind": <kind>, "message": <text>}}
    a stream    {"ok": <snapshot>}, then {"event": <change>}…, then {"end": true}  (SVC-17)
    a tunnel    {"ok": <result>}, then bytes as they are, both ways (SVC-87: sealed.py's Tunnel)

A connection's first request is `hello` (SVC-15), which names the service, the wire's version and
its ops: {"service", "v", "ops": {<op>: {"args": {<arg>: {"type", "required"}}, "stream", "tunnel", "callers"}}}. No request
says whose it is: the connection does, by the key it was made with (SEC-97, SVC-25).

Where a service is (SVC-71): `address(name)`: the entry of CLAUDE_SANDBOX_SERVICES for its name, else
127.0.0.1 and the port its manifest declares; in a run's containers their names on their networks (`named`). connection.py opens a connection there. A caller's token
(SVC-29): its identity, ".", and the HMAC-SHA256 of the identity under the stack's service key
(root's program makes it; in a service's container, and there alone, $HOME/.local/state/claude-sandbox/service.key, SEC-101, SEC-124), in lowercase
hexadecimal; it goes to no service: what a connection is made with is `key`, worked out from it.

The standard library alone: it is the client half's too (SVC-47), in the agent's container as well, whose image has this file, sealed.py
and connection.py (the Dockerfile).
"""
from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import re
import socket
import stat
import time
from pathlib import Path
from typing import NamedTuple

VERSION = 2
KINDS = ("bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed")  # SVC-18
MAX_LINE = 1024 * 1024  # a request's line, at most (SVC-22)
STATE = ".local/state/claude-sandbox"  # under $HOME, whatever XDG_STATE_HOME says (SVC-10)
KEY = "service.key"  # the service key (SVC-29), in STATE of a service's container
TOKENS = {"driver": "driver.token", "executor": "executor.token"}  # whose own token its container has as a file of STATE (SEC-124)
TOKEN_VARIABLE = "SANDBOX_SERVICE_TOKEN"  # where a job or a process a plugin starts finds its token (SVC-32)
SESSION = "SANDBOX_SESSION"  # in a run's container: its session's id
HANDED = "SANDBOX_HANDED"  # in a run's container and its executor's: where the secret is mounted that the sandbox service hands it (SBX-32)
AT = "/run/claude-sandbox"  # which is there, in the agent's container and in one beside it that takes routes too (SBX-36)
ROUTES = "/run/credential-proxy"  # in a container that takes routes: a directory for each route set, with the file that says which port is which route (CPX-08)
ADDRESSES = "CLAUDE_SANDBOX_SERVICES"  # the services' addresses: <name>=<host>:<port>, separated by commas (SVC-71)
SERVICES = ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll")  # their names (SVC-71)
HOST = "127.0.0.1"  # where a service is that ADDRESSES names no address for
FOLDERS = Path(__file__).resolve().parents[1]  # each service's folder, with its service.json
# Each service's directory (SVC-10), by its name; the polling service keeps nothing, and has none.
DIRECTORIES = {"sandbox": "sessions", "agent": "agent", "credentials": "credentials", "plugin-data": "plugin-data",
               "credproxy": "credproxy", "delegation": "delegation"}
# The JSON types an op's args are declared with, and what each is in Python (a bool is no number).
TYPES = {"string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,), "object": (dict,),
         "array": (list,), "null": (type(None),)}
# A caller's identity (SVC-25): the driver; a plugin's or an agent's code, of a run or of none; a run's
# container; a container beside it; a run's or the user's job executor; a session's holder.
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
RUN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"  # a run's id: as RUN_ID has it (6 hex chars from run.sh), a name safe as a directory's
IDENTITY = re.compile(rf"(?P<driver>driver)|(?P<code>plugin|agent):(?P<name>{NAME})(?:@(?P<of>{RUN}))?"
                      rf"|container@(?P<container>{RUN})|sibling@(?P<sibling>{RUN})|(?P<executor>executor)(?:@(?P<ran>{RUN}))?|holder@(?P<session>{RUN})")
RUN_ID = re.compile(RUN)
ENTRY = re.compile(r"([a-z-]+)=(\[[0-9A-Fa-f:.]+\]|[^\s:\[\]=]+):([0-9]{1,5})")
# A peer whose machine or network is gone is noticed within 10 s (SVC-79): asked after 3 s of silence, every
# 2 s; what it did not acknowledge for 7 s ends the connection.
KEEPALIVE = ((socket.SOL_SOCKET, "SO_KEEPALIVE", 1), (socket.IPPROTO_TCP, "TCP_KEEPIDLE", 3), (socket.IPPROTO_TCP, "TCP_KEEPINTVL", 2),
             (socket.IPPROTO_TCP, "TCP_KEEPCNT", 2), (socket.IPPROTO_TCP, "TCP_USER_TIMEOUT", 7000), (socket.IPPROTO_TCP, "TCP_NODELAY", 1))


class Error(Exception):
    """An error a service answers with, or a client half raises: its `kind` (of KINDS) and its
    `message` (SVC-48)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind if kind in KINDS else "failed"
        self.message = message

    def answer(self) -> dict:
        return {"error": {"kind": self.kind, "message": self.message}}


def home(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("HOME") or Path.home())


def state(env=None) -> Path:
    """$HOME/.local/state/claude-sandbox (SVC-10)."""
    return home(env) / STATE


def directory(service: str, env=None) -> Path:
    """The service's own directory (SVC-10)."""
    return state(env) / DIRECTORIES[service]


# --- where a service is (SVC-71) -----------------------------------------------------------------------

class Address(NamedTuple):
    host: str
    port: int

    def __str__(self) -> str:
        return f"{f'[{self.host}]' if ':' in self.host else self.host}:{self.port}"


def manifest(service: str) -> dict:
    """The service's service.json (SVC-02): in its folder, whose name has a '_' for a '-'."""
    return json.loads((FOLDERS / service.replace("-", "_") / "service.json").read_text())


def addresses(value: str) -> dict:
    """{service: its Address} of a value of ADDRESSES; Error naming it and the entry that is wrong (SVC-72)."""
    found: dict = {}
    for entry in value.split(",") if value else ():
        m = ENTRY.fullmatch(entry)
        why = None
        if m is None or not 0 < int(m[3]) < 65536:
            why = "is not <service>=<host>:<port>"
        elif m[1] not in SERVICES:
            why = f"names no service (they are {', '.join(SERVICES)})"
        elif m[1] in found:
            why = "names a service a second time"
        if why:
            raise Error("failed", f"{ADDRESSES}: the entry '{entry}' {why}")
        found[m[1]] = Address(m[2].strip("[]"), int(m[3]))
    return found


def address(service: str, env=None) -> Address:
    """Where the service of that name is (SVC-71)."""
    return addresses((os.environ if env is None else env).get(ADDRESSES) or "").get(service) or default(service)


def default(service: str) -> Address:
    """Where it is unless ADDRESSES says otherwise: at its manifest's port, on loopback, where the stack publishes the sandbox service's, for run.sh (STK-10). The daemon's own port, always."""
    return Address(HOST, int(manifest(service)["port"]))


def kept_alive(conn: socket.socket) -> socket.socket:
    """SVC-79: `conn`, a TCP connection, ended by the kernel within 10 s of its other end's going without a word."""
    for level, option, value in KEEPALIVE:
        conn.setsockopt(level, getattr(socket, option), value)
    return conn


def unhurried(conn: socket.socket) -> None:
    """`conn` carries a tunnel from now on: its other end may leave what it is sent unread for as long as it likes, which TCP_USER_TIMEOUT would take for gone."""
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 0)


def named(services=SERVICES) -> str:
    """The value of ADDRESSES in a container of a run's that is on a network with these services: each by its name there, at its manifest's port (NET-01, NET-02, NET-03, SVC-71)."""
    return ",".join(f"{name}={name}:{default(name).port}" for name in services)


# --- a caller's token (SVC-29), and its key at a service (SEC-97) ----------------------------------------

def key_file(env=None) -> Path:
    return state(env) / KEY


def sign(identity: str, key: bytes) -> str:
    """A caller's token: its identity and the HMAC of it under `key` (SVC-29)."""
    return identity + "." + hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()


def key(token: str, service: str) -> bytes:
    """The pre-shared key a connection to `service` is made with as `token`'s caller (SEC-97): the HMAC-SHA256 of the
    service's name under the 64 hexadecimal digits, as text, that end the token. Only who holds the token, or the service
    key it is made of, works it out; another service's is another, another caller's too."""
    return hmac.new(token.rpartition(".")[2].encode(), service.encode(), hashlib.sha256).digest()


class Unsafe(Exception):
    """Why a file that holds a secret of the user's is not taken: it names the file and ./install.sh."""


def _read(fd: int) -> bytes:
    with open(fd, "rb", closefd=False) as f:
        return f.read()


def secret(file: Path) -> bytes:
    """What `file`, a secret that root's program handed this container, holds: Unsafe where it is missing, a link, not the user's own
    or open to its group or others (SVC-30, SEC-100), or empty."""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise Unsafe(f"{file} is missing: run ./install.sh to write it") from None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Unsafe(f"{file} is a link: remove it and run ./install.sh") from None
        raise Unsafe(f"{file}: {e.strerror}: run ./install.sh") from None
    try:
        st = os.fstat(fd)
        why = "is not a regular file" if not stat.S_ISREG(st.st_mode) \
            else f"is not yours (owner uid {st.st_uid})" if st.st_uid != os.geteuid() \
            else f"is open to its group or others (mode {stat.S_IMODE(st.st_mode):04o})" if st.st_mode & 0o077 else None
        found = b"" if why else _read(fd)
    finally:
        os.close(fd)
    if not found:
        raise Unsafe(f"{file} {why or 'is empty'}: remove it and run ./install.sh")
    return found


def handed(name: str) -> bytes | None:
    """The value `name` of the secret this process's container was handed (SEC-116, SEC-117); None in a process that was handed none."""
    folder = os.environ.get(HANDED)
    return secret(Path(folder) / name) if folder and os.path.exists(os.path.join(folder, name)) else None


# --- what goes over a connection -------------------------------------------------------------------------

def encode(value) -> bytes:
    """One value as one line of the wire; a text that is no UTF-8 (a lone surrogate, as a file's name of odd bytes has)
    with its escapes."""
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    except UnicodeEncodeError:
        return json.dumps(value, separators=(",", ":")).encode("ascii") + b"\n"


def decode(line: bytes):
    """One line of the wire as its value: ValueError where it is not JSON in UTF-8, or nested too deep to read."""
    try:
        return json.loads(line.decode("utf-8"))
    except RecursionError:
        raise ValueError("nested too deep") from None


def request(op: str, args: dict) -> bytes:
    """A request's line (SVC-14): it names no caller."""
    return encode({"v": VERSION, "op": op, "args": args})


def left(until: float) -> float:
    """The seconds left until then (time.monotonic()): TimeoutError where there are none."""
    seconds = until - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("timed out")
    return seconds


class Lines:
    """A connection (a socket, or a sealed one) read a line at a time."""

    def __init__(self, conn):
        self.conn = conn
        self.buffer = bytearray()

    def readline(self, limit: int = -1, until: float | None = None) -> bytes:
        """The next line (its newline kept; at most `limit` bytes where given, as a file's readline; b"" at the end).
        `until`: when (time.monotonic()) it is to be there: TimeoutError then, however much of it has come."""
        looked = 0
        while True:
            end = self.buffer.find(b"\n", looked)
            looked = len(self.buffer)
            if end >= 0 or 0 <= limit <= len(self.buffer):
                return self._take(min(limit, end + 1) if 0 <= limit and end >= 0 else end + 1 if end >= 0 else limit)
            if until is not None:
                self.conn.settimeout(left(until))
            data = self.conn.recv(1 << 16)
            if not data:
                return self._take(len(self.buffer))
            self.buffer += data

    def _take(self, size: int) -> bytes:
        line = bytes(self.buffer[:size])
        del self.buffer[:size]
        return line

    def read1(self, size: int = 1 << 16) -> bytes:
        """What is there to read (b"" at the end)."""
        return self._take(size) if self.buffer else self.conn.recv(size)
