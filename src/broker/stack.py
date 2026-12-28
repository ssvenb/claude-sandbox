#!/usr/bin/env python3
"""Root's part of the stack (ARCHITECTURE.md › The stack): one Docker Compose project, `claude-sandbox`, from the compose file that
install-host.sh wrote for the one user the broker serves, and from the stack's options, all that this user may say about it (STK-28).

    stack.py up                                      every container of the stack is there and runs, by the options handed over last: root's unit, at boot (STK-03)
    stack.py render TEMPLATE UID GID RANGE           that file, of compose.yml beside this one, on standard output (install-host.sh)
    stack.py make-way                                before Docker is restarted: whether no container runs but the stack's, which are then removed (INST-15,
                                                     INST-151); else exit status 1, and nothing is touched
    stack.py back                                    those that make-way removed, made anew by root's unit; nothing where it removed none

    Stack(uid).up(mounts, environment, without, flags, images, authorities, DRIVER) · .restart(container) · .status() · .token()  the same for the broker, whose caller `uid` is (STK-08)

This is root's code acting for somebody who is not (SEC-108): it goes by root's file alone, which it refuses where anybody but
root could have written it or put it there, takes nothing of its caller but the name of a container in it and the options, each checked (SEC-122), and hands Docker Compose
no variable, file or directory of the user's. What is mounted is the user's, who could put a link in its place: it
is opened as the broker opens a mount's source (mounts.py), and what was opened is mounted under STAGE, the only places the file
names (SEC-109). It lies in the stack's volume (STK-21), one of Docker's, which is made here and never named to Docker Compose; what is mounted to be read
alone is not: root's own (KEPT), and the options' mounts, which are where they say. They stay there: Docker finds them as it starts a container again that crashed. One path it names as it is, BROKER, which is
root's: that nobody else can write on the way to it is looked at each time.

What root keeps of the stack is in KEPT/<uid>, which root alone can enter (STK-29): the service key, made here, and the tokens made from it; the options in `options.json`, and by themselves the environment
file, the host's authorities, the account of the containers' user and what the sign-in is handed. Each of these but `options.json` is mounted, a secret, into the containers that the file gives it to (SEC-124). What of the options Docker Compose is to know goes into a file beside root's, STAGE/options.yml:

    without        drivers, whose containers are not there (INST-26)
    DRIVER         called after the driver that is published (`published` in its manifest): how it is reached: {address, port, names, demo_ports}, its published container at that address
                   and port, and with `demo_ports` at DEMO_PORTS too, `names` what else it is called; or {sign_in: {host, port, domain, flags, names, client_id, client_secret,
                   cookie_secret, tls_cert?, tls_key?}}, the sign-in in front of that container and alone published (STK-10)
    mounts         [{path, source, write}]: what the user's executor has mounted (USR-20)
    environment    the environment file's text (INST-88)
    images         {image: its digest}: what each of the stack's images is to be, fetched from the one registry that the file names where the machine does not have it (STK-05); none for a clone's,
                   which were built here
    authorities    the certificate authorities that the host trusts, as a bundle: what each container from the sandbox's own images and the sign-in check a server against (STK-16)
    flags          [[flag, value]]: those of install.sh's of the last run, as they were given: told again by `status` and to the driver that is published, and used for nothing else (INST-161)

Which containers a driver has it says in its manifest (CMP-14): `render` reads those of the drivers beside the template (drivers/*/driver.json) and writes them into the file, by the few
fields that of_a_driver() knows and no other, and in one line of it what up() has to know of them (DRIVERS). Where the stack runs no manifest is read.

An address that is not there as the machine boots (STK-31) leaves the published container out until it is: up() notes that under STAGE (WAITS), and the broker, which runs as long as the stack does,
calls follow(), which brings that one container up once the address is there.

Docker Compose finds the stack's containers by their labels, which another's container may have from its image. So whose one is goes by its name too,
and what has the project's label alone is removed before Compose changes anything: beside it Compose may end with a service down and status 0 (SEC-121).

The standard library and common.host, which uses that alone: root runs its own copy of these with `python3 -I`."""
from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import pwd
import re
import secrets
import socket
import ssl
import stat
import subprocess
import sys
import time
from types import MappingProxyType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # root's copies beside it, common.host's too
sys.path.append(os.path.dirname(sys.path[0]))  # in a checkout: src, for common.host
from common.host import get_logger  # noqa: E402
from mounts import Missing, bind, make, open_users, unbind, within  # noqa: E402
from sandbox_api import BLOCK, HOME, OF_PROJECT, OWNER, PROJECT, RUNS_IMAGE, SERVICES, DockerFailed, Refused, in_volume, volume_name  # noqa: E402

log = get_logger("stack")

FILE = "/etc/claude-sandbox/compose.yml"
STAGE = "/run/claude-sandbox-stack"
BROKER = "/run/claude-sandbox"  # the directory of the Docker broker's socket, which the sandbox service has mounted (SEC-111)
UNIT = "claude-sandbox-stack.service"  # root's, which brings the stack up (STK-03)
DOWN = "containers.down"  # under STAGE, and so for as long as the machine runs: make_way() removed them, and back() has not brought them back
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
DRIVERS = re.compile(r"^x-claude-sandbox-drivers: (\{.*\})$", re.M)  # what the file says of the drivers it has: JSON, of_the_drivers()
REGISTRY = re.compile(r"^x-claude-sandbox-registry:\s*(\S+)\s*$", re.M)  # where the images are that a digest is given of (STK-05)
CODE = "/opt/claude-sandbox"  # the sandbox's code in its own images
DRIVERS_IMAGE = "claude-sandbox-drivers"  # what a driver's container runs that has no image of its driver's own (STK-38)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
WORD = re.compile(r"[a-z][a-z0-9-]{0,40}")  # a driver's, a container's, a network's name
KEPT = "/var/lib/claude-sandbox"  # what root keeps of the stack, in a directory for each uid
OPTIONS, ENVIRONMENT, KEY = "options.json", "environment", "service.key"
TOKENS = {"driver": "driver.token", "executor": "executor.token"}  # by the identity whose each is (SVC-29)
NO_OPTIONS = "the stack's options were never handed over, so no container of it is started: run ./install.sh"  # STK-27
EXECUTOR = "user-executor"  # the container that has the options' mounts (USR-20)
OPTIONAL = "mount-"  # what they are called under STAGE, and a digest of their path
# What no option has mounted, whole or in part: the place of the sandbox's state in the home, where the containers have their keys, and the directories of the broker's sockets.
STATE = ".local/state/claude-sandbox"
SOCKETS = (BROKER, "/run/claude-sandbox-host")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=[^\0\r]*")  # a line of the environment file (INST-88)
LOG = "CLAUDE_SANDBOX_LOG"
DEMO_PORTS = range(17840, 17872)  # in the published container the same
WAITS = "published.waits"  # under STAGE: the published container is left out until its address is there (STK-31)
HOST_NAME = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?")
GIVEN = ("settings", "certificate", "key", "authorities")
OURS = ("UID", "GID", "BESIDE")  # what the template has besides the networks' blocks, each as @NAME@: its user's IDs, and the containers that are no service's
PASSWD, TRUSTED = "passwd", "authorities.crt"  # what each container from the sandbox's own images is handed of itself (STK-40, STK-16)
SIGN_IN = "sign-in"  # in KEPT/<uid>: what the sign-in's container has mounted, each of GIVEN
HANDED = f"{SIGN_IN}."  # and under STAGE
ALWAYS = ("mounts", "environment", "without", "images", "authorities", "flags")  # the options that each stack has; the published driver's, called after it, one with that alone
SECRETS = ("client_id", "client_secret", "cookie_secret", "tls_cert", "tls_key")  # of the option's `sign_in`: kept in those files alone
# What may go on to oauth2-proxy: `--NAME=VALUE` of these, `--NAME` alone of the switches. None says who may sign in, or where a request goes.
SWITCHES = ("reverse-proxy", "request-logging", "auth-logging", "standard-logging", "silence-ping-logging")
MAY_SAY = ("cookie-expire", "cookie-refresh", "prompt", "banner", "footer", *SWITCHES)
PROXIES = tuple(n for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY") for n in (name, name.lower()))  # what the sign-in has of the environment file
FLAGS = ("--skip", "--env", "--mount")  # INST-161: install.sh's own that hold for as long as they are given; a driver's are in the file
LONG, MANY, BIG, BUNDLE = 4096, 200, 1 << 18, 4 << 20  # characters of a value, values of a list, bytes of a certificate's or a key's file and of the authorities, at most
FETCH = 600  # seconds an image may take to be fetched
# Run in the runs' image, as the user: of each path whether the image has something of its own there. An empty directory is none (SEC-122).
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

def render(template, uid, gid, within, drivers=None):
    """The compose file of `template` for the user of these IDs, with the containers of the drivers whose folders are in `drivers`; its networks' blocks of
    addresses are the last of the range `within`, the services' the very last, whose first ones the broker gives the runs' networks."""
    if int(uid) == 0:
        raise Refused("the stack is an ordinary user's, not root's")
    lines = [line for line in template.splitlines(keepends=True) if not line.lstrip().startswith("#")]
    text, its = with_drivers("".join(lines), manifests(drivers))
    last = ipaddress.ip_network(within).broadcast_address
    beside = [n for n in containers_of(text) if n not in SERVICES]
    values = {**dict(zip(OURS, (str(int(uid)), str(int(gid)), ",".join(beside)))),
              **{name.upper(): str(ipaddress.ip_network(f"{last - (n << 32 - BLOCK)}/{BLOCK}", strict=False)) for n, name in enumerate(("services", *its))}}
    return "# install-host.sh's: written anew each time it runs.\n" + re.sub(rf"@({'|'.join(values)})@", lambda m: values[m[1]], text)


def containers_of(text):
    """The names of the containers in a compose file's text, or its template's."""
    return re.findall(r"^  ([a-z0-9-]+):", text[text.index("\nservices:\n"):].split("\nnetworks:\n")[0], re.M)


# --- the drivers' containers (CMP-14) ----------------------------------------------------------------------

def manifests(folder):
    """{driver: its manifest} of each in that folder that has a container."""
    found = {}
    for name in sorted(os.listdir(folder)) if folder and os.path.isdir(folder) else ():
        file = os.path.join(folder, name, "driver.json")
        if os.path.isfile(file):
            with open(file, encoding="utf-8") as f:
                its = json.load(f)
            if its.get("containers"):
                found[name] = its
    return found


def with_drivers(text, its):
    """(the file's text with these drivers' containers and networks in it, and what of them is told in the line DRIVERS; the names of those networks, in their order)."""
    each_has_its_own(text, its)
    services = "".join(of_a_driver(name, one) for name, one in its.items())
    networks = {n: how for one in its.values() for n, how in one.get("networks", {}).items()}
    if wrong := [n for n, how in networks.items() if not WORD.fullmatch(n) or not isinstance(how, dict) or set(how) - {"isolated"}]:
        raise Refused(f"a driver's manifest: networks: {wrong[0]}: each is a name and {{\"isolated\": true}} or {{}}")
    end = text.index("\nnetworks:\n") + 1
    text = text[:end] + services + text[end:].rstrip("\n") + "\n" + "".join(
        f"  {n}:\n    labels: {{claude-sandbox.owner: \"@UID@\"}}\n" + ("    internal: true\n    driver_opts: *isolated\n" if how.get("isolated") else "")
        + f"    ipam: {{config: [{{subnet: \"@{n.upper()}@\"}}]}}\n" for n, how in networks.items())
    return VERSION.sub(lambda m: f"{m[0]}\nx-claude-sandbox-drivers: {json.dumps(of_the_drivers(its))}", text, count=1), list(networks)


def each_has_its_own(text, its):
    """Refused where a driver's container or network has the name of another driver's or of the template's own, `text` (SEC-146): the later would take the place of the other in the file."""
    for kind, taken in (("containers", containers_of(text)), ("networks", re.findall(r"^  ([a-z0-9-]+):", text.split("\nnetworks:\n")[1], re.M))):
        whose = {}
        for driver, one in its.items():
            for n in one.get(kind, {}):
                where = f"drivers/{driver}/driver.json"
                if n in taken:
                    raise Refused(f"{where}: {kind}: {n}: the stack has one of that name itself")
                if kind == "networks" and n.upper() in OURS:
                    raise Refused(f"{where}: {kind}: {n}: @{n.upper()}@ is something else in the template, and a network's block of addresses is put in by its name")
                if n in whose:
                    raise Refused(f"{kind}: {n}: {whose[n]} and {where} both declare it: each has its own")
                whose[n] = where


def of_the_drivers(its):
    """What up() goes by of the drivers with these manifests: the containers of each, the flags of install.sh that hold, and the one that is published, `published` of its manifest."""
    shown = [{"driver": name, **one["published"]} for name, one in its.items() if "published" in one]
    if len(shown) > 1:
        raise Refused(f"drivers/{shown[0]['driver']}/driver.json and drivers/{shown[1]['driver']}/driver.json are both published: one is")
    for name, one in its.items():
        keeps_apart(name, one)
    return {"containers": {name: list(one["containers"]) for name, one in its.items()}, "published": shown[0] if shown else None,
            "flags": [f["name"] for one in its.values() for f in one.get("flags", []) if f.get("option")]}


def keeps_apart(driver, manifest):
    """Refused where a driver's containers share a network that they are not to (STK-14, SEC-146): what runs an image of the driver's own never shares one with the services;
    a network that two of them share leads nowhere; and of the published driver nobody reaches the server but its driver's program and the sign-in, nor the program but the server.
    And where another container than that sign-in's is handed what is the sign-in's alone (SEC-124)."""
    containers, networks = manifest["containers"], manifest.get("networks", {})
    on = {name: set(c.get("networks", ["services"])) for name, c in containers.items()}

    def wrong(name, why):
        return Refused(f"drivers/{driver}/driver.json: containers: {name}: networks: {json.dumps(containers[name].get('networks'))}: {why}")
    for name, c in containers.items():
        if "image" in c and "services" in on[name]:
            raise wrong(name, "one of an image of the driver's own is on no network of the services'")
    shared, sign_in = {n for n in networks if sum(n in its for its in on.values()) > 1}, None
    if (shown := manifest.get("published")) is not None:
        def named(where, there, what):
            """The name at that place of `published`, one of `there`."""
            n = shown
            for part in where.split(": "):
                n = n.get(part) if isinstance(n, dict) else None
            if not isinstance(n, str) or n not in there:
                raise Refused(f"drivers/{driver}/driver.json: published: {where}: {json.dumps(n)}: it is one of the manifest's own {what} ({', '.join(sorted(there))})")
            return n
        asks, front, sign_in = (named(where, containers, "containers") for where in ("asks", "container", "signIn: container"))
        reached, signed = (named(where, networks, "networks") for where in ("network", "signIn: network"))
        shared |= {signed}  # with a sign-in the published container is on it too
        between = on[asks] - {"services"}
        if len(between) != 1:
            raise wrong(asks, "the published driver's program is on the services' network and on one that it shares with its server alone")
        for where, n in (("network", reached), ("signIn: network", signed)):
            if n in between:
                raise Refused(f"drivers/{driver}/driver.json: published: {where}: {n}: that one is between the driver's program and its server alone")
        if signed == reached:
            raise Refused(f"drivers/{driver}/driver.json: published: signIn: network: {signed}: the server is published at that one, so the sign-in shares another with it")
        wanted = ((asks, {"services", *between}), (front, between), (sign_in, {reached, signed}))
        for name, its in wanted:
            if on[name] != its:
                raise wrong(name, f"the published driver's {name} is on {', '.join(sorted(its))} and on no other")
        for name in on.keys() - {asks, front, sign_in}:
            if on[name] & (between | {reached, signed}):
                raise wrong(name, "that one is between the published driver's own containers alone")
    for name, c in containers.items():
        if name != sign_in and (its := [what for what in c.get("handed", {}) if what != "authorities"]):
            raise Refused(f"drivers/{driver}/driver.json: containers: {name}: handed: {its[0]}: that is for the sign-in of the published driver alone")
    for n in sorted(shared):
        if not networks[n].get("isolated"):
            raise Refused(f"drivers/{driver}/driver.json: networks: {n}: containers share it, so it is to be isolated")


def of_a_driver(driver, manifest):
    """A driver's containers as the file has them. Each field is one of these, so none opens a container (STK-14):

        command     its program, a path in the driver's folder, and its arguments; of an image of the driver's own what that starts with
        image       the web server's (STK-38), or one of a registry's by its digest; without it the drivers', and then it asks the services as the driver it is
        networks    those it is on: `services`, and its driver's own. On one of these it asks for others by a container's name
        relay       it is put on the networks of what a run serves (NET-03)
        asked       what is run in it to see whether it is ready
        after       the containers it starts after
        environment, handed    of an image of the driver's own: its variables, and at which paths the files are that root hands it: {name of GIVEN: path}
        recipe, takes          of the image: nothing of the container's (stack.py of the runtime's)"""
    said, own = [], set(manifest.get("networks", {}))
    for name, c in manifest["containers"].items():
        def no(why, name=name):
            return Refused(f"drivers/{driver}/driver.json: containers: {name}: {why}")
        if not WORD.fullmatch(name) or not isinstance(c, dict):
            raise no("not a container's name and what it is")
        if other := set(c) - {"command", "image", "networks", "relay", "asked", "after", "environment", "handed", "recipe", "takes"}:
            raise no(f"there is no field {sorted(other)[0]}")
        texts = [*c.get("command", []), *c.get("asked", []), *c.get("after", []), *c.get("environment", {}).values(), *c.get("handed", {}).values()]
        if not all(isinstance(x, str) and x.isprintable() for x in (*texts, *c.get("environment", {}))):
            raise no("a word of it is no line of text")
        networks, image, mounted = c.get("networks", ["services"]), c.get("image"), variable(name)
        if not networks or set(networks) - {"services", *own}:
            raise no(f"networks: each is `services` or one of the driver's own ({', '.join(sorted(own))})")
        labels = {"claude-sandbox.owner": "@UID@", **({"claude-sandbox.kind": "relay", "claude-sandbox.service": "relay"} if c.get("relay") else {})}
        if image is None:
            program, *more = c.get("command") or [""]
            if not program or program.startswith("/") or ".." in program.split("/") or {"environment", "handed", "asked"} & set(c):
                raise no("one of the drivers' image has a program of the driver's folder as its command, and no variables, files or health check of its own")
            labels["claude-sandbox.mounted"] = f"${{{mounted}:-}}"
            is_ = {"image": DRIVERS_IMAGE, "environment": "*asks", "command": ["/opt/venv/bin/python", f"{CODE}/drivers/{driver}/{program}", *more], "healthcheck": "*connected", "volumes": "*drivers"}
        else:
            if not isinstance(image, str) or not re.fullmatch(rf"{PROJECT}-[a-z-]+|[a-z0-9./-]+:[A-Za-z0-9_.-]+@sha256:[0-9a-f]{{64}}", image):
                raise no("image: one of the sandbox's own, or a registry's by its digest")
            if set(c.get("handed", {})) - set(GIVEN):
                raise no(f"handed: root hands {', '.join(GIVEN)} alone")
            if c.get("handed"):
                labels["claude-sandbox.mounted"] = f"${{{mounted}:-}}"
            is_ = {"image": image, **({"environment": c["environment"]} if c.get("environment") else {}), **({"command": c["command"]} if c.get("command") else {}),
                   **({"healthcheck": f"{{<<: *asked, test: {json.dumps(['CMD', *c['asked']])}}}"} if c.get("asked") else {}),
                   **({"extra_hosts": ["host.docker.internal:host-gateway"],  # NET-09: what it trusts may be a proxy of the host's
                       "volumes": [{"type": "bind", "source": f"{STAGE}/{HANDED}{what}", "target": at, "read_only": True, "bind": {"create_host_path": False}} for what, at in c["handed"].items()]}
                      if c.get("handed") else {})}
        is_ |= {"labels": labels, "networks": networks, **({"depends_on": c["after"]} if c.get("after") else {}), **({"dns_opt": "*alone"} if own & set(networks) else {}),
                "logging": {"driver": "journald", "options": {"tag": f"{PROJECT}-{name}"}}}
        said.append(f"  {name}:\n    <<: *container\n" + "".join(f"    {key}: {value if isinstance(value, str) and value[:1] in '*{' else json.dumps(value)}\n" for key, value in is_.items()) + "\n")
    return "".join(said)


# --- the stack -------------------------------------------------------------------------------------------

class Stack:
    """The stack of the compose file `file`, for its user, who is to be `uid` where that is given. `owner`, `top`, `binding`, `broker` and `home` are the
    tests': who root is, from which directory on the way to what is root's must be, whether anything is mounted, and what stands for BROKER and for the user's home."""

    def __init__(self, uid=None, file=FILE, stage=STAGE, docker="docker", owner=0, top="/", binding=True, broker=BROKER, kept=KEPT, home=None):
        self.uid, self.file, self.stage_dir, self.docker, self.broker, self.kept = uid, file, stage, docker, broker, kept
        self.owner, self.top, self.binding, self.home = owner, top, binding, home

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
        text = self.text()
        found, drivers, registry = VERSION.search(text), DRIVERS.search(text), REGISTRY.search(text)
        config = json.loads(self.compose("config", "--format", "json").replace("$$", "$"))  # which writes each `$` as a file has it
        users = {str(s.get("user", "")).partition(":")[0] for s in config["services"].values()}
        if len(users) != 1 or not re.fullmatch(r"[1-9][0-9]*", user := users.pop()):
            raise Refused(f"{self.file} is of no ordinary user: run install-host.sh again")
        if self.uid is not None and int(user) != self.uid:
            raise Refused(f"{self.file} is another user's stack")
        config["drivers"] = json.loads(drivers[1]) if drivers else of_the_drivers({})
        config["registry"] = registry[1] if registry else ""
        return int(found[1]) if found else None, config, int(user)

    # docker
    def env(self, said):
        """What Docker Compose is started with, `said` among it (mount): nothing of a caller's."""
        return {"PATH": os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"), "HOME": os.environ.get("HOME", "/root"),
                "LANG": "C.UTF-8", "DOCKER_CLI_HINTS": "false", **said}

    def run(self, argv, said=MappingProxyType({}), wait=WAIT):
        try:
            done = subprocess.run([self.docker, *argv], env=self.env(said), cwd="/", stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, errors="replace", timeout=wait, check=False)
        except subprocess.TimeoutExpired:
            raise DockerFailed(f"docker {argv[0]} took more than {wait} s") from None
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

    def stranded(self):
        """The stack's own containers that Docker starts no more: down as a network went that they were on, a run's that is over (the broker has each member leave first, but one may be
        starting just then). Compose makes others in their place, with which nothing is lost."""
        down = {c["Id"]: (c, ids) for c in self.containers()[0].values() if not c["State"]["Running"]
                and (ids := {n["NetworkID"] for n in ((c.get("NetworkSettings") or {}).get("Networks") or {}).values() if n.get("NetworkID")})}
        there = set(self.run(["network", "ls", "--quiet", "--no-trunc"]).split()) if down else set()
        return [c for c, ids in down.values() if ids - there]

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

    def keep(self, config, user, options):
        """Theirs from now on, in place of those there were."""
        for path in (self.kept, os.path.join(self.kept, str(user))):
            with contextlib.suppress(FileExistsError):
                os.makedirs(path, mode=0o700)
        shown = config["drivers"]["published"] or {}
        sign_in, files = reached(config, options).get("sign_in"), {}
        told = {name: value for name, value in options.items() if name != "environment"}
        if sign_in:
            files, told[shown["driver"]] = handed(sign_in, shown, options["authorities"]), {"sign_in": {k: v for k, v in sign_in.items() if k not in SECRETS}}
        folder = self.kept_dir(user)
        try:
            os.fchmod(folder, 0o700)
            if sign_in:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(SIGN_IN, 0o700, dir_fd=folder)
            else:
                for name in GIVEN:
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(f"{SIGN_IN}/{name}", dir_fd=folder)
            for name, data in files.items():
                self.write(folder, f"{SIGN_IN}/{name}", data, user)
            self.write(folder, PASSWD, account(user, config).encode(), user)
            self.write(folder, TRUSTED, options["authorities"].encode("utf-8", "surrogateescape"), user)
            self.write(folder, ENVIRONMENT, options["environment"].encode("utf-8", "surrogateescape"), user)
            self.write(folder, OPTIONS, json.dumps(told).encode())
        finally:
            os.close(folder)

    @staticmethod
    def write(folder, name, data, user=None):
        """The file `name` in the directory open as `folder`, in place of the one there: a secret of that user's to read alone, or root's own."""
        new = f"{name}.new"
        with contextlib.suppress(FileNotFoundError):  # one that was cut short
            os.unlink(new, dir_fd=folder)
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=folder), "wb") as f:
            f.write(data)
            if user is not None:
                os.fchown(f.fileno(), user, -1)
                os.fchmod(f.fileno(), 0o400)
        os.replace(new, name, src_dir_fd=folder, dst_dir_fd=folder)

    def home_of(self, user):
        """The user's own home directory, which the executor alone has something of (USR-20)."""
        try:
            return self.home or os.path.normpath(pwd.getpwuid(user).pw_dir)
        except KeyError:
            raise Refused(f"there is no user of the ID {user}, whose stack {self.file} is: run install-host.sh again") from None

    # the keys (STK-29)
    def keys(self, user):
        """SVC-29, SEC-99: the service key, made where there is none, and of each of TOKENS the token made from it, unless it is there."""
        def there(name):
            with contextlib.suppress(FileNotFoundError), open(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder), "rb") as f:
                return f.read()
        folder = self.kept_dir(user)
        try:
            if not (key := there(KEY)):
                key = secrets.token_bytes(32)
                self.write(folder, KEY, key, user)
            for identity, name in TOKENS.items():
                token = f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}".encode()
                if there(name) != token:
                    self.write(folder, name, token, user)
        finally:
            os.close(folder)

    def token(self):
        """SEC-125: the driver's token, for the broker's caller, who is NAME by the kernel's word."""
        with open(self.kept_file(TOKENS["driver"], self.uid), encoding="ascii") as f:
            return f.read()

    def checked(self, given, config, user):
        """SEC-122: the options to go by from now on, or Refused naming the one that is not to be; nothing is changed. They come together, but for
        the published driver's, which a stack without that has none of."""
        home = self.home_of(user)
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
        there, shown = config["drivers"]["containers"], config["drivers"]["published"] or {"driver": ""}
        for name in given["without"] or ():
            if not isinstance(name, str) or name not in there:
                raise Refused(f"the option without: {name!r} is no driver that has a container ({', '.join(sorted(there))})")
        for image, digest in (given["images"] or {}).items():
            if image not in of_the_registry(config):
                raise Refused(f"the option images: {image!r} is none of the stack's that a registry has ({', '.join(of_the_registry(config))})")
            if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
                raise Refused(f"the option images: {image}: {digest!r} is no digest, sha256:…")
        if (bundle := given["authorities"]) is not None and ("\0" in bundle or bundle and not _encodes(bundle) or len(bundle) > BUNDLE):
            raise Refused(f"the option authorities: not a bundle of certificates of {BUNDLE >> 20} MiB at most")
        name = shown["driver"]
        if other := next((n for n in given if n not in (*ALWAYS, name)), None):
            raise Refused(f"there is no option {other}")
        out = not name or name in (given["without"] or ())
        if (its := given.get(name)) is not None:
            if why := unfit_reached(its, {port for _, _, port in ports(config)}):
                raise Refused(f"the option {name}: {why[0]}: {why[1]}")
            if "address" in its and not is_there(its["address"]):
                raise Refused(f"the option {name}: address: {its['address']} is no address of this machine's")
        if why := unfit_flags(given["flags"] or [], (*FLAGS, *config["drivers"]["flags"])):
            raise Refused(f"the option flags: {why}")
        if missing := next((n for n in (*ALWAYS, *(() if out else (name,))) if given.get(n) is None), None):
            raise Refused(f"the option {missing} is missing: the stack's options are handed over together")
        return {n: value for n, value in given.items() if not (n == name and out)}

    def fetched(self, config, options):
        """STK-05: each image that a digest is given of, and the sign-in's, there, fetched from its registry where it is not; DockerFailed naming the first that cannot be. The first
        ones by what they are called there, {image: that}: no name leads to another yet."""
        by_digest = {image: f"{config['registry']}/{image}@{digest}" for image, digest in options["images"].items()}
        for ref in (*by_digest.values(), *([config["services"][sign_in_of(config)]["image"]] if "sign_in" in reached(config, options) else [])):
            if not self.has_image(ref):
                try:
                    self.run(["pull", "--quiet", ref], wait=FETCH)
                except DockerFailed as e:
                    raise DockerFailed(f"the image {ref} cannot be fetched: {e}") from None
        return by_digest

    def has_image(self, image):
        try:
            return bool(self.run(["image", "inspect", "--format", "{{.Id}}", image]))
        except DockerFailed:
            return False

    def images_own(self, image, paths, user):
        """Those of the paths at which the runs' image, `image`, which the executor runs, has something of its own. The image is the user's to build: what it says keeps nobody but them from a mistake."""
        try:
            has = json.loads(self.run(["run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pull", "never",
                                       "--user", f"{user}:{user}", "--entrypoint", "/usr/bin/python3", image, "-I", "-c", HAS, *paths]))
            return [p for p, there in zip(paths, has, strict=True) if there is not False]
        except (ValueError, TypeError):
            raise DockerFailed(f"the image {RUNS_IMAGE} does not say what it holds: run ./install.sh") from None
        except DockerFailed as e:
            raise self.without_image(e) from None

    @staticmethod
    def without_image(e):
        lacking = re.search(r"No such image: ([\w./@-]+)", str(e))
        return DockerFailed(f"there is no image {lacking[1]} yet: run ./install.sh") if lacking else e

    @staticmethod
    def option_opened(m, user, home):
        if why := unfit(m["path"], home) or unfit(m["source"], home):
            raise Refused(f"the option mounts: {m['path']!r}: {why}")
        try:
            return open_users(m["source"], user, m["write"])
        except Refused as e:
            raise Refused(f"the option mounts: {m['path']!r}: {e}") from None

    @staticmethod
    def has_mount(m, user):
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
        """`config` with the options in it, the containers that they leave out gone, and as a file for Docker Compose: its path."""
        services, its, shown = config["services"], reached(config, options), config["drivers"]["published"]
        mounts = [{"type": "bind", "source": f"{STAGE}/{OPTIONAL}{hashlib.sha256(m['path'].encode()).hexdigest()[:24]}", "target": m["path"], "read_only": not m["write"],
                   "bind": {"create_host_path": False}} for m in options["mounts"] if self.has_mount(m, user)]
        more = {EXECUTOR: {"volumes": mounts, "environment": {"HOME": self.home_of(user)}}, **dict.fromkeys(left_out(config, options) & set(services))}
        if its:
            asks, front, at = shown["asks"], shown["container"], shown["signIn"]
            more[asks] = {"command": [*services[asks]["command"], *arguments(its, shown["arguments"]), f"--installed-with={json.dumps(options.get('flags') or [])}", *(["--from-archive"] if options["images"] else [])]}
            more[front] = {"networks": {at["network"] if "sign_in" in its else shown["network"]: {}}}
            if sign_in := its.get("sign_in"):
                more[asks]["environment"] = {"SANDBOX_WEB_SUBDOMAINS": "1"}
                more[at["container"]] = {"command": [*services[at["container"]]["command"], *sign_in["flags"]], "environment": self.proxies(user), "ports": [published(None, sign_in["port"], at["port"])]}
            else:
                more[front]["ports"] = [published(its["address"], its["port"], shown["port"]), *(published(its["address"], p, p) for p in (DEMO_PORTS if its["demo_ports"] else ()))]
        for name, own in more.items():
            if own is None:
                del services[name]
                continue
            for key in ("volumes", "ports"):
                if key in own:
                    services[name][key] = [*(services[name].get(key) or []), *own[key]]
        anew = set()
        if not options["authorities"]:  # the host has no store: Debian's hold, which the image has at that place (STK-16)
            for name, its in services.items():
                kept = [v for v in its.get("volumes") or [] if v.get("source") != f"{STAGE}/{TRUSTED}"]
                if len(kept) != len(its.get("volumes") or []):
                    its["volumes"], more[name] = kept, {**(more.get(name) or {}), "volumes": kept}
                    anew.add(name)
        file = os.path.join(self.stage_dir, "options.yml")
        with open(file, "w", encoding="utf-8") as f:  # JSON is YAML; Compose takes a `$` for a variable's, `!reset` has a container of the file before it be none, `!override` a list of it
            f.write("{\"services\": {" + ", ".join(f"{json.dumps(name)}: " + ("!reset null" if own is None else "{" + ", ".join(
                f"{json.dumps(key)}: " + ("!override " if key == "volumes" and name in anew else "") + json.dumps(value, ensure_ascii=False).replace("$", "$$") for key, value in own.items()) + "}")
                                                   for name, own in more.items()) + "}}")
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
            os.fchmod(fd, 0o700)  # the service key is among what is mounted there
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
        optional, home, gid = {m["path"]: m for m in options["mounts"]}, self.home_of(user), int(config["services"][EXECUTOR]["user"].partition(":")[2])
        opened, are, said, volume = {}, {}, {LOG: self.log_level(user)}, self.volume(user)
        try:
            for service in services:
                its = []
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
                    if m.get("read_only"):
                        opened[name] = self.kept_file(name, user)
                    elif place := in_volume(os.path.relpath(m["target"], HOME)):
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

    def kept_file(self, name, user):
        """A file that root keeps, by its name under STAGE, opened."""
        if (folder := self.kept_dir(user)) is None:
            raise Refused(NO_OPTIONS)
        try:
            return os.open(name.replace(HANDED, f"{SIGN_IN}/"), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
        except FileNotFoundError:
            raise Refused(f"{name} is missing among what root keeps of the stack: run ./install.sh") from None
        finally:
            os.close(folder)

    def variables(self, user):
        """The environment file's, {name: value}, in bytes."""
        with open(self.kept_file(ENVIRONMENT, user), "rb") as f:
            return dict(line.split(b"=", 1) for line in f.read().split(b"\n") if b"=" in line)

    def log_level(self, user):
        """`debug` where the environment file asks for debug lines (LOG-12), else nothing: but for the sign-in's proxies, no other word of the user's reaches a container's
        definition from there (INST-95)."""
        return "debug" if self.variables(user).get(LOG.encode()) == b"debug" else ""

    def proxies(self, user):
        """What the sign-in has of the environment file, which oauth2-proxy takes from its environment alone."""
        return {name: value.decode(errors="replace") for name in PROXIES if (value := self.variables(user).get(name.encode())) is not None}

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
        """Those the stack is to go by; Refused where there are none yet (STK-27), or not all: those of root's program of before."""
        if (options := self.options(user)) is None or not {"images", "authorities"} <= set(options):
            raise Refused(NO_OPTIONS)
        return options

    def up(self, /, mounts=None, environment=None, without=None, flags=None, images=None, authorities=None, **of_drivers):
        """STK-06, STK-08: every container of the stack there and running, one whose image, definition, log level or mounts are others made anew. With
        options, by these from now on; without, by those it has, and then fetching nothing: a sign-in without its image and a published container without its address are left out (STK-31)."""
        given = {"mounts": mounts, "environment": environment, "without": without, "flags": flags, "images": images, "authorities": authorities, **of_drivers}
        with self.alone():
            _, config, user = self.read()
            if any(v is not None for v in given.values()):
                options = self.checked(given, config, user)
                fetched, paths = self.fetched(config, options), [m["path"] for m in options["mounts"]]
                if paths and (own := self.images_own(fetched.get(RUNS_IMAGE, RUNS_IMAGE), paths, user)):
                    raise Refused(f"the option mounts: {own[0]!r}: the image has something of its own there")
                for image, ref in fetched.items():  # from here on what its name leads to, by which the file, the sandbox service and the broker have it
                    self.run(["tag", ref, image])
                self.keep(config, user, options)
            options = self.its_options(user)
            self.keys(user)
            file = self.with_options(config, options, user)
            missing = self.missing(config, options)
            services = [name for name in config["services"] if name not in missing]
            said = self.mount(config, user, services, options)
            self.cleared()
            self.rid(self.stranded)
            running = {name: c for name, c in self.containers()[0].items() if c["State"]["Running"]}
            ours = {port for c in running.values() for port in published_by(c)}  # one that moves from one container of the stack to another is not taken
            for service, address, port in ports(config):
                if service in services and service not in running and port not in ours and in_use(address, port):
                    raise DockerFailed(taken(address, port, service))
            self.start(config, file, said, "--remove-orphans", *(services if missing else ()))
            self.waits(config, options, bool(missing) and config["drivers"]["published"]["container"] in missing)
            wanted = {os.path.basename(v["source"]) for name in services for v in config["services"][name].get("volumes") or []}
            for name in os.listdir(self.stage_dir):
                if name.startswith((OPTIONAL, HANDED)) and name not in wanted:
                    self.drop(os.path.join(self.stage_dir, name))

    def missing(self, config, options):
        """The containers that cannot be there as things are, each of which every other goes on without."""
        found, its = set(), reached(config, options)
        if "address" in its and not is_there(its["address"]):
            found.add(config["drivers"]["published"]["container"])
        if "sign_in" in its and not self.has_image(image := config["services"][name := sign_in_of(config)]["image"]):
            log.warning(f"the {name} container is left out, and with it every way to the web UI: its image {image} is gone. Run ./install.sh again as the last time, which has it fetched.")
            found.add(name)
        return found

    def waits(self, config, options, waiting):
        """STK-31: noted for the broker, which calls up() again; said once."""
        note, name = os.path.join(self.stage_dir, WAITS), (config["drivers"]["published"] or {}).get("container")
        if waiting and not os.path.exists(note):
            log.warning(f"the {name} container is left out: {reached(config, options)['address']}, at which the web UI is published, is no address of this machine yet. It is tried again until it is.")
            with open(note, "w"):
                pass
        elif not waiting and os.path.exists(note):
            log.info(f"the {name} container is there: its address has come up")
            os.unlink(note)

    def follow(self):
        """STK-31: the published container brought up, where it is still to come (waits) and its address is there now; whether it was. No other container is touched: one whose mounts are others by
        now is up()'s to make anew, when somebody asks for it. Those that make_way() removed stay away until back()."""
        if not os.path.exists(os.path.join(self.stage_dir, WAITS)):
            return False
        with self.alone():
            _, config, user = self.read()
            options = self.its_options(user)
            if os.path.exists(os.path.join(self.stage_dir, DOWN)) or not is_there(reached(config, options).get("address", "")):
                return False
            file = self.with_options(config, options, user)
            name = config["drivers"]["published"]["container"]
            said = self.mount(config, user, [name], options)
            self.cleared()
            self.start(config, file, said, "--no-deps", name)
            self.waits(config, options, False)
            return True

    def restart(self, container):
        """STK-08: that container made anew, and no other touched."""
        with self.alone():
            _, config, user = self.read()
            options = self.its_options(user)
            file = self.with_options(config, options, user)
            if container not in config["services"]:
                raise Refused(f"the stack has no container {container!r} (it has: {', '.join(sorted(config['services']))})")
            said = self.mount(config, user, [container], options)
            self.cleared()
            self.start(config, file, said, "--no-deps", "--force-recreate", container)

    def start(self, config, file, said, *argv):
        try:
            self.compose("up", "--detach", "--no-build", "--pull", "never", *argv, files=[file], said=said)
        except DockerFailed as e:
            for service, address, port in ports(config):  # taken meanwhile, or by a program that this process does not see (STK-17)
                if re.search(rf"(?<![\d.]){re.escape(address)}\]?:{port}\b", str(e)) and re.search("already (in use|allocated)", str(e)):
                    raise DockerFailed(taken(address, port, service)) from None
            raise self.without_image(e) from None

    def status(self):
        """STK-08, STK-09: the file's template version, Docker's own, the options but for what of them is secret, and of each
        container whether it runs and says that it is ready, since when and from which image."""
        version, config, user = self.read()
        found, _ = self.containers()
        options, containers = self.options(user) or {}, {}
        for name in config["services"]:
            if name in left_out(config, options):
                continue
            c = found.get(name)
            containers[name] = {"running": False, "ready": False, "since": None, "image": None} if c is None else \
                {"running": bool(c["State"]["Running"]), "ready": bool(c["State"]["Running"]) and self.ready(name, c, config, options),
                 "since": c["State"]["StartedAt"], "image": c["Image"]}
        return {"template": version, "docker": self.run(["version", "--format", "{{.Server.Version}}"]).strip(), "options": options, "containers": containers}

    @staticmethod
    def ready(name, c, config, options):
        """Whether its health check says so; the sign-in, whose image has no program for one, is asked at its port (STK-06)."""
        if name == sign_in_of(config):
            return pings(reached(config, options)["sign_in"]["port"])
        return (c["State"].get("Health") or {}).get("Status") == "healthy"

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
        return hashlib.sha256(f.read()).hexdigest()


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
    for own, what in (*((s, "the sandbox's own state") for s in (state, os.path.realpath(state))), *((d, "the Docker broker's sockets") for d in SOCKETS)):
        if within(path, own) or within(own, path):
            return what
    if any(within(path, top) for top in ("/proc", "/sys", "/dev")) or path == "/tmp":
        return "a container has its own there"
    return None


# --- how the web UI is reached (STK-10, SEC-122) ------------------------------------------------------------

def _text(value, most=LONG):
    return None if isinstance(value, str) and 0 < len(value) <= most and value.isprintable() else "not a line of text"


def _name(value):
    return None if isinstance(value, str) and len(value) < 254 and HOST_NAME.fullmatch(value) else "not a host's name"


def _names(value):
    """Host names, one with a dot in front for any under it, or an address in its brackets."""
    if not isinstance(value, list) or len(value) > MANY:
        return "not a list of names"
    return next((f"{v!r}: {why}" for v in value if (why := _name(v.removeprefix(".") if isinstance(v, str) else v)) and not (isinstance(v, str) and re.fullmatch(r"\[[0-9A-Fa-f:.]{2,60}\]", v))), None)


def _address(value):
    try:
        return None if isinstance(value, str) and str(ipaddress.ip_address(value)) == value else "not an address"
    except ValueError:
        return "not an address"


def _file(value):
    return None if isinstance(value, str) and "\0" not in value and _encodes(value) and 0 < len(value.encode()) <= BIG else "not a certificate's or a key's file"


def _flags(value):
    """The first that may not go on to oauth2-proxy."""
    if not isinstance(value, list) or len(value) > MANY:
        return "not a list of flags"
    for flag in value:
        name, eq, _ = flag.removeprefix("--").partition("=") if isinstance(flag, str) and flag.startswith("--") else ("", "", "")
        if _text(flag) or not (name in MAY_SAY and eq or name in SWITCHES and not eq):
            return f"{flag if not isinstance(flag, str) else (flag.partition('=')[0] or flag)!r} is not let through to oauth2-proxy: only --NAME=VALUE of {', '.join(MAY_SAY)}, and --NAME alone of the last five"
    return None


def unfit_reached(its, own=()):
    """(the field, why) of the first thing in the published driver's option that is not to be, None where it may be. `own`: the ports that the stack publishes besides."""
    def _port(value):
        if not isinstance(value, int) or isinstance(value, bool) or not 1024 <= value <= 65535:
            return "not a port from 1024 to 65535"
        return f"{value} is a port of the sandbox's own" if value in own or value in DEMO_PORTS else None

    def _switch(value):
        return None if isinstance(value, bool) else "not true or false"
    has, within = {"address": _address, "port": _port, "names": _names, "demo_ports": _switch}, ""
    if "sign_in" in its:
        if set(its) != {"sign_in"} or not isinstance(its["sign_in"], dict):
            return "sign_in", "it is there alone: the web UI is published in one way"
        its, within = its["sign_in"], "sign_in."
        has = {"host": _name, "port": _port, "domain": _name, "flags": _flags, "names": _names, **dict.fromkeys(("client_id", "client_secret", "cookie_secret"), _text)}
        if {"tls_cert", "tls_key"} & set(its):
            has.update(tls_cert=_file, tls_key=_file)
    for field in sorted(set(its) ^ set(has)):
        return within + field, "there is no such field" if field in its else "it is missing"
    return next(((within + field, why) for field, check in has.items() if (why := check(its[field]))), None)


def unfit_flags(flags, may):
    """Why these are not flags of install.sh's as somebody gave them, None where they are."""
    if len(flags) > MANY:
        return f"more than {MANY}"
    for one in flags:
        if not isinstance(one, list) or len(one) != 2 or one[0] not in may:
            return "each is a flag of ./install.sh's that holds for as long as it is given, and its value"
        if why := _text(one[1]):
            return f"{one[0]}: {why}"
    return None


def reached(config, options):
    """How the published driver is reached, by the option called after it; {} where nothing says so."""
    shown = config["drivers"]["published"]
    return (options.get(shown["driver"]) if shown else None) or {}


def sign_in_of(config):
    """The container of the sign-in; None where no driver is published."""
    return ((config["drivers"]["published"] or {}).get("signIn") or {}).get("container")


def left_out(config, options):
    """The containers of the file's that these options have the stack do without: those of a driver that is left out, of the published one where nothing says how it is reached, and its
    sign-in where that is not asked for."""
    drivers, its = config["drivers"], reached(config, options)
    out = {*(options.get("without") or ()), *([drivers["published"]["driver"]] if drivers["published"] and not its else ())}
    return {c for driver in out for c in drivers["containers"].get(driver, ())} | ({sign_in_of(config)} if its and "sign_in" not in its else set())


def arguments(its, flags):
    """What the published driver's program is started with besides: what it is called, and how it is reached, each by the flag that its manifest has for it (`arguments`)."""
    if sign_in := its.get("sign_in"):
        its = {"names": [sign_in["host"], *sign_in["names"]]}
    said = []
    for field, flag in flags.items():
        value = its.get(field)
        said += [flag] if value is True else [f"{flag}={one}" for one in (value if isinstance(value, list) else [value] if value else [])]
    return said


def handed(sign_in, shown, trusted):
    """What the sign-in's container has mounted, {name: its bytes}: oauth2-proxy's settings, with its secrets, the certificate and its key, empty where there are none, and the
    authorities that the host trusts."""
    host, tls = sign_in["host"], "tls_cert" in sign_in
    at = f"0.0.0.0:{shown['signIn']['port']}"
    settings = {
        "provider": "google", "client_id": sign_in["client_id"], "client_secret": sign_in["client_secret"], "cookie_secret": sign_in["cookie_secret"],
        "email_domains": [sign_in["domain"]], "skip_provider_button": True, "redirect_url": f"https://{host}/oauth2/callback",
        # The whole domain's, for the demos on its subdomains; by its name the published driver takes it out of what it relays.
        "cookie_domains": [f".{host}"], "cookie_name": "_oauth2_proxy",
        # The dot: while it is gone its name is tried with none of the host's search domains, under which another could have it (compose.yml, dns_opt).
        "upstreams": [f"http://{shown['container']}.:{shown['port']}/"], "upstream_timeout": "200s",  # longer than the web UI waits for a plugin's server
        "request_logging": False,  # its lines have each request's whole address (SEC-87)
        **({"http_address": "", "https_address": at, "tls_cert_file": "/run/sign-in/tls.crt", "tls_key_file": "/run/sign-in/tls.key"} if tls else {"http_address": at}),
    }
    if not trusted:
        log.warning("this host has no store of certificate authorities, so the sign-in trusts none and does not reach Google: install its ca-certificates")
    return {"settings": "".join(f"{name} = {json.dumps(value, ensure_ascii=False)}\n" for name, value in settings.items()).encode(),  # what JSON writes here is TOML
            "certificate": sign_in.get("tls_cert", "").encode(), "key": sign_in.get("tls_key", "").encode(), "authorities": trusted.encode("utf-8", "surrogateescape")}


def own_ports(text):
    """Those that a compose file's text publishes, or its template's: the sandbox service's."""
    return {int(port) for port in re.findall(r'"127\.0\.0\.1:(\d+):\d+"', text)}


def of_the_registry(config):
    """The stack's images that go by a name alone, which the one registry of the file has (STK-05): the sandbox's own, and those of the drivers' own with a recipe."""
    return sorted({s["image"] for s in config["services"].values() if "/" not in s["image"]})


def account(user, config):
    """STK-40: an /etc/passwd in which the user of the containers is `sandbox`, whatever their ID."""
    gid = config["services"][EXECUTOR]["user"].partition(":")[2]
    return f"root:x:0:0:root:/root:/usr/sbin/nologin\nsandbox:x:{user}:{gid}::{HOME}:/bin/sh\n"


def published(address, port, inner):
    """A port as Compose has it; without an address at each of the host's."""
    return {**({"host_ip": address} if address else {}), "published": str(port), "target": inner, "protocol": "tcp"}


def ports(config):
    """(service, address, port) of each port the file publishes."""
    return [(name, p.get("host_ip") or "0.0.0.0", int(p["published"])) for name, s in config["services"].items() for p in s.get("ports") or []]


def published_by(c):
    """The ports of the host that a container has."""
    return {int(b["HostPort"]) for bindings in ((c.get("HostConfig") or {}).get("PortBindings") or {}).values() for b in bindings or () if b.get("HostPort")}


def bound_at(address, port):
    """A socket that has that address and port, or OSError."""
    s = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # a connection that is closing is no use of it
        s.bind((address, port))
        return s
    except BaseException:
        s.close()
        raise


def is_there(address):
    """Whether the host has it now."""
    try:
        bound_at(address, 0).close()
        return True
    except OSError:
        return False


def in_use(address, port):
    try:
        bound_at(address, port).close()
        return False
    except OSError as e:
        return e.errno == errno.EADDRINUSE


def taken(address, port, service):
    return f"port {port} of {address}, the {service} container's, is taken by another program: end that, or have it listen elsewhere"


def pings(port):
    """Whether oauth2-proxy answers at that port of the host, over TLS or without."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # its certificate is the user's, for another name than this
    for conn in (http.client.HTTPSConnection("127.0.0.1", port, timeout=2, context=context), http.client.HTTPConnection("127.0.0.1", port, timeout=2)):
        with contextlib.closing(conn), contextlib.suppress(OSError, http.client.HTTPException):
            conn.request("GET", "/ping")
            if conn.getresponse().status == 200:
                return True
    return False


def main(argv):
    try:
        if argv == ["up"]:
            Stack().up()
        elif argv == ["make-way"]:
            sys.exit(0 if Stack().make_way() else 1)
        elif argv == ["back"]:
            Stack().back()
        elif argv[:1] == ["render"] and len(argv) == 5:
            with open(argv[1], encoding="utf-8") as f:
                sys.stdout.write(render(f.read(), *argv[2:], drivers=os.path.join(os.path.dirname(os.path.abspath(argv[1])), "../../drivers")))
        else:
            sys.exit("usage: stack.py up | render TEMPLATE UID GID RANGE | make-way | back")
    except (Refused, DockerFailed, ValueError) as e:
        sys.exit(f"claude-sandbox's stack: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
