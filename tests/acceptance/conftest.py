"""The installers' acceptance tests: `host`, a host of stand-ins (installers.py) for one test."""
import pytest

from acceptance.installers import Host


@pytest.fixture
def host(tmp_path):
    made = Host(tmp_path)
    yield made
    made.close()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
