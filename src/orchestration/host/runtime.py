"""The runtime port (REQUIREMENTS.md › Runtime port; its vocabulary: ARCHITECTURE.md › The runtime
port): what the services ask of whatever runs the containers and builds the images. A caller names no
backend; the port checks a request's fields, hands it to the adapter of its one backend, Docker
(docker.py), and answers in its own terms.

    runtime = Runtime(env)            the backend `env` says (RTM-02), chosen here, never by a caller
    runtime.ask(op, args)             the operation's answer; Refused, NotFound or Failed (RTM-04)

    workload.run      a workload's fields (WORKLOAD)     its name, once it is started (detached)
    workload.exec     name, command, user, workdir, input     {exit, stdout, stderr}
    workload.list     labels                             [what workload.inspect answers, …]
    workload.inspect  name                               {id, name, image, state, started, labels, ports,
                                                         mounts}: `state` waiting, running or ended, `mounts`
                                                         the paths in the workload something is mounted at
    workload.log      name, tail                         its output
    workload.remove   name                               whether there was one
    image.build       name, context | recipe, args, labels, newest_bases     {exit, output}
    image.list        name, built                        [{id, names, labels, created}, …]
    image.remove      ids                                the ids removed
    runtime.info      -                                  {nested_containers}

Every value of a workload's `env` is a secret (SEC-92): no refusal here says one.
"""
from __future__ import annotations

import json
import re
import sys

from common.host import say

from . import docker
from . import Failed, NotFound, Overflow, PortError, Refused  # noqa: F401  what a caller of the port catches

FEATURES = ("tun", "net_admin", "kvm", "nested_containers")
NETWORKS = ("outbound", "none")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
USER = re.compile(r"[A-Za-z0-9_.-]{1,64}(:[A-Za-z0-9_.-]{1,64})?")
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
MOUNT = _record("a mount", {"source": (_record("a source", {"host_path": (_path, True)}), True), "target": (_path, True),
                            "readonly": (_flag, False)})
PORT = _record("a port", {"port": (_number(1, 65535), True), "host_ip": (_string("an address", HOST_IP), False),
                          "host_port": (_number(1024, 65535), False)})
WORKLOAD = {
    "name": NAMED, "image": (_string("an image's name or id"), True), "labels": (_labels, False),
    "command": (_string("a program"), False), "args": (_each(_string("an argument"), "arguments"), False),
    "env": (_env, False), "user": (_string("a name, a uid or uid:gid", USER), False), "workdir": (_path, False),
    "mounts": (_each(MOUNT, "mounts"), False), "features": (_each(_one_of(FEATURES), "features"), False),
    "network": (_one_of(NETWORKS), False), "ports": (_each(PORT, "ports"), False),
    "terminal": (_flag, False), "input": (_flag, False), "unprivileged": (_flag, False), "reaper": (_flag, False),
    "cleanup": (_flag, False), "host_services": (_flag, False),
}
OPS = {
    "workload.run": WORKLOAD,
    "workload.exec": {"name": NAMED, "command": (_each(_string("a word"), "words"), True),
                      "user": WORKLOAD["user"], "workdir": WORKLOAD["workdir"], "input": (_string("a text"), False)},
    "workload.list": {"labels": (_labels, False)},
    "workload.inspect": {"name": NAMED},
    "workload.log": {"name": NAMED, "tail": (_number(0, 1 << 20), False)},
    "workload.remove": {"name": NAMED},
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
    if op == "image.build" and ("context" in checked) == ("recipe" in checked):
        raise Refused("image.build: context or recipe: one of the two")
    return checked


class Runtime:
    """The port, for a process whose environment is `env` (its own, by default)."""

    def __init__(self, env=None):
        self.backend = docker.Adapter(env)

    def describe(self) -> str:
        """Which backend it is, to say."""
        return self.backend.describe()

    def ask(self, op: str, args: dict | None = None, limit: int | None = None, gone=None):
        """Operation `op` with the fields `args`: its answer. Of workload.exec: `limit`, the bytes its two
        outputs may hold together (past it the command is ended: Overflow), and `gone()`, whether its
        caller went meanwhile (the command is ended then too)."""
        given = check(op, {} if args is None else args)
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
