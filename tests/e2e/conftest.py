"""The image's test layer, built once, and a run of it open on a sandbox service."""
import os
import subprocess

import pytest
from support.harness import REPO

from acceptance.services import SANDBOX, open_run, own_block, prepare, service_daemon, token  # noqa: F401
from interfaces.service.host.client import TOKEN_VARIABLE


@pytest.fixture(scope="session")
def image():
    from support.image import AGENT, BASE
    tag = f"sandbox-e2e-test:{AGENT}"
    done = subprocess.run(["docker", "build", "-q", "-t", tag, "--build-arg", f"IMAGE={BASE}",
                           "-f", "tests/e2e/Dockerfile", "."], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return tag


@pytest.fixture
def on_the_service(short_tmp, own_block):  # noqa: F811  the fixture, by name
    """`on_the_service(run_id, plugin)`: the run open on a sandbox service of a HOME of its own, on this user's own
    Docker, and held open: the environment a page command of `plugin` runs with for it (SVC-67)."""
    env = {**os.environ, "HOME": str(short_tmp), "CLAUDE_SANDBOX_BROKER": ""}
    prepare(short_tmp, env)
    daemon = service_daemon(short_tmp, SANDBOX, env)

    def go(run_id, plugin):
        run = f"{run_id}-00000000"
        said = open_run(short_tmp, run, {**env, "RUN_ID": run_id}, SANDBOX[1], agent=os.environ["SANDBOX_E2E_AGENT"], plugins=[{"name": plugin, "sibling": False}])
        assert "ok" in said, said
        return {**env, "WEB_RUN_ID": run_id, TOKEN_VARIABLE: token(short_tmp, f"plugin:{plugin}@{run}")}
    yield go
    daemon.stop()
