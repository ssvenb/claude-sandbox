"""What install.sh finds of the services' stack on the host of stand-ins (installers.py), where nothing of it is real (REQUIREMENTS.md › The services'
containers): a Docker broker's socket that answers as root's broker does, and something that answers a `ping` at each service's address. The stack
itself, in a real Docker under a real systemd: stack_host.py.

    Stack(home)       the two, started: `.env` what a process that is to find them has in its environment
      .asked          every request the broker had, {"op", "args"}, in their order; `.ops(prefix)` their names
      .images         the images there are, as `image.list` gives them: {"id", "tags", "created", "labels"}; an `image.build` adds one
      .built          of each `image.build`, {"args", "context": the names in the build context, "files": {name: its bytes}}
      .containers     the containers of the caller's there are (`sandbox.list`), for those that use an image
      .template       the compose file's version (`stack.status`); None: there is no compose file, and every `stack.*` is refused
      .engine         Docker's version, as the broker says it
      .services       {name: its container, as `stack.status` gives it}, of each container of the stack (EVERY)
      .options        what the last `stack.up` handed over (STK-28), None before the first
      .secrets        values that `stack.status` leaves out of the options (STK-08): a test's, of the sign-in's
      .fails          {op: an answer in place of its own}, `{"error": …}`; of one image's build alone: "image.build <its name>"
      .refuses        {path: why} of the mounts that a `stack.up` is refused for, as root's program does where the host image has something of its own there (SEC-122)
      .silent(name)   from now on the container `name` is not ready, and answers nobody where it is a service's

The broker's operations for the stack, as these tests pin them (ARCHITECTURE.md › The Docker broker, The stack's options; its wire, {"v": 1, "op", "args"}), on a socket of their own (SEC-123), `/run/claude-sandbox-host/stack.sock`, which a process
that is to find another in its place has in CLAUDE_SANDBOX_STACK, as CLAUDE_SANDBOX_BROKER names the broker's; on the broker's they are refused:

    stack.status   {}                    {"template": <the file's template version, an integer>, "docker": <the engine's version>, "options": <those it was brought up with, no secret among them>,
                                          "containers": {<name>: {"running": true | false, "ready": true | false, "since": <RFC 3339>, "image": <the image's id>}}}, and what later steps add
    stack.up       {<option>: …} | {}    null: every container of the stack is there and runs, by these options; {}: by those it has
                                         "without": the drivers skipped, and by a name of its own where the container that a driver publishes is reached, or its sign-in,
                                         "mounts": [{"path", "source", "write"}]: the executor's of the user's own files (USR-20), "environment": the environment file's text (INST-88),
                                         "flags": those of the last ./install.sh as they were typed (INST-161), each its name and its value, a text; of `--env` the variable's name alone, of a key's file the path
    stack.restart  {"container": <name>} null
    an error                             {"error": <text>}, with "refused": true where the request or the file is not to be taken (RTM-04's `refused`);
                                         without: `failed`"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import secrets
import socket
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from support.harness import REPO

from acceptance.services import ADDRESSES, CALLERS, KEY, PORTS, StandIn

IN_THE_STACK = list(PORTS)  # STK-01, SVC-01: every service of layer 3
BESIDE = ["sweep", "user-executor"]  # STK-30: the containers of the stack that are no service's and no driver's
DRIVERS = {f.parent.name: json.loads(f.read_text()) for f in sorted((REPO / "drivers").glob("*/driver.json"))}
# STK-30, CMP-14: each driver's containers, left out where it is skipped (INST-26); and apart those that are handed files of an option's, there with it alone (the sign-in's).
OF_DRIVERS = {name: [c for c, its in d["containers"].items() if "handed" not in its] for name, d in DRIVERS.items() if d.get("containers")}
WITH_THE_SIGN_IN = {name: [c for c, its in d["containers"].items() if "handed" in its] for name, d in DRIVERS.items() if d.get("containers")}
[OF_THE_PAGES] = [name for name, d in DRIVERS.items() if d.get("pages")]  # the driver that hands out the pages (CI-53)
EVERY = [*IN_THE_STACK, *BESIDE, *(n for its in OF_DRIVERS.values() for n in its)]
TEMPLATE = "src/broker/compose.yml"  # ARCHITECTURE.md, The stack
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)  # the template's own line, which the file rendered from it keeps
# STK-38: the sandbox's images, one for each trust boundary, and which container of the stack runs which (STK-30): the stack's executor, whatever it is called, the runs'; a driver's container its driver's own where the manifest names one.
SERVICES_IMAGE, RUNS_IMAGE, DRIVERS_IMAGE = OF_THE_SANDBOX = ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers")
OWN_IMAGES = {c: its["image"] for d in DRIVERS.values() for c, its in d.get("containers", {}).items() if "image" in its}
BUILT = [*OF_THE_SANDBOX, *(its["image"] for d in DRIVERS.values() for its in d.get("containers", {}).values() if "recipe" in its)]  # those a clone builds and CI pushes


def image_of(container: str) -> str:
    """The image that this container of the stack runs, by its name."""
    if container in IN_THE_STACK:
        return SERVICES_IMAGE
    return OWN_IMAGES.get(container) or (RUNS_IMAGE if container in ("jobs", "user-executor") else DRIVERS_IMAGE)


def template_version(root=REPO) -> int | None:
    """The version of the checkout `root`'s compose file template; None where it has no template, or one that says none."""
    try:
        found = VERSION.search((Path(root) / TEMPLATE).read_text())
    except OSError:
        return None
    return int(found[1]) if found else None


def texts(what) -> list:
    """Whatever is in it that is no list and no object, and the names of its objects: what the option `flags` says, however it is laid out."""
    if isinstance(what, dict):
        return [t for name, its in what.items() for t in (name, *texts(its))]
    return [t for its in what for t in texts(its)] if isinstance(what, list) else [what]


class Service(StandIn):
    """A service that answers `hello` and `ping`, with the key install.sh has written by the time it is asked."""

    def keys(self, identity: str) -> bytes:
        file = Path(self.home) / KEY
        self.key = file.read_bytes() if file.is_file() else b""
        return super().keys(identity)


class Stack:
    def __init__(self, home: Path, value: str):
        self.asked, self.built, self.images, self.containers, self.fails, self.refuses = [], [], [], [], {}, {}
        self.template, self.engine = template_version() or 1, "28.0.4"
        self.services = {}
        self._bring_up({})
        self.options: dict | None = None
        self.secrets: set[str] = set()
        self.folder = Path(tempfile.mkdtemp(prefix="stk-", dir="/tmp"))
        self.path = self.folder / "broker.sock"
        self.stacks = self.folder / "stack.sock"
        self.env = {"CLAUDE_SANDBOX_BROKER": str(self.path), "CLAUDE_SANDBOX_STACK": str(self.stacks), ADDRESSES: value}
        self.servers = []
        for path in (self.path, self.stacks):
            self.servers.append(socket.socket(socket.AF_UNIX))
            self.servers[-1].bind(str(path))
            self.servers[-1].listen(16)
            threading.Thread(target=self._accept, args=(self.servers[-1], path == self.stacks), daemon=True).start()
        ops = {op: {"args": {}, "stream": False, "callers": sorted(CALLERS)} for op in ("hello", "ping")}
        self.answering = {n: Service(home, n, ops).__enter__() for n in PORTS}

    def ops(self, prefix: str = "") -> list[str]:
        return [a["op"] for a in list(self.asked) if a["op"].startswith(prefix)]

    def silent(self, name: str) -> None:
        self.services[name]["ready"] = False
        if name in self.answering:
            self.answering.pop(name).__exit__()

    def image(self, tag: str | None = SERVICES_IMAGE, **labels) -> str:
        """An image that is there: its id."""
        made = "sha256:" + secrets.token_hex(32)
        if tag is not None:
            self._untag(tag)
        self.images.insert(0, {"id": made, "tags": [_tagged(tag)] if tag is not None else [], "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "labels": {"claude-sandbox.owner": str(os.getuid()), **labels}})
        return made

    def _untag(self, tag: str) -> None:
        for one in self.images:
            one["tags"] = [t for t in one["tags"] if t != _tagged(tag)]

    def _accept(self, server, stacks: bool) -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn, stacks), daemon=True).start()

    def _serve(self, conn, stacks: bool) -> None:
        with conn, conn.makefile("rb") as f:
            try:
                asked = json.loads(f.readline() or b"null")
                if not isinstance(asked, dict):
                    return
                op, args = asked["op"], asked.get("args") or {}
                if op.startswith("stack.") != stacks:  # SEC-123
                    conn.sendall(json.dumps({"error": f"refused: no operation {op} on this socket", "refused": True}).encode() + b"\n")
                    return
                context = b""
                if op == "image.build":
                    for line in f:
                        said = json.loads(line)
                        if said.get("in_eof"):
                            break
                        context += base64.b64decode(said.get("in", ""))
                self.asked.append({"op": op, "args": args})
                conn.sendall(json.dumps(self.fails.get(f"{op} {_tagged(args.get('tag') or '').partition(':')[0]}") or self.fails.get(op) or self._answer(op, args, context)).encode() + b"\n")
            except (OSError, ValueError, KeyError):
                return

    def _answer(self, op: str, args: dict, context: bytes) -> dict:
        if op == "host.info":
            return {"result": {"runtimes": ["runc", "sysbox-runc"], "version": self.engine, "tun": False, "kvm": False}}
        if op == "sandbox.list":
            return {"result": self.containers}
        if op == "image.list":
            wanted = args.get("reference")
            return {"result": [i for i in self.images if (wanted is None or any(t in (wanted, _tagged(wanted)) or t.startswith(f"{wanted}:") for t in i["tags"]))
                               and (not args.get("built") or "claude-sandbox.inputs" in i["labels"])]}
        if op == "image.remove":  # as Docker does: one in use stays
            used = {c["image"] for c in [*self.services.values(), *self.containers]}
            gone = [i["id"] for i in self.images if i["id"] in args["ids"] and i["id"] not in used]
            self.images = [i for i in self.images if i["id"] not in gone]
            return {"result": {"removed": gone}}
        if op == "image.build":
            with tarfile.open(fileobj=io.BytesIO(context), mode="r|*") as tar:
                files = {m.name.removeprefix("./"): (tar.extractfile(m).read() if m.isfile() else None) for m in tar}
            self.built.append({"args": args, "context": sorted(files), "files": files})
            self.image(args["tag"], **args.get("labels", {}))
            return {"exit": 0}
        if op.startswith("stack."):
            if self.template is None:
                return {"error": "refused: there is no compose file", "refused": True}
            if wrong := [m["path"] for m in args.get("mounts") or [] if m["path"] in self.refuses]:
                return {"error": f"refused: the option mounts: {wrong[0]!r}: {self.refuses[wrong[0]]}", "refused": True}
            if op == "stack.up":
                self.options = args or self.options
                self._bring_up(self.options or {})
            return {"result": {"template": self.template, "docker": self.engine, "options": self._told({k: v for k, v in (self.options or {}).items() if k != "environment"}), "containers": self.services} if op == "stack.status" else None}
        return {"error": f"refused: {op}", "refused": True}

    def _bring_up(self, options: dict) -> None:
        """The containers that these options have the stack consist of; one that is there already stays as it is."""
        wanted = [n for n in EVERY if not [d for d in options.get("without") or () if n in OF_DRIVERS.get(d, ())]]
        if any("sign_in" in its for its in options.values() if isinstance(its, dict)):
            wanted += [c for name, its in WITH_THE_SIGN_IN.items() if name not in (options.get("without") or ()) for c in its]
        self.services = {n: self.services.get(n) or {"running": True, "ready": True, "since": "2026-12-25T10:00:00Z", "image": "sha256:" + "0" * 64} for n in wanted}

    def _told(self, what):
        """`what` without the secrets."""
        if isinstance(what, dict):
            return {k: self._told(v) for k, v in what.items() if str(v) not in self.secrets}
        return [self._told(v) for v in what] if isinstance(what, list) else what

    def close(self) -> None:
        for server in self.servers:
            server.close()
        for service in self.answering.values():
            service.__exit__()
        self.path.unlink(missing_ok=True)
        self.stacks.unlink(missing_ok=True)
        self.folder.rmdir()


def _tagged(tag: str) -> str:
    return tag if ":" in tag.rpartition("/")[2] else f"{tag}:latest"
