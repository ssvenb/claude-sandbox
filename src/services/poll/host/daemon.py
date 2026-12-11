#!/usr/bin/env python3
"""Layer 3, the polling service, host side: one process per user that runs the sources of the
enabled plugins of every project its clients ask about, and keeps each project's view, in its
memory alone (POLL-20). It knows no plugin and runs nothing of one itself (SEC-30): whoever starts
it hands it a job command (the driver interface's), and every catalog, source call and action is
that command run as a process of its own (POLL-10), killed at its timeout (POLL-11).

    daemon.py DIR JOB...     serves DIR/daemon.sock (DIR: 0700, the user's own: POLL-23); JOB is
                             the job command, run as JOB paths | catalog P | source P PLUGIN NAME
                             SECONDS | action P PLUGIN NAME ARG, each printing one JSON line,
                             {"ok": …} or {"error": why}

    paths      {projects_dir, auth_file}: this service's, resolved, which a client's must be (POLL-22)
    catalog    {agent, repo, checkout, notes, plugins: [{name, declarations, filters, notes, actions}],
               sources: [{plugin, name, seconds, timeout}], files: {path: signature}}: the
               project's enabled plugins in priority order, each one's declarations, tie and map
               filters, the notes of a register that failed (PLG-17) and the actions it registered
               (null: any, a bash web.sh says itself); the sources; the files the configuration
               was read from, as they were then (POLL-05)
    source     the source's part of the view
    action     anything; an error is what failed

A client (client.py) starts it when none answers; it leaves IDLE seconds after the last client
went (POLL-02). The wire: one JSON line a request, {"v": 1, "op": …, "args": {…}}, each answered by
one line, {"ok": …} or {"error": {"kind": Refused | ValueError | Failed, "message": …}}, in order.
The first request of every connection is `hello`; a refusal ends the connection:

    hello {projects_dir, auth_file}     {v, stamp, pid}; refused where either is another path than
                                        this service's, both paths named (POLL-22)
    get {project}                       the view as last composed, without waiting (POLL-14)
    subscribe {project}                 the view; then {"project", "view"} on the connection each
                                        time it changes (POLL-16), {"project", "gone": true} once
                                        its file is gone
    want {project, plugin?, source?, seconds?}
                                        {}; the project's sources (the plugin's, those of the name)
                                        run at least every `seconds` (2..3600: POLL-08) while the
                                        connection is open (POLL-06, POLL-07)
    refresh {project, plugin?, source?} the view once each source called has answered or been killed
                                        (POLL-17) and it has them; REBUILD s later, as it is, with a note
    action {project, plugin, name, arg} {done, message}; then that plugin's sources are called
                                        (POLL-18); refused for a plugin not enabled, or an action it
                                        did not register (POLL-19)
    shutdown                            {}; it leaves (a client of newer code has it make way)

A project is polled from its first ask (`get`, `subscribe`, `want`) until its file is gone or the
service leaves (POLL-03). A view is what compose.py makes of the sources' last results, in the
catalog's order, with the catalog's agent, plugins and repo, and `described`: whether a source of
the project has answered yet (POLL-15).
"""
from __future__ import annotations

import json
import os
import queue
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as a process of its own: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.poll.host import compose  # noqa: E402

VERSION = 1
SOCKET = "daemon.sock"
HERE = Path(__file__).resolve().parent
IDLE = 60            # seconds with no client before it leaves (POLL-02)
SECONDS = (2, 3600)  # a want's interval, clamped to these (POLL-08)
TIMEOUT = 30         # seconds an action, and a catalog, may take (POLL-11)
GRACE = 10           # seconds past a job's timeout before it is killed here: the job holds its call to the timeout itself
RETRY = 60           # seconds before a catalog that failed is run again (sooner where its files change)
TICK = 1.0           # seconds between looks at the projects' files when nothing is due sooner
LINE = 1 << 20       # the longest request line taken
ANSWER = 64 << 20    # the most a job may answer: past it, it is killed
ARG = 1 << 16        # the longest action argument taken
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a plugin's, a source's, an action's
NOT_DESCRIBED = "Not described yet: no source of the project has answered."
STILL_COMPOSING = "Still being composed: this is the view as it was."
REBUILD = 15         # seconds a refresh waits for the view to have its calls' results


class Refused(Exception):
    """What the service will not do: serve a client of other paths (POLL-22), live in an unsafe directory (POLL-23)."""


def stamp() -> str:
    """Which code this is: the newest change to the service's host side. A client of other code
    has this service make way for one of its own (client.py)."""
    return str(max(int(f.stat().st_mtime_ns) for f in HERE.glob("*.py")))


def state_dir(env=None) -> Path:
    """Where its socket is: ~/.local/state/claude-sandbox/poll."""
    env = os.environ if env is None else env
    return Path(env.get("XDG_STATE_HOME") or Path(env.get("HOME") or Path.home()) / ".local/state") / "claude-sandbox/poll"


def open_dir(folder, create: bool = False) -> int:
    """A descriptor (O_PATH) of the service's directory, once it is one only the user can reach
    (POLL-23): Refused where it is a link, not a directory, not the user's own or open to others;
    FileNotFoundError where it is missing. `create`: made (0700) where it is missing."""
    folder = Path(folder)
    if create and not os.path.lexists(folder):
        folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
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


def clamp(seconds) -> float:
    """A want's interval, within SECONDS (POLL-08). ValueError for what is no number."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds != seconds:
        raise ValueError(f"an interval is a number of seconds, not {seconds!r}")
    return float(min(max(seconds, SECONDS[0]), SECONDS[1]))


def signature(path: str):
    """What tells a file changed: its inode, size and time of change; None where it is missing."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def stale(p) -> bool:
    """Whether a file the project's catalog was read from changed since (POLL-05)."""
    return any(signature(f) != sig for f, sig in p.files.items())


# --- the jobs ------------------------------------------------------------------------------------

PR_SET_CHILD_SUBREAPER = 36  # Linux's prctl(2)


def subreaper() -> bool:
    """Makes this process the subreaper of what it starts: what a job started and left behind
    becomes this process's child, for Jobs.sweep() to kill. Whether it is one (Linux's prctl)."""
    try:
        import ctypes
        return ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0
    except (OSError, AttributeError):
        return False


def children() -> dict[int, int]:
    """This process's children, by /proc: {pid: its session}."""
    found, me = {}, str(os.getpid())
    for st in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = st.read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        if fields[1] == me:
            found[int(st.parent.name)] = int(fields[3])
    return found


class Jobs:
    """The job command, run as a process of its own each (POLL-10), in a session of its own, killed
    past its timeout (POLL-11). The job holds its call to that timeout itself (the plugin
    interface's supervisor kills the call and whatever it started); this kills the job GRACE
    seconds later, and whatever was left behind (sweep)."""

    def __init__(self, command: list[str], reaper: bool = False):
        self.command = list(command)
        self.reaper = reaper          # this process is the subreaper of what it starts: sweep() kills what is left
        self.lock = threading.Lock()  # held while a job is started, and by sweep()
        self.pids: set[int] = set()   # the jobs running: sweep() leaves them be

    def run(self, args: list[str], timeout: float) -> tuple[bool, object]:
        """(True, what the job answered) or (False, why it failed)."""
        with self.lock:
            try:
                proc = subprocess.Popen([*self.command, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        start_new_session=True, close_fds=True)
            except OSError as e:
                return False, f"the job did not start: {e}"
            self.pids.add(proc.pid)
        chunks, size = [], 0
        deadline = time.monotonic() + timeout + GRACE
        try:
            # Its answer ends with a newline, not with the pipe's end: what it started may hold the pipe.
            while True:
                ready, _, _ = select.select([proc.stdout], [], [], max(deadline - time.monotonic(), 0))
                if not ready:
                    return False, f"timed out after {timeout:g} s"
                chunk = os.read(proc.stdout.fileno(), 1 << 16)
                if not chunk:
                    break
                end = chunk.find(b"\n")
                if end >= 0:
                    chunk = chunk[:end + 1]
                if size + len(chunk) > ANSWER + 1:
                    return False, f"answered more than {ANSWER >> 20} MiB"
                chunks.append(chunk)
                size += len(chunk)
                if end >= 0:
                    break
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # before it is reaped: whatever is left of its session's group
            except OSError:
                pass
            proc.stdout.close()
            proc.wait()
            with self.lock:
                self.pids.discard(proc.pid)
            self.sweep()
        try:
            said = json.loads(b"".join(chunks))
        except ValueError:
            return False, f"ended without an answer (exit status {proc.returncode})"
        if not isinstance(said, dict) or not ("ok" in said or "error" in said):
            return False, "answered no verdict"
        if "error" in said:
            return False, str(said["error"])
        return True, said["ok"]

    def sweep(self) -> None:
        """Kills every child of this process that is no job and not of this process's session:
        what a job left behind once its own supervisor was gone (it became ours, a subreaper's).
        A job and all it starts are of other sessions (its own, or ones they made); what this
        process starts itself (the composer's jq) is of this one's."""
        if not self.reaper:
            return
        mine = os.getsid(0)
        with self.lock:
            for pid in [pid for pid, sid in children().items() if pid not in self.pids and sid != mine]:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    os.waitpid(pid, 0)
                except ChildProcessError:
                    pass

    def kill(self) -> None:
        """Every job running, killed: the service leaves."""
        with self.lock:
            for pid in self.pids:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass


# --- what it keeps --------------------------------------------------------------------------------

class Source:
    """A source of a project, and its last result (POLL-12)."""

    def __init__(self, plugin: str, name: str, seconds: float, timeout: float):
        self.plugin, self.name, self.seconds, self.timeout = plugin, name, seconds, timeout
        self.result: dict | None = None  # its last answer
        self.note: str | None = None     # why its last call failed
        self.running = False
        self.again = False               # a refresh or an action asked for a call
        self.last: float | None = None   # when its last call started
        self.ended: float | None = None  # when the last call that ended started

    def interval(self, wants) -> float:
        """The shortest of its own interval and the open wants' for it (POLL-06). Its own: what
        its last answer asked for where it did (a bash web.sh's web_poll), within SECONDS; else
        the catalog's."""
        shortest = self.seconds
        poll = (self.result or {}).get("poll")
        if isinstance(poll, (int, float)) and not isinstance(poll, bool) and poll == poll:
            shortest = clamp(poll)
        for w in wants:
            if w.seconds is not None and w.matches(self):
                shortest = min(shortest, w.seconds)
        return shortest


class Want:
    def __init__(self, conn, plugin, source, seconds):
        self.conn, self.plugin, self.source, self.seconds = conn, plugin, source, seconds

    def matches(self, s: Source) -> bool:
        return (self.plugin is None or self.plugin == s.plugin) and (self.source is None or self.source == s.name)


class Project:
    def __init__(self, name: str):
        self.name = name
        self.catalog: dict | None = None
        self.error: str | None = None      # why its last catalog failed
        self.files: dict = {}              # path: signature, as the catalog read them
        self.cataloging = False
        self.retry = 0.0                   # when a failed catalog runs again
        self.sources: dict[tuple, Source] = {}
        self.wants: list[Want] = []
        self.subscribers: set = set()
        self.view: dict = {}
        self.good: dict | None = None      # the last view composed without a failure
        self.dirty = False                 # to be composed anew
        self.composing = False
        self.clean = True                  # its last build had no failure: an unchanged answer needs none
        self.gone = False


class Conn:
    """A client's connection. What goes to it (answers, in order, and pushes) is queued and
    written by a thread of its own: a client that does not read holds nothing of the service's,
    and one QUEUE messages behind is hung up on."""

    QUEUE = 1000

    def __init__(self, sock):
        self.sock = sock
        self.out: queue.Queue = queue.Queue()
        self.dead = False
        self.writer = threading.Thread(target=self._write, daemon=True)
        self.writer.start()

    def send(self, message) -> bool:
        if self.dead:
            return False
        if self.out.qsize() >= self.QUEUE:
            self.hangup()
            return False
        self.out.put(json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode() + b"\n")
        return True

    def _write(self):
        while (data := self.out.get()) is not None:
            try:
                self.sock.sendall(data)
            except OSError:
                self.hangup()
                return

    def hangup(self):
        self.dead = True
        try:  # its reader sees the end, and so does the client
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self):
        """What was queued written (for a while), then the connection closed."""
        self.out.put(None)
        self.writer.join(5)
        self.hangup()
        self.sock.close()


ANSWERED = object()  # what an op that sent its answer itself returns


# --- the service ----------------------------------------------------------------------------------

class Daemon:
    """The service on `folder`/daemon.sock (bound through `fd`, the folder's descriptor), running
    `jobs`; `paths` its own {projects_dir, auth_file}."""

    def __init__(self, folder, fd: int, jobs: Jobs, paths: dict, idle: float | None = IDLE):
        self.dir, self.jobs, self.idle = Path(folder), jobs, idle
        self.projects_dir = str(paths["projects_dir"])
        self.auth_file = str(paths["auth_file"])
        self.stamp = stamp()
        self.runner = compose.Runner()  # its composers' jq
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)  # a project's state changed: whoever waits looks again
        self.projects: dict[str, Project] = {}
        self.clients, self.last = 0, time.monotonic()
        self.closing, self.closed = threading.Event(), threading.Event()
        self.server = socket.socket(socket.AF_UNIX)
        # A socket's path is at most 108 bytes: bound by its name alone, through its folder's descriptor.
        try:
            os.unlink(SOCKET, dir_fd=fd)  # one a service left that went without tidying up
        except FileNotFoundError:
            pass
        self.server.bind(f"/proc/self/fd/{fd}/{SOCKET}")
        os.chmod(f"/proc/self/fd/{fd}/{SOCKET}", 0o600)
        self.server.listen(64)

    # --- serving -----------------------------------------------------------------------------------

    def serve(self):
        """Until close(): a thread per connection, one scheduling the calls."""
        threading.Thread(target=self._schedule, daemon=True).start()
        if self.idle is not None:
            threading.Thread(target=self._leave_when_idle, daemon=True).start()
        while not self.closing.is_set():
            try:
                sock, _ = self.server.accept()
            except OSError:
                break
            threading.Thread(target=self._client, args=(sock,), daemon=True).start()

    def close(self):
        """No more requests; the calls running are killed. What it knew is gone with it (POLL-20)."""
        with self.lock:
            first = not self.closing.is_set()
            self.closing.set()
            self.changed.notify_all()
        if not first:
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
        self.jobs.kill()
        self.runner.stop()  # the composers' jq, killed and reaped: a filter that never ends ends with it
        self.closed.set()

    def _leave_when_idle(self):
        while not self.closing.wait(min(1.0, self.idle)):
            with self.lock:
                if self.clients:
                    self.last = time.monotonic()
                elif time.monotonic() - self.last >= self.idle:
                    break
        self.close()

    def _client(self, sock):
        conn = Conn(sock)
        with self.lock:
            self.clients += 1
        try:
            reader = sock.makefile("rb")
            greeted = False
            while not self.closing.is_set():
                line = reader.readline(LINE + 1)
                if not line:
                    return
                try:
                    if len(line) > LINE:
                        raise Refused("a request is one line of at most 1 MiB")
                    request = json.loads(line)
                    if not isinstance(request, dict) or request.get("v") != VERSION:
                        raise ValueError(f"this service speaks version {VERSION}")
                    op, args = request.get("op"), request.get("args", {})
                    if not isinstance(args, dict):
                        raise ValueError("a request's args are an object")
                    if not greeted and op != "hello":
                        raise Refused("say hello first: {projects_dir, auth_file}")
                    handler = OPS.get(op)
                    if handler is None:
                        raise ValueError(f"no such op: {op!r}")
                    said = handler(self, conn, args)
                    greeted = True
                    if said is ANSWERED:
                        continue
                    answer = {"ok": said}
                except Refused as e:
                    conn.send({"error": {"kind": "Refused", "message": str(e)}})
                    return
                except (ValueError, TypeError, KeyError) as e:
                    answer = {"error": {"kind": "ValueError", "message": f"missing {e}" if isinstance(e, KeyError) else str(e)}}
                except OSError as e:
                    answer = {"error": {"kind": "Failed", "message": str(e)}}
                if not conn.send(answer):
                    return
        except OSError:  # the client went
            pass
        finally:
            with self.lock:
                for p in self.projects.values():
                    p.wants = [w for w in p.wants if w.conn is not conn]
                    p.subscribers.discard(conn)
                self.clients -= 1
                self.last = time.monotonic()
                self.changed.notify_all()  # a want gone may make a source due later
            conn.close()

    # --- the ops -----------------------------------------------------------------------------------

    def hello(self, conn, args):
        theirs = (args.get("projects_dir"), args.get("auth_file"))
        if theirs != (self.projects_dir, self.auth_file):
            wrong = []
            if theirs[0] != self.projects_dir:
                wrong.append(f"its projects directory is {theirs[0]}, this polling service's {self.projects_dir}")
            if theirs[1] != self.auth_file:
                wrong.append(f"its authentications file is {theirs[1]}, this polling service's {self.auth_file}")
            raise Refused("client refused: " + "; ".join(wrong) + " (SANDBOX_PROJECTS_DIR, SANDBOX_AUTH_FILE)")
        return {"v": VERSION, "stamp": self.stamp, "pid": os.getpid()}

    def ask(self, name) -> Project:
        """Project `name` of the projects directory, polled from now on (POLL-03). ValueError for
        a name that is none of its files (POLL-25)."""
        if not isinstance(name, str) or not name or "/" in name or "\0" in name or name.startswith(".") or len(name) > 200:
            raise ValueError(f"not a project's name: {name!r}")
        if not (Path(self.projects_dir) / f"{name}.json").is_file():
            raise ValueError(f"no project '{name}' in {self.projects_dir}")
        with self.lock:
            p = self.projects.get(name)
            if p is None:
                p = self.projects[name] = Project(name)
                self._compose(p)
                self.changed.notify_all()
            return p

    def get(self, conn, args):
        p = self.ask(args.get("project"))
        with self.lock:
            return p.view

    def subscribe(self, conn, args):
        p = self.ask(args.get("project"))
        with self.lock:  # its answer queued before any change is pushed
            p.subscribers.add(conn)
            conn.send({"ok": p.view})
        return ANSWERED

    def want(self, conn, args):
        p = self.ask(args.get("project"))
        plugin, source = self._names(args)
        seconds = None if args.get("seconds") is None else clamp(args["seconds"])
        if plugin is not None or source is not None:
            self._sources(p, plugin, source)  # refused where the catalog lists none such (POLL-25)
        with self.lock:
            p.wants.append(Want(conn, plugin, source, seconds))
            self.changed.notify_all()
        return {}

    def refresh(self, conn, args):
        asked = time.monotonic()
        p = self.ask(args.get("project"))
        plugin, source = self._names(args)
        return self._refresh(p, self._sources(p, plugin, source), asked)

    def action(self, conn, args):
        p = self.ask(args.get("project"))
        plugin, name, arg = args.get("plugin"), args.get("name"), args.get("arg", "")
        for what, value in (("plugin", plugin), ("action", name)):
            if not isinstance(value, str) or not NAME.fullmatch(value):
                raise ValueError(f"not a {what}'s name: {value!r}")
        if not isinstance(arg, str) or len(arg) > ARG:
            raise ValueError("an action's argument is a string of at most 64 KiB")
        catalog = self._catalog(p)
        entry = next((e for e in catalog["plugins"] if e["name"] == plugin), None)
        if entry is None:
            raise ValueError(f"Plugin '{plugin}' is not enabled for project '{p.name}'.")
        if entry.get("actions") is not None and name not in entry["actions"]:
            raise ValueError(f"Plugin '{plugin}' registered no action '{name}'.")
        ok, said = self.jobs.run(["action", p.name, plugin, name, arg], TIMEOUT)
        with self.lock:  # then that plugin's sources, at once (POLL-18)
            for s in p.sources.values():
                if s.plugin == plugin:
                    s.again = True
            self.changed.notify_all()
        return {"done": ok, "message": "" if ok else str(said)}

    def shutdown(self, conn, args):
        threading.Thread(target=self.close, daemon=True).start()
        return {}

    @staticmethod
    def _names(args) -> tuple:
        out = []
        for what in ("plugin", "source"):
            value = args.get(what)
            if value is not None and (not isinstance(value, str) or not NAME.fullmatch(value)):
                raise ValueError(f"not a {what}'s name: {value!r}")
            out.append(value)
        return tuple(out)

    def _catalog(self, p: Project) -> dict:
        """The project's catalog as its files are now, waiting for it where it is being made or
        they changed (POLL-05): ValueError where none can be had."""
        deadline = time.monotonic() + TIMEOUT + 2 * GRACE
        with self.lock:
            while (p.catalog is None and not p.error or p.cataloging or stale(p)) \
                    and not p.gone and not self.closing.is_set() and time.monotonic() < deadline:
                self.changed.wait(1.0)
            if p.catalog is None:
                raise ValueError(p.error or f"project '{p.name}' is " + ("gone" if p.gone else "not described yet"))
            return p.catalog

    def _sources(self, p: Project, plugin, source) -> list[Source]:
        """The project's sources a request names: all, a plugin's, those of a name. ValueError for
        a plugin not enabled for the project, or a source none of them registered (POLL-25)."""
        catalog = self._catalog(p)
        if plugin is not None and plugin not in [e["name"] for e in catalog["plugins"]]:
            raise ValueError(f"Plugin '{plugin}' is not enabled for project '{p.name}'.")
        with self.lock:
            found = [s for s in p.sources.values() if Want(None, plugin, source, None).matches(s)]
        if source is not None and not found:
            raise ValueError(f"No source '{source}'" + (f" of plugin '{plugin}'" if plugin else "") + f" in project '{p.name}'.")
        return found

    def _refresh(self, p: Project, sources: list[Source], asked: float) -> dict:
        """Has each of `sources` called at once, unless a call that started since it was `asked`
        runs or ran, and waits until such a call of each has ended (POLL-17), each bounded by its
        timeout; then for the view to have them, REBUILD seconds at the most. The view: as it is
        then, with a note where it is still being composed."""
        def since(t):
            return t is not None and t >= asked
        with self.lock:
            for s in sources:
                if not (since(s.ended) or (s.running and since(s.last))):
                    s.again = True  # after the one running, if one is
            self.changed.notify_all()
            while not self.closing.is_set() and not p.gone \
                    and not all(since(s.ended) or p.sources.get((s.plugin, s.name)) is not s for s in sources):
                self.changed.wait(1.0)
            if not p.clean and not p.gone and p.catalog is not None and not (p.dirty or p.composing):
                self._compose(p)  # its last build failed: tried again, whether or not an answer changed
            deadline = time.monotonic() + REBUILD
            while not self.closing.is_set() and not p.gone and (p.dirty or p.composing) and time.monotonic() < deadline:
                self.changed.wait(max(min(deadline - time.monotonic(), 1.0), 0.01))
            if p.dirty or p.composing:
                return {**p.view, "notes": [*p.view.get("notes", []), STILL_COMPOSING]}
            return p.view

    # --- scheduling --------------------------------------------------------------------------------

    def _schedule(self):
        """Looks at the projects asked about: drops one whose file is gone (POLL-03), runs its
        catalog first, and again once the files it was read from changed (POLL-05), then each
        source due (POLL-06), one call of each at a time (POLL-09)."""
        while not self.closing.is_set():
            with self.lock:
                now = time.monotonic()
                wake = now + TICK
                for p in list(self.projects.values()):
                    if not (Path(self.projects_dir) / f"{p.name}.json").is_file():
                        self._drop(p)
                        continue
                    if p.cataloging:
                        continue
                    if (p.catalog is None and p.error is None) or (p.error and now >= p.retry) or stale(p):
                        p.cataloging = True
                        self._start(self._run_catalog, p)
                        continue
                    for s in p.sources.values():
                        if s.running:
                            continue
                        due = now if s.again or s.last is None else s.last + s.interval(p.wants)
                        if due <= now:
                            s.running, s.again, s.last = True, False, now
                            self._start(self._call, p, s)
                        else:
                            wake = min(wake, due)
                self.changed.wait(max(wake - time.monotonic(), 0.01))

    @staticmethod
    def _start(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def _drop(self, p: Project):
        p.gone = True
        del self.projects[p.name]
        for conn in list(p.subscribers):
            conn.send({"project": p.name, "gone": True})
        self.changed.notify_all()

    def _run_catalog(self, p: Project):
        ok, said = self.jobs.run(["catalog", p.name], TIMEOUT)
        with self.lock:
            p.cataloging = False
            if ok:
                try:
                    self._take_catalog(p, said)
                except (ValueError, TypeError, KeyError, AttributeError) as e:
                    ok, said = False, f"its catalog is none: {e}"
            if not ok:  # tried again in a while, or once its files change again
                p.error = f"Project '{p.name}': {said}"
                p.retry = time.monotonic() + RETRY
                p.files = {f: signature(f) for f in p.files or [str(Path(self.projects_dir) / f"{p.name}.json")]}
            if not p.gone:
                self._compose(p)
            self.changed.notify_all()

    def _take_catalog(self, p: Project, catalog: dict):
        """The project's plugins and sources as the catalog lists them: a source it listed before
        keeps its last result (POLL-12), one it no longer lists is gone, a new one is called at once."""
        sources = {}
        for entry in catalog["sources"]:
            plugin, name = str(entry["plugin"]), str(entry["name"])
            s = p.sources.get((plugin, name)) or Source(plugin, name, 0, 0)
            s.seconds, s.timeout = float(entry["seconds"]), float(entry["timeout"])
            sources[(plugin, name)] = s
        for entry in catalog["plugins"]:
            if not isinstance(entry.get("name"), str):
                raise ValueError("a plugin without a name")
        files = {str(f): sig for f, sig in dict(catalog.get("files") or {}).items()}
        p.catalog, p.error, p.files, p.sources = catalog, None, files, sources

    def _call(self, p: Project, s: Source):
        ok, said = self.jobs.run(["source", p.name, s.plugin, s.name, f"{s.timeout:g}"], s.timeout)
        with self.lock:
            s.running, s.ended = False, s.last
            if ok:
                try:
                    said = compose.check(said, s.plugin)
                except ValueError as e:
                    ok, said = False, str(e)
            before = (s.result, s.note)
            if ok:
                s.result, s.note = said, None
            else:  # the last result stands, with why (POLL-12)
                s.note = f"Plugin '{s.plugin}': source '{s.name}': {said}"
            changed = (s.result, s.note) != before
            # What changed is composed anew; so is a view whose last build failed, unless a build of
            # it is queued or on its way already: that one has this answer, as it is the last.
            if not p.gone and p.sources.get((s.plugin, s.name)) is s \
                    and (changed or (not p.clean and not (p.dirty or p.composing))):
                self._compose(p)
            self.changed.notify_all()

    # --- the view ----------------------------------------------------------------------------------

    def _compose(self, p: Project):
        """Has the project's view made anew (POLL-13) and sent to its subscribers where it changed
        (POLL-16). Called with the lock held. Until its catalog is in, the view is what it says of
        the project at once; after, the composer makes it, outside the lock: the plugins' tie and
        map filters run there, each held to compose.FILTER_TIMEOUT."""
        if p.catalog is None:
            self._show(p, self.compose(p))
            return
        p.dirty = True
        if not p.composing:  # each project its own composer: none waits for another's filters
            p.composing = True
            self._start(self._composer, p)
        self.changed.notify_all()

    def _show(self, p: Project, view: dict):
        if view != p.view:
            p.view = view
            for conn in list(p.subscribers):
                conn.send({"project": p.name, "view": view})

    def _composer(self, p: Project):
        """Composes project `p` anew until nothing of it changed since; a project's composer, which
        holds no other's back. A view that cannot be composed keeps its last, with a note saying
        why: a view never stands still for it."""
        while True:
            with self.lock:
                if not p.dirty or p.gone or self.closing.is_set():
                    p.composing = False
                    self.changed.notify_all()
                    return
                p.dirty = False
                inputs = self._inputs(p)
            failed: list = []
            try:
                view = self.compose_from(*inputs, runner=self.runner, failed=failed)
            except Exception as e:  # noqa: BLE001 - whatever it was, the view says it and stands
                last = p.good or {**compose.merge([]), "described": False}
                view = {**last, "notes": [*last.get("notes", []), f"The view of project '{p.name}' could not be composed: {e}"]}
                failed.append(str(e))
            else:
                p.good = view
            with self.lock:
                p.clean = not failed  # a build that failed, or failed in part, is tried again
                if not p.gone:
                    self._show(p, view)
                self.changed.notify_all()

    def _inputs(self, p: Project) -> tuple:
        """What its view is made of, as it is now (called with the lock held)."""
        return (p.catalog, [(s.plugin, s.result, s.note) for s in p.sources.values()], p.error)

    def compose(self, p: Project) -> dict:
        """The project's view, at once (called with the lock held)."""
        return self.compose_from(*self._inputs(p))

    @staticmethod
    def compose_from(catalog, sources, error, runner=None, failed=None) -> dict:
        """Each plugin's part (its declarations, its sources' last results, why a call failed), in
        the catalog's order, composed with the plugins' tie and map filters; the catalog's agent,
        plugins, repo and notes with it. Until a source answered, it says it is not described yet
        (POLL-15): a project whose plugins have none is described once its catalog is in."""
        if catalog is None:
            view = compose.merge([])
            view["notes"] = [error] if error else [NOT_DESCRIBED]
            return {**view, "described": False}
        parts = []
        for entry in catalog["plugins"]:
            mine = [(result, note) for plugin, result, note in sources if plugin == entry["name"]]
            views, filters = [entry.get("declarations") or {}], list(entry.get("filters") or [])
            for result, _ in mine:
                if result is not None:
                    result = dict(result)
                    filters += result.pop("filters", None) or []  # a bash web.sh's, recorded in its part
                    views.append(result)
            views.append({"notes": [*(entry.get("notes") or []), *(note for _, note in mine if note)]})
            parts.append({"owner": entry["name"], "view": compose.merge(views), "filters": filters})
        view = compose.compose(parts, base={"checkout": catalog.get("checkout", "")}, runner=runner, failed=failed)
        view["notes"] = [*(catalog.get("notes") or []), *view["notes"]]
        described = not sources or any(result is not None for _, result, _ in sources)
        if error:
            view["notes"].append(error)
        if not described:
            view["notes"].append(NOT_DESCRIBED)
        return {**view, "agent": catalog.get("agent", ""), "plugins": [e["name"] for e in catalog["plugins"]],
                "repo": catalog.get("repo", ""), "described": described}


OPS = {"hello": Daemon.hello, "get": Daemon.get, "subscribe": Daemon.subscribe, "want": Daemon.want,
       "refresh": Daemon.refresh, "action": Daemon.action, "shutdown": Daemon.shutdown}


def _sweeping(daemon: Daemon):
    """What a job left behind is killed within seconds, whether or not another job ends."""
    while not daemon.closing.wait(5):
        daemon.jobs.sweep()


def main(argv):
    if len(argv) < 2:
        print("usage: daemon.py DIR JOB...", file=sys.stderr)
        return 2
    folder, command = Path(argv[0]), argv[1:]
    try:
        fd = open_dir(folder, create=True)
    except (Refused, OSError) as e:
        print(f"❌ polling service: {e}", file=sys.stderr, flush=True)
        return 1
    try:
        jobs = Jobs(command, reaper=subreaper())
        ok, paths = jobs.run(["paths"], TIMEOUT)
        if not ok or not isinstance(paths, dict):
            print(f"❌ polling service: its paths job failed: {paths}", file=sys.stderr, flush=True)
            return 1
        daemon = Daemon(folder, fd, jobs, paths, idle=float(os.environ.get("SANDBOX_POLL_IDLE", IDLE)))
    except OSError as e:
        print(f"❌ polling service: {e}", file=sys.stderr, flush=True)
        return 1
    finally:
        os.close(fd)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda *_: threading.Thread(target=daemon.close, daemon=True).start())
    threading.Thread(target=_sweeping, args=(daemon,), daemon=True).start()
    daemon.serve()
    daemon.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
