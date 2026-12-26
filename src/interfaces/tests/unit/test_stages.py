"""src/interfaces/driver/host/stages.py: the host stages of a run, in the run's job, over stand-in
plugins and a stand-in agent (its agent.py); and the environment runs.py starts them in."""
import contextlib
import socket
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from acceptance.services import AGENT, DATA, Daemon, data_folder, token, until
from common.host import Die
from interfaces.agent.host import agents
from interfaces.driver.host import runs, stages
from interfaces.plugin.host import api, plugins as plugin_interface
from interfaces.service.host import agent as agent_service, helpers
from interfaces.service.host.client import Error, Unreachable
from interfaces.service.host.sandbox import RunSandbox
from interfaces.driver.host.stage import Stage
from support import stages as support_stages
from support.harness import REPO


def test_the_environ_is_everything_resolved_with_this_python_first_on_path(tmp_path):
    env = runs.environ({"PATH": "/bin", "X": "1", "HOME": "/h", "SANDBOX_HOST_NAME": "the starter's"}, config={"plugins": {"a": {}}}, agent_dir=tmp_path,
                       enabled=["a", "b"], resume="1")
    assert env == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1", "HOME": "/h", "PROJECT_CONFIG_JSON": '{"plugins":{"a":{}}}',
                   "AGENT_DIR": str(tmp_path), "ENABLED_PLUGINS": "a b", "RESUME": "1",
                   "SANDBOX_HOST_NAME": socket.gethostname()}  # USR-10
    assert runs.environ({}, config=None, agent_dir=tmp_path, enabled=[], resume="0")["PROJECT_CONFIG_JSON"] == ""


@pytest.fixture
def staged(sb):
    """`staged(agent_py, plugins={name: plugin.py}, enabled="a b", **env)`: the run's host stages as
    runs.py runs them (stages.host_stages), over plugins and an agent ("a", in sb.tmp/agents) made of
    those files, the plugin.py ones loaded; its Stage, not yet finished (finished after the test)."""
    root, made = sb.tmp / "plugins", []
    sb.roots(plugins_dir=root, agents_dir=sb.tmp / "agents")  # the checkout's, for this test (SEC-28)

    def run(agent_py=None, plugins=None, enabled="", files=None, **env):
        for name, source in (plugins or {}).items():
            (root / name).mkdir(parents=True, exist_ok=True)
            (root / name / "plugin.json").write_text("{}")
            (root / name / "plugin.py").write_text(source)
        directory = sb.tmp / "agents/a"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "agent.json").write_text("{}")
        if agent_py is not None:
            (directory / "agent.py").write_text(agent_py)
        for name, body in (files or {}).items():
            (directory / name).write_text(body)
        found = {p.name: p for p in plugin_interface.discover(root)} if root.is_dir() else {}
        on = [found[n] for n in enabled.split()]
        resolved = runs.environ(sb._env({"AGENT": "a", **env}),
                                config={"plugins": {}}, agent_dir=directory, enabled=enabled.split(), resume="0")
        agent = agents.resolve_agent(resolved)
        agent_api = agents.load(agent)
        loaded = {p.name: api.load(p, root) for p in on if p.python}
        stage = Stage(resolved)
        # The run on the services, as runs.py opens it (a daemon of each started in sb's HOME where a hook needs it).
        made.append((stage, support_stages.on_the_service(stage, agent_api, loaded)))
        try:
            stages.host_stages(stage, agent, agent_api, on, loaded, root)
        except BaseException:
            stage.finish()
            raise
        return stage
    yield run
    for stage, services in reversed(made):  # the last first: the first started the daemons the others use
        support_stages.finished(stage, services)


def logging(log, what: str) -> str:
    """Python that appends `what` (an expression) and a newline to `log`."""
    return f"open({str(log)!r}, 'a').write(str({what}) + '\\n')"


def test_a_host_stage_runs_the_agents_home_the_plugins_then_the_agents_host_and_what_they_left_for_after(sb, staged):
    """AGT-75, PLG-18, AGT-76, PLG-19: the agent's on_home before every plugin's host stage, the
    plugins in their order, the agent's on_start once every plugin's is done, then every
    after_host_stages function in the order registered (the agent's with the plugins'); the exit
    hooks once the stage finishes, in the order registered too."""
    log = sb.tmp / "log"
    agent_py = f"""
def register(api):
    api.on_home(lambda run: ({logging(log, "'home'")}, run.pass_feature("tun")))
    api.on_start(lambda run: {logging(log, "'agent start'")})
    api.after_host_stages(lambda run: {logging(log, "'agent after'")})
    api.on_exit(lambda run: {logging(log, "'agent exit'")})
"""
    plugin = f"""
def register(api):
    api.on_start(lambda run: ({logging(log, "run.name")}, run.pass_build_arg("B", "1")))
    api.after_host_stages(lambda run: {logging(log, "run.name + ' after'")})
    api.on_exit(lambda run: {logging(log, "run.name + ' exit'")})
"""
    stage = staged(agent_py, {"one": plugin, "two": plugin + "    api.on_start(lambda run: run.pass_value('V', 'x y'))\n"},
                   enabled="one two")
    assert log.read_text().splitlines() == ["home", "one", "two", "agent start", "agent after", "one after", "two after"]
    assert (stage.spec.entries, stage.spec.build) == (["feature:tun", "env:V=x y"], ["--build-arg", "B=1", "--build-arg", "B=1"])
    stage.finish()
    assert log.read_text().splitlines()[-3:] == ["agent exit", "one exit", "two exit"]


def test_an_agent_without_an_agent_py_has_no_host_hooks(sb, staged):
    """AGT-74: the agent's host hooks are what its register(api) registered, and nothing else."""
    assert staged().spec.entries == []
    bare = agents.load(agents.resolve_agent({"AGENT": "a"}))
    assert (bare.homes, bare.starts, bare.afters, bare.exits, bare.sign_ins, bare.forgets) == ([],) * 6
    (sb.tmp / "agents/a/agent.py").write_text("def home(run):\n    run.die('never registered')\n"
                                              "def register(api):\n    api.on_start(lambda run: None)\n")
    loaded = agents.load(agents.resolve_agent({"AGENT": "a"}))
    assert (len(loaded.homes), len(loaded.starts)) == (0, 1)


def test_the_agents_run_is_a_plugins_with_whether_a_plugin_brings_its_credentials(sb, staged):
    """AGT-77: the agent's hooks are handed the run a plugin.py's are (its helpers, with the same
    effect), plus agent_auth_provided: whether a plugin called agent_auth_provide in this run."""
    log = sb.tmp / "log"
    agent_py = f"""
def start(run):
    {logging(log, "run.agent_auth_provided()")}
    run.pass_env("FROM_ENV")
    run.pass_value("V", "1")
    run.pass_volume("home/a/abc123", "/h", True)
    run.pass_build_arg("A", "2")
    {logging(log, "run.plugin_siblings()")}
    {logging(log, "run.name + ' ' + str(run.dir) + ' ' + run.who")}
def register(api):
    api.on_start(start)
"""
    provider = "def register(api):\n    api.on_start(lambda run: run.agent_auth_provide())\n"
    staged(agent_py, FROM_ENV="e")
    staged(agent_py, {"brings": provider}, enabled="brings", RUN_ID="abc124")
    assert log.read_text().splitlines()[0::3] == ["False", "True"]
    stage = staged(agent_py, FROM_ENV="e", RUN_ID="abc125")
    assert stage.spec.entries == ["env:FROM_ENV=e", "env:V=1", "volume:ro:/h:home/a/abc123"]
    assert stage.spec.build == ["--build-arg", "A=2"]
    assert log.read_text().splitlines()[1:3] == ["[]", f"a {sb.tmp / 'agents/a'} Agent 'a'"]
    # Every helper of a plugin's run (its token interface among them) is the agent's too.
    assert issubclass(stages.AgentRun, api.Run)


def test_the_agents_run_says_when_auth_is_provided_in_the_stages_environment(sb, staged):
    log = sb.tmp / "log"
    staged(f"def register(api):\n    api.on_start(lambda run: {logging(log, 'run.agent_auth_provided()')})\n",
           AGENT_AUTH_PROVIDED="1")
    assert log.read_text() == "True\n"


@pytest.mark.parametrize("agent_py, message", [
    ("def register(api):\n    raise RuntimeError('no CLI here')\n", "Agent 'a': register(api) failed: no CLI here"),
    ("x = 1\n", "Agent 'a': its agent.py has no register(api)."),
    ("def register(api):\n    api.on_home(lambda run: run.die('no config'))\n", "Agent 'a': no config"),
    ("def register(api):\n    api.on_start(lambda run: [][1])\n", "Agent 'a': list index out of range"),
    ("def register(api):\n    api.on_start(lambda run: run.pass_feature('gpu'))\n", "Agent 'a' wants the feature 'gpu'"),
    ("def register(api):\n    api.after_host_stages(lambda run: run.die('late'))\n", "Agent 'a': late"),
    ("def register(api):\n    api.on_home(42)\n", "Agent 'a': on_home takes a function"),
])
def test_an_agent_py_that_fails_stops_the_run_naming_the_agent_and_why(sb, staged, agent_py, message):
    """AGT-80."""
    with pytest.raises(Die) as e:
        staged(agent_py)
    assert message in str(e.value)


def test_an_agent_hook_that_fails_still_has_the_exit_hooks_run(sb, staged):
    log = sb.tmp / "log"
    plugin = f"def register(api):\n    api.on_exit(lambda run: {logging(log, 'run.name')})\n"
    with pytest.raises(Die, match="Agent 'a': no key"):
        staged("def register(api):\n    api.on_start(lambda run: run.die('no key'))\n", {"p": plugin}, enabled="p")
    assert log.read_text() == "p\n"


@pytest.mark.parametrize("bash", ["home.sh", "host.sh", "after-sign-in.sh", "forget-run.sh"])
@pytest.mark.parametrize("agent_py", [True, False])
def test_an_agent_with_a_bash_host_side_is_refused_naming_the_file(sb, staged, bash, agent_py):
    """AGT-83: refused before anything of it runs, the file never sourced."""
    ran = sb.tmp / "ran"
    with pytest.raises(Die) as e:
        staged("def register(api):\n    api.on_home(lambda run: open('/dev/null'))\n" if agent_py else None,
               files={bash: f'touch "{ran}"\n'})
    assert str(e.value) == (f"Agent 'a' has a {bash} (agents/a/{bash}), which the sandbox does not run: "
                            "an agent's host side is its agent.py.")
    assert not ran.exists()


def test_every_agent_shipped_has_its_host_side_in_its_agent_py_alone(sb):
    """AGT-82: none of the checkout's agents has a bash host side, and each one's agent.py loads."""
    for directory in sorted((REPO / "agents").glob("*/agent.json")):
        agent = agents.resolve_agent({"AGENT": directory.parent.name})
        assert not [n for n in agents.BASH_HOST_SIDE if (agent.dir / n).exists()], agent.name
        assert (agent.dir / "agent.py").is_file() and agents.load(agent).name == agent.name


def test_every_hook_of_a_run_runs_in_the_runs_own_process(sb, staged):
    """SEC-29: the agent's and every plugin's hooks, together, in this process."""
    log = sb.tmp / "log"
    hooks = f"lambda run: {logging(log, 'os.getpid()')}"
    agent_py = f"import os\ndef register(api):\n    api.on_home({hooks})\n    api.on_start({hooks})\n    api.on_exit({hooks})\n"
    plugin = f"import os\ndef register(api):\n    api.on_start({hooks})\n    api.after_host_stages({hooks})\n    api.on_exit({hooks})\n"
    staged(agent_py, {"one": plugin, "two": plugin}, enabled="one two").finish()
    pids = log.read_text().split()
    assert len(pids) == 9 and set(pids) == {str(os.getpid())}


@pytest.fixture
def the_job(sb, staged, monkeypatch):
    """the_job(host_stages, going=True, **env): the run's job (stages.job) of a run of the agent "a" and no plugin, in this process, its host stages the
    function given: (its exit status, what it told the sandbox service, [what, …] each)."""
    staged(None)  # the agent "a"
    said = []

    class Own:
        def __init__(self, token, env):
            assert token == "its token"

        def declared(self, credentials=None, providers=None, error=None):
            said.append(("declared", credentials, error))

        def pass_build_arg(self, name, value):
            said.append(("pass_build_arg", name, value))

        def staged(self, error=None):
            said.append(("staged", error))
            if error is None:  # the job goes on until the run is over, which it is told by a signal
                raise SystemExit(143)

    def run(host_stages, going=True, **env):
        monkeypatch.setattr(stages, "RunSandbox", Own)
        monkeypatch.setattr(stages, "taken_tokens", lambda: {"agent:a@abc123-0": "its token"})
        monkeypatch.setattr(stages, "_told_to_end", lambda own: None)
        monkeypatch.setattr(stages, "_wait_to_go", lambda own: going)
        monkeypatch.setattr(stages, "host_stages", host_stages)
        for name, value in sb._env({"AGENT": "a", "ENABLED_PLUGINS": "", **env}).items():
            monkeypatch.setenv(name, value)
        for stream in ("stdout", "stderr"):
            monkeypatch.setattr(sys, stream, getattr(sys, stream))  # which the job makes its own
        handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
        try:
            return stages.job("abc123-0"), said
        except SystemExit as e:
            return e.code, said
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
    return run


@pytest.mark.parametrize("going", [True, False])
def test_a_run_over_before_its_hooks_may_run_has_none_run(the_job, going):
    def refusing(*_):
        raise Die("no more")
    assert the_job(refusing, going) == (1, [("declared", [], None), *([("staged", "no more")] if going else [])])


# The run's job, but for its service, its agent and its plugins; its one hook leaves an exit hook that notes who runs it, and forks a process that gets the
# signal argv[3], or, without one, leaves the hook by itself. How that one ended is in `ended`.
FORKING = """
import os, sys, time, types
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import stages
out, signum = sys.argv[2], int(sys.argv[3])
def note(name, what):
    with open(os.path.join(out, name), "a") as f:
        f.write(f"{what}\\n")
class Own:
    def __init__(self, token, env): pass
    def declared(self, **said): pass
    def staged(self, error=None): note("staged", os.getpid())
def hook(stage, *_):
    stage.spec.exits.append(lambda: note("exits", os.getpid()))
    child = os.fork()
    if child == 0:
        if not signum:
            sys.exit(7)
        note("ready", os.getpid())
        time.sleep(600)
    if signum:
        while not os.path.exists(os.path.join(out, "ready")):  # Python drops a signal that comes as it still forks
            time.sleep(0.01)
        os.kill(child, signum)
    note("ended", os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]))
stages.RunSandbox, stages.host_stages = Own, hook
stages.taken_tokens = lambda: {"agent:@abc123-0": "its token"}
stages._told_to_end, stages._wait_to_go = lambda own: None, lambda own: True
stages.agents = types.SimpleNamespace(resolve_agent=lambda env: None, load=lambda agent: None, resolve_version=lambda agent, env: "")
stages.plugin_root, stages.discover = lambda: None, lambda root: []
stages.credentials = types.SimpleNamespace(declarations=lambda *_: [], check_declarations=lambda declared: None)
sys.exit(stages.job("abc123-0"))
"""


@pytest.mark.parametrize("signum, status", [(signal.SIGTERM, 128 + signal.SIGTERM), (signal.SIGHUP, 128 + signal.SIGHUP), (signal.SIGINT, 128 + signal.SIGINT), (0, 7)], ids=["TERM", "HUP", "INT", "by itself"])
def test_a_process_a_hook_forked_runs_none_of_the_runs_exit_hooks_however_it_ends(tmp_path, signum, status):
    """Regression: with the job's own handler, the SIGTERM that what a job left behind gets (JOB-11) brought it out of the hook to the exit hooks, which ran twice."""
    (tmp_path / "job.py").write_text(FORKING)
    proc = subprocess.Popen([sys.executable, str(tmp_path / "job.py"), str(REPO / "src"), str(tmp_path), str(int(signum))], env={"PATH": os.environ["PATH"]},
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        until(lambda: (tmp_path / "staged").exists() or proc.poll() is not None, 30)
        assert not (tmp_path / "exits").exists() and (tmp_path / "ended").read_text().split() == [str(status)]
        proc.send_signal(signal.SIGTERM)
        _, said = proc.communicate(timeout=30)
        assert (proc.returncode, (tmp_path / "exits").read_text().split()) == (143, [str(proc.pid)]), said
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()


@pytest.mark.parametrize("version", ["9.9.9", ""])
def test_the_runs_job_names_the_agents_version_as_a_build_arg_before_it_says_that_its_stages_are_done(the_job, monkeypatch, version):
    """SET-72: the npm registry is asked from here, once the hooks have run, the run's own container having no way out (NET-04), so the image is built with
    it. One the registry did not name is not passed: the image there is keeps its own."""
    monkeypatch.setattr(agents, "resolve_version", lambda agent, env: version if (agent.name, env["AGENT"]) == ("a", "a") else "another's")
    hooks = []
    assert the_job(lambda *_: hooks.append("run")) == (143, [
        ("declared", [], None), *([("pass_build_arg", "AGENT_VERSION", "9.9.9")] if version else []), ("staged", None)])
    assert hooks == ["run"]


def test_the_runs_job_takes_its_tokens_from_its_descriptor_and_leaves_no_trace_of_it(monkeypatch):
    """SVC-32, SVC-45: the tokens read, the descriptor closed and its name gone from the environment, before any hook."""
    r, w = os.pipe()
    os.write(w, b'{"plugin:p@r": "t"}')
    os.close(w)
    monkeypatch.setenv(stages.TOKENS_FD, str(r))
    assert stages.taken_tokens() == {"plugin:p@r": "t"}
    assert stages.TOKENS_FD not in os.environ
    with pytest.raises(OSError):
        os.fstat(r)


# --- the run's job (SBX-01, SBX-04) --------------------------------------------------------------------

def test_the_jobs_output_whose_reader_went_goes_nowhere_rather_than_failing_a_hook(tmp_path):
    r, w = os.pipe()
    fd = os.dup(w)
    stream = stages.Tolerant(open(fd, "w", buffering=1), fd)
    os.close(r)  # the run's process killed
    assert stream.write("said\n") == 5
    stream.write("and more\n")
    stream.flush()
    os.close(w)


def test_the_job_is_told_to_end_when_the_run_closes_and_goes_on_while_the_service_is_away(monkeypatch):
    """SBX-04, SBX-21: exit_wait answering true, or that the run is no longer open (refused, not_found): a SIGTERM to
    the job, which runs its exit hooks. A service that does not answer, or fails, is asked again: it alone knows."""
    sent = []
    monkeypatch.setattr(stages.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(stages.time, "sleep", lambda s: None)

    class Own:
        def __init__(self, *said):
            self.said = list(said)

        def exit_wait(self, wait):
            said = self.said.pop(0)
            if isinstance(said, Exception):
                raise said
            return said
    for said in ((False, False, True), (Error("refused", "its run is not open"),), (Error("not_found", "no such run"),),
                 (Unreachable("failed", "does not answer"),) * 3 + (True,), (Error("failed", "a slip"), False, True)):
        own = Own(*said)
        stages._told_to_end(own)
        assert own.said == [], "it ended before it was told to"
    assert sent == [(os.getpid(), signal.SIGTERM)] * 5


def test_the_jobs_word_is_said_again_to_a_service_that_restarts_and_given_up_where_it_refuses(monkeypatch):
    """SVC-38: what the job tells the service (declared, staged) reaches the next daemon; a run that is over takes no
    word; a service gone for good is given up after AWAY seconds."""
    monkeypatch.setattr(stages.time, "sleep", lambda s: None)
    said = []

    def op(*answers):
        left = list(answers)

        def tell(**args):
            said.append(args)
            answer = left.pop(0) if left else None
            if answer is not None:
                raise answer
        return tell
    away = Unreachable("failed", "does not answer")
    stages._tell(op(away, away), error="why")
    assert said == [{"error": "why"}] * 3
    said.clear()
    stages._tell(op(Error("refused", "its run is not open")), error=None)
    assert len(said) == 1
    monkeypatch.setattr(stages, "AWAY", -1)
    said.clear()
    stages._tell(op(*[away] * 9), error=None)
    assert len(said) == 1


# --- SVC-38: the sandbox service's container made anew while the run's job waits on it -------------------

def test_a_restart_of_the_sandbox_service_while_the_job_waits_to_go_ends_no_job(sandbox_home, monkeypatch):
    """SVC-38: the run's job waits to run its hooks (go_wait) as the service's container is made anew: it asks the next
    daemon, and goes once the run's process says so; a run no longer open ends the wait (False)."""
    monkeypatch.setattr(stages, "WAIT", 2)
    env, run = sandbox_home.env_of_runs, "0a1b2c-00000000"
    driver = RunSandbox(None, env)
    driver.open_run(run, env)
    own = RunSandbox(token(env["HOME"], f"agent:a@{run}"), env)
    asked, got, real = threading.Event(), {}, own.go_wait
    own.go_wait = lambda wait: asked.set() or real(wait)
    waiting = threading.Thread(target=lambda: got.update(go=stages._wait_to_go(own)), daemon=True)
    waiting.start()
    assert asked.wait(30)
    sandbox_home.stop()  # its container made anew
    sandbox_home.start()
    driver.go(run)
    waiting.join(30)
    assert got == {"go": True}
    driver.close_run(run)
    assert stages._wait_to_go(own) is False  # its run closed: no hook to run


def test_the_tests_in_process_stage_leaves_no_descriptor_open_per_run(sandbox_home):
    """tests/support/stages.py: a stage opened on every service (its openers) and closed, run after run,
    with the services' daemons answering (started once): no descriptor left open per run."""
    env = sandbox_home.env_of_runs
    started = [Daemon(env["HOME"], {**os.environ, **env}, name=n, folder=f).start()
               for n, f in (("credentials", "credentials"), (DATA, data_folder()), (AGENT[1], AGENT[0]))]
    try:
        def once(i):
            stage = Stage({**env, "RUN_ID": f"0a1b2{i}"})
            services = support_stages.on_the_service(stage, None, {})
            for key in (api.OPEN, api.DATA_OPEN, agent_service.OPEN):
                stage.spec.state[key]()
            stage.spec.state[helpers.SANDBOX](f"plugin:p@{services.run}")
            support_stages.finished(stage, services)
        fds = sandbox_home.descriptors
        once(0)
        before = fds()
        for i in range(1, 3):
            once(i)
        assert until(lambda: fds() <= before, 10), f"{fds()} descriptors open, {before} after the first run"
    finally:
        for d in started:
            d.stop()


def test_the_staged_fixture_ends_its_stages_the_last_first_on_the_daemons_the_first_started(sb):
    """The first stage starts the sandbox service's daemon, the second uses it; ended the first first,
    the second's close would wait SVC-08's 10 s on a daemon stopped already."""
    fixture = staged.__wrapped__(sb)
    run = next(fixture)
    for run_id in ("abc123", "abc124"):
        run(plugins={"p": "def register(api):\n    api.on_start(lambda run: run.plugin_volume('v'))\n"},
            enabled="p", RUN_ID=run_id)
    began = time.monotonic()
    next(fixture, None)
    assert time.monotonic() - began < 5
