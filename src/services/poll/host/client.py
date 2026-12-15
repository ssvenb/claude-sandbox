"""The polling service's client: how the driver interface (layer 5) reaches the projects' views,
whichever driver asks. Every connection says hello first, with the client's projects directory and
authentications file, which must be the service's (POLL-22); daemon.py says what goes over it.

    c = Client(job=[…], hello={settings_dir, projects_dir})
                                     the service of this user: started with the job command `job`
                                     when none answers, and one running other code made to give way
    c.get(P)                         the view as last composed (POLL-14)
    c.refresh(P, plugin=, source=)   the view, once those sources' calls ended (POLL-17)
    c.action(P, plugin, name, arg)   {done, message, result} (POLL-18)
    h = c.hold()                     a connection held open, on which
      h.want(P, plugin=, source=, seconds=)   lasts until h.close() (POLL-06, POLL-07)
      h.subscribe(P)                 the view now; then, from `for push in h`, {project, view} each
                                     time it changes, {project, gone: true} once its file is gone

A refusal is Refused (the service will not serve this client, or its directory is unsafe),
ValueError (a request it refused) or Failed (it could not be reached, or failed).
"""
from __future__ import annotations

import fcntl
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import daemon
from .daemon import Refused

STARTING = 15  # seconds a service may take to answer


class Failed(Exception):
    """The service could not be reached, or what it was asked failed."""


class Hung(Failed):
    """It hung up before it answered."""


ERRORS = {"Refused": Refused, "ValueError": ValueError}


def _line(op, args) -> bytes:
    return json.dumps({"v": daemon.VERSION, "op": op, "args": args}, separators=(",", ":")).encode() + b"\n"


def _answer(line):
    """What an answer line says: its `ok`, or its error raised."""
    if not line:
        raise Hung("it hung up")
    answer = json.loads(line)
    if "error" in answer:
        error = answer["error"]
        raise ERRORS.get(error.get("kind"), Failed)(error.get("message", ""))
    return answer.get("ok")


def _given(**args):
    return {k: v for k, v in args.items() if v is not None}


class Held:
    """A connection held open: its wants and subscriptions last until it closes. What the service
    pushes is read by iterating it."""

    def __init__(self, conn, reader):
        self.conn, self.reader = conn, reader
        self.lock = threading.Lock()  # one request at a time
        self.answers: queue.Queue = queue.Queue()
        self.pushes: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.reader:
                message = json.loads(line)
                (self.answers if "ok" in message or "error" in message else self.pushes).put(line)
        except (OSError, ValueError):
            pass
        finally:
            self.answers.put(None)
            self.pushes.put(None)

    def ask(self, op, **args):
        with self.lock:
            try:
                self.conn.sendall(_line(op, args))
            except OSError as e:
                raise Failed(f"the polling service: {e}") from None
            line = self.answers.get()
            if line is None:
                self.answers.put(None)
            return _answer(line)

    def want(self, project, plugin=None, source=None, seconds=None):
        return self.ask("want", project=project, **_given(plugin=plugin, source=source, seconds=seconds))

    def subscribe(self, project):
        return self.ask("subscribe", project=project)

    def __iter__(self):
        while (line := self.pushes.get()) is not None:
            yield json.loads(line)
        self.pushes.put(None)

    def close(self):
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.conn.close()


class Client:
    def __init__(self, folder=None, spawn=True, job=None, hello=None):
        self.dir = Path(folder) if folder else daemon.state_dir()
        self.spawn, self.job, self.hello = spawn, list(job or []), dict(hello or {})
        self.checked = False

    # --- reaching it -------------------------------------------------------------------------------

    def _dial(self):
        """A connection to the service's socket, by its folder's descriptor (a socket's path is at
        most 108 bytes), once the folder is one only the user can reach (POLL-23)."""
        folder = daemon.open_dir(self.dir)
        conn = socket.socket(socket.AF_UNIX)
        try:
            conn.connect(f"/proc/self/fd/{folder}/{daemon.SOCKET}")
        except OSError:
            conn.close()
            raise
        finally:
            os.close(folder)
        return conn

    def _greet(self, conn):
        """(The connection's reader, what the service said) once it said hello; the connection
        closed where it did not."""
        try:
            conn.sendall(_line("hello", self.hello))
            reader = conn.makefile("rb")
            return reader, _answer(reader.readline())
        except BaseException:
            conn.close()
            raise

    def _connect(self):
        """A greeted connection to a service of this code, and its reader: the one there, or one started now."""
        if self.checked or not self.spawn:
            try:
                conn = self._dial()
            except OSError:
                if not self.spawn:
                    raise Failed(f"no polling service answers in {self.dir}") from None
            else:
                return conn, self._greet(conn)[0]
        os.close(daemon.open_dir(self.dir, create=True))
        with open(self.dir / "daemon.lock", "w") as lock:  # one client at a time starts or replaces it
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                conn = self._dial()
                _, theirs = self._greet(conn)
                conn.close()
                if theirs.get("stamp") != daemon.stamp():  # other code than this (an update): it makes way
                    self._leave()
                    raise ConnectionRefusedError
            except (OSError, Hung):
                self._start()
            self.checked = True
        conn = self._dial()
        return conn, self._greet(conn)[0]

    def _leave(self):
        """Has the service there leave, and waits until it has."""
        try:
            conn = self._dial()
            self._ask(conn, self._greet(conn)[0], "shutdown", {})
        except (OSError, Failed, ValueError):  # gone already, or as it answered (a refusal: not ours to stop)
            pass
        for _ in range(STARTING * 20):
            try:
                self._dial().close()
            except OSError:
                return
            time.sleep(0.05)
        raise Failed("the polling service of another version does not make way")

    def _start(self):
        """A service of its own process, which outlives this one: in a session of its own (under
        systemd, a scope of its own), and what it says in its folder's log."""
        if not self.job:
            raise Failed("no polling service answers, and this client has no job command to start one with")
        with open(self.dir / "daemon.log", "ab") as log:
            at = log.tell()
            started = subprocess.Popen(self._prefix() + self._command([str(Path(daemon.__file__).resolve()), str(self.dir), *self.job]),
                                       cwd=Path.home(), start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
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
        raise Failed(f"the polling service did not start: {f'{said[-1]} ({where})' if said else where}")

    def _prefix(self):
        """What starts it outside this process's unit (a driver's: the session daemon's scope)."""
        return []

    def _command(self, script):
        """What runs the service's `script` (its path and arguments): this Python."""
        return [sys.executable, *script]

    @staticmethod
    def _ask(conn, reader, op, args):
        try:
            conn.sendall(_line(op, args))
            return _answer(reader.readline())
        finally:
            conn.close()

    def _reach(self, ask):
        """What `ask` makes of a greeted connection. A service that went as it was asked (it was
        killed, or left that moment) is asked once more, which starts a new one."""
        for again in (True, False):
            try:
                conn, reader = self._connect()
            except OSError as e:
                raise Failed(f"the polling service: {e}") from None
            try:
                return ask(conn, reader)
            except (OSError, Hung) as e:
                conn.close()
                self.checked = False
                if not (again and self.spawn):
                    raise Failed(f"the polling service: {e}") from None
            except BaseException:
                conn.close()
                raise

    def call(self, op, **args):
        return self._reach(lambda conn, reader: self._ask(conn, reader, op, args))

    # --- what it is asked --------------------------------------------------------------------------

    def get(self, project):
        return self.call("get", project=project)

    def refresh(self, project, plugin=None, source=None):
        return self.call("refresh", project=project, **_given(plugin=plugin, source=source))

    def action(self, project, plugin, name, arg=""):
        return self.call("action", project=project, plugin=plugin, name=name, arg=arg)

    def hold(self) -> Held:
        return self._reach(lambda conn, reader: Held(conn, reader))

    def shutdown(self):
        """Has the service leave; the next request starts one anew, with no views (POLL-20)."""
        self._leave()
        self.checked = False
