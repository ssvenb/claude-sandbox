"""Fixtures of these acceptance tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine."""
import os
import sys
from pathlib import Path

import pytest
from support.standins import beside

from acceptance.entered import served
from acceptance.services import ENVIRONMENT, credentials_service, pytest_runtest_call, user_executor  # noqa: F401


@pytest.fixture(autouse=True)
def standins(monkeypatch):
    """The driver whose tests these are: they find the stand-in plugins and agents of tests/stubs/, as its unit tests do (the root's conftest.py), in this process and in the checkout `ui` is of."""
    from interfaces.agent.host import agents
    from interfaces.plugin.host import plugins
    component = "drivers/web"
    for interface, root in zip((plugins, agents), beside(component)):
        monkeypatch.setattr(interface, "ROOT", root)
    return component


@pytest.fixture
def ui(ui):  # noqa: F811  the shared one, by name
    """The server with its services (support.web_fixtures), the credentials service among them, and what that fixture wrote entered (acceptance/entered.py)."""
    env = {"PATH": f"{ui.tmp}/bin:{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(ui.tmp), "CLAUDE_SANDBOX_BROKER": ""}
    daemon = served(ui.tmp, env, ui.root)
    yield ui
    if daemon is not None:
        daemon.stop()


@pytest.fixture
def executing(chat):
    """`executing()`: the stack's executor started in the HOME of `chat`'s sandbox service, with this process's environment as the test has made it by then: a server in this process
    asks that service for the settings, which has the executor read them (USR-19). Stopped with the test."""
    started = []

    def start():
        (chat.daemon.home / ENVIRONMENT).unlink(missing_ok=True)  # which the executor goes by (JOB-04): made anew, with the settings directory the test names
        started.append(user_executor(chat.daemon.home, {**os.environ, "HOME": str(chat.daemon.home)}))
    yield start
    for one in started:
        one.stop()
