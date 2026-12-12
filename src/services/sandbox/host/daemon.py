#!/usr/bin/env python3
"""The session daemon: one per user, which keeps every session of this machine (sessions.py) and
serves them to whoever starts runs for that user, through the driver interface: the web UI's
server, the command line. So what one of them started the other sees, and none of them owns it.

    daemon.py DIR        serves DIR/daemon.sock; the sessions are DIR's folders

A client (client.py) starts it when none answers. It leaves once nothing is running and nobody
has asked for IDLE seconds; a session's process is its holder's, not ours, so leaving, an update
or a crash ends none: the next daemon takes them back.

The wire: one JSON line a request, {"v": 1, "op": …, "args": {…}}, answered by one line, {"ok": …}
or {"error": {"kind": NotFound | Conflict | ValueError | Failed, "message": …}}. Two ops go on
after their answer, a line per message, until the client hangs up:

    attach {id}    {"ok": the conversation's snapshot}, then {"event": …} each; {"end": true}
                   once the session has ended. A terminal session's: {"ok": {type: terminal,
                   printed: the last of what it printed (`most` bytes of it, all with null; or
                   from its byte `since` on), in base64, offset: how many bytes it printed by
                   then}}, then {"o": base64} as it prints, and the client's own lines the other
                   way: {"in": base64} (what was typed), {"size": [rows, cols]}
    watch          {"ok": [every session's summary]}, then {"session": summary} for one that
                   changed and {"gone": id} for one forgotten

and {"ping": true} in between, which keeps whatever is in between from timing it out.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import signal
import socket
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as a process of its own: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.sandbox.host import sessions as held  # noqa: E402

VERSION = 1
SOCKET = "daemon.sock"
PING = 15  # seconds of silence on a stream before a ping
HANGUP = object()  # on a stream's queue: its client hung up
DRAIN = 2.0  # seconds a daemon that closes waits, at most, for what its streams' clients sent before
SETTLE = 0.2  # seconds a watcher's changes are gathered for: streamed text changes a summary with every word
HERE = Path(__file__).resolve().parent


def stamp() -> str:
    """Which code this is: the newest change to the service's host side. A client of other code
    has this daemon make way for one of its own (client.py)."""
    return str(max(int(f.stat().st_mtime_ns) for f in HERE.glob("*.py")))


class Daemon:
    """`sessions`, served on `folder`/daemon.sock."""

    def __init__(self, sessions, idle=None):
        self.sessions, self.dir = sessions, sessions.dir
        self.stamp = stamp()
        self.idle = idle
        self.clients, self.last, self.lock = 0, time.monotonic(), threading.Lock()
        self.closing, self.closed = threading.Event(), threading.Event()
        self.streams = {}  # a stream's connection: set once what its client sent has all been read
        self.dir.mkdir(parents=True, exist_ok=True)
        self.server = socket.socket(socket.AF_UNIX)
        # A socket's path is at most 108 bytes: bound by its name alone, through its folder's descriptor.
        folder = os.open(self.dir, os.O_PATH)
        try:
            try:
                os.unlink(SOCKET, dir_fd=folder)  # one a daemon left that went without tidying up
            except FileNotFoundError:
                pass
            self.server.bind(f"/proc/self/fd/{folder}/{SOCKET}")
        finally:
            os.close(folder)
        os.chmod(self.dir / SOCKET, 0o600)
        self.server.listen(64)

    # --- serving -------------------------------------------------------------------------------------

    def serve(self):
        """Until close(): a thread per connection."""
        if self.idle is not None:
            threading.Thread(target=self._leave_when_idle, daemon=True).start()
        while not self.closing.is_set():
            try:
                conn, _ = self.server.accept()
            except OSError:
                break
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def close(self):
        """No more requests. The sessions run on; what is known of them is saved for the next daemon.
        What a stream's client already sent is read and handed on first (keys typed as it goes), and
        its client can send nothing more: that fails, so it sends it again to the next daemon."""
        with self.lock:
            first, _ = not self.closing.is_set(), self.closing.set()
            streams = dict(self.streams)
        if not first:  # another thread closes it: done once that has
            self.closed.wait()
            return
        try:
            (self.dir / SOCKET).unlink()
        except OSError:
            pass
        try:
            self.server.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.server.close()
        self._drain(streams)
        self.sessions.save()
        self.closed.set()

    @staticmethod
    def _drain(streams):
        """Shuts each stream's connection for reading: its client's later sends fail, what it sent
        before stays to be read, by the stream's own reader (_hangup), so in order and once; it is
        waited for, DRAIN seconds at most in all."""
        for conn in streams:
            try:
                conn.shutdown(socket.SHUT_RD)
            except OSError:
                pass
        deadline = time.monotonic() + DRAIN
        for read in streams.values():
            read.wait(max(0.0, deadline - time.monotonic()))

    def _leave_when_idle(self):
        while not self.closing.wait(min(1.0, self.idle)):
            live = self.sessions.live()
            with self.lock:
                if self.clients or live:
                    self.last = time.monotonic()
                elif time.monotonic() - self.last >= self.idle:
                    break
        self.close()

    def _client(self, conn):
        with self.lock:
            self.clients += 1
        try:
            reader = conn.makefile("rb")
            line = reader.readline()
            if not line:
                return
            send = lambda message: conn.sendall(json.dumps(message, separators=(",", ":")).encode() + b"\n")  # noqa: E731
            try:
                request = json.loads(line)
                if not isinstance(request, dict) or request.get("v") != VERSION:
                    raise ValueError(f"this daemon speaks version {VERSION}")
                op, args = request.get("op"), request.get("args", {})
                if not isinstance(args, dict):
                    raise ValueError("a request's args are an object")
                stream = STREAMS.get(op)
                if stream:
                    return self._stream(stream, conn, reader, args, send)
                handler = OPS.get(op)
                if handler is None:
                    raise ValueError(f"no such op: {op!r}")
                answer = {"ok": handler(self, args)}
            except held.NotFound as e:
                answer = {"error": {"kind": "NotFound", "message": str(e)}}
            except held.Conflict as e:
                answer = {"error": {"kind": "Conflict", "message": str(e)}}
            except (ValueError, TypeError, KeyError) as e:
                answer = {"error": {"kind": "ValueError", "message": str(e) if not isinstance(e, KeyError) else f"missing {e}"}}
            except OSError as e:
                answer = {"error": {"kind": "Failed", "message": str(e)}}
            send(answer)
        except OSError:  # the client went
            pass
        finally:
            try:  # hung up for good: a thread that still reads what the client sends holds it open otherwise
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
            with self.lock:
                self.clients -= 1
                self.last = time.monotonic()

    # --- what goes on after its answer ---------------------------------------------------------------

    def _stream(self, stream, conn, reader, args, send):
        """An op that goes on, known to close() until all its client sent is read (see _drain)."""
        read, reading = threading.Event(), []
        with self.lock:
            if self.closing.is_set():  # unanswered: its client asks the next daemon
                return
            self.streams[conn] = read

        def hangup(q, said=None):
            reading.append(True)
            self._hangup(reader, q, said, read)
        try:
            return stream(self, args, send, hangup)
        finally:
            if not reading:  # nobody reads what it sends: nothing to wait for
                read.set()
            with self.lock:
                self.streams.pop(conn, None)

    @staticmethod
    def _hangup(reader, q, said=None, read=None):
        """Puts HANGUP on `q` once the client has hung up (a closed tab, a terminal that went).
        Until then, each line it sends after its request goes to `said` (what someone attached to
        a terminal session types); a stream that takes none just waits for the end. `read` is set
        once there is nothing more to read."""
        def wait():
            try:
                for line in reader:
                    if said:
                        try:
                            said(json.loads(line))
                        except (ValueError, TypeError, KeyError, AttributeError):
                            pass
            except OSError:
                pass
            finally:
                if read:
                    read.set()
            q.put(HANGUP)
        threading.Thread(target=wait, daemon=True).start()

    def _attach(self, args, send, hangup):
        s = self.sessions.get(args["id"])
        first, q = self.sessions.listen(s, args.get("most", held.TAIL), args.get("since"))

        def said(message):  # of a terminal session: what was typed, and the size of the terminal it is shown in
            if "in" in message:
                s.type(base64.b64decode(message["in"]))
            elif "size" in message:
                s.resize(*message["size"])
        try:
            send({"ok": first})
            hangup(q, said)
            while not self.closing.is_set():
                try:
                    event = q.get(timeout=PING)
                except queue.Empty:
                    send({"ping": True})
                    continue
                if event is HANGUP:
                    return
                if event is None:
                    send({"end": True})
                    return
                send({"o": base64.b64encode(event).decode()} if isinstance(event, bytes) else {"event": event})
        finally:
            self.sessions.unlisten(s, q)

    def _watch(self, args, send, hangup):
        first, q = self.sessions.watch()
        try:
            send({"ok": first})
            hangup(q)
            while not self.closing.is_set():
                try:
                    changed = {q.get(timeout=PING)}
                except queue.Empty:
                    send({"ping": True})
                    continue
                time.sleep(SETTLE)
                while True:
                    try:
                        changed.add(q.get_nowait())
                    except queue.Empty:
                        break
                if HANGUP in changed:
                    return
                for sid in changed:
                    summary = self.sessions.summary(sid)
                    send({"session": summary} if summary else {"gone": sid})
        finally:
            self.sessions.unwatch(q)


# --- the ops ---------------------------------------------------------------------------------------

def _start(d, a):
    s, new = d.sessions.start(argv=a["argv"], cwd=a["cwd"], env=a.get("env"), ui=a.get("ui", "chat"),
                              run_id=a.get("run_id", ""), key=a.get("key", ""), meta=a.get("meta"), info=a.get("info"),
                              prompt=a.get("prompt"), title=a.get("title", ""), size=a.get("size"),
                              effort=a.get("effort"), model=a.get("model"), locks=a.get("locks"))
    with d.sessions.lock:
        return {"session": s.summary(), "new": new}


def _summary(d, s):
    with d.sessions.lock:
        return s.summary()


def _prompt(d, a):
    s = d.sessions.get(a["id"])
    s.prompt(a.get("text"), a.get("images"), a.get("files"), a.get("nonce"))
    return _summary(d, s)


def _tell(d, a):
    s = d.sessions.get(a["id"])
    command = a.get("command")
    if not isinstance(command, dict) or not isinstance(command.get("type"), str):
        raise ValueError("a command is an object with its type")
    s.tell(command)
    return _summary(d, s)


def _side(d, a):
    return {"id": d.sessions.get(a["id"]).side(a.get("side"), a.get("text"), close=bool(a.get("close")))}


def _stop(d, a):
    s = d.sessions.get(a["id"])
    s.stop()
    return _summary(d, s)


def _remove(d, a):
    d.sessions.remove(d.sessions.get(a["id"]))
    return {}


def _shutdown(d, a):
    threading.Thread(target=d.close, daemon=True).start()
    return {}


OPS = {
    "hello": lambda d, a: {"v": VERSION, "stamp": d.stamp, "pid": os.getpid()},
    "list": lambda d, a: d.sessions.list(),
    "get": lambda d, a: _summary(d, d.sessions.get(a["id"])),
    "snapshot": lambda d, a: d.sessions.listen_once(d.sessions.get(a["id"])),
    "start": _start, "prompt": _prompt, "tell": _tell, "side": _side, "stop": _stop, "remove": _remove,
    "shutdown": _shutdown,
}
STREAMS = {"attach": Daemon._attach, "watch": Daemon._watch}


def main(argv):
    if len(argv) != 1:
        print("usage: daemon.py DIR", file=sys.stderr)
        return 2
    sessions = held.Sessions(argv[0])
    try:
        daemon = Daemon(sessions, idle=float(os.environ.get("SANDBOX_SESSIONS_IDLE", "60")))
    except OSError as e:
        print(f"daemon.py: {e}", file=sys.stderr)
        return 1
    sessions.restore()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda *_: threading.Thread(target=daemon.close, daemon=True).start())
    daemon.serve()
    daemon.close()  # and what it knows is saved, whoever closed it
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
