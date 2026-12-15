"""Layer 3, the delegation service, host side: the contract between an orchestrator's container and
whatever serves it on this machine, so neither knows the other. An orchestrator is a run whose agent
starts sessions on the projects of its project group and talks to them.

What serves it is one long-running service of this user's (whichever it is: a process listening on
service_socket(), started by hand or by a systemd unit, never by a run). A run's host stage asks
it for a socket of the run's own (serve.py beside this file: `delegation_serve`), and mounts the
directory it answers with read-only at /run/delegation in the container; it asks it to close that
socket once the run is over.

The service, on service_socket(): one request a connection, a JSON line {"v": 1, "op": …, "args": …},
one answer, a JSON line {"ok": …} or {"error": {"kind": …, "message": …}}:

    hello                                   {"pid": …}: it answers
    open   {run_id, group, role, owner_pid, max_sessions, roles, env, run_date?, agent?}
                                            {"dir": …}: the run's directory, holding its socket
                                            (SOCKET); `env` is the environment the sessions it starts
                                            run with (its starter's, as the driver interface had it
                                            before anything of the run was added), `roles` those it
                                            may start ([]: any but its own); a second open of a run
                                            replaces the first (a resumed run); `run_date` the day
                                            the run was created (yyyymmdd: its own branch's, which
                                            names its integration branches), else env's RUN_DATE;
                                            `agent` the run's agent (whose branchPrefix names them
                                            where the group sets none)
    close  {run_id}                         its socket is gone; the sessions it started run on

A run's socket, in the container: the same shape of request and answer, and nothing it sends is
trusted: every name and text is data, checked here for its shape and by the service for what it may
reach.

    group                                   {group, projects, roles, max, running}: what it may start
    start      {project, role, task, branch?, base?, target?, effort?}
                                            a new session on one of the group's projects: its view; on
                                            `branch`, an existing branch of its repo it works on and
                                            pushes to, else on a branch of its own, cut from `base`
                                            where given (not both); its work landing on `target` where
                                            given (its pull request's base); at `effort` (one of
                                            EFFORTS), else at its role's
    list                                    the sessions it started, running and ended: their views
    read       {id, after?}                 one of them: {session: view, events: [...], next, question}
                                            (events from the index `after` on; `next` is where to go on)
    send       {id, text}                   a message to it
    answer     {id, question, answers}      its open question answered: {question text: answer}
    interrupt  {id}                         stops what it is doing, not the session
    stop       {id}                         ends the session; it stays listed, to resume
    resume     {id}                         starts an ended one again, where it left off
    delete     {id}                         stops it if it runs and removes it from the session list,
                                            its branch and pull request left as they are: {id, run_id}
    wait       {ids?, timeout?}             a long poll: answered once one of those sessions (else every
                                            one it started) has changed since the previous answer to a
                                            wait (before the first: since the socket opened), or once
                                            `timeout` seconds (0 to WAIT, WAIT when left out) have passed:
                                            [{id, run_id, status, next, pull?}] of the changed ones, []
                                            when none did. Changed: new events, another status (a new
                                            question is a new event), or another CI status of the open
                                            pull request on its branch (as the dashboard shows it)
    branch     {project}                    the orchestrator's integration branch on the project's repo
                                            (its run's own branch's name), created at the head of the
                                            repo's default branch where it is not there: {branch, created}
    merge      {project, number}            pull request `number` of the project's repo merged into that
                                            integration branch, where it may be (open, no draft, CI
                                            passing on its head, approved, no changes requested):
                                            {number, merge_commit, merged_already}

A session's view: {id, run_id, project, role, status, title, said, started, exit}, its status one of
starting, working, idle, question, ended.

    contract.py open --run-id ID --group G --role R --owner-pid PID --max-sessions N --roles a,b --env-file F
    contract.py close --run-id ID
                                            the same by hand: open prints the run's directory
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import stat
import sys
from pathlib import Path

VERSION = 1
SOCKET = "sessions.sock"           # its name in the directory mounted into the container
CONTAINER_DIR = "/run/delegation"  # where that directory is in the container
TEXT = 100_000                     # characters of a task or a message
LINE = 4 * TEXT                    # bytes of a request's line
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")  # a project's or a role's name
SID = re.compile(r"[A-Za-z0-9_-]{1,64}")                  # a session's id, a question's
BRANCH = re.compile(r"(?![-./])(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])")  # a branch's name
EFFORTS = ("low", "medium", "high", "xhigh", "max")      # a session's reasoning effort
ANSWERS = 20                                              # questions one answer settles
WAIT = 600                                                # seconds a wait may last, at most
IDS = 100                                                 # sessions one wait names
NUMBER = 2_147_483_647                                    # a pull request's number, at most

# Each op's arguments: name → its kind (and whether it may be left out).
OPS = {
    "group": {},
    "start": {"project": "name", "role": "name", "task": "text", "branch": "branch?", "base": "branch?",
              "target": "branch?", "effort": "effort?"},
    "list": {},
    "read": {"id": "sid", "after": "index?"},
    "send": {"id": "sid", "text": "text"},
    "answer": {"id": "sid", "question": "sid", "answers": "answers"},
    "interrupt": {"id": "sid"},
    "stop": {"id": "sid"},
    "resume": {"id": "sid"},
    "delete": {"id": "sid"},
    "wait": {"ids": "sids?", "timeout": "seconds?"},
    "branch": {"project": "name"},
    "merge": {"project": "name", "number": "number"},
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
    elif kind == "branch":
        if not isinstance(value, str) or not BRANCH.fullmatch(value):
            raise Refused(f"{name}: a branch's name (letters, digits, '/', '.', '_', '-'; no '..')", "invalid")
    elif kind == "effort":
        if value not in EFFORTS:
            raise Refused(f"{name}: one of {', '.join(EFFORTS)}", "invalid")
    elif kind == "sid":
        if not isinstance(value, str) or not SID.fullmatch(value):
            raise Refused(f"{name}: an id of letters, digits, '_' and '-'", "invalid")
    elif kind == "sids":
        if not isinstance(value, list) or not value or len(value) > IDS:
            raise Refused(f"{name}: a list of 1 to {IDS} session ids", "invalid")
        for v in value:
            _check("sid", name, v)
    elif kind == "seconds":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= WAIT:
            raise Refused(f"{name}: a whole number of seconds from 0 to {WAIT}", "invalid")
    elif kind == "text":
        if not isinstance(value, str) or not value.strip() or len(value) > TEXT:
            raise Refused(f"{name}: text, up to {TEXT} characters", "invalid")
    elif kind == "number":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= NUMBER:
            raise Refused(f"{name}: a pull request's number, a whole number from 1 to {NUMBER}", "invalid")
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
    if op == "start" and checked["branch"] and checked["base"]:
        raise Refused("start: `branch` works on an existing branch, `base` cuts a new one: not both", "invalid")
    return op, checked


def ok(value) -> bytes:
    return json.dumps({"ok": value}, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"


def refusal(e: Refused) -> bytes:
    return json.dumps({"error": {"kind": e.kind, "message": str(e)}}, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"


# --- the service ---------------------------------------------------------------------------------

RUN_ID = re.compile(r"[0-9a-f]{6}")
SERVICE = "service.sock"
TIMEOUT = 30  # seconds the service may take to answer


def root(env=None) -> Path:
    """Where the service keeps its socket and every run's directory: $SANDBOX_DELEGATION_DIR, else
    one directory per user in /tmp, whatever started it (a systemd service has no $XDG_RUNTIME_DIR, a
    login shell has). Short, as a socket's path must be."""
    env = os.environ if env is None else env
    if env.get("SANDBOX_DELEGATION_DIR"):
        return Path(env["SANDBOX_DELEGATION_DIR"])
    return Path(f"/tmp/claude-sandbox-delegation-{os.getuid()}")


def service_socket(env=None) -> Path:
    return root(env) / SERVICE


# How to start the service, unless its caller says (a plugin that asks it, which knows what serves
# it: the orchestrator plugin names the orchestrator driver's unit, ORC-63).
START = "start the delegation service"


def _yours_alone(path: Path) -> bool:
    """The directory is this user's, not a link and closed to others; or not there (nothing listens)."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        return True
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077


def opening(args) -> dict:
    """An open's arguments, checked: what the service takes."""
    if not isinstance(args, dict):
        raise Refused("open takes its arguments as an object", "invalid")
    run_id, group, role = args.get("run_id"), args.get("group"), args.get("role", "")
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise Refused("run_id: a run's id, 6 hex chars", "invalid")
    _check("name", "group", group)
    if role:
        _check("name", "role", role)
    pid, most, roles, env = args.get("owner_pid"), args.get("max_sessions"), args.get("roles", []), args.get("env")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
        raise Refused("owner_pid: the process the run's socket lives as long as", "invalid")
    if isinstance(most, bool) or not isinstance(most, int) or most < 1:
        raise Refused("max_sessions: a number from 1 on", "invalid")
    if not isinstance(roles, list):
        raise Refused("roles: a list of role names", "invalid")
    for r in roles:
        _check("name", "roles", r)
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise Refused("env: the environment, names and values", "invalid")
    run_date = args.get("run_date") or env.get("RUN_DATE") or ""
    if not isinstance(run_date, str) or not re.fullmatch(r"([0-9]{8})?", run_date):
        raise Refused("run_date: the day the run was created, yyyymmdd", "invalid")
    agent = args.get("agent") or ""
    if not isinstance(agent, str) or not re.fullmatch(r"([a-z0-9-]{1,64})?", agent):
        raise Refused("agent: the run's agent's name", "invalid")
    return {"run_id": run_id, "group": group, "role": role or "", "owner_pid": pid, "max_sessions": most,
            "roles": list(roles), "env": env, "run_date": run_date, "agent": agent}


def ask_service(op, args, env=None, start=None):
    """What the service answers `op`; Refused with what it said, or that it does not answer, then
    `start`: how to start it."""
    env = os.environ if env is None else env
    start = start or START
    path = service_socket(env)
    # In /tmp anyone may make the directory first, and its socket would get the run's environment.
    if not env.get("SANDBOX_DELEGATION_DIR") and not _yours_alone(path.parent):
        raise Refused(f"the delegation service's directory {path.parent} is not yours alone (another user may have made it first): have it removed (sudo rm -r {path.parent}), then {start}",
                      "unreachable")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(TIMEOUT)
            s.connect(str(path))
            s.sendall(json.dumps({"v": VERSION, "op": op, "args": args}, separators=(",", ":")).encode() + b"\n")
            line = s.makefile("rb").readline()
    except OSError as e:
        raise Refused(f"the delegation service does not answer at {path} ({e.strerror or e}): {start}",
                      "unreachable") from None
    try:
        answer = json.loads(line)
    except ValueError:
        raise Refused("the delegation service hung up without an answer", "unreachable") from None
    if "error" in answer:
        raise Refused(str((answer["error"] or {}).get("message") or "refused"), str((answer["error"] or {}).get("kind") or "refused"))
    return answer.get("ok")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="contract.py", description="Asks the delegation service for a run's socket, or to close it.")
    ops = p.add_subparsers(dest="op", required=True)
    o = ops.add_parser("open")
    o.add_argument("--run-id", required=True)
    o.add_argument("--group", required=True)
    o.add_argument("--role", default="")
    o.add_argument("--owner-pid", type=int, required=True)
    o.add_argument("--max-sessions", type=int, default=3)
    o.add_argument("--roles", default="")
    o.add_argument("--env-file", required=True, help="the starter's environment, a JSON object")
    o.add_argument("--how-to-start", default="", help="what to say to start the service, where it does not answer")
    c = ops.add_parser("close")
    c.add_argument("--run-id", required=True)
    opts = p.parse_args(argv)
    try:
        if opts.op == "close":
            ask_service("close", {"run_id": opts.run_id})
            return 0
        try:
            env = json.loads(Path(opts.env_file).read_text())
        except (OSError, ValueError) as e:
            raise Refused(f"the starter's environment ({opts.env_file}) cannot be read: {e}", "invalid") from None
        args = opening({"run_id": opts.run_id, "group": opts.group, "role": opts.role, "owner_pid": opts.owner_pid,
                        "max_sessions": opts.max_sessions, "roles": [r for r in opts.roles.split(",") if r], "env": env})
        print(ask_service("open", args, start=opts.how_to_start)["dir"])
        return 0
    except Refused as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
