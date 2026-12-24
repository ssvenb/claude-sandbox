"""Layer 4, the polling service's client: how the driver interface (layer 5) reaches the projects' views,
whichever driver asks, on the service interface's client half (client.py), the standard library alone.
Every connection says hello, by which the service proves itself, and then again with the client's settings
and projects directories, which must be the service's (POLL-22); daemon.py says what goes over it. It never
starts a service: the one of its systemd user unit answers (POLL-01, SVC-08).

    c = Client(hello={settings_dir, projects_dir}, env=…)
                                     the polling service at its address in `env` (SVC-71), as the driver
    c.get(P)                         the view as last composed (POLL-14)
    c.refresh(P, plugin=, source=)   the view, once those sources' calls ended (POLL-17)
    c.action(P, plugin, name, arg)   {done, message, result} (POLL-18)
    c.status(P, run_id, session, url, status, before)   a session's change of status told its plugins (POLL-44)
    c.suggest(plugin, group, value)  what the plugin suggests for a setting holding `value` (POLL-45)
    h = c.hold()                     what lasts until h.close() or the service goes:
      h.want(P, plugin=, source=, seconds=)   (POLL-06, POLL-07)
      h.subscribe(P)                 the view now (a stream of its own); then, from `for push in h`,
                                     {project, view} each time it changes, {project, gone: true} once
                                     its file is gone, {project, events: [{name, branch, fields}]} as
                                     its sources' events functions return them (POLL-40)

A refusal is Refused (the service will not serve this client), ValueError (a request it refused) or Failed
(it could not be reached, or failed).
"""
from __future__ import annotations

import json
import queue
import threading

from services.interface import connection
from services.poll.host.daemon import STILL_COMPOSING, signature  # noqa: F401  what a driver reads a view with

from . import client as interface
from .client import Error, Gone

SERVICE = "poll"  # its name (SVC-71)


class Failed(Exception):
    """The service could not be reached, or what it was asked failed."""


class Hung(Failed):
    """It hung up before it answered."""


class Refused(Exception):
    """What the service will not do: serve a client of another settings directory (POLL-22)."""


def error(e: Error) -> Exception:
    """The exception an error of the wire's is raised as."""
    if e.kind == "refused":
        return Refused(e.message)
    if e.kind in ("failed", "timeout"):
        return (Hung if isinstance(e, Gone) else Failed)(e.message)
    return ValueError(e.message)


class Held:
    """Wants, which last until it closes, on one connection, and subscriptions, each a stream of its own. What the
    service pushes is read by iterating it, which ends once one of its connections is lost (the service went)."""

    def __init__(self, client: "Client"):
        self.client = client
        self.lock = threading.Lock()  # over its connections
        self.asking = threading.Lock()  # one want at a time
        self.line = None  # the wants' connection, once there is one: with its first request (SVC-85)
        self.answers: queue.Queue = queue.Queue()
        self.pushes: queue.Queue = queue.Queue()
        self.conns: list = []
        self.closed = False

    def _keep(self, conn) -> None:
        with self.lock:
            if self.closed:
                conn.close()
                raise Failed("the polling service: closed")
            self.conns.append(conn)

    def want(self, project, plugin=None, source=None, seconds=None):
        with self.asking:
            if self.line is None:
                line = self.client.line()
                line.conn.timeout = None  # nothing comes on it for as long as nothing more is wanted: want() counts the time itself
                line.conn.sock.settimeout(None)
                self._keep(line.conn)
                self.line = line
                threading.Thread(target=self._answers, args=(line.conn,), daemon=True).start()
            args = {k: v for k, v in dict(project=project, plugin=plugin, source=source, seconds=seconds).items() if v is not None}
            try:
                self.line.conn.send("want", args)
                try:
                    line = self.answers.get(timeout=self.client.timeout)
                except queue.Empty:  # SVC-81; an answer that comes later would be taken for the next want's
                    self.close()
                    raise connection.TimedOut(f"the polling service did not answer want within {self.client.timeout:g} s") from None
                if line is None:
                    self.answers.put(None)
                    raise self.line.conn.gone("want")
                return connection.result(line, "the polling service's want")
            except Error as e:
                raise error(e) from None

    def _answers(self, conn) -> None:
        try:
            while line := conn.lines.readline():
                self.answers.put(line)
        except OSError:
            pass
        self.answers.put(None)
        self.close()

    def subscribe(self, project):
        """The project's view; its changes pushed from then on (a connection of its own)."""
        stream = self.client.stream("subscribe", project=project)
        self._keep(stream.conn)
        threading.Thread(target=self._stream, args=(stream,), daemon=True).start()
        return stream.first

    def _stream(self, stream) -> None:
        """A subscription's events, pushed; its connection lost without the stream's end (the
        service went), the others with it."""
        for said in list_after_first(stream):
            if "event" in said:
                self.pushes.put(said["event"])
            elif "end" in said or "error" in said:
                return
        self.close()

    def __iter__(self):
        while (push := self.pushes.get()) is not None:
            yield push
        self.pushes.put(None)

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            conns, self.conns = self.conns, []
        for conn in conns:  # each reader sees its end
            conn.close()
        self.pushes.put(None)


def list_after_first(stream):
    """A stream's messages after its first answer, objects alone."""
    messages = iter(stream)
    next(messages)
    return (said for said in messages if isinstance(said, dict))


class Client(interface.Client):
    """The polling service as the driver, at its address in `env`, greeted with `hello` ({settings_dir,
    projects_dir}: POLL-22)."""

    def __init__(self, hello=None, env=None):
        super().__init__(SERVICE, None, env)
        self.greeting = dict(hello or {})

    def connect(self):
        """A connection the service has proved itself on, and taken this client's directories (POLL-22)."""
        try:
            conn = super().connect()
        except Error as e:
            raise Failed(e.message) from None
        try:
            conn.send("hello", self.greeting)
            conn.answer("hello")
            return conn
        except BaseException as e:
            conn.close()
            raise error(e) if isinstance(e, Error) else e from None

    def call(self, op, /, **args):
        """Op `op` on a connection of its own: its result."""
        try:
            return super().call(op, **args)
        except Error as e:
            raise error(e) from None

    def stream(self, op, /, **args):
        try:
            return super().stream(op, **args)
        except Error as e:
            raise error(e) from None

    # --- what it is asked --------------------------------------------------------------------------

    def get(self, project):
        return self.call("get", project=project)

    def refresh(self, project, plugin=None, source=None):
        return self.call("refresh", project=project, plugin=plugin, source=source)

    def action(self, project, plugin, name, arg=""):
        return self.call("action", project=project, plugin=plugin, name=name, arg=arg)

    def status(self, project, run_id, session, url, status, before):
        self.call("status", project=project, run_id=run_id, session=session, url=url, status=status, before=before)

    def suggest(self, plugin, group, value) -> dict:
        return self.call("suggest", plugin=plugin, group=group, value=json.dumps(value))

    def hold(self) -> Held:
        """It connects with its first want, or subscription (SVC-85)."""
        return Held(self)
