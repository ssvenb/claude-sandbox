#!/usr/bin/env python3
"""The sessions that a sandbox service of before stage 4's part 4.3b2, a systemd user unit, has: listed and ended, as install.sh
updates to that part (STK-19; ARCHITECTURE.md › The update to part 4.3b2). It answers in version 1 of the wire on its unix socket,
as one of before stage 3, whose three requests are written here by hand; else in version 2 at its address, where `list` and `stop`
are as they were. Run by installer.py with the checkout's own Python, as answering.py is.

    ending.py running ROOT       the sessions that run, on standard output, in JSON: [{"id", "project", "title"}]; null, and why on
                                 standard error, where no such service answers
    ending.py stop [ID]... ROOT  these stopped, all at once; back once every session has ended and the service keeps no run as open
                                 or ending, or after 120 s
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for common.host and the service client
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.host import say, warn  # noqa: E402
from interfaces.service.host.client import Client, Error, result, state_place  # noqa: E402

SERVICE = "sandbox"
DIRECTORY = "sessions"  # its directory, where a service of before stage 3 listens
WITHIN = 120.0  # seconds the sessions have to end
AGAIN = 0.5  # seconds between two looks at whether they have
ANSWER = 10.0  # seconds an answer may take


def version_1(op: str, **args):
    """What the service on the unix socket answers to `op`: version 1 of the wire, the driver's request, which has no token."""
    try:
        folder = os.open(state_place() / DIRECTORY, os.O_PATH | os.O_DIRECTORY)
        try:
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(ANSWER)
                conn.connect(f"/proc/self/fd/{folder}/daemon.sock")  # an address has room for 107 bytes
                with conn.makefile("rwb") as lines:
                    for name, given in (("hello", {}), (op, args)):  # hello first, on each connection
                        lines.write(json.dumps({"v": 1, "op": name, "args": given}).encode() + b"\n")
                        lines.flush()
                        said = result(lines.readline(), f"the {SERVICE} service's {name}")
                    return said
        finally:
            os.close(folder)
    except OSError as e:
        raise Error("failed", f"the {SERVICE} service of before does not answer on its socket ({e.strerror or e})") from None


def of_before():
    """How the service of before is asked: ask(op, **args), its result or Error."""
    try:
        version_1("hello")
        return version_1
    except Error:
        return Client(SERVICE, timeout=ANSWER).call


def running(ask) -> list[dict]:
    """The sessions that run: of each its id, its project (`@` and its project group where it has none, or the directory of a run without either) and its title."""
    def project(meta: dict) -> str:
        return meta.get("project") or (f"@{meta['group']}" if meta.get("group") else meta.get("cwd") or "")
    return [{"id": s["id"], "project": project(s.get("meta") or {}), "title": s.get("title") or ""} for s in ask("list") if s["exit"] is None]


def over(ask) -> bool:
    """Whether every session has ended and no run is open or ending: a run's record goes last, once its job has ended."""
    return not running(ask) and not any((state_place() / DIRECTORY / "runs").glob("*/run.json"))


def stop(ask, ids: list[str], within: float = WITHIN) -> bool:
    """The sessions `ids` stopped, each once and none waiting for another; whether all was over in that time."""
    def one(sid: str) -> None:
        with suppress(Error):  # it has ended by itself; where it has not, over() finds it running
            ask("stop", id=sid)
    until = time.monotonic() + within
    for sid in ids:
        threading.Thread(target=one, args=(sid,), daemon=True).start()
    while time.monotonic() < until:
        with suppress(Error):  # it is away: systemd starts one again that crashed
            if over(ask):
                return True
        time.sleep(AGAIN)
    return False


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("running", "stop"):
        say(__doc__, file=sys.stderr)
        return 2
    ask = of_before()
    if argv[0] == "stop":
        if not stop(ask, argv[1:-1]):
            warn("install.sh", f"not every session has ended within {WITHIN:.0f} s: the new sandbox service ends the rest, without their exit hooks")
        return 0
    try:
        found = running(ask)
    except Error as e:
        warn("install.sh", f"the sandbox service of before does not say which sessions run ({e.message}): the new one ends any there is, without its exit hooks")
        found = None
    say(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
