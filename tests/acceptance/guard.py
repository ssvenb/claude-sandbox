"""What ends what a pytest process leaves behind, however that process goes: at its end, interrupted, or killed (an xdist worker, a run that is cut off), when no fixture's teardown
runs any more (#537). A process beside it, in a session of its own, which waits for its end and then kills each process

    started with one of its marks in its environment (a block of ports of its own, services.py's Block; its CLAUDE_SANDBOX_PLAN_PLACE; the HOME of a test of its), forked from it
    and still its image, or below one of these,

then, in this machine's own Docker, the containers and networks with a label of its, and those of an address range it holds (real_docker.py), and removes the directories and files it was told of. Another process's guard it leaves alone: an xdist worker, started by a run's first process with that one's marks, ends with it, and
has its own to end what it leaves. Last it takes away the lock that pytest has on the directory of the process's run (pytest-of-<user>/pytest-<n>/.lock): a killed one leaves it, and
the runs after it then leave that directory alone for three days, where otherwise they keep the last three. It holds the locks of the blocks and the ranges with the pytest process, so that no other run has one, and
processes or networks with it, before these are gone.

    guard = Guard()               started, for this process
    guard.holds(kind, value, lock=None)     BLOCK a block; LABEL a Docker label, `name=value`; RANGE an address range: whose lock the open file `lock` has
    guard.drops(kind, value)      it is given back: nothing of it is there
    guard.home(path)              the HOME of a test: marks what runs there, and the containers and networks of its runs (the sandbox service labels each with its HOME), where it is a directory of the temporary files' (never the user's own)
    guard.removes(path)           a directory or a file that goes with this process, where it is still there

Linux alone (pidfd_open(2), /proc): elsewhere it does nothing."""
from __future__ import annotations

import contextlib
import glob
import hashlib
import ipaddress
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

BLOCK, PLACE, HOME = "CLAUDE_SANDBOX_SERVICES", "CLAUDE_SANDBOX_PLAN_PLACE", "HOME"  # the marks in an environment, by their variable
LABEL, RANGE = "label", "range"
WITHIN = 30.0  # seconds for all of them to be gone, killed


class Guard:
    def __init__(self):
        self.socket = None
        if not hasattr(os, "pidfd_open"):
            return
        self.socket, its = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        this = os.pidfd_open(os.getpid())
        try:
            subprocess.run([sys.executable, "-I", "-S", os.path.abspath(__file__), str(this), str(its.fileno()), str(os.fstat(self.socket.fileno()).st_ino),
                                             str(os.getpid()), os.environ.get("PYTEST_DEBUG_TEMPROOT") or tempfile.gettempdir(), shutil.which("docker") or ""],
                                            pass_fds=(this, its.fileno()), env={}, cwd="/", start_new_session=True,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        finally:
            os.close(this)
            its.close()
        if os.environ.get(PLACE, "").endswith(f"-{os.getpid()}"):  # the root's conftest.py gives each pytest process one; any other is that of whoever started this one
            self.holds(PLACE, os.environ[PLACE])

    def _tell(self, what: dict, *fds) -> None:
        if self.socket is not None:
            with contextlib.suppress(OSError):  # it is gone: the fixtures' teardown is what is left
                socket.send_fds(self.socket, [json.dumps(what).encode()], fds)

    def holds(self, kind: str, value: str, lock=None) -> None:
        self._tell({"holds": [kind, value]}, *([lock.fileno()] if lock is not None else []))

    def drops(self, kind: str, value: str) -> None:
        self._tell({"drops": [kind, value]})

    def home(self, path) -> None:
        if os.path.realpath(path).startswith(os.path.realpath(tempfile.gettempdir()) + os.sep):
            self.holds(HOME, str(path))
            self.holds(LABEL, f"claude-sandbox.home={hashlib.sha256(os.path.realpath(path).encode()).hexdigest()[:16]}")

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


def clear(docker: str, labels, ranges) -> None:
    """The containers and the networks with one of these labels, or on a network in one of these ranges, removed; a container that is on another network too is only taken off this one."""
    def ask(*args) -> str:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            return subprocess.run([docker, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False).stdout
        return ""
    containers, networks, held = set(), set(), [ipaddress.ip_network(r) for r in ranges]
    for found, listed in ((containers, ("ps", "--all")), (networks, ("network", "ls"))):  # each once: a run of the tests has hundreds of labels
        for line in ask(*listed, "--no-trunc", "--format", "{{.ID}} {{.Labels}}").splitlines():
            one, _, its = line.partition(" ")
            if not set(labels).isdisjoint(its.split(",")):
                found.add(one)
    on: dict = {}
    for name in ask("network", "ls", "--quiet", "--no-trunc").split() if held else ():
        for its in json.loads(ask("network", "inspect", name) or "[]"):
            subnets = [ipaddress.ip_network(c["Subnet"]) for c in (its.get("IPAM") or {}).get("Config") or [] if ":" not in c.get("Subnet", ":")]
            if any(s.overlaps(h) for s in subnets for h in held):
                on[name] = list(its.get("Containers") or {})
    for name, there in on.items():
        for cid in there:
            its = json.loads(ask("container", "inspect", cid) or "[]")
            if its and {n["NetworkID"] for n in its[0]["NetworkSettings"]["Networks"].values()} <= set(on):
                containers.add(cid)
            else:
                ask("network", "disconnect", "--force", name, cid)
    if containers:
        ask("rm", "--force", "--volumes", *containers)
    for name in networks | set(on):
        ask("network", "rm", name)


def unlock(pid: str, temporary: str) -> None:
    """The locks of pytest's own that the process `pid` had, which it is to have taken away itself at its end."""
    for lock in glob.glob(os.path.join(glob.escape(temporary), "pytest-of-*", "pytest-*", ".lock")):
        with contextlib.suppress(OSError):  # another user's, or gone
            with open(lock) as f:
                its = f.read().strip() == pid
            if its:
                os.unlink(lock)


def main(whose: int, told: int, inode: str, pid: str, temporary: str, docker: str) -> None:
    if os.fork():  # not below the pytest process: who kills that with all below it leaves this one
        os._exit(0)
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, signal.SIG_IGN)
    held, paths, said = {}, set(), socket.socket(fileno=told)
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
                if word == "holds":
                    held[tuple(its)] = fds
                elif word == "drops":
                    for fd in held.pop(tuple(its), ()):
                        os.close(fd)
                elif word == "removes":
                    paths.add(its)
        elif whose in ready:
            break
    end([f"{kind}={value}" for kind, value in held if kind not in (LABEL, RANGE)], inode)
    labels, ranges = ([value for kind, value in held if kind == one] for one in (LABEL, RANGE))
    if docker and (labels or ranges):
        clear(docker, labels, ranges)
    for path in paths:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                os.unlink(path)
    unlock(pid, temporary)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), *sys.argv[3:])
