"""Layer 4, the polling service's client: how the driver interface (layer 5) reaches the projects' views,
whichever driver asks, over the service interface's wire (src/services/interface/wire.py), the
standard library alone. Every connection says hello first, with the client's settings and projects
directories, which must be the service's (POLL-22); daemon.py says what goes over it. It never starts
a service: the one of its systemd user unit answers (POLL-01, SVC-08).

    c = Client(folder=None, hello={settings_dir, projects_dir})
                                     the service of this user (its socket in `folder`, else HOME's
                                     $HOME/.local/state/claude-sandbox/poll)
    c.get(P)                         the view as last composed (POLL-14)
    c.refresh(P, plugin=, source=)   the view, once those sources' calls ended (POLL-17)
    c.action(P, plugin, name, arg)   {done, message, result} (POLL-18)
    h = c.hold()                     a connection held open, on which
      h.want(P, plugin=, source=, seconds=)   lasts until h.close() (POLL-06, POLL-07)
      h.subscribe(P)                 the view now (a stream of its own); then, from `for push in h`,
                                     {project, view} each time it changes, {project, gone: true} once
                                     its file is gone, {project, events: [{name, branch, fields}]} as
                                     its sources' events functions return them (POLL-40)

A refusal is Refused (the service will not serve this client, or its directory is unsafe),
ValueError (a request it refused) or Failed (it could not be reached, or failed).
"""
from __future__ import annotations

import errno
import json
import os
import queue
import socket
import stat
import threading
import time
from pathlib import Path

from services.interface import wire
from services.poll.host.daemon import STILL_COMPOSING, signature  # noqa: F401  what a driver reads a view with

WAIT = 10.0  # seconds the service has to answer at its socket from the first try (SVC-08)
UNIT = "claude-sandbox-poll.service"  # its systemd user unit (service.json)


class Failed(Exception):
    """The service could not be reached, or what it was asked failed."""


class Hung(Failed):
    """It hung up before it answered."""


class Refused(Exception):
    """What the service will not do: serve a client of another settings directory (POLL-22), or be
    reached in an unsafe directory (POLL-23)."""


def error(kind: str, message: str) -> Exception:
    """The exception an error of the wire's `kind` is raised as."""
    if kind == "refused":
        return Refused(message)
    if kind in ("failed", "timeout"):
        return Failed(message)
    return ValueError(message)


def _answer(line):
    """What an answer line says: its `ok`, or its error raised."""
    if not line:
        raise Hung("it hung up")
    try:
        answer = json.loads(line)
    except ValueError:
        raise Failed("the polling service's answer is not JSON") from None
    if isinstance(answer, dict) and "ok" in answer:
        return answer["ok"]
    err = answer.get("error") if isinstance(answer, dict) else None
    if isinstance(err, dict):
        raise error(str(err.get("kind")), str(err.get("message", "")))
    raise Failed("the polling service's answer is of no form the wire gives")


def _line(op, args) -> bytes:
    return wire.encode({"v": wire.VERSION, "op": op, "args": args})


def _given(**args):
    return {k: v for k, v in args.items() if v is not None}


def open_dir(folder) -> int:
    """A descriptor (O_PATH) of the service's directory, once it is one only the user can reach
    (POLL-23): Refused where it is a link, not a directory, not the user's own or open to others;
    FileNotFoundError where it is missing."""
    fd = os.open(folder, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if stat.S_ISLNK(st.st_mode):
            raise Refused(f"{folder} is a symbolic link: remove it")
        if not stat.S_ISDIR(st.st_mode):
            raise Refused(f"{folder} is not a directory: remove it")
        if st.st_uid != os.geteuid():
            raise Refused(f"{folder} is not yours (owner uid {st.st_uid}): remove it")
        if st.st_mode & 0o077:
            raise Refused(f"{folder} is open to others (mode {stat.S_IMODE(st.st_mode):04o}): chmod 700 it")
    except BaseException:
        os.close(fd)
        raise
    return fd


class Held:
    """A connection held open: its wants last until it closes; each subscription a stream of its
    own, which ends with it. What the service pushes is read by iterating it, which ends once the
    service is gone."""

    def __init__(self, client: "Client", conn, reader):
        self.client, self.conn, self.reader = client, conn, reader
        self.lock = threading.Lock()  # one request at a time
        self.answers: queue.Queue = queue.Queue()
        self.pushes: queue.Queue = queue.Queue()
        self.streams: list = []
        self.closed = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.reader:
                self.answers.put(line)
        except (OSError, ValueError):
            pass
        finally:
            self.answers.put(None)
            self.pushes.put(None)
            self.reader.close()  # its descriptor goes with the socket's own
            self.conn.close()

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
        """The project's view; its changes pushed from then on (a connection of its own)."""
        conn, reader = self.client._connect()
        try:
            conn.sendall(_line("subscribe", {"project": project}))
            view = _answer(reader.readline())
        except BaseException:
            reader.close()
            conn.close()
            raise
        with self.lock:
            if self.closed:
                reader.close()
                conn.close()
                raise Failed("the polling service: closed")
            self.streams.append((conn, reader))
        threading.Thread(target=self._stream, args=(conn, reader), daemon=True).start()
        return view

    def _stream(self, conn, reader):
        """A subscription's events, pushed; its connection lost without the stream's end (the
        service went), the held connection with it."""
        ended = False
        try:
            for line in reader:
                said = json.loads(line)
                if "event" in said:
                    self.pushes.put(json.dumps(said["event"]))
                elif "end" in said or "error" in said:
                    ended = True
                    break
        except (OSError, ValueError):
            pass
        finally:
            reader.close()
            conn.close()
        if not ended:
            self._hangup()

    def _hangup(self):
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def __iter__(self):
        while (line := self.pushes.get()) is not None:
            yield json.loads(line)
        self.pushes.put(None)

    def close(self):
        with self.lock:
            self.closed = True
            streams, self.streams = self.streams, []
        for conn, _ in streams:  # each reader sees its end, and closes it
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._hangup()


class Client:
    """The polling service of this user: its socket in `folder`, else in `env`'s HOME's directory
    (SVC-10), greeted with `hello` ({settings_dir, projects_dir}: POLL-22). `spawn` and `job` are
    what clients took before part 4, when they started the service: taken, and left unused."""

    def __init__(self, folder=None, spawn=False, job=None, hello=None, env=None):
        self.dir = Path(folder) if folder else wire.directory("poll", env)
        self.spawn, self.job, self.hello = spawn, list(job or []), dict(hello or {})
        self.wait = WAIT

    # --- reaching it -------------------------------------------------------------------------------

    def _dial(self):
        """A connection to the service's socket, by its folder's descriptor (a socket's path is at
        most 108 bytes), once the folder is one only the user can reach (POLL-23); tried for `wait`
        seconds (SVC-08)."""
        deadline = time.monotonic() + self.wait
        why = ""
        while True:
            try:
                folder = open_dir(self.dir)
            except FileNotFoundError:
                folder, why = None, "no such directory"
            if folder is not None:
                conn = socket.socket(socket.AF_UNIX)
                try:
                    conn.connect(f"/proc/self/fd/{folder}/{wire.SOCKET}")
                    return conn
                except OSError as e:
                    conn.close()
                    why = e.strerror or str(e)
                    if e.errno not in (errno.ENOENT, errno.ECONNREFUSED, errno.EAGAIN):
                        raise Failed(self._unreachable(why)) from None
                finally:
                    os.close(folder)
            if time.monotonic() >= deadline:
                raise Failed(self._unreachable(why))
            time.sleep(0.2)

    def _unreachable(self, why: str) -> str:
        return (f"the polling service does not answer at {self.dir / wire.SOCKET} ({why}): "
                f"see systemctl --user status {UNIT}")

    def _connect(self):
        """A greeted connection and its reader. Failed where it cannot be reached."""
        try:
            conn = self._dial()
        except OSError as e:
            raise Failed(self._unreachable(e.strerror or str(e))) from None
        reader = conn.makefile("rb")
        try:
            conn.sendall(_line("hello", self.hello))
            _answer(reader.readline())
        except OSError as e:
            reader.close()
            conn.close()
            raise Failed(f"the polling service: {e}") from None
        except BaseException:
            reader.close()
            conn.close()
            raise
        return conn, reader

    def call(self, op, **args):
        """Op `op` on a connection of its own: its result."""
        conn, reader = self._connect()
        try:
            conn.sendall(_line(op, args))
            return _answer(reader.readline())
        except OSError as e:
            raise Failed(f"the polling service: {e}") from None
        finally:
            reader.close()
            conn.close()

    # --- what it is asked --------------------------------------------------------------------------

    def get(self, project):
        return self.call("get", project=project)

    def refresh(self, project, plugin=None, source=None):
        return self.call("refresh", project=project, **_given(plugin=plugin, source=source))

    def action(self, project, plugin, name, arg=""):
        return self.call("action", project=project, plugin=plugin, name=name, arg=arg)

    def hold(self) -> Held:
        conn, reader = self._connect()
        return Held(self, conn, reader)
