#!/usr/bin/env python3
"""Holds one session's process, so that it outlives the session daemon (sessions.py: a restart, an
update) and whichever driver started it.

    holder.py HOME ADDRESSES SESSION [--pty ROWSxCOLS] -- ARGV...

Runs ARGV on pipes (a chat: stdout and stderr merged), or with --pty on a terminal of its own of
that size (a run someone attaches their terminal to), in a session of its own, and keeps all it
prints in the log `output` of the sandbox service's namespace of the storage port, that of the daemon's
HOME; ADDRESSES is the services' addresses as the daemon has them (the process it holds may have others).

It has the token of `holder@<session>` in its environment, which the process it holds does not get, and
connects with it to the sandbox service (SBX-27), again and again where that goes: the op `hold_session`,
a stream (it says with it where its output ends) whose first answer {"from": N} says from which byte of the output on the service wants it. Then the
holder sends {"o": base64} as it comes and, once the process has ended, {"exit": code} (the record `exits` has
the code too), and the service {"in": base64}, {"eof": true} (closes its stdin; nothing on a terminal, which is
hung up instead), {"size": [rows, cols]} for a terminal that changed its size, and {"hangup": true}, which stops
it. The holder leaves once the service has ended the stream: it has heard how the process ended.

A session the service does not keep, or has taken as ended (SBX-28), it refuses: then the process is hung up,
which has a run end its container and hooks, killed where that does not end it (SBX-29), and nothing the holder
kept of the session is left.
"""
import base64
import fcntl
import os
import queue
import signal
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
from orchestration.host.storage import PortError, Storage  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.connection import Unreachable, greet  # noqa: E402

LOG = get_logger("sandbox service")
KEEPS = {"output": ("log", 1), "exits": ("record", 1)}  # what it keeps of its session, by id
HANGUP = 75  # seconds a process hung up has to end (a run's exit hooks have 60: SBX-05)
AGAIN = 0.5  # seconds between two tries to reach the service (SBX-27: at least one a second)
PART = 1 << 18  # bytes of output sent at once: a line of the wire is at most 1 MiB


def resize(fd, rows, cols):
    """The terminal's size, which its foreground process hears of (SIGWINCH)."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def on_terminal(argv, rows, cols):
    """ARGV on a terminal of its own, which it controls (so Ctrl-C and a resize reach what runs in
    it): its process, and the terminal's other end, to read and to write. The process is waited for
    through what this hands back: let go of, that would reap one that had ended already (#305)."""
    ours, theirs = os.openpty()
    resize(ours, rows, cols)
    child = subprocess.Popen(argv, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True,
                             preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    os.close(theirs)
    return child, ours


class Holder:
    """The process of session `session`, its output kept in `store`, and the connection that tells the service of it."""

    def __init__(self, store, session: str, argv: list, size=None):
        self.store, self.session, self.terminal = store, session, size is not None
        if self.terminal:
            self.child, self.out = on_terminal(argv, *size)
            self.into = self.out
        else:
            self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          start_new_session=True)  # a group of its own, to stop as one
            self.out, self.into = self.child.stdout.fileno(), self.child.stdin.fileno()
        self.changed = threading.Condition()  # over what follows
        self.printed = 0     # bytes of output kept so far
        self.code = None     # how the process ended, once it has and all it printed is kept
        self.given_up = False  # the service refused the session: nothing more is kept of it
        self.inbox: queue.Queue = queue.Queue()

    def ask(self, op, collection, **fields):
        return self.store.ask(op, {"collection": collection, "key": [self.session], **fields})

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
        """What it prints, kept as it comes, and how it ended. Where it cannot be kept the holder ends, and the
        session with it, its process hearing of it as its output closes."""
        try:
            self._read()
        except BaseException as e:
            LOG.error(f"session {self.session}: what its process prints cannot be kept: {e}; the session is ended")
            LOG.debug("keeping the output failed", exc_info=True)  # LOG-06: the trace at debug
            os._exit(1)

    def _read(self):
        while True:
            try:
                data = os.read(self.out, 1 << 16)
            except OSError:
                data = b""
            if not data:
                break
            if not self.given_up:
                self.ask("log.append", "output", data=data)
            with self.changed:
                self.printed += len(data)
                self.changed.notify_all()
        code = self.child.wait()  # what ended it, as waitstatus_to_exitcode() has it: -N for signal N
        if not self.given_up:
            self.ask("record.put", "exits", value=code)
        with self.changed:
            self.code = code
            self.changed.notify_all()
        self.inbox.put(None)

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
                conn.send("hold_session", {"session": self.session, "end": self.printed})
                start = conn.answer("hold_session")["from"]
                conn.sock.settimeout(None)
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
                    code, printed = self.code, self.printed
                if at < printed:
                    data = self.ask("log.read", "output", start=at, most=PART)["data"]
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
        if "in" in message:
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
        """SBX-29: the process hung up, then killed; nothing kept of a session that is not there."""
        LOG.warning(f"session {self.session}: {why}: it is ended")
        self.given_up = True
        for sig, wait in ((signal.SIGHUP, HANGUP), (signal.SIGKILL, None)):
            if self.code is None:
                self.signal(sig)
            with self.changed:
                if self.changed.wait_for(lambda: self.code is not None, wait):
                    break
        if self.ask("record.get", "sessions") is None:  # not one that has ended, whose record says how it was
            for collection, (shape, _) in KEEPS.items():
                self.ask(f"{shape}.remove", collection)


def main():
    home, addresses, session, *rest = sys.argv[1:]
    token = os.environ.pop(wire.TOKEN_VARIABLE)  # the holder's: the process it holds has none of it (SVC-32)
    store = Storage("sandbox", {**KEEPS, "sessions": ("record", 1)}, {"HOME": home})  # `sessions`: the daemon's to put and remove
    try:
        kept = store.ask("record.get", {"collection": "sessions", "key": [session]}) is not None
    except PortError:
        kept = True
    if not kept:
        sys.exit(f"session {session} is not kept any more: nothing is started")
    if rest[0] == "--pty":
        holder = Holder(store, session, rest[3:], tuple(int(n) for n in rest[1].split("x")))
    else:
        holder = Holder(store, session, rest[1:])
    holder.ask("log.append", "output", data=b"")  # there from the start, though it prints nothing
    for work in (holder.feed, holder.read):
        threading.Thread(target=work, daemon=True).start()
    holder.serve(token, {wire.ADDRESSES: addresses})


if __name__ == "__main__":
    main()
