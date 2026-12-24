"""The service interface's wire (REQUIREMENTS.md › Services › The service interface's wire): what a
client and a service daemon say to each other over TCP (a run's container: over its run socket), in JSON
alone, one value a line, in UTF-8 (SVC-23):

    request     {"v": 1, "op": <name>, "args": {…}, "token": <token>}   (no token with hello and ping)
    answer      {"ok": <result>}  |  {"error": {"kind": <kind>, "message": <text>}}
    a stream    {"ok": <snapshot>}, then {"event": <change>}…, then {"end": true}  (SVC-17)

A connection's first request is `hello` (SVC-15), which names the service, the wire's version and
its ops: {"service", "v", "ops": {<op>: {"args": {<arg>: {"type", "required"}}, "stream", "callers"}}}, and,
where it named an `identity` and a `nonce`, the service's `proof` that it holds the service key (SEC-97).

Where a service is (SVC-71): `address(name)`: the entry of CLAUDE_SANDBOX_SERVICES for its name, else
127.0.0.1 and the port its manifest declares. `connect` opens a connection there; connection.py proves
who answers before anything of the caller's is sent. A caller's token (SVC-29): its identity, ".", and the
HMAC-SHA256 of the identity under the user's service key ($HOME/.local/state/claude-sandbox/service.key,
the services' and install.sh's alone, SEC-101), in lowercase hexadecimal.

The standard library alone: it is the client half's too (SVC-47).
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

VERSION = 1
KINDS = ("bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed")  # SVC-18
MAX_LINE = 1024 * 1024  # a request's line, at most (SVC-22)
STATE = ".local/state/claude-sandbox"  # under $HOME, whatever XDG_STATE_HOME says (SVC-10)
KEY = "service.key"  # the user's service key (SVC-29), in STATE
TOKENS = {"driver": "driver.token", "executor": "executor.token"}  # whose own token lies in a file of STATE (SEC-99)
TOKEN_VARIABLE = "SANDBOX_SERVICE_TOKEN"  # where a job, an executor, a holder or a process a plugin starts finds its token (SVC-32)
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
# container; a run's or the user's job executor; a session's holder.
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
RUN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"  # a run's id: as RUN_ID has it (6 hex chars from run.sh), a name safe as a directory's
IDENTITY = re.compile(rf"(?P<driver>driver)|(?P<code>plugin|agent):(?P<name>{NAME})(?:@(?P<of>{RUN}))?"
                      rf"|container@(?P<container>{RUN})|(?P<executor>executor)(?:@(?P<ran>{RUN}))?|holder@(?P<session>{RUN})")
RUN_ID = re.compile(RUN)
NONCE = re.compile(r"[0-9a-f]{64}")  # 32 random bytes (SEC-97)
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
    found = addresses((os.environ if env is None else env).get(ADDRESSES) or "").get(service)
    return found if found is not None else Address(HOST, int(manifest(service)["port"]))


def kept_alive(conn: socket.socket) -> socket.socket:
    """SVC-79: `conn`, a TCP connection, ended by the kernel within 10 s of its other end's going without a word."""
    for level, option, value in KEEPALIVE:
        conn.setsockopt(level, getattr(socket, option), value)
    return conn


# --- a caller's token (SVC-29), and the service's proof (SEC-97) -----------------------------------------

def key_file(env=None) -> Path:
    return state(env) / KEY


def sign(identity: str, key: bytes) -> str:
    """A caller's token: its identity and the HMAC of it under `key` (SVC-29)."""
    return identity + "." + hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()


def verify(token: str, key: bytes) -> str | None:
    """The identity a token names where it is valid under `key`, else None (SVC-28, SVC-29)."""
    if not isinstance(token, str) or "." not in token:
        return None
    identity, _, mac = token.rpartition(".")
    if not IDENTITY.fullmatch(identity) or not re.fullmatch(r"[0-9a-f]{64}", mac):
        return None
    return identity if hmac.compare_digest(sign(identity, key), token) else None


def proof(token: str, service: str, nonce: str) -> str:
    """What the service answers a hello of `token`'s identity and `nonce` with (SEC-97): only who holds the
    token, or the service key, works it out."""
    return hmac.new(token.rpartition(".")[2].encode(), f"{service}.{nonce}".encode(), hashlib.sha256).hexdigest()


class Unsafe(Exception):
    """Why a file that holds a secret of the user's is not taken: it names the file and ./install.sh."""


def _read(fd: int) -> bytes:
    with open(fd, "rb", closefd=False) as f:
        return f.read()


def secret(file: Path) -> bytes:
    """What `file`, a secret install.sh writes, holds: Unsafe where it is missing, a link, not the user's own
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


def request(op: str, args: dict, token: str | None = None) -> bytes:
    """A request's line."""
    return encode({"v": VERSION, "op": op, "args": args, **({"token": token} if token is not None else {})})


def left(until: float) -> float:
    """The seconds left until then (time.monotonic()): TimeoutError where there are none."""
    seconds = until - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("timed out")
    return seconds


class Lines:
    """A connection read a line at a time."""

    def __init__(self, conn: socket.socket):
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
