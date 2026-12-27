"""Fixtures of these acceptance tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine."""
import os

import pytest

from acceptance.services import ENVIRONMENT, credentials_service, pytest_runtest_call, user_executor  # noqa: F401


@pytest.fixture
def executing(chat):
    """`executing()`: the user's executor started in the HOME of `chat`'s sandbox service, with this process's environment as the test has made it by then: a server in this process
    asks that service for the settings, which has the executor read them (USR-19). Stopped with the test."""
    started = []

    def start():
        (chat.daemon.home / ENVIRONMENT).unlink(missing_ok=True)  # which the executor goes by (JOB-04): made anew, with the settings directory the test names
        started.append(user_executor(chat.daemon.home, {**os.environ, "HOME": str(chat.daemon.home)}))
    yield start
    for one in started:
        one.stop()
