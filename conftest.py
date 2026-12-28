"""Fixtures every component's tests may use, wherever they are (tests/, src/*/tests, plugins/*/tests,
agents/*/tests, the pages' own). The harness behind them is tests/support; the fixtures of a part of it
(plugins, agents, the web) are in its module there, registered here."""
import atexit
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Where a run's jobs find its plan's files: in the /tmp of their container, which is one for all where those are processes of this machine (stubs/own_containers.py).
# Each pytest process's own, before anything reads it.
os.environ["CLAUDE_SANDBOX_PLAN_PLACE"] = f"/tmp/sandbox-plan-{os.getpid()}"
atexit.register(shutil.rmtree, os.environ["CLAUDE_SANDBOX_PLAN_PLACE"], True)

from support.harness import Sandbox  # noqa: E402
from support.standins import AN_AGENT, beside, component_of, pages_driver  # noqa: E402

# The docker the tests stand in for is on their PATH: never a host's real broker (#154), which
# install-host.sh sets up where the tests may run too (CI's web job). A test of the broker names its own;
# one that builds an environment from nothing says so itself (support.harness, the web fixtures).
os.environ["CLAUDE_SANDBOX_BROKER"] = ""

pytest_plugins = ["support.plugins", "support.agents", "support.records", "support.signing", *(["support.web_fixtures"] if pages_driver() else [])]  # the last with the driver that they start alone (CMP-12)


@pytest.fixture(autouse=True)
def standins(request, monkeypatch):
    """In this process a component's unit and integration tests find the stand-in plugins and agents of tests/stubs/, and the component itself, where the checkout
    has its own (CMP-12); None for every other test, which finds the checkout's."""
    if (component := component_of(request.path)) is None:
        return None
    from interfaces.agent.host import agents
    from interfaces.plugin.host import plugins
    for interface, root in zip((plugins, agents), beside(component)):
        monkeypatch.setattr(interface, "ROOT", root)
    return component


@pytest.fixture(autouse=True)
def entered_here(standins, request, monkeypatch, tmp_path_factory):
    """In this process a unit or an integration test has what the user has entered in a directory of its own (support/entered.py)."""
    from interfaces.driver.host import entered
    monkeypatch.setattr(entered, "_now", None)  # what a test before has asked for in this process
    if standins or "acceptance" not in request.path.parts:
        from support.entered import authentications, standing_in
        from interfaces.driver.host import views
        from support import harness
        monkeypatch.setattr(entered, "of", standing_in)
        monkeypatch.setattr(entered, "own_folder", tmp_path_factory.getbasetemp())
        entered.settings_dir.cache_clear()
        monkeypatch.setattr(views, "JOB", harness.standing_in(views.JOB))
        monkeypatch.setattr(entered, "credentials", lambda env: type("Credentials", (), {"entered": staticmethod(lambda: authentications(env))}))


@pytest.fixture
def sb(tmp_path, monkeypatch, standins) -> Sandbox:
    """A throwaway project; its agent is the stand-in's where the test has those, or the agent whose test it is."""
    s = Sandbox(tmp_path, monkeypatch)
    if standins:
        s.env["AGENT"] = standins.partition("/")[2] if standins.startswith("agents/") else AN_AGENT
    yield s
    s.close()  # its Docker engine's socket, one a test otherwise


@pytest.fixture
def short_tmp():
    """A directory with a short path: AF_UNIX socket paths are capped near 108 bytes."""
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def fake_plugins(sb):
    """make(name, **manifest): a plugin under make.root, with its manifest."""
    root = sb.tmp / "plugins"

    def make(name, **manifest):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"name": name, **manifest}))
    make.root = root
    return make
