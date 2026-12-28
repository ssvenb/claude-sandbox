"""Fixtures of the orchestrator driver's acceptance tests: the integration branch's (integrating.py), the delegation service started as its container starts it, and the event triggers' (triggering.py)."""
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from support.harness import REPO, load
from support.standins import AGENTS, PLUGINS

from acceptance.services import (SANDBOX, Daemon, drop_block, drop_holds, needs_services, new_block,
                                 prepare, service_daemon, shown)
from acceptance.services import until as waiting
from acceptance.delegation_service import DELEGATION, Driver, OrchestratorDriver, split


integrating = load("drivers/orchestrator/tests/acceptance/integrating.py").integrating


@pytest.fixture
def orchestrator(sb, short_tmp, monkeypatch, request):
    """An orchestrator's integration branch, the whole way (integrating.py), its forge a stand-in provider's (`.provider("forger")`)."""
    shutil.copytree(PLUGINS, sb.tmp / "plugins")
    shutil.copytree(REPO / "plugins/orchestrator", sb.tmp / "plugins/orchestrator", ignore=shutil.ignore_patterns("tests", "__pycache__"))  # whose switch the role that leads has on
    copy = sb.own_checkout(plugins_dir=sb.tmp / "plugins", agents_dir=AGENTS)
    with integrating(sb, short_tmp, monkeypatch, request, copy) as world:
        yield world


# --- the delegation service as its container starts it (ORC-58, ORC-59) -----------------------------------

class Delegation:
    """The delegation service started as its container starts it, in HOME `home` with `env`: its service.json's
    command (ORC-58, SVC-02), or, in a checkout whose orchestrator driver is the service still, the
    driver's. Its output in a file, its process group ended by stop()."""

    def __init__(self, home: Path, env: dict):
        self.driver = Driver(home)
        self.it = Daemon(home, env, name=DELEGATION[1], folder=DELEGATION[0]) if split() else OrchestratorDriver(home, env)

    @property
    def address(self) -> str:
        return shown(self.driver.address)

    @property
    def proc(self):
        return self.it.proc

    def start(self, **extra) -> "Delegation":
        self.it.start(**({"wait": False} if split() else {}), **extra)
        return self

    def said(self) -> str:
        return self.it.said()

    def answers(self) -> bool:
        return self.driver.answers()

    def ended(self, within: float = 30):
        """Its exit status once it ended within `within` s, else None."""
        waiting(lambda: self.proc.poll() is not None, within, 0.2)
        return self.proc.poll()

    def running(self, within: float = 20) -> bool:
        """Whether it answers at its address within `within` s (False at once once it ended)."""
        waiting(lambda: self.proc.poll() is not None or self.answers(), within, 0.2)
        return self.answers()

    def stop(self) -> None:
        self.it.stop()


@pytest.fixture
def delegation_home(docker_env):  # noqa: F811  the fixture, by name
    """A HOME with a short path, as install.sh leaves it for the services (the environment file, the
    service key), its session daemon (the sandbox service's) answering; everything started in it
    stopped at the end."""
    needs_services()
    block = new_block()
    path = Path(tempfile.mkdtemp(prefix="sbd-", dir="/tmp"))
    env = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME", "SANDBOX_DELEGATION_DIR")}
    env.update(docker_env, HOME=str(path))
    prepare(path, env)
    sandbox = service_daemon(path, SANDBOX, env)
    started = []

    def delegation(**extra):
        d = Delegation(path, env).start(**extra)
        started.append(d)
        return d
    yield type("Home", (), {"path": path, "env": env, "delegation": staticmethod(delegation)})
    for d in started:
        d.stop()
    if sandbox is not None:
        sandbox.stop()
    drop_holds()
    drop_block(block)
    shutil.rmtree(path, ignore_errors=True)


from acceptance.services import credentials_service, docker_env, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME

# The fixtures of the event triggers' tests (test_triggers_*.py): triggering.py's.
_triggering = load("drivers/orchestrator/tests/acceptance/triggering.py")
hub, lead = _triggering.hub, _triggering.lead
