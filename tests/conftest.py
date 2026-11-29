"""Fixtures every component's tests may use; the harness behind them is support/harness.py."""
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from support.harness import Sandbox


@pytest.fixture
def sb(tmp_path) -> Sandbox:
    return Sandbox(tmp_path)


@pytest.fixture
def short_tmp():
    """A directory with a short path: AF_UNIX socket paths are capped near 108 bytes."""
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def fake_plugins(sb):
    """make(name, host_sh=None, **manifest): a plugin under make.root, with its manifest and host.sh."""
    root = sb.tmp / "plugins"

    def make(name, host_sh=None, **manifest):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"name": name, **manifest}))
        if host_sh:
            (root / name / "host.sh").write_text(host_sh)
    make.root = root
    return make
