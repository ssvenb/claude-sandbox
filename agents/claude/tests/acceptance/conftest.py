"""Fixtures of the claude agent's acceptance tests (REQUIREMENTS.md › Agents › claude, › MCP servers,
› Chat bridge).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/machine.py's
    https       HTTPS servers of the test's (`.answer[(host, method, path)] = (status, body)`), reached
                through an HTTPS proxy of the test's (`.env`: HTTPS_PROXY and the CA to trust), which
                records each request (`.seen`): Anthropic's API, claude.ai's OAuth endpoint, an MCP
                server's authorization server
    proxy       the credential proxy's daemon (src/services/credproxy, as its unit runs it) serving the
                routes a run declared for a run of their own (open on the sandbox and the agent service
                too, its job executor beside it), as the claude agent of that run, each sent to an upstream of the test's that records what reaches it
"""
import json
import os

import pytest

from acceptance.credproxy import Proxy, Upstream
from acceptance.machine import Login, Machine
from acceptance.https_hosts import https  # noqa: F401 — the fixture, as it is
from acceptance.services import needs_services

LOGIN = Login(".claude", {"settings.json": {"env": {"KEPT": "k", "MY_FLAG": "0"}},
                          ".credentials.json": {"claudeAiOauth": {"accessToken": "login-secret", "refreshToken": "r", "expiresAt": 4102444800000}}}, "homeMount", "homeDir")
ENTRIES = {"tok": {"type": "claude-token", "token": "claude-secret-one"}, "tok2": {"type": "claude-token", "token": "claude-secret-two"}}


@pytest.fixture
def machine(sb, short_tmp):
    return Machine(sb, short_tmp, "claude", ENTRIES, {"claude": LOGIN})


# --- the credential proxy on a run's routes --------------------------------------------------------

@pytest.fixture
def proxy(sb):
    """start(routes, env) → Proxy, the routes served for a run of their own; its upstream is .upstream."""
    needs_services()
    started = []
    upstream = Upstream()

    def start(routes, env):
        run = f"0a1b2c-{len(started):08x}"
        started.append(Proxy(sb.home, run, "claude", json.loads(json.dumps(routes)),
                             upstream, {"PATH": os.environ["PATH"], **env}))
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
    return ("api.anthropic.com", "platform.claude.com", "mcp-proxy.anthropic.com", "auth.example.com", "mcp.example.com", "api.github.com")
