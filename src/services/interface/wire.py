"""The service interface's wire (REQUIREMENTS.md › Services › The service interface's wire): what a
client and a service daemon say to each other over the service's unix socket, in JSON alone, one
value a line, in UTF-8 (SVC-23):

    request     {"v": 1, "op": <name>, "args": {…}, "token": <token>}   (no token: the driver's, SVC-24)
    answer      {"ok": <result>}  |  {"error": {"kind": <kind>, "message": <text>}}
    a stream    {"ok": <snapshot>}, then {"event": <change>}…, then {"end": true}  (SVC-17)

A connection's first request is `hello` (SVC-15), which names the service, the wire's version and
its ops: {"service", "v", "ops": {<op>: {"args": {<arg>: {"type", "required"}}, "stream", "callers"}}}.

A line may carry open file descriptors beside it (SCM_RIGHTS, never in the JSON): a request those
its op takes (the run's standard output and error, which a run hands the sandbox service with its
open_run), an answer those it hands (a listening socket: pass_socket, SBX-06). `Lines` reads a
connection a line at a time with what came with it; `send` writes one so.

Where a service is (SVC-10): $HOME/.local/state/claude-sandbox/<directory>/daemon.sock, whatever
XDG_STATE_HOME says. A caller's token (SVC-29): its identity, ".", and the HMAC-SHA256 of the
identity under the user's service key ($HOME/.local/state/claude-sandbox/service.key), in lowercase
hexadecimal.

The standard library alone: it is the client half's too (SVC-47).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import socket
import struct
from pathlib import Path

VERSION = 1
KINDS = ("bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed")  # SVC-18
MAX_LINE = 1024 * 1024  # a request's line, at most (SVC-22)
STATE = ".local/state/claude-sandbox"  # under $HOME, whatever XDG_STATE_HOME says (SVC-10)
SOCKET = "daemon.sock"
KEY = "service.key"  # the user's service key (SVC-29), in STATE
MAX_FDS = 8  # descriptors a line may carry, at most
TOKEN_VARIABLE = "SANDBOX_SERVICE_TOKEN"  # where a job, or a process a plugin starts, finds its token (SVC-32)
# Each service's directory (SVC-10), by its name.
DIRECTORIES = {"sandbox": "sessions", "agent": "agent", "credentials": "credentials", "plugin-data": "plugin-data",
               "credproxy": "credproxy", "delegation": "delegation", "poll": "poll"}
# The JSON types an op's args are declared with, and what each is in Python (a bool is no number).
TYPES = {"string": (str,), "integer": (int,), "number": (int, float), "boolean": (bool,), "object": (dict,),
         "array": (list,), "null": (type(None),)}
# A caller's identity (SVC-25): a run's plugin or agent, or a polling job of a plugin.
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
RUN = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"  # a run's id: as RUN_ID has it (6 hex chars from run.sh), a name safe as a directory's
IDENTITY = re.compile(rf"(?P<kind>plugin|agent):(?P<name>{NAME})(?:@(?P<run>{RUN}))?")
RUN_ID = re.compile(RUN)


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
    return state(env) / DIRECTORIES.get(service, service)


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


def encode(value) -> bytes:
    """One value as one line of the wire."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


def decode(line: bytes):
    """One line of the wire as its value: ValueError where it is not JSON in UTF-8."""
    return json.loads(line.decode("utf-8"))


class Handed:
    """An op's result with open descriptors handed beside it (SCM_RIGHTS): the server half sends them
    with the answer's line, then closes its own."""

    def __init__(self, value, fds):
        self.value, self.fds = value, list(fds)


def send(conn: socket.socket, value, fds=()) -> None:
    """One value as one line on `conn`, `fds` handed with it."""
    data = encode(value)
    if fds:
        sent = conn.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack(f"{len(fds)}i", *fds))])
        data = data[sent:]
    if data:
        conn.sendall(data)


class Lines:
    """A connection read a line at a time, with the descriptors that came with it (MSG_CMSG_CLOEXEC:
    none leaks into what this process starts). A descriptor that came with no line it reads is the
    next line's; those nobody takes are the reader's to close (close_fds)."""

    def __init__(self, conn: socket.socket):
        self.conn = conn
        self.buffer = bytearray()
        self.fds: list[int] = []

    def _more(self, size: int = 1 << 16) -> bytes:
        data, ancillary, _, _ = self.conn.recvmsg(size, socket.CMSG_SPACE(MAX_FDS * 4), socket.MSG_CMSG_CLOEXEC)
        for level, kind, payload in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                whole = len(payload) - len(payload) % 4
                self.fds += struct.unpack(f"{whole // 4}i", payload[:whole])
        return data

    def readline(self, limit: int = -1) -> tuple[bytes, list[int]]:
        """The next line (its newline kept; at most `limit` bytes where given, as a file's readline;
        b"" at the end) and the descriptors that came before its end."""
        while True:
            end = self.buffer.find(b"\n")
            if end >= 0 or (0 <= limit <= len(self.buffer)):
                size = end + 1 if end >= 0 else limit
                if 0 <= limit < size:
                    size = limit
                line = bytes(self.buffer[:size])
                del self.buffer[:size]
                fds, self.fds = self.fds, []
                return line, fds
            data = self._more()
            if not data:
                line = bytes(self.buffer)
                self.buffer.clear()
                fds, self.fds = self.fds, []
                return line, fds
            self.buffer += data

    def read1(self, size: int = 1 << 16) -> bytes:
        """What is there to read (b"" at the end), descriptors dropped."""
        if self.buffer:
            data = bytes(self.buffer[:size])
            del self.buffer[:size]
            return data
        data = self._more(size)
        self.close_fds()
        return data

    def close_fds(self) -> None:
        for fd in self.fds:
            close_fd(fd)
        self.fds = []


def close_fd(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass
