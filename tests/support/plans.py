"""What a test starts sessions with: a run's plan, stood in for where they are of no project there is (nothing is read, nothing refused), and a
Docker for the containers they are in (SBX-32)."""
import contextlib
import json
import shutil
import tempfile
from pathlib import Path

from common.host import Die
from interfaces.driver.host import plan_job, runs
from services.interface.server import jobs


def stand_in(monkeypatch):
    """The user's executor stood in for, for a sandbox service of this process: its job `plan` (plan_job.py) is worked out here, with runs.plan_of stood in for. A list of
    what each plan was asked of (runs.parse's options, its environment); `.demo` whether the runs have a demo, `.role` the one a run takes that names none; `.real`
    runs.plan_of itself, for a test with projects of its own."""
    class Asked(list):
        demo, role, real = False, "", staticmethod(runs.plan_of)
    asked, others = Asked(), jobs.Jobs.run

    def plan_of(opts, env, *_):
        asked.append((opts, dict(env)))
        return {"run": {"env": {"RUN_ID": opts["run_id"], "SANDBOX_ROLE": opts["role"] or asked.role, "SANDBOX_DEMO": "1" if asked.demo else "0",
                                "RUN_BRANCH": opts["branch"] or f"claude-code/20261226-{opts['run_id']}", "PROJECT_CONFIG_FILE": f"/projects/{opts['project']}.json" if opts["project"] else ""}},
                "files": [], "paths": {}, "user": {}}

    def run(self, kind, args, *, input=None, **how):
        if kind != "plan":
            return others(self, kind, args, input=input, **how)
        try:
            return plan_job.worked_out(**json.loads(input))
        except Die as e:
            raise jobs.Failed("failed", str(e)) from None
    monkeypatch.setattr(runs, "plan_of", plan_of)
    monkeypatch.setattr(jobs.Jobs, "run", run)
    return asked


def agents_id(calls) -> str:
    """The id a stand-in docker (FakeDocker) gave the one agent's container among its `calls`, `sandbox-<RUN_ID>`, beside which the runs' own are made too."""
    [mine] = [f"{n:064x}" for n, (_, name, _) in enumerate((c for c in calls if c[0] == "create"), 1) if name.startswith("sandbox-")]
    return mine


@contextlib.contextmanager
def docker(**how):
    """The harness's stand-in Docker (Sandbox.docker, `how` its arguments), in a directory of its own, for a sandbox service of the test's: the runs' own
    containers are processes of this machine. Its `.named`: the variables a service finds it by, which goes by its own environment (RTM-02)."""
    from acceptance.services import until
    from support.harness import Sandbox, fake_engine
    folder = Path(tempfile.mkdtemp(prefix="dk-", dir="/tmp"))
    of = Sandbox(folder)
    fake = of.docker(**how)
    fake.named = {name: of.env[name] for name in ("PATH", "FAKE_DOCKER", "DOCKER_HOST", "CLAUDE_SANDBOX_BROKER", "CLAUDE_SANDBOX_NETWORK_RANGE")}
    ran = fake_engine._serving[of.env["DOCKER_HOST"]].containers.ran
    try:
        yield fake
    finally:
        of.close()
        until(lambda: all(one.code is not None or one.proc is None for one in list(ran.values())), 20)  # what is killed writes how it ended into the folder
        shutil.rmtree(folder, ignore_errors=True)
