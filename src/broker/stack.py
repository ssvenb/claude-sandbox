#!/usr/bin/env python3
"""Root's part of the services' stack (ARCHITECTURE.md › The stack): one Docker Compose project, `claude-sandbox`, from the
compose file that install-host.sh wrote for the one user the broker serves.

    stack.py up                                      every service's container is there and runs: root's unit, at boot (STK-03)
    stack.py render TEMPLATE UID GID HOME RANGE      that file, of compose.yml beside this one, on standard output (install-host.sh)

    Stack(uid).up() · .restart(service) · .status()  the same for the broker, whose caller `uid` is (STK-08)

This is root's code acting for somebody who is not (SEC-108): it goes by root's file alone, which it refuses where anybody but
root could have written it or put it there, takes nothing of its caller but the name of a service in it, and hands Docker Compose
no variable, file or directory of the user's. What the file has mounted is the user's, who could put a link in its place: it
is opened as the broker opens a mount's source (mounts.py), and what was opened is mounted under STAGE, the only places the file
names (SEC-109). They stay there: Docker finds them as it starts a container again that crashed.

Standard library only: root runs its own copy with `python3 -I`."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import socket
import stat
import subprocess
import sys
from types import MappingProxyType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # root's copies beside it
from mounts import Sources, bind, unbind  # noqa: E402
from sandbox_api import BLOCK, DockerFailed, Refused  # noqa: E402

FILE = "/etc/claude-sandbox/compose.yml"
STAGE = "/run/claude-sandbox-stack"
PROJECT = "claude-sandbox"
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
ENVIRONMENT = ".config/claude-sandbox/environment"  # the user's environment file, which says whether debug lines are wanted (SVC-07)
LOG = "CLAUDE_SANDBOX_LOG"
WAIT = 200  # seconds Docker Compose has, at most


# --- the file, as install-host.sh writes it ------------------------------------------------------------

def quoted(text):
    """`text` as it stands within the template's double quotes: YAML's escapes, and Compose's for a `$`."""
    return json.dumps(text)[1:-1].replace("$", "$$")


def render(template, uid, gid, home, within):
    """The compose file of `template` for the user of these IDs and home directory; the services' block of addresses is the last
    of the range `within`, whose first ones the broker gives the runs' networks."""
    if int(uid) == 0:
        raise Refused("the stack is an ordinary user's, not root's")
    if not home.startswith("/") or re.search(r"[\x00-\x1f\x7f]", home):
        raise Refused(f"the home directory {home!r} is no path the stack can mount from")
    last = ipaddress.ip_network(within).broadcast_address
    values = {"UID": str(int(uid)), "GID": str(int(gid)), "HOME": quoted(os.path.normpath(home)),
              "SUBNET": str(ipaddress.ip_network(f"{last}/{BLOCK}", strict=False))}
    lines = [line for line in template.splitlines(keepends=True) if not line.lstrip().startswith("#")]
    return "# install-host.sh's: written anew each time it runs.\n" + \
        re.sub(r"@(UID|GID|HOME|SUBNET)@", lambda m: values[m[1]], "".join(lines))


# --- the stack -------------------------------------------------------------------------------------------

class Stack:
    """The stack of the compose file `file`, for its user, who is to be `uid` where that is given. `owner`, `top` and `binding` are the
    tests': who root is, from which directory on the way to the file must be root's, and whether anything is mounted."""

    def __init__(self, uid=None, file=FILE, stage=STAGE, docker="docker", owner=0, top="/", binding=True):
        self.uid, self.file, self.stage_dir, self.docker = uid, file, stage, docker
        self.owner, self.top, self.binding = owner, top, binding

    # what it goes by
    def text(self):
        """The file's text; Refused where it, or a directory on the way to it, is not root's alone to write (SEC-108)."""
        def sound(fd, path, kind):
            st = os.fstat(fd)
            if not kind(st.st_mode):
                raise Refused(f"{path} is a link, or not what belongs there: run install-host.sh again")
            if st.st_uid != self.owner or st.st_mode & 0o022:
                raise Refused(f"{path} can be written by others than root (owner uid {st.st_uid}, mode {stat.S_IMODE(st.st_mode):04o}): "
                              "the stack goes by root's own file alone")
        path = self.top
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            sound(fd, path, stat.S_ISDIR)
            parts = os.path.relpath(self.file, self.top).split("/")
            for n, part in enumerate(parts, 1):
                path = os.path.join(path, part)
                try:
                    inner = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
                except FileNotFoundError:
                    raise Refused(f"there is no compose file {self.file}: install-host.sh writes it") from None
                except OSError as e:
                    raise Refused(f"{path} is a link, or cannot be read ({os.strerror(e.errno)}): run install-host.sh again") from None
                os.close(fd)
                fd = inner
                sound(fd, path, stat.S_ISREG if n == len(parts) else stat.S_ISDIR)
            with os.fdopen(os.dup(fd), encoding="utf-8") as f:
                return f.read()
        finally:
            os.close(fd)

    def read(self):
        """(its template's version, the file as Docker Compose reads it), of the caller's own stack alone."""
        found = VERSION.search(self.text())
        config = json.loads(self.compose("config", "--format", "json").replace("$$", "$"))  # which writes each `$` as a file has it
        users = {str(s.get("user", "")).partition(":")[0] for s in config["services"].values()}
        if len(users) != 1 or not re.fullmatch(r"[1-9][0-9]*", user := users.pop()):
            raise Refused(f"{self.file} is of no ordinary user: run install-host.sh again")
        if self.uid is not None and int(user) != self.uid:
            raise Refused(f"{self.file} is another user's stack")
        return int(found[1]) if found else None, config, int(user)

    # docker
    def env(self, said):
        """What Docker Compose is started with, `said` among it (mount): nothing of a caller's."""
        return {"PATH": os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"), "HOME": os.environ.get("HOME", "/root"),
                "LANG": "C.UTF-8", "DOCKER_CLI_HINTS": "false", **said}

    def run(self, argv, said=MappingProxyType({})):
        try:
            done = subprocess.run([self.docker, *argv], env=self.env(said), cwd="/", stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, errors="replace", timeout=WAIT, check=False)
        except subprocess.TimeoutExpired:
            raise DockerFailed(f"docker {argv[0]} took more than {WAIT} s") from None
        except OSError as e:
            raise DockerFailed(f"{self.docker} cannot be run: {e.strerror}") from None
        if done.returncode:
            raise DockerFailed("\n".join(done.stderr.strip().splitlines()[-5:]) or f"docker {argv[0]} failed")
        return done.stdout

    def compose(self, *argv, said=MappingProxyType({})):
        return self.run(["compose", "--project-name", PROJECT, "--project-directory", os.path.dirname(self.file), "--file", self.file, *argv], said)

    def containers(self):
        """{service: its container, as Docker gives it}."""
        ids = self.run(["ps", "--all", "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}",
                        "--filter", "label=com.docker.compose.oneoff=False"]).split()
        found = json.loads(self.run(["inspect", "--type", "container", *ids])) if ids else []
        return {c["Config"]["Labels"].get("com.docker.compose.service"): c for c in found}

    # the mounts (SEC-109)
    @contextlib.contextmanager
    def alone(self):
        """One at a time: the broker's callers and root's unit."""
        os.makedirs(self.stage_dir, mode=0o700, exist_ok=True)
        fd = os.open(self.stage_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            st = os.fstat(fd)
            if st.st_uid != self.owner or st.st_mode & 0o022:
                raise Refused(f"{self.stage_dir} is not root's own")
            os.fchmod(fd, 0o700)  # the user's key is among what is mounted there
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def mount(self, config, user, services):
        """What these services have mounted, opened, all of it, and then put under STAGE: a path that is not the user's, or
        leads elsewhere, stops it before anything is another. Answers what the file's labels say of it, as Compose's variables: the
        log level the user's environment file asks for, and of each service which key and which directory it has mounted. A container
        goes on with those it was started with, and Compose makes one anew whose labels are others, whichever attempt mounted them."""
        opened, are, said = {}, {}, {LOG: ""}
        try:
            for service in services:
                its = []
                home = config["services"][service]["environment"]["HOME"]
                sources = Sources([home])
                for m in config["services"][service].get("volumes") or []:
                    if m["type"] != "bind":
                        continue
                    name = os.path.relpath(m["source"], STAGE)
                    if not re.fullmatch(r"[a-z][a-z.-]*", name):
                        raise Refused(f"{self.file} mounts {m['source']}, which is not under {STAGE}: run install-host.sh again")
                    its.append(name)
                    if name in opened:
                        continue
                    opened[name], _ = sources.open(m["target"], user)  # each at its place on the host
                    st = os.fstat(opened[name])
                    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                        raise Refused(f"mount source {m['target']!r}: not a directory or file")
                    if m["target"] == os.path.join(home, ENVIRONMENT) and stat.S_ISREG(st.st_mode):
                        said[LOG] = asked(opened[name])  # all that counts of it: install.sh writes it anew each time
                    else:
                        are[name] = st.st_ino if stat.S_ISDIR(st.st_mode) else digest(opened[name])
                said[variable(service)] = hashlib.sha256(json.dumps([(n, are[n]) for n in its if n in are]).encode()).hexdigest()
            for name, fd in opened.items():
                self.put(name, fd)
        finally:
            for fd in opened.values():
                os.close(fd)
        return said

    def put(self, name, fd):
        """The open file `fd` mounted at its place under STAGE, unless it is there already."""
        if not self.binding:
            return
        target, st = os.path.join(self.stage_dir, name), os.fstat(fd)
        with contextlib.suppress(FileNotFoundError):
            there = os.lstat(target)
            if (there.st_dev, there.st_ino) == (st.st_dev, st.st_ino):
                return
        while unbind(target):  # one on another, had a program of root's been cut short
            pass
        with contextlib.suppress(FileNotFoundError):  # the mount point alone, empty: the kernel lets go of no mounted one
            os.rmdir(target) if stat.S_ISDIR(os.lstat(target).st_mode) else os.unlink(target)
        if stat.S_ISDIR(st.st_mode):
            os.mkdir(target, 0o700)
        else:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600))
        bind(fd, target)

    # what it does
    def up(self):
        """STK-06, STK-08: every service's container there and running, one whose image, definition, log level or mounts are others made anew."""
        with self.alone():
            _, config, user = self.read()
            said = self.mount(config, user, config["services"])
            running = {name for name, c in self.containers().items() if c["State"]["Running"]}
            for service, port in ports(config):
                if service not in running and in_use(port):
                    raise DockerFailed(taken(port, service))
            self.start(config, said, "--remove-orphans")

    def restart(self, service):
        """STK-08: that service's container made anew, and no other touched."""
        with self.alone():
            _, config, user = self.read()
            if service not in config["services"]:
                raise Refused(f"the stack has no service {service!r} (it has: {', '.join(sorted(config['services']))})")
            self.start(config, self.mount(config, user, [service]), "--no-deps", "--force-recreate", service)

    def start(self, config, said, *argv):
        try:
            self.compose("up", "--detach", "--no-build", "--pull", "never", *argv, said=said)
        except DockerFailed as e:
            for service, port in ports(config):  # taken meanwhile, or by a program that this process does not see (STK-17)
                if re.search(rf"\b127\.0\.0\.1:{port}\b", str(e)) and re.search("already (in use|allocated)", str(e)):
                    raise DockerFailed(taken(port, service)) from None
            if "No such image" in str(e):
                raise DockerFailed("there is no host image yet: ./install.sh builds it") from None
            raise

    def status(self):
        """STK-08, STK-09: the file's template version, Docker's own, and of each service whether its container runs, since when
        and from which image."""
        version, config, _ = self.read()
        found = self.containers()
        services = {}
        for name in config["services"]:
            c = found.get(name)
            services[name] = {"running": False, "since": None, "image": None} if c is None else \
                {"running": bool(c["State"]["Running"]), "since": c["State"]["StartedAt"], "image": c["Image"]}
        return {"template": version, "docker": self.run(["version", "--format", "{{.Server.Version}}"]).strip(), "services": services}


def variable(service):
    """The variable by which the file's label of the service is told what it has mounted."""
    return f"CLAUDE_SANDBOX_MOUNTED_{service.upper().replace('-', '_')}"


def digest(fd):
    """Of what the file open as `fd` holds, a key: it gives nothing of it away."""
    with open(f"/proc/self/fd/{fd}", "rb") as f:
        return hashlib.sha256(f.read(1 << 20)).hexdigest()


def asked(fd):
    """`debug` where the user's environment file, open as `fd`, asks for debug lines (LOG-12); else nothing: no other word of the
    user's reaches a container's definition."""
    with open(f"/proc/self/fd/{fd}", "rb") as f:
        lines = f.read(1 << 20).split(b"\n")
    return "debug" if [ln for ln in lines if ln.startswith(LOG.encode() + b"=")][-1:] == [LOG.encode() + b"=debug"] else ""


def ports(config):
    """(service, port) of each port the file publishes."""
    return [(name, int(p["published"])) for name, s in config["services"].items() for p in s.get("ports") or []]


def in_use(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # a connection that is closing is no use of it
        try:
            s.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True


def taken(port, service):
    return f"port {port} of 127.0.0.1, the {service} service's, is taken by another program: end that, or have it listen elsewhere"


def main(argv):
    try:
        if argv == ["up"]:
            Stack().up()
        elif argv[:1] == ["render"] and len(argv) == 6:
            with open(argv[1], encoding="utf-8") as f:
                sys.stdout.write(render(f.read(), *argv[2:]))
        else:
            sys.exit("usage: stack.py up | render TEMPLATE UID GID HOME RANGE")
    except (Refused, DockerFailed, ValueError) as e:
        sys.exit(f"claude-sandbox's stack: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
