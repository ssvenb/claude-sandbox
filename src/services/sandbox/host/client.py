"""The session daemon's client: how the driver interface (layer 5) reaches the sessions, whichever
driver asks. One connection a request (daemon.py says what goes over it); attach() and watch() stay
open and hand over what comes, message by message.

    c = Client()                 the daemon of this user: started when none answers, and one
                                 running other code than this made to give way to a new one
    c.start(argv=…, cwd=…, …)    {"session": summary, "new": whether it is}
    c.list(), c.get(id), c.snapshot(id), c.prompt(id, …), c.tell(id, command), c.side(id, …),
    c.stop(id), c.remove(id)
    for message in c.attach(id): …     the snapshot first ({"ok": …}), then {"event": …}; of a
                                       terminal session {"o": base64}, and the stream takes send()
    for message in c.watch(): …        every summary first ({"ok": […]}), then {"session"|"gone": …}

A refusal is the sessions' own exception: NotFound, Conflict, ValueError; anything else Failed.
"""
from __future__ import annotations

import fcntl
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import daemon
from .sessions import Conflict, NotFound, scope, state_dir

STARTING = 10  # seconds a daemon may take to answer


class Failed(Exception):
    """The daemon could not be reached, or what it was asked failed."""


class Hung(Failed):
    """It hung up before it answered."""


ERRORS = {"NotFound": NotFound, "Conflict": Conflict, "ValueError": ValueError}


class Stream:
    """What an op that goes on says, message by message (pings left out), until it ends or is closed."""

    def __init__(self, conn, reader, first):
        self.conn, self.reader, self.first = conn, reader, first

    def send(self, message):
        """A line of this client's own, for a stream that takes them (a terminal session's: what was
        typed, the terminal's size). Whether it went: not to a daemon that is gone."""
        try:
            self.conn.sendall(json.dumps(message, separators=(",", ":")).encode() + b"\n")
            return True
        except OSError:
            return False

    def __iter__(self):
        yield {"ok": self.first}
        try:
            for line in self.reader:
                message = json.loads(line)
                if "ping" in message:
                    continue
                yield message
                if "end" in message:
                    return
        except (OSError, ValueError):  # the daemon went: whoever reads says what that means
            return
        finally:
            self.close()

    def close(self):
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.conn.close()


class Client:
    def __init__(self, folder=None, spawn=True):
        self.dir = Path(folder) if folder else state_dir()
        self.spawn = spawn
        self.checked = False

    # --- reaching it -----------------------------------------------------------------------------

    def _dial(self):
        """A connection to the daemon's socket, by its folder's descriptor (a socket's path is at
        most 108 bytes)."""
        folder = os.open(self.dir, os.O_PATH)
        conn = socket.socket(socket.AF_UNIX)
        try:
            conn.connect(f"/proc/self/fd/{folder}/{daemon.SOCKET}")
        except OSError:
            conn.close()
            raise
        finally:
            os.close(folder)
        return conn

    def _connect(self):
        """A connection to a daemon of this code: the one there, or one started now."""
        if self.checked or not self.spawn:
            try:
                return self._dial()
            except OSError:
                if not self.spawn:
                    raise Failed(f"no session daemon answers in {self.dir}") from None
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        with open(self.dir / "daemon.lock", "w") as lock:  # one client at a time starts or replaces it
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                conn = self._dial()
                theirs = self._ask(conn, "hello", {})
                if theirs.get("stamp") != daemon.stamp():  # other code than this (an update): it makes way
                    self._leave()
                    raise ConnectionRefusedError
            except (OSError, Failed):
                self._start()
            self.checked = True
        return self._dial()

    def _leave(self):
        """Has the daemon there leave, and waits until it has."""
        try:
            self._ask(self._dial(), "shutdown", {})
        except (OSError, Failed):  # gone already, or as it answered
            pass
        for _ in range(STARTING * 20):
            try:
                self._dial().close()
            except OSError:
                return
            time.sleep(0.05)
        raise Failed("the session daemon of another version does not make way")

    def _start(self):
        """A daemon of its own process, which outlives this one: in a session of its own (under
        systemd, a scope of its own), and what it says in its folder's log."""
        with open(self.dir / "daemon.log", "ab") as log:
            at = log.tell()
            started = subprocess.Popen(scope() + self._command([str(Path(daemon.__file__).resolve()), str(self.dir)]), cwd=Path.home(),
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        threading.Thread(target=started.wait, daemon=True).start()  # one that leaves while we run is not left a zombie
        for _ in range(STARTING * 20):
            try:
                self._dial().close()
                return
            except OSError:
                if started.poll() is not None:  # it gave up: what it said, rather than a wait
                    break
                time.sleep(0.05)
        with open(self.dir / "daemon.log", "rb") as log:
            log.seek(at)
            said = log.read().decode(errors="replace").strip().splitlines()
        where = f"see {self.dir / 'daemon.log'}"
        raise Failed(f"the session daemon did not start: {f'{said[-1]} ({where})' if said else where}")

    def _command(self, script):
        """What runs the daemon's `script` (its path and arguments): this Python."""
        return [sys.executable, *script]

    @staticmethod
    def _send(conn, op, args):
        conn.sendall(json.dumps({"v": daemon.VERSION, "op": op, "args": args}, separators=(",", ":")).encode() + b"\n")
        reader = conn.makefile("rb")
        line = reader.readline()
        if not line:
            raise Hung("it hung up")
        answer = json.loads(line)
        if "error" in answer:
            error = answer["error"]
            raise ERRORS.get(error.get("kind"), Failed)(error.get("message", ""))
        return reader, answer.get("ok")

    def _ask(self, conn, op, args):
        try:
            return self._send(conn, op, args)[1]
        finally:
            conn.close()

    def _reach(self, ask):
        """What `ask` makes of a connection. A daemon that went as it was asked (it was killed, or
        left that moment) is asked once more, which starts a new one."""
        for again in (True, False):
            try:
                conn = self._connect()
            except OSError as e:
                raise Failed(f"the session daemon: {e}") from None
            try:
                return ask(conn)
            except (OSError, Hung) as e:
                conn.close()
                self.checked = False
                if not (again and self.spawn):
                    raise Failed(f"the session daemon: {e}") from None
            except BaseException:
                conn.close()
                raise

    def call(self, op, **args):
        return self._reach(lambda conn: self._ask(conn, op, args))

    def stream(self, op, **args):
        return self._reach(lambda conn: Stream(conn, *self._send(conn, op, args)))

    # --- what it is asked --------------------------------------------------------------------------

    def start(self, *, argv, cwd, env=None, ui="chat", run_id="", key="", meta=None, info=None, prompt=None, title="", size=None,
              effort=None, model=None, locks=None):
        return self.call("start", argv=[str(a) for a in argv], cwd=str(cwd), env=env, ui=ui, run_id=run_id, key=key,
                         meta=meta or {}, info=info or {}, prompt=prompt, title=title, size=size, effort=effort,
                         **({"model": model} if model is not None else {}), locks=locks or {})

    def list(self):
        return self.call("list")

    def get(self, sid):
        return self.call("get", id=sid)

    def snapshot(self, sid):
        return self.call("snapshot", id=sid)

    def prompt(self, sid, text, images=None, files=None, nonce=None):
        return self.call("prompt", id=sid, text=text, images=images, files=files, nonce=nonce)

    def tell(self, sid, command):
        return self.call("tell", id=sid, command=command)

    def side(self, sid, side, text, close=False):
        return self.call("side", id=sid, side=side, text=text, close=close)["id"]

    def stop(self, sid):
        return self.call("stop", id=sid)

    def remove(self, sid):
        return self.call("remove", id=sid)

    def attach(self, sid, **from_):
        """A session's conversation and what follows. Of a terminal's, `most` bytes of what it
        printed last come first (all of it with most=None), or what it printed from its byte
        `since` on, and the stream takes send()."""
        return self.stream("attach", id=sid, **from_)

    def watch(self):
        return self.stream("watch")

    def shutdown(self):
        """Has the daemon leave (its sessions run on); the next request starts one anew."""
        self._leave()
        self.checked = False
