"""A plugin's or an agent's acceptance tests on that component and the stand-ins alone (tests/stubs/), as its unit tests are (the root's conftest.py): in its conftest.py

    standins = on_its_own.standins("plugins/<name>")     this process finds those plugins and agents, for every test of the folder

and, for a test that starts a run, `a_checkout(sb, component, services)`: runs, jobs and HOME's services from a checkout of the test's own with those."""
import shutil

import pytest
from support.harness import REPO
from support.standins import beside

from acceptance.checkout import IGNORE, Checkout, by_default, stood_in
from interfaces.agent.host import agents
from interfaces.driver.host import config, runs, views
from interfaces.plugin.host import plugins


def standins(component: str):
    @pytest.fixture(autouse=True, name="standins")
    def fixture(monkeypatch, tmp_path_factory):
        for interface, root in zip((plugins, agents), beside(component)):
            monkeypatch.setattr(interface, "ROOT", root)
        kernel = tmp_path_factory.mktemp("kernel") / config.KERNEL.relative_to(REPO)
        kernel.parent.mkdir(parents=True)
        shutil.copy(config.KERNEL, kernel)
        monkeypatch.setattr(config, "KERNEL", by_default(kernel.parents[4]))  # and, in this process, the default agent
        return component
    return fixture


def a_checkout(sb, component: str, services=None) -> Checkout:
    """`services`: the fixture credentials_service."""
    copy = stood_in(sb.tmp / "checkout")
    shutil.copytree(REPO / component, copy.root / component, ignore=IGNORE)
    sb.roots(copy.plugins, copy.agents)
    sb._monkeypatch.setattr(views, "JOB", copy.job)
    sb._monkeypatch.setattr(runs, "command", lambda: list(copy.command))
    if services is not None:
        services.root = copy.root
    return copy
