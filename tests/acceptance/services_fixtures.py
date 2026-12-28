"""Fixtures that the services' acceptance tests, and those of what works on them, share (REQUIREMENTS.md › Services; SECURITY.md › Services); each component's
conftest.py takes those it uses.

    home        a HOME with a short path, as install.sh leaves it for the services: the environment
                file and the service key (acceptance/services.py's prepare)
    daemon      the credentials service's daemon in `home`, answering (acceptance/services.py's Daemon)
    data        the plugin data service's daemon in `home`, answering
    ops         the ops the daemon's hello lists: {op: {"args", "stream", "callers"}}
    args_for    args_for(op): a value of its declared JSON type for each arg the op requires

The credentials service is the one service part 1 of the services' redesign moves onto the service
interface: the interface's wire, callers, runs and jobs are seen through it.
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from acceptance.services import Daemon, credentials_service, docker_env, own_block, prepare, pytest_runtest_call, stand_in_docker  # noqa: F401
from support.standins import AN_AGENT
from acceptance.entered import PROJECT
from acceptance.checkout import BASE, TOK, stood_in
from acceptance.services import hand_docker, handed_to_docker, needs_services
from acceptance.services import agents_container, settings_of

SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}


@pytest.fixture
def home():
    yield from made_home()


def made_home():
    """A HOME with a short path, as install.sh leaves it for the services, gone once the test is over."""
    path = Path(tempfile.mkdtemp(prefix="sbs-", dir="/tmp"))
    prepare(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def daemon(home):
    d = Daemon(home)
    yield d.start()
    d.stop()


@pytest.fixture
def ops(daemon):
    with daemon.wire() as w:
        said = w.call("hello")
    assert isinstance(said, dict) and isinstance(said.get("ok"), dict), f"SVC-15: hello answered {said}"
    found = said["ok"].get("ops")
    assert isinstance(found, dict) and found, f"SVC-15: hello lists no ops: {said}"
    return found


@pytest.fixture
def args_for(ops):
    def make(op):
        args = ops[op].get("args") or {}
        return {name: SAMPLE[a["type"]] for name, a in args.items() if a.get("required")}
    return make


# --- a run end to end, with plugins of the test's own --------------------------------------------------

# The sandbox's container, stood in for: what the run mounted at /run/credentials as the container
# finds it (the bind, each file's text and mode, the directory's mode and owner), into $SEEN; then,
# where $HOLD is set, it lasts until that file is there, having said so in $UP.
SEEN = r"""
import json, os, stat, sys, time
[c] = json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")))[-1:]
binds = c["create"]["HostConfig"]["Binds"] if isinstance(c.get("create"), dict) else []
seen = {"binds": binds}
for b in binds:
    source, target, *mode = b.split(":")
    if target == "/run/credentials":
        seen.update(source=source, ro=mode == ["ro"], mode=oct(stat.S_IMODE(os.stat(source).st_mode)),
                    owner=os.stat(source).st_uid,
                    files={f: {"text": open(os.path.join(source, f)).read(),
                               "mode": oct(stat.S_IMODE(os.stat(os.path.join(source, f)).st_mode))}
                           for f in sorted(os.listdir(source))})
json.dump(seen, open(os.environ["SEEN"], "w"))
if os.environ.get("HOLD"):
    open(os.environ["UP"], "w").write(str(os.getppid()))
    while not os.path.exists(os.environ["HOLD"]):
        time.sleep(0.2)
"""


@pytest.fixture
def cred(sb, short_tmp, credentials_service, monkeypatch):  # noqa: F811  the fixture, by name
    """A run of a checkout of the test's own, its plugins added with `cred.plugin(name, plugin_py,
    priority)`, switched on with `cred(*names, **env)`, which returns the run done (or, with
    popen=True, running): .log (each JSON line its plugins wrote to $LOG), .seen (the container's
    /run/credentials), .created (whether the agent's container was created: the run's own and its executor's are there before its hooks run, SBX-32), .built (when the image was built).
    The credentials daemon is the checkout's (credentials_service)."""
    import subprocess
    import sys
    from support.harness import FakeDocker

    from interfaces.driver.host import views
    copy = stood_in(sb.tmp / "checkout")
    sb.roots(copy.plugins, copy.agents)  # by whose manifests this process cuts a configuration into its files (sb.config)
    if credentials_service is not None:
        credentials_service.root = copy.root
    monkeypatch.setattr(views, "JOB", copy.job)
    (sb.tmp / "seen.py").write_text(SEEN)
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_SETTINGS_DIR=str(settings_of(sb)), LOG=str(sb.tmp / "log.jsonl"),
                  SEEN=str(sb.tmp / "seen.json"), UP=str(sb.tmp / "up"))
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps(TOK))
    auth.chmod(0o600)
    sb.docker(on_start=handed_to_docker(sb) + f'"{sys.executable}" -I "{sb.tmp / "seen.py"}"\n',
              on_build=f'date +%s.%N >"{sb.tmp / "built"}"\n')

    def go(*names, popen=False, config=None, project=PROJECT, entered=True, **env):
        """A run of the project `project`, whose file is the one that is made of `config`; `entered` false: what was entered before stays."""
        needs_services(copy.root)
        for name in ("log.jsonl", "seen.json", "built", "up"):
            (sb.tmp / name).unlink(missing_ok=True)
        written = (sb.config if entered else sb.write_config)({**BASE, "plugins": {n: {"enabled": True} for n in names}, **(config or {})})
        if project != PROJECT:
            (settings_of(sb) / f"projects/{project}.json").write_text(written.read_text())
            credentials_service.enter()
        hand_docker(sb, env)
        argv = [*copy.command, "--project", project, "--run-id", sb.env["RUN_ID"]]  # the run's RUN_ID, which (with its project's digest) its callers' identities name
        if popen:
            return subprocess.Popen(argv, cwd=sb.cwd, env=sb._env(env), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, start_new_session=True)
        done = subprocess.run(argv, cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=180, check=False)
        return finished(done)

    def finished(done):
        done.said = done.stdout + done.stderr
        done.log = go.log()
        seen = sb.tmp / "seen.json"
        done.seen = json.loads(seen.read_text()) if seen.exists() else {}
        done.created = bool([c for c in FakeDocker(sb.tmp / "fake-docker").calls("create") if c[1] == agents_container(sb.env["RUN_ID"])])
        built = sb.tmp / "built"
        done.built = float(built.read_text()) if built.exists() else None
        return done

    def log():
        file = sb.tmp / "log.jsonl"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def ok(done):
        assert done.returncode == 0, f"exit {done.returncode}\n{done.said}"
        return done

    go.plugin = lambda name, code, priority=50: copy.plugin(name, {"priority": priority, "scope": "project"}, code)
    go.finished, go.log, go.ok, go.sb, go.copy = finished, log, ok, sb, copy
    go.service = credentials_service
    return go


# --- the plugin data service (part 2) ------------------------------------------------------------------

@pytest.fixture
def data(home):
    """The plugin data service's daemon in `home`, answering (its folder in src/services/: data_folder());
    not started where the checkout has none (no service.json): the test's first call fails on it."""
    from acceptance.services import DATA, data_folder, manifest
    d = Daemon(home, name=DATA, folder=data_folder())
    if manifest(data_folder()) is not None:
        d.start()
    yield d
    d.stop()


# --- the sandbox service and the agent service (part 3) --------------------------------------------------

def _service(home, which, env=None):
    from acceptance.services import Daemon, manifest
    folder, name = which
    d = Daemon(home, env, name=name, folder=folder)
    if manifest(folder) is not None:
        d.start()
    return d


@pytest.fixture
def sandbox(home):
    """The sandbox service's daemon in `home`, answering (src/services/sandbox, its directory
    `sessions`), over a stand-in docker of its own, in whose containers its sessions' processes run (SBX-32); not started where the checkout has no service.json: the test's first call fails on it."""
    from acceptance.services import SANDBOX
    with stand_in_docker() as env:
        d = _service(home, SANDBOX, {**os.environ, "HOME": str(home), **env})
        yield d
        d.stop()


@pytest.fixture
def sandbox_on_docker(home):
    """The same over this machine's own Docker, for what a stand-in cannot show."""
    from acceptance.services import SANDBOX
    d = _service(home, SANDBOX)
    yield d
    d.stop()


@pytest.fixture
def agent_service(home):
    """The agent service's daemon in `home`, answering (src/services/agent, its directory `agent`);
    not started where the checkout has no service.json."""
    from acceptance.services import AGENT
    d = _service(home, AGENT)
    yield d
    d.stop()


@pytest.fixture
def mine(cred):
    """`mine(agent_py)`: an agent `mine` of the run's checkout (the stand-in's files, its own agent.py);
    `mine.config`: the run's configuration that picks it (pass as cred(..., config=mine.config))."""
    import shutil

    def add(agent_py):
        target = cred.copy.agents / "mine"
        if not target.exists():
            shutil.copytree(cred.copy.agents / AN_AGENT, target, ignore=shutil.ignore_patterns("agent.py", "tests"))
        (target / "agent.py").write_text(agent_py)
        return target
    add.config = {"agent": "mine"}
    return add
