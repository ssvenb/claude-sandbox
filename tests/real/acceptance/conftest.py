"""Fixtures of the acceptance tests of the real plugins, agents and drivers together (CMP-20): the shared ones (tests/acceptance/), over this checkout's own."""
import json
import shutil

import pytest

from support.harness import REPO, load

from acceptance.checkout import AGENTS, IGNORE, checkout
from acceptance.interfaces_fixtures import Configured, credentials_service, pytest_runtest_call  # noqa: F401
from acceptance.machine import Machine, registry  # noqa: F401
from acceptance.services_fixtures import cred as stood_in_cred, settings_of  # noqa: F401


@pytest.fixture
def own_checkout(sb, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own, all of it this one's, to add plugins and agents to."""
    copy = checkout(sb.tmp / "checkout")
    credentials_service.root = copy.root
    return copy


@pytest.fixture
def configured(sb, short_tmp, own_checkout, credentials_service):  # noqa: F811
    """A run by this machine's settings (interfaces_fixtures.py's Configured), of the stand-in agent, with the real plugins."""
    shutil.copytree(AGENTS, own_checkout.agents, dirs_exist_ok=True)
    sb.roots(own_checkout.plugins, own_checkout.agents)
    return Configured(sb, short_tmp, own_checkout, credentials_service)


@pytest.fixture
def cred(stood_in_cred):  # noqa: F811
    """A run of a checkout of the test's own (services_fixtures.py), of the real plugins and agents."""
    for part in ("plugins", "agents"):
        shutil.rmtree(stood_in_cred.copy.root / part)
        shutil.copytree(REPO / part, stood_in_cred.copy.root / part, ignore=IGNORE)
    (settings_of(stood_in_cred.sb) / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    return stood_in_cred


@pytest.fixture
def machine(sb, short_tmp, credentials_service):  # noqa: F811
    """This machine (tests/acceptance/machine.py) with an authentication and, where it has one, a login of each shipped agent's; its runs are claude's unless the test says otherwise."""
    its = {name: load(f"agents/{name}/tests/acceptance/conftest.py") for name in ("claude", "copilot", "deepseek")}
    made = Machine(sb, short_tmp, "claude", {k: v for one in its.values() for k, v in one.ENTRIES.items()}, {name: one.LOGIN for name, one in its.items() if hasattr(one, "LOGIN")}, credentials_service)
    made.groups["work"] = {"agentProfile": "main"}  # the group names no agent
    return made
