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
      .services       {name: its container, as `stack.status` gives it}
      .volume         the stack's volume, as `stack.status` gives it: {"complete", "free"}; a `stack.up` that adopts completes it
      .fails          {op: an answer in place of its own}, `{"error": …}`
      .silent(name)   from now on the service `name` answers nobody

The broker's operations for the stack, as these tests pin them (ARCHITECTURE.md › The Docker broker names them; its wire, {"v": 1, "op", "args"}):

    stack.status   {}                    {"template": <the file's template version, an integer>, "docker": <the engine's version>,
                                          "services": {<name>: {"running": true | false, "since": <RFC 3339>, "image": <the image's id>}},
                                          "volume": {"complete": <whether it has its content>, "free": <bytes free where it lies>}}
    stack.up       {}                    null: every service's container is there and runs; with the option `adopt` (ADOPTS), once what the home holds is copied into the volume
    stack.restart  {"service": <name>}   null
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
TEMPLATE = "src/broker/compose.yml"  # ARCHITECTURE.md, The stack
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)  # the template's own line, which the file rendered from it keeps
HOST_IMAGE = "claude-sandbox-host"
ADOPTS = ({"adopt": True}, {"options": {"adopt": True}})  # `stack.up`'s args as install.sh has the home copied (ARCHITECTURE.md, The stack's options, which does not say whether they are the args themselves)


def template_version(root=REPO) -> int | None:
    """The version of the checkout `root`'s compose file template; None where it has no template, or one that says none."""
    try:
        found = VERSION.search((Path(root) / TEMPLATE).read_text())
    except OSError:
        return None
    return int(found[1]) if found else None


class Service(StandIn):
    """A service that answers `hello` and `ping`, with the key install.sh has written by the time it is asked."""

    def keys(self, identity: str) -> bytes:
        file = Path(self.home) / KEY
        self.key = file.read_bytes() if file.is_file() else b""
        return super().keys(identity)


class Stack:
    def __init__(self, home: Path, value: str):
        self.asked, self.built, self.images, self.containers, self.fails = [], [], [], [], {}
        self.template, self.engine = template_version() or 1, "28.0.4"
        self.services = {n: {"running": True, "since": "2026-12-25T10:00:00Z", "image": "sha256:" + "0" * 64} for n in IN_THE_STACK}
        self.volume = {"complete": True, "free": 1 << 40}
        self.folder = Path(tempfile.mkdtemp(prefix="stk-", dir="/tmp"))
        self.path = self.folder / "broker.sock"
        self.env = {"CLAUDE_SANDBOX_BROKER": str(self.path), ADDRESSES: value}
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path))
        self.server.listen(16)
        threading.Thread(target=self._accept, daemon=True).start()
        ops = {op: {"args": {}, "stream": False, "callers": sorted(CALLERS)} for op in ("hello", "ping")}
        self.answering = {n: Service(home, n, ops).__enter__() for n in PORTS}

    def ops(self, prefix: str = "") -> list[str]:
        return [a["op"] for a in list(self.asked) if a["op"].startswith(prefix)]

    def silent(self, name: str) -> None:
        self.answering.pop(name).__exit__()

    def image(self, tag: str | None = HOST_IMAGE, **labels) -> str:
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

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn) -> None:
        with conn, conn.makefile("rb") as f:
            try:
                asked = json.loads(f.readline() or b"null")
                if not isinstance(asked, dict):
                    return
                op, args = asked["op"], asked.get("args") or {}
                context = b""
                if op == "image.build":
                    for line in f:
                        said = json.loads(line)
                        if said.get("in_eof"):
                            break
                        context += base64.b64decode(said.get("in", ""))
                self.asked.append({"op": op, "args": args})
                conn.sendall(json.dumps(self.fails.get(op) or self._answer(op, args, context)).encode() + b"\n")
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
            if op == "stack.up" and args in ADOPTS:
                self.volume["complete"] = True
            return {"result": {"template": self.template, "docker": self.engine, "services": self.services, "volume": dict(self.volume)} if op == "stack.status" else None}
        return {"error": f"refused: {op}", "refused": True}

    def close(self) -> None:
        self.server.close()
        for service in self.answering.values():
            service.__exit__()
        self.path.unlink(missing_ok=True)
        self.folder.rmdir()


def _tagged(tag: str) -> str:
    return tag if ":" in tag.rpartition("/")[2] else f"{tag}:latest"
