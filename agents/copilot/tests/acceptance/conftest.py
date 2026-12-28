"""Fixtures of the copilot agent's acceptance tests (REQUIREMENTS.md › Agents › copilot, SECURITY.md ›
Agents › copilot).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/machine.py's
    https       HTTPS servers of the test's (`.answer[(host, method, path)] = (status, body)`), reached
                through an HTTPS proxy of the test's (`.env`: HTTPS_PROXY and the CA to trust), which
                records each request (`.seen`): GitHub's API
    proxy       the credential proxy's daemon serving the routes a run declared, each sent to an upstream of the
                test's that records what reaches it
"""
import json
import os

import pytest

from acceptance.credproxy import Proxy, Upstream
from acceptance.machine import Login, Machine
from acceptance.https_hosts import https  # noqa: F401 — the fixture, as it is
from acceptance.services import needs_services

LOGIN = Login(".copilot", {"config.json": {"theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"},
                                           "copilotTokens": {"https://github.com:me": "gho_login-secret"}}}, "homeMount", "homeDir")
ENTRIES = {"ctok": {"type": "copilot-token", "token": "copilot-secret-one"}}


@pytest.fixture
def machine(sb, short_tmp):
    return Machine(sb, short_tmp, "copilot", ENTRIES, {"copilot": LOGIN})


# --- the credential proxy on a run's routes --------------------------------------------------------

@pytest.fixture
def proxy(sb):
    """start(routes, env) → acceptance/credproxy.py's Proxy, the routes served for a run of their own, as the copilot agent serves them; its
    upstream is .upstream."""
    needs_services()
    started = []
    upstream = Upstream()

    def start(routes, env):
        run = f"0a1b2c-{len(started):08x}"
        started.append(Proxy(sb.home, run, "copilot", json.loads(json.dumps(routes)), upstream, {"PATH": os.environ["PATH"], **env}))
        return started[-1]
    start.upstream = upstream
    yield start
    for p in started:
        p.stop()
    upstream.close()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME


@pytest.fixture
def https_names():
    """The hosts that `https` has servers for."""
    return ("api.github.com",)
