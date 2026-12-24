"""Fixtures of these tests: the credentials service's daemon in the HOME of each test that uses `sb`
(acceptance/services.py), as install.sh and systemd have it answer on a user's machine: the github
plugin's tokens are token-auth's, which the credentials service answers (CRED-11), for a run's mints
and for the view's jobs alike."""
import pytest
from acceptance.services import RunsExecutor, credentials_service, pytest_runtest_call  # noqa: F401
from interfaces.plugin.host import api
from interfaces.service.host import helpers
from support import stages
from support.harness import REPO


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
