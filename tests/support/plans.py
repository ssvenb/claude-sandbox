"""What a test starts sessions with: a run's plan, stood in for where they are of no project there is (nothing is read, nothing refused), and a
Docker for the containers they are in (SBX-32)."""
import contextlib
import shutil
import tempfile
from pathlib import Path

from interfaces.driver.host import runs, sessions


def stand_in(monkeypatch):
    """sessions.planned stood in for: `.asked` what each plan was asked of (runs.parse's options, its environment), `.demo` whether the runs have a
    demo, `.role` the one a run takes that names none; `.real` the function itself, for a test with projects of its own."""
    class Asked(list):
        demo, role = False, ""
    asked = Asked()
    asked.real = sessions.planned

    def planned(args, env):
        opts = runs.parse([str(a) for a in args])
        asked.append((opts, dict(env)))
        return {"run": {"env": {"SANDBOX_ROLE": opts["role"] or asked.role, "SANDBOX_DEMO": "1" if asked.demo else "0"}},
                "files": [], "paths": {}, "user": {}}, asked.demo
    monkeypatch.setattr(sessions, "planned", planned)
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
