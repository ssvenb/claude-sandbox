"""Layer 3, the delegation service, host side: the contract between an orchestrator's container and
whatever serves it on this machine, so neither knows the other. An orchestrator is a run whose agent
starts sessions on the projects of its project group and talks to them; what it asks goes over a
unix socket, its run's own (delegation.sh beside this file starts the server and mounts the socket
read-only at /run/delegation in the container), and nothing it sends is trusted: every name and text
is data, checked here for its shape and on the host for what it may reach.

One request a connection, a JSON line, {"v": 1, "op": …, "args": {…}}; one answer, a JSON line:
{"ok": …} or {"error": {"kind": …, "message": …}}.

    group                                   {group, projects, roles, max, running}: what it may start
    start      {project, role, task}        a new session on one of the group's projects: its view
    list                                    the sessions it started, running and ended: their views
    read       {id, after?}                 one of them: {session: view, events: [...], next, question}
                                            (events from the index `after` on; `next` is where to go on)
    send       {id, text}                   a message to it
    answer     {id, question, answers}      its open question answered: {question text: answer}
    interrupt  {id}                         stops what it is doing, not the session
    stop       {id}                         ends the session; it stays listed, to resume
    resume     {id}                         starts an ended one again, where it left off

A session's view: {id, run_id, project, role, status, title, said, started, exit}, its status one of
starting, working, idle, question, ended.
"""
from __future__ import annotations

import json
import re

VERSION = 1
SOCKET = "sessions.sock"           # its name in the directory mounted into the container
CONTAINER_DIR = "/run/delegation"  # where that directory is in the container
TEXT = 100_000                     # characters of a task or a message
LINE = 4 * TEXT                    # bytes of a request's line
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")  # a project's or a role's name
SID = re.compile(r"[A-Za-z0-9_-]{1,64}")                  # a session's id, a question's
ANSWERS = 20                                              # questions one answer settles

# Each op's arguments: name → its kind (and whether it may be left out).
OPS = {
    "group": {},
    "start": {"project": "name", "role": "name", "task": "text"},
    "list": {},
    "read": {"id": "sid", "after": "index?"},
    "send": {"id": "sid", "text": "text"},
    "answer": {"id": "sid", "question": "sid", "answers": "answers"},
    "interrupt": {"id": "sid"},
    "stop": {"id": "sid"},
    "resume": {"id": "sid"},
}


class Refused(Exception):
    """A request that is no request of the contract's, or one its server will not do."""

    def __init__(self, message, kind="refused"):
        super().__init__(message)
        self.kind = kind


def _check(kind: str, name: str, value):
    if kind == "name":
        if not isinstance(value, str) or not NAME.fullmatch(value):
            raise Refused(f"{name}: a name of letters, digits, '_', '-' and '.'", "invalid")
    elif kind == "sid":
        if not isinstance(value, str) or not SID.fullmatch(value):
            raise Refused(f"{name}: an id of letters, digits, '_' and '-'", "invalid")
    elif kind == "text":
        if not isinstance(value, str) or not value.strip() or len(value) > TEXT:
            raise Refused(f"{name}: text, up to {TEXT} characters", "invalid")
    elif kind == "index":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise Refused(f"{name}: a number from 0 on", "invalid")
    elif kind == "answers":
        if not isinstance(value, dict) or not value or len(value) > ANSWERS or not all(
                isinstance(k, str) and isinstance(v, str) and len(k) <= TEXT and len(v) <= TEXT for k, v in value.items()):
            raise Refused(f"{name}: {{question: answer}}, text each, up to {ANSWERS}", "invalid")
    return value


def request(line: bytes) -> tuple[str, dict]:
    """A request's line, checked: its op and its arguments (those left out that may be: None)."""
    if len(line) > LINE:
        raise Refused("the request is too long", "invalid")
    try:
        found = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        raise Refused("a request is a JSON line", "invalid") from None
    if not isinstance(found, dict) or found.get("v") != VERSION:
        raise Refused(f"a request is {{\"v\": {VERSION}, \"op\": …, \"args\": {{…}}}}", "invalid")
    op, args = found.get("op"), found.get("args", {})
    if op not in OPS:
        raise Refused(f"no op {op!r}: there are {', '.join(OPS)}", "invalid")
    if not isinstance(args, dict) or set(args) - set(OPS[op]):
        raise Refused(f"{op} takes {', '.join(OPS[op]) or 'no arguments'}", "invalid")
    checked = {}
    for name, kind in OPS[op].items():
        optional = kind.endswith("?")
        if name not in args or args[name] is None:
            if not optional:
                raise Refused(f"{op} needs {name}", "invalid")
            checked[name] = None
            continue
        checked[name] = _check(kind.rstrip("?"), name, args[name])
    return op, checked


def ok(value) -> bytes:
    return json.dumps({"ok": value}, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"


def refusal(e: Refused) -> bytes:
    return json.dumps({"error": {"kind": e.kind, "message": str(e)}}, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
