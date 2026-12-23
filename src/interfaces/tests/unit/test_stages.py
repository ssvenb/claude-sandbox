"""src/interfaces/driver/host/stages.py: the host stages of a run, in the run's own process, over
stand-in plugins and a stand-in agent (its agent.py); and the environment runs.py starts them in."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

from common.host import Die
from interfaces.agent.host import agents
from interfaces.driver.host import runs, stages
from interfaces.plugin.host import api, plugins as plugin_interface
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


def test_what_the_run_goes_on_with_is_the_stages_environment_but_what_the_stages_alone_are_handed():
    env = {"RUN_ID": "abc123", "PATH": "/bin", "PROJECT_CONFIG_JSON": "{}", "AGENT_DIR": "/a", "ENABLED_PLUGINS": "x",
           "RESUME": "0", "WORKSPACE_MIRRORS": "/m"}
    assert stages.stage_env_after(env) == {"RUN_ID": "abc123", "PATH": "/bin"}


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
    staged(agent_py, {"brings": provider}, enabled="brings")
    assert log.read_text().splitlines()[0::3] == ["False", "True"]
    stage = staged(agent_py, FROM_ENV="e")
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


def held(folder, sid, run_id, *, exit_file=False, saved=None):
    """A session folder as the session daemon keeps it (its meta.json, its state.json, its exit file)."""
    (folder / sid).mkdir(parents=True)
    (folder / sid / "meta.json").write_text(json.dumps({"id": sid, "ui": "chat", "run_id": run_id, "key": "k",
                                                        "started": 0, "meta": {}, "locks": {}}))
    if saved is not None:
        (folder / sid / "state.json").write_text(json.dumps(saved))
    if exit_file:
        (folder / sid / "exit").write_text("0")


def test_the_running_runs_are_none_where_no_session_daemon_answers_and_none_is_kept(tmp_path, monkeypatch):
    """MIR-11: no daemon and no session folder (or none at all): no running session."""
    monkeypatch.setattr(stages, "SWEEP_WAIT", 0)
    assert stages.running_runs(tmp_path) == set()
    assert stages.running_runs(tmp_path / "none") == set()


def test_without_a_daemon_the_running_runs_are_the_kept_sessions_not_ended(tmp_path, monkeypatch):
    """MIR-11: a session's process is its holder's, so it runs on while no daemon answers: every
    kept session that has not ended (no exit file, none saved) counts as running."""
    held(tmp_path, "s1", "0f0f0f")
    held(tmp_path, "s2", "1e1e1e", saved={"exit": None})
    held(tmp_path, "s3", "2d2d2d", exit_file=True)
    held(tmp_path, "s4", "3c3c3c", saved={"exit": 0})
    monkeypatch.setattr(stages, "SWEEP_WAIT", 0)
    assert stages.running_runs(tmp_path) == {"0f0f0f", "1e1e1e"}


def test_without_a_daemon_a_kept_session_that_cannot_be_read_makes_the_running_runs_unknown(tmp_path, monkeypatch):
    """MIR-11, fail safe: where it cannot tell which runs run, None (nothing is swept)."""
    monkeypatch.setattr(stages, "SWEEP_WAIT", 0)
    held(tmp_path, "s1", "0f0f0f")
    (tmp_path / "s2").mkdir()
    (tmp_path / "s2/meta.json").write_text("{ broken")
    assert stages.running_runs(tmp_path) is None


def test_the_sweep_keeps_the_mirror_of_a_held_session_while_no_daemon_answers(sb, monkeypatch):
    """MIR-11: no session daemon answers, but a session of run 0f0f0f runs on under its holder: its
    mirror stays; one of a run that is over goes (stages.sweep, before the run's job: runs.py)."""
    held(sb.home / ".local/state/claude-sandbox/sessions", "s1", "0f0f0f")
    kept, gone = sb.home / ".agent-workspaces/widget-20200101-0f0f0f", sb.home / ".agent-workspaces/widget-20200101-1e1e1e"
    for d in (kept, gone):
        d.mkdir(parents=True)
    monkeypatch.setattr(stages, "SWEEP_WAIT", 0)
    stages.sweep(sb._env({"RUN_ID": "abc123", "WORKSPACE_MIRRORS": str(sb.home / ".agent-workspaces")}), "agent:a@abc123")
    assert kept.exists() and not gone.exists()


def test_the_running_runs_are_the_session_daemons_sessions_not_yet_exited(tmp_path, monkeypatch):
    """MIR-11: a session's run id while it has no exit; unknown (None) where the daemon cannot say."""
    import socket
    from interfaces.service.host import sandbox as client
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(tmp_path / "daemon.sock"))
    server.listen()
    monkeypatch.setattr(client.Client, "list", lambda self: [{"run_id": "0a0a0a", "exit": None}, {"run_id": "1b1b1b", "exit": 0}])
    assert stages.running_runs(tmp_path) == {"0a0a0a"}

    def failing(self):
        raise client.Failed("no answer")
    monkeypatch.setattr(client.Client, "list", failing)
    assert stages.running_runs(tmp_path) is None
    held(tmp_path, "s1", "0f0f0f")

    def away(self):
        raise client.Failed("the sandbox service does not answer at …")
    monkeypatch.setattr(client.Client, "list", away)
    assert stages.running_runs(tmp_path) == {"0f0f0f"}  # its folders say
    server.close()


def test_the_sweep_removes_the_mirrors_of_runs_that_are_over_but_the_runs_own(sb, monkeypatch):
    """MIR-11: a mirror of a run with no running session is gone; the run's own stays."""
    monkeypatch.setattr(stages, "running_runs", lambda env=None: set())
    left, own = sb.home / ".agent-workspaces/widget-20200101-0f0f0f", sb.home / ".agent-workspaces/widget-20200101-abc123"
    for d in (left, own):
        d.mkdir(parents=True)
    stages.sweep(sb._env({"RUN_ID": "abc123", "WORKSPACE_MIRRORS": str(sb.home / ".agent-workspaces")}), "agent:a@abc123")
    assert not left.exists() and own.exists()


# --- the run's job and the run's process's side of it (SBX-01, SBX-04) -------------------------------

def test_what_the_runs_job_prints_is_relayed_to_the_runs_output_until_the_run_is_over(tmp_path):
    """The job writes into a pipe of the run's process (not its output itself: what a hook started
    would hold that open past the run), whose every byte reaches the run's output before close."""
    out = os.open(tmp_path / "out", os.O_WRONLY | os.O_CREAT, 0o600)
    relay = stages.Relay(out)
    writer = os.dup(relay.write)
    relay.started()
    os.write(writer, b"from a hook\n")
    held_open = os.dup(writer)  # a process a hook started, holding the pipe past the run
    os.close(writer)
    relay.stop()
    assert (tmp_path / "out").read_text() == "from a hook\n" and not relay.thread.is_alive()
    os.close(held_open)
    os.close(out)


def test_the_jobs_output_whose_reader_went_goes_nowhere_rather_than_failing_a_hook(tmp_path):
    r, w = os.pipe()
    fd = os.dup(w)
    stream = stages.Tolerant(open(fd, "w", buffering=1), fd)
    os.close(r)  # the run's process killed
    assert stream.write("said\n") == 5
    stream.write("and more\n")
    stream.flush()
    os.close(w)


def test_the_job_is_told_to_end_when_the_run_closes_or_its_process_goes(monkeypatch):
    """SBX-04: exit_wait answering true, the run no longer open (refused), or the service away and the
    run's process gone: a SIGTERM to the job, which runs its exit hooks."""
    from interfaces.service.host.client import Error
    sent = []
    monkeypatch.setattr(stages.os, "kill", lambda pid, sig: sent.append(sig))
    monkeypatch.setattr(stages.time, "sleep", lambda s: None)

    class Own:
        def __init__(self, *said):
            self.said = list(said)

        def exit_wait(self, wait):
            said = self.said.pop(0)
            if isinstance(said, Exception):
                raise said
            return said
    stages._told_to_end(Own(False, False, True), os.getpid())
    stages._told_to_end(Own(Error("refused", "its run is not open")), os.getpid())
    stages._told_to_end(Own(Error("failed", "does not answer"), Error("failed", "does not answer")), 2 ** 22 + 1)
    assert sent == [stages.signal.SIGTERM] * 3


# --- SVC-38: a restart of the sandbox service's unit while the run or its job waits on it --------------

@pytest.fixture
def sandbox_home():
    """A HOME of its own (a short path) as install.sh leaves it, and `.daemon`: the sandbox service's
    daemon there, a process of its own as its unit runs it (stop() and start(): a restart of the unit,
    its runs taken back)."""
    import shutil
    import tempfile
    from acceptance.services import SANDBOX, Daemon, prepare
    home = Path(tempfile.mkdtemp(prefix="rs-", dir="/tmp"))
    prepare(home, {"PATH": os.environ["PATH"]})
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    d = Daemon(home, {**os.environ, **env}, name=SANDBOX[1], folder=SANDBOX[0]).start()
    d.env_of_runs = env
    yield d
    d.stop()
    shutil.rmtree(home, ignore_errors=True)


def test_a_restart_of_the_sandbox_service_while_the_run_waits_for_its_spec_ends_no_run(sandbox_home, monkeypatch):
    """SVC-38: the run's process waits for its spec (container, held open by the daemon) as the unit is
    restarted: the call hung up on is asked again of the next daemon, which took the run back (SVC-37)."""
    import threading
    from interfaces.service.host.client import sign
    monkeypatch.setattr(stages, "WAIT", 2)
    env, run = sandbox_home.env_of_runs, "0a1b2c-00000000"
    job = stages.RunJob(env, run, [], type("Agent", (), {"name": "a"})(), [])
    job.service.open_run(run, os.getpid(), env)
    job.opened = {}
    got = {}
    waiting = threading.Thread(target=lambda: got.update(spec=job.container()), daemon=True)
    waiting.start()
    time.sleep(0.5)  # the run's process in its stage call
    sandbox_home.stop()  # the unit restarted
    sandbox_home.start()
    from interfaces.service.host.sandbox import RunSandbox
    RunSandbox(sign(f"agent:a@{run}", env), env).staged(None)  # its job, which ran on, says its host stages are done
    waiting.join(30)
    assert got["spec"].pop("command")[-1].endswith("/sandbox.py") and got == {"spec": {"entries": [], "build": []}}


def test_a_restart_of_the_sandbox_service_while_the_job_waits_to_go_ends_no_job(sandbox_home, monkeypatch):
    """SVC-38: the run's job waits to run its hooks (go_wait) as the unit is restarted: it asks the next
    daemon, and goes once the run's process says so; a run no longer open ends the wait (False)."""
    import threading
    from interfaces.service.host.client import sign
    from interfaces.service.host.sandbox import RunSandbox
    monkeypatch.setattr(stages, "WAIT", 2)
    env, run = sandbox_home.env_of_runs, "0a1b2c-00000000"
    driver = RunSandbox(None, env)
    driver.open_run(run, os.getpid(), env)
    own = RunSandbox(sign(f"agent:a@{run}", env), env)
    got = {}
    waiting = threading.Thread(target=lambda: got.update(go=stages._wait_to_go(own, os.getpid())), daemon=True)
    waiting.start()
    time.sleep(0.5)  # the job in its go_wait call
    sandbox_home.stop()  # the unit restarted
    sandbox_home.start()
    driver.go(run)
    waiting.join(30)
    assert got == {"go": True}
    driver.close_run(run)
    assert stages._wait_to_go(own, os.getpid()) is False  # its run closed: no hook to run


def test_a_run_job_leaves_no_descriptor_open_opened_or_not(sandbox_home, tmp_path, monkeypatch):
    """The relays of what a run's job prints, and the service's calls: none left open once the run's
    process closed the run, nor where its open failed (the service away), whether it closes it or not."""
    from interfaces.service.host.client import Client
    monkeypatch.setattr(Client, "__init__", lambda self, service, token=None, env=None, wait=0.2, timeout=600.0, _real=Client.__init__:
                        _real(self, service, token, env, wait, timeout))
    agent = type("Agent", (), {"name": "a"})()

    def fds():
        time.sleep(0.3)
        return len(os.listdir("/proc/self/fd"))
    env = sandbox_home.env_of_runs
    before = fds()
    for i in range(5):
        job = stages.RunJob(env, f"0a1b2c-0000000{i}", [], agent, [sys.executable, "-c", "print('a job')"])
        job.open()
        job.close()
    assert fds() <= before
    away = {**env, "HOME": str(tmp_path)}  # no service answers there
    for i in range(5):
        job = stages.RunJob(away, f"0a1b2c-1000000{i}", [], agent, [sys.executable, "-c", "pass"])
        with pytest.raises(Die):
            job.open()
        if i % 2:
            job.close()
    assert fds() <= before


def test_the_tests_in_process_stage_leaves_no_descriptor_open_per_run(sandbox_home):
    """tests/support/stages.py: a stage opened on every service (its openers) and closed, run after run,
    with the services' daemons answering (started once): no descriptor left open per run."""
    from acceptance.services import AGENT, DATA, Daemon, data_folder
    from interfaces.plugin.host import api as plugin_api
    from interfaces.service.host import agent as agent_service
    from interfaces.service.host import helpers as spec_module
    env = sandbox_home.env_of_runs
    started = [Daemon(env["HOME"], {**os.environ, **env}, name=n, folder=f).start()
               for n, f in (("credentials", "credentials"), (DATA, data_folder()), (AGENT[1], AGENT[0]))]
    try:
        def once(i):
            stage = Stage({**env, "RUN_ID": f"0a1b2{i}"})
            services = support_stages.on_the_service(stage, None, {})
            for key in (plugin_api.OPEN, plugin_api.DATA_OPEN, agent_service.OPEN):
                stage.spec.state[key]()
            stage.spec.state[spec_module.SANDBOX](f"plugin:p@{services.run}")
            support_stages.finished(stage, services)
        once(0)
        time.sleep(0.3)
        before = len(os.listdir("/proc/self/fd"))
        for i in range(1, 6):
            once(i)
        time.sleep(0.3)
        assert len(os.listdir("/proc/self/fd")) <= before
    finally:
        for d in started:
            d.stop()


def test_the_staged_fixture_ends_its_stages_the_last_first_on_the_daemons_the_first_started(sb):
    """The first stage starts the sandbox service's daemon, the second uses it; ended the first first,
    the second's close would wait SVC-08's 10 s on a daemon stopped already."""
    fixture = staged.__wrapped__(sb)
    run = next(fixture)
    for _ in range(2):
        run(plugins={"p": "def register(api):\n    api.on_start(lambda run: run.pass_socket('s', '/run/s'))\n"}, enabled="p")
    began = time.monotonic()
    next(fixture, None)
    assert time.monotonic() - began < 5
