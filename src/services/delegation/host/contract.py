"""Layer 3, the delegation service, host side: the contract between an orchestrator's container and
what serves it on this machine, so neither knows the other: the delegation service (daemon.py beside this
file, one per user, ORC-58) and the orchestrator driver, which does what is asked (ORC-295). An orchestrator is a run whose agent starts sessions on
the projects of its project group and talks to them.

The service is on the service interface (ORC-216). The driver opens the run on it (open_run, with
the environment the run's sessions run with: its starter's, ORC-67); the run's host stage asks it,
as the plugin of the run, to take the requests of its container (`delegation_serve`: the service client's
delegation.py), and to take them no longer once the run is over (`delegation_serve` with `close`).

The container calls the service as any caller does, by its name on the network the two share (NET-02) and
with the token it was handed (SBX-36), whose identity, container@<run>, says which run asks (SVC-26, ORC-302): each tool is
an op of its name. Nothing it sends is trusted: every
name and text is data, checked here for its shape (a request of another shape: the kind
bad_request; one naming no tool: unknown_op, ORC-159) and by the driver for what it may reach
(refused, not_found, conflict, failed). The tools (ORC-55):

    group                                   {group, projects, roles, max, running}: what it may start
    start_session {project, role, task, branch?, base?, target?, effort?}
                                            a new session on one of the group's projects: its view; on
                                            `branch`, an existing branch of its repo it works on and
                                            pushes to, else on a branch of its own, cut from `base`
                                            where given (not both); its work landing on `target` where
                                            given (its pull request's base); at `effort` (one of
                                            EFFORTS), else at its role's
    list_sessions                           the sessions it started, running and ended: their views;
                                            and each run it started that is kept after its last session
                                            was deleted (ORC-267), by its run id, status ended,
                                            `"deleted": true`
    read_session {id, after?}               one of them: {session: view, events: [...], next, question}
                                            (events from the index `after` on; `next` is where to go on)
    send_message {id, text}                 a message to it
    answer_question {id, question, answers} its open question answered: {question text: answer}
    interrupt_session {id}                  stops what it is doing, not the session
    stop_session {id}                       ends the session; it stays listed, to resume
    resume_session {id}                     starts an ended one again, where it left off; or, by its run
                                            id, a kept run it started, as a new session (ORC-268)
    delete_session {id}                     stops it if it runs and removes it from the session list,
                                            its branch and pull request left as they are: {id, run_id}
    wait_sessions {ids?, timeout?}          a long poll: answered once one of those sessions (else every
                                            one it started) has changed since the previous answer to a
                                            wait (before the first: since the run's requests are taken), or once
                                            `timeout` seconds (0 to WAIT, WAIT when left out) have passed:
                                            [{id, run_id, status, next, pull?}] of the changed ones, []
                                            when none did. Changed: new events, another status (a new
                                            question is a new event), or another CI status of the open
                                            pull request on its branch (as the dashboard shows it)
    create_branch {project}                 the orchestrator's integration branch on the project's repo
                                            (its run's own branch's name), created at the head of the
                                            repo's default branch where it is not there: {branch, created}
    merge_pull_request {project, number}    pull request `number` of the project's repo merged into that
                                            integration branch, where it may be (open, no draft, CI
                                            passing on its head, approved, no changes requested):
                                            {number, merge_commit, merged_already}

A session's view: {id, run_id, project, role, status, title, said, started, exit}, its status one of
starting, working, idle, question, ended.
"""
from __future__ import annotations

import re

DRIVERS_LINES = "sudo journalctl -t claude-sandbox-orchestrator"  # what shows them, as ORC-296 and ORC-297 have a refusal say
TEXT = 100_000                     # characters of a task or a message
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")  # a project's or a role's name
SID = re.compile(r"[A-Za-z0-9_-]{1,64}")                  # a session's id, a question's
BRANCH = re.compile(r"(?![-./])(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])")  # a branch's name
EFFORTS = ("low", "medium", "high", "xhigh", "max")      # a session's reasoning effort
ANSWERS = 20                                              # questions one answer settles
WAIT = 600                                                # seconds a wait may last, at most
IDS = 100                                                 # sessions one wait names
NUMBER = 2_147_483_647                                    # a pull request's number, at most

# Each tool's arguments (ORC-55): name → its kind (and whether it may be left out).
TOOLS = {
    "group": {},
    "start_session": {"project": "name", "role": "name", "task": "text", "branch": "branch?", "base": "branch?",
                      "target": "branch?", "effort": "effort?"},
    "list_sessions": {},
    "read_session": {"id": "sid", "after": "index?"},
    "send_message": {"id": "sid", "text": "text"},
    "answer_question": {"id": "sid", "question": "sid", "answers": "answers"},
    "interrupt_session": {"id": "sid"},
    "stop_session": {"id": "sid"},
    "resume_session": {"id": "sid"},
    "delete_session": {"id": "sid"},
    "wait_sessions": {"ids": "sids?", "timeout": "seconds?"},
    "create_branch": {"project": "name"},
    "merge_pull_request": {"project": "name", "number": "number"},
}
# The JSON type of each kind of argument: what the service interface's hello declares (SVC-15).
TYPES = {"name": "string", "text": "string", "branch": "string", "effort": "string", "sid": "string", "sids": "array",
         "seconds": "integer", "index": "integer", "number": "integer", "answers": "object"}
# The service's ops (SVC-89), each with its arguments as the service interface declares them (Service.op), {name: type, or (type, False)}: the tools, what the run's host stage asks,
# and what the driver does.
OPS = {**{tool: {n: (TYPES[k.rstrip("?")], False) if k.endswith("?") else TYPES[k] for n, k in args.items()} for tool, args in TOOLS.items()},
       "delegation_serve": {"run": ("string", False), "max_sessions": ("integer", False), "roles": ("array", False), "close": ("boolean", False)},
       "requests": {}, "answer": {"request": "string", "part": "string", "last": ("boolean", False)}}


class Refused(Exception):
    """A request that is no request of the contract's (bad_request), or one its server will not do:
    its kind one of the service interface's (SVC-18)."""

    def __init__(self, message, kind="refused"):
        super().__init__(message)
        self.kind = kind


def _check(kind: str, name: str, value):
    if kind == "name":
        if not isinstance(value, str) or not NAME.fullmatch(value):
            raise Refused(f"{name}: a name of letters, digits, '_', '-' and '.'", "bad_request")
    elif kind == "branch":
        if not isinstance(value, str) or not BRANCH.fullmatch(value):
            raise Refused(f"{name}: a branch's name (letters, digits, '/', '.', '_', '-'; no '..')", "bad_request")
    elif kind == "effort":
        if value not in EFFORTS:
            raise Refused(f"{name}: one of {', '.join(EFFORTS)}", "bad_request")
    elif kind == "sid":
        if not isinstance(value, str) or not SID.fullmatch(value):
            raise Refused(f"{name}: an id of letters, digits, '_' and '-'", "bad_request")
    elif kind == "sids":
        if not isinstance(value, list) or not value or len(value) > IDS:
            raise Refused(f"{name}: a list of 1 to {IDS} session ids", "bad_request")
        for v in value:
            _check("sid", name, v)
    elif kind == "seconds":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= WAIT:
            raise Refused(f"{name}: a whole number of seconds from 0 to {WAIT}", "bad_request")
    elif kind == "text":
        if not isinstance(value, str) or not value.strip() or len(value) > TEXT:
            raise Refused(f"{name}: text, up to {TEXT} characters", "bad_request")
    elif kind == "number":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= NUMBER:
            raise Refused(f"{name}: a pull request's number, a whole number from 1 to {NUMBER}", "bad_request")
    elif kind == "index":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise Refused(f"{name}: a number from 0 on", "bad_request")
    elif kind == "answers":
        if not isinstance(value, dict) or not value or len(value) > ANSWERS or not all(
                isinstance(k, str) and isinstance(v, str) and len(k) <= TEXT and len(v) <= TEXT for k, v in value.items()):
            raise Refused(f"{name}: {{question: answer}}, text each, up to {ANSWERS}", "bad_request")
    return value


def check(op: str, args: dict) -> dict:
    """A tool's arguments, checked for their shape (ORC-159, ORC-82, ORC-85): each it takes (those
    left out that may be: None); Refused (bad_request) otherwise, unknown_op for no tool (SVC-20)."""
    if op not in TOOLS:
        raise Refused(f"no tool {op!r}: there are {', '.join(TOOLS)}", "unknown_op")
    if not isinstance(args, dict) or set(args) - set(TOOLS[op]):
        raise Refused(f"{op} takes {', '.join(TOOLS[op]) or 'no arguments'}", "bad_request")
    checked = {}
    for name, kind in TOOLS[op].items():
        optional = kind.endswith("?")
        if name not in args or args[name] is None:
            if not optional:
                raise Refused(f"{op} needs {name}", "bad_request")
            checked[name] = None
            continue
        checked[name] = _check(kind.rstrip("?"), name, args[name])
    if op == "start_session" and checked["branch"] and checked["base"]:
        raise Refused("start_session: `branch` works on an existing branch, `base` cuts a new one: not both", "bad_request")
    return checked


def declared(op: str) -> dict:
    """An op's arguments as the service interface declares them (Service.op)."""
    return OPS[op]
