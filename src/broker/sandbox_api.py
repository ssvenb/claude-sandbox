"""The sandbox Docker API (#156): the operations claude-sandbox runs on the host's Docker, typed.

Shared by the broker (broker.py, as root, which checks a request and runs it) and by its client
(src/contract/host/sandbox_docker.py: BrokerDocker over the broker's socket, LocalDocker running
`docker` itself where there is no broker). Both build the very same `docker` argv from a checked
request, here, so the two cannot drift apart; nothing else in claude-sandbox speaks Docker's CLI.

A request is {"v": 1, "op": OP, "args": {...}}; OPS says what each op takes. `check(op, args)`
refuses an unknown op, an unknown field, a value of the wrong type or outside what it allows, and
returns the args with their defaults. Standard library only: the broker runs as `python3 -I` from
root's copy of this directory.
"""
from __future__ import annotations

import base64
import json
import re

VERSION = 1
OWNER = "claude-sandbox.owner"  # set by whoever creates a container: whose it is (the caller's uid)
LABEL_PREFIX = "claude-sandbox."  # the only labels a request may set
IMAGE_TAG = re.compile(r"(claude-agent|claude-sandbox-[a-z0-9._-]+)(:[A-Za-z0-9_.-]{1,128})?\Z")
IMAGE_ID = re.compile(r"(sha256:)?[0-9a-f]{12,64}\Z")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
USER = re.compile(r"[A-Za-z0-9_.-]{1,64}(:[A-Za-z0-9_.-]{1,64})?\Z")
LABEL_KEY = re.compile(r"claude-sandbox\.[a-z0-9_.-]{1,64}\Z")
HOST_IP = re.compile(r"(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}|[0-9A-Fa-f:]{2,39})\Z")

# What a plugin may add to a container, by name, and the flags each one is.
FEATURES = {
    "tun": ["--cap-add=NET_ADMIN", "--device=/dev/net/tun"],  # netbird's WireGuard, in its own netns
    "net_admin": ["--cap-add=NET_ADMIN"],
    "kvm": ["--device=/dev/kvm"],  # permissions' kvm option
    "sysbox": ["--runtime=sysbox-runc"],  # permissions' docker option: a Docker daemon of its own
}
# Every flag a `docker` argv built here may carry (create_argv & co.): the test that it carries
# nothing else is how a request's fields stay fields.
FLAGS = {
    "--label", "--pull", "--name", "--interactive", "--tty", "--rm", "--init", "--env", "--volume",
    "--publish", "--network", "--user", "--workdir", "--entrypoint", "--add-host", "--cap-drop",
    "--security-opt", "--attach", "--force", "--time", "--follow", "--tail", "--quiet", "--tag",
    "--build-arg", "--target", "--type", "--format", "--no-trunc", "--all", "--filter",
    *(flag.split("=")[0] for flags in FEATURES.values() for flag in flags),
}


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


def _choice(allowed, what):
    def check(v):
        if v not in allowed:
            raise Refused(f"{what} {v!r} (allowed: {', '.join(sorted(allowed))})")
        return v
    return check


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


def _env(v):
    if not isinstance(v, dict):
        raise Refused(f"env is not a map: {v!r}")
    for k, val in v.items():
        _str(ENV_NAME, "environment variable")(k)
        _str(what=f"the value of {k}")(val)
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
PORT = _record({"container": (_int(1, 65535, "container port"), REQUIRED),
                "host_ip": (_str(HOST_IP, "host address"), "127.0.0.1"),
                "host_port": (_optional(_int(1024, 65535, "host port")), None)}, "port")
ID = (_str(NAME, "container"), REQUIRED)

OPS = {
    "sandbox.create": {
        "name": (_str(NAME, "name"), REQUIRED),
        "image": (_image, REQUIRED),
        "env": (_env, dict),
        "mounts": (_list(MOUNT), list),
        "features": (_list(_feature), list),
        "ports": (_list(PORT), list),
        "network": (_choice({"bridge", "none"}, "network"), "bridge"),
        "user": (_optional(_str(USER, "user")), None),
        "workdir": (_optional(_path), None),
        "entrypoint": (_optional(_text), None),
        "command": (_list(_text), list),
        "labels": (_labels, dict),
        "interactive": (_bool, False),
        "tty": (_bool, False),
        "remove": (_bool, False),  # once it exits
        "init": (_bool, False),
        "host_gateway": (_bool, False),  # host.docker.internal: the host's own services
        "drop_capabilities": (_bool, False),  # every one, and no-new-privileges (no sudo in there then)
    },
    "sandbox.start": {"id": ID, "attach": (_bool, False), "interactive": (_bool, False)},
    "sandbox.stop": {"id": ID, "timeout": (_optional(_int(0, 3600, "timeout")), None)},
    "sandbox.remove": {"id": ID, "force": (_bool, False)},
    "sandbox.exec": {"id": ID, "command": (_list(_text), REQUIRED), "env": (_env, dict),
                     "user": (_optional(_str(USER, "user")), None), "workdir": (_optional(_path), None),
                     "interactive": (_bool, False), "tty": (_bool, False)},
    "sandbox.list": {"name": (_optional(_str(NAME, "name")), None), "labels": (_labels, dict)},
    "sandbox.inspect": {"id": ID},
    "sandbox.logs": {"id": ID, "follow": (_bool, False), "tail": (_optional(_int(0, 1 << 20, "tail")), None)},
    "image.build": {"tag": (_str(IMAGE_TAG, "image tag"), REQUIRED), "build_args": (_env, dict),
                    "labels": (_labels, dict), "target": (_optional(_str(NAME, "target")), None),
                    "quiet": (_bool, False)},
    "image.list": {"reference": (_optional(_str(IMAGE_TAG, "image")), None)},
    "image.prune": {},
    "host.info": {},
}
# The ops that stream: the caller's input in, the output out, then an exit status.
STREAMS = {"sandbox.start", "sandbox.exec", "sandbox.logs", "image.build"}


def check(op, args):
    if op not in OPS:
        raise Refused(f"no operation {op!r}")
    return _record(OPS[op], op)(args if args is not None else {})


def request(op, args):
    return {"v": VERSION, "op": op, "args": args}


def parse_request(data):
    """A request off the wire: (op, checked args), or Refused."""
    if not isinstance(data, dict) or set(data) - {"v", "op", "args"}:
        raise Refused("not a request")
    if data.get("v") != VERSION:
        raise Refused(f"API version {data.get('v')!r}: this broker speaks {VERSION}")
    return data.get("op"), check(data.get("op"), data.get("args"))


# --- the argv, from a checked request -------------------------------------------------------------

# Names the docker client, the Go runtime or the C library it may link read from docker's own
# environment (#84). An env value goes to docker as `--env NAME` alone, the value in docker's
# environment (which only its own user and root may read, unlike its command line), unless its name
# is one of these: those stay `--env NAME=VALUE`, so a request never sets docker's own (or, in the
# broker, root's) PATH, LD_PRELOAD or DOCKER_HOST. Matched case-blind; one too many only stays visible.
DOCKER_READS = re.compile(
    r"(PATH|HOME|USER|LOGNAME|SHELL|PWD|TMPDIR|TZ|TZDIR|LANG|LANGUAGE|TERM|TERMINFO|NO_COLOR|"
    r"GCONV_PATH|LOCPATH|NLSPATH|HOSTALIASES|RES_OPTIONS|LOCALDOMAIN|GLIBC_TUNABLES|NIS_PATH|"
    r"SSH_AUTH_SOCK|SSH_ASKPASS|SSH_ASKPASS_REQUIRE|DISPLAY|"
    r"GO[A-Z0-9]*|"  # the Go runtime's (GODEBUG, GOMAXPROCS, …): never an underscore
    r"(LC|LD|MALLOC|DOCKER|BUILDX|BUILDKIT|COMPOSE|SSL|XDG|OTEL|NOTARY|TERMINFO)_.*|"
    r".*_(PROXY|PATH|DIR|DIRS|FILE|SOCK|CONFIG))\Z", re.IGNORECASE)


def hidden_env(env):
    """Of a checked env, what goes in docker's environment, not on its command line."""
    return {k: v for k, v in env.items() if not DOCKER_READS.match(k)}


def env_argv(env):
    argv = []
    for k, v in env.items():
        argv += ["--env", k if not DOCKER_READS.match(k) else f"{k}={v}"]
    return argv


def create_argv(a, owner, sources=None):
    """`docker create` for a checked sandbox.create. `sources`: what each mount's source is handed
    to docker as (the broker's staged copies), else the sources themselves."""
    argv = ["create", "--label", f"{OWNER}={owner}", "--pull", "never", "--name", a["name"]]
    argv += [flag for flag, on in (("--interactive", a["interactive"]), ("--tty", a["tty"]), ("--rm", a["remove"]),
                                   ("--init", a["init"])) if on]
    argv += env_argv(a["env"])
    for n, m in enumerate(a["mounts"]):
        source = sources[n] if sources is not None else m["source"]
        argv += ["--volume", f"{source}:{m['target']}:{'ro' if m['readonly'] else 'rw'}"]
    for p in a["ports"]:
        host_ip = f"[{p['host_ip']}]" if ":" in p["host_ip"] else p["host_ip"]
        argv += ["--publish", f"{host_ip}:{p['host_port'] or ''}:{p['container']}"]
    argv += ["--network", a["network"]]
    for feature in dict.fromkeys(a["features"]):
        argv += FEATURES[feature]
    if a["host_gateway"]:
        argv += ["--add-host", "host.docker.internal:host-gateway"]
    if a["drop_capabilities"]:
        argv += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    for flag, key in (("--user", "user"), ("--workdir", "workdir"), ("--entrypoint", "entrypoint")):
        if a[key] is not None:
            argv += [flag, a[key]]
    for k, v in a["labels"].items():
        argv += ["--label", f"{k}={v}"]
    return [*argv, "--", a["image"], *a["command"]]


def start_argv(a, cid):
    return ["start", *(["--attach"] if a["attach"] else []), *(["--interactive"] if a["attach"] and a["interactive"] else []), cid]


def stop_argv(a, cid):
    return ["stop", *(["--time", str(a["timeout"])] if a["timeout"] is not None else []), cid]


def remove_argv(a, cid):
    return ["rm", *(["--force"] if a["force"] else []), cid]


def exec_argv(a, cid):
    argv = ["exec"]
    for flag, key in (("--user", "user"), ("--workdir", "workdir")):
        if a[key] is not None:
            argv += [flag, a[key]]
    argv += env_argv(a["env"])
    argv += [flag for flag, on in (("--interactive", a["interactive"]), ("--tty", a["tty"])) if on]
    return [*argv, cid, *a["command"]]


def logs_argv(a, cid):
    return ["logs", *(["--follow"] if a["follow"] else []), *(["--tail", str(a["tail"])] if a["tail"] is not None else []), cid]


def build_argv(a):
    argv = ["build", *(["--quiet"] if a["quiet"] else []), "--tag", a["tag"]]
    for k, v in a["labels"].items():
        argv += ["--label", f"{k}={v}"]
    for k, v in a["build_args"].items():
        argv += ["--build-arg", f"{k}={v}"]
    if a["target"]:
        argv += ["--target", a["target"]]
    return [*argv, "-"]  # the context, a tar, on stdin


def list_argv(owner, a):
    argv = ["ps", "--all", "--quiet", "--no-trunc", "--filter", f"label={OWNER}={owner}"]
    for k, v in a.get("labels", {}).items():
        argv += ["--filter", f"label={k}={v}"]
    return argv


INSPECT_CONTAINERS = ["inspect", "--type", "container"]
INSPECT_IMAGES = ["image", "inspect"]
INFO = ["info", "--format", "{{json .}}"]
PRUNE = ["image", "prune", "--force"]


def images_argv(a):
    return ["images", "--quiet", "--no-trunc", *([a["reference"]] if a["reference"] else [])]


# --- what comes back: Docker's JSON, cut down to what the API says -------------------------------

def container(c):
    """A container as sandbox.inspect and sandbox.list answer it, from `docker inspect`'s JSON."""
    ports = []
    for spec, bound in ((c.get("NetworkSettings") or {}).get("Ports") or {}).items():
        port, _, proto = spec.partition("/")
        for b in bound or []:
            ports.append({"container": int(port), "proto": proto or "tcp", "host_ip": b.get("HostIp", ""),
                          "host_port": int(b["HostPort"]) if b.get("HostPort") else None})
    state = c.get("State") or {}
    return {"id": c.get("Id", ""), "name": (c.get("Name") or "").lstrip("/"), "image": c.get("Image", ""),
            "state": state.get("Status", ""), "running": bool(state.get("Running")),
            "started": state.get("StartedAt", ""), "labels": (c.get("Config") or {}).get("Labels") or {},
            "ports": ports, "mounts": [m.get("Destination", "") for m in c.get("Mounts") or []]}


def image(i):
    return {"id": i.get("Id", ""), "tags": i.get("RepoTags") or [], "labels": (i.get("Config") or {}).get("Labels") or {},
            "created": i.get("Created", "")}


def info(i):
    return {"runtimes": sorted((i.get("Runtimes") or {}).keys()), "version": i.get("ServerVersion", "")}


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


class DockerFailed(Exception):
    """docker itself said no (an image that is not there, a name taken): its stderr."""


class Executor:
    """What each op runs, once checked: the one place an op becomes `docker` argv. The broker and
    LocalDocker differ only in the hooks: how docker is run (`run`, `stream`), and what the broker
    checks beyond a request's own fields (`resolve`, `allow_image`, `stage`, `started`, `removed`)."""

    owner = 0

    def run(self, argv, env=None):  # docker's stdout, or DockerFailed; `env`: hidden_env's, added to docker's own
        raise NotImplementedError

    def stream(self, argv, tty, interactive, started=None, env=None):  # docker with the caller's stdio: its exit
        # status; `started`: a container this starts, whose staged mounts go once it runs (started())
        raise NotImplementedError

    def resolve(self, name):  # the id of the caller's container `name` (or NoSuchContainer)
        return name

    def allow_image(self, image):
        pass

    def stage(self, mounts):  # what docker is handed for each mount's source
        return None

    def unstage(self):  # a create that failed: what stage() made goes
        pass

    def created(self, cid):
        pass

    def started(self, cid, proc_done=None):  # a container started: its staged mounts may go
        pass

    def removed(self, cid):
        pass

    def docker_inspect(self, cid):  # docker's own JSON of a container (not Docker.inspect, the API's)
        return json.loads(self.run([*INSPECT_CONTAINERS, cid]))[0]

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
            self.allow_image(a["image"])
            sources = self.stage(a["mounts"])
            try:
                cid = self.run(create_argv(a, self.owner, sources), env=hidden_env(a["env"])).strip()
            except BaseException:
                self.unstage()
                raise
            self.created(cid)
            return {"id": cid}
        if op == "sandbox.start":
            cid = self.resolve(a["id"])
            if not a["attach"]:
                self.run(start_argv(a, cid))
                self.started(cid)
                return {}
            tty = bool((self.docker_inspect(cid).get("Config") or {}).get("Tty"))
            return self.stream(start_argv(a, cid), tty, a["interactive"], started=cid)
        if op == "sandbox.stop":
            self.run(stop_argv(a, self.resolve(a["id"])))
            return {}
        if op == "sandbox.remove":
            cid = self.resolve(a["id"])
            self.run(remove_argv(a, cid))
            self.removed(cid)
            return {}
        if op == "sandbox.exec":
            return self.stream(exec_argv(a, self.resolve(a["id"])), a["tty"], a["interactive"],
                               env=hidden_env(a["env"]))
        if op == "sandbox.logs":
            return self.stream(logs_argv(a, self.resolve(a["id"])), False, False)
        if op == "sandbox.inspect":
            return container(self.docker_inspect(self.resolve(a["id"])))
        if op == "sandbox.list":
            ids = self.run(list_argv(self.owner, a)).split()
            found = [container(c) for c in json.loads(self.run([*INSPECT_CONTAINERS, *ids]))] if ids else []
            return [c for c in found if a["name"] is None or c["name"] == a["name"]]
        if op == "image.build":
            return self.stream(build_argv(a), False, True)
        if op == "image.list":
            ids = list(dict.fromkeys(self.run(images_argv(a)).split()))
            return [image(i) for i in json.loads(self.run([*INSPECT_IMAGES, *ids]))] if ids else []
        if op == "image.prune":
            self.run(PRUNE)
            return {}
        if op == "host.info":
            return info(json.loads(self.run(INFO)))
        raise Refused(f"no operation {op!r}")
