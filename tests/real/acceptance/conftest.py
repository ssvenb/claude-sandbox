"""Fixtures of the acceptance tests of the real plugins, agents and drivers together (CI-54): the shared ones (tests/acceptance/), over this checkout's own."""
import shutil

import pytest

from acceptance.checkout import AGENTS, checkout
from acceptance.interfaces_fixtures import Configured, credentials_service, machine, pytest_runtest_call  # noqa: F401


@pytest.fixture
def own_checkout(sb, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own, all of it this one's, to add plugins and agents to."""
    copy = checkout(sb.tmp / "checkout")
    credentials_service.root = copy.root
    return copy


@pytest.fixture
def configured(sb, short_tmp, own_checkout):
    """A run by this machine's settings (interfaces_fixtures.py's Configured), of the stand-in agent, with the real plugins."""
    shutil.copytree(AGENTS, own_checkout.agents, dirs_exist_ok=True)
    sb.roots(own_checkout.plugins, own_checkout.agents)
    return Configured(sb, short_tmp, own_checkout)
