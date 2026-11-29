"""src/orchestrator/main.py: the command line, and the run around its stage and `docker`."""
import datetime
import json
import os
import shutil
import signal
import types

import pytest
from support.harness import REPO

from orchestrator import main, stage

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"auth": "tok"}}}


@pytest.fixture
def orchestrate(sb, monkeypatch):
    """main() in-process over the sandbox's environment, with the stage and `docker` stood in for.
    Read back .stages (mode, env, args, stdout, finished), .calls (each docker command line, its env)."""
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env.update(SANDBOX_AUTH_FILE=str(auth), PLUGIN_ROOT=str(sb.tmp / "plugins"))
    (sb.tmp / "plugins/demo").mkdir(parents=True)
    (sb.tmp / "plugins/demo/plugin.json").write_text(json.dumps({"defaultEnabled": True}))
    monkeypatch.chdir(sb.cwd)
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGHUP, signal.SIGTERM)}

    class Stage:
        def __init__(self, mode, env, *args, stdout=None):
            if run.refuse:
                raise stage.StageFailed(run.refuse)
            self.record = types.SimpleNamespace(mode=mode, env=env, args=args, stdout=stdout, finished=False)
            run.stages.append(self.record)
            self.report = stage.Report(docker=["-e", "FROM_STAGE=1"], build=["--build-arg", "B=1"],
                                       env={**env, "EXPORTED": "1"}, web={"lists": []})

        def finish(self):
            self.record.finished = True
            return 0

    class Container:
        def __init__(self, argv, env):
            run.calls.append((argv, env))

        def wait(self):
            return run.codes["run"]

    def call(argv, env):
        run.calls.append((argv, env))
        return run.codes["build"]

    def inspect(argv, env, capture_output, text):  # `docker image inspect`: the image's label, run.label
        run.inspected.append(argv)
        return types.SimpleNamespace(stdout=run.label + "\n")

    monkeypatch.setattr(main, "Stage", Stage)
    monkeypatch.setattr(main, "subprocess", types.SimpleNamespace(call=call, run=inspect, Popen=Container))
    monkeypatch.setattr(main, "resolve_version", lambda agent, env: env.get("AGENT_VERSION", ""))

    def run(*argv, config=BASE, **env):
        run.stages, run.calls, run.inspected = [], [], []
        if config is not None:
            sb.config(config)
        for k in list(os.environ):
            monkeypatch.delenv(k)
        for k, v in sb._env(env).items():
            monkeypatch.setenv(k, v)
        code = main.main(list(argv))
        os.chdir(sb.cwd)
        return code
    run.refuse, run.codes, run.label = 0, {"build": 0, "run": 0}, ""
    yield run
    for sig, handler in handlers.items():
        signal.signal(sig, handler)


def docker(orchestrate, command):
    return [argv for argv, _ in orchestrate.calls if argv[1] == command]


# --- the command line ------------------------------------------------------------------------

@pytest.mark.parametrize("argv, opts", [
    ([], {}),
    (["--resume", "0a1b2c"], {"resume": True, "run_id": "0a1b2c"}),
    (["--run-id", "0a1b2c", "--chat"], {"run_id": "0a1b2c", "chat": True}),
    (["--web"], {"web": "describe"}),
    (["--web-action", "p", "act", "x"], {"web": "action", "action": ["p", "act", "x"]}),
    (["--project", "app", "--task", "Fix it", "--set", "A=1", "--set", "B=x=y"],
     {"project": "app", "task": "Fix it", "set": {"A": "1", "B": "x=y"}}),
])
def test_parse_reads_the_options(argv, opts):
    default = {"resume": False, "web": None, "action": None, "task": "", "chat": False, "run_id": None, "set": {}, "project": None}
    assert main.parse(argv) == {**default, **opts}


@pytest.mark.parametrize("argv, message", [
    (["--run-id", "nothex"], "Invalid RUN_ID 'nothex'"),
    (["--resume", "ABC123"], "Invalid RUN_ID 'ABC123'"),
    (["--resume", "abc12"], "Invalid RUN_ID 'abc12'"),
    (["--resume"], "Invalid RUN_ID ''"),
    (["--bogus"], "Unknown argument: --bogus"),
    (["--task"], "--task needs the task's text."),
    (["--project"], "--project needs the project's name."),
    (["--web-action", "p", "act"], "--web-action needs a plugin, an action and its argument."),
    (["--set", "CLAUDE_EFFORT"], "--set needs NAME=VALUE."),
    (["--set", "=1"], "--set needs NAME=VALUE."),
    (["--resume", "0a1b2c", "--task", "Fix it"], "--task starts a fresh run; it cannot resume one."),
    (["--chat", "--task", "Fix it"], "--chat takes its prompts as commands; it has no --task."),
])
def test_a_bad_command_line_says_why_and_how_and_starts_nothing(orchestrate, capsys, argv, message):
    assert orchestrate(*argv, SANDBOX_RUN_SH="/bin/claude-sandbox") == 1
    said, usage = capsys.readouterr().err.splitlines()
    assert message in said and usage.startswith("Usage: /bin/claude-sandbox [--project NAME]")
    assert (orchestrate.stages, orchestrate.calls) == ([], [])


def test_help_is_the_usage_and_success(orchestrate, capsys):
    assert orchestrate("--help") == 0
    assert capsys.readouterr().err.startswith("Usage: run.sh ")


# --- a run -----------------------------------------------------------------------------------

def test_a_run_builds_the_agents_image_and_runs_it_with_what_the_stage_handed_over(sb, orchestrate, capsys):
    assert orchestrate() == 0
    [(build, build_env), (run, run_env)] = orchestrate.calls
    image = build[3]
    assert image == main.image_tag("claude", ["AGENT=claude", "ENABLED_PLUGINS=demo", "B=1"])  # this variant's own
    args = ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION=1.2.3", "--build-arg", "ENABLED_PLUGINS=demo",
            "--build-arg", "B=1"]
    assert build == ["docker", "build", "-t", image, "--label", f"claude-sandbox.inputs={main.image_inputs(REPO, args)}",
                     *args, "."]
    run_id = run[5].removeprefix("RUN_ID=")
    assert len(run_id) == 6 and int(run_id, 16) >= 0
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    assert run == ["docker", "run", "-it", "--rm", "-e", f"RUN_ID={run_id}", "-e", f"RUN_DATE={today}", "-e", "RESUME=0",
                   "-e", "AGENT=claude", "-e", f"HOST_UID={os.getuid()}", "-e", "ENABLED_PLUGINS=demo",
                   "-e", "FROM_STAGE=1", "--add-host=host.docker.internal:host-gateway", "--name", f"sandbox-{run_id}",
                   image]
    assert build_env is run_env and run_env["EXPORTED"] == "1"  # the stage's environment, exports and all
    [host] = orchestrate.stages
    assert (host.mode, host.args, host.finished) == ("host", (), True)
    assert (host.env["HOST_CWD"], host.env["RUN_ID"], host.env["AGENT"], host.env["ENABLED_PLUGINS"],
            host.env["RESUME"], host.env["AGENT_DIR"]) == (str(sb.cwd), run_id, "claude", "demo", "0", str(REPO / "agents/claude"))
    assert host.env["CLAUDE_CODE_OAUTH_TOKEN"] == "t" and host.env["SANDBOX_AUTH_FILE"] == sb.env["SANDBOX_AUTH_FILE"]
    out = capsys.readouterr().out
    for line in (f"📄 Project config: {sb.tmp / 'project.json'}", "⚙️  Project settings: agentVersion agents.claude.auth",
                 "🔐 Authentication: tok", "🤖 Agent: claude", "🔌 Plugins: demo"):
        assert line in out


def test_the_image_is_the_projects_agents(sb, orchestrate):
    assert orchestrate(config={"agent": "copilot"}) == 0
    [build], [run] = docker(orchestrate, "build"), docker(orchestrate, "run")
    assert build[2] == "-t" and build[3].startswith("claude-agent:copilot-") and build[6:8] == ["--build-arg", "AGENT=copilot"]
    assert "AGENT=copilot" in run and run[-1] == build[3]
    assert orchestrate.stages[0].env["AGENT_DIR"] == str(REPO / "agents/copilot")


def test_each_variant_of_the_image_has_a_tag_of_its_own(orchestrate):
    """Regression (#146): every project built to claude-agent:<agent>, so of two sessions starting
    at once, one could run the image the other had just built (its plugins, its tools)."""
    def image(**config):
        assert orchestrate(config={**BASE, **config}) == 0
        [build], [run] = docker(orchestrate, "build"), docker(orchestrate, "run")
        assert run[-1] == build[3]
        return build[3]
    base = image()
    assert image(plugins={"demo": {"enabled": False}}) != base  # another plugin mix
    assert image() == base
    assert image(agentVersion="1.2.4") == base  # a new CLI replaces the variant's image; the old one is left to prune


def test_the_image_builds_under_the_hosts_build_lock(sb, orchestrate, monkeypatch):
    """Regression (#146): two sessions starting at once built at once, starving the host and each other."""
    held = []

    class Lock:
        def __init__(self, path, say):
            self.path = path

        def __enter__(self):
            held.append(("taken", str(self.path), len(orchestrate.calls)))

        def __exit__(self, *exc):
            held.append(("released", len(orchestrate.calls)))
    monkeypatch.setattr(main, "build_lock", Lock)
    assert orchestrate() == 0
    # Around the build alone: taken before it, let go before the container starts.
    assert held == [("taken", str(sb.home / ".local/state/claude-sandbox/build.lock"), 0), ("released", 1)]
    assert docker(orchestrate, "build") == [orchestrate.calls[0][0]]


def test_an_image_whose_label_is_its_inputs_digest_is_not_built_again(orchestrate, capsys):
    """Regression (#146): every session start ran `docker build`, though nothing it reads had changed."""
    assert orchestrate() == 0
    [build] = docker(orchestrate, "build")
    image, label = build[3], build[5].removeprefix("claude-sandbox.inputs=")
    assert orchestrate.inspected == [["docker", "image", "inspect", "--format",
                                      '{{index .Config.Labels "claude-sandbox.inputs"}}', image]]
    orchestrate.label = label
    assert orchestrate() == 0
    assert docker(orchestrate, "build") == [] and docker(orchestrate, "run")[0][-1] == image
    assert f"🧱 Image up to date: {image}" in capsys.readouterr().out
    orchestrate.label = "0" * 64  # built from something else: built again
    assert orchestrate() == 0 and len(docker(orchestrate, "build")) == 1


def test_resume_run_id_task_and_chat_reach_docker_run(orchestrate):
    orchestrate("--resume", "0a1b2c", "--chat")
    [run] = docker(orchestrate, "run")
    assert run[2:6] == ["-i", "-e", "AGENT_UI=chat", "--rm"] and "-it" not in run
    assert {"RUN_ID=0a1b2c", "RESUME=1"} <= set(run) and orchestrate.stages[0].env["RESUME"] == "1"
    orchestrate("--run-id", "0a1b2c", "--task", "Fix #7: it's \"broken\"")
    [run] = docker(orchestrate, "run")
    assert run[2:4] == ["-it", "--rm"] and {"RUN_ID=0a1b2c", "RESUME=0", "AGENT_TASK=Fix #7: it's \"broken\""} <= set(run)
    assert run[-3:-1] == ["--name", "sandbox-0a1b2c"]
    orchestrate()
    assert not any(a.startswith(("AGENT_TASK=", "AGENT_UI=")) for a in docker(orchestrate, "run")[0])


def test_your_environment_carries_no_setting_and_set_does_for_this_run_alone(orchestrate):
    """Neither CLAUDE_EFFORT from your shell nor SANDBOX_STARTED_BY: --set alone says which plugin
    started the run."""
    config = {**BASE, "agents": {"claude": {**BASE["agents"]["claude"], "effort": "high"}}}
    orchestrate(config=config, CLAUDE_EFFORT="low", SANDBOX_STARTED_BY="someone", OTHER="kept")
    env = orchestrate.stages[0].env
    assert (env["CLAUDE_EFFORT"], "SANDBOX_STARTED_BY" in env, env["OTHER"]) == ("high", False, "kept")
    orchestrate("--set", "CLAUDE_EFFORT=low", "--set", "SANDBOX_STARTED_BY=pr-review", config=config)
    env = orchestrate.stages[0].env
    assert (env["CLAUDE_EFFORT"], env["SANDBOX_STARTED_BY"]) == ("low", "pr-review")


@pytest.mark.parametrize("build, run, code", [(5, 0, 5), (0, 3, 3), (0, -signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_builds_or_the_containers_and_the_stage_is_let_go(orchestrate, build, run, code):
    orchestrate.codes.update(build=build, run=run)
    assert orchestrate() == code
    assert len(orchestrate.calls) == (1 if build else 2) and orchestrate.stages[0].finished


def test_the_stage_is_let_go_however_the_run_ends(orchestrate, monkeypatch):
    def interrupted(argv, env):
        raise KeyboardInterrupt
    monkeypatch.setattr(main.subprocess, "call", interrupted)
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
    (BASE, ["--project", "../app"], "is not a project name"),
])
def test_a_refusal_is_said_once_and_starts_nothing(orchestrate, capsys, config, argv, message):
    assert orchestrate(*argv, config=config) == 1
    err = capsys.readouterr().err
    assert err.startswith("❌ ") and message in err and err.count("\n") == 1
    assert (orchestrate.stages, orchestrate.calls) == ([], [])


def test_unmet_capabilities_and_conflicts_stop_the_run_before_its_stage(sb, orchestrate, capsys):
    (sb.tmp / "plugins/needy").mkdir()
    (sb.tmp / "plugins/needy/plugin.json").write_text(json.dumps({"defaultEnabled": True, "requires": ["git"]}))
    assert orchestrate() == 1
    assert "Plugin 'needy' requires the 'git' capability" in capsys.readouterr().err and orchestrate.stages == []


def test_a_refusing_stage_is_the_runs_exit_status_and_says_nothing_more(orchestrate, capsys):
    orchestrate.refuse = 1
    assert orchestrate() == 1
    assert capsys.readouterr().err == "" and orchestrate.calls == []


def test_a_chat_needs_the_agents_bridge(sb, orchestrate, capsys):
    plain = sb.tmp / "agents/plain"
    plain.mkdir(parents=True)
    (plain / "agent.json").write_text("{}")
    assert orchestrate("--chat", AGENT_ROOT=sb.tmp / "agents", config={"agent": "plain"}) == 1
    assert "The plain agent has no chat bridge (agents/plain/chat.mjs)" in capsys.readouterr().err
    assert (orchestrate.stages, orchestrate.calls) == ([], [])


def test_jq_is_required_on_the_host(sb, orchestrate, capsys, monkeypatch):
    monkeypatch.setattr(main.shutil, "which", lambda name: None)
    assert orchestrate() == 1
    assert "jq is required on the host" in capsys.readouterr().err and orchestrate.stages == []


# --- --project ------------------------------------------------------------------------------

@pytest.fixture
def projects(sb):
    listing = sb.home / ".config/claude-sandbox/projects"
    listing.mkdir(parents=True)

    def project(repo, **config):
        (listing / "app.json").write_text(json.dumps({**BASE, **config, **({"repo": repo} if repo is not None else {})}))
        return listing / "app.json"
    return project


def test_a_project_names_its_file_and_its_repo_is_worked_on(sb, orchestrate, projects, capsys):
    repo = sb.tmp / "repo"
    repo.mkdir()
    path = projects(str(repo))
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 0
    env = orchestrate.stages[0].env
    assert (env["PROJECT_CONFIG_FILE"], env["HOST_CWD"], "REPO_URL" in env) == (str(path), str(repo), False)
    assert json.loads(env["PROJECT_CONFIG_JSON"])["repo"] == str(repo)
    assert f"📄 Project config: {path}" in capsys.readouterr().out


@pytest.mark.parametrize("repo, url", [("https://github.com/acme/private-widgets.git", True), (None, False), ("  ", False)])
def test_a_projects_git_url_is_cloned_in_the_container_alone(orchestrate, projects, repo, url):
    """No repo here: HOST_CWD is empty, and a URL is REPO_URL, for git-workspace to clone."""
    projects(repo)
    assert orchestrate("--project", "app", config=None, PROJECT_CONFIG_FILE=None) == 0
    env = orchestrate.stages[0].env
    assert (env["HOST_CWD"], env.get("REPO_URL")) == ("", repo if url else None)


# --- --web, --web-action --------------------------------------------------------------------

def test_web_describes_the_project_on_stdout_alone_and_builds_nothing(orchestrate, capsys):
    config = {**BASE, "agents": {"claude": {"auth": "nobody"}}}  # cannot start yet: still described
    assert orchestrate("--web", config=config) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"lists": [], "agent": "claude", "plugins": ["demo"]}
    assert "📄 Project config" in err and "⚙️  Project settings" in err
    [web] = orchestrate.stages
    assert (web.mode, web.stdout, web.finished, orchestrate.calls) == ("web", main.sys.stderr, True, [])


def test_web_is_not_validated(sb, orchestrate, capsys):
    (sb.tmp / "plugins/needy").mkdir()
    (sb.tmp / "plugins/needy/plugin.json").write_text(json.dumps({"defaultEnabled": True, "requires": ["git"]}))
    assert orchestrate("--web") == 0
    assert json.loads(capsys.readouterr().out)["plugins"] == ["demo", "needy"]


def test_a_web_action_runs_in_its_stage_and_answers_an_empty_object(orchestrate, capsys):
    assert orchestrate("--web-action", "demo", "close-pr", "3") == 0
    assert capsys.readouterr().out == "{}\n"
    [action] = orchestrate.stages
    assert (action.mode, action.args, action.stdout, action.finished) == ("web-action", ("demo", "close-pr", "3"), main.sys.stderr, True)
    assert orchestrate.calls == []


def test_every_docker_call_of_the_run_and_its_stages_is_the_brokers_client_first(orchestrate):
    """#154: the run's docker commands, and the stage's (the plugins' host.sh), find the client of
    src/contract/host/bin first on their PATH, which goes through the broker where there is one."""
    assert orchestrate() == 0
    for env in [env for _, env in orchestrate.calls] + [orchestrate.stages[0].env]:
        assert shutil.which("docker", path=env["PATH"]) == str(REPO / "src/contract/host/bin/docker")


def test_with_docker_client_puts_it_first_once():
    from orchestrator import DOCKER_CLIENT, with_docker_client
    assert with_docker_client(f"/usr/bin:{DOCKER_CLIENT}:/bin") == f"{DOCKER_CLIENT}:/usr/bin:/bin"
    assert with_docker_client("") == str(DOCKER_CLIENT)
