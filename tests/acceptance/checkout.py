"""A checkout of the test's own: a copy of this one (its driver interface, plugins and agents, the
Dockerfile and what it copies), with plugins or agents the test adds beside the shipped ones.

The sandbox runs plugin and agent code on the host only from the checkout it runs from, and honours
no variable naming another place (SECURITY.md, SEC-28): `PLUGIN_ROOT` and `AGENT_ROOT` are not how a
test brings a plugin or an agent of its own. A run started from the copy's driver interface
(`.command`) is a run of that checkout, and finds what was added to it."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from support.harness import REPO
from support.standins import A_PLUGIN, AGENTS, AN_AGENT, PLUGINS

# What a run reads of its checkout; the copy's .venv is this one's.
LAUNCHER = (REPO / "run.sh").resolve().parent.relative_to(REPO).as_posix()  # the driver that run.sh is of
PARTS = ("src", "plugins", "agents", "drivers", "Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock")
IGNORE = shutil.ignore_patterns("__pycache__", "tests", "node_modules", ".venv", "dist")


OF_THE_PAGES = [d.parent for d in (REPO / "drivers").glob("*/driver.json") if json.loads(d.read_text()).get("pages")]


def _but_the_pages(folder, names) -> set:
    """What a copy of the drivers leaves out: IGNORE's, and the driver that hands out the pages, which whoever wants it adds (`with_the_pages_driver`; support.web_fixtures' `ui` its own)."""
    return {*IGNORE(folder, names), *(d.name for d in OF_THE_PAGES if d.parent == Path(folder))}


class Checkout:
    def __init__(self, root: Path):
        self.root = root
        for part in PARTS:
            source = REPO / part
            if source.is_dir():
                shutil.copytree(source, root / part, symlinks=True, ignore=_but_the_pages if part == "drivers" else IGNORE)
            elif source.exists():
                (root / part).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, root / part)
        (root / "run.sh").symlink_to(f"{LAUNCHER}/run.sh")
        (root / ".venv").symlink_to(REPO / ".venv")
        self.plugins, self.agents = root / "plugins", root / "agents"

    def with_the_pages_driver(self) -> Checkout:
        for d in OF_THE_PAGES:
            shutil.copytree(d, self.root / d.relative_to(REPO), symlinks=True, ignore=IGNORE)
        return self

    @property
    def command(self) -> list[str]:
        """The argv of a run of this checkout, as a session starts it (runs.command() of its own)."""
        return [sys.executable, str(self.root / "src/interfaces/driver/host/__main__.py")]

    @property
    def job(self) -> list[str]:
        """The argv of a job of this checkout's driver interface, as the polling service runs it
        (views.JOB of its own)."""
        return [sys.executable, "-I", str(self.root / "src/interfaces/driver/host/views.py"), "job"]

    def plugin(self, name: str, manifest: dict, plugin_py: str | None = None) -> Path:
        """A plugin of this checkout's: its manifest and, where given, its plugin.py."""
        d = self.plugins / name
        d.mkdir()
        (d / "plugin.json").write_text(json.dumps({"title": name, **manifest}))
        if plugin_py is not None:
            (d / "plugin.py").write_text(plugin_py)
        return d

    def agent(self, name: str, manifest: dict, agent_py: str) -> Path:
        """An agent of this checkout's: its manifest and agent.py."""
        d = self.agents / name
        d.mkdir()
        (d / "agent.json").write_text(json.dumps(manifest))
        (d / "agent.py").write_text(agent_py)
        return d


def checkout(dest: Path) -> Checkout:
    return Checkout(dest)


# A run of the stand-in agent, with a token of its own type: a project's configuration, and what auth.json has.
BASE = {"agent": AN_AGENT, "agentVersion": "1.2.3", "agents": {AN_AGENT: {"mount": False, "auth": "tok"}}}
TOK = {"tok": {"type": "an-agent-token", "token": "t"}}


def handed_little(root: Path) -> None:
    """The stand-in plugin's directory of the user's (its manifest's `hostFiles`), whose files a run is handed, an empty one of the checkout `root`'s: by default it is one of this machine's, which on a
    runner of CI's holds more than a run may be handed."""
    file, empty = root / "plugins" / A_PLUGIN / "plugin.json", root.resolve() / "of-the-users"
    empty.mkdir(exist_ok=True)
    said = json.loads(file.read_text())
    for declared in said.get("hostFiles", []):
        declared["default"] = str(empty)
    new = file.with_name("plugin.new")
    new.write_text(json.dumps(said))
    new.replace(file)


def by_default(root: Path) -> Path:
    """The agent of a group that names none (SET-48) is the stand-in in the checkout `root`: the sandbox's own settings there."""
    own = root / "src/interfaces/driver/host/kernel.json"
    said = json.loads(own.read_text())
    for setting in said["settings"]:
        if setting["key"] == "agent":
            setting["default"] = AN_AGENT
    own.write_text(json.dumps(said))
    return own


def stood_in(dest: Path) -> Checkout:
    """One with the stand-in plugins and agents (tests/stubs/) in place of this checkout's, copies that a test may change and add to; the agent of a
    group that names none (SET-48) is the stand-in."""
    made = Checkout(dest)
    for part, stubs in ((made.plugins, PLUGINS), (made.agents, AGENTS)):
        shutil.rmtree(part)
        shutil.copytree(stubs, part, ignore=IGNORE)
    handed_little(made.root)
    by_default(made.root)
    return made
