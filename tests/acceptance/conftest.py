"""The installers' acceptance tests: `host`, a host of stand-ins (installers.py) for one test."""
import pytest

from acceptance.installers import Host


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)
