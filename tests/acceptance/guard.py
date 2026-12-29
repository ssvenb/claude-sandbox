"""What ends what a pytest process leaves behind, however that process goes: at its end, interrupted, or killed (an xdist worker, a run that is cut off), when no fixture's teardown
runs any more (#537). A process beside it, in a session of its own, which waits for its end and then kills each process

    started with one of its marks in its environment (a block of ports of its own, services.py's Block; its CLAUDE_SANDBOX_PLAN_PLACE; the HOME of a test of its), forked from it
    and still its image, or below one of these,

and removes the directories and files it was told of. Another process's guard it leaves alone: an xdist worker, started by a run's first process with that one's marks, ends with it, and
has its own to end what it leaves. It holds the blocks' locks with the pytest process, so that no other run has a block, and processes with it in their
environment, before these are gone.

    guard = Guard()               started, for this process
    guard.holds(value, lock)      the block `value`, whose lock the open file `lock` has; guard.drops(value): it is given back, nothing of it runs
    guard.home(path)              the HOME of a test: marks what runs there, where it is a directory of the temporary files' (never the user's own)
    guard.removes(path)           a directory or a file that goes with this process, where it is still there

Linux alone (pidfd_open(2), /proc): elsewhere it does nothing."""
from __future__ import annotations

import contextlib
import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

BLOCK, PLACE = "CLAUDE_SANDBOX_SERVICES", "CLAUDE_SANDBOX_PLAN_PLACE"
WITHIN = 30.0  # seconds for all of them to be gone, killed


class Guard:
    def __init__(self):
        self.socket = None
        if not hasattr(os, "pidfd_open"):
            return
        self.socket, its = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        this = os.pidfd_open(os.getpid())
        try:
            self.process = subprocess.Popen([sys.executable, "-I", "-S", os.path.abspath(__file__), str(this), str(its.fileno()), str(os.fstat(self.socket.fileno()).st_ino)],
                                            pass_fds=(this, its.fileno()), env={}, cwd="/", start_new_session=True,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            os.close(this)
            its.close()
        if os.environ.get(PLACE):  # the root's conftest.py gives each pytest process one
            self._tell({"mark": f"{PLACE}={os.environ[PLACE]}"})

    def _tell(self, what: dict, *fds) -> None:
        if self.socket is not None:
            with contextlib.suppress(OSError):  # it is gone: the fixtures' teardown is what is left
                socket.send_fds(self.socket, [json.dumps(what).encode()], fds)

    def holds(self, value: str, lock) -> None:
        self._tell({"mark": f"{BLOCK}={value}"}, lock.fileno())

    def drops(self, value: str) -> None:
        self._tell({"unmark": f"{BLOCK}={value}"})

    def home(self, path) -> None:
        if os.path.realpath(path).startswith(os.path.realpath(tempfile.gettempdir()) + os.sep):
            self._tell({"mark": f"HOME={path}"})

    def removes(self, path) -> None:
        self._tell({"removes": str(path)})


# --- the process beside it ---------------------------------------------------------------------------------

def left(marks, inode: str) -> set:
    """The processes there are of the one that has gone: see the module's docstring. `inode`: its socket's, which a process forked from it has open and one that it started has not."""
    needles, found, children = {os.fsencode(m) for m in marks}, set(), {}
    for entry in filter(str.isdigit, os.listdir("/proc")):
        pid = int(entry)
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if os.fsencode(os.path.abspath(__file__)) in f.read().split(b"\0"):
                    continue
            with open(f"/proc/{pid}/stat", "rb") as f:
                state, parent = f.read().rsplit(b")", 1)[1].split()[:2]
            if state == b"Z":
                continue
            children.setdefault(int(parent), []).append(pid)
            with open(f"/proc/{pid}/environ", "rb") as f:
                if needles & set(f.read().split(b"\0")):
                    found.add(pid)
                    continue
            for fd in os.listdir(f"/proc/{pid}/fd"):
                with contextlib.suppress(FileNotFoundError):
                    if os.readlink(f"/proc/{pid}/fd/{fd}") == f"socket:[{inode}]":
                        found.add(pid)
                        break
        except (OSError, ValueError):  # it has gone, or is another user's
            continue
    looking = list(found)
    while looking:
        new = [pid for pid in children.get(looking.pop(), []) if pid not in found]
        found.update(new)
        looking += new
    return found


def send(pids, signum: int) -> None:
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signum)


def end(marks, inode: str) -> None:
    until = time.monotonic() + WITHIN
    while time.monotonic() < until:
        stopped: set = set()
        while new := left(marks, inode) - stopped:  # stopped first, so that none starts another, or loses its parent, between being found and killed
            send(new, signal.SIGSTOP)
            stopped |= new
        if not stopped:
            return
        send(stopped, signal.SIGKILL)
        time.sleep(0.05)


def main(whose: int, told: int, inode: str) -> None:
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, signal.SIG_IGN)
    marks, paths, said = {}, set(), socket.socket(fileno=told)
    waiting = select.poll()
    waiting.register(whose, select.POLLIN)
    waiting.register(said, select.POLLIN)
    while True:
        ready = {fd for fd, _ in waiting.poll()}
        if said.fileno() in ready:  # read to its end before the process's own is looked at
            what, fds, _, _ = socket.recv_fds(said, 1 << 16, 1)
            if not what:
                waiting.unregister(said)
                continue
            for word, its in json.loads(what).items():
                if word == "mark":
                    marks[its] = fds
                elif word == "unmark":
                    for fd in marks.pop(its, ()):
                        os.close(fd)
                elif word == "removes":
                    paths.add(its)
        elif whose in ready:
            break
    end(marks, inode)
    for path in paths:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                os.unlink(path)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
