"""Fixtures every component's tests may use; the harness behind them is support/harness.py."""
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
