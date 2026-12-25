"""The runtime port's Docker adapter (ARCHITECTURE.md › The runtime port): the port's terms to the
operations of the sandbox API (src/broker/sandbox_api.py) and back, which two implementations carry out:

    BrokerDocker  install-host.sh's broker, on /run/claude-sandbox/broker.sock (or the socket
                  CLAUDE_SANDBOX_BROKER names): for a user who is not in the docker group
    LocalDocker   `docker` itself, for a user who is (a laptop), or root

connect() picks one, once: the broker where its socket is, else local (CLAUDE_SANDBOX_BROKER="" says
local). Both build the same Docker request from the same request (sandbox_api.Executor): the
broker runs it as root, after what it checks beyond the request; LocalDocker runs it as you. A
sandbox.create goes to Docker's API on its unix socket (LocalDocker's: DOCKER_HOST, else the docker
context's), so the container's env is on no command line (#84). The networks' addresses are from the range
the broker was started with, or, without one, CLAUDE_SANDBOX_NETWORK_RANGE's (INST-144).

Volumes and secrets are the adapter's own (volumes.py): directories of the user's, which Docker is handed as a
mount's source.

This is the only client the broker has, and the only code on the host but the broker's own that knows
Docker (RTM-06): the port (runtime.py) alone uses it, through Adapter.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import posixpath
import secrets
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "broker"))  # layer 1: the API both speak
import sandbox_api as api  # noqa: E402
from sandbox_api import DockerFailed, NoSuchContainer  # noqa: E402

from . import Failed, NotFound, Overflow, Refused  # noqa: E402
from .volumes import Secrets, Volumes, entered  # noqa: E402

DEFAULT_SOCKET = "/run/claude-sandbox/broker.sock"
INHERIT = "inherit"  # a stream's stdin: this process's own
RELAYED = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
REPEAT = 0.5  # seconds within which a signal that comes again is the same one


def broker_socket(env=None):
    env = os.environ if env is None else env
    path = env.get("CLAUDE_SANDBOX_BROKER", DEFAULT_SOCKET)
    if not path or os.getuid() == 0:
        return None
    try:
        return path if stat.S_ISSOCK(os.stat(path).st_mode) else None
    except OSError:
        return None


def connect(env=None):
    """The Docker this process uses: the broker's where there is one, else its own."""
    env = os.environ if env is None else env
    path = broker_socket(env)
    return BrokerDocker(path) if path else LocalDocker(env)


class Docker:
    """The sandbox API's operations, one at a time. A streaming one (api.STREAMS) takes `stdin` (None,
    INHERIT, an fd, bytes, or a function writing to a file it is handed), `stdout` and `stderr` (fds;
    this process's own by default), and answers the exit status; end() ends it from another thread."""

    def describe(self):
        raise NotImplementedError

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        raise NotImplementedError

    def end(self):
        raise NotImplementedError

    def lasting(self, op, args):
        """One of api.LASTING: iterated, sent to and closed as sandbox_api's Attachment and Watch are."""
        raise NotImplementedError


def stack(op, env=None):
    """The broker's `stack.up` or `stack.status` (ARCHITECTURE.md › The stack): install.sh's alone (stack.py)."""
    with _errors():
        return connect(env).op(f"stack.{op}", {})


# --- local: docker itself --------------------------------------------------------------------------

class LocalDocker(Docker, api.Executor):

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.owner = os.getuid()
        self.io = None
        self.proc, self.ended = None, False
        self.socket = None  # Docker's, once looked for

    def describe(self):
        return "this user's own (docker)"

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        self.io = (stdin, stdout, stderr)
        return self.execute(op, args)

    def end(self):
        self.ended = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()

    def lasting(self, op, args):
        return self.execute(op, args)

    def network_range(self):
        cidr = self.env.get(api.RANGE_VARIABLE) or api.RANGE
        try:
            return api.network_range(cidr)
        except ValueError as e:
            raise DockerFailed(f"{api.RANGE_VARIABLE}: the range {cidr!r}: {e}") from None

    def engine_socket(self):
        """Docker's socket as the docker CLI would find it: DOCKER_HOST, else the current context's
        endpoint (Docker Desktop's, rootless), else the default one."""
        if self.socket is None:
            self.socket = self._engine_socket()
        return self.socket

    def _engine_socket(self):
        host = self.env.get("DOCKER_HOST")
        if not host:
            try:
                host = self.run(["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]).strip()
            except DockerFailed:
                host = ""
        return api.unix_socket(host or f"unix://{api.DOCKER_SOCKET}")

    def run(self, argv):
        done = subprocess.run(["docker", *argv], env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, check=False)
        if done.returncode:
            raise api.failed(argv, done.stderr)
        return done.stdout

    def stream(self, argv, tty, interactive, started=None):
        stdin, stdout, stderr = self.io
        feed = None
        if not interactive or stdin is None:
            stdin_arg = subprocess.DEVNULL
        elif stdin == INHERIT:
            stdin_arg = 0
        elif isinstance(stdin, int):
            stdin_arg = stdin
        else:
            stdin_arg, feed = subprocess.PIPE, _writer(stdin)
        with _relayed(self._signal):
            self.proc = proc = subprocess.Popen(["docker", *argv], env=self.env, stdin=stdin_arg, stdout=stdout, stderr=stderr)
            if self.ended:  # before it started
                proc.kill()
            if feed:
                def write():
                    try:
                        feed(proc.stdin)
                    except (BrokenPipeError, OSError):
                        pass
                    finally:
                        try:
                            proc.stdin.close()
                        except OSError:
                            pass
                threading.Thread(target=write, daemon=True).start()
            code = proc.wait()
        return code if code >= 0 else 128 - code

    def _signal(self, signum):
        """A signal to this process handed on to the docker client, which hands it to the container."""
        if self.proc is not None and self.proc.poll() is None:
            self.proc.send_signal(signum)


@contextlib.contextmanager
def _relayed(send):
    """While the block runs, each of RELAYED this process gets handed to `send(signum)` rather than
    ending it (in the main thread alone: no other one takes a signal). One that comes twice within
    REPEAT is one: a terminal's or a hang-up's goes to the whole process group, this process and the
    one that hands it on to it."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    last = {}

    def relay(signum, _frame):
        now = time.monotonic()
        if now - last.get(signum, -REPEAT) >= REPEAT:
            last[signum] = now
            send(signum)
    previous = {sig: signal.signal(sig, relay) for sig in RELAYED}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _writer(stdin):
    if isinstance(stdin, (bytes, bytearray)):
        return lambda f: f.write(stdin)
    return stdin


# --- the broker ------------------------------------------------------------------------------------

class BrokerDocker(Docker):

    def __init__(self, path):
        self.path = path
        self.conn = None

    def describe(self):
        return f"the broker at {self.path}"

    def _connected(self, op, args):
        api.check(op, args)  # early, and the same refusal the broker would give
        self.conn = conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(self.path)
        except OSError as e:
            conn.close()
            raise DockerFailed(f"the claude-sandbox broker ({self.path}) does not answer: {e}") from None
        return conn

    def lasting(self, op, args):
        return Lasting(self._connected(op, args), op, args, self.path)

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        conn = self._connected(op, args)
        with conn:
            send_lock = threading.Lock()

            def send(obj):
                with send_lock:
                    conn.sendall(api.frame(obj))
            try:
                send(api.request(op, args))
            except OSError:
                pass  # turned away before it read the request: said below
            return self._answer(conn, send, op, stdin, stdout, stderr, tty_in)

    def end(self):
        """The connection shut: the broker ends what runs for it."""
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError):
            pass

    def _answer(self, conn, send, op, stdin, stdout, stderr, tty_in):
        if op not in api.STREAMS:
            return self._read(conn, stdout, stderr)
        restore = None
        in_fd = 0 if stdin == INHERIT else stdin if isinstance(stdin, int) else None
        if tty_in and in_fd is not None and os.isatty(in_fd):
            restore = _raw(in_fd, send)
        try:
            if stdin is not None:
                threading.Thread(target=_feed, args=(stdin, in_fd, send), daemon=True).start()
            with _relayed(lambda signum: _try(send, {"signal": signum})):
                return self._read(conn, stdout, stderr)
        finally:
            if restore is not None:
                restore()

    def _read(self, conn, stdout, stderr):
        for line in _lines(conn):
            msg = json.loads(line)
            if "out" in msg or "err" in msg:
                _write_all(stdout if "out" in msg else stderr, api.unpack(msg.get("out", msg.get("err"))))
            elif "exit" in msg:
                return msg["exit"]
            elif "result" in msg:
                return msg["result"]
            elif "error" in msg:
                raise _error(msg)
        raise DockerFailed(f"the claude-sandbox broker ({self.path}) refused this user or went away")


def _error(msg):
    """The broker's {"error": …} as the exception it stands for."""
    exc = NoSuchContainer if msg.get("missing") else api.Refused if msg.get("refused") else DockerFailed
    return exc(msg["error"])


class Lasting:
    """An op of api.LASTING on the broker's connection, as sandbox_api's own of it is iterated, sent to and closed."""

    def __init__(self, conn, op, args, path):
        self.conn, self.path = conn, path
        self.sending = threading.Lock()
        self.closed = False
        self._frame(api.request(op, args))

    def _frame(self, obj):
        with self.sending:
            _try(lambda o: self.conn.sendall(api.frame(o)), obj)  # to one that is gone: its reader hears of it

    def send(self, what):
        name, value = api.word(what)
        self._frame(api.chunk("in", value) if name == "in" else {name: value})

    def __iter__(self):
        try:
            for line in _lines(self.conn):
                msg = json.loads(line)
                if "say" in msg:
                    yield msg["say"]
                elif "exit" in msg:
                    yield msg
                    return
                elif "error" in msg:
                    raise _error(msg)
                else:
                    [(which, data)] = msg.items()
                    yield {which: api.unpack(data)}
            if not self.closed:
                raise DockerFailed(f"the claude-sandbox broker ({self.path}) refused this user or went away")
        finally:
            self.close()

    def close(self):
        self.closed = True
        with contextlib.suppress(OSError):
            self.conn.shutdown(socket.SHUT_RDWR)
        self.conn.close()


def _lines(conn):
    reader = conn.makefile("rb")
    while True:
        try:
            line = reader.readline()
        except OSError:  # reset: turned away
            return
        if not line:
            return
        yield line


def _try(send, obj):
    try:
        send(obj)
    except OSError:
        pass


def _feed(stdin, fd, send):
    """The input of a stream, as frames: an fd read to its end, or what a function writes."""
    class Frames(io.RawIOBase):
        def writable(self):
            return True

        def write(self, b):
            send(api.chunk("in", bytes(b)))
            return len(b)
    try:
        if fd is not None:
            while True:
                data = os.read(fd, 65536)
                if not data:
                    break
                send(api.chunk("in", data))
        else:
            _writer(stdin)(Frames())
    except OSError:
        pass
    _try(send, {"in_eof": True})


def _raw(fd, send):
    """This terminal in raw mode for the stream (keys go to the container as they are), its size
    sent now and on every change; what undoes both."""
    import termios
    import tty
    saved = termios.tcgetattr(fd)
    tty.setraw(fd)

    def resize(*_):
        try:
            size = os.get_terminal_size(fd)
            _try(send, {"resize": [size.lines, size.columns]})
        except OSError:
            pass
    resize()
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGWINCH, resize)

    def undo():
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        if previous is not None:
            signal.signal(signal.SIGWINCH, previous)
    return undo


def _write_all(fd, data):
    while data:
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            select.select([], [fd], [])


# --- build contexts ------------------------------------------------------------------------------

def _regex(pattern):
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif c == "*":
            out, i = out + "[^/]*", i + 1
        elif c == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(c), i + 1
    return re.compile(out + r"\Z")


def ignore_rules(text):
    """.dockerignore's lines as (regex, negated): its order matters, the last match wins."""
    rules = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = posixpath.normpath(line[1:].strip() if negated else line).lstrip("/")
        if pattern and pattern != ".":
            rules.append((_regex(pattern), negated))
    return rules


def ignored(path, rules):
    """Whether `path` (relative, with /) stays out: a pattern matching it or a directory above it."""
    parts = path.split("/")
    prefixes = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    out = False
    for rx, negated in rules:
        if any(rx.match(p) for p in prefixes):
            out = not negated
    return out


def pack(context, out):
    """The build context `context` as a tar written to the file `out`, what .dockerignore leaves.
    As this user: the broker never reads a path of ours."""
    try:
        with open(os.path.join(context, ".dockerignore")) as f:
            rules = ignore_rules(f.read())
    except FileNotFoundError:
        rules = []
    prune = not any(negated for _, negated in rules)  # else what is under an ignored directory may be back
    # GNU, not PAX (the default): docker sniffs stdin for a tar by its first header, which PAX makes an extended one.
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.GNU_FORMAT) as tar:
        for top, dirs, files in os.walk(context):  # a symlinked directory is in `dirs`, not followed
            rel_top = os.path.relpath(top, context)
            rel_top = "" if rel_top == "." else rel_top + "/"
            for name in sorted(files + dirs):
                rel = rel_top + name
                if rel in ("Dockerfile", ".dockerignore") or not ignored(rel, rules):
                    tar.add(os.path.join(top, name), arcname=rel, recursive=False)
            dirs.sort()
            if prune:
                dirs[:] = [d for d in dirs if not ignored(rel_top + d, rules)]


def pack_dockerfile(text, out):
    """A context of a Dockerfile alone."""
    data = text.encode() if isinstance(text, str) else bytes(text)
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.GNU_FORMAT) as tar:
        info = tarfile.TarInfo("Dockerfile")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


# --- the port's terms, on Docker ---------------------------------------------------------------------

FEATURES = {"nested_containers": "sysbox"}  # the port's name: the sandbox API's, where it is another
STATES = {"created": "waiting", "exited": "ended", "dead": "ended", "removing": "ended"}  # else running
SYSBOX = "sysbox-runc"  # the runtime a workload of nested_containers has (RTM-05)
KEPT = 64 << 20  # bytes of a workload's log, or of the end of a build's output, answered at most
CLEARING = 50  # seconds a throwaway container has to clear a volume
MARK = "CLAUDE_SANDBOX_EXEC"  # in the environment of a command run in a container, to end it by


@contextlib.contextmanager
def _errors():
    """The sandbox API's refusals and Docker's failures as the port's kinds (RTM-04)."""
    try:
        yield
    except NoSuchContainer as e:
        raise NotFound(str(e)) from None
    except api.Refused as e:
        raise Refused(str(e)) from None
    except (DockerFailed, OSError) as e:
        raise Failed(str(e)) from None


class Stream:
    """What an operation that goes on says, in the port's terms: iterated, `.send()` and `.close()` from any thread."""

    def __init__(self, source, said=lambda one: one):
        self.source, self.said = source, said

    def __iter__(self):
        with _errors():
            for one in self.source:
                yield self.said(one)

    def send(self, what) -> None:
        with _errors():
            self.source.send(what)

    def close(self) -> None:
        self.source.close()


class Adapter:
    """The port's operations on the Docker `env` says (RTM-02), looked for anew at each: their fields as
    runtime.py checked them, their answers in the port's terms."""

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.volumes = Volumes(self.env, self._cleared)
        self.secrets = Secrets(self.env)

    def describe(self) -> str:
        return connect(self.env).describe()

    def _op(self, op, args):
        with _errors():
            return connect(self.env).op(op, args)

    # --- workloads ---------------------------------------------------------------------------------

    def _source(self, source: dict) -> str:
        """The directory a mount's source is on this machine (volumes.py)."""
        if "volume" in source:
            return self.volumes.within(source["volume"], source.get("path"))
        if "secret" in source:
            return self.secrets.mounted(source["secret"], source.get("keys"))
        return source["host_path"]

    def _mounts(self, w: dict) -> list:
        """The workload's mounts as the sandbox API takes them. The place of one inside another that is a volume or a secret is
        made there first, as the user: Docker would make it as root, and cannot in what is mounted read-only."""
        found = [{"source": self._source(m["source"]), "target": m["target"], "readonly": m.get("readonly", False) or "secret" in m["source"]}
                 for m in w.get("mounts") or []]
        ours = {posixpath.normpath(m["target"]): made["source"] for m, made in zip(w.get("mounts") or [], found) if "host_path" not in m["source"]}
        for m in found:
            target = posixpath.normpath(m["target"])
            outer = max((o for o in ours if o != "/" and target.startswith(o + "/")), key=len, default=None)
            if outer is not None and os.path.isdir(ours[outer]):
                try:
                    os.close(entered(Path(ours[outer]), posixpath.relpath(target, outer).split("/"), make=True))
                except OSError as e:
                    raise Failed(f"workload.run: mounts: no place for {target} in what is mounted at {outer}: {e.strerror}") from None
        return found

    def _create(self, w: dict, attached: bool = False) -> str:
        """The workload's container made: its id. `attached`: its input is its caller's own, and ends with it."""
        body = {"name": w["name"], "image": w["image"], "labels": w.get("labels") or {}, "env": w.get("env") or {},
                "entrypoint": w.get("command"), "command": w.get("args") or [], "user": w.get("user"),
                "workdir": w.get("workdir"),
                "mounts": self._mounts(w),
                "features": [FEATURES.get(f, f) for f in w.get("features") or []],
                "networks": [{"name": n["name"], "aliases": n.get("aliases") or []} for n in w.get("networks") or []],
                "ports": [{"container": p["port"], **{k: p[k] for k in ("host_ip", "host_port") if k in p}}
                          for p in w.get("ports") or []],
                "tty": w.get("terminal", False), "interactive": w.get("input", False), "keep_input": not attached, "init": w.get("reaper", False),
                "drop_capabilities": w.get("unprivileged", False), "remove": w.get("cleanup", False),
                "host_gateway": w.get("host_services", False)}
        return self._op("sandbox.create", body)["id"]

    def _started(self, cid: str, start):
        """`start()`; where it could not, the container made is gone again: the port knows no workload
        that is made and not started."""
        try:
            with _errors():
                return start()
        except BaseException:
            try:
                self._op("sandbox.remove", {"id": cid, "force": True})
            except Exception:  # noqa: BLE001 - gone already, or its daemon is: what failed first is said
                pass
            raise

    def workload_run(self, w: dict) -> str:
        cid = self._create(w)
        self._started(cid, lambda: connect(self.env).op("sandbox.start", {"id": cid}))
        return w["name"]

    def attached(self, op: str, given: dict) -> int:
        if op == "image.build":
            with _errors():
                return connect(self.env).op("image.build", self._build(given), stdin=self._context(given))
        cid = self._create(given, attached=True)
        interactive = given.get("input", False)
        return self._started(cid, lambda: connect(self.env).op(
            "sandbox.start", {"id": cid, "attach": True, "interactive": interactive},
            stdin=INHERIT if interactive else None, tty_in=True))

    def execute(self, given: dict, limit=None, gone=None) -> dict:
        """The command in the workload, its input handed whole, its two outputs apart."""
        found = self.workload_inspect(given)  # not there: not_found, which the command's own status cannot say
        if found["state"] != "running":
            raise Failed(f"the workload {given['name']} does not run (it is {found['state']})")
        mark = f"{MARK}={secrets.token_hex(8)}"
        args = {"id": found["id"], "command": ["env", mark, *given["command"]], "user": given.get("user"),
                "workdir": given.get("workdir"), "interactive": "input" in given}
        try:
            code, out, err = self._captured("sandbox.exec", args, given["input"].encode() if "input" in given else None,
                                            limit, gone)
        except Overflow:
            self._end(found["id"], mark)
            raise
        return {"exit": code, "stdout": _decoded(out), "stderr": _decoded(err)}

    def _end(self, cid: str, mark: str) -> None:
        """What runs in the container with `mark` in its environment, the command and what it started,
        killed: Docker leaves a command be whose client is gone."""
        script = ('for p in /proc/[0-9]*; do tr "\\0" "\\n" <"$p/environ" 2>/dev/null | grep -qxF "$1" '
                  '&& kill -9 "${p#/proc/}" 2>/dev/null; done; exit 0')
        until = time.monotonic() + 5
        try:
            self._captured("sandbox.exec", {"id": cid, "command": ["sh", "-c", script, "sh", mark], "user": "0"}, None, 1 << 16,
                           lambda: time.monotonic() > until)
        except (Overflow, Failed, NotFound, Refused):
            pass  # its container is going, or has no shell: its client is gone all the same

    def _captured(self, op, args, stdin, limit=None, gone=None, take=None):
        """A streaming op's exit status and its two outputs, held here, or each part handed to `take(which, data)` as it comes; past
        `limit` bytes together, or once `gone()`, it is ended (Overflow)."""
        docker = connect(self.env)
        said = {}

        def run(out, err):
            try:
                said["exit"] = docker.op(op, args, stdin=stdin, stdout=out, stderr=err)
            except BaseException as e:  # noqa: BLE001 - raised below, by the thread that asked
                said["error"] = e
            finally:
                os.close(out)
                os.close(err)
        pipes = [os.pipe(), os.pipe()]
        kept = {pipes[0][0]: bytearray(), pipes[1][0]: bytearray()}
        worker = threading.Thread(target=run, args=(pipes[0][1], pipes[1][1]), daemon=True)
        worker.start()
        try:
            open_ = set(kept)
            while open_:
                for fd in select.select(list(open_), [], [], 0.5)[0]:
                    chunk = os.read(fd, 1 << 16)
                    if take is None:
                        kept[fd] += chunk
                    elif chunk:
                        take("out" if fd == pipes[0][0] else "err", chunk)
                    if not chunk:
                        open_.discard(fd)
                if (limit is not None and sum(map(len, kept.values())) > limit) or (gone is not None and gone()):
                    docker.end()
                    raise Overflow()
        finally:
            for fd in kept:
                os.close(fd)
        worker.join()
        if "error" in said:
            with _errors():
                raise said["error"]
        return said["exit"], *(bytes(b) for b in kept.values())

    def workload_inspect(self, given: dict) -> dict:
        return _workload(self._op("sandbox.inspect", {"id": given["name"]}))

    def workload_attach(self, given: dict) -> Stream:
        with _errors():
            return Stream(connect(self.env).lasting("sandbox.attach", {"id": given["name"], "start": given.get("start") or {}}))

    def workload_watch(self, given: dict) -> Stream:
        def said(one):
            if isinstance(one, list):
                return [_workload(c) for c in one]
            [(what, of)] = one.items()
            return {what: of if what == "removed" else _workload(of)}
        with _errors():
            return Stream(connect(self.env).lasting("sandbox.watch", {"labels": given.get("labels") or {}}), said)

    def workload_list(self, given: dict) -> list:
        return [_workload(c) for c in self._op("sandbox.list", {"labels": given.get("labels") or {}})]

    def workload_log(self, given: dict) -> str:
        """What it printed, on either output, as text."""
        found = self.workload_inspect(given)
        r, w = os.pipe()
        docker, said, kept = connect(self.env), {}, bytearray()

        def run():
            try:
                said["exit"] = docker.op("sandbox.logs", {"id": found["id"], "tail": given.get("tail")}, stdout=w, stderr=w)
            except BaseException as e:  # noqa: BLE001 - raised below
                said["error"] = e
            finally:
                os.close(w)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        with os.fdopen(r, "rb", buffering=0) as f:
            while chunk := f.read(1 << 16):
                kept += chunk
                if len(kept) > KEPT:
                    docker.end()
                    raise Failed(f"the output of {given['name']} is more than {KEPT >> 20} MiB: ask for its last lines (tail)")
        worker.join()
        if "error" in said:
            with _errors():
                raise said["error"]
        if said["exit"]:
            raise Failed(_decoded(bytes(kept)).strip() or f"its output could not be read (exit status {said['exit']})")
        return _decoded(bytes(kept))

    def workload_remove(self, given: dict) -> bool:
        try:
            self._op("sandbox.remove", {"id": given["name"], "force": True})
            return True
        except NotFound:
            return False

    # --- networks ----------------------------------------------------------------------------------

    def network_create(self, given: dict) -> None:
        self._op("network.create", {"name": given["name"], "labels": given.get("labels") or {}, "outbound": given.get("outbound", False),
                                    "host_access": given.get("host_access", False)})

    def network_connect(self, given: dict) -> None:
        self._op("network.connect", {"network": given["network"], "id": given["name"], "aliases": given.get("aliases") or []})

    def network_disconnect(self, given: dict) -> None:
        self._op("network.disconnect", {"network": given["network"], "id": given["name"]})

    def network_list(self, given: dict) -> list:
        return self._op("network.list", {"labels": given.get("labels") or {}})

    def network_remove(self, given: dict) -> bool:
        try:
            self._op("network.remove", {"network": given["name"]})
            return True
        except NotFound:
            return False

    # --- volumes and secrets (volumes.py) ------------------------------------------------------------

    def volume_create(self, given: dict) -> None:
        self.volumes.create(given["name"], given.get("labels") or {})

    def volume_list(self, given: dict) -> list:
        return self.volumes.list(given.get("labels") or {})

    def volume_path(self, given: dict) -> str:
        return self.volumes.within(given["name"])

    def volume_remove(self, given: dict) -> bool:
        return self.volumes.remove(given["name"])

    def secret_put(self, given: dict) -> None:
        self.secrets.put(given["name"], given["key"], given["data"])

    def secret_remove(self, given: dict) -> bool:
        return self.secrets.remove(given["name"], given.get("key"))

    def _cleared(self, folder: str) -> None:
        """RTM-11: what other users of a workload wrote in the directory `folder` of the user's, removed by root in a
        throwaway container of the newest of the user's images the sandbox's run built, without a network and with nothing
        else mounted. It has a tag: the broker runs no other (allow_image)."""
        mine = str(os.getuid())
        images = sorted((i for i in self._op("image.list", {"reference": None, "built": True})
                         if i["tags"] and i["labels"].get(api.INPUTS) and i["labels"].get(api.OWNER, mine) == mine), key=lambda i: i["created"], reverse=True)
        if not images:
            raise Failed("there is no image of the sandbox's to remove what another user wrote in it with")
        cid = self._op("sandbox.create", {
            "name": f"claude-sandbox-clear-{secrets.token_hex(6)}", "image": images[0]["id"], "entrypoint": "find", "user": "0",
            "command": ["/volume", "-mindepth", "1", "-delete"], "mounts": [{"source": folder, "target": "/volume", "readonly": False}]})["id"]
        try:
            self._op("sandbox.start", {"id": cid})
            until = time.monotonic() + CLEARING
            while self._op("sandbox.inspect", {"id": cid})["exit"] is None:
                if time.monotonic() > until:
                    raise Failed(f"removing what another user wrote in it took more than {CLEARING} s")
                time.sleep(0.1)
        finally:
            with contextlib.suppress(NotFound):
                self._op("sandbox.remove", {"id": cid, "force": True})

    # --- images --------------------------------------------------------------------------------------

    @staticmethod
    def _build(given: dict) -> dict:
        return {"tag": given["name"], "build_args": given.get("args") or {}, "labels": given.get("labels") or {},
                "pull": given.get("newest_bases", False)}

    @staticmethod
    def _context(given: dict):
        """The build context as a tar: a directory's (packed here, as you, as its .dockerignore says), or
        a recipe's alone."""
        if "context" in given:
            if not os.path.isdir(given["context"]):
                raise Refused(f"image.build: context: there is no directory {given['context']}")
            return lambda f: pack(given["context"], f)
        return lambda f: pack_dockerfile(given["recipe"], f)

    def image_build(self, given: dict) -> dict:
        with tempfile.TemporaryFile() as said:
            with _errors():
                code = connect(self.env).op("image.build", self._build(given), stdin=self._context(given),
                                            stdout=said.fileno(), stderr=said.fileno())
            said.seek(max(0, said.seek(0, os.SEEK_END) - KEPT))
            return {"exit": code, "output": _decoded(said.read())}

    def build(self, given: dict, said, gone=None) -> dict:
        """image_build(), what it prints told as it comes."""
        try:
            code, _, _ = self._captured("image.build", self._build(given), self._context(given), gone=gone, take=said)
        except Overflow:
            raise Failed(f"the build of {given['name']} was ended: nobody waits for it any more") from None
        return {"exit": code, "output": ""}

    def image_list(self, given: dict) -> list:
        return [{"id": i["id"], "names": i["tags"], "labels": i["labels"], "created": i["created"]}
                for i in self._op("image.list", {"reference": given.get("name"), "built": given.get("built", False)})]

    def image_remove(self, given: dict) -> list:
        return self._op("image.remove", {"ids": given["ids"]})["removed"]

    def runtime_info(self, given: dict) -> dict:
        said = self._op("host.info", {})
        return {"nested_containers": SYSBOX in said["runtimes"], "tun": said["tun"], "kvm": said["kvm"]}


def _decoded(data: bytes) -> str:
    return data.decode("utf-8", "replace")


def _workload(c: dict) -> dict:
    """A container as the sandbox API answers it, in the port's terms."""
    return {"id": c["id"], "name": c["name"], "image": c["image"],
            "state": STATES.get(c["state"], "running" if c["running"] else "ended"),
            "exit": c["exit"], "started": c["started"], "labels": c["labels"], "networks": c["networks"],
            "ports": [{"port": p["container"], "host_ip": p["host_ip"], "host_port": p["host_port"]} for p in c["ports"]],
            "mounts": c["mounts"]}
