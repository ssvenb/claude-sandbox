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
(an exec, an attached start, a build's context) as frames on the connection, through a pty of
its own when the caller asked for a terminal.

    broker.py --user NAME [--socket PATH] [--docker PATH] [--docker-socket PATH] [--stage-dir DIR] [--allow-root DIR]...
              [--allow-mount-ro PATH]... [--network-range CIDR]

Beyond what sandbox_api checks of a request's fields, the broker holds:

  - Containers are the caller's own: every one it creates is labelled with their uid (OWNER), and
    an op naming another (by name or id) finds no such container.
  - Networks are the caller's own too (SEC-106), and made of nothing of theirs but a name, labels and the kind
    (SEC-105): an address block of its own from --network-range, no IPv6, and closed to all but its members unless it
    is to be open; read back before the broker answers, and removed where it is not so. No container is made
    on Docker's shared bridge.
  - Images: a claude-agent[:…] or claude-sandbox-…[:…] tag, or the id of an image tagged so or one
    of the caller's containers runs. Never pulled.
  - Mounts (SOURCES): an absolute, normalized path under one of the allowed roots (the caller's
    home, /tmp, /var/tmp, /run/user/<uid>, and --allow-root), owned by the caller, no symlink on
    the way: opened component by component with O_NOFOLLOW, and that open file bind-mounted (as
    root, from /proc/self/fd) onto a path in the root-only --stage-dir, which is what docker is
    handed. What docker mounts is the very file that was checked, whatever the caller renames or
    swaps in meanwhile. The staged mount goes once its container has started (its own mount
    namespace keeps a copy), or is gone. --allow-mount-ro PATH (root-owned: the host's CA
    certificates) is mounted read-only, whoever owns it.

It needs only Python's standard library and runs as `python3 -I`: install-host.sh copies it and
sandbox_api.py to a root-owned directory, so nothing the user may write is ever run as root.
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import fcntl
import json
import os
import posixpath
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # sandbox_api, root's copy beside it
import sandbox_api as api  # noqa: E402
from sandbox_api import UNSTARTED, NoSuchContainer, Refused, DockerFailed  # noqa: E402

SOCKET = "/run/claude-sandbox/broker.sock"
STAGE = "/run/claude-sandbox-broker"
MAX_LINE = 16 << 20
SIGNALS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2}


# --- mount sources ----------------------------------------------------------------------------

def normalized(path):
    if not path.startswith("/") or "\0" in path:
        raise Refused(f"mount source {path!r}: not an absolute path")
    norm = posixpath.normpath(path)
    if norm.startswith("//") or norm not in (path, path.rstrip("/")):
        raise Refused(f"mount source {path!r}: not a normalized path")
    return norm


def open_nofollow(path):
    """`path` opened O_PATH, component by component, refusing a symlink anywhere on the way. The
    caller's renames after this do not matter: the descriptor is the file that was found."""
    fd = os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    parts = [p for p in path.split("/") if p]
    try:
        for n, part in enumerate(parts):
            last = n == len(parts) - 1
            try:
                nfd = os.open(part, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC | (0 if last else os.O_DIRECTORY),
                              dir_fd=fd)
            except OSError as e:
                raise Refused(f"mount source {path!r}: {os.strerror(e.errno)}"
                              + (" (a symlink on the way)" if e.errno in (errno.ELOOP, errno.ENOTDIR) else "")) from None
            os.close(fd)
            fd = nfd
        if stat.S_ISLNK(os.fstat(fd).st_mode):
            raise Refused(f"mount source {path!r}: a symlink")
    except BaseException:
        os.close(fd)
        raise
    return fd


def within(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


class Sources:
    """Where a caller may mount from: `roots` as spelled → as they really are (resolved once, by
    root), and `read_only`, exact root-owned paths mounted read-only."""

    def __init__(self, roots, read_only=()):
        self.roots = {r: os.path.realpath(r) for r in roots}
        self.read_only = {posixpath.normpath(p): os.path.realpath(p) for p in read_only}

    def open(self, path, uid):
        """(descriptor, read-only?) of an allowed source, or Refused."""
        norm = normalized(path)
        if norm in self.read_only:
            return open_nofollow(self.read_only[norm]), True
        for spelled, real in self.roots.items():
            if within(norm, spelled):
                fd = open_nofollow(real + norm[len(spelled.rstrip("/")):])
                st = os.fstat(fd)
                kind = stat.S_IFMT(st.st_mode)
                if st.st_uid != uid or kind not in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFSOCK):
                    os.close(fd)
                    raise Refused(f"mount source {path!r}: " + ("not yours" if st.st_uid != uid
                                                                  else "not a directory, file or socket"))
                return fd, False
        raise Refused(f"mount source {path!r}: outside the directories the broker mounts from "
                      f"({', '.join(sorted(self.roots))})")


libc = None


def bind(fd, target):
    """The open file `fd` bind-mounted onto `target`: through /proc/self/fd, which the kernel
    follows to that very file, never to a path."""
    global libc
    libc = libc or ctypes.CDLL(None, use_errno=True)
    if libc.mount(f"/proc/self/fd/{fd}".encode(), target.encode(), None, 4096, None) != 0:  # MS_BIND
        raise Refused(f"cannot stage a mount: {os.strerror(ctypes.get_errno())}")


def unbind(target):
    global libc
    libc = libc or ctypes.CDLL(None, use_errno=True)
    libc.umount2(target.encode(), 2)  # MNT_DETACH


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

    def __init__(self, broker, conn, uid):
        self.broker, self.conn, self.owner = broker, conn, uid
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
        line = self.reader.readline(MAX_LINE + 1)
        if len(line) > MAX_LINE:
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

    def stream(self, argv, tty, interactive, started=None):
        if tty:
            master, slave = os.openpty()
            self.tty = master
            stdio = {"stdin": slave, "stdout": slave, "stderr": slave}
        else:
            stdio = {"stdin": subprocess.PIPE if interactive else subprocess.DEVNULL,
                     "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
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
            pumps += [threading.Thread(target=self.pump, args=(proc.stdout.fileno(), "out"), daemon=True),
                      threading.Thread(target=self.pump, args=(proc.stderr.fileno(), "err"), daemon=True)]
        for p in pumps:
            p.start()
        if started:
            threading.Thread(target=self.started, args=(started, proc), daemon=True).start()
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
    def allow_image(self, image):
        if api.IMAGE_TAG.match(image):
            return
        try:
            found = json.loads(self.run([*api.INSPECT_IMAGES, image]))[0]
        except DockerFailed:
            raise Refused(f"image {image!r}: no such image") from None
        if any(api.IMAGE_TAG.match(t) for t in found.get("RepoTags") or []):
            return
        if found["Id"] in {c["Image"] for c in self.inspected(self.run(api.list_argv(self.owner, {})).split())}:
            return
        raise Refused(f"image {image!r}: neither claude-sandbox's nor one of your containers'")

    def stage(self, mounts):
        self.stage_ = Stage(self.broker.stage_dir, self.broker.binding)
        out = []
        for m in mounts:
            fd, read_only = self.broker.sources.open(m["source"], self.owner)
            try:
                out.append(self.stage_.add(fd, m["source"]))
            finally:
                os.close(fd)
            if read_only:
                m["readonly"] = True
        return out

    def unstage(self):
        if self.stage_:
            self.stage_.release()

    def created(self, cid):
        if self.stage_ and self.stage_.dir:
            with open(os.path.join(self.stage_.dir, "container"), "x") as f:
                f.write(cid)

    def started(self, cid, proc=None):
        """Its staged mounts go once it runs (or `docker start` gave up, or it is gone)."""
        for _ in range(3000):
            done = subprocess.run([self.broker.docker, "inspect", "--format", "{{.State.StartedAt}}", cid],
                                  env=self.env(), capture_output=True, text=True, check=False)
            if done.returncode or done.stdout.strip() != UNSTARTED or proc is None or proc.poll() is not None:
                break
            time.sleep(0.1)
        self.broker.release_for(cid)

    def removed(self, cid):
        self.broker.release_for(cid)

    # the request
    def serve(self):
        try:
            op, args = api.parse_request(self.line())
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
    def __init__(self, uids, sources, docker="docker", stage_dir=STAGE, binding=True, docker_socket=api.DOCKER_SOCKET,
                 network_range=api.RANGE):
        self.uids, self.sources, self.docker, self.docker_socket = set(uids), sources, docker, docker_socket
        self.stage_dir, self.binding = stage_dir, binding
        self.network_range = api.network_range(network_range)
        self.lock = threading.Lock()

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

    def handle(self, conn):
        with conn:
            try:
                uid = peer_uid(conn)
            except OSError:
                return
            if uid not in self.uids:
                return
            try:
                Connection(self, conn, uid).serve()
                conn.shutdown(socket.SHUT_RDWR)  # ends the listening thread's read, and the client's
            except OSError:
                pass

    def serve(self, listener):
        while True:
            conn, _ = listener.accept()
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()


def listener(path, uid):
    """systemd's socket (LISTEN_FDS), or one of its own at `path` only `uid` may open."""
    if os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1":
        return socket.socket(fileno=3)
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
    p.add_argument("--docker", default="docker")
    p.add_argument("--docker-socket", default=api.DOCKER_SOCKET, help="Docker's API, where sandbox.create goes")
    p.add_argument("--stage-dir", default=STAGE)
    p.add_argument("--allow-root", action="append", default=[], help="another directory mounts may come from")
    p.add_argument("--allow-mount-ro", action="append", default=["/usr/local/share/ca-certificates"],
                   help="a path mounted read-only whoever owns it")
    p.add_argument("--network-range", default=api.RANGE, help="the IPv4 range the containers' networks get their addresses from")
    p.add_argument("--no-bind", action="store_true", help=argparse.SUPPRESS)  # the tests, not root
    opts = p.parse_args(argv)
    user = pwd.getpwnam(opts.user)
    roots = [user.pw_dir, "/tmp", "/var/tmp", f"/run/user/{user.pw_uid}", *opts.allow_root]
    try:
        broker = Broker({user.pw_uid}, Sources([r for r in roots if os.path.isdir(r)], opts.allow_mount_ro),
                        docker=opts.docker, stage_dir=opts.stage_dir, binding=not opts.no_bind,
                        docker_socket=opts.docker_socket, network_range=opts.network_range)
    except ValueError as e:
        p.error(f"--network-range: {e}")
    broker.prepare()
    # At once, whatever its threads are doing: what it leaves (staged mounts) the next one's prepare()
    # clears, and the docker clients it started hold the sessions' stdio (KillMode=process) and stay.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    broker.serve(listener(opts.socket, user.pw_uid))


if __name__ == "__main__":
    main()
