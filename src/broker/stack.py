#!/usr/bin/env python3
"""Root's part of the stack (ARCHITECTURE.md › The stack): one Docker Compose project, `claude-sandbox`, whose one file, /etc/claude-sandbox/compose.yml, is written here for the one user the broker
serves: from the template that install-host.sh rendered and left beside this program, and from the stack's options, all that this user may say about it (STK-28).

    stack.py render TEMPLATE UID GID RANGE VERSION   that template, of compose.yml beside this one, on standard output (install-host.sh); VERSION: a release's X.Y.Z, or nothing in a clone
    stack.py file                                    the compose file of the rendered template on standard input, by the options handed over last, on standard output (install-host.sh)
    stack.py make-way [remove]                       before Docker is restarted: whether no container runs but the stack's (INST-15), which `remove` then removes (INST-151); else exit status 1,
                                                     and nothing is touched

    Stack(uid).up(certificates, environment, without, flags, authorities, DRIVER) · .restart(container) · .status() · .token()  for the broker, whose caller `uid` is (STK-08)
    Stack(uid).export() · .import_(what)             what the user has entered, given by the services that keep it and handed to them: by the programs that the file names, each in its
                                                     container (HANDS: CFG-30, CFG-31). Neither is anything but data here, and nothing of it is kept or logged

This is root's code acting for somebody who is not (SEC-108): it goes by root's files alone, which it refuses where anybody but
root could have written them or put them there, takes nothing of its caller but the name of a container and the options, each checked (SEC-122), and hands Docker Compose
no variable, file or directory of the user's. The file alone says all of the stack (STK-02), so that `docker compose -f /etc/claude-sandbox/compose.yml up -d`, as root, brings up the same (STK-47).
What a container has mounted lies on the disk (SEC-109): a directory of the stack's volume (STK-21), one of Docker's, which is made here, or to be read alone what root keeps (KEPT).

What root keeps of the stack is in KEPT/<uid>, which root alone can enter (STK-29): the service key, made here, and the tokens made from it; the options in `options.json`, and by themselves the environment
file, the certificates that were added to the host, the host's authorities, the account of the containers' user and what the sign-in is handed. Each of these but `options.json` is mounted, a secret, into the containers that the file gives it to (SEC-124). The options:

    without        drivers, whose containers are not there (INST-26)
    DRIVER         called after the driver that is published (`published` in its manifest): how it is reached: {address, port, names, demo_ports}, its published container at that address
                   and port, and with `demo_ports` at DEMO_PORTS too, `names` what else it is called; or {sign_in: {host, port, domain, flags, names, client_id, client_secret,
                   cookie_secret, tls_cert?, tls_key?}}, the sign-in in front of that container and alone published (STK-10)
    certificates   {path below the host's /usr/local/share/ca-certificates: base64}: those added to the host by hand, which the stack's executor's container has (STK-37)
    environment    the environment file's text (INST-88)
    authorities    the certificate authorities that the host trusts, as a bundle: what each container from the sandbox's own images and the sign-in check a server against (STK-16)
    flags          [[flag, value]]: those of install.sh's of the last run, as they were given: told again by `status` and to the driver that is published, and used for nothing else (INST-161)

Which containers a driver has it says in its manifest (CMP-14): `render` reads those of the drivers beside the template (drivers/*/driver.json) and writes them into it, by the few
fields that of_a_driver() knows and no other, and in one line of it what is to be known of them later (DRIVERS). Where the stack runs no manifest is read.

Docker Compose finds the stack's containers by their labels, which another's container may have from its image. So whose one is goes by its name too (SEC-121).

The standard library and common.host, which uses that alone: root runs its own copy of these with `python3 -I`."""
from __future__ import annotations

import base64
import contextlib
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
import shutil
import socket
import ssl
import stat
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # root's copies beside it, common.host's too
sys.path.append(os.path.dirname(sys.path[0]))  # in a checkout: src, for common.host
from common.host import get_logger  # noqa: E402
from mounts import make  # noqa: E402
from sandbox_api import BLOCK, HOME, OF_PROJECT, OWNER, PROJECT, SERVICES, DockerFailed, Refused, volume_name  # noqa: E402

log = get_logger("stack")

FILE = "/etc/claude-sandbox/compose.yml"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compose.yml")  # as install-host.sh rendered it, beside root's copy of this
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
DRIVERS = re.compile(r"^x-claude-sandbox-drivers: (\{.*\})$", re.M)  # what the file says of the drivers it has: JSON, of_the_drivers()
REGISTRY = re.compile(r"^x-claude-sandbox-registry:\s*(\S+)\s*$", re.M)  # where a release's images are (STK-05)
RELEASED = '\n  pull_policy: "always"\n'  # in a file that names a release's images: a clone's are never asked for
ROOTS = re.compile(r'source"?: "/var/lib/claude-sandbox/[^/"]+/([^"]+)"')  # what root keeps, where a container has it mounted
CODE = "/opt/claude-sandbox"  # the sandbox's code in its own images
DRIVERS_IMAGE = "claude-sandbox-drivers"  # what a driver's container runs that has no image of its driver's own (STK-38)
WORD = re.compile(r"[a-z][a-z0-9-]{0,40}")  # a driver's, a container's, a network's name
KEPT = "/var/lib/claude-sandbox"  # what root keeps of the stack, in a directory for each uid
OPTIONS, ENVIRONMENT, KEY, CERTIFICATES = "options.json", "environment", "service.key", "certificates"
TOKENS = {"driver": "driver.token", "executor": "executor.token"}  # by the identity whose each is (SVC-29)
NO_OPTIONS = "the stack's options were never handed over, so no container of it is started: run ./install.sh"  # STK-27
EXECUTOR = "jobs"  # the container of the stack's executor (JOB-03)
MOST = 512 << 10  # bytes of all the certificates together (STK-37): in base64, in one line of the services' wire
HANDS = re.compile(r"^x-claude-sandbox-(exports|imports): (\{.*\})$", re.M)  # the programs by which what the user has entered is exported and imported, {container: its program under CODE}
HANDING = 600  # seconds one of them has
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=[^\0\r]*")  # a line of the environment file (INST-88)
LOG = "CLAUDE_SANDBOX_LOG"
DEMO_PORTS = range(17840, 17872)  # in the published container the same
HOST_NAME = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?")
GIVEN = ("settings", "certificate", "key", "authorities")
OURS = ("UID", "GID", "BESIDE")  # what the template has besides the networks' blocks, each as @NAME@: its user's IDs, and the containers that are no service's; and with a `_`, which no network's name has, what stack.py puts in
PASSWD, TRUSTED = "passwd", "authorities.crt"  # what each container from the sandbox's own images is handed of itself (STK-40, STK-16)
SIGN_IN = "sign-in"  # in KEPT/<uid>: what the sign-in's container has mounted, each of GIVEN
ALWAYS = ("certificates", "environment", "without", "authorities", "flags")  # the options that each stack has; the published driver's, called after it, one with that alone
SECRETS = ("client_id", "client_secret", "cookie_secret", "tls_cert", "tls_key")  # of the option's `sign_in`: kept in those files alone
# What may go on to oauth2-proxy: `--NAME=VALUE` of these, `--NAME` alone of the switches. None says who may sign in, or where a request goes.
SWITCHES = ("reverse-proxy", "request-logging", "auth-logging", "standard-logging", "silence-ping-logging")
MAY_SAY = ("cookie-expire", "cookie-refresh", "prompt", "banner", "footer", *SWITCHES)
PROXIES = tuple(n for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY") for n in (name, name.lower()))  # what the sign-in has of the environment file
FLAGS = ("--skip", "--env")  # INST-161: install.sh's own that hold for as long as they are given; a driver's are in the file
LONG, MANY, BIG, BUNDLE = 4096, 200, 1 << 18, 4 << 20  # characters of a value, values of a list, bytes of a certificate's or a key's file and of the authorities, at most
FETCH = 2400  # seconds Docker Compose has, which may have every image to fetch
WAIT = 200  # seconds any other command of Docker's has
TRIES = 10  # times containers that come and go are looked at again


# --- the file, as install-host.sh writes it ------------------------------------------------------------

def render(template, uid, gid, within, version="", drivers=None):
    """The template for the user of these IDs, with the containers of the drivers whose folders are in `drivers`; its networks' blocks of
    addresses are the last of the range `within`, the services' the very last, whose first ones the broker gives the runs' networks. Of a release, `version`, it names each image by
    the tag X.Y, which CI moves to the newest bugfix (STK-05)."""
    if int(uid) == 0:
        raise Refused("the stack is an ordinary user's, not root's")
    if version and not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Refused(f"{version!r} is no version of a release, <major>.<minor>.<bugfix>")
    lines = [line for line in template.splitlines(keepends=True) if not line.lstrip().startswith("#")]
    text, its = with_drivers("".join(lines), manifests(drivers))
    if version:
        text = re.sub(rf'^( +image: )"?({PROJECT}-[a-z-]+)"?$', lambda m: f'{m[1]}"{REGISTRY.search(text)[1]}/{m[2]}:{version.rpartition(".")[0]}"', text, flags=re.M)
    last = ipaddress.ip_network(within).broadcast_address
    beside = [n for n in containers_of(text) if n not in SERVICES]
    values = {**dict(zip(OURS, (str(int(uid)), str(int(gid)), ",".join(beside)))), "PULL_POLICY": "always" if version else "never",
              **{name.upper(): str(ipaddress.ip_network(f"{last - (n << 32 - BLOCK)}/{BLOCK}", strict=False)) for n, name in enumerate(("services", *its))}}
    return "# Root's: written anew by install-host.sh each time it runs, and by ./install.sh's options (stack.py).\n" + re.sub(rf"@({'|'.join(values)})@", lambda m: values[m[1]], text)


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
        networks, image = c.get("networks", ["services"]), c.get("image")
        if not networks or set(networks) - {"services", *own}:
            raise no(f"networks: each is `services` or one of the driver's own ({', '.join(sorted(own))})")
        labels = {"claude-sandbox.owner": "@UID@", **({"claude-sandbox.kind": "relay", "claude-sandbox.service": "relay"} if c.get("relay") else {})}
        if image is None:
            program, *more = c.get("command") or [""]
            if not program or program.startswith("/") or ".." in program.split("/") or {"environment", "handed", "asked"} & set(c):
                raise no("one of the drivers' image has a program of the driver's folder as its command, and no variables, files or health check of its own")
            labels["claude-sandbox.mounted"] = "@MOUNTED_FILES@"
            is_ = {"image": DRIVERS_IMAGE, "environment": "*asks", "command": ["/opt/venv/bin/python", f"{CODE}/drivers/{driver}/{program}", *more], "healthcheck": "*connected", "volumes": "*drivers"}
        else:
            if not isinstance(image, str) or not re.fullmatch(rf"{PROJECT}-[a-z-]+|[a-z0-9./-]+:[A-Za-z0-9_.-]+@sha256:[0-9a-f]{{64}}", image):
                raise no("image: one of the sandbox's own, or a registry's by its digest")
            if set(c.get("handed", {})) - set(GIVEN):
                raise no(f"handed: root hands {', '.join(GIVEN)} alone")
            if c.get("handed"):
                labels["claude-sandbox.mounted"] = "@MOUNTED_FILES@"
            is_ = {"image": image, **({"pull_policy": "missing"} if "@" in image else {}), **({"environment": c["environment"]} if c.get("environment") else {}), **({"command": c["command"]} if c.get("command") else {}),
                   **({"healthcheck": f"{{<<: *asked, test: {json.dumps(['CMD', *c['asked']])}}}"} if c.get("asked") else {}),
                   **({"extra_hosts": ["host.docker.internal:host-gateway"],  # NET-09: what it trusts may be a proxy of the host's
                       "volumes": [{"type": "bind", "source": f"{KEPT}/@UID@/{SIGN_IN}/{what}", "target": at, "read_only": True, "bind": {"create_host_path": False}} for what, at in c["handed"].items()]}
                      if c.get("handed") else {})}
        is_ |= {"labels": labels, "networks": networks, **({"depends_on": c["after"]} if c.get("after") else {}), **({"dns_opt": "*alone"} if own & set(networks) else {}),
                "logging": {"driver": "journald", "options": {"tag": f"{PROJECT}-{name}"}}}
        said.append(f"  {name}:\n    <<: *container\n" + "".join(f"    {key}: {value if isinstance(value, str) and value[:1] in '*{' else json.dumps(value)}\n" for key, value in is_.items()) + "\n")
    return "".join(said)


# --- the stack -------------------------------------------------------------------------------------------

class Stack:
    """The stack of the compose file `file` and the rendered `template`, for its user, who is to be `uid` where that is given. `owner` and `top` are the
    tests': who root is, and from which directory on the way to what is root's must be."""

    def __init__(self, uid=None, file=FILE, template=TEMPLATE, docker="docker", owner=0, top="/", kept=KEPT):
        self.uid, self.file, self.template, self.docker, self.kept = uid, file, template, docker, kept
        self.owner, self.top = owner, top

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

    def text(self, file=None):
        """The compose file's text, or the template's; Refused where it is not root's alone to write (SEC-108), or another's than the caller's own."""
        file = file or self.file
        with os.fdopen(self.roots_own(file, stat.S_ISREG, f"there is no compose file {file}: install-host.sh writes it"), encoding="utf-8") as f:
            text = f.read()
        user, _ = whose(text)
        if self.uid not in (None, user):
            raise Refused(f"{file} is another user's stack")
        return text

    # docker
    def env(self):
        """What a command of Docker's is started with: nothing of a caller's."""
        return {"PATH": os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"), "HOME": os.environ.get("HOME", "/root"), "LANG": "C.UTF-8", "DOCKER_CLI_HINTS": "false"}

    def run(self, argv, wait=WAIT):
        try:
            done = subprocess.run([self.docker, *argv], env=self.env(), cwd="/", stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, errors="replace", timeout=wait, check=False)
        except subprocess.TimeoutExpired:
            raise DockerFailed(f"docker {argv[0]} took more than {wait} s") from None
        except OSError as e:
            raise DockerFailed(f"{self.docker} cannot be run: {e.strerror}") from None
        if done.returncode:
            raise DockerFailed("\n".join(done.stderr.strip().splitlines()[-5:]) or f"docker {argv[0]} failed")
        return done.stdout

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

    def containers(self):
        """SEC-121: {service: its container}, running or not; of two that pass for one service's, which has one alone, the first by its number."""
        own = {}
        for c in sorted(self.found("--all", "--filter", f"label={OF_PROJECT}={PROJECT}"), key=lambda c: (len(c["Name"]), c["Name"])):
            if service := service_of(c):
                own.setdefault(service, c)
        return own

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

    def keep(self, text, user, options):
        """Theirs from now on, in place of those there were."""
        for path in (self.kept, os.path.join(self.kept, str(user))):
            with contextlib.suppress(FileExistsError):
                os.makedirs(path, mode=0o700)
        drivers = of_the_file(text)
        shown = drivers["published"] or {}
        sign_in, files = reached(drivers, options).get("sign_in"), {}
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
            self.write(folder, PASSWD, account(*whose(text)).encode(), user)
            self.write(folder, TRUSTED, options["authorities"].encode("utf-8", "surrogateescape"), user)
            self.keep_certificates(os.path.join(self.kept, str(user)), options["certificates"])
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

    @staticmethod
    def keep_certificates(folder, given):
        """STK-37: those from now on, a file each in a directory there, for the user to read and for nobody to write. Where nothing of them is another the directory stays, since a container
        that runs has it; one that is not any more keeps its files until there are others again."""
        now, new, old = (os.path.join(folder, CERTIFICATES + end) for end in ("", ".new", ".old"))
        shutil.rmtree(new, ignore_errors=True)  # one that was cut short
        os.mkdir(new)
        for name, data in given.items():
            file = os.path.join(new, name)
            os.makedirs(os.path.dirname(file), exist_ok=True)
            with open(file, "xb") as f:
                f.write(base64.b64decode(data))
        for top, _, files in os.walk(new):
            os.chmod(top, 0o755)
            for name in files:
                os.chmod(os.path.join(top, name), 0o444)
        if os.path.isdir(now) and tree(now) == tree(new):
            shutil.rmtree(new)
            return
        shutil.rmtree(old, ignore_errors=True)
        with contextlib.suppress(FileNotFoundError):
            os.rename(now, old)
        os.rename(new, now)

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

    def checked(self, given, template):
        """SEC-122: the options to go by from now on, or Refused naming the one that is not to be; nothing is changed. They come together, but for
        the published driver's, which a stack without that has none of."""
        if (text := given["environment"]) is not None:
            for n, line in enumerate(text.removesuffix("\n").split("\n") if text else [], 1):
                if not VARIABLE.fullmatch(line) or not _encodes(line):  # never repeated: a secret, maybe
                    raise Refused(f"the option environment: its line {n} is not of the form NAME=VALUE")
        if (why := unfit_certificates(given["certificates"] or {})):
            raise Refused(f"the option certificates: {why}")
        drivers = of_the_file(template)
        there, shown = drivers["containers"], drivers["published"] or {"driver": ""}
        for name in given["without"] or ():
            if not isinstance(name, str) or name not in there:
                raise Refused(f"the option without: {name!r} is no driver that has a container ({', '.join(sorted(there))})")
        if (bundle := given["authorities"]) is not None and ("\0" in bundle or bundle and not _encodes(bundle) or len(bundle) > BUNDLE):
            raise Refused(f"the option authorities: not a bundle of certificates of {BUNDLE >> 20} MiB at most")
        name = shown["driver"]
        if other := next((n for n in given if n not in (*ALWAYS, name)), None):
            raise Refused(f"there is no option {other}")
        out = not name or name in (given["without"] or ())
        if (its := given.get(name)) is not None:
            if why := unfit_reached(its, own_ports(template)):
                raise Refused(f"the option {name}: {why[0]}: {why[1]}")
            if "address" in its and not is_there(its["address"]):
                raise Refused(f"the option {name}: address: {its['address']} is no address of this machine's")
        if why := unfit_flags(given["flags"] or [], (*FLAGS, *drivers["flags"])):
            raise Refused(f"the option flags: {why}")
        if missing := next((n for n in (*ALWAYS, *(() if out else (name,))) if given.get(n) is None), None):
            raise Refused(f"the option {missing} is missing: the stack's options are handed over together")
        return {n: value for n, value in given.items() if not (n == name and out)}

    # the file (STK-02)
    def made(self, text, user, options):
        """The compose file of the rendered template `text`, with these options in it, or without any before the first (STK-27): the containers that they leave out gone, the log level that the
        environment file asks for and what of root's each container has mounted in their labels, and the published driver's as it is reached."""
        drivers, options = of_the_file(text), options or {}
        its, shown, out = reached(drivers, options), drivers["published"], left_out(drivers, options)
        text = text.replace("@LOG_LEVEL@", self.log_level(user) if options else "")
        if options and not options["authorities"]:  # the host has no store: Debian's hold, which the image has at that place (STK-16)
            text = re.sub(r"^ +- \*trusted\n", "", text, flags=re.M)
        head, blocks, tail = taken_apart(text)
        blocks = {name: block.replace("@MOUNTED_FILES@", self.mounted(head, block, user) if options else "") for name, block in blocks.items() if name not in out}
        if its:
            asks, front, at, sign_in = shown["asks"], shown["container"], shown["signIn"], its.get("sign_in")
            blocks[asks] = given(blocks[asks], command=[*said(blocks[asks], "command"), *arguments(its, shown["arguments"]), f"--installed-with={json.dumps(options.get('flags') or [])}",
                                                        *([f"--from-archive={pwd.getpwuid(user).pw_name}"] if RELEASED in text else [])])
            blocks[front] = given(blocks[front], networks=[*said(blocks[front], "networks"), at["network"] if sign_in else shown["network"]])
            if sign_in:
                last = at["container"]
                blocks[asks] = blocks[asks].replace("environment: *asks\n", 'environment: {<<: *asks, SANDBOX_WEB_SUBDOMAINS: "1"}\n')
                blocks[last] = given(blocks[last], command=[*said(blocks[last], "command"), *sign_in["flags"]], environment={**said(blocks[last], "environment"), **self.proxies(user)},
                                     ports=[published(None, sign_in["port"], at["port"])])
            else:
                last = front
                blocks[last] = given(blocks[last], ports=[published(its["address"], its["port"], shown["port"]), *(published(its["address"], p, p) for p in (DEMO_PORTS if its["demo_ports"] else ()))])
            blocks[last] = given(blocks[last], depends_on=[name for name in blocks if name != last])  # so that where its address is not there it alone is down (STK-31)
        return "".join((head, *blocks.values(), tail))

    def mounted(self, head, block, user):
        """STK-06: a digest of what the files of root's hold that the container has mounted, which Compose does not look into; it gives nothing of a key away."""
        anchors = dict(re.findall(r"^x-[a-z]+: &([a-z]+)((?: .*)?(?:\n  .*)*)", head, re.M))

        def whole(part):
            return re.sub(r"\*([a-z]+)\b", lambda m: whole(anchors[m[1]]) if m[1] in anchors else m[0], part)
        return hashlib.sha256(json.dumps({name: digest(self.kept_file(name, user)) for name in ROOTS.findall(whole(block))}).encode()).hexdigest()

    # the stack's volume (STK-21)
    def volume(self, user):
        """Where it lies on the host: made where it is missing, for good, since nothing removes it (STK-22), and root's alone to look into."""
        name = volume_name(user)
        self.run(["volume", "create", "--label", f"{OWNER}={user}", name])  # one that is there stays as it is
        top = os.path.realpath(self.run(["volume", "inspect", "--format", "{{.Mountpoint}}", name]).strip())
        os.chmod(top, 0o700)
        return top

    def prepare(self, text, user):
        """What the containers have mounted, made where it is missing (SEC-109): the keys, and in the stack's volume each directory that the file names, the user's own; Refused where a link is on the way."""
        self.keys(user)
        volume = self.volume(user)
        for place in re.findall(r"subpath: ([^,]+),", text):
            os.close(make(volume, place, *whose(text)))

    @contextlib.contextmanager
    def alone(self):
        """One at a time of the broker's callers: the file's directory, open, in which it is written."""
        fd = self.roots_own(os.path.dirname(self.file), stat.S_ISDIR, f"there is no compose file {self.file}: install-host.sh writes it")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield fd
        finally:
            os.close(fd)

    def kept_file(self, name, user):
        """A file that root keeps, or the certificates' directory, opened."""
        if (folder := self.kept_dir(user)) is None:
            raise Refused(NO_OPTIONS)
        try:
            return os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=folder)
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

    # what it does
    def its_options(self, user):
        """Those the stack is to go by; Refused where there are none yet (STK-27)."""
        if (options := self.options(user)) is None:
            raise Refused(NO_OPTIONS)
        return options

    def up(self, /, certificates=None, environment=None, without=None, flags=None, authorities=None, **of_drivers):
        """STK-06, STK-08: the file written by these options, or by those there are, and every container of it there and running, one whose image, definition, log level or files of root's are
        others made anew."""
        its = {"certificates": certificates, "environment": environment, "without": without, "flags": flags, "authorities": authorities, **of_drivers}
        with self.alone() as folder:
            self.text()  # the caller's own
            text = self.text(self.template)
            user, _ = whose(text)
            if any(v is not None for v in its.values()):
                self.keep(text, user, self.checked(its, text))
            options = self.its_options(user)
            self.prepare(text, user)
            self.write(folder, os.path.basename(self.file), self.made(text, user, options).encode("utf-8"))
            self.start("--remove-orphans")

    def restart(self, container):
        """STK-08: that container made anew, and no other touched."""
        with self.alone():
            text = self.text()
            self.its_options(whose(text)[0])
            if container not in (there := containers_of(text)):
                raise Refused(f"the stack has no container {container!r} (it has: {', '.join(sorted(there))})")
            self.start("--no-deps", "--force-recreate", container)

    def start(self, *argv):
        """As the stack's command, but that a release's image which the machine has is not asked for again: only that command is an update (STK-06, STK-47)."""
        self.run(["compose", "--file", self.file, "up", "--detach", "--quiet-pull", *(["--pull", "missing"] if RELEASED in self.text() else []), *argv], wait=FETCH)

    def status(self):
        """STK-08, STK-09: the file's template version, Docker's own, the options but for what of them is secret, and of each
        container whether it runs and says that it is ready, since when and from which image."""
        text = self.text()
        user, _ = whose(text)
        version, drivers, found, options = VERSION.search(text), of_the_file(text), self.containers(), self.options(user) or {}
        containers = {}
        for name in containers_of(text):
            c = found.get(name)
            containers[name] = {"running": False, "ready": False, "since": None, "image": None} if c is None else \
                {"running": bool(c["State"]["Running"]), "ready": bool(c["State"]["Running"]) and self.ready(name, c, drivers, options),
                 "since": c["State"]["StartedAt"], "image": c["Image"]}
        return {"template": int(version[1]) if version else None, "docker": self.run(["version", "--format", "{{.Server.Version}}"]).strip(), "options": options, "containers": containers}

    # what the user has entered (CFG-30, CFG-31, SEC-136)
    def export(self):
        """STK-08: all of it, as the services that keep it give it, its secrets too: for the caller alone, who is NAME."""
        return {part: its for container, program in self.hands("exports").items() for part, its in self.commanded(container, program).items()}

    def import_(self, what):
        """STK-08: `what`, an object of an export's form, put in the place of what there is, once all of it is found to be such as may be: [each thing put there]."""
        [(container, program)] = self.hands("imports").items()
        return self.commanded(container, program, what)

    def hands(self, which):
        return next((json.loads(m[2]) for m in HANDS.finditer(self.text()) if m[1] == which), {})

    def commanded(self, container, program, what=None):
        """What that program of the sandbox's own says in the container of the stack's, `what` on its input: {"ok": …}, {"refused": why} or {"error": why}. What it says besides
        is said nowhere: it might hold a secret."""
        c = self.containers().get(container)
        if c is None or not c["State"]["Running"]:
            raise DockerFailed(f"the {container} container does not run: see sudo docker compose -f {FILE} ps --all, sudo journalctl -t {PROJECT}-{container}")
        try:
            done = subprocess.run([self.docker, "exec", "--interactive", c["Id"], "/opt/venv/bin/python", f"{CODE}/{program}"], env=self.env(), cwd="/", input=json.dumps(what).encode(),
                                  capture_output=True, timeout=HANDING, check=False)
            said = json.loads(done.stdout) if not done.returncode else None
        except subprocess.TimeoutExpired:
            raise DockerFailed(f"the {container} container took more than {HANDING} s") from None
        except (OSError, ValueError):
            said = None
        if not isinstance(said, dict) or not {"ok", "refused", "error"} & set(said):
            raise DockerFailed(f"the {container} container did not do it: see sudo journalctl -t {PROJECT}-{container}")
        if "ok" in said:
            return said["ok"]
        raise Refused(str(said["refused"])) if "refused" in said else DockerFailed(str(said["error"]))

    @staticmethod
    def ready(name, c, drivers, options):
        """Whether its health check says so; the sign-in, whose image has no program for one, is asked at its port (STK-06)."""
        if name == sign_in_of(drivers):
            return pings(reached(drivers, options)["sign_in"]["port"])
        return (c["State"].get("Health") or {}).get("Status") == "healthy"

    # Docker's restart (INST-15, INST-151): root's alone
    def make_way(self, remove=False):
        """Whether no container runs but the services'; where another runs, nothing is touched. `remove`: they are removed then, since Sysbox's package installs beside none, stopped or not, and
        it is asked once more at the end, right before what restarts Docker."""
        try:
            self.run(["version", "--format", "{{.Server.Version}}"])
        except DockerFailed:
            return True  # it does not run, and no container of its
        if self.strangers():
            return False
        if remove and (own := [c["Id"] for c in self.containers().values()]):
            self.run(["stop", *own])  # each is told to end
            self.run(["rm", "--force", *own])
        return not self.strangers()

    def strangers(self):
        """The containers that run and are none of the stack's."""
        return [c for c in self.found() if service_of(c) is None]


# --- the file's text ------------------------------------------------------------------------------------------

def whose(text):
    """The IDs of the user and the group whose stack it is."""
    if not (found := re.search(r'^  user: "([1-9][0-9]*):([0-9]+)"$', text, re.M)):
        raise Refused("the compose file is of no ordinary user: run install-host.sh again")
    return int(found[1]), int(found[2])


def of_the_file(text):
    """What of_the_drivers() told of the drivers there are."""
    return json.loads(DRIVERS.search(text)[1])


def taken_apart(text):
    """(what is before the containers, {container: its lines}, the networks after them)"""
    head, services, rest = text.partition("\nservices:\n")
    its, networks, tail = rest.partition("\nnetworks:\n")
    return head + services, {re.match(r"  ([a-z0-9-]+):", block)[1]: block for block in re.split(r"^(?=  [a-z0-9-]+:)", its + "\n", flags=re.M) if block.strip()}, networks[1:] + tail


def said(block, key):
    """What the lines of a driver's container, as of_a_driver() wrote them, have for `key`; {} for nothing."""
    return json.loads(found[1]) if (found := re.search(rf"^    {key}: (.*)$", block, re.M)) else {}


def given(block, **keys):
    """A container's lines with each of these keys as it is here, in place of what it had: JSON is YAML; Compose takes a `$` for a variable's."""
    for key, value in keys.items():
        block = re.sub(rf"^    {key}: .*\n", "", block, flags=re.M).rstrip("\n") + f"\n    {key}: {json.dumps(value, ensure_ascii=False).replace('$', '$$')}\n\n"
    return block


def service_of(c):
    """The service whose container this is: the one its labels name, where it has the name too that Docker Compose gives a container of that
    service and number; None for every other (SEC-121). One under such a name that lacks what Compose finds its own by, a one-off among them, is
    none either: Compose passes it over, and then fails at the name."""
    labels = (c.get("Config") or {}).get("Labels") or {}
    service, number, oneoff, made = (labels.get(f"com.docker.compose.{k}") or "" for k in ("service", "container-number", "oneoff", "config-hash"))
    its = labels.get(OF_PROJECT) == PROJECT and oneoff == "False" and made and re.fullmatch("[1-9][0-9]*", number)  # as Compose counts
    return service if its and service and c["Name"] == f"/{PROJECT}-{service}-{number}" else None


def digest(fd):
    """Of what the file or the directory open as `fd` holds, which is closed."""
    try:
        at = f"/proc/self/fd/{fd}"
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            return tree(at)
        with open(at, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    finally:
        os.close(fd)


def tree(folder):
    """A digest of the files below that directory, their names and what they hold."""
    its = {}
    for top, _, files in os.walk(folder):
        for name in files:
            file = os.path.join(top, name)
            with open(file, "rb") as f:
                its[os.path.relpath(file, folder)] = hashlib.sha256(f.read()).hexdigest()
    return hashlib.sha256(json.dumps(sorted(its.items())).encode()).hexdigest()


def unfit_certificates(given):
    """Why these are no certificates of the host's, each a path below its directory of them and what it holds in base64; None where they are (SEC-122, STK-37)."""
    held, folders = 0, {"/".join(parts[:n]) for parts in (name.split("/") for name in given) for n in range(1, len(parts))}
    for name, data in given.items():
        if "\0" in name or not _encodes(name) or any(part in ("", ".", "..") or len(os.fsencode(part)) > 255 for part in name.split("/")) or len(os.fsencode(name)) > LONG // 2:
            return f"{name[:300]!r} is no name of a file below the host's directory of them"
        if name in folders:
            return f"{name!r} is there as a file and as a directory"
        try:
            held += len(base64.b64decode(data, validate=True))
        except (TypeError, ValueError):
            return f"{name!r}: what it holds is no base64"
    return f"they hold {held} bytes together, more than the {MOST >> 10} KiB there may be" if held > MOST else None


def _encodes(text):
    try:
        return bool(text.encode("utf-8", "surrogateescape"))
    except UnicodeEncodeError:
        return False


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


def reached(drivers, options):
    """How the published driver is reached, by the option called after it; {} where nothing says so."""
    shown = drivers["published"]
    return (options.get(shown["driver"]) if shown else None) or {}


def sign_in_of(drivers):
    """The container of the sign-in; None where no driver is published."""
    return ((drivers["published"] or {}).get("signIn") or {}).get("container")


def left_out(drivers, options):
    """The containers of the template's that these options have the stack do without: those of a driver that is left out, and the sign-in where it is not asked for."""
    return {c for driver in options.get("without") or () for c in drivers["containers"].get(driver, ())} | (set() if "sign_in" in reached(drivers, options) else {sign_in_of(drivers)})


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


def account(uid, gid):
    """STK-40: an /etc/passwd in which the user of the containers is `sandbox`, whatever their ID."""
    return f"root:x:0:0:root:/root:/usr/sbin/nologin\nsandbox:x:{uid}:{gid}::{HOME}:/bin/sh\n"


def published(address, port, inner):
    """A port as Compose has it; without an address at each of the host's."""
    return {**({"host_ip": address} if address else {}), "published": str(port), "target": inner, "protocol": "tcp"}


def is_there(address):
    """Whether the host has it now."""
    with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET) as s:
        try:
            s.bind((address, 0))
            return True
        except OSError:
            return False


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
        if argv == ["file"]:
            its, text = Stack(), sys.stdin.read()
            user, _ = whose(text)
            if options := its.options(user):
                try:
                    its.prepare(text, user)
                except DockerFailed as e:  # it does not run: the file is written all the same, and what is missing with the next options
                    log.warning(f"what the containers have mounted was not looked at: {e}")
            sys.stdout.write(its.made(text, user, options))
        elif argv in (["make-way"], ["make-way", "remove"]):
            sys.exit(0 if Stack().make_way(remove=len(argv) > 1) else 1)
        elif argv[:1] == ["render"] and len(argv) == 6:
            with open(argv[1], encoding="utf-8") as f:
                sys.stdout.write(render(f.read(), *argv[2:], drivers=os.path.join(os.path.dirname(os.path.abspath(argv[1])), "../../drivers")))
        else:
            sys.exit("usage: stack.py render TEMPLATE UID GID RANGE VERSION | file | make-way [remove]")
    except (Refused, DockerFailed, ValueError) as e:
        sys.exit(f"claude-sandbox's stack: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
