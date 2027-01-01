"""The sandbox Docker API (#156): the operations claude-sandbox runs on the host's Docker, typed.

Shared by the broker (broker.py, as root, which checks a request and runs it) and by its client
(src/orchestration/host/docker.py: BrokerDocker over the broker's socket, LocalDocker running
`docker` itself where there is no broker). Both build the very same Docker request from a checked
request, here, so the two cannot drift apart: a JSON body for Docker's API on its socket where an op says how a
container or a network is made (create_body: a container's env, the run's secrets, on no command line; network_body,
all of it but a name, labels and the kind the sandbox's own, SEC-105), the API too for what no `docker` argv does (what
a container printed from its first byte in the order it came, its input alone, its terminal's size: Attachment;
every network in one answer), and every other op's `docker` argv. Nothing else in claude-sandbox speaks Docker's CLI
or API.

Two ops go on (LASTING): sandbox.attach and sandbox.watch, each an object that is iterated, sent to and closed
from any thread, here too, for the broker to put on its connection and LocalDocker to hand on as it is.

A request is {"v": 1, "op": OP, "args": {...}}; OPS says what each op takes. `check(op, args)`
refuses an unknown op, an unknown field, a value of the wrong type or outside what it allows, and
returns the args with their defaults. Standard library only: the broker runs as `python3 -I` from
root's copy of this directory.
"""
from __future__ import annotations

import base64
import contextlib
import http.client
import ipaddress
import json
import os
import queue
import re
import socket
import stat
import threading
import time
import urllib.parse

VERSION = 1
OWNER = "claude-sandbox.owner"  # set by whoever creates a container or builds an image: whose it is (the caller's uid)
INPUTS = "claude-sandbox.inputs"  # what every image the sandbox's run builds carries: an image it built
IMAGE_TAG = re.compile(r"(claude-agent|claude-sandbox-[a-z0-9._-]+)(:[A-Za-z0-9_.-]{1,128})?\Z")
IMAGE_ID = re.compile(r"(sha256:)?[0-9a-f]{12,64}\Z")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
USER = re.compile(r"[A-Za-z0-9_.-]{1,64}(:[A-Za-z0-9_.-]{1,64})?\Z")
LABEL_KEY = re.compile(r"claude-sandbox\.[a-z0-9_.-]{1,64}\Z")

# Whose a container is (SEC-119, SEC-121): the services' are one project of Docker Compose's, which finds them by a label and names them
# claude-sandbox-<service>-<n>; as it makes one anew, for a moment, with the first 12 characters of the old one's id in front.
PROJECT = "claude-sandbox"
OF_PROJECT = "com.docker.compose.project"
KIND = "claude-sandbox.kind"  # what a container of the sandbox's own is
SERVICES = ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll")
BESIDE = "web|web-server|sign-in|orchestrator|sweep|jobs"  # the stack's containers that are no service's (STK-30)
SERVICES_NAME = re.compile(rf"([0-9a-f]{{12}}_)?{PROJECT}-({'|'.join(SERVICES)}|{BESIDE})-[0-9]+\Z")

# The home directory of whoever a container from the sandbox's own images runs as (STK-40).
HOME = "/home/sandbox"
# The stack's volume (ARCHITECTURE.md › The stack's volume): what the sandbox's containers see at these places of that home, and its directory in the volume; one in another
# comes before it.
KEPT = {".local/state/claude-sandbox/agent/homes": "state/homes", ".local/state/claude-sandbox": "state", ".agent-workspaces": "workspaces", ".local/share/claude-sandbox": "data"}


def volume_name(uid):
    return f"claude-sandbox-{uid}"


def in_volume(place):
    """Where in the stack's volume that is which the containers see at `place` of the home, one of KEPT or below it; None for any other."""
    return next((part + place[len(of):] for of, part in KEPT.items() if place == of or place.startswith(f"{of}/")), None)


# What a run's own processes run in (SEC-110): containers of these kinds, from the runs' image alone (STK-38).
OWN_KINDS = ("run", "executor", "plugin")
RUNS_IMAGE = "claude-sandbox-runs"
# Of a container that is on several networks: nothing is passed on from one to another, and no packet taken whose source is not of the network it came in on (SEC-107, SEC-149).
CLOSED = {"Sysctls": {"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.rp_filter": "1", "net.ipv4.conf.default.rp_filter": "1"}}
CONFINED = {"ReadonlyRootfs": True, "Tmpfs": {"/tmp": ""}, **CLOSED}  # /tmp by Docker's own options for it: anybody's to write to, as it is

# What a plugin may add to a container, by name, and the HostConfig each one is.
FEATURES = {
    "tun": {"CapAdd": ["NET_ADMIN"], "Devices": ["/dev/net/tun"]},  # a tunnel of a plugin's, in its own netns
    "net_admin": {"CapAdd": ["NET_ADMIN"]},
    "kvm": {"Devices": ["/dev/kvm"]},  # a virtual machine's own container, beside the sandbox (SEC-149)
    "sysbox": {"Runtime": "sysbox-runc"},  # a Docker daemon of the sandbox's own
}
# Every flag a `docker` argv built here may carry (start_argv & co.): the test that it carries
# nothing else is how a request's fields stay fields. sandbox.create is no argv at all (create_body).
FLAGS = {
    "--interactive", "--tty", "--user", "--workdir", "--force", "--time", "--tail",
    "--quiet", "--tag", "--label", "--build-arg", "--target", "--type", "--format", "--no-trunc", "--all", "--filter",
    "--pull", "--signal",
}
SIGNALS = {1, 2, 3, 10, 12, 15}  # what a container may be sent: HUP, INT, QUIT, USR1, USR2, TERM
# The networks of the sandbox's containers (SEC-105): where their addresses are from unless install-host.sh set another
# range (INST-144), how much of it each gets, how many a caller may have, and what Docker calls them.
RANGE = "10.213.0.0/16"
RANGE_VARIABLE = "CLAUDE_SANDBOX_NETWORK_RANGE"  # the range, where there is no broker to have been told it
BLOCK = 28  # a network's prefix: 13 addresses for containers
NETWORKS = 1024
GATEWAY_MODES = tuple(f"com.docker.network.bridge.gateway_mode_ipv{v}" for v in (4, 6))
# A container's log keeps every byte as it was printed (json-file's keeps text alone), and all of it (RTM-16): `local`, which
# knows no "unlimited", with a size no disk has.
LOG = {"Type": "local", "Config": {"max-size": "8000000t", "max-file": "1", "compress": "false", "mode": "blocking"}}
# What a run's own processes write themselves, to which nobody attaches from its first byte on: the last 10 MiB at least (STK-11), in two files of which the older goes.
RUNS_LOG = {"Type": "local", "Config": {"max-size": "10m", "max-file": "2", "compress": "false", "mode": "blocking"}}
# Docker's Engine API, as it is spoken here (20.10 and later: host-gateway).
ENGINE = "/v1.41"
DOCKER_SOCKET = "/var/run/docker.sock"


class Refused(Exception):
    """A request the API does not run, and why."""


# --- the checks ----------------------------------------------------------------------------------

def _str(pattern=None, what="value"):
    def check(v):
        if not isinstance(v, str) or "\0" in v or (pattern is not None and not pattern.match(v)):
            raise Refused(f"{what} {v!r}")
        return v
    return check


def _bool(v):
    if not isinstance(v, bool):
        raise Refused(f"not true or false: {v!r}")
    return v


def _int(lo, hi, what):
    def check(v):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise Refused(f"{what} {v!r} (from {lo} to {hi})")
        return v
    return check


def _counts(v):
    """How many of the first bytes of each output are left out (RTM-16)."""
    if not isinstance(v, dict) or not set(v) <= {"out", "err"}:
        raise Refused(f"start {v!r} (a count of bytes for each output: {{\"out\": n, \"err\": n}})")
    return {which: _int(0, 1 << 62, f"start: {which}")(n) for which, n in v.items()}


def _optional(check):
    return lambda v: None if v is None else check(v)


def _list(check):
    def run(v):
        if not isinstance(v, list):
            raise Refused(f"not a list: {v!r}")
        return [check(x) for x in v]
    return run


def _text(v):
    return _str(what="argument")(v)


def _option(name, kind):
    """An option of the stack's (SEC-122): of that type; its value is not repeated, since the environment file's is a secret."""
    what = {list: "a list", dict: "an object", str: "a text"}[kind]

    def check(v):
        if not isinstance(v, kind):
            raise Refused(f"the option {name}: not {what}")
        return v
    return check


def _env(v):
    if not isinstance(v, dict):
        raise Refused("env is not a map")
    for k, val in v.items():
        _str(ENV_NAME, "environment variable")(k)
        if not isinstance(val, str) or "\0" in val:  # a secret, maybe: never repeated (SEC-92)
            raise Refused(f"the value of {k} is no text without a NUL")
    return dict(v)


def _labels(v):
    if not isinstance(v, dict):
        raise Refused(f"labels is not a map: {v!r}")
    for k, val in v.items():
        if not isinstance(k, str) or not LABEL_KEY.match(k):
            raise Refused(f"label {k!r} (only claude-sandbox.* ones)")
        if k == OWNER:
            raise Refused(f"label {k!r}: the broker's own")
        _str(what=f"label {k}'s value")(val)
    return dict(v)


def a_services(labels):
    """The first of a container's labels by which the sandbox service or Docker Compose would take it for a service's (SEC-119), or None. An
    agent's image has a claude-sandbox.kind too, of another value, and what Compose built elsewhere has another project."""
    return next((k for k, v in labels.items() if k == "claude-sandbox.service" or (k, v) in ((KIND, "service"), (OF_PROJECT, PROJECT))), None)


def own_kind(a, owner):
    """SEC-110: which of OWN_KINDS a checked sandbox.create asks for, or None; Refused where it asks for more than one of them may be. That its
    root is read-only, which /tmp it has and what it does with packets is create_body's to say, not the caller's."""
    kind = a["labels"].get(KIND)
    if kind not in OWN_KINDS:
        return None
    if (a["user"] or "").partition(":")[0] != str(owner):
        raise Refused(f"user {a['user']!r}: a container of the kind {kind} runs as you, uid {owner}")
    if not a["drop_capabilities"]:
        raise Refused(f"drop_capabilities: a container of the kind {kind} has none")
    if a["features"]:
        raise Refused(f"feature {a['features'][0]!r}: a container of the kind {kind} has none")
    return kind


def _record(fields, what):
    def check(v):
        if not isinstance(v, dict):
            raise Refused(f"{what} is not a map: {v!r}")
        unknown = set(v) - set(fields)
        if unknown:
            raise Refused(f"{what}: unknown field {sorted(unknown)[0]!r}")
        out = {}
        for name, (checker, default) in fields.items():
            if name in v:
                out[name] = checker(v[name])
            elif default is REQUIRED:
                raise Refused(f"{what}: {name} is missing")
            else:
                out[name] = default() if callable(default) else default
        return out
    return check


REQUIRED = object()


def _path(v):
    if not isinstance(v, str) or not v.startswith("/") or "\0" in v or ":" in v:
        raise Refused(f"path {v!r}: absolute, without ':'")
    return v


def _feature(v):
    if v not in FEATURES:
        raise Refused(f"feature {v!r} (there are: {', '.join(sorted(FEATURES))})")
    return v


def _image(v):
    if not isinstance(v, str) or not (IMAGE_TAG.match(v) or IMAGE_ID.match(v)):
        raise Refused(f"image {v!r} (claude-agent[:…], claude-sandbox-…[:…], or an image's id)")
    return v


MOUNT = _record({"source": (_path, REQUIRED), "target": (_path, REQUIRED), "readonly": (_bool, False)}, "mount")
NETWORK = _record({"name": (_str(NAME, "network"), REQUIRED), "aliases": (_list(_str(NAME, "alias")), list)}, "network")
ID = (_str(NAME, "container"), REQUIRED)
NET = (_str(NAME, "network"), REQUIRED)

OPS = {
    "sandbox.create": {
        "name": (_str(NAME, "name"), REQUIRED),
        "image": (_image, REQUIRED),
        "env": (_env, dict),
        "mounts": (_list(MOUNT), list),
        "features": (_list(_feature), list),
        "networks": (_list(NETWORK), list),  # the caller's own (SEC-106); none: Docker's `none`, never its shared bridge
        "user": (_optional(_str(USER, "user")), None),
        "workdir": (_optional(_path), None),
        "entrypoint": (_optional(_text), None),
        "command": (_list(_text), list),
        "labels": (_labels, dict),
        "interactive": (_bool, False),
        "keep_input": (_bool, False),  # its input stays open once whoever wrote to it is gone (RTM-16)
        "tty": (_bool, False),
        "remove": (_bool, False),  # once it exits
        "init": (_bool, False),
        "host_gateway": (_bool, False),  # host.docker.internal: the host's own services
        "drop_capabilities": (_bool, False),  # every one, and no-new-privileges (no sudo in there then)
    },
    "sandbox.start": {"id": ID},
    "sandbox.stop": {"id": ID, "timeout": (_optional(_int(0, 3600, "timeout")), None)},
    "sandbox.remove": {"id": ID, "force": (_bool, False)},
    "sandbox.exec": {"id": ID, "command": (_list(_text), REQUIRED),
                     "user": (_optional(_str(USER, "user")), None), "workdir": (_optional(_path), None),
                     "interactive": (_bool, False), "tty": (_bool, False)},
    "sandbox.list": {"name": (_optional(_str(NAME, "name")), None), "labels": (_labels, dict)},
    "sandbox.inspect": {"id": ID},
    "sandbox.attach": {"id": ID, "start": (_counts, dict)},
    "sandbox.watch": {"labels": (_labels, dict)},
    "sandbox.logs": {"id": ID, "tail": (_optional(_int(0, 1 << 20, "tail")), None)},
    # Nothing of a network but these is the caller's to say (SEC-105); not outbound: isolated.
    "network.create": {"name": NET, "labels": (_labels, dict), "outbound": (_bool, False)},
    "network.connect": {"network": NET, "id": ID, "aliases": (_list(_str(NAME, "alias")), list)},
    "network.disconnect": {"network": NET, "id": ID},
    "network.remove": {"network": NET},
    "network.list": {"labels": (_labels, dict)},
    "image.build": {"tag": (_str(IMAGE_TAG, "image tag"), REQUIRED), "build_args": (_env, dict),
                    "labels": (_labels, dict), "target": (_optional(_str(NAME, "target")), None),
                    "pull": (_bool, False)},  # the newest base images, fetched for this build (INST-133)
    # `built`: only the images the sandbox's run built (labelled INPUTS).
    "image.list": {"reference": (_optional(_str(IMAGE_TAG, "image")), None), "built": (_bool, False)},
    # Images the sandbox's run built (INST-135, INST-136): each one the caller's or no one's, and
    # never one a container, running or stopped, uses (docker refuses that removal).
    "image.remove": {"ids": (_list(_str(IMAGE_ID, "image id")), REQUIRED)},
    "host.info": {},
    # The stack (SEC-108): root's own compose file, and nothing of the caller's but the name of a container in it and the stack's options (STK-28), of
    # which stack.py says what each may be (SEC-122). The broker answers these on a socket of their own alone (STACK, SEC-123).
    "stack.up": {"certificates": (_option("certificates", dict), None), "environment": (_option("environment", str), None),
                 "without": (_option("without", list), None), "flags": (_option("flags", list), None),
                 "authorities": (_option("authorities", str), None)},  # and the published driver's, called after it: check()
    "stack.restart": {"container": (_str(NAME, "container"), REQUIRED)},
    "stack.status": {},
    "stack.token": {},
    "stack.export": {},
    "stack.import": {"what": (_option("what", dict), REQUIRED)},  # data alone, handed on to the services that keep it (SEC-108)
}
STACK = tuple(op for op in OPS if op.startswith("stack."))
# The ops that stream: the caller's input in, the output out, then an exit status.
STREAMS = {"sandbox.exec", "sandbox.logs", "image.build"}
# The ops that go on until their caller closes them, or what they are about ends.
LASTING = {"sandbox.attach", "sandbox.watch"}


def check(op, args):
    if op not in OPS:
        raise Refused(f"no operation {op!r}")
    args = args if args is not None else {}
    its = {name: v for name, v in args.items() if name not in OPS[op] and isinstance(v, dict)} if op == "stack.up" and isinstance(args, dict) else {}  # stack.py knows the driver
    return {**_record(OPS[op], op)({name: v for name, v in args.items() if name not in its} if its else args), **its}


def request(op, args):
    return {"v": VERSION, "op": op, "args": args}


def parse_request(data):
    """A request off the wire: (op, checked args), or Refused."""
    if not isinstance(data, dict) or set(data) - {"v", "op", "args"}:
        raise Refused("not a request")
    if data.get("v") != VERSION:
        raise Refused(f"API version {data.get('v')!r}: this broker speaks {VERSION}")
    return data.get("op"), check(data.get("op"), data.get("args"))


# --- sandbox.create: a body for Docker's API, never an argv ---------------------------------------
# A container's env holds the run's secrets (tokens, SSH keys): on a `docker create --env` command
# line they were in /proc/<pid>/cmdline, which every user on the host may read (#84). As the JSON
# body of POST /containers/create on Docker's socket, they are in no process's argv or environment.

def docker_name(owner, name):
    """What Docker calls the network `name` of the user `owner`."""
    return f"cs-{owner}-{name}"


def create_body(a, owner, sources=None, own_mounts=()):
    """POST /containers/create's body for a checked sandbox.create (its name goes in the query). `own_mounts`: what a run's own container is handed besides, {source: target}, to read alone.
    `sources`: what each mount's source is handed to docker as (the broker's staged copies), else
    the sources themselves. What `docker create` with the same flags would send. It is made on the first of its
    networks, and connected to the others before it starts: this API takes one."""
    first = a["networks"][0] if a["networks"] else None
    on = docker_name(owner, first["name"]) if first else "none"
    own = a["labels"].get(KIND) in OWN_KINDS
    host = {"NetworkMode": on, "Binds": [], "LogConfig": RUNS_LOG if own else LOG,
            **(CONFINED if own else CLOSED if "kvm" in a["features"] else {})}
    for n, m in enumerate(a["mounts"]):
        source = sources[n] if sources is not None else m["source"]
        host["Binds"].append(f"{source}:{m['target']}:{'ro' if m['readonly'] else 'rw'}")
    if own:
        host["Binds"] += [f"{source}:{target}:ro" for source, target in dict(own_mounts).items()]
    caps, devices = [], []
    for feature in dict.fromkeys(a["features"]):
        f = FEATURES[feature]
        caps += [c for c in f.get("CapAdd", []) if c not in caps]
        devices += [d for d in f.get("Devices", []) if d not in devices]
        if "Runtime" in f:
            host["Runtime"] = f["Runtime"]
    if caps:
        host["CapAdd"] = caps
    if devices:
        host["Devices"] = [{"PathOnHost": d, "PathInContainer": d, "CgroupPermissions": "rwm"} for d in devices]
    if a["host_gateway"]:
        host["ExtraHosts"] = ["host.docker.internal:host-gateway"]
    if a["drop_capabilities"]:
        host["CapDrop"], host["SecurityOpt"] = ["ALL"], ["no-new-privileges"]
    if a["remove"]:
        host["AutoRemove"] = True
    if a["init"]:
        host["Init"] = True
    body = {"Image": a["image"], "Env": [f"{k}={v}" for k, v in a["env"].items()],
            "Labels": {OWNER: str(owner), **a["labels"]}, "Tty": a["tty"],
            "OpenStdin": a["interactive"], "StdinOnce": a["interactive"] and not a["keep_input"], "AttachStdin": a["interactive"],
            "AttachStdout": True, "AttachStderr": True,
            "HostConfig": host}
    if first:
        body["NetworkingConfig"] = {"EndpointsConfig": {on: {"Aliases": first["aliases"]}}}
    for field, key in (("User", "user"), ("WorkingDir", "workdir")):
        if a[key] is not None:
            body[field] = a[key]
    if a["entrypoint"] is not None:
        body["Entrypoint"] = [a["entrypoint"]]
    if a["command"]:
        body["Cmd"] = list(a["command"])
    return body


class _UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.socket_path = path
        self.raw = None  # its socket, though http.client let go of it for an answer that goes on

    def connect(self):
        self.sock = self.raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)

    def hang_up(self):
        """Ended, whoever reads from it woken."""
        if self.raw is not None:
            with contextlib.suppress(OSError):
                self.raw.shutdown(socket.SHUT_RDWR)
        self.close()


def engine(socket_path, method, path, body=None, timeout=300):
    """A request to Docker's API on its unix socket `socket_path`: (its status, its answer: JSON, None for none);
    DockerFailed where it does not answer."""
    conn = _UnixHTTP(socket_path, timeout)
    try:
        conn.request(method, ENGINE + path, None if body is None else json.dumps(body),
                     {} if body is None else {"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
    except (OSError, http.client.HTTPException) as e:
        raise DockerFailed(f"Docker's API ({socket_path}) does not answer: {e}") from None
    finally:
        conn.close()
    try:
        return resp.status, json.loads(data) if data.strip() else None
    except ValueError:
        return resp.status, None


def said_no(what, status, answer):
    """The DockerFailed of a request Docker's API refused: its message."""
    message = answer.get("message") if isinstance(answer, dict) else None
    return DockerFailed(message or f"{what}: {status}")


def engine_create(socket_path, name, body, timeout=300):
    """A container created through Docker's API on its unix socket `socket_path`: its id, or DockerFailed."""
    status, answer = engine(socket_path, "POST", f"/containers/create?{urllib.parse.urlencode({'name': name})}", body, timeout)
    if status != 201 or not isinstance(answer, dict) or not isinstance(answer.get("Id"), str):
        raise said_no("docker create", status, answer)
    return answer["Id"]


def unix_socket(docker_host):
    """The socket path of a DOCKER_HOST, or a context's endpoint: unix:// only."""
    if not docker_host.startswith("unix://"):
        raise DockerFailed(f"Docker at {docker_host!r}: claude-sandbox creates containers through Docker's API "
                           "on a unix socket (unix://…), which keeps their environment off every command line")
    return docker_host[len("unix://"):]


# --- the argv of the other ops, from a checked request ---------------------------------------------

def start_argv(cid):
    return ["start", cid]


def stop_argv(a, cid):
    return ["stop", *(["--time", str(a["timeout"])] if a["timeout"] is not None else []), cid]


def remove_argv(a, cid):
    return ["rm", *(["--force"] if a["force"] else []), cid]


def exec_argv(a, cid):
    argv = ["exec"]
    for flag, key in (("--user", "user"), ("--workdir", "workdir")):
        if a[key] is not None:
            argv += [flag, a[key]]
    argv += [flag for flag, on in (("--interactive", a["interactive"]), ("--tty", a["tty"])) if on]
    return [*argv, cid, *a["command"]]


def logs_argv(a, cid):
    return ["logs", *(["--tail", str(a["tail"])] if a["tail"] is not None else []), cid]


def build_argv(a, owner=None):
    """`owner`: whose the image is (its OWNER label), as the caller's containers are."""
    argv = ["build", *(["--pull"] if a["pull"] else []), "--tag", a["tag"]]
    labels = {**a["labels"], **({OWNER: str(owner)} if owner is not None else {})}
    for k, v in labels.items():
        argv += ["--label", f"{k}={v}"]
    for k, v in a["build_args"].items():
        argv += ["--build-arg", f"{k}={v}"]
    if a["target"]:
        argv += ["--target", a["target"]]
    return [*argv, "-"]  # the context, a tar, on stdin


def disconnect_argv(network, cid):
    return ["network", "disconnect", "--force", network, cid]


def members_argv(network):
    """Every container of a network, running or not."""
    return ["ps", "--all", "--quiet", "--no-trunc", "--filter", f"network={network}"]


def network_remove_argv(network):
    return ["network", "rm", network]


def kill_argv(cid, signum):
    return ["kill", "--signal", str(signum), cid]


def list_argv(owner, a):
    argv = ["ps", "--all", "--quiet", "--no-trunc", "--filter", f"label={OWNER}={owner}"]
    for k, v in a.get("labels", {}).items():
        argv += ["--filter", f"label={k}={v}"]
    return argv


INSPECT_CONTAINERS = ["inspect", "--type", "container"]
INSPECT_IMAGES = ["image", "inspect"]
INFO = ["info", "--format", "{{json .}}"]
def images_argv(a):
    # --all: an image that has lost its tag is among them, which Docker 29 leaves out otherwise (INST-136).
    return ["images", "--all", "--quiet", "--no-trunc", *(["--filter", f"label={INPUTS}"] if a["built"] else []),
            *([a["reference"]] if a["reference"] else [])]


def removable(i, owner):
    """Whether image.remove may remove an image (`docker image inspect`'s JSON): one the sandbox's
    run built, the caller's (`owner`) or no one's (built before images had owners); and one built through this API for the caller that
    has lost its name (what a plugin had built and may not have, SBX-51)."""
    labels = (i.get("Config") or {}).get("Labels") or {}
    return INPUTS in labels and labels.get(OWNER, str(owner)) == str(owner) or labels.get(OWNER) == str(owner) and not i.get("RepoTags")


# --- what comes back: Docker's JSON, cut down to what the API says -------------------------------

UNSTARTED = "0001-01-01T00:00:00Z"  # when a container that never ran was started, as Docker has it
ENDED = ("exited", "dead", "removing")  # the states of a container that has run and runs no more


def container(c, owner):
    """A container of `owner`'s as sandbox.inspect and sandbox.list answer it, from `docker inspect`'s JSON; `networks`
    by the names they were made with, `exit` its status once it has ended."""
    state, mine = c.get("State") or {}, docker_name(owner, "")
    on = (c.get("NetworkSettings") or {}).get("Networks") or {}
    return {"id": c.get("Id", ""), "name": (c.get("Name") or "").lstrip("/"), "image": c.get("Image", ""),
            "state": state.get("Status", ""), "running": bool(state.get("Running")),
            "exit": state.get("ExitCode") if state.get("Status") in ENDED else None,
            "networks": {n.removeprefix(mine): (e or {}).get("IPAddress", "") for n, e in on.items() if n.startswith(mine)},
            "started": state.get("StartedAt", ""), "labels": (c.get("Config") or {}).get("Labels") or {},
            "mounts": [m.get("Destination", "") for m in c.get("Mounts") or []]}


def image(i):
    return {"id": i.get("Id", ""), "tags": i.get("RepoTags") or [], "labels": (i.get("Config") or {}).get("Labels") or {},
            "created": i.get("Created", "")}


def info(i):
    """Docker's runtimes and version, and which devices of FEATURES this machine has: /dev/net/tun, and of /dev/kvm the
    ID of the group it belongs to (RTM-05)."""
    return {"runtimes": sorted((i.get("Runtimes") or {}).keys()), "version": i.get("ServerVersion", ""),
            "tun": device("/dev/net/tun") is not None, "kvm": st.st_gid if (st := device("/dev/kvm")) is not None else False}


def device(path):
    """What stat(2) says of a character device; None where there is none."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found if stat.S_ISCHR(found.st_mode) else None


# --- a network (SEC-105) ---------------------------------------------------------------------------

def network_range(cidr):
    """The range the networks' addresses are from: ValueError where it is none a block fits in."""
    found = ipaddress.ip_network(cidr)
    if found.version != 4 or found.prefixlen > BLOCK:
        raise ValueError(f"{cidr} is no IPv4 range that holds a /{BLOCK}")
    return found


def network_body(a, owner, block):
    """POST /networks/create's body for a checked network.create: its name, labels and kind the caller's, the rest the
    sandbox's own."""
    return {"Name": docker_name(owner, a["name"]), "Driver": "bridge", "CheckDuplicate": True, "Internal": not a["outbound"],
            "EnableIPv6": False, "IPAM": {"Driver": "default", "Config": [{"Subnet": str(block)}]},
            "Options": {} if a["outbound"] else {mode: "isolated" for mode in GATEWAY_MODES},
            "Labels": {**a["labels"], OWNER: str(owner)}}


def outbound(n):
    """Which of RTM-08's two kinds a network of Docker's is."""
    return not n.get("Internal")


def subnets(n):
    """The IPv4 blocks of a network of Docker's."""
    found = []
    for c in ((n.get("IPAM") or {}).get("Config")) or []:
        with contextlib.suppress(ValueError):
            net = ipaddress.ip_network(c.get("Subnet") or "", strict=False)
            if net.version == 4:
                found.append(net)
    return found


def wrong_with(n, body, host):
    """What of `body` the network `n`, as Docker gives it back, is not, in words; "" where it is as asked. `host`:
    this machine's addresses (host_addresses), none of which may be on an isolated one (RTM-08)."""
    asked = ipaddress.ip_network(body["IPAM"]["Config"][0]["Subnet"])
    if n.get("Driver") != "bridge" or bool(n.get("Internal")) != body["Internal"]:
        return "it is not internal" if body["Internal"] else "it is no outbound bridge"
    if n.get("EnableIPv6"):
        return "it has IPv6"
    if [str(c.get("Subnet")) for c in ((n.get("IPAM") or {}).get("Config")) or []] != [str(asked)]:
        return f"its addresses are not {asked}"
    if any((n.get("Labels") or {}).get(k) != v for k, v in body["Labels"].items()):
        return "its owner or its labels are missing"
    if body["Options"]:
        if any((n.get("Options") or {}).get(k) != v for k, v in body["Options"].items()):
            return "its gateway modes are not isolated (Docker Engine 28.0 or later is needed)"
        for address in host(n["Id"]):
            if address.version == 6 or address in asked:
                return f"this machine has the address {address} on it"
    return ""


def host_addresses(network_id):
    """This machine's IPv4 addresses, each, and its IPv6 ones on the network's bridge but for the link's own, which no
    member of a network without IPv6 can be reached from."""
    found, last = [], ""
    with open("/proc/net/fib_trie") as f:
        for line in f:
            if "|--" in line:
                last = line.split()[-1]
            elif "/32 host LOCAL" in line:
                found.append(ipaddress.ip_address(last))
    with contextlib.suppress(FileNotFoundError):  # no IPv6 on this machine
        with open("/proc/net/if_inet6") as f:
            for line in f:
                address, _, _, scope, _, name = line.split()
                if name == f"br-{network_id[:12]}" and scope != "20":
                    found.append(ipaddress.ip_address(bytes.fromhex(address)))
    return found


# --- the wire: one JSON object a line ------------------------------------------------------------
# Client → broker: the request, then {"in": base64} … {"in_eof": true}, {"resize": [rows, cols]},
# {"signal": n}. Broker → client: {"out": base64}, {"err": base64}, then one of {"exit": n},
# {"result": …}, {"error": text}.

def frame(obj):
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def chunk(key, data):
    return {key: base64.b64encode(data).decode()}


def data(key, data):
    return frame(chunk(key, data))


def unpack(value):
    return base64.b64decode(value)


# --- running an op: the same for the broker and LocalDocker ---------------------------------------

class NoSuchContainer(Refused):
    """Not there, or not the caller's: to them the same."""


class NoSuchNetwork(NoSuchContainer):
    """The same of a network (SEC-106)."""


class DockerFailed(Exception):
    """docker itself said no (an image that is not there, a name taken): its stderr."""


class NoSuchImage(DockerFailed):
    """The image it was asked about is not there."""


def failed(argv, stderr):
    """The exception of a `docker` command that failed, by what it said."""
    message = stderr.strip() or f"docker {argv[0]} failed"
    return (NoSuchContainer if "No such container" in message else NoSuchImage if "No such image" in message else DockerFailed)(message)


MAKING = threading.Lock()  # one network at a time gets its block


# --- an attached container (RTM-16) -----------------------------------------------------------------

def word(what):
    """What an attached container is handed, as (its name, its value): {"in": bytes}, {"size": [rows, columns]} or
    {"signal": number}, one at a time; Refused for anything else, without repeating input."""
    if isinstance(what, dict) and len(what) == 1:
        [(name, value)] = what.items()
        if name == "in" and isinstance(value, (bytes, bytearray)):
            return name, bytes(value)
        if name == "size" and isinstance(value, (list, tuple)) and len(value) == 2 \
                and all(isinstance(n, int) and not isinstance(n, bool) and 0 < n < 1 << 16 for n in value):
            return name, list(value)
        if name == "signal" and isinstance(value, int) and not isinstance(value, bool) and value in SIGNALS:
            return name, value
    named = ", ".join(map(str, what)) if isinstance(what, dict) else type(what).__name__
    raise Refused(f"an attached container takes one of in (bytes), size ([rows, columns]) and signal (of {', '.join(map(str, sorted(SIGNALS)))}), "
                  f"not {named or 'nothing'} as it was given")


OUTPUTS = ("out", "err")
RECORDERS: dict = {}  # (Docker's socket, a container's id): the Recorder this process has of it
recording = threading.Lock()


class Opened:
    """A request to Docker's API whose answer goes on, about the container `cid`: made at once, answered as it is read."""

    def __init__(self, docker, cid, method, path, headers=None):
        self.conn = _UnixHTTP(docker.engine_socket(), None)
        self.resp = None
        try:
            self.conn.request(method, f"{ENGINE}/containers/{cid}{path}", headers=headers or {})
        except (OSError, http.client.HTTPException) as e:
            self.conn.close()
            raise DockerFailed(f"Docker's API does not answer: {e}") from None

    def answer(self):
        """The response; Docker's word where it refuses it."""
        if self.resp is None:
            try:
                self.resp = self.conn.getresponse()
                said = None if self.resp.status in (101, 200) else json.loads(self.resp.read() or b"{}")
            except (OSError, ValueError, http.client.HTTPException) as e:
                raise DockerFailed(f"Docker's API does not answer: {e}") from None
            if said is not None:
                if self.resp.status == 404:
                    raise NoSuchContainer(said.get("message") or "no such container")
                raise said_no("docker attach", self.resp.status, said)
        return self.resp

    def _read(self, size):
        """At most `size` bytes, once some came: b"" at the end. What an upgraded connection carries is past its response."""
        return self.resp.fp.read1(size) if self.resp.status == 101 else self.resp.read1(size)

    def output(self, tty):
        """What it carries of a container's output, (which, bytes) each: raw of a terminal, else in Docker's frames (a header
        of 8 bytes: which, size)."""
        self.answer()
        try:
            while tty:
                data = self._read(1 << 16)
                if not data:
                    return
                yield "out", data
            while True:
                head = b""
                while len(head) < 8:
                    more = self._read(8 - len(head))
                    if not more:
                        return
                    head += more
                size = int.from_bytes(head[4:8], "big")
                while size:
                    data = self._read(min(size, 1 << 16))
                    if not data:
                        return
                    size -= len(data)
                    yield "err" if head[0] == 2 else "out", data
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise DockerFailed(f"docker stopped answering: {e}") from None

    def close(self):
        self.conn.hang_up()


def logged(docker, cid, tty, follow):
    """What Docker's log has of a container's output, from its first byte, in the order it was logged."""
    log = Opened(docker, cid, "GET", f"/logs?follow={int(follow)}&stdout=1&stderr=1")
    try:
        yield from log.output(tty)
    finally:
        log.close()


class Recorder:
    """The latest output of a container, as it is printed, for its attachments (RTM-16). Docker logs a piece only at its
    newline, at 16 KiB or at the program's end, and shows it at once only to who is attached already: what waits for its
    newline when an attachment begins is to be had of neither. So this process attaches before it starts a container
    (`from_start`), and keeps the last KEPT bytes in the order they came; what was printed before those is Docker's log's,
    which holds each output's bytes up to there but for a last piece without its newline, which `before` has.

    A container another process started (this one before it was restarted) has a late recorder: it follows the log, and goes
    on with the live stream once it knows where in an output that began. It does as soon as that output has had a newline since
    and no other for SETTLED seconds, as where the program waits at a prompt: the last newline that came live is then the last
    one logged, and what stands before the one has to stand before the other. Until then the log has every line at once."""

    KEPT = 1 << 20
    BEFORE = 1 << 16  # bytes of each output kept from before those: more than Docker holds back
    SETTLED = 1.0  # seconds without a newline on either side: far more than Docker takes to log one
    LOOK = 0.1

    def __init__(self, docker, cid, tty, from_start):
        self.docker, self.cid, self.tty = docker, cid, tty
        self.changed = threading.Condition()  # over what follows
        self.events: list = []  # (which, bytes) from byte `base` of the whole output on
        self.base, self.total = 0, 0
        self.at = {which: 0 for which in OUTPUTS}  # each output's bytes before `base`
        self.count = {which: 0 for which in OUTPUTS}  # and all of them
        self.before = {which: b"" for which in OUTPUTS}
        self.over, self.ended = False, 0.0
        self.live = Opened(docker, cid, "POST", "/attach?stream=1&stdout=1&stderr=1", {"Upgrade": "tcp", "Connection": "Upgrade"}) if from_start else None
        if self.live is not None:
            self.live.answer()  # attached from here on
        threading.Thread(target=self._record if from_start else self._follow, daemon=True).start()

    # --- what is recorded -----------------------------------------------------------------------------

    def _add(self, which, data):
        """Called with `changed` held."""
        if not data:
            return
        self.events.append((which, data))
        self.count[which] += len(data)
        self.total += len(data)
        while self.total - self.base > self.KEPT and len(self.events) > 1:
            old, gone = self.events.pop(0)
            self.base += len(gone)
            self.at[old] += len(gone)
            self.before[old] = (self.before[old] + gone)[-self.BEFORE:]
        self.changed.notify_all()

    def _record(self):
        with contextlib.suppress(DockerFailed, NoSuchContainer):
            for which, data in self.live.output(self.tty):
                with self.changed:
                    self._add(which, data)
        self._over()

    def _over(self):
        if self.live is not None:
            self.live.close()
        with self.changed:
            self.over, self.ended = True, time.monotonic()
            self.changed.notify_all()
        running = True
        with contextlib.suppress(DockerFailed, NoSuchContainer, ValueError, LookupError):
            running = bool(self.docker.docker_inspect(self.cid)["State"]["Running"])
        if running:  # it was Docker that went, or the container is gone: whoever attaches next begins anew
            with recording:
                if RECORDERS.get((self.docker.engine_socket(), self.cid)) is self:
                    del RECORDERS[(self.docker.engine_socket(), self.cid)]

    # --- a late one --------------------------------------------------------------------------------------

    def _counted(self):
        """Each output's bytes that are logged."""
        found = {which: 0 for which in OUTPUTS}
        for which, data in logged(self.docker, self.cid, self.tty, False):
            found[which] += len(data)
        return found

    def _follow(self):
        self.held = {which: b"" for which in OUTPUTS}  # what came live last and has no place in the output yet
        self.place: dict = {}  # where in each the live stream goes on
        self.logged = {which: 0 for which in OUTPUTS}  # each one's bytes that the log told of
        self.line = {which: 0 for which in OUTPUTS}  # and where the last newline among them ends
        self.moved = {which: 0.0 for which in OUTPUTS}  # when either side had one last
        with contextlib.suppress(DockerFailed, NoSuchContainer):  # it is ending: the log has all of it
            self.live = Opened(self.docker, self.cid, "POST", "/attach?stream=1&stdout=1&stderr=1", {"Upgrade": "tcp", "Connection": "Upgrade"})
            self.live.answer()
            threading.Thread(target=self._live, daemon=True).start()
            threading.Thread(target=self._settle, daemon=True).start()
        with contextlib.suppress(DockerFailed, NoSuchContainer):
            for which, data in logged(self.docker, self.cid, self.tty, True):
                with self.changed:
                    if n := data.rfind(b"\n") + 1:
                        self.line[which], self.moved[which] = self.logged[which] + n, time.monotonic()
                    self._add(which, data[max(0, self.count[which] - self.logged[which]):])
                    self.logged[which] += len(data)
        self._over()

    def _live(self):
        with contextlib.suppress(DockerFailed, NoSuchContainer):
            for which, data in self.live.output(self.tty):
                with self.changed:
                    if which in self.place:
                        self._add(which, data[max(0, self.count[which] - self.place[which]):])
                        self.place[which] += len(data)
                        continue
                    self.held[which] = (self.held[which] + data)[-self.KEPT:]  # more than Docker holds back
                    if b"\n" in data:
                        self.moved[which] = time.monotonic()

    def _settled(self):
        """Called with `changed` held: the outputs whose place is to be had now, and how much the log told of each."""
        now = time.monotonic()
        return {which: self.logged[which] for which in OUTPUTS
                if which not in self.place and b"\n" in self.held[which] and now - self.moved[which] >= self.SETTLED}

    def _settle(self):
        while True:
            with self.changed:
                if self.over or len(self.place) == len(OUTPUTS):
                    return
                found = self._settled()
            if found:
                with contextlib.suppress(DockerFailed, NoSuchContainer):
                    there = self._counted()  # nothing of the log is still on its way here
                    with self.changed:
                        for which, seen in self._settled().items():
                            if found.get(which) == seen == there[which]:
                                self._placed(which)
            time.sleep(self.LOOK)

    def _placed(self, which):
        """Called with `changed` held: the live stream's bytes of the output put to their place, where they fit there."""
        held, line = self.held[which], self.line[which]
        n = held.rfind(b"\n") + 1
        began = line - n
        kept = self.before[which] + b"".join(data for w, data in self.events if w == which)
        first = self.count[which] - len(kept)  # of the output's bytes, the first of `kept`
        both = max(began, first)  # from there to the newline both have them
        if began < 0 or both < line and kept[both - first:line - first] != held[both - began:n]:
            self.moved[which] = time.monotonic()  # the log is later than it should be: looked at again
            return
        self._add(which, held[self.count[which] - began:])
        self.place[which], self.held[which] = began + len(held), b""

    # --- what an attachment reads --------------------------------------------------------------------------

    def read(self, start, closed):
        """Each output from its byte `start[which]` on, (which, bytes) each, until it is over or `closed()` (see wake). What Docker's
        log has of it comes in the log's order, the rest as it was printed: the log holds a piece back until its newline, and has
        what the other output printed meanwhile before it. So a reader's place is one in each output, and nothing of either is lost
        or doubled where the one order goes over into the other, however far behind the reader is."""
        mine = dict(start)
        while True:
            with self.changed:
                self.changed.wait_for(lambda: closed() or self.over or any(self.count[which] > mine[which] for which in OUTPUTS))
                if closed() or not any(self.count[which] > mine[which] for which in OUTPUTS):
                    return
                at, before = dict(self.at), dict(self.before)
                events = list(self.events)
            older = self._older(at, before, dict(mine)) if any(mine[which] < at[which] for which in OUTPUTS) else ()
            for which, data in older:
                mine[which] += len(data)
                yield which, data
            for which, data in events:
                data, at[which] = data[max(0, mine[which] - at[which]):], at[which] + len(data)
                if data:
                    mine[which] += len(data)
                    yield which, data

    def _older(self, counts, before, got):
        """Each output from its byte `got` to `counts`, where what is kept begins: what the log has of it, then what waited
        for its newline there."""
        while True:
            seen = {which: 0 for which in OUTPUTS}
            for which, data in logged(self.docker, self.cid, self.tty, False):
                new = data[max(0, got[which] - seen[which]):max(0, counts[which] - seen[which])]
                seen[which] += len(data)
                if new:
                    got[which] += len(new)
                    yield which, new
            if all(counts[which] - got[which] <= len(before[which]) for which in OUTPUTS):
                break
            time.sleep(0.05)  # Docker is about to log it
        for which in OUTPUTS:
            if (missing := counts[which] - got[which]) > 0:  # a reader may be ahead of these
                yield which, before[which][-missing:]

    def wake(self):
        with self.changed:
            self.changed.notify_all()


def record(docker, cid, tty, from_start):
    """This process's recorder of the container, begun where there is none, or as it is started (again); those of containers
    long over let go of."""
    key = (docker.engine_socket(), cid)
    with recording:
        if from_start:
            RECORDERS.pop(key, None)
        for old in [k for k, r in RECORDERS.items() if r.over and time.monotonic() - r.ended > 60]:
            del RECORDERS[old]
        if key not in RECORDERS:
            RECORDERS[key] = Recorder(docker, cid, tty, from_start)
        return RECORDERS[key]


class Attachment:
    """What the container `cid` printed, each output from its byte `start[which]` (0 where that is left out) on, then what comes, as it comes, and
    at its end {"exit": status}: iterated, {"out" | "err": bytes} each. send() hands it {"in": bytes}, {"size": [rows,
    columns]} and {"signal": number}, close() ends it from any thread; neither ends the container nor its input."""

    # What ends an attachment by its keys on Docker: a byte that no text in UTF-8 holds, so that none of the caller's does.
    KEYS = "%FF,%FF"

    def __init__(self, docker, cid, start, tty):
        self.docker, self.cid, self.start, self.tty = docker, cid, {which: start.get(which, 0) for which in OUTPUTS}, tty
        self.closed = False
        self.typing = None  # the connection its input goes to, once there is any
        self.input = threading.Lock()  # one piece of input after the other
        self.ended: queue.Queue = queue.Queue()
        self.waiting = Opened(docker, cid, "POST", "/wait?condition=not-running")  # before its output is read: it may be gone after
        try:
            running = bool((docker.docker_inspect(cid).get("State") or {}).get("Running"))
            with recording:
                self.recorder = RECORDERS.get((docker.engine_socket(), cid))
            if self.recorder is None and running:
                self.recorder = record(docker, cid, tty, False)
        except BaseException:
            self.waiting.close()
            raise
        threading.Thread(target=self._wait, daemon=True).start()

    def _wait(self):
        try:
            self.ended.put(json.loads(self.waiting.answer().read())["StatusCode"])
        except Exception as e:  # noqa: BLE001 - said by whoever reads the output to its end
            self.ended.put(e if isinstance(e, DockerFailed) else DockerFailed(f"docker does not say how the container ended: {e}"))

    def _output(self):
        if self.recorder is not None:
            yield from self.recorder.read(self.start, lambda: self.closed)
            return
        left = dict(self.start)  # it has ended: the log has all of it
        for which, data in logged(self.docker, self.cid, self.tty, False):
            if self.closed:
                return
            if left[which] < len(data):
                yield which, data[left[which]:]
            left[which] = max(0, left[which] - len(data))

    def __iter__(self):
        try:
            for which, data in self._output():
                yield {which: data}
            code = self.ended.get()
            if self.closed:
                return
            if isinstance(code, Exception):
                raise code
            yield {"exit": code}
        except DockerFailed:
            if not self.closed:
                raise
        finally:
            self.close()

    def send(self, what):
        """One word(); what comes too late, once the container has ended, goes nowhere."""
        name, value = word(what)
        if name == "in":
            self._type(value)
        elif name == "size":
            self.docker.engine("POST", f"/containers/{self.cid}/resize?h={value[0]}&w={value[1]}")
        else:
            with contextlib.suppress(DockerFailed, NoSuchContainer):  # it has ended
                self.docker.run(kill_argv(self.cid, value))

    def _type(self, data):
        with self.input:
            if self.closed:
                return
            if self.typing is None:
                typing = Opened(self.docker, self.cid, "POST", f"/attach?stream=1&stdin=1&detachKeys={self.KEYS}",
                                {"Upgrade": "tcp", "Connection": "Upgrade"})
                typing.answer()
                self.typing = typing
            with contextlib.suppress(OSError):
                self.typing.conn.raw.sendall(data)

    def close(self):
        self.closed = True
        self.waiting.close()
        if self.typing is not None:
            self.typing.close()
        if self.recorder is not None:
            self.recorder.wake()
        self.ended.put(None)


# --- watched containers (RTM-15) --------------------------------------------------------------------

class Watch:
    """The caller's containers of `labels`: iterated, first the list of those there are, as sandbox.inspect answers
    each, then {"started": container}, {"ended": container} and {"removed": name} as Docker tells of it, until close(),
    from any thread; DockerFailed once Docker answers no more."""

    LOOK = 10.0  # seconds between two looks at whether Docker still answers: it may be there, and stuck

    def __init__(self, docker, labels):
        self.docker, self.labels, self.closed = docker, labels, False
        self.known: dict = {}  # id: the container as last told
        wanted = [f"{OWNER}={docker.owner}", *(f"{k}={v}" for k, v in labels.items())]
        asked = urllib.parse.urlencode({"since": f"{time.time() - 1:.6f}", "filters": json.dumps(
            {"type": ["container"], "event": ["create", "start", "die", "destroy"], "label": wanted})})
        self.over = threading.Event()
        self.conn = _UnixHTTP(docker.engine_socket(), None)
        try:  # before the list is taken: what happens meanwhile is told too
            self.conn.request("GET", f"{ENGINE}/events?{asked}")
            self.events = self.conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            self.conn.close()
            raise DockerFailed(f"Docker's API does not answer: {e}") from None
        if self.events.status != 200:
            self.conn.close()
            raise DockerFailed(f"docker events: {self.events.status} {self.events.reason}")
        threading.Thread(target=self._look, daemon=True).start()

    def _look(self):
        while not self.over.wait(self.LOOK):
            try:
                self.docker.engine("GET", "/_ping", timeout=self.LOOK)
            except DockerFailed:
                self.conn.hang_up()  # what reads its events hears that they ended
                return

    def __iter__(self):
        try:
            there = self.docker.listed({"labels": self.labels, "name": None})
            self.known = {c["id"]: c for c in there}
            yield there
            while line := self.events.readline():
                event = json.loads(line)
                yield from self._told(event.get("Action"), event.get("Actor") or {}, event.get("time") or time.time())
            if not self.closed:
                raise DockerFailed("docker stopped telling of its containers")
        except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
            if not self.closed:
                raise DockerFailed(f"docker stopped telling of its containers: {e}") from None
        except DockerFailed:
            if not self.closed:
                raise
        finally:
            self.close()

    def _told(self, action, actor, when):
        """What an event is told as. What is known tells an event of before the list from a new one."""
        cid, said = actor.get("ID"), actor.get("Attributes") or {}
        before = self.known.get(cid)
        if action == "destroy":
            if before is not None:
                del self.known[cid]
                yield {"removed": before["name"]}
            return
        now = self._now(cid, before, said, when)
        if action == "create":
            self.known.setdefault(cid, {**now, "state": "created", "running": False, "started": UNSTARTED})
        elif action == "start" and (before is None or before["started"] != now["started"]):
            self.known[cid] = {**now, "state": "running", "running": True, "exit": None}
            yield {"started": self.known[cid]}
        elif action == "die" and before is not None and before["running"]:
            self.known[cid] = {**now, "state": "exited", "running": False, "exit": int(said.get("exitCode") or 0)}
            yield {"ended": self.known[cid]}

    def _now(self, cid, before, said, when):
        """The container as it is; gone already, as it was last told or the event has it, started then."""
        try:
            return container(self.docker.docker_inspect(cid), self.docker.owner)
        except NoSuchContainer:
            return {"networks": {}, "mounts": [], "id": cid, "name": said.get("name", ""), "image": said.get("image", ""),
                    "labels": {k: v for k, v in said.items() if LABEL_KEY.match(k)}, "state": "exited", "running": False, "exit": None,
                    **(before or {}), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when))}

    def close(self):
        self.closed = True
        self.over.set()
        self.conn.hang_up()


# --- running an op: the same for the broker and LocalDocker ---------------------------------------

class Executor:
    """What each op runs, once checked: the one place an op becomes `docker` argv. The broker and
    LocalDocker differ only in the hooks: how docker is run (`run`, `stream`), and what the broker
    checks beyond a request's own fields (`resolve`, `admit`, `stage`, `started`, `removed`)."""

    owner = 0

    def run(self, argv):  # docker's stdout, or DockerFailed
        raise NotImplementedError

    def engine_socket(self):  # the path of Docker's API's socket
        raise NotImplementedError

    def network_range(self):  # where the networks' addresses are from (INST-144)
        raise NotImplementedError

    def engine_create(self, name, body):  # POST /containers/create on Docker's socket: the id
        return engine_create(self.engine_socket(), name, body)

    def engine(self, method, path, body=None, timeout=300):  # another request there: (status, answer)
        return engine(self.engine_socket(), method, path, body, timeout)

    def stream(self, argv, tty, interactive):  # docker with the caller's stdio: its exit status
        raise NotImplementedError

    def resolve(self, name, services=False):
        """The id of the caller's container `name` (its name, its id or the first 12 characters of it, at least); what is
        not there and what is not the caller's are the same to them: NoSuchContainer (SEC-106). So is a container of the services'
        stack, though it has the caller's label, but for what asks for `services` too (SEC-119)."""
        missing = NoSuchContainer(f"no such container: {name}")
        try:
            found = self.docker_inspect(name)
        except NoSuchContainer:
            raise missing from None
        cid = found.get("Id") or ""
        named = (found.get("Name") or "").lstrip("/") == name or len(name) >= 12 and cid.startswith(name)
        labels = (found.get("Config") or {}).get("Labels") or {}
        if not named or labels.get(OWNER) != str(self.owner) or labels.get(OF_PROJECT) == PROJECT and not services:
            raise missing
        return cid

    def network(self, name):
        """The caller's network `name`, as Docker gives it; what is not there and what is not the caller's: NoSuchNetwork."""
        on = docker_name(self.owner, name)
        status, found = self.engine("GET", f"/networks/{on}")
        if status not in (200, 404):
            raise said_no("docker network inspect", status, found)
        if status == 404 or found.get("Name") != on or (found.get("Labels") or {}).get(OWNER) != str(self.owner):
            raise NoSuchNetwork(f"no such network: {name}")
        return found

    def admit(self, a):  # what container is asked for (sandbox.create): the image to make it of
        return a["image"]

    def stage(self, mounts):  # what docker is handed for each mount's source
        return None

    def own_mounts(self):  # what each of a run's own containers has mounted besides, {source: target} (STK-40, STK-16): root's to say
        return {}

    def unstage(self):  # a create that failed: what stage() made goes
        pass

    def created(self, cid):
        pass

    def started(self, cid):  # a container started: its staged mounts may go
        pass

    def removed(self, cid):
        pass

    def docker_inspect(self, cid):  # docker's own JSON of a container (not Docker.inspect, the API's)
        return json.loads(self.run([*INSPECT_CONTAINERS, cid]))[0]

    def inspected(self, ids):
        """docker's own JSON of each of the containers that is still there: others come and go meanwhile."""
        if not ids:
            return []
        try:
            return json.loads(self.run([*INSPECT_CONTAINERS, *ids]))
        except NoSuchContainer:
            found = []
            for cid in ids:
                with contextlib.suppress(NoSuchContainer):
                    found.append(self.docker_inspect(cid))
            return found

    def inspected_images(self, ids):
        """docker's own JSON of each of the images that is still there: others are removed meanwhile, by another session or by hand."""
        if not ids:
            return []
        try:
            return json.loads(self.run([*INSPECT_IMAGES, *ids]))
        except NoSuchImage:
            found = []
            for iid in ids:
                with contextlib.suppress(NoSuchImage):
                    found += json.loads(self.run([*INSPECT_IMAGES, iid]))
            return found

    def listed(self, a):
        found = [container(c, self.owner) for c in self.inspected(self.run(list_argv(self.owner, a)).split())]
        return [c for c in found if a["name"] is None or c["name"] == a["name"]]

    # --- networks (SEC-105, SEC-106) -------------------------------------------------------------------

    def networks(self):
        """Every network of this machine's Docker, as it lists them (which says no members)."""
        status, found = self.engine("GET", "/networks")
        if status != 200 or not isinstance(found, list):
            raise said_no("docker network ls", status, found)
        return found

    def make_network(self, a):
        """A network of the caller's, made and read back; one of that name and kind that is there is kept."""
        with MAKING:
            there, name = self.networks(), docker_name(self.owner, a["name"])
            found = next((n for n in there if n.get("Name") == name), None)
            if found is not None:
                try:
                    self._same(a, self.network(a["name"]))
                except NoSuchNetwork:
                    raise DockerFailed(f"network {a['name']!r}: its name is taken") from None
                return
            mine = sum(1 for n in there if (n.get("Labels") or {}).get(OWNER) == str(self.owner))
            if mine >= NETWORKS:
                raise Refused(f"network {a['name']!r}: you have {mine} networks, of {NETWORKS} at most")
            within, taken = self.network_range(), [block for n in there for block in subnets(n)]
            for block in within.subnets(new_prefix=BLOCK):
                if any(block.overlaps(t) for t in taken):
                    continue
                body = network_body(a, self.owner, block)
                status, answer = self.engine("POST", "/networks/create", body)
                if status == 201 and isinstance(answer, dict) and answer.get("Id"):
                    self._read_back(a["name"], answer["Id"], body)
                    return
                e = said_no("docker network create", status, answer)
                if "overlap" not in str(e):  # with one another process made meanwhile: the next block, then
                    raise e
            raise DockerFailed(f"network {a['name']!r}: the address range {within} has no free /{BLOCK} left")

    def _read_back(self, name, nid, body):
        """RTM-09: what Docker made of `body` is what was asked, or is gone again."""
        try:
            status, found = self.engine("GET", f"/networks/{nid}")
            wrong = wrong_with(found, body, host_addresses) if status == 200 else f"it cannot be read back ({status})"
        except Exception as e:  # noqa: BLE001 - whatever it was: it is not known to be as asked
            wrong = f"it cannot be read back: {e}"
        if wrong:
            self.run(network_remove_argv(nid))
            raise DockerFailed(f"network {name!r}: docker did not make it as asked: {wrong}")

    def _same(self, a, found):
        """RTM-09: a network that is there is what is asked for, or is not answered as if it were."""
        if outbound(found) != a["outbound"]:
            raise Refused(f"network {a['name']!r}: there is one of that name of another kind")
        body = network_body(a, self.owner, next(iter(subnets(found)), "0.0.0.0/32"))
        if wrong := wrong_with(found, {**body, "Labels": {OWNER: str(self.owner)}}, host_addresses):
            raise DockerFailed(f"network {a['name']!r}: there is one of that name, but {wrong}")

    def join(self, network, cid, aliases):
        """The container `cid` put on a network of the caller's; it leaves Docker's `none` first, beside which there is no other."""
        if "none" in ((self.docker_inspect(cid).get("NetworkSettings") or {}).get("Networks") or {}):
            self.run(disconnect_argv("none", cid))
        status, answer = self.engine("POST", f"/networks/{network['Id']}/connect", {"Container": cid, "EndpointConfig": {"Aliases": aliases}})
        if status != 200:
            raise said_no("docker network connect", status, answer)

    def on_networks(self, a):
        """sandbox.create's networks, each the caller's, before anything is made."""
        return [(self.network(n["name"]), n["aliases"]) for n in a["networks"]]

    def network_listed(self, n):
        """A network of the caller's as network.list answers it; None where it is gone meanwhile."""
        status, found = self.engine("GET", f"/networks/{n['Id']}")
        if status == 404:
            return None
        if status != 200:
            raise said_no("docker network inspect", status, found)
        return {"name": found["Name"].removeprefix(docker_name(self.owner, "")), "outbound": outbound(found),
                "labels": {k: v for k, v in (found.get("Labels") or {}).items() if k != OWNER},
                "members": sorted(c.get("Name", "") for c in (found.get("Containers") or {}).values())}

    def execute(self, op, args):
        """A checked op's answer: its result, or for a streaming op its exit status. What docker
        answers that is not what it should (no JSON where JSON belongs) is DockerFailed."""
        try:
            return self._execute(op, args)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise DockerFailed(f"docker answered {op} with what it should not: {e!r}") from None

    def _execute(self, op, args):
        a = check(op, args)
        if op == "sandbox.create":
            own_kind(a, self.owner)
            a = {**a, "image": self.admit(a)}
            networks = self.on_networks(a)
            sources = self.stage(a["mounts"])
            try:
                cid = self.engine_create(a["name"], create_body(a, self.owner, sources, self.own_mounts()))
            except BaseException:
                self.unstage()
                raise
            self.created(cid)
            try:
                for network, aliases in networks[1:]:
                    self.join(network, cid, aliases)
            except BaseException:
                self.run(remove_argv({"force": True}, cid))
                self.removed(cid)
                raise
            return {"id": cid}
        if op == "sandbox.start":
            cid = self.resolve(a["id"])
            config = self.docker_inspect(cid).get("Config") or {}
            if (config.get("Labels") or {}).get(KIND) not in OWN_KINDS:  # nobody attaches to a run's own processes
                with contextlib.suppress(DockerFailed, NoSuchContainer):  # attached to later all the same (a late recorder)
                    record(self, cid, bool(config.get("Tty")), True)
            self.run(start_argv(cid))
            self.started(cid)
            return {}
        if op == "sandbox.stop":
            self.run(stop_argv(a, self.resolve(a["id"])))
            return {}
        if op == "sandbox.remove":
            cid = self.resolve(a["id"])
            self.run(remove_argv(a, cid))
            self.removed(cid)
            return {}
        if op == "sandbox.exec":
            return self.stream(exec_argv(a, self.resolve(a["id"])), a["tty"], a["interactive"])
        if op == "sandbox.logs":
            return self.stream(logs_argv(a, self.resolve(a["id"])), False, False)
        if op == "sandbox.attach":
            cid = self.resolve(a["id"])
            return Attachment(self, cid, a["start"], bool((self.docker_inspect(cid).get("Config") or {}).get("Tty")))
        if op == "sandbox.watch":
            return Watch(self, a["labels"])
        if op == "sandbox.inspect":
            return container(self.docker_inspect(self.resolve(a["id"], services=True)), self.owner)
        if op == "sandbox.list":
            return self.listed(a)
        if op == "network.create":
            self.make_network(a)
            return {}
        if op == "network.connect":
            network = self.network(a["network"])
            self.join(network, self.resolve(a["id"], services=True), a["aliases"])
            return {}
        if op == "network.disconnect":
            network = self.network(a["network"])
            self.run(disconnect_argv(network["Id"], self.resolve(a["id"], services=True)))
            return {}
        if op == "network.remove":
            network = self.network(a["network"])
            # Those that do not run too, which Docker does not say are on it: one could never start again without it.
            for cid in dict.fromkeys([*(network.get("Containers") or {}), *self.run(members_argv(network["Id"])).split()]):
                with contextlib.suppress(DockerFailed, NoSuchContainer):  # it left, or ended, meanwhile
                    self.run(disconnect_argv(network["Id"], cid))
            self.run(network_remove_argv(network["Id"]))
            return {}
        if op == "network.list":
            wanted = {OWNER: str(self.owner), **a["labels"]}
            mine = [n for n in self.networks() if wanted.items() <= (n.get("Labels") or {}).items()
                    and n.get("Name", "").startswith(docker_name(self.owner, ""))]
            return [found for found in map(self.network_listed, mine) if found is not None]
        if op == "image.build":
            return self.stream(build_argv(a, self.owner), False, True)
        if op == "image.list":
            ids = list(dict.fromkeys(self.run(images_argv(a)).split()))
            return [image(i) for i in self.inspected_images(ids)]
        if op == "image.remove":
            removed, kept = [], []
            for iid in dict.fromkeys(a["ids"]):
                try:  # one at a time: one in use (or gone) stops none of the others
                    found = json.loads(self.run([*INSPECT_IMAGES, iid]))[0]
                    if not removable(found, self.owner):
                        kept.append({"id": iid, "reason": "it is not the sandbox's to remove: neither one that its run built for you, nor one without a name that was built for you"})
                        continue
                    self.run(["rmi", found["Id"]])
                    removed.append(found["Id"])
                except DockerFailed as e:
                    if "no such image" not in str(e).lower():  # RTM-20: one that is gone is in neither
                        kept.append({"id": iid, "reason": str(e)})
            return {"removed": removed, "kept": kept}
        if op == "host.info":
            return info(json.loads(self.run(INFO)))
        raise Refused(f"no operation {op!r}")
