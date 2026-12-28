#!/usr/bin/env python3
"""The command line driver: `run.sh`. In a terminal, a run is a session of the sandbox's session
daemon with this terminal attached to it: closing the terminal, or detaching (Ctrl-P Ctrl-Q),
leaves it running, and the web UI lists it as it lists its own.

    run.sh [a run's arguments]   starts the run and attaches this terminal to it
    run.sh [them] --chat         starts it as a chat session, prints the session's id, and ends as it ends, with its
                                 exit status; with or without a terminal (INST-111)
    run.sh --list                the sessions held on this machine, whoever started them
    run.sh --attach <id>         attaches this terminal to one of them (by session or run id)
    run.sh --stop <id>           stops one and forgets it
    run.sh --log <id>            prints the end of the logs of the run's own containers, also once the session has ended,
                                 with or without a terminal (INST-163)
    run.sh --sweep-runs          deletes for good the runs kept after their last session was deleted
                                 that nothing keeps any more (SVC-61), with or without a terminal
    run.sh --export FILE         writes all that the user has entered into FILE; --import FILE enters what one holds (carry.py), with or
                                 without a terminal

Without a terminal (a pipe, a script) any other run is refused: every run is a session of the daemon. All this adds to
the driver interface (src/interfaces/driver/host) is the launcher beside it, the name the usage is
printed under, how sessions read in a terminal, and its token: run.sh is the one driver that is no container of the
stack's, so it asks the Docker broker for the driver's each time it runs (SEC-125)."""
import datetime
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import carry  # noqa: E402
from interfaces.driver.host import Die, records, refuse, runs, say, sessions, terminal  # noqa: E402

COLUMNS = ("SESSION", "PROJECT", "RUN", "ROLE", "PARENT", "STATUS", "STARTED", "TITLE")
OURS = ("       {0} --list           the sessions held on this machine, whoever started them\n"
        "       {0} --attach <id>    attach this terminal to one (Ctrl-P Ctrl-Q detaches; it runs on)\n"
        "       {0} --stop <id>      stop one and forget it\n"
        "       {0} --log <id>       print the end of its run's own containers' logs\n"
        "       {0} --sweep-runs     delete for good the kept runs nothing keeps any more\n" + carry.HELP)
STOPPING = 30  # seconds a stopped session is given to end
STACK = ROOT / "src/orchestration/host/stack.py"  # the runtime's program that asks the broker, which is its to ask (install.sh starts it too)


class Stopped(Exception):
    """A program this started has said why run.sh cannot go on."""


def broker(op, prog, text=b""):
    """What the Docker broker answers, as the runtime's program prints it, `text` on its input."""
    done = subprocess.run([sys.executable, "-I", str(STACK), op, Path(prog).name], input=text, stdout=subprocess.PIPE)
    if done.returncode:
        raise Stopped
    return done.stdout


def prove(prog):
    """SEC-125: this process the driver's, by the token that the Docker broker gives it."""
    sessions.go_by(broker("token", prog).decode())


def connect(prog):
    prove(prog)
    return sessions.connect()


def status(s):
    """A session's status as a list says it: what its agent does, or how it ended."""
    if s["exit"] is None:
        return s["status"] or "starting"
    return "ended" if s["exit"] == 0 else f"ended ({s['exit']})"


def listing(summaries):
    """The sessions as lines for a terminal: a row each under the columns' names, the running ones
    first, each group oldest first; one line saying so when there are none."""
    if not summaries:
        return ["No sessions."]
    rows = [COLUMNS]
    for s in sorted(summaries, key=lambda s: (s["exit"] is not None, s["started"])):
        meta = s.get("meta") or {}
        started = datetime.datetime.fromtimestamp(s["started"]).strftime("%Y-%m-%d %H:%M")
        title = " ".join(str(s.get("title") or "").split())
        where = meta.get("project") or (f"@{meta['group']}" if meta.get("group") else "-")  # a project group's run: @group
        rows.append((s["id"], where, s["run_id"] or "-", meta.get("role") or "-", meta.get("parent") or "-", status(s), started,
                     title[:60] + ("…" if len(title) > 60 else "")))
    widths = [max(len(row[i]) for row in rows) for i in range(len(COLUMNS) - 1)]
    return ["  ".join([*(cell.ljust(width) for cell, width in zip(row, widths)), row[-1]]).rstrip() for row in rows]


def in_a_terminal():
    """Whether someone sits at this: what they type and what they are shown are both a terminal's."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def attached(held, s, prog, **how):
    """This terminal on the session `s` until it ends or the terminal detaches: the exit status.
    One that ended here is forgotten, as its end was seen; a detached one runs on, and how to get
    back to it is said."""
    how, code = terminal.attach(held, s["id"], **how)
    if how == "detached":
        say(f"\r\n⏏  Detached: session {s['id']} runs on.  {prog} --attach {s['id']}   {prog} --stop {s['id']}", file=sys.stderr)
        return 0
    try:
        held.remove(s["id"])
    except sessions.NotFound:
        pass  # another terminal attached to it forgot it first
    return code if code >= 0 else 128 - code


def named(argv, opts):
    """run.sh's arguments with the run's id among them, and which run they name."""
    run_id = opts["run_id"] or secrets.token_hex(3)
    return argv if opts["run_id"] else [*argv, "--run-id", run_id], {
        "project": opts["project"] or "", "run_id": run_id, "group": opts["group"] or ""}


def held_run(held, argv, opts, prog):
    """The run `argv` asks for, as a session with this terminal attached to it."""
    args, of = named(argv, opts)
    started = held.terminal(args, title=opts["task"], size=terminal.size_of(1), **of)
    if not started["new"]:
        say(f"▶  Run {of['run_id']} is running already: attached to its session {started['session']['id']}.", file=sys.stderr)
    return attached(held, started["session"], prog, redraw=not started["new"])


def chat(held, argv, opts):
    """The run `argv` asks for, as a chat session of the daemon's, its id printed: its exit status, once it has ended, and what the run
    printed that is no message of its chat: why it did not start, say."""
    args, of = named(argv, opts)
    started = held.chat(args, **of)
    if not started["new"]:
        say(f"▶  Run {of['run_id']} is running already, as this session:", file=sys.stderr)
    sid = started["session"]["id"]
    say(sid)
    code = held.wait(sid)
    try:
        for event in held.snapshot(sid)["events"]:
            if event["type"] == "boot":
                say(event["text"].rstrip("\n"))
    except sessions.NotFound:
        pass  # deleted as it ended
    return code


def stop(held, s):
    """Stops the session `s` and forgets it."""
    held.stop(s["id"])
    for _ in range(STOPPING * 10):
        if held.get(s["id"])["exit"] is not None:
            break
        time.sleep(0.1)
    held.remove(s["id"])
    say(f"Stopped {s['id']}.")
    return 0


def show_logs(held, s):
    """INST-163: each container's log under a line that names it."""
    for one in held.log(s["id"]):
        say(f"▸ {one['container']}")
        if text := one["log"].removesuffix("\n"):
            say(text)
    return 0


def main(argv, prog="run.sh"):
    try:
        if argv == ["--sweep-runs"]:  # SVC-61
            prove(prog)
            return records.sweep_now(dict(os.environ), say)
        if argv[:1] in (["--export"], ["--import"]):
            return carry.run(argv, lambda op, text: broker(op, prog, text))
        if argv == ["--list"]:
            say("\n".join(listing(connect(prog).list())))
            return 0
        if argv[:1] in (["--attach"], ["--stop"], ["--log"]) and len(argv) == 2:
            held = connect(prog)
            s = held.find(argv[1])
            if argv[0] == "--stop":
                return stop(held, s)
            if argv[0] == "--log":
                return show_logs(held, s)
            if not in_a_terminal():
                raise sessions.Conflict("--attach needs a terminal")
            return attached(held, s, prog, redraw=s["exit"] is None)
        try:
            opts = runs.parse(argv)
        except runs.Usage:  # the run's usage is printed with why: ours goes with it
            code = runs.main(argv, prog=prog)
            say(OURS.format(prog), file=sys.stderr)
            return code
        if opts["chat"]:
            return chat(connect(prog), argv, opts)
        # A run is a session, with this terminal attached: without one (a pipe, a script) there is nothing to attach.
        if not in_a_terminal():
            raise sessions.Conflict(f"{prog} needs a terminal: start it in one, or start the run from the web UI")
        return held_run(connect(prog), argv, opts, prog)
    except (sessions.Failed, sessions.NotFound, sessions.Conflict, ValueError, Die) as e:
        return refuse(Die(str(e)), Path(prog).name)  # LOG-03: the launcher, by its name
    except Stopped:
        return 1
    except KeyboardInterrupt:  # as it waits for a chat, which runs on
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], prog=os.environ.pop("SANDBOX_RUN_SH", "run.sh")))
