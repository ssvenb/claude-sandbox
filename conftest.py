"""Fixtures every component's tests may use, wherever they are (tests/, src/*/tests, plugins/*/tests,
agents/*/tests, web/tests). The harness behind them is tests/support; the fixtures of a part of it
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

# The docker the tests stand in for is on their PATH: never a host's real broker (#154), which
# install-host.sh sets up where the tests may run too (CI's web job). A test of the broker names its own;
# one that builds an environment from nothing says so itself (support.harness, the web fixtures).
os.environ["CLAUDE_SANDBOX_BROKER"] = ""

pytest_plugins = ["support.plugins", "support.agents", "support.web_fixtures", "support.records"]


@pytest.fixture
def sb(tmp_path, monkeypatch) -> Sandbox:
    s = Sandbox(tmp_path, monkeypatch)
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
