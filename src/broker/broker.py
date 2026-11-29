#!/usr/bin/env python3
"""The Docker broker (#154): the host's Docker, for a user who is not in the `docker` group.

The `docker` group is root on the host (`docker run --privileged -v /:/host …`), so the user who
runs claude-sandbox is not in it. This service runs as root instead, on a unix socket only that
user may open (install-host.sh's systemd units, socket-activated), and runs `docker` for them with
what claude-sandbox needs and nothing more: every argument is checked against a closed list, and
the containers it makes are always unprivileged.

    broker.py --user NAME [--socket PATH] [--docker PATH] [--stage-dir DIR] [--allow-root DIR]...
              [--allow-mount-ro PATH]...

The client is src/contract/host/bin/docker: it hands over its argv, its environment and its
stdin, stdout and stderr (SCM_RIGHTS, so a terminal stays a terminal), forwards the signals it
gets, and exits with the status this sends back. What it may ask for:

  run         as `docker create` + `docker start`, labelled with the caller's uid (OWNER). Never
              --privileged, a host namespace, a seccomp/AppArmor profile, --mount or a named
              volume; capabilities, devices and runtimes from a closed list (netbird's tun,
              permissions' kvm and Sysbox). Bind mounts see SOURCES below.
  exec, rm, stop, inspect, port, logs
              on the caller's own containers alone (OWNER), never another's.
  ps          the caller's own containers alone.
  build       from a context on stdin (the client tars a directory as the caller), tagged
              claude-agent[:…] or claude-sandbox-…[:…] only: no --allow (BuildKit's insecure
              entitlements), --network, --secret, -f or a context path.
  images, image ls/inspect/prune, info, version
              read-only, or dangling images only.

SOURCES: a bind mount's source is an absolute, normalized path under one of the allowed roots (the
caller's home, /tmp, /var/tmp, /run/user/<uid>, and --allow-root), owned by the caller, and no
symlink on the way: it is opened component by component with O_NOFOLLOW, and that open file is
bind-mounted (as root, from /proc/self/fd) onto a path in the root-only --stage-dir, which is what
docker is handed. So what docker mounts is the very file that was checked, whatever the caller
renames or swaps in meanwhile. The staged mount goes once the container has started (its own
mount namespace keeps its copy). --allow-mount-ro PATH (root-owned, the host's CA certificates)
is mounted read-only, whoever owns it.

It needs only Python's standard library and runs as `python3 -I`: install-host.sh copies it to a
root-owned directory, so nothing the user may write is ever run as root.
"""
from __future__ import annotations

import argparse
import array
import ctypes
import errno
import json
import os
import posixpath
import pwd
import re
import secrets
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time

OWNER = "claude-sandbox.owner"  # the label on every container the broker made: whose it is
SOCKET = "/run/claude-sandbox/broker.sock"
STAGE = "/run/claude-sandbox-broker"
MAX_REQUEST = 16 << 20
SIGNALS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGWINCH,
           signal.SIGUSR1, signal.SIGUSR2}
REFUSED = 125  # what docker itself exits with when it cannot run a container


class Refused(Exception):
    """An argument the broker does not run: said on the caller's stderr, exit status 125."""


# --- what an argument may be ----------------------------------------------------------------

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
IMAGE = re.compile(r"[a-z0-9][a-z0-9._/:@-]{0,254}\Z")
USER = re.compile(r"[A-Za-z0-9_.-]+(:[A-Za-z0-9_.-]+)?\Z")
BUILD_TAG = re.compile(r"(claude-agent|claude-sandbox-[a-z0-9._-]+)(:[A-Za-z0-9_.-]{1,128})?\Z")
LABEL_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,127}\Z")
IP = r"(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}|\[[0-9A-Fa-f:]+\])"
PUBLISH = re.compile(rf"(?:(?P<ip>{IP}):)?(?:(?P<host>[0-9]*):)?(?P<port>[0-9]{{1,5}})(?:/(?:tcp|udp))?\Z")
ADD_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*:(?:host-gateway|[0-9.]+|[0-9A-Fa-f:]+)\Z")
PORT_SPEC = re.compile(r"[0-9]{1,5}(?:/(?:tcp|udp))?\Z")
DIGITS = re.compile(r"[0-9]{1,6}\Z")
CAPS_ADD = {"NET_ADMIN"}  # netbird's WireGuard, in the container's own network namespace
DEVICES = {"/dev/net/tun", "/dev/kvm"}  # netbird's; permissions' kvm option
RUNTIMES = {"runc", "sysbox-runc"}  # permissions' docker option runs the sandbox under Sysbox
NO_NEW_PRIVILEGES = {"no-new-privileges", "no-new-privileges:true", "no-new-privileges=true"}


def _choice(allowed, what):
    def check(value, _ctx):
        if value not in allowed:
            raise Refused(f"{what} {value!r} (allowed: {', '.join(sorted(allowed))})")
        return value
    return check


def _match(pattern, what):
    def check(value, _ctx):
        if not pattern.match(value):
            raise Refused(f"{what} {value!r}")
        return value
    return check


def _text(value, _ctx):
    if "\0" in value or value.startswith("-"):
        raise Refused(f"argument {value!r}")
    return value


def _assignment(what):
    """NAME=VALUE; a bare NAME is the caller's own value of it, as docker reads its environment."""
    def check(value, ctx):
        name, eq, _ = value.partition("=")
        if not ENV_NAME.match(name):
            raise Refused(f"{what} {value!r}")
        if not eq:
            if name not in ctx.env:
                return None  # docker leaves an unset one out
            value = f"{name}={ctx.env[name]}"
        return value
    return check


def _label(value, _ctx):
    key, eq, _ = value.partition("=")
    if not eq or not LABEL_KEY.match(key) or key.startswith(OWNER):
        raise Refused(f"label {value!r}")
    return value


def _publish(value, _ctx):
    m = PUBLISH.match(value)
    if not m or not 0 < int(m["port"]) < 65536 or (m["host"] and not 1024 <= int(m["host"]) < 65536):
        raise Refused(f"published port {value!r} (a host port must be 1024 or above)")
    return value


def _cap_add(value, _ctx):
    cap = value.upper().removeprefix("CAP_")
    if cap not in CAPS_ADD:
        raise Refused(f"capability {value!r} (allowed: {', '.join(sorted(CAPS_ADD))})")
    return cap


def _cap_drop(value, _ctx):
    if not re.match(r"[A-Za-z_]{1,32}\Z", value):
        raise Refused(f"capability {value!r}")
    return value


def _volume(value, ctx):
    source, sep, rest = value.partition(":")
    target, _, mode = rest.partition(":")
    if not sep or not target.startswith("/") or mode not in ("", "ro", "rw") or "\0" in value:
        raise Refused(f"volume {value!r}: only SOURCE:TARGET[:ro|rw], SOURCE an absolute path")
    staged, read_only = ctx.mount(source)
    return f"{staged}:{target}:{'ro' if read_only or mode == 'ro' else 'rw'}"


# An option: (its canonical name, None for a switch or what checks its value). Every alias maps to it.
def _options(*specs):
    table = {}
    for names, check in specs:
        for name in names.split():
            table[name] = (names.split()[-1], check)
    return table


RUN = _options(
    ("-i --interactive", None), ("-t --tty", None), ("-d --detach", None), ("--rm", None), ("--init", None),
    ("-e --env", _assignment("environment variable")), ("-v --volume", _volume), ("--name", _match(NAME, "name")),
    ("-p --publish", _publish), ("--add-host", _match(ADD_HOST, "host entry")),
    ("-u --user", _match(USER, "user")), ("-w --workdir", _text), ("--entrypoint", _text),
    ("--net --network", _choice({"none", "bridge", "default"}, "network")),
    ("--pull", _choice({"never", "missing", "always"}, "pull policy")),
    ("--runtime", _choice(RUNTIMES, "runtime")), ("--cap-add", _cap_add), ("--cap-drop", _cap_drop),
    ("--device", _choice(DEVICES, "device")),
    ("--security-opt", _choice(NO_NEW_PRIVILEGES, "security option")),
)
EXEC = _options(("-i --interactive", None), ("-t --tty", None), ("-d --detach", None),
                ("-u --user", _match(USER, "user")), ("-w --workdir", _text),
                ("-e --env", _assignment("environment variable")))
BUILD = _options(("-q --quiet", None), ("--no-cache", None), ("--pull", None),
                 ("-t --tag", _match(BUILD_TAG, "image tag (claude-agent[:…] or claude-sandbox-…[:…])")),
                 ("--label", _label), ("--build-arg", _assignment("build arg")))
FORMAT = ("-f --format", _text)
RM = _options(("-f --force", None), ("-v --volumes", None))
STOP = _options(("-t --time", _match(DIGITS, "timeout")))
INSPECT = _options(FORMAT, ("-s --size", None), ("--type", _choice({"container"}, "type")))
LOGS = _options(("-f --follow", None), ("-t --timestamps", None), ("--tail", _text), ("--since", _text),
                ("--until", _text))
PS = _options(("-a --all", None), ("-q --quiet", None), ("--no-trunc", None), ("-s --size", None),
              ("--format", _text), ("-f --filter", _text), ("-n --last", _match(DIGITS, "count")))
IMAGES = _options(("-a --all", None), ("-q --quiet", None), ("--no-trunc", None), ("--digests", None),
                  ("--format", _text), ("-f --filter", _text))
IMAGE_INSPECT = _options(FORMAT)
PRUNE = _options(("-f --force", None))
FORMAT_ONLY = _options(FORMAT)


def parse(args, table, ctx):
    """The options before the first operand, checked, and the operands. A switch may be grouped
    (-it); a value follows its option (--name x, --name=x, -ex)."""
    out, i = [], 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            i += 1
            break
        if not arg.startswith("-") or arg == "-":
            break
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name not in table:
                raise Refused(f"option {name}")
            canon, check = table[name]
            if check is None:
                if eq:
                    raise Refused(f"option {arg}")
                out.append((canon, None))
            else:
                if not eq:
                    i += 1
                    if i >= len(args):
                        raise Refused(f"option {name} needs a value")
                    value = args[i]
                out.append((canon, check(value, ctx)))
        else:
            for j, letter in enumerate(arg[1:], 1):
                name = "-" + letter
                if name not in table:
                    raise Refused(f"option {name}")
                canon, check = table[name]
                if check is None:
                    out.append((canon, None))
                    continue
                value = arg[j + 1:]
                if not value:
                    i += 1
                    if i >= len(args):
                        raise Refused(f"option {name} needs a value")
                    value = args[i]
                out.append((canon, check(value, ctx)))
                break
        i += 1
    return out, args[i:]


def flags(options, drop=()):
    """Parsed options back as docker's arguments, those whose value came out None (an unset
    environment variable) left out."""
    argv = []
    for canon, value in options:
        if canon in drop:
            continue
        if value is None:
            if canon in ("--env", "--build-arg"):
                continue
            argv.append(canon)
        else:
            argv.append(f"{canon}={value}")
    return argv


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
    """One request's staged mounts, under the root-only stage directory: what docker is handed in
    place of the caller's paths. `binding` False (the tests) hands docker the checked path itself."""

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


# --- a request ----------------------------------------------------------------------------------

class Request:
    """One client's docker command: checked, then run with its stdio, its signals relayed."""

    def __init__(self, broker, conn, uid, argv, env, fds):
        self.broker, self.conn, self.uid = broker, conn, uid
        self.argv, self.env = argv, env
        self.stdin, self.stdout, self.stderr = fds
        self.stage = Stage(broker.stage_dir, broker.binding)
        self.proc = None
        self.lock = threading.Lock()
        self.gone = False

    # what the checks call back
    def mount(self, source):
        fd, read_only = self.broker.sources.open(source, self.uid)
        try:
            return self.stage.add(fd, source), read_only
        finally:
            os.close(fd)

    def owned(self, names):
        """The ids of the caller's own containers by these names or ids, or Refused: as docker
        says of a container that is not there, since to this caller it is not."""
        listed = self.capture(["ps", "-a", "--no-trunc", "--filter", f"label={OWNER}={self.uid}",
                               "--format", "{{.ID}} {{.Names}}"]).split("\n")
        mine = {}
        for line in filter(None, listed):
            cid, _, listed_names = line.partition(" ")
            for name in listed_names.split(","):
                mine[name] = cid
            mine[cid] = cid
        found = []
        for name in names:
            cid = mine.get(name) or next((c for c in set(mine.values())
                                          if len(name) >= 4 and c.startswith(name)), None)
            if cid is None:
                raise NoSuchContainer(name)
            found.append(cid)
        return found

    # running docker
    def docker_env(self):
        return {"PATH": os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"), "HOME": os.environ.get("HOME", "/root"),
                "LANG": "C.UTF-8", "DOCKER_CLI_HINTS": "false", "BUILDX_BUILDER": "default"}

    def capture(self, args):
        done = subprocess.run([self.broker.docker, *args], env=self.docker_env(), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False)
        if done.returncode:
            raise Refused(f"docker {args[0]}: {done.stderr.strip() or 'failed'}")
        return done.stdout

    def call(self, args, stdin=None, stdout=None, started=None):
        """docker with the caller's stdio (or what is given), the signals it gets relayed;
        `started(proc)` once it runs."""
        with self.lock:
            if self.gone:
                return 130
            self.proc = proc = subprocess.Popen([self.broker.docker, *args], env=self.docker_env(),
                                                stdin=self.stdin if stdin is None else stdin,
                                                stdout=self.stdout if stdout is None else stdout, stderr=self.stderr)
        if started:
            started(proc)
        code = proc.wait()
        return code if code >= 0 else 128 - code

    def say(self, text):
        try:
            os.write(self.stderr, text.encode())
        except OSError:
            pass

    def relay(self):
        """The client's lines: `signal N`, for the docker that runs; its end (it died) stops that."""
        buf = b""
        while True:
            try:
                data = self.conn.recv(4096)
            except OSError:
                data = b""
            if not data:
                with self.lock:
                    self.gone = True
                    if self.proc and self.proc.poll() is None:
                        self.proc.terminate()
                return
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                word, _, number = line.decode(errors="replace").partition(" ")
                if word == "signal" and number.isdigit() and int(number) in SIGNALS:
                    with self.lock:
                        if self.proc and self.proc.poll() is None:
                            self.proc.send_signal(int(number))

    def run(self):
        threading.Thread(target=self.relay, daemon=True).start()
        try:
            return self.dispatch()
        except NoSuchContainer as e:
            self.say(f"Error response from daemon: No such container: {e}\n")
            return 1
        except Refused as e:
            self.say(f"claude-sandbox broker: refused: {e}\n")
            return REFUSED
        finally:
            self.stage.release()

    def dispatch(self):
        if not self.argv:
            raise Refused("no docker command")
        verb, args = self.argv[0], self.argv[1:]
        if verb == "container" and args and args[0] in ("run", "exec", "rm", "stop", "inspect", "port", "logs", "ls"):
            verb, args = ("ps" if args[0] == "ls" else args[0]), args[1:]
        if verb == "image" and args:
            sub, args = args[0], args[1:]
            verb = {"ls": "images", "list": "images", "inspect": "image-inspect", "prune": "image-prune",
                    "build": "build"}.get(sub)
            if verb is None:
                raise Refused(f"docker image {sub}")
        handler = getattr(self, "do_" + verb.replace("-", "_"), None) if re.match(r"[a-z]+(-[a-z]+)?\Z", verb) else None
        if handler is None:
            raise Refused(f"docker {self.argv[0]}")
        return handler(args)

    def do_run(self, args):
        options, rest = parse(args, RUN, self)
        if not rest:
            raise Refused("docker run needs an image")
        image, command = rest[0], rest[1:]
        if not IMAGE.match(image):
            raise Refused(f"image {image!r}")
        given = {canon for canon, _ in options}
        cid = self.created(["create", *flags(options, drop={"--detach"}), "--label", f"{OWNER}={self.uid}",
                            image, *command])
        if cid is None:
            return REFUSED
        if "--detach" in given:
            code = self.call(["start", cid], stdout=subprocess.DEVNULL)
            self.stage.release()
            if code == 0:
                os.write(self.stdout, f"{cid}\n".encode())
            return code
        return self.call(["start", "--attach", *(["--interactive"] if "--interactive" in given else []), cid],
                         started=lambda proc: threading.Thread(target=self.unstage_once_started, args=(cid, proc),
                                                               daemon=True).start())

    def created(self, argv):
        r, w = os.pipe()
        try:
            code = self.call(argv, stdin=subprocess.DEVNULL, stdout=w)
        finally:
            os.close(w)
            with os.fdopen(r) as out:
                cid = out.read().strip()
        if code or not re.match(r"[0-9a-f]{12,64}\Z", cid):
            return None
        return cid

    def unstage_once_started(self, cid, proc):
        """The staged mounts go once the container runs (or `docker start` gave up): its mount
        namespace keeps a copy of its own."""
        for _ in range(3000):
            done = subprocess.run([self.broker.docker, "inspect", "--format", "{{.State.StartedAt}}", cid],
                                  env=self.docker_env(), capture_output=True, text=True, check=False)
            if done.returncode or not done.stdout.startswith("0001-") or proc.poll() is not None:
                break
            time.sleep(0.1)
        self.stage.release()

    def do_exec(self, args):
        options, rest = parse(args, EXEC, self)
        if len(rest) < 2:
            raise Refused("docker exec needs a container and a command")
        return self.call(["exec", *flags(options), *self.owned(rest[:1]), *rest[1:]])

    def _operands(self, verb, table, args, least=1, most=None):
        options, rest = parse(args, table, self)
        if len(rest) < least or (most is not None and len(rest) > most):
            raise Refused(f"docker {verb}: wrong number of operands")
        return options, rest

    def do_rm(self, args):
        options, rest = self._operands("rm", RM, args)
        code, ids = 0, []
        for name in rest:
            try:
                ids += self.owned([name])
            except NoSuchContainer:
                self.say(f"Error response from daemon: No such container: {name}\n")
                code = 1
        return (self.call(["rm", *flags(options), *ids]) if ids else 0) or code

    def do_stop(self, args):
        options, rest = self._operands("stop", STOP, args)
        return self.call(["stop", *flags(options), *self.owned(rest)])

    def do_inspect(self, args):
        options, rest = self._operands("inspect", INSPECT, args)
        return self.call(["inspect", "--type=container", *flags(options, drop={"--type"}), *self.owned(rest)])

    def do_port(self, args):
        _, rest = self._operands("port", {}, args, 1, 2)
        if len(rest) == 2 and not PORT_SPEC.match(rest[1]):
            raise Refused(f"port {rest[1]!r}")
        return self.call(["port", *self.owned(rest[:1]), *rest[1:]])

    def do_logs(self, args):
        options, rest = self._operands("logs", LOGS, args, 1, 1)
        return self.call(["logs", *flags(options), *self.owned(rest)])

    def do_ps(self, args):
        options, rest = self._operands("ps", PS, args, 0, 0)
        return self.call(["ps", *flags(options), f"--filter=label={OWNER}={self.uid}"])

    def do_build(self, args):
        options, rest = parse(args, BUILD, self)
        if rest != ["-"]:
            raise Refused("docker build takes its context on stdin (-) alone")
        return self.call(["build", *flags(options), "-"])

    def do_images(self, args):
        options, rest = self._operands("images", IMAGES, args, 0, 1)
        if rest and not IMAGE.match(rest[0]):
            raise Refused(f"image {rest[0]!r}")
        return self.call(["images", *flags(options), *rest])

    def do_image_inspect(self, args):
        options, rest = self._operands("image inspect", IMAGE_INSPECT, args)
        for image in rest:
            if not IMAGE.match(image):
                raise Refused(f"image {image!r}")
        return self.call(["image", "inspect", *flags(options), *rest])

    def do_image_prune(self, args):
        options, _ = self._operands("image prune", PRUNE, args, 0, 0)
        return self.call(["image", "prune", *flags(options)])

    def do_info(self, args):
        options, _ = self._operands("info", FORMAT_ONLY, args, 0, 0)
        return self.call(["info", *flags(options)])

    def do_version(self, args):
        options, _ = self._operands("version", FORMAT_ONLY, args, 0, 0)
        return self.call(["version", *flags(options)])


class NoSuchContainer(Exception):
    pass


# --- the wire -------------------------------------------------------------------------------------
# Client → broker: a 4-byte big-endian length and that much JSON ({argv, env}), its first bytes
# carrying stdin, stdout and stderr (SCM_RIGHTS); then lines `signal N`. Broker → client: `exit N`.

def receive(conn):
    fds = array.array("i")
    data, ancillary, _, _ = conn.recvmsg(4, socket.CMSG_SPACE(3 * fds.itemsize))
    for level, kind, payload in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            fds.frombytes(payload[:len(payload) - len(payload) % fds.itemsize])
    fds = list(fds)
    try:
        while len(data) < 4:
            more = conn.recv(4 - len(data))
            if not more:
                raise ValueError("short request")
            data += more
        (size,) = struct.unpack(">I", data)
        if size > MAX_REQUEST or len(fds) != 3:
            raise ValueError("bad request")
        body = b""
        while len(body) < size:
            more = conn.recv(min(65536, size - len(body)))
            if not more:
                raise ValueError("short request")
            body += more
        request = json.loads(body)
        argv, env = request["argv"], request.get("env") or {}
        if not (isinstance(argv, list) and all(isinstance(a, str) for a in argv) and isinstance(env, dict)
                and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
            raise ValueError("bad request")
    except BaseException:
        for fd in fds:
            os.close(fd)
        raise
    return argv, env, fds


def peer_uid(conn):
    _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return uid


class Broker:
    def __init__(self, uids, sources, docker="docker", stage_dir=STAGE, binding=True):
        self.uids, self.sources, self.docker = set(uids), sources, docker
        self.stage_dir, self.binding = stage_dir, binding

    def prepare(self):
        """The stage directory: root's alone, and emptied of what a broker before this one left."""
        os.makedirs(self.stage_dir, mode=0o700, exist_ok=True)
        st = os.lstat(self.stage_dir)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            sys.exit(f"broker: {self.stage_dir} is not a directory of this user's")
        os.chmod(self.stage_dir, 0o700)
        for name in os.listdir(self.stage_dir):
            release(os.path.join(self.stage_dir, name))

    def handle(self, conn):
        with conn:
            try:
                uid = peer_uid(conn)
                if uid not in self.uids:
                    return
                argv, env, fds = receive(conn)
            except (OSError, ValueError, KeyError, TypeError):
                return
            try:
                code = Request(self, conn, uid, argv, env, fds).run()
                try:
                    conn.sendall(f"exit {code}\n".encode())
                    # The relay thread blocks in recv(): shutdown, not close alone, ends it and the client's wait.
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            finally:
                for fd in fds:
                    os.close(fd)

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
    p.add_argument("--stage-dir", default=STAGE)
    p.add_argument("--allow-root", action="append", default=[], help="another directory mounts may come from")
    p.add_argument("--allow-mount-ro", action="append", default=["/usr/local/share/ca-certificates"],
                   help="a path mounted read-only whoever owns it")
    p.add_argument("--no-bind", action="store_true", help=argparse.SUPPRESS)  # the tests, not root
    opts = p.parse_args(argv)
    user = pwd.getpwnam(opts.user)
    roots = [user.pw_dir, "/tmp", "/var/tmp", f"/run/user/{user.pw_uid}", *opts.allow_root]
    broker = Broker({user.pw_uid}, Sources([r for r in roots if os.path.isdir(r)], opts.allow_mount_ro),
                    docker=opts.docker, stage_dir=opts.stage_dir, binding=not opts.no_bind)
    broker.prepare()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    broker.serve(listener(opts.socket, user.pw_uid))


if __name__ == "__main__":
    main()
