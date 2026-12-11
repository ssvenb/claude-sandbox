#!/usr/bin/env python3
"""Holds one session's process, so that it outlives the session daemon (sessions.py: a restart, an
update) and whichever driver started it.

    holder.py DIR [--pty ROWSxCOLS] -- ARGV...

Runs ARGV on pipes (a chat: stdout and stderr merged), or with --pty on a terminal of its own of
that size (a run someone attaches their terminal to), in a session of its own, and keeps all it
prints in DIR/out. The daemon talks to it over DIR/sock in JSON lines. Its first line is
{"from": N}: the output from byte N on (negative: the last -N bytes), answered by {"from": M}
(where it really starts) and then {"o": base64} as it comes; then {"in": base64} and
{"eof": true} (closes its stdin; nothing on a terminal, which is hung up instead) go the other way,
and {"size": [rows, cols]} for a terminal that changed its size. Once the process has ended, a client is
told {"exit": code} after its output, and the holder leaves (DIR/exit has the code too) — not
before a client has heard it, so a daemon that was away when it ended still learns how.
"""
import base64
import fcntl
import json
import os
import queue
import select
import socket
import subprocess
import struct
import sys
import termios
import threading
from pathlib import Path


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


def record(folder, code):
    """DIR/exit with `code`, whole or not at all: written beside it, then moved into place, so a
    holder killed on the way leaves no empty one behind (WEB-240)."""
    tmp = folder / f".exit.{os.getpid()}"
    tmp.write_text(str(code))
    os.replace(tmp, folder / "exit")


def main():
    folder, rest = Path(sys.argv[1]), sys.argv[2:]
    terminal = rest[0] == "--pty"
    if terminal:
        rows, cols = (int(n) for n in rest[1].split("x"))
        child, out_fd = on_terminal(rest[3:], rows, cols)
        in_fd = out_fd
    else:
        child = subprocess.Popen(rest[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 start_new_session=True)  # a group of its own, to stop as one
        out_fd, in_fd = child.stdout.fileno(), child.stdin.fileno()
    log = open(folder / "out", "a+b", buffering=0)
    (folder / "pid").write_text(str(child.pid))
    total = 0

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
        if n < 0:
            n = max(0, total + n)
        log.seek(min(n, total))
        return min(n, total), log.read()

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

    while True:
        ready, _, _ = select.select([server, *clients] + ([out_fd] if code is None else []), [], [])
        for r in ready:
            if r is out_fd:
                try:
                    data = os.read(out_fd, 65536)
                except OSError:
                    data = b""
                if not data:
                    code = child.wait()  # what ended it, as waitstatus_to_exitcode() has it: -N for signal N
                    record(folder, code)
                    inbox.put(None)
                    told(attached())
                    continue
                total += len(data)
                log.write(data)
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
