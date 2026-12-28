"""Fixtures of the deepseek agent's acceptance tests (REQUIREMENTS.md › Agents › deepseek).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/machine.py's
"""
import pytest

from acceptance.machine import Machine
from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401  the credentials service's daemon in a test's HOME

ENTRIES = {"dkey": {"type": "api-key", "key": "deepseek-secret-one"}}


@pytest.fixture
def machine(sb, short_tmp, credentials_service):  # noqa: F811  the fixture, by name
    return Machine(sb, short_tmp, "deepseek", ENTRIES, services=credentials_service)
