"""The runtime port (REQUIREMENTS.md › Runtime port; its vocabulary: ARCHITECTURE.md › The runtime
port): what the services ask of whatever runs the containers and builds the images. A caller names no
backend; the port checks a request's fields, hands it to the adapter of its one backend, Docker
(docker.py), and answers in its own terms.

    runtime = Runtime(env)            the backend `env` says (RTM-02), chosen here, never by a caller
    runtime.ask(op, args)             the operation's answer; Refused, NotFound or Failed (RTM-04)

    workload.run      a workload's fields (WORKLOAD)     its name, once it is started (detached)
    workload.attach   name, start: {out, err}            a stream: each output from its own byte of that count on (0 where it
                                                         is left out; a terminal has `out` alone), {"out" | "err": bytes},
                                                         at its end {"exit": status}; .send() takes {"in": bytes},
                                                         {"size": [rows, columns]} and {"signal": number}; its end
                                                         ends neither the workload nor its input (RTM-16)
    workload.watch    labels                             a stream: the list of those there are, then {"started" | "ended":
                                                         workload} and {"removed": name} each (RTM-15)
    workload.exec     name, command, user, workdir, input     {exit, stdout, stderr}
    workload.list     labels                             [what workload.inspect answers, …]
    workload.inspect  name                               {id, name, image, state, exit, started, labels, networks, ports,
                                                         mounts}: `state` waiting, running or ended, `exit` its
                                                         status once it has ended, `networks` {name: its address there},
                                                         `mounts` the paths in the workload something is mounted at
    workload.log      name, tail                         its output
    workload.remove   name                               whether there was one
    network.create    name, labels, outbound | host_access    a network that leads nowhere outside its members but where it
                                                         is of one of those two kinds (RTM-08); one there is kept
    network.connect   network, name, aliases             -
    network.disconnect    network, name                  -
    network.list      labels                             [{name, labels, outbound, host_access, members}, …]
    network.remove    name                               whether there was one
    volume.create     name, labels                       -; one there is kept
    volume.list       labels                             [{name, labels}, …]
    volume.path       name                               where this process sees it
    volume.remove     name                               whether there was one: gone with all in it (RTM-11)
    secret.put        name, key, data                    -
    secret.remove     name, key                          whether there was one (without `key`: all of it)
    image.build       name, context | recipe, args, labels, newest_bases     {exit, output}
    image.list        name, built                        [{id, names, labels, created}, …]
    image.remove      ids                                the ids removed
    runtime.info      -                                  {nested_containers, tun, kvm}

A stream is iterated, sent to and closed (.close()) from any thread; what ends it early is raised where it is iterated.
Every value of a workload's `env` is a secret (SEC-92), and `data` is: no refusal here says one.
"""
from __future__ import annotations

import importlib
import json
import re
import sys

from common.host import say

from . import docker
from . import Failed, NotFound, Overflow, PortError, Refused  # noqa: F401  what a caller of the port catches

REPO, DATE = "claude-sandbox.repo", "claude-sandbox.date"  # a mirror's labels (volume workspace/<RUN_ID>): what MIR-01 names it after
FEATURES = ("tun", "net_admin", "kvm", "nested_containers")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
USER = re.compile(r"[A-Za-z0-9_.-]{1,64}(:[A-Za-z0-9_.-]{1,64})?")
VOLUME = re.compile(r"[a-z]+(/(?!\.{1,2}(/|\Z))[^/\0]{1,255}){1,4}")
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")  # a secret's value's
DATA_MAX = 640 * 1024  # bytes of one
HOST_IP = re.compile(r"(?:[0-9]{1,3}(?:\.[0-9]{1,3}){3}|[0-9A-Fa-f:]{2,39})")


# --- a field's check: its value, or Refused with what it takes (never the value of a secret) -----------

def _text(v, pattern=None) -> str:
    if not isinstance(v, str) or "\0" in v or (pattern is not None and not pattern.fullmatch(v)):
        raise ValueError(f"not {v!r}")
    return v


def _string(what: str, pattern=None):
    def check(v):
        try:
            return _text(v, pattern)
        except ValueError as e:
            raise Refused(f"{what}, {e}") from None
    return check


def _flag(v):
    if not isinstance(v, bool):
        raise Refused(f"true or false, not {v!r}")
    return v


def _number(low: int, high: int):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise Refused(f"a whole number from {low} to {high}, not {v!r}")
        return v
    return check


def _one_of(allowed):
    def check(v):
        if not isinstance(v, str) or v not in allowed:
            raise Refused(f"one of {', '.join(allowed)}, not {v!r}")
        return v
    return check


def _each(check, what: str):
    def run(v):
        if not isinstance(v, list):
            raise Refused(f"a list of {what}, not {v!r}")
        return [check(x) for x in v]
    return run


def _path(v):
    if not isinstance(v, str) or not v.startswith("/") or "\0" in v or ":" in v:
        raise Refused(f"an absolute path without ':', not {v!r}")
    return v


def _source(v):
    """What a mount shows: a volume, whole or a path in it (which its backend looks at: RTM-12), a secret, or some of its
    values; until stage 4's part 4.4 a host's directory too, which holds a service's sockets."""
    kinds = {"volume": {"volume": (VOLUME_NAME, True), "path": (_string("a path in it"), False)},
             "secret": {"secret": (SECRET_NAME, True), "keys": (_each(_string("a value's key", KEY), "keys"), False)},
             "host_path": {"host_path": (_path, True)}}
    if not isinstance(v, dict) or len(named := [k for k in kinds if k in v]) != 1:
        raise Refused("a source is one of {volume, path?} and {secret, keys?}")
    return _fields(v, kinds[named[0]])


def _bytes(v):
    if not isinstance(v, (bytes, bytearray)) or len(v) > DATA_MAX:
        raise Refused(f"bytes, at most {DATA_MAX >> 10} KiB")  # a secret: never repeated
    return bytes(v)


def _directory(v):
    if not isinstance(v, str) or not v.startswith("/") or "\0" in v:
        raise Refused(f"an absolute path, not {v!r}")
    return v


def _names(v, secret: bool):
    if not isinstance(v, dict):
        raise Refused("a map of names to texts")
    for name, value in v.items():
        if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
            raise Refused(f"a map of names to texts: {name!r} is no variable's name")
        if not isinstance(value, str) or "\0" in value:
            raise Refused(f"a map of names to texts: {name}'s value is none" + ("" if secret else f" ({value!r})"))
    return dict(v)


def _env(v):
    return _names(v, secret=True)


def _args(v):
    return _names(v, secret=False)


def _labels(v):
    if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(x, str) and "\0" not in k + x for k, x in v.items()):
        raise Refused(f"a map of texts to texts, not {v!r}")
    return dict(v)


def _record(what: str, fields: dict):
    """A map of `fields` ({name: (check, whether it must be there)}), each absent one left out."""
    def check(v):
        if not isinstance(v, dict):
            raise Refused(f"{what} is a map, not {v!r}")
        return _fields(v, fields)
    return check


def _fields(given: dict, fields: dict, op: str = "") -> dict:
    said = f"{op}: " if op else ""
    for name in given:
        if name not in fields:
            raise Refused(f"{said}there is no field '{name}' (there are: {', '.join(fields) or 'none'})")
    out = {}
    for name, (check, needed) in fields.items():
        if name not in given:
            if needed:
                raise Refused(f"{said}the field '{name}' is missing")
            continue
        try:
            out[name] = check(given[name])
        except Refused as e:
            raise Refused(f"{said}{name}: {e}") from None
    return out


NAMED = (_string("a workload's name", NAME), True)
NETWORK_NAME = _string("a network's name", NAME)
VOLUME_NAME, SECRET_NAME = _string("a volume's name", VOLUME), _string("a secret's name", VOLUME)
ALIASES = (_each(_string("an alias", NAME), "aliases"), False)
NETWORK = _record("a network", {"name": (NETWORK_NAME, True), "aliases": ALIASES})
MOUNT = _record("a mount", {"source": (_source, True), "target": (_path, True),
                            "readonly": (_flag, False)})
PORT = _record("a port", {"port": (_number(1, 65535), True), "host_ip": (_string("an address", HOST_IP), False),
                          "host_port": (_number(1024, 65535), False)})
WORKLOAD = {
    "name": NAMED, "image": (_string("an image's name or id"), True), "labels": (_labels, False),
    "command": (_string("a program"), False), "args": (_each(_string("an argument"), "arguments"), False),
    "env": (_env, False), "user": (_string("a name, a uid or uid:gid", USER), False), "workdir": (_path, False),
    "mounts": (_each(MOUNT, "mounts"), False), "features": (_each(_one_of(FEATURES), "features"), False),
    "networks": (_each(NETWORK, "networks"), False), "ports": (_each(PORT, "ports"), False),
    "terminal": (_flag, False), "input": (_flag, False), "unprivileged": (_flag, False), "reaper": (_flag, False),
    "cleanup": (_flag, False), "host_services": (_flag, False),
}
OPS = {
    "workload.run": WORKLOAD,
    "workload.attach": {"name": NAMED, "start": (_record("a count of bytes for each output", {
        "out": (_number(0, 1 << 62), False), "err": (_number(0, 1 << 62), False)}), False)},
    "workload.watch": {"labels": (_labels, False)},
    "workload.exec": {"name": NAMED, "command": (_each(_string("a word"), "words"), True),
                      "user": WORKLOAD["user"], "workdir": WORKLOAD["workdir"], "input": (_string("a text"), False)},
    "workload.list": {"labels": (_labels, False)},
    "workload.inspect": {"name": NAMED},
    "workload.log": {"name": NAMED, "tail": (_number(0, 1 << 20), False)},
    "workload.remove": {"name": NAMED},
    "network.create": {"name": (NETWORK_NAME, True), "labels": (_labels, False), "outbound": (_flag, False), "host_access": (_flag, False)},
    "network.connect": {"network": (NETWORK_NAME, True), "name": NAMED, "aliases": ALIASES},
    "network.disconnect": {"network": (NETWORK_NAME, True), "name": NAMED},
    "network.list": {"labels": (_labels, False)},
    "network.remove": {"name": (NETWORK_NAME, True)},
    "volume.create": {"name": (VOLUME_NAME, True), "labels": (_labels, False)},
    "volume.list": {"labels": (_labels, False)},
    "volume.path": {"name": (VOLUME_NAME, True)},
    "volume.remove": {"name": (VOLUME_NAME, True)},
    "secret.put": {"name": (SECRET_NAME, True), "key": (_string("a value's key", KEY), True), "data": (_bytes, True)},
    "secret.remove": {"name": (SECRET_NAME, True), "key": (_string("a value's key", KEY), False)},
    "image.build": {"name": (_string("an image's name"), True), "context": (_directory, False), "recipe": (_string("a text"), False),
                    "args": (_args, False), "labels": (_labels, False), "newest_bases": (_flag, False)},
    "image.list": {"name": (_string("an image's name"), False), "built": (_flag, False)},
    "image.remove": {"ids": (_each(_string("an image's id"), "ids"), True)},
    "runtime.info": {},
}


def check(op: str, args: dict) -> dict:
    """RTM-03: `args` as the operation `op` takes them, or Refused naming the operation or the field."""
    if op not in OPS:
        raise Refused(f"the runtime has no operation '{op}' (there are: {', '.join(OPS)})")
    if not isinstance(args, dict):
        raise Refused(f"{op}: its fields are a map, not {type(args).__name__}")
    checked = _fields(args, OPS[op], op)
    if op == "workload.exec" and not checked["command"]:
        raise Refused("workload.exec: command: a list of words, not an empty one")
    if op == "network.create" and checked.get("outbound") and checked.get("host_access"):
        raise Refused("network.create: outbound or host_access: one of the two at most")
    if op == "image.build" and ("context" in checked) == ("recipe" in checked):
        raise Refused("image.build: context or recipe: one of the two")
    return checked


class Runtime:
    """The port, for a process whose environment is `env` (its own, by default)."""

    def __init__(self, env=None):
        self.backend = docker.Adapter(env)

    @classmethod
    def over(cls, backend: str, env=None) -> "Runtime":
        """The port over the adapter `backend` beside this module, whatever RTM-02 would choose: the contract test's alone
        (RTM-18); no service names one."""
        self = cls.__new__(cls)
        self.backend = importlib.import_module(f".{backend}", __package__).Adapter(env)
        return self

    def describe(self) -> str:
        """Which backend it is, to say."""
        return self.backend.describe()

    def ask(self, op: str, args: dict | None = None, limit: int | None = None, gone=None, said=None):
        """Operation `op` with the fields `args`: its answer. Of workload.exec: `limit`, the bytes its two
        outputs may hold together (past it the command is ended: Overflow), and `gone()`, whether its
        caller went meanwhile (the command is ended then too). Of image.build: `said(which, data)`, handed what it prints
        ("out" or "err") as it prints it, its answer's `output` then empty, and `gone()` as well."""
        given = check(op, {} if args is None else args)
        if op == "image.build" and said is not None:
            return self.backend.build(given, said, gone)
        if op == "workload.exec":
            return self.backend.execute(given, limit, gone)
        return getattr(self.backend, op.replace(".", "_"))(given)

    def attached(self, op: str, args: dict) -> int:
        """workload.run or image.build on this process's own standard input, output and error (its
        terminal, where it has one): the exit status. A signal this process gets while the workload runs
        (docker.RELAYED) is handed on to it."""
        return self.backend.attached(op, check(op, args))


def main() -> int:
    """`python -m orchestration.host.runtime`, install.sh's: runtime.info's answer as JSON, exit status 0;
    1 where the runtime does not answer."""
    try:
        print(json.dumps(Runtime().ask("runtime.info")))
        return 0
    except PortError as e:
        say(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
