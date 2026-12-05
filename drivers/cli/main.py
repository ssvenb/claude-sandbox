#!/usr/bin/env python3
"""The command line driver: `run.sh`, a run in this terminal, and what is held on this machine
whoever started it (`run.sh --list`: the sessions of the sandbox's session daemon, the web UI's
among them). All it adds to the driver interface (src/interfaces/driver/host) is the launcher
beside it, the name the usage is printed under, and how a list of sessions reads in a terminal."""
import datetime
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from interfaces.driver.host import runs, sessions  # noqa: E402

COLUMNS = ("SESSION", "PROJECT", "RUN", "ROLE", "STATUS", "STARTED", "TITLE")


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
        rows.append((s["id"], meta.get("project") or "-", s["run_id"] or "-", meta.get("role") or "-", status(s), started,
                     title[:60] + ("…" if len(title) > 60 else "")))
    widths = [max(len(row[i]) for row in rows) for i in range(len(COLUMNS) - 1)]
    return ["  ".join([*(cell.ljust(width) for cell, width in zip(row, widths)), row[-1]]).rstrip() for row in rows]


def main(argv, prog="run.sh"):
    if argv == ["--list"]:
        try:
            print("\n".join(listing(sessions.connect().list())), flush=True)
        except sessions.Failed as e:
            print(f"❌ {e}", file=sys.stderr, flush=True)
            return 1
        return 0
    code = runs.main(argv, prog=prog)
    try:
        runs.parse(argv)
    except runs.Usage:  # the run's usage was printed: ours goes with it
        print(f"       {prog} --list   the sessions held on this machine, whoever started them", file=sys.stderr, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], prog=os.environ.pop("SANDBOX_RUN_SH", "run.sh")))
