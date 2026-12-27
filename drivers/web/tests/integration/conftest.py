"""Fixtures of these integration tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine: a
run opens on it before its host stages (SVC-09)."""
from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401

import pytest


@pytest.fixture(autouse=True)
def _settings(settings_here):
    """A server in this process has the settings from the job that reads and saves them, without an executor; one that is a process of its own, from its HOME's."""
