"""Layer 3, the delegation service, container side: how a run's agent reaches what serves it the
delegation contract on the host (the host side's contract.py says what may be asked, and how): the
socket its host stage mounted at /run/delegation. A tool of a plugin's (an MCP server) asks here,
and knows nothing of who answers.

    available()              whether this run has the socket
    ask(op, **args)          the answer's value; Refused with what the server said, or that it
                             could not be reached
"""
from __future__ import annotations

import json
import os
import socket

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


def ask(op: str, **args):
    request = json.dumps({"v": VERSION, "op": op, "args": {k: v for k, v in args.items() if v is not None}},
                         separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(WAIT + TIMEOUT if op == "wait" else TIMEOUT)
            s.connect(SOCKET)
            s.sendall(request)
            line = s.makefile("rb").readline()
    except OSError as e:
        raise Refused(f"the host's delegation server does not answer at {SOCKET}: {e}", "unreachable") from None
    try:
        answer = json.loads(line)
    except ValueError:
        raise Refused("the host's delegation server hung up without an answer", "unreachable") from None
    if "error" in answer:
        error = answer["error"] or {}
        raise Refused(str(error.get("message") or "refused"), str(error.get("kind") or "refused"))
    return answer.get("ok")
