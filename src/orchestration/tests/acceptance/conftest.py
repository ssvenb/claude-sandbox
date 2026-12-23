"""Fixtures of the storage port's acceptance tests: a HOME of the test's own, where nothing is kept yet."""
import shutil
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def home():
    path = Path(tempfile.mkdtemp(prefix="sto-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)
