"""Layer 4, the service client's container side: how a run's agent asks the delegation service (what may be asked, and how: the service's
contract.py). It is reached as every service is, by the address in CLAUDE_SANDBOX_SERVICES and with the token at /run/claude-sandbox, which the
sandbox service handed the container (SBX-36), over a sealed connection (connection.py). A tool of a plugin's (an MCP server) asks here, and knows
nothing of who answers.

    available()              whether this run has the service
    ask(tool, **args)        the answer's value; Refused with what the service said (its kind, SVC-18),
                             or that it could not be reached (SVC-08)
    ask(op, over=event, …)   hangs up once `event` is set before the answer came (the call it
                             asks for was cancelled): the service ends what it does for it
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from services.interface import wire
from services.interface.connection import greet

SERVICE = "delegation"  # its name (SVC-71)
TIMEOUT = 120  # seconds an answer may take (starting a session asks the session daemon)
WAIT = 600     # seconds a wait (the contract's long poll) may last, at most: its answer may take that and TIMEOUT more


class Refused(Exception):
    def __init__(self, message, kind="refused"):
        super().__init__(message)
        self.kind = kind


def available() -> bool:
    return SERVICE in wire.addresses(os.environ.get(wire.ADDRESSES) or "")


def ask(op: str, *, over: threading.Event | None = None, **args):  # op: the tool's name (ORC-55)
    """`over`: an event set once the call this asks for is over, answered or cancelled (mcp_tools'
    call_over()). Cancelled before its answer came, the connection is hung up: the service ends a wait
    it holds for it, unanswered, and leaves what changed for the next (ORC-108)."""
    if not available():
        raise Refused(f"this run has no delegation service: {wire.ADDRESSES} names none")
    try:
        token = Path(os.environ.get(wire.HANDED) or wire.AT, "token").read_text().strip()
        conn = greet(SERVICE, token, timeout=WAIT + TIMEOUT if op == "wait_sessions" else TIMEOUT)
        try:
            if over is not None:
                threading.Thread(target=lambda: over.wait() and conn.close(), daemon=True).start()
            conn.send(op, {k: v for k, v in args.items() if v is not None})
            return conn.answer(op)
        finally:
            conn.close()
    except (wire.Error, OSError) as e:
        if over is not None and over.is_set():
            raise Refused("the call was cancelled", "cancelled") from None
        raise Refused(str(e), getattr(e, "kind", "failed")) from None
