#!/usr/bin/env python3
"""One job of a job executor's (executor.py), with everything it starts (REQUIREMENTS.md › Services › Jobs): a
process of its own that starts the job and is a child subreaper, so that a process the job started, though it left
its parent, its process group and its session, is handed to this one by the kernel, which finds it and ends it
(SVC-42, JOB-11).

    supervisor.py CONTROL GRACE FDS COMMAND...
        CONTROL   a socket's descriptor: `kill` ends the job and all it started, `term` sends the job a SIGTERM; its
                  end (the executor went) ends them too. It is told `exit N` once the job itself has ended
        GRACE     seconds what the job left has after a SIGTERM, before its SIGKILL, once the job has ended (JOB-11: a
                  run's job); 0: killed at once
        FDS       the descriptors the job inherits besides its standard ones, separated by commas ("" for none)

It ends once nothing of the job's runs any more. What runs it learns from the process table alone, and looks there
only once the job has ended, or is killed (POLL-36). The standard library alone, loaded without site-packages.
"""
import ctypes
import os
import select
import signal
import socket
import subprocess
import sys
import time

PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36  # Linux's prctl(2)
STUCK = 10.0  # seconds a process that does not die of a SIGKILL (another user's, one in the kernel) is waited for
LOOK = 0.02


def below() -> list[int]:
    """Every process below this one that runs, by the process table: each was started by the job, or by what it started."""
    children: dict = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as f:
                state, parent = f.read().rsplit(b")", 1)[1].split()[:2]
        except (OSError, IndexError):
            continue
        children.setdefault(int(parent), []).append((int(entry), state))
    found, looking = [], [os.getpid()]
    while looking:
        for pid, state in children.get(looking.pop(), ()):
            looking.append(pid)
            if state not in (b"Z", b"X"):
                found.append(pid)
    return found


def send(pids, sig) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass  # gone meanwhile, or not this user's to signal


class Supervisor:
    def __init__(self, control: socket.socket, grace: float):
        self.control, self.grace = control, grace
        self.job = None
        self.said = b""

    def reap(self) -> None:
        """What ended below this process, taken note of: the job's own status told."""
        while True:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            if self.job is not None and pid == self.job.pid and self.job.returncode is None:
                self.job.returncode = os.waitstatus_to_exitcode(status)
                try:
                    self.control.sendall(f"exit {self.job.returncode}\n".encode())
                except OSError:
                    pass

    def asked(self, within: float) -> str:
        """What the executor asks next, `kill` where it went; "" where nothing within that many seconds."""
        if b"\n" not in self.said:
            ready, _, _ = select.select([self.control, WOKEN], [], [], within)
            if WOKEN in ready:
                os.read(WOKEN, 1 << 10)
            if self.control in ready:
                try:
                    data = self.control.recv(1 << 10)
                except OSError:
                    data = b""
                if not data:
                    return "gone"
                self.said += data
        if b"\n" not in self.said:
            return ""
        word, _, self.said = self.said.partition(b"\n")
        return word.decode()

    def watch(self) -> bool:
        """Until the job has ended, or is to: whether what it leaves is given its GRACE."""
        while True:
            self.reap()
            if self.job.returncode is not None:
                return self.grace > 0
            word = self.asked(60.0)
            if word == "term":
                self.job.send_signal(signal.SIGTERM)
            elif word:
                return word == "gone" and self.grace > 0

    def end(self, graceful: bool) -> None:
        """Everything below this process ended."""
        until, told = time.monotonic() + self.grace, set()
        while graceful and time.monotonic() < until:
            left = below()
            if not left:
                break
            send(set(left) - told, signal.SIGTERM)
            told.update(left)
            if self.asked(LOOK) == "kill":
                break
            self.reap()
        until = time.monotonic() + STUCK
        while (left := below()) and time.monotonic() < until:
            send(left, signal.SIGKILL)
            time.sleep(LOOK)
            self.reap()
        self.reap()


def main(argv: list) -> int:
    global WOKEN
    control, grace, fds, command = socket.socket(fileno=int(argv[0])), float(argv[1]), argv[2], argv[3:]
    control.set_inheritable(False)
    prctl = ctypes.CDLL(None).prctl
    if prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        sys.exit("the job's supervisor cannot take what it starts under it (prctl): it is not started")
    WOKEN, wake = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
    signal.set_wakeup_fd(wake, warn_on_full_buffer=False)
    for sig in (signal.SIGCHLD, signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # the executor's to say when: not the terminal's, nor systemd's
        signal.signal(sig, lambda *_: None)
    it = Supervisor(control, grace)
    kept = [int(fd) for fd in fds.split(",") if fd]
    dies_with_us = signal.SIGTERM if grace else signal.SIGKILL
    it.job = subprocess.Popen(command, start_new_session=True, pass_fds=kept,
                              preexec_fn=lambda: prctl(PR_SET_PDEATHSIG, int(dies_with_us), 0, 0, 0))
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):  # the job's alone: they end with it
        os.dup2(null, fd)
    for fd in kept:
        os.close(fd)
    it.end(it.watch())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
