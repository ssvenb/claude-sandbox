#!/usr/bin/env python3
"""Root's part of the stack (ARCHITECTURE.md › The stack): one Docker Compose project, `claude-sandbox`, from the compose file that
install-host.sh wrote for the one user the broker serves, and from the stack's options, all that this user may say about it (STK-28).

    stack.py up                                      every container of the stack is there and runs, by the options handed over last: root's unit, at boot (STK-03)
    stack.py render TEMPLATE UID GID HOME RANGE      that file, of compose.yml beside this one, on standard output (install-host.sh)
    stack.py make-way                                before Docker is restarted: whether no container runs but the stack's, which are then removed (INST-15,
                                                     INST-151); else exit status 1, and nothing is touched
    stack.py back                                    those that make-way removed, made anew by root's unit; nothing where it removed none

    Stack(uid).up(mounts, environment) · .restart(container) · .status()  the same for the broker, whose caller `uid` is (STK-08)

This is root's code acting for somebody who is not (SEC-108): it goes by root's file alone, which it refuses where anybody but
root could have written it or put it there, takes nothing of its caller but the name of a container in it and the options, each checked (SEC-122), and hands Docker Compose
no variable, file or directory of the user's. What is mounted is the user's, who could put a link in its place: it
is opened as the broker opens a mount's source (mounts.py), and what was opened is mounted under STAGE, the only places the file
names (SEC-109). It lies in the stack's volume (STK-21), one of Docker's, which is made here and never named to Docker Compose; what is mounted to be read
alone is not: the service key and the tokens are the home's still, the environment file root's own (KEPT), and the options' mounts are where they say. They stay there: Docker finds them as it starts a container again that crashed. One path it names as it is, BROKER, which is
root's: that nobody else can write on the way to it is looked at each time.

The options are kept in KEPT/<uid>, which root alone can enter: `options.json`, and by itself the environment file, which is mounted and may hold secrets.
What of them Docker Compose is to know, the user's executor's mounts, goes into a file beside root's, STAGE/options.yml.

Docker Compose finds the stack's containers by their labels, which another's container may have from its image. So whose one is goes by its name too,
and what has the project's label alone is removed before Compose changes anything: beside it Compose may end with a service down and status 0 (SEC-121).

The standard library and common.host, which uses that alone: root runs its own copy of these with `python3 -I`."""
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
import time
from types import MappingProxyType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # root's copies beside it, common.host's too
sys.path.append(os.path.dirname(sys.path[0]))  # in a checkout: src, for common.host
from common.host import get_logger  # noqa: E402
from mounts import Missing, Sources, bind, make, open_users, unbind, within  # noqa: E402
from sandbox_api import BLOCK, HOST_IMAGE, OF_PROJECT, OWNER, PROJECT, DockerFailed, Refused, in_volume, volume_name  # noqa: E402

log = get_logger("stack")

FILE = "/etc/claude-sandbox/compose.yml"
STAGE = "/run/claude-sandbox-stack"
BROKER = "/run/claude-sandbox"  # the directory of the Docker broker's socket, which the sandbox service has mounted (SEC-111)
UNIT = "claude-sandbox-stack.service"  # root's, which brings the stack up (STK-03)
DOWN = "containers.down"  # under STAGE, and so for as long as the machine runs: make_way() removed them, and back() has not brought them back
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
KEPT = "/var/lib/claude-sandbox"  # what root keeps of the stack, in a directory for each uid: OPTIONS and ENVIRONMENT
OPTIONS, ENVIRONMENT = "options.json", "environment"
NO_OPTIONS = "the stack's options were never handed over, so no container of it is started: run ./install.sh"  # STK-27
EXECUTOR = "user-executor"  # the container that has the options' mounts (USR-20)
OPTIONAL = "mount-"  # what they are called under STAGE, and a digest of their path
# What no option has mounted, whole or in part: the sandbox's state in the home, with its keys, and the directories of the broker's sockets.
STATE = ".local/state/claude-sandbox"
SOCKETS = (BROKER, "/run/claude-sandbox-host")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=[^\0\r]*")  # a line of the environment file (INST-88)
LOG = "CLAUDE_SANDBOX_LOG"
# Run in the host image, as the user: of each path whether the image has something of its own there. An empty directory is none (SEC-122).
HAS = """import json, os, sys
def has(path):
    try:
        return os.path.lexists(path) and (os.path.islink(path) or not os.path.isdir(path) or bool(os.listdir(path)))
    except OSError:
        return True
print(json.dumps([has(p) for p in sys.argv[1:]]))"""
WAIT = 200  # seconds Docker Compose has, at most
TRIES = 10  # times containers that come and go are looked at again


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
    """The stack of the compose file `file`, for its user, who is to be `uid` where that is given. `owner`, `top`, `binding` and `broker` are the
    tests': who root is, from which directory on the way to what is root's must be, whether anything is mounted, and what stands for BROKER."""

    def __init__(self, uid=None, file=FILE, stage=STAGE, docker="docker", owner=0, top="/", binding=True, broker=BROKER, kept=KEPT):
        self.uid, self.file, self.stage_dir, self.docker, self.broker, self.kept = uid, file, stage, docker, broker, kept
        self.owner, self.top, self.binding = owner, top, binding

    # what it goes by
    def roots_own(self, its, wanted, missing):
        """`its` path opened; Refused where that, or a directory on the way to it, is not root's alone to write, or it is not what is `wanted`
        (stat.S_ISREG, stat.S_ISDIR); `missing`: what is said where it is not there."""
        def sound(fd, path, kind):
            st = os.fstat(fd)
            if not kind(st.st_mode):
                raise Refused(f"{path} is a link, or not what belongs there: run install-host.sh again")
            if st.st_uid != self.owner or st.st_mode & 0o022:
                raise Refused(f"{path} can be written by others than root (owner uid {st.st_uid}, mode {stat.S_IMODE(st.st_mode):04o}): "
                              "the stack goes by what is root's own alone")
        path = self.top
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            sound(fd, path, stat.S_ISDIR)
            parts = os.path.relpath(its, self.top).split("/")
            for n, part in enumerate(parts, 1):
                path = os.path.join(path, part)
                try:
                    inner = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
                except FileNotFoundError:
                    raise Refused(missing) from None
                except OSError as e:
                    raise Refused(f"{path} is a link, or cannot be read ({os.strerror(e.errno)}): run install-host.sh again") from None
                os.close(fd)
                fd = inner
                sound(fd, path, wanted if n == len(parts) else stat.S_ISDIR)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def text(self):
        """The file's text; Refused where it is not root's alone to write (SEC-108)."""
        with os.fdopen(self.roots_own(self.file, stat.S_ISREG, f"there is no compose file {self.file}: install-host.sh writes it"), encoding="utf-8") as f:
            return f.read()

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

    def compose(self, *argv, files=(), said=MappingProxyType({})):
        return self.run(["compose", "--project-name", PROJECT, "--project-directory", os.path.dirname(self.file),
                         *(word for file in (self.file, *files) for word in ("--file", file)), *argv], said)

    def found(self, *which):
        """The containers `docker ps` lists with these options, as Docker gives each; one that goes as they are looked at fails it: they are looked at again."""
        for left in reversed(range(TRIES)):
            ids = self.run(["ps", "--quiet", "--no-trunc", *which]).split()
            try:
                return json.loads(self.run(["inspect", "--type", "container", *ids])) if ids else []
            except DockerFailed as e:
                if "No such container" not in str(e) or not left:
                    raise
        return []

    def labelled(self):
        """Every container with the label by which Compose finds the stack, running or not, a one-off's too."""
        return self.found("--all", "--filter", f"label={OF_PROJECT}={PROJECT}")

    def containers(self):
        """SEC-121: ({service: its container}, the others that have the project's label); of two that pass for one service's, which has one alone, the
        first by its number."""
        own, others = {}, []
        for c in sorted(self.labelled(), key=lambda c: (len(c["Name"]), c["Name"])):
            service = service_of(c)
            if service is None or service in own:
                others.append(c)
            else:
                own[service] = c
        return own, others

    def cleared(self):
        """SEC-121: the stack's own containers, once each other that has the project's label is removed."""
        self.rid(lambda: self.containers()[1])
        return self.containers()[0]

    def rid(self, listed):
        """Every container of `listed()` removed, by its ID; DockerFailed where one stays."""
        why = ""
        for n in range(TRIES):
            if not (left := listed()):
                return
            if n:
                time.sleep(0.5)  # Docker is about to remove it itself, or something holds it
            for c in left:
                try:
                    self.run(["rm", "--force", c["Id"]])
                except DockerFailed as e:
                    why = str(e)
        if left := listed():
            raise DockerFailed(f"the container {left[0]['Name'].lstrip('/')}, which has the label of the services' stack, could not be removed: {why}")

    # the options (STK-28, SEC-122)
    def options(self, user):
        """Those kept for that user; None before the first."""
        folder = self.kept_dir(user)
        if folder is None:
            return None
        try:
            with open(os.open(OPTIONS, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        finally:
            os.close(folder)

    def kept_dir(self, user):
        """The directory in which root keeps them, opened; None where there is none."""
        path = os.path.join(self.kept, str(user))
        return self.roots_own(path, stat.S_ISDIR, "") if os.path.lexists(path) else None

    def keep(self, user, options):
        """Theirs from now on, in place of those there were."""
        for path in (self.kept, os.path.join(self.kept, str(user))):
            with contextlib.suppress(FileExistsError):
                os.makedirs(path, mode=0o700)
        folder = self.kept_dir(user)
        try:
            os.fchmod(folder, 0o700)
            for name, text, mode, whose in ((ENVIRONMENT, options["environment"].encode("utf-8", "surrogateescape"), 0o400, user),
                                            (OPTIONS, json.dumps({"mounts": options["mounts"]}).encode(), 0o600, -1)):
                new = f".{name}.new"
                with contextlib.suppress(FileNotFoundError):  # one that was cut short
                    os.unlink(new, dir_fd=folder)
                with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=folder), "wb") as f:
                    f.write(text)
                    os.fchown(f.fileno(), whose, -1)
                    os.fchmod(f.fileno(), mode)
                os.replace(new, name, src_dir_fd=folder, dst_dir_fd=folder)
        finally:
            os.close(folder)

    def checked(self, given, config, user):
        """SEC-122: the options as handed over, or Refused naming the one that is not to be; nothing is changed. They come together."""
        home = config["services"][EXECUTOR]["environment"]["HOME"]
        if (text := given["environment"]) is not None:
            for n, line in enumerate(text.removesuffix("\n").split("\n") if text else [], 1):
                if not VARIABLE.fullmatch(line) or not _encodes(line):  # never repeated: a secret, maybe
                    raise Refused(f"the option environment: its line {n} is not of the form NAME=VALUE")
        paths = []
        for m in given["mounts"] or []:
            if not isinstance(m, dict) or set(m) != {"path", "source", "write"} or not isinstance(m["write"], bool) or not all(isinstance(m[k], str) for k in ("path", "source")):
                raise Refused("the option mounts: each is {path, source, write}: two paths, and whether it is written")
            path = m["path"]
            os.close(self.option_opened(m, user, home))
            if path in paths:
                raise Refused(f"the option mounts: {path!r} is there twice")
            paths.append(path)
        if paths and (own := self.images_own(paths, user)):
            raise Refused(f"the option mounts: {own[0]!r}: the host image has something of its own there")
        for name, value in given.items():
            if value is None:
                raise Refused(f"the option {name} is missing: the stack's options are handed over together")
        return given

    def images_own(self, paths, user):
        """Those of the paths at which the host image has something of its own. The image is the user's to build: what it says keeps nobody but them from a mistake."""
        try:
            has = json.loads(self.run(["run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pull", "never",
                                       "--user", f"{user}:{user}", "--entrypoint", "/usr/bin/python3", HOST_IMAGE, "-I", "-c", HAS, *paths]))
            return [p for p, there in zip(paths, has, strict=True) if there is not False]
        except (ValueError, TypeError):
            raise DockerFailed(f"the host image {HOST_IMAGE} does not say what it holds: ./install.sh builds it") from None
        except DockerFailed as e:
            raise self.without_image(e) from None

    @staticmethod
    def without_image(e):
        return DockerFailed("there is no host image yet: ./install.sh builds it") if "No such image" in str(e) else e

    @staticmethod
    def option_opened(m, user, home):
        if why := unfit(m["path"], home) or unfit(m["source"], home):
            raise Refused(f"the option mounts: {m['path']!r}: {why}")
        try:
            return open_users(m["source"], user, m["write"])
        except Refused as e:
            raise Refused(f"the option mounts: {m['path']!r}: {e}") from None

    @staticmethod
    def is_there(m, user):
        """False, with a warning in the journal, for a mount to read alone that is gone since it was handed over: a boot goes on without it. What else is wrong with one stops
        it, in mount()."""
        try:
            os.close(open_users(m["source"], user, m["write"]))
        except Missing as e:
            if not m["write"]:
                log.warning(f"{m['path']} is left out of what the {EXECUTOR} container has mounted: {e}. A run that needs it is refused. "
                            "Put it back and restart the stack, or run ./install.sh, which works out anew what is mounted.")
                return False
        except Refused:
            pass
        return True

    def with_options(self, config, options, user):
        """`config` with the options in it, and as a file for Docker Compose: its path."""
        its = [{"type": "bind", "source": f"{STAGE}/{OPTIONAL}{hashlib.sha256(m['path'].encode()).hexdigest()[:24]}", "target": m["path"], "read_only": not m["write"],
                "bind": {"create_host_path": False}} for m in options["mounts"] if self.is_there(m, user)]
        executor = config["services"][EXECUTOR]
        executor["volumes"] = [*(executor.get("volumes") or []), *its]
        file = os.path.join(self.stage_dir, "options.yml")
        with open(file, "w", encoding="utf-8") as f:  # JSON is YAML; Compose takes a `$` for a variable's
            f.write(json.dumps({"services": {EXECUTOR: {"volumes": its}}}, ensure_ascii=False).replace("$", "$$"))
        return file
    # the stack's volume (STK-21)
    def volume(self, user):
        """Where it lies on the host: made where it is missing, for good, since nothing removes it (STK-22), and root's alone to look into."""
        name = volume_name(user)
        self.run(["volume", "create", "--label", f"{OWNER}={user}", name])  # one that is there stays as it is
        top = os.path.realpath(self.run(["volume", "inspect", "--format", "{{.Mountpoint}}", name]).strip())
        os.chmod(top, 0o700)
        return top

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

    def mount(self, config, user, services, options):
        """What these containers have mounted, opened, all of it, a service's directory that is missing made, and then put under STAGE: a path that is not the
        user's, or leads elsewhere, or a BROKER that is not root's alone, stops it before anything is another. Answers what the file says of it
        by Compose's variables: the log level the environment file asks for, and of each container which secrets, directories and files it
        has mounted. A container goes on with those it was started with, and Compose makes one anew whose labels are others, whichever
        attempt mounted them."""
        optional = {m["path"]: m for m in options["mounts"]}
        opened, are, said, volume = {}, {}, {LOG: self.log_level(user)}, self.volume(user)
        try:
            for service in services:
                its = []
                home, gid = config["services"][service]["environment"]["HOME"], int(config["services"][service]["user"].partition(":")[2])
                sources = Sources([home])
                for m in config["services"][service].get("volumes") or []:
                    if m["type"] != "bind":
                        continue
                    if m["source"] == m["target"] == self.broker:  # named as it is: nobody but root can put anything in its place
                        its.append(self.broker)
                        fd = self.roots_own(self.broker, stat.S_ISDIR, f"there is no {self.broker}: claude-sandbox-broker.socket makes it")
                        are[self.broker] = os.fstat(fd).st_ino
                        os.close(fd)
                        continue
                    name = os.path.relpath(m["source"], STAGE)
                    if not re.fullmatch(r"[a-z][a-z0-9.-]*", name):
                        raise Refused(f"{self.file} mounts {m['source']}, which is not under {STAGE}: run install-host.sh again")
                    its.append(name)
                    if name in opened:
                        continue
                    if name.startswith(OPTIONAL):
                        try:
                            opened[name] = self.option_opened(optional[m["target"]], user, home)
                        except Refused as e:  # it was one that may be when the options were handed over
                            raise Refused(f"{e}: put it back, or run ./install.sh, which works out anew what is mounted") from None
                        are[name] = os.fstat(opened[name]).st_ino  # of a file too: the user's programs replace theirs (USR-22)
                        continue
                    if name == ENVIRONMENT:
                        opened[name] = self.environment(user)
                    elif m.get("read_only"):
                        opened[name] = sources.open(m["target"], user)
                    elif place := in_volume(os.path.relpath(m["target"], home)):
                        opened[name] = make(volume, place, user, gid)
                    else:
                        raise Refused(f"{self.file} mounts {m['target']} to be written to, which is no place of the stack's volume: run install-host.sh again")
                    st = os.fstat(opened[name])
                    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
                        raise Refused(f"mount source {m['target']!r}: not a directory or file")
                    are[name] = st.st_ino if stat.S_ISDIR(st.st_mode) else digest(opened[name])
                said[variable(service)] = hashlib.sha256(json.dumps([(n, are[n]) for n in its if n in are]).encode()).hexdigest()
            for name, fd in opened.items():
                self.put(name, fd)
        finally:
            for fd in opened.values():
                os.close(fd)
        return said

    def environment(self, user):
        """The environment file that root keeps, opened."""
        if (folder := self.kept_dir(user)) is None:
            raise Refused(NO_OPTIONS)
        try:
            return os.open(ENVIRONMENT, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
        finally:
            os.close(folder)

    def log_level(self, user):
        """`debug` where the environment file asks for debug lines (LOG-12), else nothing: no other word of the user's reaches a container's definition (INST-95)."""
        with open(self.environment(user), "rb") as f:
            lines = f.read().split(b"\n")
        return "debug" if [ln for ln in lines if ln.startswith(LOG.encode() + b"=")][-1:] == [LOG.encode() + b"=debug"] else ""

    def put(self, name, fd):
        """The open file `fd` mounted at its place under STAGE, unless it is there already."""
        if not self.binding:
            return
        target, st = os.path.join(self.stage_dir, name), os.fstat(fd)
        with contextlib.suppress(FileNotFoundError):
            there = os.lstat(target)
            if (there.st_dev, there.st_ino) == (st.st_dev, st.st_ino):
                return
        self.drop(target)
        if stat.S_ISDIR(st.st_mode):
            os.mkdir(target, 0o700)
        else:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600))
        bind(fd, target)

    @staticmethod
    def drop(target):
        """Nothing mounted at `target` any more, nor the mount point there."""
        while unbind(target):  # one on another, had a program of root's been cut short
            pass
        with contextlib.suppress(FileNotFoundError):  # the mount point alone, empty: the kernel lets go of no mounted one
            os.rmdir(target) if stat.S_ISDIR(os.lstat(target).st_mode) else os.unlink(target)

    # what it does
    def its_options(self, user):
        """Those the stack is to go by; Refused where there are none yet (STK-27)."""
        if (options := self.options(user)) is None:
            raise Refused(NO_OPTIONS)
        return options

    def up(self, mounts=None, environment=None):
        """STK-06, STK-08: every container of the stack there and running, one whose image, definition, log level or mounts are others made anew. With
        options, by these from now on; without, by those it has."""
        with self.alone():
            _, config, user = self.read()
            if mounts is not None or environment is not None:
                self.keep(user, self.checked({"mounts": mounts, "environment": environment}, config, user))
            options = self.its_options(user)
            file = self.with_options(config, options, user)
            said = self.mount(config, user, config["services"], options)
            running = {name for name, c in self.cleared().items() if c["State"]["Running"]}
            for service, port in ports(config):
                if service not in running and in_use(port):
                    raise DockerFailed(taken(port, service))
            self.start(config, file, said, "--remove-orphans")
            wanted = {os.path.basename(v["source"]) for v in config["services"][EXECUTOR]["volumes"]}
            for name in os.listdir(self.stage_dir):
                if name.startswith(OPTIONAL) and name not in wanted:
                    self.drop(os.path.join(self.stage_dir, name))

    def restart(self, container):
        """STK-08: that container made anew, and no other touched."""
        with self.alone():
            _, config, user = self.read()
            if container not in config["services"]:
                raise Refused(f"the stack has no container {container!r} (it has: {', '.join(sorted(config['services']))})")
            options = self.its_options(user)
            file = self.with_options(config, options, user)
            said = self.mount(config, user, [container], options)
            self.cleared()
            self.start(config, file, said, "--no-deps", "--force-recreate", container)

    def start(self, config, file, said, *argv):
        try:
            self.compose("up", "--detach", "--no-build", "--pull", "never", *argv, files=[file], said=said)
        except DockerFailed as e:
            for service, port in ports(config):  # taken meanwhile, or by a program that this process does not see (STK-17)
                if re.search(rf"\b127\.0\.0\.1:{port}\b", str(e)) and re.search("already (in use|allocated)", str(e)):
                    raise DockerFailed(taken(port, service)) from None
            raise self.without_image(e) from None

    def status(self):
        """STK-08, STK-09: the file's template version, Docker's own, the options but for the environment file, which holds secrets, and of each
        container whether it runs and says that it is ready, since when and from which image."""
        version, config, user = self.read()
        found, _ = self.containers()
        containers = {}
        for name in config["services"]:
            c = found.get(name)
            containers[name] = {"running": False, "ready": False, "since": None, "image": None} if c is None else \
                {"running": bool(c["State"]["Running"]), "ready": bool(c["State"]["Running"]) and (c["State"].get("Health") or {}).get("Status") == "healthy",
                 "since": c["State"]["StartedAt"], "image": c["Image"]}
        return {"template": version, "docker": self.run(["version", "--format", "{{.Server.Version}}"]).strip(), "options": self.options(user) or {}, "containers": containers}


    # Docker's restart (INST-15, INST-151): root's alone
    def make_way(self):
        """Whether no container runs but the services', which are removed then: Sysbox's package installs beside none, stopped or not. Where another
        runs, nothing is touched. Asked once more at the end, right before what restarts Docker."""
        try:
            self.run(["version", "--format", "{{.Server.Version}}"])
        except DockerFailed:
            return True  # it does not run, and no container of its
        if self.strangers():
            return False
        if self.labelled():
            self.systemctl("stop")  # or it would bring them up again as Docker comes back
            with self.alone():
                with open(os.path.join(self.stage_dir, DOWN), "w"):
                    pass  # first: whoever is ended from here on, they are brought back
                with contextlib.suppress(DockerFailed):  # each is told to end; rid() ends what did not
                    self.run(["stop", *(c["Id"] for c in self.labelled())])
                self.rid(self.labelled)
        return not self.strangers()

    def strangers(self):
        """The containers that run and are none of the stack's."""
        return [c for c in self.found() if service_of(c) is None]

    def back(self):
        """The services' containers brought up as at a boot, where make_way() removed them; DockerFailed where root's unit does not. A Docker that
        somebody stopped, which that unit would start with it, is left so, and the note with it, for the next run (INST-150, INST-154)."""
        mark = os.path.join(self.stage_dir, DOWN)
        if not os.path.exists(mark):
            return
        if self.stopped():
            raise DockerFailed("Docker does not run: somebody stopped it, and it is left so")
        if why := self.systemctl("start"):
            raise DockerFailed(why)
        os.unlink(mark)

    @staticmethod
    def stopped():
        """Whether systemd has Docker as down without a failure: somebody stopped it."""
        with contextlib.suppress(OSError):
            done = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", "docker.service"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
            return done.stdout.strip() == "inactive"
        return False

    @staticmethod
    def systemctl(what):
        """Root's unit started or stopped: why not, or ""."""
        try:
            done = subprocess.run(["systemctl", what, UNIT], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", check=False)
        except OSError as e:
            return f"systemctl cannot be run: {e.strerror}"
        return (done.stderr.strip() or f"systemctl {what} {UNIT} failed") if done.returncode else ""


def service_of(c):
    """The service whose container this is: the one its labels name, where it has the name too that Docker Compose gives a container of that
    service and number; None for every other (SEC-121). One under such a name that lacks what Compose finds its own by, a one-off among them, is
    none either: Compose passes it over, and then fails at the name."""
    labels = (c.get("Config") or {}).get("Labels") or {}
    service, number, oneoff, made = (labels.get(f"com.docker.compose.{k}") or "" for k in ("service", "container-number", "oneoff", "config-hash"))
    its = labels.get(OF_PROJECT) == PROJECT and oneoff == "False" and made and re.fullmatch("[1-9][0-9]*", number)  # as Compose counts
    return service if its and service and c["Name"] == f"/{PROJECT}-{service}-{number}" else None


def variable(service):
    """The variable by which the file's label of the service is told what it has mounted."""
    return f"CLAUDE_SANDBOX_MOUNTED_{service.upper().replace('-', '_')}"


def digest(fd):
    """Of what the file open as `fd` holds, a key: it gives nothing of it away."""
    with open(f"/proc/self/fd/{fd}", "rb") as f:
        return hashlib.sha256(f.read(1 << 20)).hexdigest()


def _encodes(text):
    try:
        return bool(text.encode("utf-8", "surrogateescape"))
    except UnicodeEncodeError:
        return False


def unfit(path, home):
    """Why nothing is mounted at that path, or from it, for an option, whatever is there; None where it may be (SEC-122). The home and the state are known by where they really
    are too: a link may lead to them, and a mount's source has every link resolved."""
    if not path.startswith("/") or os.path.normpath(path) != path or path.startswith("//"):
        return f"{path!r} is not an absolute, normalized path"
    if not path.isprintable():  # a line break, and what else YAML would read as one
        return f"{path!r} has a character that no line of text has"
    homes, state = {home, os.path.realpath(home)}, os.path.join(home, STATE)
    if any(within(h, path) for h in homes):
        return "the home directory" if path in homes else "a directory above the home directory"
    for own, what in (*((s, "the sandbox's own state, with its keys") for s in (state, os.path.realpath(state))), *((d, "the Docker broker's sockets") for d in SOCKETS)):
        if within(path, own) or within(own, path):
            return what
    if any(within(path, top) for top in ("/proc", "/sys", "/dev")) or path == "/tmp":
        return "a container has its own there"
    return None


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
        elif argv == ["make-way"]:
            sys.exit(0 if Stack().make_way() else 1)
        elif argv == ["back"]:
            Stack().back()
        elif argv[:1] == ["render"] and len(argv) == 6:
            with open(argv[1], encoding="utf-8") as f:
                sys.stdout.write(render(f.read(), *argv[2:]))
        else:
            sys.exit("usage: stack.py up | render TEMPLATE UID GID HOME RANGE | make-way | back")
    except (Refused, DockerFailed, ValueError) as e:
        sys.exit(f"claude-sandbox's stack: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
