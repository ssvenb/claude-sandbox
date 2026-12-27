"""Fixtures that the unit tests of several components have, each in its conftest.py by its name: a block of ports of the test's own (acceptance/services.py), in
this process's environment and in `sb`'s, so that no service it starts or asks for is at the addresses the manifests give (17810 to 17816); a run's executor."""
import pytest
from acceptance.services import ADDRESSES, RunsExecutor, own_block  # noqa: F401
from interfaces.plugin.host import api
from interfaces.service.host import helpers
from support import stages
from support.harness import REPO


@pytest.fixture(autouse=True)
def _own_ports(request, own_block):  # noqa: F811
    if "sb" in request.fixturenames:
        request.getfixturevalue("sb").env[ADDRESSES] = own_block.value


@pytest.fixture
def run_executor(sb, monkeypatch):
    """Each run a stage of the test's opens on the credentials service has its job executor, as its open on the sandbox service
    starts it (JOB-02): what a hook asks a token of (has_token, token), and a mint, is a job of the run's (CRED-06, CRED-11),
    run from the test's checkout where it has one (Sandbox.own_checkout)."""
    started, real = [], stages.on_the_service

    def on_the_service(stage, agent_api, loaded):
        credentials = real(stage, agent_api, loaded)
        opener, mine = stage.spec.state[api.OPEN], []

        def opening():
            opener()
            if not mine:
                stage.spec.state[helpers.SANDBOX](f"executor@{credentials.run}")  # open there too, or its executor is refused (JOB-13)
                own = sb.tmp / "test-checkout"
                mine.append(RunsExecutor(stage.env["HOME"], credentials.run, dict(stage.env), root=own if own.is_dir() else REPO).start())
                started.extend(mine)
        stage.spec.state[api.OPEN] = opening
        return credentials
    monkeypatch.setattr(stages, "on_the_service", on_the_service)
    yield
    for executor in started:
        executor.stop()
