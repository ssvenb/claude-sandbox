#!/usr/bin/env python3
"""The host's Docker, as claude-sandbox uses it (#156): the typed operations of the sandbox API
(src/broker/sandbox_api.py), behind one interface with two implementations.

    BrokerDocker  install-host.sh's broker, on /run/claude-sandbox/broker.sock (or the socket
                  CLAUDE_SANDBOX_BROKER names): for a user who is not in the docker group
    LocalDocker   `docker` itself, for a user who is (a laptop), or root

connect() picks one, once: the broker where its socket is, else local (CLAUDE_SANDBOX_BROKER="" says
local). Both build the same Docker request from the same request (sandbox_api.Executor): the
broker runs it as root, after what it checks beyond the request; LocalDocker runs it as you. A
sandbox.create goes to Docker's API on its unix socket (LocalDocker's: DOCKER_HOST, else the docker
context's), so the container's env is on no command line (#84).

This is layer 2's, and the only client the broker has. Only the services use it: the sandbox
service (src/services/sandbox) imports it (flat: `import sandbox_docker`, with this directory on
sys.path) for the driver interface's runs, and hands it on to the plugins: their Python as its
docker.py, a host stage's hooks as `sandbox_docker OP [JSON]` (its spec.py's helper runs this file),
which prints an op's result as JSON, or streams it.
"""
from __future__ import annotations

import io
import json
import os
import posixpath
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "broker"))  # layer 1: the API both speak
if str(Path(__file__).resolve().parents[2]) not in sys.path:  # src, for common.host (run as a script)
    sys.path.append(str(Path(__file__).resolve().parents[2]))
from common.host import say  # noqa: E402
import sandbox_api as api  # noqa: E402
from sandbox_api import OWNER, DockerFailed, NoSuchContainer, Refused  # noqa: E402,F401

DEFAULT_SOCKET = "/run/claude-sandbox/broker.sock"
INHERIT = "inherit"  # a stream's stdin: this process's own
RELAYED = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)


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
    """The sandbox API's operations, as methods. A streaming one (start attached, exec, logs, build)
    takes `stdin` (None, INHERIT, an fd, bytes, or a function writing to a file it is handed),
    `stdout` and `stderr` (fds; this process's own by default), and returns the exit status."""

    kind = ""

    def describe(self):
        raise NotImplementedError

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        raise NotImplementedError

    # containers
    def create(self, **args):
        return self.op("sandbox.create", args)["id"]

    def start(self, id, attach=False, interactive=False, **io):
        return self.op("sandbox.start", {"id": id, "attach": attach, "interactive": interactive},
                       **({"stdin": INHERIT if interactive else None, "tty_in": True} | io) if attach else {})

    def stop(self, id, timeout=None):
        self.op("sandbox.stop", {"id": id, "timeout": timeout})

    def remove(self, id, force=False):
        """Whether there was one to remove."""
        try:
            self.op("sandbox.remove", {"id": id, "force": force})
            return True
        except NoSuchContainer:
            return False

    def exec(self, id, command, user=None, workdir=None, interactive=False, tty=False, **io):
        return self.op("sandbox.exec", {"id": id, "command": list(command), "user": user,
                                        "workdir": workdir, "interactive": interactive, "tty": tty},
                       **({"stdin": INHERIT if interactive else None, "tty_in": tty} | io))

    def list(self, name=None, labels=None):
        return self.op("sandbox.list", {"name": name, "labels": labels or {}})

    def inspect(self, id):
        return self.op("sandbox.inspect", {"id": id})

    def logs(self, id, follow=False, tail=None, **io):
        return self.op("sandbox.logs", {"id": id, "follow": follow, "tail": tail}, **io)

    # images
    def build(self, tag, context=None, dockerfile=None, build_args=None, labels=None, target=None, quiet=False,
              pull=False, **io):
        """From a context directory (packed here, as you, as its .dockerignore says) or a Dockerfile's
        text; `pull`: on the newest base images, fetched for this build."""
        source = (lambda f: pack(context, f)) if context is not None else (lambda f: pack_dockerfile(dockerfile, f))
        return self.op("image.build", {"tag": tag, "build_args": build_args or {}, "labels": labels or {},
                                       "target": target, "quiet": quiet, "pull": pull}, **({"stdin": source} | io))

    def images(self, reference=None, built=False):
        """`built`: only the images the sandbox's run built."""
        return self.op("image.list", {"reference": reference, "built": built})

    def remove_images(self, ids):
        """Removes those of the images (by id) the sandbox's run built that are yours (or no one's)
        and no container uses: the ids removed."""
        return self.op("image.remove", {"ids": list(ids)})["removed"]

    def info(self):
        return self.op("host.info", {})


# --- local: docker itself --------------------------------------------------------------------------

class LocalDocker(Docker, api.Executor):
    kind = "local"

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.owner = os.getuid()
        self.io = None

    def describe(self):
        return "this user's own (docker)"

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        self.io = (stdin, stdout, stderr)
        return self.execute(op, args)

    def engine_create(self, name, body):
        return api.engine_create(self.engine_socket(), name, body)

    def engine_socket(self):
        """Docker's socket as the docker CLI would find it: DOCKER_HOST, else the current context's
        endpoint (Docker Desktop's, rootless), else the default one."""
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
            message = done.stderr.strip() or f"docker {argv[0]} failed"
            raise (NoSuchContainer if "No such container" in message else DockerFailed)(message)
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
        proc = subprocess.Popen(["docker", *argv], env=self.env, stdin=stdin_arg, stdout=stdout, stderr=stderr)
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
        # Not subprocess.run: a signal that ends this process leaves the docker client be (it gets
        # its own, from the process group), as `docker run` always did.
        code = proc.wait()
        return code if code >= 0 else 128 - code


def _writer(stdin):
    if isinstance(stdin, (bytes, bytearray)):
        return lambda f: f.write(stdin)
    return stdin


# --- the broker ------------------------------------------------------------------------------------

class BrokerDocker(Docker):
    kind = "broker"

    def __init__(self, path):
        self.path = path

    def describe(self):
        return f"the broker at {self.path}"

    def op(self, op, args, stdin=None, stdout=1, stderr=2, tty_in=False):
        api.check(op, args)  # early, and the same refusal the broker would give
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(self.path)
        except OSError as e:
            raise DockerFailed(f"the claude-sandbox broker ({self.path}) does not answer: {e}") from None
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

    def _answer(self, conn, send, op, stdin, stdout, stderr, tty_in):
        restore = []
        if op in api.STREAMS:
            in_fd = 0 if stdin == INHERIT else stdin if isinstance(stdin, int) else None
            if tty_in and in_fd is not None and os.isatty(in_fd):
                restore.append(_raw(in_fd, send))
            if stdin is not None:
                threading.Thread(target=_feed, args=(stdin, in_fd, send), daemon=True).start()
            if threading.current_thread() is threading.main_thread():
                previous = {sig: signal.getsignal(sig) for sig in RELAYED}
                for sig in RELAYED:
                    signal.signal(sig, lambda signum, _f: _try(send, {"signal": signum}))
                restore.append(lambda: [signal.signal(s, h) for s, h in previous.items()])
        try:
            for line in _lines(conn):
                msg = json.loads(line)
                if "out" in msg or "err" in msg:
                    _write_all(stdout if "out" in msg else stderr, api.unpack(msg.get("out", msg.get("err"))))
                elif "exit" in msg:
                    return msg["exit"]
                elif "result" in msg:
                    return msg["result"]
                elif "error" in msg:
                    exc = NoSuchContainer if msg.get("missing") else Refused if msg.get("refused") else DockerFailed
                    raise exc(msg["error"])
        finally:
            for undo in reversed(restore):
                undo()
        raise DockerFailed(f"the claude-sandbox broker ({self.path}) refused this user or went away")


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


# --- what a host stage hands the sandbox ----------------------------------------------------------

def spec(entries):
    """SANDBOX_SPEC's entries (spec.sh: env:NAME=VALUE, mount:ro|rw:TARGET:SOURCE,
    feature:NAME, port:CONTAINER:HOST_PORT:HOST_IP) as sandbox.create's fields."""
    out = {"env": {}, "mounts": [], "features": [], "ports": []}
    for entry in entries:
        kind, _, rest = entry.partition(":")
        if kind == "env":
            name, _, value = rest.partition("=")
            out["env"][name] = value
        elif kind == "mount":
            mode, target, source = rest.split(":", 2)
            out["mounts"].append({"source": source, "target": target, "readonly": mode == "ro"})
        elif kind == "feature":
            out["features"].append(rest)
        elif kind == "port":
            container, host_port, host_ip = rest.split(":", 2)
            out["ports"].append({"container": int(container), "host_port": int(host_port) if host_port else None,
                                 "host_ip": host_ip or "127.0.0.1"})
        else:
            raise Refused(f"not a sandbox spec entry: {entry!r}")
    return out


# --- the command line, for the shell stages ---------------------------------------------------------

def main(argv, stdin=None):
    """sandbox_docker.py OP [JSON|-]: the op's result as JSON on stdout, or its stream and exit status;
    `run JSON`: a sandbox.create then its start.
    sandbox_docker.py spec ENTRY... | spec -: the entries as sandbox.create's fields. Refused: 125.
    `-` reads the JSON (or the entries, NUL-separated) from stdin: what carries an env value (a
    secret) goes there, never as an argument, which every user on the host may read (#84)."""
    stdin = sys.stdin if stdin is None else stdin
    if argv[:1] == ["spec"]:
        entries = [e for e in stdin.read().split("\0") if e] if argv[1:] == ["-"] else argv[1:]
        print(json.dumps(spec(entries)))
        return 0
    if not argv or len(argv) > 2:
        say("usage: sandbox_docker.py OP [JSON|-] | spec ENTRY... | spec -", file=sys.stderr)
        return 2
    op, args = argv[0], json.loads(stdin.read() if argv[1:] == ["-"] else argv[1]) if len(argv) > 1 else {}
    try:
        docker = connect()
        if op == "run":  # sandbox.create, then sandbox.start: attached (its exit status), or detached (its id)
            detach = args.pop("detach", False)
            cid = docker.create(**args)
            if detach:
                docker.start(cid)
                print(cid)
                return 0
            return docker.start(cid, attach=True, interactive=bool(args.get("interactive")))
        if op in api.STREAMS:
            interactive = bool(args.get("interactive"))
            return docker.op(op, args, stdin=INHERIT if interactive else None, tty_in=bool(args.get("tty")))
        print(json.dumps(docker.op(op, args)))
        return 0
    except Refused as e:
        say(f"sandbox_docker: {e}", file=sys.stderr)  # its caller's to say (spec.py names the op)
        return 1 if isinstance(e, NoSuchContainer) else 125
    except (DockerFailed, ValueError) as e:  # docker said no, or something no docker says
        say(f"sandbox_docker: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
