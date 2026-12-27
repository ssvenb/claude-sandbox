"""The sweep's container (REQUIREMENTS.md › Services › The services' containers: STK-30; › Service daemons: SVC-61, SVC-63; › The sandbox service: SBX-55), as a process of the test's: what a
sweep does needs no container; the container itself, in the stack: test_stack_beside.py.

    program(name, root)     the command that the compose file's template gives the container `name` (STK-02, STK-30), of the checkout `root` as the host image has it, in this Python
    Sweeper(home, env, root)    the sweep's, a process in HOME `home` with the driver's token and the environment file there, as its container has them: `.start()`, `.stop()`, `.kill()`, `.said()`
    LINES                   what an error message names where no sweep's container is connected (SBX-55)"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import yaml

from support.harness import REPO

from acceptance.services import Daemon

LINES = "sudo journalctl -t claude-sandbox-sweep"


def program(name: str, root: Path = REPO) -> list[str]:
    template = yaml.safe_load((Path(root) / "src/broker/compose.yml").read_text())
    assert name in template["services"], f"STK-30: the compose file's template has no container {name}: {sorted(template['services'])}"
    words = [*(template["services"][name].get("entrypoint") or []), *(template["services"][name].get("command") or [])]
    assert words, f"STK-02: the template gives {name} no command"
    return [sys.executable if w == "/opt/venv/bin/python" else re.sub(r"^/opt/claude-sandbox(?=/)", str(root), w) for w in words]


class Sweeper(Daemon):
    def __init__(self, home, env: dict | None = None, root: Path = REPO):
        super().__init__(home, env, name="sweep", root=root)

    def argv(self) -> list[str]:
        return program("sweep", self.root)

    def ready(self) -> None:
        for word in program("sweep", self.root):  # a test's checkout (acceptance/checkout.py) has the command line driver alone of drivers/
            part = Path(word).relative_to(self.root).parts[:2] if Path(word).is_relative_to(self.root) else ()
            if part and not (self.root / Path(*part)).exists() and (REPO / Path(*part)).is_dir():
                shutil.copytree(REPO / Path(*part), self.root / Path(*part), ignore=shutil.ignore_patterns("__pycache__", "tests"))

    def unsealed(self) -> bool:
        return False

    def answers(self) -> bool:
        """It runs: it listens nowhere; whoever asks for a sweep waits until it is connected (SBX-55)."""
        return self.proc is not None and self.proc.poll() is None
