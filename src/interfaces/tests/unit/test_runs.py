"""src/interfaces/driver/host/runs.py: the command line, and the run around its stage and `docker`."""
import base64
import datetime
import json
import os
import shutil
import signal
import subprocess
import threading
import types
from pathlib import Path

import pytest
from support.records import keep

from interfaces.driver.host.credentials import service_run
from common.host import Die, get_logger
from support.harness import REPO, git

from interfaces.agent.host import agents
from interfaces.driver.host import config, kept, plan, runs, views
from interfaces.plugin.host.api import load as api_load, providers_of as api_providers
from services.sandbox.host import planned, sandbox
from services.sandbox.host.spec import Refused
from interfaces.driver.host import stage
from services.interface.wire import HANDED, Error

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"auth": "tok"}}, "plugins": {"demo": {"enabled": True}}}
NEEDY = {**BASE, "plugins": {"demo": {"enabled": True}, "needy": {"enabled": True}}}  # a plugin is off until switched on


@pytest.fixture
def orchestrate(sb, monkeypatch):
    """main() in-process over the sandbox's environment, with the host stages and `docker` stood in
    for. Read back .stages (env, finished, spec, host: what the host stages were handed), .calls (each
    docker command line, its env). Set .refuse to a message: the host stages refuse with it; .taken: the sandbox service refuses the run with it."""
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    sb.roots(plugins_dir=sb.tmp / "plugins")  # the checkout's, for this test (SEC-28)
    (sb.tmp / "plugins/demo").mkdir(parents=True)
    (sb.tmp / "plugins/demo/plugin.json").write_text(json.dumps({}))
    monkeypatch.chdir(sb.cwd)
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGHUP, signal.SIGTERM)}

    class Stage(stage.Stage):
        """The run's stage, recorded: its environment, and whether it was finished."""

        def __init__(self, env):
            super().__init__(env)
            self.record = types.SimpleNamespace(env=self.env, finished=False, spec=self.spec)
            run.stages.append(self.record)
            run.made.append(self)

        def finish(self):
            self.record.finished = True
            super().finish()

    def host_stages(st, agent, agent_api, enabled, loaded, root):
        """The host stages stood in for: they hand the sandbox an entry and a build arg, or refuse."""
        st.record.host = types.SimpleNamespace(agent=agent, agent_api=agent_api, enabled=enabled, loaded=loaded, root=root)
        if run.refuse:
            raise Refused(run.refuse)
        st.spec.entries.append("env:FROM_STAGE=1")
        st.spec.build += ["--build-arg", "B=1", "--build-arg", f"AGENT_VERSION={st.env.get('AGENT_VERSION', '')}"]  # stages.job's, the last

    class Sandbox:
        """The sandbox service as the run's container has it (sandbox.Carried), stood in for: each thing asked of the runtime port
        in .asked, (operation, its fields); an image under a tag has the inputs .label ("": there is none), an image's build ends with
        .codes["build"], the container with .codes["run"]."""
        log = get_logger("sandbox service")
        own = types.SimpleNamespace(network=lambda run_, name: name)
        contained = types.SimpleNamespace(agents=lambda sid, run_, env: {
            "network": {"name": "own"}, "env": {}, "mount": {"source": {"secret": "sandbox/s-agent"}, "target": "/run/claude-sandbox", "readonly": True}})
        run_id_of = staticmethod(lambda run_: run.stages[-1].env["RUN_ID"])

        def __init__(self, known):
            self.known = known
            run.known = known

        def staged_within(self, run_, wait):
            return True

        def backend(self):
            return types.SimpleNamespace(describe=lambda: "a stand-in")

        def save(self, run_):
            pass

        def tied_elsewhere(self, run_, name):
            return False

        def start_agents(self, run_, workload):
            self._ask("workload.run", workload)

        def _ask(self, op, args, said=None, gone=None):
            run.asked.append((op, args))
            if op == "workload.inspect":
                raise Error("not_found", "none")
            if op == "image.list":
                return []
            return {"exit": run.codes["build"], "output": ""} if op == "image.build" else Ended([{"exit": run.codes["run"]}])

    class Credentials:
        """The run on the credentials service, stood in for: what it was opened with and whether it
        was minted and closed, in .credentials; /run/credentials from a directory of the test's."""

        def __init__(self, stage, agent_api, loaded, run_=None, declared=None):
            self.record = types.SimpleNamespace(run=run_, opened=False, minted=False, closed=False, declared=declared)
            run.credentials.append(self.record)

        def open(self):
            self.record.opened = True
            return {"credentials": str(sb.tmp / "credentials")}

        def mount(self):
            return f"mount:ro:/run/credentials:{sb.tmp / 'credentials'}"

        def mint(self):
            self.record.minted = True

        def close(self):
            self.record.closed = True

    class PluginData:
        """The run on the plugin data service, stood in for: what it was opened with and whether it
        was opened and closed, in .data."""

        def __init__(self, stage, run_):
            self.record = types.SimpleNamespace(run=run_, opened=False, closed=False)
            run.data.append(self.record)

        def open(self):
            self.record.opened = True
            return {"dir": str(sb.tmp / "data")}

        def close(self):
            self.record.closed = True

    class Job:
        """The run's job on the sandbox service, stood in for: its host stages run here, on the run's
        Stage (as the job runs them: stages.host_stages, the agent and plugins loaded anew), its exit
        hooks once the run closes it."""

        def __init__(self, env, run_, enabled, agent, planned_):
            self.stage, self.enabled, self.agent = run.made[-1], enabled, agent
            (secret := sb.tmp / f"secret-{len(list(sb.tmp.glob('secret-*')))}").mkdir()  # its plan's files, as its executor is handed them and lays them out (USR-03)
            laid, values = f"{secret}-laid", planned.apart(planned_)[1]
            for key, data in values.items():
                (secret / key).write_bytes(data)
            with monkeypatch.context() as handed:
                handed.setenv(HANDED, str(secret))
                plan.laid_out(json.loads(values["plan"]), laid)
            self.env = self.stage.record.env = {**env, **{var: f"{laid}/{path}" for var, path in planned_["paths"].items()}}
            self.stage.record.job = types.SimpleNamespace(run=run_, opened=False, closed=False, planned=planned_)

        def open(self):
            if run.taken:
                raise Die(run.taken)
            self.stage.record.job.opened = True

        def declarations(self):
            """The job loads the agent's agent.py and the plugin.py ones (what fails raises: Die), and says what they declare."""
            from interfaces.driver.host import credentials as driver_credentials
            from interfaces.plugin.host.plugins import plugin_root
            self.root = plugin_root()
            self.agent_api = agents.load(self.agent)
            self.loaded = {p.name: api_load(p, self.root) for p in self.enabled if p.python}
            found = driver_credentials.declarations(self.agent_api, self.loaded)
            driver_credentials.check_declarations(found)
            return {"credentials": found, "providers": api_providers(self.loaded)}

        def go(self):
            self.stage.record.job.went = True

        def stages(self):
            host_stages(self.stage, self.agent, self.agent_api, self.enabled, self.loaded, self.root)

        def container(self, tty, known, began):
            return Container(self, tty, known)

        def close(self, why=None):
            self.stage.record.job.closed = True
            self.stage.record.job.why = why
            self.stage.finish()

    class Container:
        """The run's container as its process has it, stood in for: the service's own Carried in this process."""

        def __init__(self, job, tty, known):
            of = types.SimpleNamespace(id=job.stage.record.job.run, args={"env": job.env}, state={"session": "s"}, lock=threading.RLock())
            spec = types.SimpleNamespace(entries=job.stage.spec.entries, build=job.stage.spec.build)
            self.carried = sandbox.Carried(Sandbox(known), of, spec, tty, None, {}, lambda: False)

        def wait(self):
            for event in self.carried.events():
                [(what, value)] = event.items()
                if what == "build":
                    print(base64.b64decode(value).decode(), end="")
                elif what == "exit":
                    return value
                elif what == "failed":
                    raise Die(value["message"])
            raise AssertionError("it did not say how the container ended")

        def end(self):
            self.carried.end()
            run.over.append(self)

    monkeypatch.setattr(runs, "Stage", Stage)
    monkeypatch.setattr(runs, "RunCredentials", Credentials)
    monkeypatch.setattr(runs, "RunPluginData", PluginData)
    class Agent(PluginData):
        """The run on the agent service, stood in for, in .agents."""

        def __init__(self, stage, run_, files):
            self.record = types.SimpleNamespace(run=run_, files=files, opened=False, closed=False)
            run.agents.append(self.record)

    monkeypatch.setattr(runs, "RunAgent", Agent)

    class Proxy(PluginData):
        """The run on the credential proxy, stood in for, in .proxies."""

        def __init__(self, stage, run_, user):
            self.record = types.SimpleNamespace(run=run_, opened=False, closed=False, user=user)
            run.proxies.append(self.record)

    monkeypatch.setattr(runs, "RunCredentialProxy", Proxy)
    monkeypatch.setattr(runs.run_job, "RunJob", Job)
    monkeypatch.setattr(runs.plugin_data, "ready", lambda env, run_: run.ready.append(run_))

    def run(*argv, config=BASE, prog="run.sh", **env):
        run.stages, run.asked, run.credentials, run.data, run.made, run.agents, run.ready = [], [], [], [], [], [], []
        run.proxies, run.over, run.known = [], [], None
        if config is not None:
            sb.config(config)
        for k in list(os.environ):
            monkeypatch.delenv(k)
        for k, v in sb._env(env).items():
            monkeypatch.setenv(k, v)
        code = runs.main(list(argv), prog=prog)
        os.chdir(sb.cwd)
        return code
    run.refuse, run.taken, run.codes = "", "", {"build": 0, "run": 0}
    yield run
    for sig, handler in handlers.items():
        signal.signal(sig, handler)


class Ended(list):
    """An attachment to a container that has ended."""

    def close(self):
        pass


def asked(orchestrate, op):
    """What the runtime port was asked for with that operation, each its fields."""
    return [args for what, args in orchestrate.asked if what == op]


# --- the command line ------------------------------------------------------------------------

@pytest.mark.parametrize("argv, opts", [
    ([], {}),
    (["--resume", "0a1b2c"], {"resume": True, "run_id": "0a1b2c"}),
    (["--run-id", "0a1b2c", "--chat"], {"run_id": "0a1b2c", "chat": True}),
    (["--project", "app", "--task", "Fix it", "--set", "A=1", "--set", "B=x=y"],
     {"project": "app", "task": "Fix it", "set": {"A": "1", "B": "x=y"}}),
    (["--project", "app", "--role", "reviewer"], {"project": "app", "role": "reviewer"}),
    (["--run-id", "0a1b2c", "--branch", "fix/login-2"], {"run_id": "0a1b2c", "branch": "fix/login-2"}),
    (["--group", "work", "--role", "lead"], {"group": "work", "role": "lead"}),
    (["--project", "app", "--base", "fix/by-hand"], {"project": "app", "base": "fix/by-hand"}),
    (["--project", "app", "--parent", "ffffff"], {"project": "app", "parent": "ffffff"}),
    (["--project", "app", "--target", "lead/x"], {"project": "app", "target": "lead/x"}),
    (["--project", "app", "--branch", "fix/x", "--target", "lead/x"], {"project": "app", "branch": "fix/x", "target": "lead/x"}),
])
def test_parse_reads_the_options(argv, opts):
    default = {"resume": False, "task": "", "chat": False, "run_id": None, "set": {}, "project": None,
               "group": None, "role": "", "branch": "", "base": "", "target": "", "parent": ""}
    assert runs.parse(argv) == {**default, **opts}


@pytest.mark.parametrize("argv, message", [
    (["--run-id", "nothex"], "Invalid RUN_ID 'nothex'"),
    (["--resume", "ABC123"], "Invalid RUN_ID 'ABC123'"),
    (["--resume", "abc12"], "Invalid RUN_ID 'abc12'"),
    (["--resume"], "Invalid RUN_ID ''"),
    (["--bogus"], "Unknown argument: --bogus"),
    (["--task"], "--task needs the task's text."),
    (["--project"], "--project needs the project's name."),
    (["--role"], "--role needs the role's name."),
    (["--branch"], "--branch needs a branch's name (got '')."),
    (["--branch", "--force"], "--branch needs a branch's name (got '--force')."),
    (["--branch", "a..b"], "--branch needs a branch's name (got 'a..b')."),
    (["--branch", "a b"], "--branch needs a branch's name (got 'a b')."),
    (["--branch", "x.lock"], "--branch needs a branch's name (got 'x.lock')."),
    (["--web"], "Unknown argument: --web"),  # what a project's plugins show is the polling service's (views.py)
    (["--web-action", "p", "act", "x"], "Unknown argument: --web-action"),
    (["--set", "AGENT_EFFORT"], "--set needs NAME=VALUE."),
    (["--set", "=1"], "--set needs NAME=VALUE."),
    (["--resume", "0a1b2c", "--task", "Fix it"], "--task starts a fresh run; it cannot resume one."),
    (["--chat", "--task", "Fix it"], "--chat takes its prompts as commands; it has no --task."),
    (["--group"], "--group needs a project group's name."),
    (["--group", "../x"], "--group needs a project group's name."),
    (["--group", "work", "--project", "app"], "needs the role that orchestrates the group (--role)."),  # CFG-24
    (["--group", "work", "--branch", "fix/x"], "--group: a branch needs a project (--project) whose repo it is on."),  # ORC-234
    (["--base"], "--base needs a branch's name (got '')."),
    (["--target"], "--target needs a branch's name (got '')."),
    (["--target", "a..b"], "--target needs a branch's name (got 'a..b')."),
    (["--base", "a..b"], "--base needs a branch's name (got 'a..b')."),
    (["--group", "work", "--base", "dev"], "an orchestrator's branch is cut from the repo's default branch"),  # ORC-239
    (["--group", "work", "--role", "lead", "--project", "app", "--base", "dev"], "cut from the repo's default branch"),
    (["--branch", "fix/x", "--base", "dev"], "--branch works on an existing branch; --base cuts a new one: not both."),
    (["--parent", "nope"], "--parent needs the run id of the run that started this one (got 'nope')."),
])
def test_a_bad_command_line_says_why_and_how_and_starts_nothing(orchestrate, capsys, argv, message):
    assert orchestrate(*argv, prog="/bin/claude-sandbox") == 1
    said, usage = capsys.readouterr().err.splitlines()
    assert message in said and usage.startswith("Usage: /bin/claude-sandbox [--project NAME | --group NAME]")
    assert (orchestrate.stages, orchestrate.asked) == ([], [])


def test_help_is_the_usage_and_success(orchestrate, capsys):
    assert orchestrate("--help") == 0
    assert capsys.readouterr().err.startswith("Usage: run.sh ")


# --- a run -----------------------------------------------------------------------------------

def test_a_run_is_opened_on_the_credentials_service_minted_and_closed_and_gets_run_credentials(sb, orchestrate):
    """SVC-09, CRED-01, SVC-40: the run opened on the credentials service, its timed credentials minted
    once the host stages are done, closed once it is over; its credentials directory mounted
    read-only at /run/credentials in its container, whatever its hooks mounted."""
    assert orchestrate() == 0
    [opened] = orchestrate.credentials
    [create] = asked(orchestrate, "workload.run")
    assert opened.run == service_run(create["env"]["RUN_ID"], str(sb.cwd))  # no --project: its directory
    assert opened.opened and opened.minted and opened.closed
    assert create["mounts"][1:] == [{"source": {"secret": f"credentials/{opened.run}"}, "target": "/run/credentials", "readonly": True}]


def test_a_run_is_opened_and_closed_on_the_plugin_data_service_under_its_id_kept_with_its_record(sb, orchestrate):
    """SVC-34, DATA-05: the run opened on the plugin data service under the id the credentials service
    has it by, and closed once it is over (SVC-35); that id kept with the run's record (its pinned
    file), for its deletion for good to name (SVC-36)."""
    assert orchestrate() == 0
    [opened] = orchestrate.data
    [credentials] = orchestrate.credentials
    [create] = asked(orchestrate, "workload.run")
    assert opened.run == credentials.run == service_run(create["env"]["RUN_ID"], str(sb.cwd))
    assert opened.opened and opened.closed
    assert config.service_runs(sb._env({}), create["env"]["RUN_ID"]) == [opened.run]
    # And on the agent service (AGS-01) and the sandbox service, whose job ran its hooks (SBX-01), under that id.
    [agent] = orchestrate.agents
    [stage_] = orchestrate.stages
    assert agent.run == stage_.job.run == opened.run and agent.opened and agent.closed
    assert stage_.job.opened and stage_.job.closed


def test_a_run_is_opened_and_closed_on_the_credential_proxy_under_its_id(sb, orchestrate):
    """CPX-01: the run opened on the credential proxy under the id the other services have it by, and
    closed once it is over."""
    assert orchestrate() == 0
    [opened] = orchestrate.proxies
    [data] = orchestrate.data
    assert opened.run == data.run and opened.opened and opened.closed


@pytest.fixture
def delegated(monkeypatch):
    """What each run was opened with on the delegation service, stood in for."""
    seen = []

    class Delegating:
        def __init__(self, env, run_, starter):
            self.record = types.SimpleNamespace(run=run_, env=env, starter=starter, opened=False, closed=False)
            seen.append(self.record)

        def open(self):
            self.record.opened = True

        def close(self):
            self.record.closed = True
    monkeypatch.setattr(runs, "RunDelegation", Delegating)
    return seen


def test_a_run_is_opened_and_closed_on_the_delegation_service_under_its_id(orchestrate, delegated):
    """ORC-61, ORC-216: the run opened on the delegation service (where it answers) under the id the other
    services have it by, before its hooks run, and closed once it is over."""
    assert orchestrate() == 0
    [opened] = delegated
    [data] = orchestrate.data
    assert opened.run == data.run and opened.opened and opened.closed
    assert opened.starter["HOME"] == opened.env["HOME"]  # what its sessions run with


def test_a_run_the_services_do_not_answer_keeps_no_id_to_forget(sb, orchestrate, monkeypatch):
    """SVC-09: the run stopped before it opened anywhere: no id kept, so its deletion asks no service."""
    def refuse(self):
        raise runs.Die("the credentials service does not answer")
    monkeypatch.setattr(runs.RunCredentials, "open", refuse)
    assert orchestrate("--run-id", "0a1b2c") == 1
    assert config.service_runs(sb._env({}), "0a1b2c") == []


def test_two_runs_of_one_run_id_are_two_runs_on_the_services_by_their_directory_or_project(sb, orchestrate, tmp_path):
    """INST-01: a run is its id and its project, project group or (without either) directory: two of
    one RUN_ID are opened on the services under two ids, each its RUN_ID and its key's digest."""
    ids = []
    for where in (tmp_path / "a", tmp_path / "b"):
        where.mkdir()
        os.chdir(where)
        assert orchestrate("--run-id", "0a1b2c") == 0
        ids += [r.run for r in orchestrate.credentials]
    assert ids == [service_run("0a1b2c", str(tmp_path / "a")), service_run("0a1b2c", str(tmp_path / "b"))]
    assert all(i.startswith("0a1b2c-") and len(i) == 15 for i in ids) and ids[0] != ids[1]
    assert config.service_runs(sb._env({}), "0a1b2c") == ids  # each kept, for forget_run to name (SVC-36)
    assert service_run("0a1b2c", "@work") != service_run("0a1b2c", "work")  # a group is no project of its name


def test_a_run_its_host_stages_refuse_is_closed_on_the_credentials_service_unminted(orchestrate):
    """A refusing host stage: nothing minted, the run closed on the credentials service all the same."""
    orchestrate.refuse = "no"
    assert orchestrate() == 1
    [opened] = orchestrate.credentials
    assert opened.opened and not opened.minted and opened.closed


def test_a_run_builds_the_agents_image_and_runs_it_with_what_the_stage_handed_over(sb, orchestrate, capsys):
    assert orchestrate() == 0
    # Old images looked for after the build and once the container ended (INST-46, INST-137).
    assert [op for op, _ in orchestrate.asked] == ["workload.inspect", "image.list", "image.build", "image.list", "workload.run", "workload.attach", "image.list"]
    [build], [create] = asked(orchestrate, "image.build"), asked(orchestrate, "workload.run")
    image = build["name"]
    assert image == sandbox.image_tag("claude", "project", "project")  # the agent's and the project file's name
    assert build["args"] == {"AGENT": "claude", "AGENT_VERSION": "1.2.3", "ENABLED_PLUGINS": "demo", "B": "1"}
    assert build["labels"] == {"claude-sandbox.inputs": sandbox.image_inputs(REPO, [x for k, v in build["args"].items() for x in ("--build-arg", f"{k}={v}")]),
                               "claude-sandbox.agent": "claude", "claude-sandbox.kind": "project", "claude-sandbox.name": "project",
                               "claude-sandbox.file": str(sb.tmp / "project.json"), "claude-sandbox.arg.agent_version": "1.2.3"}
    env = create["env"]
    run_id = env["RUN_ID"]
    assert len(run_id) == 6 and int(run_id, 16) >= 0
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    assert env == {"RUN_ID": run_id, "RUN_DATE": today, "RESUME": "0", "AGENT": "claude", "HOST_UID": str(os.getuid()),
                   "ENABLED_PLUGINS": "demo", "FROM_STAGE": "1", "RUN_BRANCH": f"claude-code/{today}-{run_id}"}  # SET-78, SET-80
    assert (create["name"], create["image"], create["terminal"], create["input"]) == (f"sandbox-{run_id}", image, True, True)
    [host] = orchestrate.stages
    assert host.finished and host.host.agent.name == "claude" and [p.name for p in host.host.enabled] == ["demo"]
    assert (host.env["RUN_ID"], host.env["AGENT"], host.env["ENABLED_PLUGINS"],
            host.env["RESUME"], host.env["AGENT_DIR"]) == (run_id, "claude", "demo", "0", str(REPO / "agents/claude"))
    assert "HOST_CWD" not in host.env  # the directory run.sh was started in is nothing to a run (CFG-20)
    # The token's name, not the token: the stage's proxy reads it from the authentications itself.
    assert host.env["CLAUDE_AUTH"] == "tok" and json.loads((Path(host.env["SANDBOX_SETTINGS_DIR"]) / "auth.json").read_text()) == {
        "tok": {"type": "claude-token", "token": "t"}}
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in host.env and "t" not in host.env.values()
    out = capsys.readouterr().out
    for line in (f"📄 Project config: {sb.tmp / 'project.json'}", "⚙️  Project settings: agentVersion agents.claude.auth",
                 "🔐 Authentication: tok", "🤖 Agent: claude", "🔌 Plugins: demo"):
        assert line in out


def test_the_image_is_the_projects_agents(sb, orchestrate):
    assert orchestrate(config={"agent": "copilot"}) == 0
    [build], [create] = asked(orchestrate, "image.build"), asked(orchestrate, "workload.run")
    assert build["name"] == sandbox.image_tag("copilot", "project", "project") and build["args"]["AGENT"] == "copilot"
    assert create["env"]["AGENT"] == "copilot" and create["image"] == build["name"]
    assert orchestrate.stages[0].env["AGENT_DIR"] == str(REPO / "agents/copilot")


def test_each_project_has_an_image_of_its_own(orchestrate, projects):
    """Regression (#146): every project built to claude-agent:<agent>, so of two sessions starting
    at once, one could run the image the other had just built (its plugins, its tools). Each agent
    and project has its own tag now, which a rebuild moves on, its old image removed."""
    def image(*argv, **kw):
        assert orchestrate(*argv, **kw) == 0
        [build], [create] = asked(orchestrate, "image.build"), asked(orchestrate, "workload.run")
        assert create["image"] == build["name"]
        return build["name"]
    here = image()
    assert here == sandbox.image_tag("claude", "project", "project")  # PROJECT_CONFIG_FILE: its name (project.json)
    assert image(config={**BASE, "plugins": {"demo": {"enabled": False}}}) == here  # another plugin mix: replaced
    assert image(config={**BASE, "agentVersion": "1.2.4"}) == here  # a new CLI too
    projects(None)
    assert image("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == sandbox.image_tag("claude", "project", "app")
    assert image("--group", "test") == sandbox.image_tag("claude", "group", "test")


def test_INST_136_a_run_says_which_projects_and_groups_there_are(sb, orchestrate, projects):
    """INST-138: a project whose file is gone, a group taken out of the project groups; what cannot be read says nothing of any."""
    projects(None)  # app.json in the projects' directory
    sb.config(BASE)

    def there(kind, name, file=""):
        return sandbox.still_there(orchestrate.known, kind, name, file)
    assert orchestrate(config=None) == 0  # PROJECT_CONFIG_FILE: sb.tmp/project.json
    assert there("project", "app") and not there("project", "gone") and not there("project", "../app")
    assert there("group", "test") and not there("group", "team")
    # A project run from a file elsewhere (a regression: its image went with the next session of another) is there as long as that is.
    elsewhere = str(sb.tmp / "project.json")
    assert there("project", "project", elsewhere)
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 0 and there("project", "project", elsewhere)
    (sb.tmp / "project.json").unlink()
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 0 and not there("project", "project", elsewhere)


def test_resume_run_id_task_and_chat_reach_docker_run(orchestrate):
    orchestrate("--run-id", "0a1b2c")  # created first: it keeps its branch, so it may be resumed (SET-81)
    orchestrate("--resume", "0a1b2c", "--chat")
    [create] = asked(orchestrate, "workload.run")
    # A chat has no terminal: its stdio is the bridge's wire.
    assert create["input"] and not create["terminal"] and create["env"]["AGENT_UI"] == "chat"
    assert {"RUN_ID": "0a1b2c", "RESUME": "1"}.items() <= create["env"].items() and orchestrate.stages[0].env["RESUME"] == "1"
    orchestrate("--run-id", "0a1b2c", "--task", "Fix #7: it's \"broken\"")
    [create] = asked(orchestrate, "workload.run")
    assert create["input"] and create["terminal"]
    assert {"RUN_ID": "0a1b2c", "RESUME": "0", "AGENT_TASK": "Fix #7: it's \"broken\""}.items() <= create["env"].items()
    assert create["name"] == "sandbox-0a1b2c"
    orchestrate()
    assert not {"AGENT_TASK", "AGENT_UI"} & set(asked(orchestrate, "workload.run")[0]["env"])


def test_a_resumed_run_takes_the_agent_profile_model_and_effort_it_started_with_whatever_its_group_and_role_say_now(sb, orchestrate, capsys):
    """SET-54, SET-75: a new run keeps them (config.pin); its resumption reads them back."""
    profiles = [{"name": "first", "auth": "tok"}, {"name": "second", "auth": "tok", "agentVersion": "2.0.0"}]
    sb.config({**BASE, "agentProfile": "second", "model": "sonnet", "effort": "high"})
    system = json.loads((sb.tmp / "settings.json").read_text())
    system["agents"]["claude"]["profiles"] = profiles  # the profiles, as this machine holds them
    (sb.tmp / "settings.json").write_text(json.dumps(system))
    assert orchestrate("--run-id", "0a1b2c", config=None) == 0
    env = orchestrate.stages[0].env
    assert (env["AGENT_VERSION"], env["AGENT_MODEL"], env["AGENT_EFFORT"]) == ("2.0.0", "sonnet", "high")
    assert "👤 Agent profile: claude second" in capsys.readouterr().out
    (sb.tmp / "groups/test.json").write_text(json.dumps({"agent": "copilot"}))  # the group moves on
    (sb.tmp / "roles.json").write_text(json.dumps({"test": {"groupSettings": {"test": {"model": "haiku", "effort": "low"}}}}))  # the role too
    assert orchestrate("--resume", "0a1b2c", config=None) == 0
    env = orchestrate.stages[0].env
    assert (env["AGENT"], env["AGENT_VERSION"], env["AGENT_MODEL"], env["AGENT_EFFORT"]) == ("claude", "2.0.0", "sonnet", "high")
    # A pick in its composer since (WEB-216): on a terminal laid in; behind the chat bridge its agent is
    # told it, so it starts on the role's current model, which an unlisted pick leaves it on (WEB-219).
    config.pick(sb._env({}), "0a1b2c", "model", "opus")
    config.pick(sb._env({}), "0a1b2c", "effort", "max")
    assert orchestrate("--resume", "0a1b2c", config=None) == 0
    assert (orchestrate.stages[0].env["AGENT_MODEL"], orchestrate.stages[0].env["AGENT_EFFORT"]) == ("opus", "max")
    assert orchestrate("--resume", "0a1b2c", "--chat", config=None) == 0
    assert (orchestrate.stages[0].env["AGENT_MODEL"], orchestrate.stages[0].env["AGENT_EFFORT"]) == ("haiku", "high")
    (sb.tmp / "roles.json").write_text(json.dumps({"test": {}}))
    assert orchestrate("--run-id", "0d0d0d", config=None) == 0  # a new one: the group's
    assert orchestrate.stages[0].env["AGENT"] == "copilot"


def test_a_run_is_refused_a_role_model_its_agent_does_not_take(sb, orchestrate, capsys):
    """SET-64, by run.sh: naming the setting."""
    sb.config({**BASE, "model": "gpt-5"})
    (sb.tmp / "groups/test.json").write_text(json.dumps({"agent": "copilot"}))
    assert orchestrate(config=None) == 1
    assert ".model is set, but the copilot agent takes no model" in capsys.readouterr().err


def test_branch_reaches_the_container_fresh_or_resumed(orchestrate):
    """The run works on that existing branch (git-workspace): a resumed run is given it again."""
    for resume in ("--run-id", "--resume"):
        orchestrate(resume, "0a1b2c", "--branch", "fix/login")
        assert asked(orchestrate, "workload.run")[0]["env"]["RUN_BRANCH"] == "fix/login"


def test_the_target_branch_reaches_the_container_as_the_cores(orchestrate):
    """targetBranch, the sandbox's own setting (the role's per project group): what several plugins
    read (git-workspace cuts from it, token-auth's gh aims pull requests at it) is the core's."""
    orchestrate(config={**BASE, "targetBranch": "develop"})
    assert asked(orchestrate, "workload.run")[0]["env"]["TARGET_BRANCH"] == "develop"
    assert orchestrate.stages[0].env["TARGET_BRANCH"] == "develop"
    orchestrate()
    assert "TARGET_BRANCH" not in asked(orchestrate, "workload.run")[0]["env"]


def test_your_environment_carries_no_setting_and_set_does_for_this_run_alone(orchestrate):
    """Not AGENT_EFFORT from your shell: --set alone overrides a setting, and only a setting."""
    config = {**BASE, "effort": "high"}
    orchestrate(config=config, AGENT_EFFORT="low", OTHER="kept")
    env = orchestrate.stages[0].env
    assert (env["AGENT_EFFORT"], env["OTHER"]) == ("high", "kept")
    orchestrate("--set", "AGENT_EFFORT=low", config=config)
    assert orchestrate.stages[0].env["AGENT_EFFORT"] == "low"
    assert orchestrate("--set", "SANDBOX_STARTED_BY=pr-review", config=config) == 1


def test_base_hands_the_stages_its_branch_over_the_projects_base_branch(orchestrate):
    """GW-40: --base is the run's BASE_BRANCH, what git-workspace cuts its branch from; none without it."""
    orchestrate("--base", "fix/by-hand", config=BASE)
    assert orchestrate.stages[0].env["BASE_BRANCH"] == "fix/by-hand"
    orchestrate(config=BASE)
    assert "BASE_BRANCH" not in orchestrate.stages[0].env


def test_a_resumed_run_keeps_the_day_it_was_created_as_run_created(sb, orchestrate, monkeypatch):
    """ORC-180, GW-04: a run created on 2026-12-10 and resumed on 2026-12-11 hands its stages
    RUN_CREATED 20261210 (an orchestrator's integration branch is named by it), RUN_DATE today's."""
    class Day(datetime.datetime):
        today_ = "2026-12-10"

        @classmethod
        def now(cls, tz=None):
            return datetime.datetime.fromisoformat(cls.today_ + "T12:00:00+00:00")
    monkeypatch.setattr(runs.datetime, "datetime", Day)
    assert orchestrate("--run-id", "0a1b2c", config=BASE) == 0
    env = orchestrate.stages[0].env
    assert (env["RUN_DATE"], env["RUN_CREATED"]) == ("20261210", "20261210")
    assert config.read_pinned(sb._env({}), "0a1b2c")["created"] == "20261210"
    Day.today_ = "2026-12-11"
    assert orchestrate("--resume", "0a1b2c", config=BASE) == 0
    env = orchestrate.stages[0].env
    assert (env["RUN_DATE"], env["RUN_CREATED"]) == ("20261211", "20261210")


class Day(datetime.datetime):
    """The day a test says it is (UTC)."""
    today_ = "2026-12-10"

    @classmethod
    def now(cls, tz=None):
        return datetime.datetime.fromisoformat(cls.today_ + "T12:00:00+00:00")


def test_SET_78_SET_80_a_new_run_names_its_own_branch_once_and_hands_it_every_stage(sb, orchestrate, monkeypatch):
    """SET-78: <prefix>/<yyyymmdd>-<RUN_ID>, the prefix the group's branchPrefix (BRANCH_PREFIX, SET-23),
    kept with the run; RUN_BRANCH and BRANCH_PREFIX in the host stages and the container."""
    monkeypatch.setattr(runs.datetime, "datetime", Day)
    Day.today_ = "2026-12-10"
    assert orchestrate("--run-id", "0a1b2c", config={**BASE, "branchPrefix": "team"}) == 0
    env = orchestrate.stages[0].env
    assert (env["RUN_BRANCH"], env["BRANCH_PREFIX"]) == ("team/20261210-0a1b2c", "team")
    assert {"RUN_BRANCH": "team/20261210-0a1b2c", "BRANCH_PREFIX": "team"}.items() <= asked(orchestrate, "workload.run")[0]["env"].items()
    assert config.kept_branch(sb._env({}), "0a1b2c") == "team/20261210-0a1b2c"


def test_SET_23_without_a_group_prefix_the_agents_own_and_no_BRANCH_PREFIX(orchestrate, monkeypatch):
    monkeypatch.setattr(runs.datetime, "datetime", Day)
    Day.today_ = "2026-12-10"
    assert orchestrate("--run-id", "0a1b2c", config={**BASE, "branchPrefix": " "}) == 0
    env = orchestrate.stages[0].env
    assert env["RUN_BRANCH"] == "claude-code/20261210-0a1b2c" and "BRANCH_PREFIX" not in env
    assert "BRANCH_PREFIX" not in asked(orchestrate, "workload.run")[0]["env"]


def test_SET_79_SET_80_a_resumed_run_takes_its_kept_branch_and_branch_wins_over_it(orchestrate, monkeypatch):
    """SET-79: resumed another day, its prefix changed since: the branch it kept. SET-80: --branch's over it."""
    monkeypatch.setattr(runs.datetime, "datetime", Day)
    Day.today_ = "2026-12-10"
    assert orchestrate("--run-id", "0a1b2c", config={**BASE, "branchPrefix": "one"}) == 0
    Day.today_ = "2026-12-11"
    assert orchestrate("--resume", "0a1b2c", config={**BASE, "branchPrefix": "two"}) == 0
    assert orchestrate.stages[0].env["RUN_BRANCH"] == "one/20261210-0a1b2c"
    assert orchestrate("--resume", "0a1b2c", "--branch", "fix/y", config=BASE) == 0
    assert orchestrate.stages[0].env["RUN_BRANCH"] == "fix/y"


def test_SET_82_SET_83_SET_87_a_new_run_keeps_its_project_branch_role_parent_and_start(sb, orchestrate):
    """SET-82, SET-83, SET-87: what a created run's record keeps beside pin's; SVC-66: a resume clears its
    deleted mark and keeps the time again."""
    assert orchestrate("--run-id", "0a1b2c", "--branch", "fix/y", "--parent", "0c0c0c", config=BASE) == 0
    env = sb._env({})
    rec = kept.run(env, "0a1b2c")
    assert rec["works_on"] == "fix/y" and rec["parent"] == "0c0c0c" and rec["started"]
    assert rec["project"] and "role" in rec
    keep(env, "0a1b2c", {**rec, "deleted": True, "started": "2020-01-01T00:00:00+00:00"})
    assert orchestrate("--resume", "0a1b2c", config=BASE) == 0
    again = kept.run(env, "0a1b2c")
    assert "deleted" not in again and again["started"] > "2020-01-01T00:00:00+00:00"


def test_SET_88_a_new_run_keeps_its_target_and_a_resume_leaves_it(sb, orchestrate):
    """SET-88: --target kept by name; no target: the default-branch mark; a resume changes neither."""
    assert orchestrate("--run-id", "0a1b2c", "--branch", "fix/y", "--target", "rel/x", config=BASE) == 0
    env = sb._env({})
    assert kept.run(env, "0a1b2c")["target"] == "rel/x"
    assert orchestrate("--resume", "0a1b2c", "--target", "rel/z", config=BASE) == 0
    assert kept.run(env, "0a1b2c")["target"] == "rel/x"
    assert orchestrate("--run-id", "0a1b2d", "--branch", "fix/y", config=BASE) == 0
    rec = kept.run(env, "0a1b2d")
    assert rec["target_default"] is True and "target" not in rec


def test_SET_84_SET_85_kept_role_is_the_records_role_and_parent_where_it_keeps_them(sb):
    env = sb._env({})
    keep(env, "0a1b2c", {"agent": "claude", "profile": "", "role": "rev", "parent": "0c0c0c"})
    assert runs.kept_role(env, "0a1b2c") == {"role": "rev", "parent": "0c0c0c"}
    keep(env, "0a1b2c", {"agent": "claude", "profile": "", "role": "", "parent": ""})
    assert runs.kept_role(env, "0a1b2c") == {"parent": ""}
    keep(env, "0a1b2c", {"agent": "claude", "profile": "", "parent": "nope"})
    assert runs.kept_role(env, "0a1b2c") == {}
    assert runs.kept_role(env, "0d0d0d") == {}


def test_SVC_66_kept_where_is_the_records_group_else_its_project(sb):
    env = sb._env({})
    for rec, where in (({"group": "g", "project": "p"}, {"group": "g"}), ({"group": "", "project": "p"}, {"project": "p"}),
                       ({"group": "../x"}, {}), ({}, {})):
        keep(env, "0a1b2c", {"agent": "claude", "profile": "", **rec})
        assert runs.kept_where(env, "0a1b2c") == where


def test_SET_81_a_run_that_kept_no_branch_is_not_resumed(sb, orchestrate, capsys):
    """SET-81: nothing kept, or a record from before runs kept their branch: refused before any stage."""
    keep(sb._env({}), "0e0e0e", {"agent": "claude", "profile": "", "created": "20261201"})
    for run_id in ("0d0d0d", "0e0e0e"):
        assert orchestrate("--resume", run_id, config=BASE) == 1
        assert "created before runs kept their branch, so it cannot be resumed" in capsys.readouterr().err
    assert orchestrate.stages == [] and asked(orchestrate, "workload.run") == []


def test_ORC_222_orchestrates_is_handed_as_ORCHESTRATES_1_and_false_as_none(orchestrate):
    """ORC-222: the role's `orchestrates` for the group (here the configuration's own) on: ORCHESTRATES=1
    for every stage; off: none."""
    assert orchestrate("--group", "test", config={**BASE, "orchestrates": True}) == 0
    assert orchestrate.stages[0].env["ORCHESTRATES"] == "1"
    assert asked(orchestrate, "workload.run")[0]["env"]["ORCHESTRATES"] == "1"
    assert orchestrate("--group", "test", config={**BASE, "orchestrates": False}) == 0
    assert "ORCHESTRATES" not in orchestrate.stages[0].env
    assert "ORCHESTRATES" not in asked(orchestrate, "workload.run")[0]["env"]


def test_ORC_157_a_projects_run_as_a_role_that_orchestrates_its_group_is_refused_naming_the_groups_run(orchestrate, capsys):
    assert orchestrate(config={**BASE, "orchestrates": True}) == 1
    assert "start the group's run instead (run.sh --group test --role test)" in capsys.readouterr().err
    assert orchestrate.stages == [] and asked(orchestrate, "workload.run") == []


def test_target_hands_the_stages_its_branch_as_target_branch_over_the_roles(orchestrate):
    """SET-76, SET-37: --target is the run's TARGET_BRANCH, the stages' and the container's, over
    whatever the configuration says (a role's targetBranch, roleTargetBranch off: SET-13, SET-17)."""
    orchestrate("--target", "lead/x", config=BASE, TARGET_BRANCH="dev", ROLE_TARGET_BRANCH="0")
    assert orchestrate.stages[0].env["TARGET_BRANCH"] == "lead/x"
    orchestrate(config=BASE)
    assert "TARGET_BRANCH" not in orchestrate.stages[0].env


@pytest.mark.parametrize("build, run, code", [(5, 0, 5), (0, 3, 3), (0, -signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_builds_or_the_containers_and_the_stage_is_let_go(orchestrate, build, run, code):
    orchestrate.codes.update(build=build, run=run)
    assert orchestrate() == code
    assert len(asked(orchestrate, "workload.run")) == (0 if build else 1) and orchestrate.stages[0].finished


def test_the_stage_is_let_go_however_the_run_ends(orchestrate, monkeypatch):
    def interrupted(*args, **kw):
        raise KeyboardInterrupt
    monkeypatch.setattr(sandbox.Carried, "events", interrupted)
    assert orchestrate() == 130 and orchestrate.stages[0].finished


def test_a_hangup_or_a_term_ends_the_run_with_its_status(orchestrate):
    orchestrate()
    for sig in (signal.SIGHUP, signal.SIGTERM):
        with pytest.raises(SystemExit) as e:
            signal.getsignal(sig)(sig, None)
        assert e.value.code == 128 + sig


# --- what stops a run before docker ---------------------------------------------------------

@pytest.mark.parametrize("config, argv, message", [
    ({"agents": {"claude": "high"}}, [], ".agents must be an object of objects"),
    (BASE, ["--set", "API_SECRET=1"], "--set API_SECRET: not a sandbox setting."),
    ({**BASE, "agent": "nope"}, [], "Unknown agent 'nope'"),
    ({**BASE, "agents": {"claude": {"auth": "nobody"}}}, [], "No authentication 'nobody'"),
    ({**BASE, "plugins": {"demo": {"enabled": "maybe"}}}, [], "must be 0 or 1"),
    (BASE, ["--project", "nope"], "No project 'nope'"),
    (BASE, ["--project", "../app"], "No project '../app': there is no"),
    (BASE, ["--project", ""], "No project '': there is no"),
])
def test_a_refusal_is_said_once_and_starts_nothing(orchestrate, capsys, config, argv, message):
    assert orchestrate(*argv, config=config) == 1
    err = capsys.readouterr().err
    assert err.startswith("❌ sandbox: ") and message in err and err.count("\n") == 1  # LOG-03
    assert (orchestrate.stages, orchestrate.asked) == ([], [])


def test_the_core_runs_with_no_plugin_shipped(sb, orchestrate):
    """A plugin-agnostic core: no plugins directory at all, and a run still starts, its agent plain."""
    shutil.rmtree(sb.tmp / "plugins")
    assert orchestrate(config={**BASE, "plugins": {}}) == 0
    [host] = orchestrate.stages
    assert host.env["ENABLED_PLUGINS"] == ""


def test_an_unset_required_setting_stops_the_run_before_its_stage(sb, orchestrate, capsys):
    (sb.tmp / "plugins/needy").mkdir()
    (sb.tmp / "plugins/needy/plugin.json").write_text(json.dumps({"requiredEnv": ["NEEDY_KEY"], "settings": [{"key": "key", "env": "NEEDY_KEY"}]}))
    assert orchestrate(config=NEEDY) == 1
    assert "Plugin 'needy' requires its NEEDY_KEY" in capsys.readouterr().err and orchestrate.stages == []


def test_a_refusing_stage_says_why_once_and_its_exit_hooks_run(orchestrate, capsys):
    """A hook's refusal (its die, PLG-22, AGT-80) is said as run.sh says any: once, exit status 1;
    nothing is built, and the stage is finished all the same (its exit hooks run)."""
    orchestrate.refuse = "Plugin 'demo': no routes"
    assert orchestrate() == 1
    assert capsys.readouterr().err == "❌ demo: no routes\n" and orchestrate.asked == []
    assert orchestrate.stages[0].finished
    assert orchestrate.stages[0].job.why == "Plugin 'demo': no routes"  # the sandbox service logs why (LOG-18)


def test_an_agents_bash_host_side_is_refused_before_its_stage(sb, orchestrate, capsys):
    """AGT-83: an agent with a home.sh, host.sh, after-sign-in.sh or forget-run.sh starts nothing."""
    old = sb.tmp / "agents/old"
    old.mkdir(parents=True)
    (old / "agent.json").write_text("{}")
    (old / "host.sh").write_text("touch ran\n")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert orchestrate(config={"agent": "old"}) == 1
    assert ("Agent 'old' has a host.sh (agents/old/host.sh), which the sandbox does not run: "
            "an agent's host side is its agent.py.") in capsys.readouterr().err
    assert (orchestrate.stages, orchestrate.asked) == ([], [])


def test_an_agent_py_whose_register_fails_stops_the_run_before_its_stage(sb, orchestrate, capsys):
    """AGT-80: before anything of the run is done, the agent and the exception named."""
    broken = sb.tmp / "agents/broken"
    broken.mkdir(parents=True)
    (broken / "agent.json").write_text("{}")
    (broken / "agent.py").write_text("def register(api):\n    raise RuntimeError('no CLI')\n")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert orchestrate(config={"agent": "broken"}) == 1
    assert "❌ broken: register(api) failed: no CLI" in capsys.readouterr().err
    # Loaded in the run's job alone (SEC-28): no hook ran, the run opened on no other service, nothing started.
    [stage_] = orchestrate.stages
    assert not hasattr(stage_, "host") and not hasattr(stage_.job, "went") and stage_.job.closed
    assert (orchestrate.credentials, orchestrate.asked) == ([], [])


def test_the_stages_are_handed_the_agents_registrations_and_the_loaded_plugins(sb, orchestrate):
    """AGT-74: the agent's agent.py is loaded (its registrations), and every enabled plugin.py."""
    (sb.tmp / "plugins/demo/plugin.py").write_text("def register(api):\n    api.on_start(lambda run: None)\n")
    assert orchestrate() == 0
    host = orchestrate.stages[0].host
    assert host.agent_api.name == "claude" and host.agent_api.homes and host.agent_api.starts
    assert list(host.loaded) == ["demo"] and host.root == sb.tmp / "plugins"


def test_a_chat_needs_the_agents_bridge(sb, orchestrate, capsys):
    plain = sb.tmp / "agents/plain"
    plain.mkdir(parents=True)
    (plain / "agent.json").write_text("{}")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert orchestrate("--chat", config={"agent": "plain"}) == 1
    assert "The plain agent has no chat bridge (agents/plain/chat.mjs)" in capsys.readouterr().err
    assert (orchestrate.stages, orchestrate.asked) == ([], [])


def test_jq_is_required_on_the_host(sb, orchestrate, capsys, monkeypatch):
    monkeypatch.setattr(runs.shutil, "which", lambda name: None)
    assert orchestrate() == 1
    assert "jq is required on the host" in capsys.readouterr().err and orchestrate.stages == []


# --- --project ------------------------------------------------------------------------------

@pytest.fixture
def projects(sb):
    listing = sb.tmp / "projects"  # the settings directory's (SET-31, CFG-01)
    listing.mkdir(parents=True)

    # The repo is a plugin's setting (git-workspace's, here a stand-in's) declaring REPO_URL, which
    # the core works out for every stage; setting it runs that plugin, as any of its settings would.
    (sb.tmp / "plugins/cloner").mkdir(parents=True)
    (sb.tmp / "plugins/cloner/plugin.json").write_text(json.dumps(
        {"enabledBy": "settings", "settings": [{"key": "repo", "env": "REPO_URL", "type": "string"}]}))

    def project(repo, **config):
        # Its own part in its file, its role's and the sandbox's where sb.config puts them.
        plugins = {**config.pop("plugins", {}), **({"cloner": {"repo": repo}} if repo is not None else {})}
        path = sb.config({**BASE, **config, **({"plugins": plugins} if plugins else {})})
        path.rename(listing / "app.json")
        return listing / "app.json"
    return project


def test_a_project_names_its_file_and_a_repo_on_this_machine_is_refused(sb, orchestrate, projects, capsys):
    """A project's repo is a git URL alone: a path on this machine, a checkout even, is refused."""
    repo = sb.tmp / "repo"
    git("init", "-q", repo, cwd=sb.tmp)
    path = projects(str(repo))
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 1
    said = capsys.readouterr()
    assert f"📄 Project config: {path}" in said.out and "Project 'app': its repo must be a git URL" in said.err + said.out
    assert orchestrate.stages == []


@pytest.mark.parametrize("repo, url", [("https://github.com/acme/private-widgets.git", True), (None, False), ("  ", False)])
def test_a_projects_git_url_is_cloned_in_the_container_alone(orchestrate, projects, repo, url):
    """No repo here: a URL is REPO_URL, for a plugin to clone (CFG-09)."""
    projects(repo)
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None, REPO_URL="from your shell") == 0
    env = orchestrate.stages[0].env
    assert env["REPO_URL"] == (repo if url else "")
    assert ("cloner" in env["ENABLED_PLUGINS"].split()) == url  # an empty repo runs nothing


def test_without_a_project_or_a_group_no_run_starts_whatever_directory_it_is_in(sb, orchestrate, capsys, monkeypatch):
    """CFG-20: a checkout with an origin is no project of its own."""
    git("init", "-q", sb.cwd, cwd=sb.tmp)
    git("remote", "add", "origin", "https://github.com/acme/here.git", cwd=sb.cwd)
    monkeypatch.chdir(sb.cwd)
    assert orchestrate(PROJECT_CONFIG_FILE=None) == 1
    assert "Name the project (--project NAME) or the project group (--group NAME)" in capsys.readouterr().err
    assert orchestrate.stages == []
    assert orchestrate(PROJECT_CONFIG_FILE=str(sb.tmp / "none.json")) == 1  # one that names no file
    assert "No project file" in capsys.readouterr().err and orchestrate.stages == []


# --- --group, --parent ----------------------------------------------------------------------

def test_a_project_groups_run_has_no_repo_and_the_groups_and_its_roles_settings(sb, orchestrate, projects, capsys):
    """An orchestrator's: no project's file (one named in your environment is not its), an empty
    /workspace, what the system, the group and the role's part for the group say; SANDBOX_GROUP
    for every stage."""
    config = {**BASE, "plugins": {**BASE["plugins"], "cloner": {"repo": "https://github.com/acme/app.git"}}, "targetBranch": "main"}
    assert orchestrate("--group", "test", config=config) == 0
    env = orchestrate.stages[0].env
    assert (env["REPO_URL"], env["SANDBOX_GROUP"], env["SANDBOX_ROLE"]) == ("", "test", "test")
    assert "PROJECT_CONFIG_FILE" not in env  # no project's file, though the shell names one (ORC-157 tells them apart)
    resolved = json.loads(env["PROJECT_CONFIG_JSON"])
    assert "group" not in resolved  # the project's own: not this run's
    assert "plugins" not in resolved and env["ENABLED_PLUGINS"] == ""  # nor are the plugins it switches on
    assert resolved["targetBranch"] == "main" and env["TARGET_BRANCH"] == "main"  # the role's, for the group
    assert "🗂️  Project group: test" in capsys.readouterr().out
    # A project's run names its group too.
    assert orchestrate(config=config) == 0
    assert orchestrate.stages[0].env["SANDBOX_GROUP"] == "test"


@pytest.mark.parametrize("again", [False, True], ids=["new", "resumed"])
def test_INST_147_a_run_the_sandbox_service_refuses_leaves_the_record_of_its_run_id_and_the_forge_alone(sb, orchestrate, projects, branches_made, capsys, again):
    """Regression: its process wrote the record, and had its branch made, before it asked for the run."""
    projects("https://github.com/acme/app.git", orchestrates=True)
    args = ["--group", "test", "--role", "test", "--project", "app"]
    assert orchestrate(*args, "--branch", "fix/x", "--run-id", "0a0b0c", config=None, PROJECT_CONFIG_FILE=None) == 0
    before, branches = kept.run(sb._env({}), "0a0b0c"), list(branches_made)
    orchestrate.taken = "the container sandbox-0a0b0c runs already: it is another run's"
    capsys.readouterr()
    assert orchestrate(*args, *(["--resume", "0a0b0c"] if again else ["--branch", "fix/y", "--run-id", "0a0b0c"]), config=None, PROJECT_CONFIG_FILE=None) == 1
    assert capsys.readouterr().err == "❌ sandbox: the container sandbox-0a0b0c runs already: it is another run's\n"
    assert kept.run(sb._env({}), "0a0b0c") == before and branches_made == branches
    assert orchestrate.credentials == orchestrate.data == orchestrate.agents == [] and not hasattr(orchestrate.stages[0], "host")


def test_a_group_there_is_not_is_refused(orchestrate, capsys):
    assert orchestrate("--group", "elsewhere") == 1
    assert "No project group 'elsewhere'" in capsys.readouterr().err and orchestrate.stages == []


def test_a_run_another_runs_agent_started_is_told_so_before_its_roles_briefing(orchestrate):
    assert orchestrate("--parent", "ffffff", config={**BASE, "briefing": "Review, never push."}) == 0
    [create] = asked(orchestrate, "workload.run")
    briefing = create["env"]["ROLE_BRIEFING"]
    assert briefing.startswith("This session was started by another agent (an orchestrator, run ffffff), not by a person.")
    assert briefing.endswith("\n\nReview, never push.")
    assert runs.started_by("") == ""


def test_ORC_61_a_runs_sessions_run_with_the_environment_it_was_started_with(orchestrate, delegated):
    """What a session this run's agent starts runs with (the delegation service has it): the environment the run started with, without its settings and
    before anything of the run; none of its stages', nor its container's."""
    assert orchestrate("--group", "test", AGENT_EFFORT="max", SOMETHING_OF_YOURS="kept", **{k: None for k in ("RUN_ID", "RUN_DATE", "RESUME", "AGENT")}) == 0
    [opened] = delegated
    assert opened.starter["SOMETHING_OF_YOURS"] == "kept" and "AGENT_EFFORT" not in opened.starter
    assert {"RUN_ID", "RUN_DATE", "SANDBOX_GROUP", "SANDBOX_ROLE", "REPO_URL", "PROJECT_CONFIG_JSON", "ENABLED_PLUGINS", "SANDBOX_HOST_NAME"} \
        <= set(orchestrate.stages[0].env) - set(opened.starter)


def test_a_runs_push_paths_are_never_your_shells(orchestrate):
    """TOK-40, TOK-61: PUSH_PATHS and PUSH_DENIED_PATHS are the core's, from the role's token alone."""
    assert orchestrate(PUSH_PATHS='["x/**"]', PUSH_DENIED_PATHS='["y/**"]') == 0
    assert not {"PUSH_PATHS", "PUSH_DENIED_PATHS"} & set(orchestrate.stages[0].env)


# --- --role -------------------------------------------------------------------------------------

def test_the_roles_briefing_reaches_the_container_and_its_name_the_stages(sb, orchestrate, capsys):
    assert orchestrate(config={**BASE, "briefing": "Review, never push."}) == 0
    [create] = asked(orchestrate, "workload.run")
    env = create["env"]
    assert env["ROLE_BRIEFING"] == "Review, never push."
    assert orchestrate.stages[0].env["SANDBOX_ROLE"] == "test"
    assert "🎭 Role: test" in capsys.readouterr().out


def test_a_role_there_is_not_is_refused(sb, orchestrate, capsys):
    assert orchestrate("--role", "reviewer") == 1
    assert "No role 'reviewer'" in capsys.readouterr().err and orchestrate.stages == []


def test_only_role_says_which_role(sb, orchestrate, capsys):
    """Not your environment: a SANDBOX_ROLE exported in it is not the run's."""
    sb.config({**BASE, "briefing": "B"})
    assert orchestrate(config=None, SANDBOX_ROLE="other") == 0
    assert orchestrate.stages[0].env["SANDBOX_ROLE"] == "test"


# --- the role's demo (DEV-74) ---------------------------------------------------------------------

def served_plugin(sb):
    """A plugin that gives a run a demo with its `run` (on by default) and its `port` on, as dev-server does."""
    (sb.tmp / "plugins/served").mkdir(parents=True, exist_ok=True)
    (sb.tmp / "plugins/served/plugin.json").write_text(json.dumps({"demo": ["run", "port"], "settings": [
        {"key": "run", "type": "boolean", "default": True}, {"key": "port", "type": "integer"}]}))


@pytest.mark.parametrize("role, served, demo", [
    ({"demo": True}, {"enabled": True, "port": 3000}, True),
    ({}, {"enabled": True, "port": 3000}, False),  # unset: off (DEV-75)
    ({"demo": False}, {"enabled": True, "port": 3000}, False),
    ({"demo": True}, {"enabled": True}, False),  # no port: no demo
    ({"demo": True}, {"enabled": True, "port": 3000, "run": False}, False),  # DEV-93's switch off
    ({"demo": True}, {"port": 3000}, False),  # the plugin is off
])
def test_a_run_has_a_demo_where_its_role_and_a_plugins_settings_give_it_one(sb, orchestrate, role, served, demo):
    """The stages are told (SANDBOX_DEMO); the driver has it of the run's plan."""
    served_plugin(sb)
    assert orchestrate(config={**BASE, **role, "plugins": {**BASE["plugins"], "served": served}}) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == ("1" if demo else "0")


def test_a_resumed_run_has_a_demo_by_its_roles_demo_as_it_is_now(sb, orchestrate):
    """DEV-77: not as it was at its start."""
    served_plugin(sb)
    config = {**BASE, "plugins": {**BASE["plugins"], "served": {"enabled": True, "port": 3000}}}
    assert orchestrate("--run-id", "0a1b2c", config=config) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == "0"
    assert orchestrate("--resume", "0a1b2c", config={**config, "demo": True}) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == "1"


def test_a_resumed_run_has_a_demo_by_its_projects_run_as_it_is_now(sb, orchestrate):
    """DEV-77, DEV-74: the project's `run` (DEV-93) switched off since its start takes the demo away,
    and back on gives it again."""
    served_plugin(sb)
    config = {**BASE, "demo": True, "plugins": {**BASE["plugins"], "served": {"enabled": True, "port": 3000}}}
    assert orchestrate("--run-id", "0a1b2c", config=config) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == "1"
    off = {**config, "plugins": {**config["plugins"], "served": {"enabled": True, "port": 3000, "run": False}}}
    assert orchestrate("--resume", "0a1b2c", config=off) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == "0"
    assert orchestrate("--resume", "0a1b2c", config=config) == 0
    assert orchestrate.stages[0].env["SANDBOX_DEMO"] == "1"


@pytest.mark.parametrize("value", ["yes", 1, 0, "true"])
def test_a_roles_demo_that_is_not_true_or_false_refuses_the_run_naming_the_role_and_demo(sb, orchestrate, capsys, value):
    """DEV-76."""
    assert orchestrate(config={**BASE, "demo": value}) == 1
    assert f"Role 'test' in {sb.tmp / 'roles.json'}: .demo must be true or false" in capsys.readouterr().err
    assert orchestrate.stages == []


# --- what a driver may ask without starting a run, and a run as a process of its own ---------------

def test_a_run_as_a_process_of_its_own_takes_the_command_lines_arguments(sb):
    """runs.command(): what the web UI's server starts for a session, in place of this process."""
    command = runs.command()
    assert command[0] == runs.sys.executable and command[1].endswith("src/interfaces/driver/host/__main__.py")
    done = subprocess.run([*command, "--help"], capture_output=True, text=True, cwd=sb.cwd, env=sb._env({}))
    assert done.returncode == 0 and done.stderr.startswith("Usage: run.sh [--project NAME | --group NAME]")
    bad = subprocess.run([*command, "--run-id", "nothex"], capture_output=True, text=True, cwd=sb.cwd, env=sb._env({}))
    assert bad.returncode == 1 and "Invalid RUN_ID 'nothex'" in bad.stderr


# --- a project group's run on one of its projects (ORC-231..ORC-239) --------------------------------

@pytest.fixture
def branches_made(monkeypatch):
    """runs.create_branch stood in for: each (project, branch) it was asked, in order."""
    made = []
    monkeypatch.setattr(runs, "create_branch", lambda env, project, branch: made.append((project, branch)))
    return made


def test_ORC_231_a_groups_run_on_a_project_has_its_repo_its_settings_and_its_image(sb, orchestrate, projects, branches_made, capsys):
    """ORC-231, ORC-232, INST-33, ORC-236: `--group test --role test --project app`, the role
    orchestrating test: app's file and repo, SANDBOX_PROJECT app, still ORCHESTRATES=1 and the group
    said; the image is app's; its branch made on the forge first."""
    projects("https://github.com/acme/app.git", orchestrates=True)
    assert orchestrate("--group", "test", "--role", "test", "--project", "app", "--branch", "fix/x", config=None,
                       PROJECT_CONFIG_FILE=None) == 0
    env = orchestrate.stages[0].env
    assert (env["REPO_URL"], env["SANDBOX_PROJECT"], env["SANDBOX_GROUP"], env["ORCHESTRATES"], env["RUN_BRANCH"]) == \
        ("https://github.com/acme/app.git", "app", "test", "1", "fix/x")
    assert env["PROJECT_CONFIG_FILE"].endswith("projects/app.json")
    said = capsys.readouterr().out
    assert "🗂️  Project group: test" in said and "📄 Project config: " in said
    [build] = asked(orchestrate, "image.build")
    assert build["name"] == sandbox.image_tag("claude", "project", "app")
    assert branches_made == [("app", "fix/x")]
    [opened] = orchestrate.credentials
    assert opened.run == service_run(env["RUN_ID"], "@test")  # the group's run still (ORC-232)


def test_ORC_235_a_groups_run_on_a_project_is_resumed_on_it_and_its_branch(sb, orchestrate, projects, branches_made):
    """ORC-235, ORC-236: resumed with no --project, or another's and another branch: on app and fix/x as
    kept, its branch asked for again."""
    projects("https://github.com/acme/app.git", orchestrates=True)
    assert orchestrate("--group", "test", "--role", "test", "--project", "app", "--branch", "fix/x", "--run-id", "0a0b0c",
                       config=None, PROJECT_CONFIG_FILE=None) == 0
    for more in ([], ["--project", "other", "--branch", "y"]):
        assert orchestrate("--group", "test", "--role", "test", "--resume", "0a0b0c", *more, config=None, PROJECT_CONFIG_FILE=None) == 0
        env = orchestrate.stages[0].env
        assert (env["SANDBOX_PROJECT"], env["RUN_BRANCH"]) == ("app", "fix/x")
    assert branches_made == [("app", "fix/x")] * 3


def test_a_resumed_groups_run_on_no_project_stays_on_none(sb, orchestrate, projects, branches_made):
    """ORC-235: one started on no project is resumed on none, whatever --project says."""
    projects("https://github.com/acme/app.git", orchestrates=True)
    assert orchestrate("--group", "test", "--role", "test", "--run-id", "0a0b0d", config=None, PROJECT_CONFIG_FILE=None) == 0
    assert orchestrate("--group", "test", "--role", "test", "--resume", "0a0b0d", "--project", "app", config=None,
                       PROJECT_CONFIG_FILE=None) == 0
    env = orchestrate.stages[0].env
    assert env["REPO_URL"] == "" and "SANDBOX_PROJECT" not in env and branches_made == []


def test_CFG_24_a_groups_run_on_a_project_as_a_role_that_does_not_orchestrate_is_refused(sb, orchestrate, projects, branches_made, capsys):
    projects("https://github.com/acme/app.git", orchestrates=False)
    assert orchestrate("--group", "test", "--role", "test", "--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 1
    assert "does not orchestrate the project group test" in capsys.readouterr().err
    assert orchestrate.stages == [] and asked(orchestrate, "workload.run") == [] and branches_made == []


def test_ORC_157_the_refusal_names_the_groups_run_on_the_project_too(sb, orchestrate, projects, capsys):
    projects("https://github.com/acme/app.git", orchestrates=True)
    assert orchestrate("--project", "app", "--role", "test", config=None, PROJECT_CONFIG_FILE=None) == 1
    assert "(run.sh --group test --role test --project app)" in capsys.readouterr().err


def test_ORC_233_a_project_of_another_group_is_refused_naming_the_groups_projects(sb, monkeypatch):
    """ORC-233: check_on refuses a project of another group (or none there), naming the group's."""
    listing = sb.tmp / "projects"
    listing.mkdir()
    for name, group in (("a", "g"), ("b", "g"), ("x", "h")):
        (listing / f"{name}.json").write_text(json.dumps({"group": group}))
    env = {**sb.env, "SANDBOX_SETTINGS_DIR": str(sb.tmp)}
    runs.check_on(env, "g", "a")
    with pytest.raises(runs.Die, match=r"'x' is not a project of the project group g \(its projects: a, b\)"):
        runs.check_on(env, "g", "x")
    with pytest.raises(runs.Die, match="nope"):
        runs.check_on(env, "g", "nope")


class _Views:
    """views.connect stood in for: provided() raises `fails`, else answers; `.asked` what it was asked."""

    def __init__(self, fails=None):
        self.fails, self.asked = fails, []

    def provided(self, project, name, arg):
        self.asked.append((project, name, arg))
        if self.fails:
            raise self.fails
        return {"created": True, "message": "ok"}


@pytest.mark.parametrize("fails, said", [
    (None, None),
    (views.NoProvider("none"), None),  # ORC-238
    (views.NotProvided("A configuration error: two\nprovide it"), "A configuration error: two provide it"),  # ORC-237
    (views.ProviderFailed("forge said no\non two lines"), "forge said no on two lines"),
    (views.Failed("polling down"), "polling down"),
])
def test_ORC_236_ORC_237_ORC_238_create_branch(monkeypatch, fails, said):
    stand_in = _Views(fails)
    monkeypatch.setattr(views, "connect", lambda env=None, folder=None: stand_in)
    if said is None:
        runs.create_branch({}, "app", "fix/x")
    else:
        with pytest.raises(runs.Die) as e:
            runs.create_branch({}, "app", "fix/x")
        assert said in str(e.value) and "\n" not in str(e.value) and "fix/x" in str(e.value)
    assert stand_in.asked == [("app", "forge.create-branch", {"name": "fix/x"})]


@pytest.mark.parametrize("value", ["debug", None])
def test_LOG_13_the_container_is_handed_the_runs_CLAUDE_SANDBOX_LOG_where_it_has_one(orchestrate, sb, value):
    """LOG-13: debug on in a run is debug on in its container-side helpers; none set, none handed."""
    if value:
        sb.env["CLAUDE_SANDBOX_LOG"] = value
    else:
        sb.env.pop("CLAUDE_SANDBOX_LOG", None)
    assert orchestrate() == 0
    [create] = asked(orchestrate, "workload.run")
    assert create["env"].get("CLAUDE_SANDBOX_LOG") == value


def test_SVC_70_a_run_being_deleted_for_good_is_not_resumed(sb, orchestrate, capsys):
    """Refused before any stage, however the resume names it, its record as it was."""
    rec = {"agent": "claude", "profile": "", "branch": "claude/20261201-0e0e0e", "project": "app", "deleted": True, "deleting": True}
    keep(sb._env({}), "0e0e0e", rec)
    assert orchestrate("--resume", "0e0e0e", config=BASE) == 1
    assert "Run 0e0e0e is being deleted for good and cannot be resumed" in capsys.readouterr().err
    assert orchestrate.stages == [] and asked(orchestrate, "workload.run") == [] and kept.run(sb._env({}), "0e0e0e") == rec


def test_SVC_60_SVC_70_a_sweep_that_marks_the_run_as_it_is_resumed_wins(sb, orchestrate, capsys, monkeypatch):
    assert orchestrate("--run-id", "0a1b2c", config=BASE) == 0
    own = runs.kept_branch

    def swept_meanwhile(env, run_id):
        found = own(env, run_id)
        keep(env, run_id, {**kept.run(env, run_id), "deleted": True, "deleting": True})
        return found
    monkeypatch.setattr(runs, "kept_branch", swept_meanwhile)
    assert orchestrate("--resume", "0a1b2c", config=BASE) == 1
    assert "is being deleted for good" in capsys.readouterr().err
    [opened] = orchestrate.stages  # on the sandbox service alone (INST-147), and closed again: no hook has run
    assert opened.job.closed and not hasattr(opened, "host") and orchestrate.credentials == []


# --- a run's own containers (SBX-32): what its process there is, has and is handed ----------------------------

HOST_IMAGES = ["/opt/venv/bin/python", "/opt/claude-sandbox/src/interfaces/driver/host/__main__.py"]


def test_STK_07_a_command_of_this_checkouts_is_the_host_images_in_the_runs_container_and_any_other_is_as_it_is(monkeypatch):
    """Whichever checkout a driver runs from: a container has neither it nor its Python. The arguments are the run's (a path among them stays one)."""
    assert runs.in_the_image([*runs.command(), "--project", "app", "--task", runs.command()[1]]) == [*HOST_IMAGES, "--project", "app", "--task", runs.command()[1]]
    assert runs.in_the_image(runs.command()) == HOST_IMAGES
    for other in (["/tmp/stand-in", "--project", "app"], runs.command()[:1], [*runs.command()[::-1]], []):
        assert runs.in_the_image(other) == other
    own = runs.command()
    monkeypatch.setattr(runs, "command", lambda: ["/tmp/stand-in"])  # a test's, or a driver's of another checkout
    assert runs.in_the_image([*own, "--chat"]) == [*HOST_IMAGES, "--chat"] and runs.in_the_image(["/tmp/stand-in"]) == ["/tmp/stand-in"]


@pytest.mark.parametrize("certificates", [{"SSL_CERT_FILE": "/image/ca.pem", "SSL_CERT_DIR": ""}, {}])
def test_USR_16_the_runs_containers_have_the_images_own_and_the_rest_of_the_runs(monkeypatch, certificates):
    """PATH, HOME, the services' addresses, the certificates' variables (one the image does not set, none) and the agent's directory are not the plan's."""
    for name in (*runs.CERTIFICATES, "OTHER"):
        monkeypatch.delenv(name, raising=False)
    image = {"PATH": "/opt/venv/bin:/usr/bin", "HOME": "/home/user", "CLAUDE_SANDBOX_SERVICES": "sandbox=sandbox:17810", **certificates}
    for name, value in {**image, "OF_THE_IMAGE": "1", "TZ": "UTC"}.items():
        monkeypatch.setenv(name, value)
    planned_ = {"PATH": "/usr/local/bin", "HOME": "/elsewhere", "CLAUDE_SANDBOX_SERVICES": "sandbox=127.0.0.1:1", "SSL_CERT_FILE": "/u/ca.pem",
                "SSL_CERT_DIR": "/u/certs", "REQUESTS_CA_BUNDLE": "/u/bundle.pem", "AGENT_DIR": "/u/checkout/agents/copilot", "AGENT": "copilot", "TZ": "CET", "OTHER": "x"}
    kept_ = dict(planned_)
    assert runs.of_the_container(planned_) == {**image, "AGENT": "copilot", "AGENT_DIR": str(REPO / "agents/copilot"), "TZ": "CET", "OTHER": "x"}
    assert planned_ == kept_  # the plan's stays as it is: the delegation service's starter, say


@pytest.fixture
def carried_out(orchestrate, sb, monkeypatch):
    """carried_out(plan, *argv, **env): a run whose process, `argv` its command line, was handed that plan in its container's secret, with that environment; as `orchestrate`."""
    def run(plan_, *argv, **env):
        folder = sb.tmp / "handed"
        folder.mkdir(mode=0o700, exist_ok=True)
        (folder / "plan").write_text(json.dumps(plan_))
        (folder / "plan").chmod(0o600)
        return orchestrate(*argv, config=None, **{HANDED: str(folder), **env})
    return run


def test_USR_02_a_runs_process_does_the_plan_it_was_handed_whatever_its_command_line_and_the_users_files_say_by_now(sb, orchestrate, carried_out, monkeypatch, capsys):
    """And USR-16: with the container's own places. Its command line names a run that could not be planned."""
    sb.config(BASE)
    made = runs.plan_of(runs.parse(["--run-id", "0a1b2c", "--set", "AGENT_EFFORT=low"]), sb._env({"PATH": f"/of/the/starter:{sb._env({})['PATH']}", "OTHER": "kept"}))
    job = runs.run_job.RunJob
    monkeypatch.setattr(runs.run_job, "RunJob", lambda env, run_, enabled, agent, planned_: job(env, run_, enabled, agent, {**planned_, "files": made["files"]}))
    shutil.rmtree(sb.tmp / "auth-files", ignore_errors=True)
    (sb.tmp / "auth.json").unlink()
    (sb.tmp / "project.json").unlink()
    monkeypatch.setattr(runs, "plan_of", lambda *a, **k: pytest.fail("a run that was handed its plan read the user's files again"))
    assert carried_out({k: v for k, v in made.items() if k != "files"}, "--project", "gone") == 0
    [stage_] = orchestrate.stages
    assert (stage_.env["RUN_ID"], stage_.env["AGENT_EFFORT"], stage_.env["OTHER"]) == ("0a1b2c", "low", "kept")
    assert stage_.env["PATH"] == sb._env({})["PATH"] and stage_.job.run == made["run"]["id"] and stage_.finished
    assert asked(orchestrate, "workload.run")[0]["env"]["RUN_ID"] == "0a1b2c" and "🤖 Agent: claude" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["debug", None])
def test_LOG_13_a_run_that_logs_debug_lines_does_so_in_its_own_process(orchestrate, monkeypatch, value):
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "")  # what is set below goes with the test, also where there was none
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG")
    monkeypatch.setattr(runs, "_run_staged", lambda *a: 0)
    assert runs.carry_out({"run": {"env": {"AGENT": "claude", **({"CLAUDE_SANDBOX_LOG": value} if value else {})}, "said": [], "plugins": []}}) == 0
    assert os.environ.get("CLAUDE_SANDBOX_LOG") == value


def test_what_a_containers_process_is_told_of_itself_is_never_a_runs_of_its_starter():
    """An orchestrator run's process starts others: its token, its secret and its session are its own."""
    env = {"SANDBOX_SERVICE_TOKEN": "driver.mac", HANDED: "/run/claude-sandbox", "SANDBOX_SESSION": "0badcafe", "AGENT_TASK": "x", "HOME": "/h"}
    assert runs.starters(env) == {"HOME": "/h"}


# --- the driver's environment: its proxies (USR-15) and its certificates (USR-18) -------------------------------

@pytest.mark.parametrize("name", ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"])
@pytest.mark.parametrize("url, address", [
    ("http://127.0.0.1:3128", "127.0.0.1:3128"), ("http://localhost:3128/", "localhost:3128"), ("https://proxy.localhost", "proxy.localhost"), ("socks5h://[::1]:1080", "[::1]:1080"),
    ("127.8.9.1:3128", "127.8.9.1:3128"), ("localhost", "localhost"), ("http://me:hunter2@LOCALHOST.:3128/x", "LOCALHOST.:3128"), ("http://me:hun@ter/2@127.1:3128", "127.1:3128"),
    ("me:hunter2@localhost:3128", "localhost:3128")])
def test_USR_15_a_proxy_on_the_hosts_loopback_stops_the_start_naming_the_variable_and_the_address(name, url, address):
    """No container reaches it. A password in it is never said."""
    with pytest.raises(Die, match=rf"^{name} names a proxy at ") as e:
        runs.check_proxies({"HOME": "/h", name: url})
    assert f" {address}, " in str(e.value) and "listen on an address of Docker's bridge too, and name it as host.docker.internal" in str(e.value)
    assert "hun" not in str(e.value) and "me:" not in str(e.value)


@pytest.mark.parametrize("url", ["", "http://proxy.example:3128", "http://localhost.example:3128", "http://localhosts:3128", "http://notlocalhost:3128", "http://128.0.0.1:3128",
                                 "http://host.docker.internal:3128", "http://172.17.0.1:3128", "http://localhost:x@proxy.example:3128", "http://[bad"])
def test_USR_15_any_other_proxy_is_no_matter(url):
    """One that only begins like localhost, or whose user name does; one that is no URL is its reader's to refuse."""
    env = {name: url for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")}
    assert runs.check_proxies({**env, "NO_PROXY": "localhost,127.0.0.1", "FTP_PROXY": "http://localhost:1"}) is None


def test_USR_15_the_run_is_refused_before_anything_of_it_is_asked_or_started(orchestrate, capsys):
    assert orchestrate(HTTPS_PROXY="http://me:hunter2@localhost:3128") == 1
    said = capsys.readouterr()
    assert "❌ sandbox: HTTPS_PROXY names a proxy at localhost:3128, " in said.err and "hunter2" not in said.out + said.err
    assert (orchestrate.stages, orchestrate.asked) == ([], [])


def test_USR_18_a_variable_of_the_users_that_names_certificates_is_warned_of_and_the_run_goes_on(orchestrate, capsys):
    assert orchestrate(SSL_CERT_FILE="/u/ca.pem", REQUESTS_CA_BUNDLE="/u/bundle.pem", SSL_CERT_DIR="") == 0
    said = [line for line in capsys.readouterr().err.splitlines() if "USR-18" in line]
    assert [line.split()[2] for line in said] == ["SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"], said
    assert all(line.startswith("⚠️  sandbox: ") and "./install.sh last found" in line for line in said)
    assert orchestrate() == 0 and "USR-18" not in capsys.readouterr().err
