#!/usr/bin/env python3
"""Holds one session's process, so that it outlives the session daemon (sessions.py: a restart, an
update) and whichever driver started it.

    holder.py ADDRESSES SESSION [--pty ROWSxCOLS] -- ARGV...

Runs ARGV on pipes (a chat: stdout and stderr merged), or with --pty on a terminal of its own of
that size (a run someone attaches their terminal to), in a session of its own. ADDRESSES is the services' addresses
as the daemon has them (the process it holds may have others). What the holder finds on its own standard input, the run's plan
(USR-02), it hands the process on a descriptor, which PLAN_VARIABLE in the process's environment names, unread.

It has the token of `holder@<session>` in its environment, which the process it holds does not get, and
connects with it to the sandbox service (SBX-27), again and again where that goes: the op `hold_session`,
a stream (it says with it up to which byte its process has printed) whose first answer {"from": N} says from which byte of the output on
the service wants it. Then the holder sends {"o": base64} as it comes and, once the process has ended, {"exit": code}, and the service
{"have": N}, up to which byte the output is in the session's log: until then the holder keeps it, in memory, and writes nothing of the
session's anywhere; {"in": base64}, {"eof": true} (closes its stdin; nothing on a terminal, which is
hung up instead), {"size": [rows, cols]} for a terminal that changed its size, and {"hangup": true}, which stops
it. The holder leaves once the service has ended the stream: it has heard how the process ended. A process that prints more than KEEPS bytes
which the service does not have waits, as on any full pipe, until it does.

A session the service does not keep, or has taken as ended (SBX-28), it refuses: then the process is hung up,
which has a run end its container and hooks, killed where that does not end it (SBX-29).
"""
import base64
import fcntl
import os
import queue
import signal
import stat
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as the daemon starts it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import get_logger  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.connection import Unreachable, greet  # noqa: E402

LOG = get_logger("sandbox service")
PLAN_VARIABLE = "SANDBOX_PLAN_FD"  # where a run's process finds the descriptor its plan is on
KEEPS = 64 << 20  # bytes of what the process printed that are kept while the service does not have them
HANGUP = 75  # seconds a process hung up has to end (a run's exit hooks have 60: SBX-05)
AGAIN = 0.5  # seconds between two tries to reach the service (SBX-27: at least one a second)
PART = 1 << 18  # bytes of output sent at once: a line of the wire is at most 1 MiB


def resize(fd, rows, cols):
    """The terminal's size, which its foreground process hears of (SIGWINCH)."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def on_terminal(argv, rows, cols, **how):
    """ARGV on a terminal of its own, which it controls (so Ctrl-C and a resize reach what runs in
    it): its process, and the terminal's other end, to read and to write. The process is waited for
    through what this hands back: let go of, that would reap one that had ended already (#305)."""
    ours, theirs = os.openpty()
    resize(ours, rows, cols)
    child = subprocess.Popen(argv, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True, **how,
                             preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    os.close(theirs)
    return child, ours


class Holder:
    """The process of session `session`, what it printed as long as the service does not have it, and the connection that tells it.
    `how`: more of how the process is started."""

    def __init__(self, session: str, argv: list, size=None, **how):
        self.session, self.terminal = session, size is not None
        if self.terminal:
            self.child, self.out = on_terminal(argv, *size, **how)
            self.into = self.out
        else:
            self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          start_new_session=True, **how)  # a group of its own, to stop as one
            self.out, self.into = self.child.stdout.fileno(), self.child.stdin.fileno()
        self.changed = threading.Condition()  # over what follows
        self.first, self.kept = 0, bytearray()  # the output from byte `first` on
        self.code = None     # how the process ended, once it has and all it printed is here
        self.given_up = False  # the service refused the session: nothing more is kept of it
        self.inbox: queue.Queue = queue.Queue()

    @property
    def printed(self) -> int:
        """The byte the output reaches."""
        return self.first + len(self.kept)

    # --- the process ------------------------------------------------------------------------------------

    def feed(self):
        """Its input, in a thread of its own: a big prompt (pictures) must not stop the output being read."""
        while (data := self.inbox.get()) is not None:
            try:
                while data:
                    data = data[os.write(self.into, data):]
            except OSError:
                return
        if not self.terminal:  # a terminal is read from the same end: it is hung up, not closed
            os.close(self.into)

    def read(self):
        """What it prints, kept as it comes, and how it ended."""
        while True:
            with self.changed:
                self.changed.wait_for(lambda: len(self.kept) < KEEPS or self.given_up)
            try:
                data = os.read(self.out, 1 << 16)
            except OSError:
                data = b""
            if not data:
                break
            with self.changed:
                if not self.given_up:
                    self.kept += data
                self.changed.notify_all()
        code = self.child.wait()  # what ended it, as waitstatus_to_exitcode() has it: -N for signal N
        with self.changed:
            self.code = code
            self.changed.notify_all()
        self.inbox.put(None)

    def had(self, byte: int) -> None:
        """The service has the output up to that byte."""
        with self.changed:
            done = min(byte, self.printed) - self.first
            if done > 0:
                del self.kept[:done]
                self.first += done
                self.changed.notify_all()

    def signal(self, sig):
        """To the process and its group, which this process started."""
        try:
            os.killpg(self.child.pid, sig)
        except ProcessLookupError:
            pass

    # --- the service --------------------------------------------------------------------------------------

    def serve(self, token: str, env: dict) -> None:
        """Connected to the service until it has heard how the process ended, or refuses the session."""
        while True:
            try:
                conn = greet("sandbox", token, env, wait=0)
            except Unreachable:
                time.sleep(AGAIN)
                continue
            try:
                with self.changed:
                    end = self.printed
                conn.send("hold_session", {"session": self.session, "end": end})
                start = conn.answer("hold_session")["from"]
                conn.sock.settimeout(None)
                self.had(start)
                if self.attached(conn, start):
                    return
            except Unreachable:
                pass
            except wire.Error as e:
                if e.kind == "refused":
                    self.give_up(e.message)
                    return
                LOG.warning(f"session {self.session}: the sandbox service: {e.message}; it is asked again")
            finally:
                conn.close()
            time.sleep(AGAIN)

    def attached(self, conn, at: int) -> bool:
        """The output from byte `at` on told as it comes, and what the service says done, until the connection ends:
        whether the service ended it, having heard how the process ended."""
        gone = threading.Event()
        over = threading.Event()

        def hear():
            try:
                while line := conn.lines.readline():
                    said = wire.decode(line)
                    if "event" in said:
                        self.told(said["event"])
                    elif "end" in said:
                        over.set()
                        break
            except (OSError, ValueError, TypeError):
                pass
            finally:
                gone.set()
                with self.changed:
                    self.changed.notify_all()
        hearing = threading.Thread(target=hear, daemon=True)
        hearing.start()
        try:
            while not gone.is_set():
                with self.changed:
                    self.changed.wait_for(lambda: gone.is_set() or self.printed > at or self.code is not None)
                    at = max(at, self.first)  # what it has once said that it has is here no more
                    code, data = self.code, bytes(self.kept[at - self.first:at - self.first + PART])
                if data:
                    conn.sock.sendall(wire.encode({"o": base64.b64encode(data).decode()}))
                    at += len(data)
                elif code is not None:
                    conn.sock.sendall(wire.encode({"exit": code}))
                    gone.wait()
        except OSError:
            pass
        return over.is_set() and self.code is not None

    def told(self, message: dict) -> None:
        """What the service sends the process."""
        if isinstance(message.get("have"), int):
            self.had(message["have"])
        elif "in" in message:
            self.inbox.put(base64.b64decode(message["in"]))
        elif message.get("eof"):
            self.inbox.put(None)
        elif message.get("hangup"):
            self.signal(signal.SIGHUP)
        elif self.terminal and "size" in message:
            try:
                resize(self.out, int(message["size"][0]), int(message["size"][1]))
            except (OSError, ValueError, TypeError, IndexError, struct.error):
                pass

    def give_up(self, why: str) -> None:
        """SBX-29: the process hung up, then killed."""
        LOG.warning(f"session {self.session}: {why}: it is ended")
        with self.changed:
            self.given_up = True
            self.changed.notify_all()
        for sig, wait in ((signal.SIGHUP, HANGUP), (signal.SIGKILL, None)):
            if self.code is None:
                self.signal(sig)
            with self.changed:
                if self.changed.wait_for(lambda: self.code is not None, wait):
                    break


def handed_on() -> dict:
    """How the process is started so that it finds this one's standard input on a descriptor of its own, which this one has no more."""
    if not stat.S_ISREG(os.fstat(0).st_mode):  # no plan: a session that is no run's
        return {}
    plan, null = os.dup(0), os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    return {"pass_fds": (plan,), "env": {**os.environ, PLAN_VARIABLE: str(plan)}}


def main():
    addresses, session, *rest = sys.argv[1:]
    token = os.environ.pop(wire.TOKEN_VARIABLE)  # the holder's: the process it holds has none of it (SVC-32)
    how = handed_on()
    if rest[0] == "--pty":
        holder = Holder(session, rest[3:], tuple(int(n) for n in rest[1].split("x")), **how)
    else:
        holder = Holder(session, rest[1:], **how)
    for fd in how.get("pass_fds", ()):
        os.close(fd)
    for work in (holder.feed, holder.read):
        threading.Thread(target=work, daemon=True).start()
    holder.serve(token, {wire.ADDRESSES: addresses})


if __name__ == "__main__":
    main()
