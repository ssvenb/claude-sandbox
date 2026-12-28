#!/usr/bin/env python3
"""The Docker broker (#154, #156): the host's Docker, for a user who is not in the `docker` group.

The `docker` group is root on the host (`docker run --privileged -v /:/host …`), so the user who
runs claude-sandbox is not in it. This service runs as root instead, on a unix socket only that
user may open (install-host.sh's systemd units, socket-activated), and runs for them the typed
operations of sandbox_api.py, beside it: {"v": 1, "op": …, "args": {…}}, one a connection. It
never takes a docker argv, the caller's environment or their file descriptors: it builds the argv
itself from the checked request (sandbox_api.Executor), except for what goes to
Docker's API on its socket: sandbox.create's and network.create's JSON bodies, so that a container's env (the
run's secrets) is on no command line another user could read (#84), and what no argv does; and it streams what an op prints and reads
(an exec, a build's context) as frames on the connection, through a pty of
its own when the caller asked for a terminal.

    broker.py --user NAME [--socket PATH] [--stack-socket PATH] [--docker PATH] [--docker-socket PATH] [--stage-dir DIR] [--allow-root DIR]...
              [--network-range CIDR]

Beyond what sandbox_api checks of a request's fields, the broker holds:

  - Containers are the caller's own: every one it creates is labelled with their uid (OWNER), and
    an op naming another (by name or id) finds no such container. Nor one of the services' stack, but to look at it and to put it
    on a network; and none is made that would be taken for one, by its name or by a label of its own or of its image's (SEC-119).
  - Networks are the caller's own too (SEC-106), and made of nothing of theirs but a name, labels and the kind
    (SEC-105): an address block of its own from --network-range, no IPv6, and closed to all but its members unless it
    is to be open; read back before the broker answers, and removed where it is not so. No container is made
    on Docker's shared bridge.
  - The stack (stack.up, stack.restart, stack.status, stack.token, stack.export, stack.import): root's compose file alone, with nothing of the caller's but a container's name and
    the stack's options, each checked (stack.py, SEC-108, SEC-122), and what an import holds, as data (stack.export, stack.import: SEC-136); the driver's token for the user it runs for, by the kernel's word on the caller (SEC-125); on a socket of its own, which no container has, and on no other (SEC-123).
  - Images: a claude-agent[:…] or claude-sandbox-…[:…] tag, or the id of an image tagged so or one
    of the caller's containers runs. Never pulled.
  - The containers of a run's own processes (sandbox_api.OWN_KINDS) are of the runs' image, and have nothing to gain (SEC-110);
    each is handed the account of its user and the host's authorities, which root keeps (STK-40, STK-16).
  - Mounts (SOURCES): an absolute, normalized path below one of the directories in which the sandbox keeps what a container
    is handed (MOUNTED: SEC-118), as the caller's container sees them, below the home directory of its user there (sandbox_api.HOME), and opened in the stack's volume,
    where they lie; or below --allow-root; owned by the caller, no symlink on the way: opened component by component with O_NOFOLLOW, and that open file bind-mounted (as
    root, from /proc/self/fd) onto a path in the root-only --stage-dir, which is what docker is
    handed. What docker mounts is the very file that was checked, whatever the caller renames or
    swaps in meanwhile. The staged mount goes once its container has started (its own mount
    namespace keeps a copy), or is gone.

It needs only Python's standard library and runs as `python3 -I`: install-host.sh copies it,
sandbox_api.py, mounts.py, stack.py and common.host to a root-owned directory, so nothing the user may write is ever run as root.
"""
from __future__ import annotations

import argparse
import fcntl
import functools
import json
import os
import pwd
import queue
import secrets
import signal
import socket
import stat
import struct
import subprocess
import sys
import termios
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # root's copies beside it
import sandbox_api as api  # noqa: E402
import stack  # noqa: E402
from common.host import Repeated, get_logger  # noqa: E402  stack.py has made it to be found
from mounts import Sources, bind, unbind  # noqa: E402
from sandbox_api import NoSuchContainer, Refused, DockerFailed  # noqa: E402

log = get_logger("Docker broker")

SOCKET = "/run/claude-sandbox/broker.sock"
STACK_SOCKET = "/run/claude-sandbox-host/stack.sock"  # the stack's operations' own (SEC-123)
STAGE = "/run/claude-sandbox-broker"
# Where a mount may come from, as the containers call it, in their home directory (SEC-118; ARCHITECTURE.md › Where a mount may come from): mirrors; projects' data
# and plugins' volumes; the sandbox service's secrets; home copies; the runs' credentials.
MOUNTED = (".agent-workspaces", ".local/share/claude-sandbox",
           *(f".local/state/claude-sandbox/{d}" for d in ("sessions", "agent/homes", "credentials/runs")))
MAX_LINE = 16 << 20
MAX_IMPORT = 64 << 20  # on the stack's socket: an import holds 16 MiB (CFG-32), and is written longer than its file is
SIGNALS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2}


# --- mount sources ----------------------------------------------------------------------------

class Stage:
    """One sandbox.create's staged mounts, under the root-only stage directory: what docker is
    handed in place of the caller's paths, kept until the container has started (or is gone).
    `binding` False (the tests) hands docker the checked path itself."""

    def __init__(self, root, binding=True):
        self.dir = None
        self.root, self.binding, self.n = root, binding, 0
        self.lock = threading.Lock()

    def add(self, fd, path):
        if not self.binding:
            return path
        if self.dir is None:
            self.dir = os.path.join(self.root, secrets.token_hex(8))
            os.mkdir(self.dir, 0o700)
        self.n += 1
        target = os.path.join(self.dir, str(self.n))
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            os.mkdir(target, 0o700)
        else:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600))
        bind(fd, target)
        return target

    def release(self):
        # Once, whoever comes first: the request's end, or the container having started.
        with self.lock:
            directory, self.dir = self.dir, None
        if directory is not None:
            release(directory)


def release(directory):
    """A request's staged mounts unmounted, and their mount points removed: one at a time, an empty
    directory or a file. Never as a tree: one still mounted is the caller's, and their files with it."""
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return
    for name in names:
        target = os.path.join(directory, name)
        unbind(target)
        try:
            os.rmdir(target) if os.path.isdir(target) and not os.path.islink(target) else os.unlink(target)
        except OSError:
            pass  # still mounted (busy, not empty): left, not followed
    try:
        os.rmdir(directory)
    except OSError:
        pass


# --- a connection --------------------------------------------------------------------------------

class Connection(api.Executor):
    """One client's one request: checked, run, answered on the connection."""

    def __init__(self, broker, conn, uid, of_the_stack=False):
        self.broker, self.conn, self.owner = broker, conn, uid
        self.of_the_stack = of_the_stack  # whether it came over the stack's socket
        self.reader = None
        self.send_lock = threading.Lock()
        self.stage_ = None
        self.proc = None
        self.proc_lock = threading.Lock()
        self.gone = False
        self.inbox = queue.Queue()  # the client's input (bytes; None at its end), until a stream takes it
        self.tty = None  # the pty's master, for {"resize"}
        self.lasting = None  # what goes on until the client closes it (api.LASTING)

    # the wire
    def send(self, obj):
        with self.send_lock:
            self.conn.sendall(api.frame(obj))

    def send_data(self, key, chunk):
        with self.send_lock:
            self.conn.sendall(api.data(key, chunk))

    def line(self):
        self.reader = self.reader or self.conn.makefile("rb")
        most = MAX_IMPORT if self.of_the_stack else MAX_LINE
        line = self.reader.readline(most + 1)
        if len(line) > most:
            raise Refused("request too long")
        return json.loads(line) if line.strip() else None

    def listen(self):
        """The client's frames, after its request: input, resizes, signals; its end stops what runs."""
        while True:
            try:
                msg = self.line()
            except (OSError, ValueError, Refused):
                msg = None
            if not isinstance(msg, dict):
                with self.proc_lock:
                    self.gone = True
                    if self.proc and self.proc.poll() is None:
                        self.proc.terminate()
                self.inbox.put(None)
                if self.lasting is not None:
                    self.lasting.close()
                return
            if self.lasting is not None:
                self.told(msg)
                continue
            if "in" in msg:
                try:
                    self.inbox.put(api.unpack(msg["in"]))
                except (ValueError, TypeError):
                    pass
            elif msg.get("in_eof"):
                self.inbox.put(None)
            elif "resize" in msg and self.tty is not None:
                try:
                    rows, cols = (int(x) for x in msg["resize"])
                    fcntl.ioctl(self.tty, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                    with self.proc_lock:
                        if self.proc and self.proc.poll() is None:
                            self.proc.send_signal(signal.SIGWINCH)
                except (OSError, ValueError, TypeError):
                    pass
            elif isinstance(msg.get("signal"), int) and msg["signal"] in SIGNALS:
                with self.proc_lock:
                    if self.proc and self.proc.poll() is None:
                        self.proc.send_signal(msg["signal"])

    def told(self, msg):
        """A frame of the client of an attached container: its input, its terminal's size, a signal. One of another form
        is dropped."""
        try:
            if "in" in msg:
                msg = {"in": api.unpack(msg["in"])}
            self.lasting.send(msg)
        except (AttributeError, ValueError, TypeError, Refused, DockerFailed):
            pass

    def lasts(self, answer):
        """What goes on, told as it comes: each of an attached container's as a frame, each of a watch's as {"say": …}."""
        self.lasting = answer
        threading.Thread(target=self.listen, daemon=True).start()  # from here on: what the client sends is this one's
        try:
            for one in answer:
                if isinstance(answer, api.Watch):
                    self.send({"say": one})
                elif "exit" in one:
                    self.send(one)
                else:
                    [(which, data)] = one.items()
                    self.send_data(which, data)
        finally:
            answer.close()

    # docker
    def env(self):
        return {"PATH": os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"), "HOME": os.environ.get("HOME", "/root"),
                "LANG": "C.UTF-8", "DOCKER_CLI_HINTS": "false", "BUILDX_BUILDER": "default"}

    def run(self, argv):
        done = subprocess.run([self.broker.docker, *argv], env=self.env(), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False)
        if done.returncode:
            raise api.failed(argv, done.stderr)
        return done.stdout

    def engine_socket(self):
        return self.broker.docker_socket

    def network_range(self):
        return self.broker.network_range

    def stream(self, argv, tty, interactive):
        if tty:
            master, slave = os.openpty()
            self.tty = master
            stdio = {"stdin": slave, "stdout": slave, "stderr": slave}
        else:
            stdio = {"stdin": subprocess.PIPE if interactive else subprocess.DEVNULL,
                     "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT if argv[0] == "logs" else subprocess.PIPE}  # a log in one, in its order
        with self.proc_lock:
            if self.gone:
                return 130
            self.proc = proc = subprocess.Popen([self.broker.docker, *argv], env=self.env(), start_new_session=True,
                                                **stdio)
        pumps = []
        if tty:
            os.close(slave)
            if interactive:
                threading.Thread(target=self.feed, args=(master, None), daemon=True).start()
            pumps.append(threading.Thread(target=self.pump, args=(master, "out"), daemon=True))
        else:
            if interactive:
                threading.Thread(target=self.feed, args=(proc.stdin.fileno(), proc.stdin), daemon=True).start()
            pumps += [threading.Thread(target=self.pump, args=(pipe.fileno(), which), daemon=True) for pipe, which in ((proc.stdout, "out"), (proc.stderr, "err")) if pipe]
        for p in pumps:
            p.start()
        code = proc.wait()
        for p in pumps:
            p.join(5)
        if tty:
            os.close(master)
        return code if code >= 0 else 128 - code

    def feed(self, fd, closing):
        """The client's input into docker's stdin, as it came (also what came before docker ran);
        at its end, stdin closed (a pty's stays: the terminal is not gone)."""
        while True:
            chunk = self.inbox.get()
            if chunk is None:
                if closing is not None:
                    _close(closing)
                return
            try:
                _write_all(fd, chunk)
            except OSError:
                return

    def pump(self, fd, key):
        while True:
            try:
                chunk = os.read(fd, 65536)
            except OSError:  # a pty's EIO, once its last user is gone
                return
            if not chunk:
                return
            try:
                self.send_data(key, chunk)
            except OSError:
                return

    # what the broker holds beyond the request's fields
    def admit(self, a):
        """SEC-119: the image, by its ID, as it was looked at: whatever its name leads to by the time the container is made. A container has its
        image's labels, those of every image that one was built on among them, and over them the request's."""
        if api.SERVICES_NAME.match(a["name"]):  # the same words whether there is one or not
            raise Refused(f"name {a['name']!r}: only a container of the sandbox's services is called so")
        found = self.allow_image(a["image"])
        labels = {**((found.get("Config") or {}).get("Labels") or {}), **a["labels"]}
        if label := api.a_services(labels):
            raise Refused(f"label {label!r}, of the request or of image {a['image']!r}: the containers of the sandbox's services are known by it")
        if (kind := labels.get(api.KIND)) in api.OWN_KINDS:
            if api.KIND not in a["labels"]:  # own_kind() goes by the request's
                raise Refused(f"label {api.KIND!r} of image {a['image']!r}: a container is of the kind {kind} by its request alone")
            if found["Id"] != self.runs_image():
                raise Refused(f"image {a['image']!r}: a container of the kind {kind} is of the runs' image, {api.RUNS_IMAGE}, alone")
        return found["Id"]

    def runs_image(self):
        """The ID of the image that has that name now; None for none."""
        try:
            return json.loads(self.run([*api.INSPECT_IMAGES, api.RUNS_IMAGE]))[0]["Id"]
        except DockerFailed:
            return None

    def own_mounts(self):
        """Root's own files of the stack, which nobody else can put another in the place of; the second is empty where the host has no store, and Debian's hold."""
        folder = os.path.join(self.broker.kept, str(self.owner))
        found = {os.path.join(folder, stack.PASSWD): "/etc/passwd", os.path.join(folder, stack.TRUSTED): "/etc/ssl/certs/ca-certificates.crt"}
        return {source: target for source, target in found.items() if os.path.isfile(source) and os.path.getsize(source)}

    def allow_image(self, image):
        """The image, as Docker has it, where the caller may have a container of it."""
        tagged = api.IMAGE_TAG.match(image)
        try:
            found = json.loads(self.run([*api.INSPECT_IMAGES, image]))[0]
        except DockerFailed:
            if tagged:
                raise
            raise Refused(f"image {image!r}: no such image") from None
        if tagged or any(api.IMAGE_TAG.match(t) for t in found.get("RepoTags") or []):
            return found
        if found["Id"] in {c["Image"] for c in self.inspected(self.run(api.list_argv(self.owner, {})).split())}:
            return found
        raise Refused(f"image {image!r}: neither claude-sandbox's nor one of your containers'")

    def volume(self):
        """Where the stack's volume lies on the host, as Docker says; stack.py makes it."""
        return os.path.realpath(self.run(["volume", "inspect", "--format", "{{.Mountpoint}}", api.volume_name(self.owner)]).strip())

    def stage(self, mounts):
        self.stage_ = Stage(self.broker.stage_dir, self.broker.binding)
        out, volume = [], functools.cache(self.volume)
        for m in mounts:
            fd = self.broker.sources.open(m["source"], self.owner, volume)
            try:
                out.append(self.stage_.add(fd, m["source"]))
            finally:
                os.close(fd)
        return out

    def unstage(self):
        if self.stage_:
            self.stage_.release()

    def created(self, cid):
        if self.stage_ and self.stage_.dir:
            with open(os.path.join(self.stage_.dir, "container"), "x") as f:
                f.write(cid)

    def started(self, cid):
        """Its staged mounts go once it runs."""
        self.broker.release_for(cid)

    def removed(self, cid):
        self.broker.release_for(cid)

    def execute(self, op, args):
        if op in api.STACK:
            name = op.removeprefix("stack.")
            return getattr(self.broker.stack(self.owner), "import_" if name == "import" else name)(**args)
        return super().execute(op, args)

    # the request
    def serve(self):
        try:
            op, args = api.parse_request(self.line())
            if (op in api.STACK) != self.of_the_stack:
                raise Refused(f"no operation {op!r} on this socket")
        except (ValueError, Refused, TypeError) as e:
            self.send({"error": f"refused: {e}", "refused": True})
            return
        if op not in api.LASTING:
            threading.Thread(target=self.listen, daemon=True).start()
        try:
            result = self.execute(op, args)
            if op in api.LASTING:
                self.lasts(result)
                return
        except NoSuchContainer as e:
            self.send({"error": str(e), "missing": True})
        except Refused as e:
            self.send({"error": f"refused: {e}", "refused": True})
        except DockerFailed as e:
            self.send({"error": str(e)})
        else:
            self.send({"exit": result} if op in api.STREAMS else {"result": result})


def _write_all(fd, chunk):
    while chunk:
        chunk = chunk[os.write(fd, chunk):]


def _close(f):
    try:
        f.close()
    except OSError:
        pass


def peer_uid(conn):
    _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return uid


class Broker:
    TRIES = 20.0  # seconds between two looks at whether the stack waits for an address (STK-31)

    def __init__(self, uids, sources, docker="docker", stage_dir=STAGE, binding=True, docker_socket=api.DOCKER_SOCKET,
                 network_range=api.RANGE, stack_file=stack.FILE, kept=stack.KEPT):
        self.uids, self.sources, self.docker, self.docker_socket = set(uids), sources, docker, docker_socket
        self.stage_dir, self.binding = stage_dir, binding
        self.network_range = api.network_range(network_range)
        self.stack_file, self.kept = stack_file, kept
        self.lock = threading.Lock()

    def stack(self, uid):
        return stack.Stack(uid, file=self.stack_file, docker=self.docker)

    def follow_stack(self):
        """As long as this runs, and so as long as the sandbox service does, which is connected to it: the web server brought up once the address it is published at is there."""
        failing = {uid: Repeated(log, "bringing up the web server, whose address was not there,") for uid in self.uids}
        while True:
            time.sleep(self.TRIES)
            for uid, trying in failing.items():
                try:
                    self.stack(uid).follow()
                    trying.succeeded()
                except (Refused, DockerFailed, ValueError, OSError) as e:
                    trying.failed(str(e), "it is tried again")

    def prepare(self):
        """The stage directory: root's alone, and emptied of what a broker before this one left."""
        os.makedirs(self.stage_dir, mode=0o700, exist_ok=True)
        st = os.lstat(self.stage_dir)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            sys.exit(f"broker: {self.stage_dir} is not a directory of this user's")
        os.chmod(self.stage_dir, 0o700)
        for name in os.listdir(self.stage_dir):
            release(os.path.join(self.stage_dir, name))

    def release_for(self, cid):
        """The staged mounts of container `cid`."""
        if not self.binding:
            return
        with self.lock:
            for name in os.listdir(self.stage_dir):
                try:
                    with open(os.path.join(self.stage_dir, name, "container")) as f:
                        mine = f.read() == cid
                except OSError:
                    continue
                if mine:
                    os.unlink(os.path.join(self.stage_dir, name, "container"))
                    release(os.path.join(self.stage_dir, name))

    def handle(self, conn, of_the_stack=False):
        with conn:
            try:
                uid = peer_uid(conn)
            except OSError:
                return
            if uid not in self.uids:
                return
            try:
                Connection(self, conn, uid, of_the_stack).serve()
                conn.shutdown(socket.SHUT_RDWR)  # ends the listening thread's read, and the client's
            except OSError:
                pass

    def serve(self, listener, of_the_stack=False):
        while True:
            conn, _ = listener.accept()
            threading.Thread(target=self.handle, args=(conn, of_the_stack), daemon=True).start()


def handed():
    """systemd's sockets (LISTEN_FDS), by the names of their files."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()):
        return {}
    found = [socket.socket(fileno=fd) for fd in range(3, 3 + int(os.environ.get("LISTEN_FDS") or 0))]
    return {os.path.basename(s.getsockname()): s for s in found}


def listener(path, uid):
    """A socket at `path` only `uid` may open."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        sock.bind(path)
    finally:
        os.umask(old)
    if os.getuid() == 0:
        os.chown(path, uid, -1)
    sock.listen(64)
    return sock


def main(argv=None):
    p = argparse.ArgumentParser(description="claude-sandbox's Docker broker (runs as root).")
    p.add_argument("--user", required=True, help="the user it runs docker for")
    p.add_argument("--socket", default=SOCKET)
    p.add_argument("--stack-socket", help="where it answers the stack's operations, and no other; with another --socket than the machine's: nowhere, unless it is named")
    p.add_argument("--docker", default="docker")
    p.add_argument("--docker-socket", default=api.DOCKER_SOCKET, help="Docker's API, where sandbox.create goes")
    p.add_argument("--stage-dir", default=STAGE)
    p.add_argument("--allow-root", action="append", default=[], help="another directory mounts may come from")
    p.add_argument("--network-range", default=api.RANGE, help="the IPv4 range the containers' networks get their addresses from")
    p.add_argument("--no-bind", action="store_true", help=argparse.SUPPRESS)  # the tests, not root
    opts = p.parse_args(argv)
    user = pwd.getpwnam(opts.user)
    try:
        broker = Broker({user.pw_uid}, Sources(opts.allow_root, api.HOME, MOUNTED), docker=opts.docker, stage_dir=opts.stage_dir,
                        binding=not opts.no_bind, docker_socket=opts.docker_socket, network_range=opts.network_range)
    except ValueError as e:
        p.error(f"--network-range: {e}")
    broker.prepare()
    # At once, whatever its threads are doing: what it leaves (staged mounts) the next one's prepare()
    # clears, and the docker clients it started hold the sessions' stdio (KillMode=process) and stay.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    its = handed()

    def on(path):
        return its.get(os.path.basename(path)) or listener(path, user.pw_uid)
    if stacks := opts.stack_socket or (STACK_SOCKET if opts.socket == SOCKET else None):
        threading.Thread(target=broker.serve, args=(on(stacks), True), daemon=True).start()
        threading.Thread(target=broker.follow_stack, daemon=True).start()
    broker.serve(on(opts.socket))


if __name__ == "__main__":
    main()
