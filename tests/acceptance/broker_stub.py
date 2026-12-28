"""A Docker broker of the test's (REQUIREMENTS.md › Runtime port: RTM-02, RTM-05): with its socket in CLAUDE_SANDBOX_BROKER the runtime port asks
it and nothing else, so what it says of its host is what the port answers, whatever devices the machine the tests run on has.

    broker(**info)    a fixture: a run of the test's `sb` has this broker's answers for its runtime's: `broker(tun=True)`, `broker(kvm=4242)`"""
from __future__ import annotations

import json
import socket
import tempfile
import threading
from pathlib import Path

import pytest


class Broker:
    """A stand-in for the Docker broker (layer 1): a unix socket that keeps each operation asked on it
    (`.asked`) and answers the few the tests need; `info` what it says of its host in place of host.info's (RTM-05's features among it)."""

    ANSWERS = {"sandbox.list": [], "image.list": [], "host.info": {"runtimes": ["runc", "sysbox-runc"], "version": "28.0.4", "tun": False, "kvm": 4242}}

    def __init__(self, **info):
        self.answers = {**self.ANSWERS, "host.info": {**self.ANSWERS["host.info"], **info}}
        self.folder = Path(tempfile.mkdtemp(prefix="br-", dir="/tmp"))
        self.path, self.asked = self.folder / "broker.sock", []
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path))
        self.server.listen(16)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn, conn.makefile("rb") as f:
            try:
                asked = json.loads(f.readline() or b"null")
                if not isinstance(asked, dict):
                    return
                self.asked.append(asked.get("op"))
                known = self.answers.get(asked.get("op"))
                said = {"error": "not here", "refused": True} if known is None else {"result": known}
                conn.sendall(json.dumps(said).encode() + b"\n")
            except (OSError, ValueError):
                return

    def close(self):
        self.server.close()
        self.path.unlink(missing_ok=True)
        self.folder.rmdir()


@pytest.fixture
def broker(sb):
    made = []

    def start(**info) -> Broker:
        made.append(Broker(**info))
        sb.env["CLAUDE_SANDBOX_BROKER"] = str(made[-1].path)
        if (theirs := getattr(sb, "services_docker", None)) is not None:  # the services', which run already
            theirs.leads(theirs.broker, made[-1].path)
        return made[-1]
    yield start
    for b in made:
        b.close()
