#!/usr/bin/env python3
"""Holds one session's process, so that it outlives the session daemon (sessions.py: a restart, an
update) and whichever driver started it.

    holder.py HOME SESSION [--pty ROWSxCOLS] -- ARGV...

Runs ARGV on pipes (a chat: stdout and stderr merged), or with --pty on a terminal of its own of
that size (a run someone attaches their terminal to), in a session of its own, and keeps all it
prints in the log `output` of the sandbox service's namespace of the storage port, that of the daemon's
HOME (the process it holds may have another). The daemon talks to it over `sock` in the session's directory in
JSON lines. Its first line is
{"from": N}: the output from byte N on (negative: the last -N bytes), answered by {"from": M}
(where it really starts) and then {"o": base64} as it comes; then {"in": base64} and
{"eof": true} (closes its stdin; nothing on a terminal, which is hung up instead) go the other way,
and {"size": [rows, cols]} for a terminal that changed its size. Once the process has ended, a client is
told {"exit": code} after its output, and the holder leaves (the record `exits` has the code too) — not
before a client has heard it, so a daemon that was away when it ended still learns how.

A session the daemon has given up (it waits only so long for the socket) is nobody's: its record `sessions` is
gone. The holder starts nothing for one, and while no client is there it looks whether its session is still kept:
where it is not, the process is hung up, which has a run end its container and hooks, killed where that does not
end it, and nothing of the session is left.
"""
import base64
import fcntl
import json
import os
import queue
import select
import signal
import socket
import subprocess
import struct
import sys
import termios
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as the daemon starts it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from orchestration.host.storage import PortError, Storage  # noqa: E402
from services.interface import wire  # noqa: E402

KEEPS = {"output": ("log", 1), "processes": ("record", 1), "exits": ("record", 1)}  # what it keeps of its session, by id
SESSIONS = {"sessions": ("record", 1)}  # who the session is, the daemon's to put and remove
LOOK = 1.0  # seconds between two looks, while no client is there, at whether the session is still kept
HANGUP = 75  # seconds a process hung up has to end (a run's exit hooks have 60: SBX-05)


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


def end(child, out_fd):
    """The process and its group hung up, then killed; what it still prints is read away, so that it can end."""
    def drain():
        try:
            while os.read(out_fd, 65536):
                pass
        except OSError:
            pass
    threading.Thread(target=drain, daemon=True).start()
    for sig, wait in ((signal.SIGHUP, HANGUP), (signal.SIGKILL, None)):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            pass
        try:
            child.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


def main():
    home, session, *rest = sys.argv[1:]
    store = Storage("sandbox", {**KEEPS, **SESSIONS}, {"HOME": home})
    folder = wire.directory("sandbox", {"HOME": home}) / session

    def given_up():
        """Whether the session is kept no more; not where that cannot be read."""
        try:
            return store.ask("record.get", {"collection": "sessions", "key": [session]}) is None
        except PortError:
            return False
    if given_up():
        sys.exit(f"session {session} is not kept any more: nothing is started")
    terminal = rest[0] == "--pty"
    if terminal:
        rows, cols = (int(n) for n in rest[1].split("x"))
        child, out_fd = on_terminal(rest[3:], rows, cols)
        in_fd = out_fd
    else:
        child = subprocess.Popen(rest[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 start_new_session=True)  # a group of its own, to stop as one
        out_fd, in_fd = child.stdout.fileno(), child.stdin.fileno()
    store.ask("log.append", {"collection": "output", "key": [session], "data": b""})  # there from the start, though it prints nothing
    store.ask("record.put", {"collection": "processes", "key": [session], "value": child.pid})

    # Input goes through a thread: a big prompt (pictures) must not stop the output being read.
    inbox = queue.Queue()

    def feed():
        while (data := inbox.get()) is not None:
            try:
                while data:
                    data = data[os.write(in_fd, data):]
            except OSError:
                return
        if not terminal:  # a terminal is read from the same end: it is hung up, not closed
            os.close(in_fd)
    threading.Thread(target=feed, daemon=True).start()

    def since(n):
        printed = store.ask("log.read", {"collection": "output", "key": [session], "start": n})
        return printed["start"], printed["data"]

    server = socket.socket(socket.AF_UNIX)
    os.chdir(folder)  # a socket's path is at most 108 bytes: bound here by its name alone
    server.bind("sock")
    server.listen()
    clients = {}  # socket → [what it sent that is not a whole line yet, attached?]
    code = None

    def send(c, message):
        try:
            c.sendall(json.dumps(message).encode() + b"\n")
            return True
        except OSError:
            c.close()
            clients.pop(c, None)
            return False

    def told(heard):
        """Once the process has ended, the clients that have heard it all are done with, and so are
        we: every one of `heard`, not the first alone (a daemon on its way out and the one that
        takes its place may both be attached for a moment)."""
        if code is not None and [c for c in list(heard) if send(c, {"exit": code})]:
            (folder / "sock").unlink(missing_ok=True)
            sys.exit(0)

    def attached():
        return [c for c, (_, on) in clients.items() if on]

    looked = time.monotonic()
    while True:
        ready, _, _ = select.select([server, *clients] + ([out_fd] if code is None else []), [], [], None if clients else LOOK)
        if not clients and server not in ready and time.monotonic() - looked >= LOOK:
            looked = time.monotonic()
            if given_up():
                server.close()
                if code is None:
                    end(child, out_fd)
                (folder / "sock").unlink(missing_ok=True)
                (folder / "log").unlink(missing_ok=True)
                for collection, (shape, _) in KEEPS.items():
                    store.ask(f"{shape}.remove", {"collection": collection, "key": [session]})
                sys.exit(f"session {session} was given up before anyone attached to it: it is ended")
        for r in ready:
            if r is out_fd:
                try:
                    data = os.read(out_fd, 65536)
                except OSError:
                    data = b""
                if not data:
                    code = child.wait()  # what ended it, as waitstatus_to_exitcode() has it: -N for signal N
                    store.ask("record.put", {"collection": "exits", "key": [session], "value": code})
                    inbox.put(None)
                    told(attached())
                    continue
                store.ask("log.append", {"collection": "output", "key": [session], "data": data})
                for c in attached():
                    send(c, {"o": base64.b64encode(data).decode()})
            elif r is server:
                clients[server.accept()[0]] = [b"", False]
            elif r in clients:
                try:
                    got = r.recv(1 << 20)
                except OSError:
                    got = b""
                if not got:
                    r.close()
                    del clients[r]
                    continue
                *lines, clients[r][0] = (clients[r][0] + got).split(b"\n")
                for line in lines:
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if "from" in msg and not clients[r][1]:  # attach: what it missed, then live
                        start, data = since(int(msg["from"]))
                        clients[r][1] = True
                        if send(r, {"from": start}) and (not data or send(r, {"o": base64.b64encode(data).decode()})):
                            told([r])
                    elif "in" in msg and code is None:
                        inbox.put(base64.b64decode(msg["in"]))
                    elif msg.get("eof"):
                        inbox.put(None)
                    elif terminal and "size" in msg and code is None:
                        try:
                            resize(out_fd, int(msg["size"][0]), int(msg["size"][1]))
                        except (OSError, ValueError, TypeError, IndexError, struct.error):
                            pass
                    if r not in clients:  # a send to it failed
                        break

if __name__ == "__main__":
    main()
