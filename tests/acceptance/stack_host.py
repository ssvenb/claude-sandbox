"""A host of the test's own for the services' stack (REQUIREMENTS.md › Services › The services' containers; ARCHITECTURE.md › The stack, The host image): a
container that boots systemd as its PID 1 and runs a Docker Engine with its compose plugin under it, on which this checkout's install-host.sh runs as root
and its install.sh as an ordinary user, as they are. What root's unit, root's compose file and a real Docker do is seen there, and nothing of it reaches
the machine the tests run on: neither its Docker, nor its systemd, nor a stack its user really runs (as lab/035 did it).

    needed()                 skips the test where this machine has no Docker that can run such a container; in CI, whose runners can, fails instead
    Host()                   one, booted: a user NAME with lingering on, this checkout at `.checkout`, a git repository with one commit (`.commit`); with `of=<commit>` an earlier
                             version's (BEFORE), as this repository's history has it, until `.updated()` puts this checkout in its place
      .sh(command, user=)    a shell command there, as root unless `user` says who: its output; `.run(…)` the same with its exit status, `.said`
      .install_host(*args)   sudo ./install-host.sh --user NAME …; `.install(*args)`  ./install.sh --yes --no-launchers --skip DRIVER … as NAME, without the driver that hands out the pages
      .enter()               what the directory SETTINGS on it holds (settings.json, projects/, auth.json …: entered.py, staged()) entered as a driver enters it; nothing before install.sh ran the first time, which does it
      .ask(op, **args)       one request on the broker's socket, one of the stack's (`stack.…`) on its own (or `at=`), as NAME (or `who=`), on its wire: {"result"} or {"error", "refused"?}
      .service(name)         Docker's own word on the service's container (None: there is none); `.containers()` every one there is, by its name
      .build(tag, recipe)    an image NAME has the broker build of that recipe, as any program of theirs may: the build's exit status
      .stray(name, **labels) a container of root's making, as a broker of before may have left it: running, or with `run=False` only made; its ID; .there(id) whether it is there
      .python(code, *args)   a Python program there, as NAME
      .reboot()              systemd shuts down cleanly and boots anew
      .close()               all of it gone, its Docker's images and volumes with it

    service_key(host), token(host, identity)   the stack's key and a caller's token made from it; as_a_driver(host, code, …) a Python program as a driver's process runs one
    pings(host, *names), answering(host)   what each service answers a driver's `ping` with; that every one does; Up(host) the host with its stack up, else the test's first use of it fails

Its Docker has a runtime `sysbox-runc` (runc by that name) and the build cache install-host.sh would set, so that it finds nothing to download or to restart; and
the image store of an Engine that was updated to 29, where an image that has lost its name stays until it is removed (STK-13). Sysbox's own package can be installed there: what it
depends on is there, and `docker` where a package's scripts look for it.

    images(host)             {each image of STK-38: its ID} there; at_home(path) the place in NAME's home that goes by the same path as the sandbox's `path`
    kept(path)               where on the host what the sandbox calls `path`, one of STATE, WORKSPACES and DATA or below it, lies: in the stack's volume; places(host) what each directory and file there is called, by its device and inode

    confined(host, name)     what the process of a container finds of itself: its uid, capabilities, where it can write, whether it forwards (CONFINED)"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import secrets
import shlex
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from support.harness import REPO

from acceptance import entered
from acceptance.real_docker import docker, engine
from acceptance.services import PORTS, signed
from acceptance.stack_stub import OF_DRIVERS, OF_THE_PAGES, OF_THE_SANDBOX, SERVICES_IMAGE, WITH_THE_SIGN_IN

NAME, UID, GID = "nina", 1234, 1235  # an ordinary user, whose IDs are no image's own
HOME = f"/home/{NAME}"
INSIDE = "/home/sandbox"  # the home directory of whoever a container of the stack's or of a run's own runs as (STK-40), whose places are called by it (STK-21)
STATE = f"{INSIDE}/.local/state/claude-sandbox"
# The stack's volume on that host (STK-21; ARCHITECTURE.md, The stack's volume): root's alone to look into. In the home itself there is nothing of it: the keys are root's (KEYS).
VOLUME = f"claude-sandbox-{UID}"
KEPT = f"/var/lib/docker/volumes/{VOLUME}/_data"
WORKSPACES, DATA = f"{INSIDE}/.agent-workspaces", f"{INSIDE}/.local/share/claude-sandbox"
PARTS = {STATE: "state", WORKSPACES: "workspaces", DATA: "data"}
ROOTS = f"/var/lib/claude-sandbox/{UID}"  # what root's program keeps of the stack: the keys, the options, the environment file (STK-29)
KEYS = {name: f"{ROOTS}/{name}" for name in ("service.key", "driver.token", "executor.token")}
COMPOSE = "/etc/claude-sandbox/compose.yml"  # STK-01
SOCKET = "/run/claude-sandbox/broker.sock"
STACKS = "/run/claude-sandbox-host/stack.sock"  # the stack's operations' own (SEC-123)
SETTINGS = f"{HOME}/.config/claude-sandbox"  # where a test lays what NAME is to have entered: nothing of the product opens it (USR-01)
PROJECT = "claude-sandbox"
IMAGE = "claude-sandbox-test-host:1"
LABEL = "claude-sandbox.test-host"

RECIPE = f'''
FROM docker:29-dind@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c AS engine
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus dbus-user-session libpam-systemd procps iptables iproute2 \\
      ca-certificates openssl python3 git jq curl strace util-linux fuse rsync lsb-release debconf && rm -rf /var/lib/apt/lists/* \\
 && systemctl mask getty.target console-getty.service systemd-firstboot.service systemd-networkd-wait-online.service
COPY --from=engine /usr/local/bin/ /usr/local/bin/
COPY --from=engine /usr/local/libexec/docker/ /usr/local/libexec/docker/
COPY --from=uv /uv /usr/local/bin/uv
RUN rm -f /usr/local/bin/docker-entrypoint.sh /usr/local/bin/dockerd-entrypoint.sh /usr/sbin/policy-rc.d && ln -s /usr/local/bin/runc /usr/local/bin/sysbox-runc \\
 && ln -s /usr/local/bin/docker /usr/local/bin/dockerd /usr/bin/ \\
 && groupadd -r docker && groupadd -g {GID} {NAME} && useradd -u {UID} -g {GID} -m -s /bin/bash {NAME} && chmod 700 {HOME} \\
 && useradd -u 1777 -m -s /bin/bash otto \\
 && mkdir -p /etc/docker /var/lib/systemd/linger && touch /var/lib/systemd/linger/{NAME}
COPY daemon.json /etc/docker/daemon.json
COPY docker.service docker.socket /etc/systemd/system/
RUN systemctl enable docker.service docker.socket
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
'''
FILES = {"Dockerfile": RECIPE,
         "daemon.json": json.dumps({"runtimes": {"sysbox-runc": {"path": "/usr/local/bin/runc"}}, "builder": {"gc": {"enabled": True, "defaultKeepStorage": "40GB"}},
                                    "features": {"containerd-snapshotter": False}}),
         "docker.socket": "[Unit]\nDescription=Docker's API\n[Socket]\nListenStream=/run/docker.sock\nSocketMode=0660\nSocketGroup=docker\n[Install]\nWantedBy=sockets.target\n",
         "docker.service": "[Unit]\nDescription=Docker Engine\nAfter=docker.socket network.target\nRequires=docker.socket\n[Service]\nType=notify\n"
                           "ExecStart=/usr/local/bin/dockerd -H fd://\nDelegate=yes\nKillMode=process\nLimitNOFILE=infinity\n[Install]\nWantedBy=multi-user.target\n"}
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def needed() -> None:
    why = None if engine() else "a Docker of this user's is needed, to run a host of the test's own in"
    if why is not None:
        assert not os.environ.get("CI"), why
        pytest.skip(why)


def image() -> str:
    with tempfile.TemporaryDirectory() as folder:
        for name, text in FILES.items():
            (Path(folder) / name).write_text(text)
        docker("build", "--quiet", "--tag", IMAGE, folder, timeout=900)
    return IMAGE


# The version before (REQUIREMENTS.md › The migration script): the default branch's as it was before the restructuring. Every service a user unit on a unix socket, version 1 of the wire.
BEFORE = "4aba9d06efb2cc1c0b965d5d6a5262fe61cdf2b8"


def earlier(commit: str) -> bytes:
    """What the sandbox was at that commit, as a tar, fetched where this clone's history does not reach it (a pull request's in CI has one commit)."""
    git = ["git", "-C", str(REPO)]

    def there() -> bool:
        return subprocess.run([*git, "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True).returncode == 0
    with open(Path(tempfile.gettempdir()) / f"claude-sandbox-test-earlier-{os.getuid()}", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # git fetches for one at a time, and the tests run side by side
        # One commit alone into a clone that is cut short already; a whole one, a developer's, is not to become such.
        cut = subprocess.run([*git, "rev-parse", "--is-shallow-repository"], capture_output=True, text=True).stdout.strip() == "true"
        done = None if there() else subprocess.run([*git, "fetch", "--quiet", "--no-tags", *(["--depth", "1"] if cut else []), "origin", commit], capture_output=True, text=True, timeout=300)
        if done is not None and done.returncode:
            assert not os.environ.get("CI"), f"the earlier version {commit} could not be fetched: {done.stderr}"
            pytest.skip(f"the earlier version {commit} is not in this clone, and could not be fetched: {done.stderr.strip()}")
    return subprocess.run([*git, "archive", commit, "--", ".", ":(exclude)lab", ":(exclude)research", ":(exclude)web"], capture_output=True, check=True).stdout


def present() -> bytes:
    """What this checkout holds, as a tar: the files git knows, and those it does not that are not ignored."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, check=True).stdout
    there = b"\0".join(f for f in listed.split(b"\0") if f and os.path.lexists(REPO / os.fsdecode(f)) and not f.startswith((b"lab/", b"research/", b"web/", b".venv")))
    return subprocess.run(["tar", "--create", "--null", "--files-from=-", "--file=-", f"--owner={UID}", f"--group={GID}", "--numeric-owner"], cwd=REPO, input=there,
                          capture_output=True, check=True).stdout


def cleared() -> None:
    """What a test process that is no more (killed) left behind."""
    for cid, pid in (line.split() for line in docker("ps", "--all", "--filter", f"label={LABEL}", "--format", "{{.ID}} {{.Label \"" + LABEL + "\"}}").splitlines()):
        if not Path(f"/proc/{pid}").exists():
            docker("rm", "--force", "--volumes", cid, check=False)


@dataclass
class Done:
    status: int
    said: str


class Host:
    checkout = f"{HOME}/sandbox checkout"  # a space in it, as a user's may have
    # Of the compose file's containers those that install.sh's flags leave out: `.install()` skips the driver that hands out the pages (INST-26); web_stack.py's hosts have it.
    left_out: tuple[str, ...] = tuple(c for its in (OF_DRIVERS, WITH_THE_SIGN_IN) for c in its[OF_THE_PAGES])

    def __init__(self, of: str | None = None, more: tuple[str, ...] = ()):
        """`more`: of `docker run`, what the host has besides (a device of the test's, say)."""
        tar, self.of = earlier(of) if of else None, of
        cleared()
        self.id = f"cs-test-host-{secrets.token_hex(4)}"
        docker("run", "--detach", "--privileged", "--cgroupns", "private", "--name", self.id, "--hostname", "box", "--label", f"{LABEL}={os.getpid()}",
               "--tmpfs", "/run", "--tmpfs", "/run/lock", "--tmpfs", "/tmp:exec", "--volume", "/var/lib/docker", *more, image())
        try:
            self._booted()
            self._checkout(tar)
        except BaseException:
            self.close()
            raise

    def _booted(self) -> None:
        end = time.monotonic() + 180
        while time.monotonic() < end:
            if self.run("docker version >/dev/null 2>&1 && systemctl is-active --quiet user@%d.service" % UID).status == 0:
                return
            time.sleep(0.5)
        raise AssertionError(f"the test's host did not boot: {self.run('systemctl --failed; journalctl -b --no-pager | tail -40').said}")

    def _checkout(self, tar: bytes | None = None) -> None:
        self._unpacked(tar or present(), self.checkout)
        self.committed("the checkout")

    def _unpacked(self, tar: bytes, folder: str) -> None:
        self.sh(f"mkdir -p {shlex.quote(folder)}", user=NAME)
        done = subprocess.run(["docker", "exec", "-i", "-u", NAME, self.id, "tar", "-xf", "-", "-C", folder], input=tar, capture_output=True)
        assert done.returncode == 0, done.stderr

    def updated(self) -> None:
        """This checkout in the place of an earlier version's, as `git pull` leaves it, by git's own hand: a commit of it on top of what the checkout has, to which that is fast-forwarded. So a file that is another now is written then, and has
        the time of it, by which install.sh knows which units run code of before (JOB-03, INST-152); one that is as it was keeps its time, one that is no more is gone, and what git does not know (.venv) stays."""
        new, place = "/tmp/the-next-version", shlex.quote(self.checkout)
        self._unpacked(present(), new)
        self.sh(f"""set -e
cd {new}
export GIT_DIR={place}/.git GIT_WORK_TREE={new} GIT_INDEX_FILE={new}.index GIT_AUTHOR_NAME=n GIT_AUTHOR_EMAIL=n@x GIT_COMMITTER_NAME=n GIT_COMMITTER_EMAIL=n@x
git add -A
next=$(git commit-tree -p HEAD -m 'the next version' "$(git write-tree)")
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
cd {place}
git merge --quiet --ff-only "$next"
[ -z "$(git status --porcelain)" ]
rm -rf {new} {new}.index""", user=NAME)
        self.commit = self.sh(f"git -C {place} rev-parse HEAD", user=NAME).strip()

    def committed(self, message: str) -> str:
        """What the checkout holds now, committed: `.commit`."""
        self.sh(f"cd {shlex.quote(self.checkout)} && git init -q . && git add -A && git -c user.name=n -c user.email=n@x commit -q --allow-empty -m {shlex.quote(message)}", user=NAME)
        self.commit = self.sh(f"git -C {shlex.quote(self.checkout)} rev-parse HEAD", user=NAME).strip()
        return self.commit

    # --- commands there ---------------------------------------------------------------------------------

    def run(self, command: str, user: str = "root", env: dict | None = None, input: str | None = None, timeout: int = 300) -> Done:
        its = {"PATH": PATH, "HOME": "/root" if user == "root" else f"/home/{user}", "USER": user, "LANG": "C.UTF-8"}
        if user == NAME:
            its |= {"XDG_RUNTIME_DIR": f"/run/user/{UID}", "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{UID}/bus", "PATH": f"{HOME}/.local/bin:{PATH}"}
        variables = [x for k, v in {**its, **(env or {})}.items() for x in ("-e", f"{k}={v}")]
        done = subprocess.run(["docker", "exec", *(["-i"] if input is not None else []), "-u", user, *variables, self.id, "bash", "-c", command], capture_output=True,
                              text=True, errors="replace", input=input, timeout=timeout)
        return Done(done.returncode, done.stdout + done.stderr)

    def sh(self, command: str, user: str = "root", **more) -> str:
        done = self.run(command, user, **more)
        assert done.status == 0, f"{user}: {command}: exit status {done.status}\n{done.said[-3000:]}"
        return done.said

    def python(self, code: str, *args, user: str = NAME, timeout: int = 120) -> str:
        return self.sh("python3 -I - " + " ".join(shlex.quote(str(a)) for a in args), user=user, input=code, timeout=timeout)

    def install_host(self, *args, user: str = NAME) -> Done:
        # GitHub's API, asked for Sysbox's latest release, answers a runner that has the job's token beyond what it gives everybody of its address.
        given = {name: os.environ[name] for name in ("GITHUB_TOKEN",) if os.environ.get(name)}
        return self.run(f"cd / && {shlex.quote(self.checkout)}/install-host.sh --user {user} {shlex.join(args)}", env=given, timeout=600)

    def install(self, *args, env: dict | None = None) -> Done:
        return self.up_first(self.run(f"{shlex.quote(self.checkout)}/install.sh --yes --no-launchers --skip {OF_THE_PAGES} {shlex.join(args)}", user=NAME, env=env, timeout=1200))

    # --- what NAME has entered --------------------------------------------------------------------------------

    entered = False

    def up_first(self, done: Done) -> Done:
        """After an install.sh: once the stack is up for the first time, what SETTINGS holds is entered. Never again by itself: what is there after another install.sh, or a boot, is what the services kept (CFG-29)."""
        if done.status == 0 and not self.entered and self.of is None:
            self.entered = True
            self.enter()
        return done

    def enter(self) -> None:
        if not self.entered:
            return
        what = json.loads(self.python(f"{Path(entered.__file__).read_text()}\nimport sys\nprint(json.dumps(staged(sys.argv[1])))", SETTINGS))
        done = as_a_driver(self, f"{Path(entered.__file__).read_text()}{ENTERS}", json.dumps(what))
        assert done.status == 0, f"USR-19: what NAME enters is not kept: {done.said[-3000:]}"

    # --- the broker and Docker ------------------------------------------------------------------------------

    def ask(self, op: str, /, who: str = NAME, at: str = "", **args) -> dict:
        """The broker's answer to one request; {"error": why, "unreached": True} where its socket is not to be had."""
        return json.loads(self.python(asking(op, **args), at or (STACKS if op.startswith("stack.") else SOCKET), user=who))

    def options_with(self, **others) -> dict:
        """All of the stack's options, which are handed over together (STK-28): those it has, as `stack.status` says them, and an environment file, less what `others` says otherwise. Not for a stack with the sign-in, whose secrets nobody says."""
        return {**self.ask("stack.status")["result"]["options"], "environment": "SANDBOX_HOST_NAME=box\n", **others}

    def docker(self, *args: str) -> str:
        return self.sh(shlex.join(["docker", *args]))

    def build(self, tag: str, recipe: str, who: str = NAME) -> int:
        return json.loads(self.python(BUILD, SOCKET, json.dumps({"v": 1, "op": "image.build", "args": {"tag": tag}}), recipe, user=who, timeout=300))

    def stray(self, name: str, run: bool = True, image: str = SERVICES_IMAGE, **labels) -> str:
        """`labels`: Compose's, without `com.docker.compose.`, of which `config_hash` and `container_number` are written with a dash; `project` is the stack's unless it is given."""
        its = {f"com.docker.compose.{k.replace('_', '-')}": v for k, v in {"project": PROJECT, **labels}.items()}
        return self.docker(*(["run", "--detach"] if run else ["create"]), "--name", name, *[x for k, v in its.items() for x in ("--label", f"{k}={v}")], "--label", f"claude-sandbox.owner={UID}",
                           "--stop-timeout", "1", "--entrypoint", "sleep", image, "3600").strip()

    def there(self, cid: str) -> bool:
        return cid in self.docker("ps", "--all", "--quiet", "--no-trunc").split()

    def service(self, name: str) -> dict | None:
        found = self.docker("ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={PROJECT}", "--filter", f"label=com.docker.compose.service={name}").split()
        return json.loads(self.docker("inspect", found[0]))[0] if found else None

    @property
    def services(self) -> list[str]:
        """The names of the containers of the compose file that root has there, a service's or one of STK-30, by which a test that is about none of them in particular knows whether the stack is up; which it has to have is STK-01's (test_stack.py)."""
        text = self.sh(f"cat {COMPOSE}")
        found = re.findall(r"^  ([a-z-]+):$", text.partition("\nservices:\n")[2].partition("\nnetworks:\n")[0], re.M)
        return [name for name in found if name not in self.left_out]

    def ids(self) -> dict:
        """{service: its container's id} of the stack."""
        lines = self.docker("ps", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}", "--format", '{{.Label "com.docker.compose.service"}} {{.ID}}')
        return dict(line.split() for line in lines.splitlines())

    def until(self, test, within: float = 60, every: float = 0.5):
        end = time.monotonic() + within
        while time.monotonic() < end:
            if found := test():
                return found
            time.sleep(every)
        return test()

    def reboot(self) -> None:
        docker("restart", "--time", "60", self.id, timeout=180)
        self._booted()

    def close(self) -> None:
        with contextlib.suppress(AssertionError, subprocess.TimeoutExpired):
            docker("rm", "--force", "--volumes", self.id, check=False, timeout=180)


def asking(op: str, /, **args) -> str:
    """The program that asks for that at the socket its argument names. The request is in it, not among its arguments: the host's certificate authorities, one of the stack's options, are longer than one may be."""
    return f"REQUEST = {json.dumps({'v': 1, 'op': op, 'args': args})!r}\n{ASK}"


ASK = r"""
import json, socket, sys
try:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(240)
        s.connect(sys.argv[1])
        s.sendall(REQUEST.encode() + b"\n")
        line = s.makefile("rb").readline()
    print(line.decode() if line else json.dumps({"error": "it hung up", "unreached": True}))
except OSError as e:
    print(json.dumps({"error": str(e), "unreached": True}))
"""

# entered.py's own put(), by the image's client: its two services asked as the driver whose token this container has. Nothing where they keep nothing yet (entered.keeps()).
ENTERS = """
import sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
def _asked(service):
    def ask(home, _as=None, **what):
        try:
            return {"ok": Client(service, timeout=120.0).call("settings", **what)}
        except Error as e:
            return {"error": {"kind": e.kind, "message": e.message}}
    return ask
settings, authentications = _asked("sandbox"), _asked("credentials")
if "settings" in Client("credentials").hello()["ops"]:
    put(None, json.loads(sys.argv[2]))
"""

BUILD = r"""
import base64, io, json, socket, sys, tarfile
out = io.BytesIO()
with tarfile.open(fileobj=out, mode="w") as tar:
    recipe = sys.argv[3].encode()
    entry = tarfile.TarInfo("Dockerfile")
    entry.size = len(recipe)
    tar.addfile(entry, io.BytesIO(recipe))
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(240)
    s.connect(sys.argv[1])
    for line in (sys.argv[2], json.dumps({"in": base64.b64encode(out.getvalue()).decode()}), json.dumps({"in_eof": True})):
        s.sendall(line.encode() + b"\n")
    said = [json.loads(line) for line in s.makefile("rb")]
print(json.dumps(said[-1].get("exit", said[-1])))
"""


# --- the stack's volume (STK-21) ------------------------------------------------------------------------------------------------

def at_home(path: str) -> str:
    """The place in NAME's home at which the sandbox had, until its containers got a home of their own, what it calls `path`: nothing of it is there (STK-21)."""
    return HOME + path.removeprefix(INSIDE)


HOME_STATE, HOME_WORKSPACES, HOME_DATA = map(at_home, (STATE, WORKSPACES, DATA))  # where a version of before stage 5 kept them


def kept(path: str) -> str:
    path = INSIDE + path.removeprefix(HOME) if path.startswith(HOME) else path  # as an earlier version had it, in the home
    [(of, part)] = [(of, part) for of, part in PARTS.items() if path == of or path.startswith(of + "/")]
    return f"{KEPT}/{part}{path[len(of):]}"


def of_itself(at: str) -> bool:
    """Whether what a container has mounted there is what each has as it starts, whoever it is: the account of its uid and the certificate authorities (STK-40, STK-16), in the place of its image's."""
    return at in ("/etc/passwd", "/etc/group") or at.startswith(("/etc/ssl/", "/usr/local/share/ca-certificates"))


def places(host) -> dict:
    """{"<device>:<inode>": the path the sandbox calls it by} of all that is in the volume: a bind mount of it has these of its source, whatever path Docker was told."""
    found = {}
    for of, part in PARTS.items():
        for line in host.sh(f"find {KEPT}/{part} -printf '%D:%i %P\\n' 2>/dev/null; true").splitlines():
            its, _, below = line.partition(" ")
            found[its] = f"{of}/{below}".rstrip("/")
    return found


# --- the stack on it, as the tests ask -------------------------------------------------------------------------------------------

def service_key(host) -> bytes:
    """The stack's service key, as root reads what Docker mounts of it into the sandbox service's container."""
    [source] = [m["Source"] for m in (host.service("sandbox") or {"Mounts": []})["Mounts"] if m["Destination"].endswith("/service.key")] or [None]
    assert source, "SEC-124: the sandbox service's container has no service key mounted"
    return bytes.fromhex(host.sh(f"od -An -v -tx1 {shlex.quote(source)}"))


def token(host, identity: str) -> str:
    """The token of that caller (SVC-29)."""
    return signed(service_key(host), identity)


DRIVER = f"{PROJECT}-sweep-1"  # the container of a driver that is always there (STK-30)


def as_a_driver(host, code: str, *args, timeout: int = 300) -> Done:
    """A Python program as a driver's process runs one: in the container of the sweep, by the image's code (its first argument: the directory of it), with the token and the addresses that this container has. No other service than the sandbox's is reached from the host itself (STK-10). Where the installation has no such
    container, the version before's (migrating.py), whose drivers ran on the host: there, as NAME, by the checkout's code."""
    if host.service("sweep") is None:
        place = shlex.quote(host.checkout)
        return host.run(f"{place}/.venv/bin/python - {place} {shlex.join(map(str, args))}", user=NAME, input=code, timeout=timeout)
    run = shlex.join(["docker", "exec", "-i", DRIVER, "/opt/venv/bin/python", "-", "/opt/claude-sandbox", *map(str, args)])
    host.until(lambda: (host.service("sweep") or {"State": {"Running": False}})["State"]["Running"], 60)  # made anew at this moment, maybe
    return host.run(run, input=code, timeout=timeout)


# A client as any driver's process is one, with the driver's token.
CLIENT = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client
said = {}
for name in sys.argv[2:]:
    try:
        said[name] = Client(name, wait=float(3)).call("ping")
    except Exception as e:
        said[name] = f"{type(e).__name__}: {e}"
print(json.dumps(said))
"""


def pings(host, *names) -> dict:
    """What each service answers a driver's `ping` with."""
    done = as_a_driver(host, CLIENT, *names)
    return json.loads(done.said) if done.status == 0 else dict.fromkeys(names, f"no driver's process runs: {done.said[-500:]}")


def answering(host, within: float = 60) -> None:
    said = {}
    assert host.until(lambda: said.update(pings(host, *PORTS)) or all(v == "pong" for v in said.values()), within, 1), f"SVC-71: not every service answers: {said}"


def images(host) -> dict:
    """{each image of STK-38: its ID}, as the stack's containers run them: a clone's by their names."""
    found = {}
    for name in OF_THE_SANDBOX:
        done = host.run(f"docker image inspect --format '{{{{.Id}}}}' {name}")
        assert done.status == 0, f"STK-38, STK-39: there is no image {name}: {host.docker('image', 'ls', '--format', '{{.Repository}}:{{.Tag}}').split()}"
        found[name] = done.said.strip()
    return found


class Up:
    """The host `h`, whose first use in a test says at once where install.sh has brought no stack up on it: in the test, not in each wait of its."""

    def __init__(self, h):
        self.h, self.looked = h, False

    def __getattr__(self, name):
        if not self.looked:
            self.looked = True
            done = self.h.installed
            assert done.status == 0, f"STK-06: install.sh ended with {done.status}:\n{done.said[-3500:]}"
            assert self.h.ids() and set(self.h.ids()) == set(self.h.services), f"STK-06: install.sh brought up {sorted(self.h.ids())} of the compose file's {self.h.services}"
        return getattr(self.h, name)


# What a container's process finds of itself, for SEC-110 and SEC-107.
CONFINED = """if True:
    import json, os
    status = dict(l.split(":", 1) for l in open("/proc/1/status").read().splitlines())
    def writable(at):
        try:
            with open(os.path.join(at, ".probe"), "w"):
                pass
            os.unlink(os.path.join(at, ".probe"))
            return True
        except OSError:
            return False
    places = [at for at, dirs, _ in os.walk("/") if not at.startswith(("/proc", "/sys", "/dev")) and writable(at)]
    flag = lambda f: open("/proc/sys/net/ipv4/" + f).read().strip()
    ways = [n for n in os.listdir("/proc/sys/net/ipv4/conf") if n not in ("all", "default", "lo")]
    print(json.dumps({"caps": {k: status[k].strip() for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")}, "new": status["NoNewPrivs"].strip(), "uid": status["Uid"].split(),
                      "places": places, "forward": flag("ip_forward"), "filter": {n: max(flag("conf/all/rp_filter"), flag("conf/" + n + "/rp_filter")) for n in ways}}))"""


def confined(host, name: str, writes: list) -> dict:
    """SEC-110, SEC-107: the container, as Docker has it and as its process finds itself, is NAME's with nothing to gain, and writes to /tmp and `writes` alone; Docker's word on it."""
    c = json.loads(host.docker("inspect", "--type", "container", name))[0]
    how = c["HostConfig"]
    assert c["Config"]["User"] == f"{UID}:{GID}" and not how["Privileged"] and how["ReadonlyRootfs"], f"SEC-110: {name}: {c['Config']['User']}, {how['Privileged']}, {how['ReadonlyRootfs']}"
    assert how["CapDrop"] == ["ALL"] and not how["CapAdd"] and not how["Devices"], f"SEC-110: {name}: {how['CapDrop']} {how['CapAdd']} {how['Devices']}"
    assert any(o.startswith("no-new-privileges") and not o.endswith("false") for o in how["SecurityOpt"]) and not any("unconfined" in o for o in how["SecurityOpt"]), f"{name}: {how['SecurityOpt']}"
    assert "host" not in (how["NetworkMode"], how["PidMode"], how["IpcMode"], how["UTSMode"], how["CgroupnsMode"]), f"SEC-110: {name}: a namespace of the host's"
    said = json.loads(host.docker("exec", name, "python3", "-I", "-c", CONFINED))
    assert set(said["caps"].values()) == {"0" * 16} and said["new"] == "1" and set(said["uid"]) == {str(UID)}, f"SEC-110: {name}: {said}"
    assert all(any(p == at or p.startswith(at + "/") for at in ["/tmp", *writes]) for p in said["places"]), f"SEC-110: {name} can write to {said['places']}"
    assert all(at in said["places"] for at in ["/tmp", *writes]), f"SEC-110: {name} cannot write to all of {writes} and /tmp: {said['places']}"
    assert said["forward"] == "0" and said["filter"] and set(said["filter"].values()) == {"1"}, f"SEC-107: {name}: {said}"
    return c
