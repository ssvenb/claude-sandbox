"""Fixtures of the ports' acceptance tests: `home`, a HOME of the test's own, where nothing is kept yet (what the services' own have besides: made_home()),
and the shared ones they use (tests/acceptance/)."""
import shutil
import tempfile
from pathlib import Path

import pytest

from acceptance.services_fixtures import credentials_service, docker_env, pytest_runtest_call  # noqa: F401


@pytest.fixture
def home():
    path = Path(tempfile.mkdtemp(prefix="sto-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)
