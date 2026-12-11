"""Layer 3, the delegation service, container side: how a run's agent reaches what serves it the
delegation contract on the host (the host side's contract.py says what may be asked, and how): the
socket its host stage mounted at /run/delegation. A tool of a plugin's (an MCP server) asks here,
and knows nothing of who answers.

    available()              whether this run has the socket
    ask(op, **args)          the answer's value; Refused with what the server said, or that it
                             could not be reached
    ask(op, over=event, …)   hangs up once `event` is set before the answer came (the call it
                             asks for was cancelled): the server ends what it does for it
"""
from __future__ import annotations

import json
import os
import socket
import threading

VERSION = 1
DIR = os.environ.get("DELEGATION_DIR") or "/run/delegation"
SOCKET = os.path.join(DIR, "sessions.sock")
TIMEOUT = 120  # seconds an answer may take (starting a session asks the session daemon)
WAIT = 600     # seconds a wait (the contract's long poll) may last, at most: its answer may take that and TIMEOUT more


class Refused(Exception):
    def __init__(self, message, kind="refused"):
        super().__init__(message)
        self.kind = kind


def available() -> bool:
    return os.path.exists(SOCKET)


def hang_up(s, over):
    """Once `over` is set, `s` is shut: an answer still awaited, the server sees its asker gone."""
    over.wait()
    try:
        s.shutdown(socket.SHUT_RDWR)
    except OSError:  # answered, and closed, already
        pass


def ask(op: str, *, over: threading.Event | None = None, **args):
    """`over`: an event set once the call this asks for is over, answered or cancelled (mcp_tools'
    call_over()). Cancelled before its answer came, the connection is hung up: the server ends a wait
    it holds for it, unanswered, and leaves what changed for the next (ORC-108)."""
    request = json.dumps({"v": VERSION, "op": op, "args": {k: v for k, v in args.items() if v is not None}},
                         separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(WAIT + TIMEOUT if op == "wait" else TIMEOUT)
            s.connect(SOCKET)
            s.sendall(request)
            if over is not None:
                threading.Thread(target=hang_up, args=(s, over), daemon=True).start()
            line = s.makefile("rb").readline()
    except OSError as e:
        if over is not None and over.is_set():
            raise Refused("the call was cancelled", "cancelled") from None
        raise Refused(f"the host's delegation server does not answer at {SOCKET}: {e}", "unreachable") from None
    if over is not None and over.is_set() and not line:
        raise Refused("the call was cancelled", "cancelled")
    try:
        answer = json.loads(line)
    except ValueError:
        raise Refused("the host's delegation server hung up without an answer", "unreachable") from None
    if "error" in answer:
        error = answer["error"] or {}
        raise Refused(str(error.get("message") or "refused"), str(error.get("kind") or "refused"))
    return answer.get("ok")
