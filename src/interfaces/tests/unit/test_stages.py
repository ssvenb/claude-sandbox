"""src/interfaces/driver/host/stages.py: the host stages of a run, in the run's job, over stand-in
plugins and a stand-in agent (its agent.py); and the environment runs.py starts them in."""
import os
import signal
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


def test_the_environ_is_everything_resolved_with_this_python_first_on_path(tmp_path):
    env = runs.environ({"PATH": "/bin", "X": "1", "HOME": "/h"}, config={"plugins": {"a": {}}}, agent_dir=tmp_path,
                       enabled=["a", "b"], resume="1")
    assert env == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1", "HOME": "/h", "PROJECT_CONFIG_JSON": '{"plugins":{"a":{}}}',
                   "AGENT_DIR": str(tmp_path), "ENABLED_PLUGINS": "a b", "RESUME": "1",
                   "WORKSPACE_MIRRORS": "/h/.agent-workspaces"}  # the one place it is said (plugins.py)
    assert runs.environ({}, config=None, agent_dir=tmp_path, enabled=[], resume="0")["PROJECT_CONFIG_JSON"] == ""


def test_the_environ_says_where_the_mirrors_are_whatever_the_shell_exports(tmp_path):
    """MIR-06 (#271 review 2): no setting; a shell's WORKSPACE_MIRRORS is dropped, not merged."""
    env = runs.environ({"HOME": "/h", "WORKSPACE_MIRRORS": "/elsewhere", "RESUME": "1"}, config=None, agent_dir=tmp_path,
                       enabled=[], resume="0")
    assert (env["WORKSPACE_MIRRORS"], env["RESUME"]) == ("/h/.agent-workspaces", "0")
    assert env["WORKSPACE_MIRRORS"] == runs.workspace_mirrors({"HOME": "/h"})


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
    run.pass_mount(run.env["HOME"], "/h", "ro")
    run.pass_port(80)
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
    assert stage.spec.entries == ["env:FROM_ENV=e", "env:V=1", f"mount:ro:/h:{sb.home}", "port:80::127.0.0.1"]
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
    from support.harness import REPO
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


def test_the_sweep_removes_the_mirrors_of_runs_that_are_over_but_the_runs_own(sb):
    """MIR-11: a mirror of a run with no running session is gone; a running one's and the run's own stay."""
    left, running, own = (sb.home / f".agent-workspaces/widget-20200101-{run}" for run in ("0f0f0f", "1a1a1a", "abc123"))
    for d in (left, running, own):
        d.mkdir(parents=True)
    stages.sweep(sb._env({"RUN_ID": "abc123", "WORKSPACE_MIRRORS": str(sb.home / ".agent-workspaces")}), None, ["1a1a1a"])
    assert not left.exists() and running.exists() and own.exists()


@pytest.mark.parametrize("going, swept", [({"running": ["1a1a1a"]}, [["1a1a1a"]]), ({"running": []}, [[]]),
                                          ({"running": None}, []), (None, [])])
def test_the_runs_job_sweeps_the_mirrors_only_where_it_is_told_which_runs_have_a_session(sb, staged, monkeypatch, going, swept):
    """MIR-11, fail safe: a session's process runs on under its holder while no daemon answers, and which do only
    that service says: told of none (None, not an empty list), the run's job sweeps nothing. A run over before its
    hooks may run has none run."""
    staged(None)  # the agent "a"
    said, ran = [], []

    class Own:
        def __init__(self, token, env):
            assert token == "its token"

        def declared(self, credentials=None, providers=None, error=None):
            said.append(("declared", credentials, error))

        def staged(self, error=None):
            said.append(("staged", error))
    monkeypatch.setattr(stages, "RunSandbox", Own)
    monkeypatch.setattr(stages, "taken_tokens", lambda: {"agent:a@abc123-0": "its token"})
    monkeypatch.setattr(stages, "_told_to_end", lambda own: None)
    monkeypatch.setattr(stages, "_wait_to_go", lambda own: going)
    monkeypatch.setattr(stages, "sweep", lambda env, own, running: ran.append(running))

    def refusing(*_):
        raise Die("no more")  # the job would wait for the run's end
    monkeypatch.setattr(stages, "host_stages", refusing)
    for name, value in sb._env({"AGENT": "a", "ENABLED_PLUGINS": ""}).items():
        monkeypatch.setenv(name, value)
    for stream in ("stdout", "stderr"):
        monkeypatch.setattr(sys, stream, getattr(sys, stream))  # which the job makes its own
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
    try:
        assert stages.job("abc123-0") == 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    assert ran == swept
    assert said == [("declared", [], None), *([("staged", "no more")] if going is not None else [])]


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


# --- SVC-38: a restart of the sandbox service's unit while the run's job waits on it -------------------

def test_a_restart_of_the_sandbox_service_while_the_job_waits_to_go_ends_no_job(sandbox_home, monkeypatch):
    """SVC-38: the run's job waits to run its hooks (go_wait) as the unit is restarted: it asks the next
    daemon, and goes once the run's process says so, told which runs have a session; a run no longer open
    ends the wait (None)."""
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
    sandbox_home.stop()  # the unit restarted
    sandbox_home.start()
    driver.go(run, ["1a1a1a"])
    waiting.join(30)
    assert got == {"go": {"running": ["1a1a1a"]}}
    driver.close_run(run)
    assert stages._wait_to_go(own) is None  # its run closed: no hook to run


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
        def fds():
            return len(os.listdir("/proc/self/fd"))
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
        run(plugins={"p": "import os\ndef register(api):\n    api.on_start(lambda run: os.close(run.pass_socket('s', '/run/s')))\n"},
            enabled="p", RUN_ID=run_id)
    began = time.monotonic()
    next(fixture, None)
    assert time.monotonic() - began < 5
