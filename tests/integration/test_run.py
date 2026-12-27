"""A run end to end, as the session daemon starts one (runs.command(): run.sh's arguments, its
pipeline; run.sh itself refuses a run without a terminal, see test_cli.py), with `docker` replaced by a stand-in that records its command lines
(tests/stubs/fake_docker.py, as LocalDocker calls it: the argv the broker builds too)."""
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

import pytest
from support import routes
from support import plans
from support.harness import REPO, FakeDocker, host_environment
from support.plugins import job, view_env, view_of

from acceptance.services import ADDRESSES, agents_creates

from interfaces.driver.host import runs

# A plugin is off until a project switches it on: these are the ones that need neither the network,
# a GitHub App nor a Docker socket.
# The agent runs on a token: an authentication of the fixture's auth.json the project only names.
BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}, "plugins": {
    name: {"enabled": True} for name in ("dev-server", "agent-status")}}  # project-setup and the proxy: off with nothing set


@pytest.fixture
def run_sh(sb, short_tmp):
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    settings = sb.tmp / "settings"  # the settings directory (SET-31), beside HOME: auth.json, and where sb.config writes
    settings.mkdir()
    auth = settings / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"},
                                "max": {"type": "claude-token", "token": "oauth-tok"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)
    command = runs.command()

    def run(*args, config=BASE, timeout=60, **env):
        if config is not None:
            sb.config(config)
        done = subprocess.run([*command, *args], cwd=sb.cwd, env=sb._env(env),
                              capture_output=True, text=True, timeout=timeout, check=False)
        done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
        return done

    def own(plugins_dir=None, agents_dir=None):
        """Runs of a checkout of the test's own, these its plugins or agents: the sandbox runs plugin
        and agent code only from the checkout it runs from (SEC-28)."""
        nonlocal command
        command = sb.own_checkout(plugins_dir, agents_dir).command
    run.own = own
    return run


def calls(done, command):
    """Its docker calls of `command`; "run": the body of the sandbox's create, through Docker's API
    (its start follows it), not those of the run's own containers (SBX-32)."""
    if command == "run":
        return [c[2] for c in agents_creates(done.calls)]
    return [c for c in done.calls if c[0] == command]


def makes(calls):
    """Those of the calls that make, start or build something: the sandbox service looks at what there is on its own."""
    return [c for c in calls if c[0] in ("create", "start", "build")]


def env_of(create):
    return dict(e.split("=", 1) for e in create["Env"])


def test_the_host_pipeline_builds_and_runs_the_image(sb, run_sh):
    sb.dotenv("API_SECRET=hunter2\nAGENT_EFFORT=low\n")  # the repo's own: not read
    done = run_sh(config={**BASE, "effort": "high", "model": "claude-fable-5-2", "agents": {"claude": {"homeMount": False, "auth": "max"}}},
                  AGENT_EFFORT="low", CLAUDE_EFFORT="low", CLAUDE_MODEL="haiku")  # your shell's: not read
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    plugins = "dev-server agent-status"  # project-setup and the proxy: nothing of theirs set, so off
    image = build[3]
    # The agent's and the project's (its file's name), and their hash (INST-33).
    assert image == "claude-agent:claude-project-" + hashlib.sha256(b"claude:project:project").hexdigest()[:12]
    assert build[4] == "--label" and re.fullmatch(r"claude-sandbox\.inputs=[0-9a-f]{64}", build[5])
    assert build[:4] + build[6:] == ["build", "--pull", "--tag", image, "--label", "claude-sandbox.agent=claude",
                                     "--label", "claude-sandbox.kind=project", "--label", "claude-sandbox.name=project",
                                     "--label", f"claude-sandbox.file={sb.tmp / 'project.json'}",
                                     "--label", "claude-sandbox.arg.agent_version=1.2.3",
                                     "--label", f"claude-sandbox.owner={os.getuid()}", "--build-arg", "AGENT=claude",
                                     "--build-arg", "AGENT_VERSION=1.2.3", "--build-arg", f"ENABLED_PLUGINS={plugins}", "-"]
    built = ["images", "--all", "--quiet", "--no-trunc", "--filter", "label=claude-sandbox.inputs"]  # for old images
    assert calls(done, "images") == [["images", "--all", "--quiet", "--no-trunc", image], built, built]
    env = env_of(run)
    assert re.fullmatch(r"[0-9a-f]{6}", env["RUN_ID"]) and env["ENABLED_PLUGINS"] == plugins
    assert run["Image"] == image and "Cmd" not in run
    assert [c for c in calls(done, "start") if c[-1] == plans.agents_id(done.calls)] == [["start", plans.agents_id(done.calls)]]  # detached: what it prints is its log's (SBX-10, RTM-17)
    # Networks of its own, not Docker's shared bridge: the one it is made on has the services it may call (NET-02), its way out is connected after (NET-04). It publishes nothing.
    assert re.fullmatch(rf"cs-{os.getuid()}-\S+-agent", run["HostConfig"]["NetworkMode"])
    assert not {"PortBindings", "ExposedPorts"} & {*run, *run["HostConfig"]}  # RTM-19: not a word of a port
    # Claude's token stays with the host's credential proxy: the container gets its address and a placeholder.
    assert (env["CLAUDE_CODE_OAUTH_TOKEN"], env["ANTHROPIC_BASE_URL"]) == ("proxied-on-the-host", "http://127.0.0.1:47920")
    assert (env["CLAUDE_EFFORT"], env["CLAUDE_MODEL"]) == ("high", "claude-fable-5-2")  # the role's for the group (SET-57, SET-77)
    assert "oauth-tok" not in json.dumps(done.calls)
    # The repo's own secret is neither a sandbox setting nor forwarded anywhere.
    assert "hunter2" not in json.dumps(done.calls)


def test_resume_reuses_the_run_id(sb, run_sh):
    assert run_sh("--run-id", "0a1b2c").returncode == 0  # created first: it keeps its branch, so it may be resumed (SET-81)
    done = run_sh("--resume", "0a1b2c")
    run = calls(done, "run")[-1]  # the resumed run's (the calls of both runs are kept)
    assert (env_of(run)["RUN_ID"], env_of(run)["RESUME"]) == ("0a1b2c", "1")


def test_host_proxy_runs_exactly_as_long_as_the_container(sb, run_sh, short_tmp):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = json.loads(json.dumps(BASE))
    config["plugins"]["upstream-proxy"] = {"routes": [{"name": "api", "port": port,
                                                       "upstream": "http://192.0.2.1:9"}]}
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    targets = [b.split(":")[1] for b in run["HostConfig"]["Binds"]]
    assert {"/run/credential-proxy/upstream-proxy", "/run/credential-proxy/claude"} <= set(targets)
    sources = [b.split(":")[0] for b in run["HostConfig"]["Binds"] if b.split(":")[1].startswith("/run/credential-proxy/")]
    assert len(sources) == 2  # upstream-proxy's route set, and the claude agent's (CPX-01)
    assert not any(os.path.exists(s) for s in sources), "a route set outlived its run"


def viewed(sb, config=BASE, **env):
    """The project's view as the polling service composes it from the driver interface's jobs
    (support.plugins.view_of): what `run.sh --web` printed before it was removed."""
    if config is not None:
        sb.config(config)
    return view_of(view_env(sb, env))


def test_run_sh_describes_no_project_any_more(sb, run_sh):
    """#255: a project's view is the polling service's alone; run.sh starts runs."""
    for args in (["--web"], ["--web-action", "dev-server", "close", "1"]):
        done = run_sh(*args)
        assert done.returncode == 1 and f"Unknown argument: {args[0]}" in done.stderr and makes(done.calls) == []


def test_the_view_describes_the_project_and_starts_nothing(sb, run_sh):
    said = viewed(sb)
    assert said["agent"] == "claude" and "dev-server" in said["plugins"] and said["described"]
    # No demo running: dev-server's source of them (every 2 s) has none.
    assert said["live"] == [] and {"plugin": "dev-server", "name": "demos", "seconds": 2, "timeout": 30} in said["catalog"]["sources"]
    # Where a run's mirror would be, the core's: a run of this project has none (no plugin asks for it).
    assert said["lists"] == [] and said["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    assert makes(FakeDocker(sb.tmp / "fake-docker").calls()) == []


def test_one_image_build_at_a_time(sb, run_sh, tmp_path):
    """Regression (#146): two sessions starting at once built at once, starving the host and each other."""
    go = tmp_path / "go"
    sb.docker(on_build=f'while [ ! -e "{go}" ]; do sleep 0.05; done\n')
    sb.config(BASE)
    docker, outs, procs = FakeDocker(sb.tmp / "fake-docker"), [tmp_path / "one", tmp_path / "two"], []

    def until(test):
        for _ in range(600):
            if test():
                return
            time.sleep(0.1)
        raise AssertionError([out.read_text() for out in outs])
    try:
        for out in outs:
            with open(out, "w") as f:
                procs.append(subprocess.Popen(runs.command(), cwd=sb.cwd, env=sb._env({}), stdout=f, stderr=subprocess.STDOUT))
            until(lambda out=out: "Building the image" in outs[0].read_text() and (out is outs[0] or "Waiting for another session's image build" in out.read_text()))
        assert len(docker.calls("build")) == 1
        go.write_text("")  # the first build is done
        assert [p.wait(timeout=60) for p in procs] == [0, 0], [out.read_text() for out in outs]
        assert len(docker.calls("build")) == 1 and "Image up to date" in outs[1].read_text()  # the same image: there by then
    finally:
        go.write_text("")
        for p in procs:
            if p.poll() is None:
                p.kill()


def test_an_image_nothing_changed_for_is_not_built_again(sb, run_sh):
    """Regression (#146): every session start ran `docker build`, whose context transfer and cache
    checks alone take minutes on a slow disk, though nothing it reads had changed."""
    # The fake keeps what it built, labels and all, as Docker does.
    first = run_sh()
    assert first.returncode == 0, first.stderr
    [build] = calls(first, "build")
    again = run_sh()
    assert again.returncode == 0 and calls(again, "build") == [build]  # no second build
    assert f"🧱 Image up to date: {build[3]}" in again.stdout
    assert calls(again, "run")[-1]["Image"] == build[3]
    newer = run_sh(config={**BASE, "agentVersion": "1.2.4"})  # a new CLI release: built again
    assert len(calls(newer, "build")) == 2


def test_the_container_exit_status_is_the_runs(sb, run_sh):
    sb.docker(on_start="exit 3\n")
    assert run_sh().returncode == 3
    sb.docker(on_build="exit 5\n")
    assert run_sh().returncode == 5


def test_a_hangup_cleans_up_though_the_container_goes_on(sb, run_sh, short_tmp):
    """A session that is stopped is hung up on, its process group and all: the stage's exit hooks run (the credential
    proxies stop) though the container takes no notice of the signal, and it is removed with the run."""
    started = sb.tmp / "started"
    sb.docker(on_start=f'trap "" HUP; echo $$ >"{started}"; sleep 30\n')
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = json.loads(json.dumps(BASE))  # upstream-proxy: a proxy on this machine, stopped by an exit hook
    config["plugins"]["upstream-proxy"] = {"routes": [{"name": "api", "port": port, "upstream": "http://192.0.2.1:9"}]}
    sb.config(config)
    env = sb._env({"TMPDIR": str(short_tmp)})
    out, err = open(sb.tmp / "out", "w"), open(sb.tmp / "err", "w")
    proc = subprocess.Popen([*runs.command(), "--run-id", "0a1b2c", "--chat"], cwd=sb.cwd, env=env,
                            stdin=subprocess.PIPE, stdout=out, stderr=err, start_new_session=True)
    try:
        for _ in range(300):
            if started.exists() and started.read_text().strip():
                break
            time.sleep(0.1)
        else:
            raise AssertionError((sb.tmp / "err").read_text())
        assert {name for _, name in routes.served(sb.home)} == {"claude", "upstream-proxy"}  # the run's route sets (CPX-01)
        os.killpg(proc.pid, signal.SIGHUP)
        assert proc.wait(timeout=30) == 128 + signal.SIGHUP, (sb.tmp / "err").read_text()
        assert routes.served(sb.home) == {}  # the stage's exit hooks stopped them
        did = FakeDocker(sb.tmp / "fake-docker").calls()
        assert ["rm", "--force", plans.agents_id(did)] in did
    finally:
        if started.exists() and started.read_text().strip():
            try:
                os.kill(int(started.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        out.close()
        err.close()


def test_project_names_its_file_and_the_repo_it_works_on(sb, run_sh):
    """`--project NAME`: projects/NAME.json of the settings directory (SET-31, CFG-01) is its config,
    and its repo (a git URL, its `repo`: CFG-04), not the directory run.sh was started in, is the one the
    agent works on."""
    listing = sb.tmp / "settings/projects"
    listing.mkdir(parents=True)
    # vs-code names its mirror after the repo; git-workspace, switched on, clones it (GW-01).
    plugins = {**BASE["plugins"], "vs-code": {"enabled": True}, "git-workspace": {"enabled": True}}
    sb.config({**BASE, "repo": "https://github.com/acme/repo.git", "plugins": plugins}).rename(listing / "app.json")  # its role's where they go
    done = run_sh("--project", "app", config=None)
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    assert any("/repo-" in a and a.endswith(":/workspace:rw") for a in run["HostConfig"]["Binds"]) and f"📄 Project config: {listing / 'app.json'}" in done.stdout


def test_token_auth_mints_a_token_and_mounts_it_for_the_run(sb, run_sh):
    """The tokens list, end to end: the entry resolved and filled, only its kind built in, its token
    minted on the host after every host stage and mounted read-only."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in (REPO / "plugins").iterdir():
        (root / p.name).symlink_to(p)
    (root / "token-auth").unlink()
    shutil.copytree(REPO / "plugins/token-auth", root / "token-auth")
    (root / "token-auth/gcp-service-account/mint.py").write_text('#!/bin/sh\necho "ya29.for-$GCP_SERVICE_ACCOUNT"\n')
    auth = json.loads((sb.tmp / "settings/auth.json").read_text())
    (sb.tmp / "settings/auth.json").write_text(json.dumps({**auth, "data": {"type": "gcp-service-account",
                                                                   "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    config = json.loads(json.dumps(BASE))
    config["plugins"]["token-auth"] = {"tokens": [{"kind": "gcp-service-account", "auth": "data"}]}
    run_sh.own(plugins_dir=root)
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    assert "TOKEN_AUTH_KINDS=gcp-service-account" in build
    env = env_of(run)
    assert (env["GCP_SERVICE_ACCOUNT"], env["GCP_PROJECT"]) == ("sa@p.iam.gserviceaccount.com", "p")
    assert any(re.fullmatch(r"\S+/credentials:/run/credentials:ro", a) for a in run["HostConfig"]["Binds"])
    assert "🔑 Credentials: gcp-token" in done.stdout and "🔐 Authentication: data" in done.stdout



def test_an_orchestrator_is_a_project_groups_run_whose_requests_the_users_service_takes(sb, run_sh, short_tmp):
    """run.sh --group, the role orchestrating the group (ORC-222) with the orchestrator plugin switched on: the user's
    delegation service and orchestrator driver (each started as its systemd unit starts it, in HOME's
    directory: ORC-59) take the requests of its container, which has the service's address and a token, and nothing of it mounted (SBX-36, SVC-13)."""
    from acceptance.delegation_service import Delegating
    host_environment(sb.home, os.environ)  # install.sh's, which the service reads at its start (INST-90)
    root = sb.home / ".local/state/claude-sandbox/delegation"
    both = Delegating(sb.home, {**os.environ, "HOME": str(sb.home), "XDG_STATE_HOME": str(sb.tmp / "state")})
    try:
        done = run_sh("--group", "test", config={**BASE, "orchestrates": True,
                                                 "plugins": {**BASE["plugins"], "orchestrator": {"enabled": True, "maxSessions": 2}}},
                      SOMETHING_OF_YOURS="kept")
        assert done.returncode == 0, done.stderr
        [run] = calls(done, "run")
        env = env_of(run)
        assert env["ENABLED_PLUGINS"] == "orchestrator"  # the project's plugins are not a group's run's
        assert [entry.partition("=")[0] for entry in env[ADDRESSES].split(",")] == ["credproxy", "delegation"]
        assert [b for b in run["HostConfig"]["Binds"] if b.endswith(":/run/claude-sandbox:ro")] and not [b for b in run["HostConfig"]["Binds"] if str(root) in b]
        assert "🗂️  Project group: test" in done.stdout and "🎼 orchestrator: up to 2 sessions at once in the project group test" in done.stdout
        assert list((root / "runs").iterdir()) == []  # closed with the run
        assert list(short_tmp.glob("claude-sandbox-starter-*")) == []  # and its starter's environment gone
    finally:
        both.stop()


def test_without_the_delegation_service_an_orchestrator_does_not_start_and_says_why(sb, run_sh):
    """ORC-63, SVC-08: where to look is named."""
    done = run_sh("--group", "test", config={**BASE, "orchestrates": True, "plugins": {"orchestrator": {"enabled": True}}})
    assert done.returncode == 1 and "the delegation service does not answer" in done.stderr
    assert "sudo journalctl -t claude-sandbox-delegation" in done.stderr and "systemctl status claude-sandbox-stack.service" in done.stderr
    assert calls(done, "run") == []


def python_plugins(sb, **files):
    """The repo's plugins, and plugins of the test's own: {name: {file: text}}."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in (REPO / "plugins").iterdir():
        (root / p.name).symlink_to(p)
    for name, texts in files.items():
        (root / name).mkdir()
        for file, text in {"plugin.json": json.dumps({"title": name}), **texts}.items():
            (root / name / file).write_text(text)
    return root


PY_PLUGIN = '''
def register(api):
    api.on_start(start)
    api.after_host_stages(lambda run: run.pass_value("SETTLED", run.config(".greeting", "none")))
    api.on_exit(lambda run: open(run.env["LOG"], "a").write("py-exit\\n"))
    api.credential("py-token", 60, lambda run: "minted-on-the-host")

def start(run):
    open(run.env["LOG"], "a").write("py-start\\n")
    run.pass_value("FROM_PY", "a b")
    run.pass_build_arg("PY_ARG", "1")
'''


def test_a_plugin_py_runs_in_the_host_stage(sb, run_sh):
    """The host stage end to end: a plugin.py's hooks, what they hand the sandbox in its create, its
    credential mounted, its exit hook once the container is gone."""
    log = sb.tmp / "log"
    sb.docker(on_start=f'echo container >>"{log}"\n')
    root = python_plugins(sb, **{"py-demo": {"plugin.py": PY_PLUGIN}})
    config = json.loads(json.dumps(BASE))
    config["plugins"]["py-demo"] = {"enabled": True, "greeting": "hi"}
    run_sh.own(plugins_dir=root)
    done = run_sh(config=config, LOG=log)
    assert done.returncode == 0, done.stderr
    assert log.read_text().splitlines() == ["py-start", "container", "py-exit"]
    [build], [create] = calls(done, "build"), calls(done, "run")
    assert "PY_ARG=1" in build and "ENABLED_PLUGINS=dev-server agent-status py-demo" in build
    env = env_of(create)
    assert (env["FROM_PY"], env["SETTLED"]) == ("a b", "hi")
    [credentials] = [b for b in create["HostConfig"]["Binds"] if b.endswith(":/run/credentials:ro")]
    assert "🔑 Credentials: py-token" in done.stdout
    assert not os.path.exists(credentials.split(":")[0])  # gone with the run


@pytest.mark.parametrize("source, message", [
    ("def register(api):\n    raise RuntimeError('no App key')\n", "❌ py-demo: register(api) failed: no App key"),
    ("def register(api):\n    api.on_start(lambda run: run.die('bad routes'))\n", "❌ py-demo: bad routes"),
    ("def register(api):\n    api.on_start(lambda run: [][1])\n", "❌ py-demo: list index out of range"),
])
def test_a_plugin_py_failing_stops_the_run_naming_it(sb, run_sh, source, message):
    root = python_plugins(sb, **{"py-demo": {"plugin.py": source}})
    config = json.loads(json.dumps(BASE))
    config["plugins"]["py-demo"] = {"enabled": True}
    run_sh.own(plugins_dir=root)
    done = run_sh(config=config)
    assert done.returncode == 1 and message in done.stderr, done.stderr
    assert not calls(done, "build") and not calls(done, "run")


@pytest.mark.parametrize("bash", ["host.sh", "web.sh"])
@pytest.mark.parametrize("plugin_py", [True, False])
def test_a_plugin_with_a_host_sh_or_a_web_sh_is_refused_and_never_run(sb, run_sh, bash, plugin_py):
    """PLG-39: the run stops before anything of it is done, naming the file; the file never runs."""
    ran = sb.tmp / "ran"
    files = {bash: f'touch "{ran}"\n', **({"plugin.py": "def register(api): pass\n"} if plugin_py else {})}
    root = python_plugins(sb, **{"old": files})
    config = json.loads(json.dumps(BASE))
    config["plugins"]["old"] = {"enabled": True}
    run_sh.own(plugins_dir=root)
    done = run_sh(config=config)
    assert done.returncode == 1 and not ran.exists()
    assert (f"❌ old: Plugin 'old' has a {bash} (plugins/old/{bash}), which the sandbox does not run: "
            "a plugin's host side is its plugin.py.") in done.stderr
    assert not calls(done, "build") and not calls(done, "run")


def test_a_hangup_runs_a_plugin_pys_exit_hooks(sb, short_tmp):
    """The web UI stops a session with a SIGHUP to its process group: a plugin.py's exit hooks run
    as the agent's do."""
    started, log = sb.tmp / "started", sb.tmp / "log"
    sb.docker(on_start=f'trap "" HUP; echo $$ >"{started}"; sleep 30\n')
    root = python_plugins(sb, **{"py-demo": {"plugin.py": PY_PLUGIN}})
    config = json.loads(json.dumps(BASE))
    config["plugins"]["py-demo"] = {"enabled": True}
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp / "settings")  # auth.json, and where sb.config writes (SET-31)
    sb.config(config)
    auth = sb.tmp / "settings/auth.json"
    auth.parent.mkdir(exist_ok=True)
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    env = sb._env({"TMPDIR": str(short_tmp), "LOG": str(log)})
    out, err = open(sb.tmp / "out", "w"), open(sb.tmp / "err", "w")
    proc = subprocess.Popen([*sb.own_checkout(plugins_dir=root).command, "--run-id", "0a1b2c", "--chat"], cwd=sb.cwd, env=env,
                            stdin=subprocess.PIPE, stdout=out, stderr=err, start_new_session=True)
    try:
        for _ in range(300):
            if started.exists() and started.read_text().strip():
                break
            time.sleep(0.1)
        else:
            raise AssertionError((sb.tmp / "err").read_text())
        os.killpg(proc.pid, signal.SIGHUP)
        assert proc.wait(timeout=30) == 128 + signal.SIGHUP, (sb.tmp / "err").read_text()
        assert log.read_text().splitlines() == ["py-start", "py-exit"]
    finally:
        if started.exists() and started.read_text().strip():
            try:
                os.kill(int(started.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        out.close()
        err.close()


HUNG = """
import os, subprocess, time
def start(run):
    open(run.env["LOG"], "a").write("started\\n")
    BLOCK
def tidy(run):
    open(run.env["LOG"], "a").write(f"exit {time.time()}\\n")
    time.sleep(1)
    open(run.env["LOG"], "a").write(f"exited {time.time()}\\n")
def register(api):
    api.on_start(start)
    api.on_exit(tidy)
"""
BLOCKS = {"in a hook": "time.sleep(600)", "in what a hook started": "subprocess.run(['sleep', '600'])",
          "waiting for the container": "pass"}


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=["HUP", "INT", "TERM"])
@pytest.mark.parametrize("block", BLOCKS)
def test_a_signal_runs_the_exit_hooks_within_5_s_whatever_the_stage_does_and_the_run_ends_5_s_after(sb, short_tmp, sig, block):
    """PLG-41, PLG-42 (#339: a signal never waits for an unfinished step): the run's process, told
    to go in a plugin.py's hook, in what that hook started, or while it waits for the container,
    starts its exit hooks at once, and ends once the last has returned, the second signal that came
    meanwhile with it; the starter's environment it kept in a file is gone then too."""
    log, started = sb.tmp / "log", sb.tmp / "started"
    sb.docker(on_start=f'trap "" HUP INT TERM; echo $$ >"{started}"; sleep 30\n')
    root = python_plugins(sb, **{"hung": {"plugin.py": HUNG.replace("BLOCK", BLOCKS[block])}})
    config = json.loads(json.dumps(BASE))
    config["plugins"]["hung"] = {"enabled": True}
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp / "settings")  # auth.json, and where sb.config writes (SET-31)
    sb.config(config)
    auth = sb.tmp / "settings/auth.json"
    auth.parent.mkdir(exist_ok=True)
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    env = sb._env({"TMPDIR": str(short_tmp), "LOG": str(log)})
    out, err = open(sb.tmp / "out", "w"), open(sb.tmp / "err", "w")
    proc = subprocess.Popen([*sb.own_checkout(plugins_dir=root).command, "--run-id", "0a1b2c", "--chat"], cwd=sb.cwd, env=env,
                            stdin=subprocess.PIPE, stdout=out, stderr=err, start_new_session=True)
    try:
        ready = (lambda: started.exists() and started.read_text().strip()) if block == "waiting for the container" \
            else (lambda: log.exists() and "started" in log.read_text())
        for _ in range(300):
            if ready():
                break
            time.sleep(0.1)
        else:
            raise AssertionError((sb.tmp / "err").read_text())
        time.sleep(0.5)  # into the block
        sent = time.time()
        os.kill(proc.pid, sig)  # the run's process alone: what it started is not told
        for _ in range(100):  # and again while its exit hook runs (a stop after a hang-up): it waits for them
            if "exit " in log.read_text():
                os.kill(proc.pid, sig)
                break
            time.sleep(0.05)
        code = proc.wait(timeout=30)
        gone = time.time()
        said = dict(line.split() for line in log.read_text().splitlines()[1:])
        assert float(said["exit"]) - sent < 5, (block, float(said["exit"]) - sent)  # PLG-41
        assert gone - float(said["exited"]) < 5  # PLG-42
        assert code == (130 if sig == signal.SIGINT else 128 + sig), (sb.tmp / "err").read_text()
        # The run's starter's environment is gone with it, a signal or not (it is in TMPDIR).
        assert not glob.glob(f"{short_tmp}/claude-sandbox-starter-*"), "the starter's environment was left behind"
    finally:
        if started.exists() and started.read_text().strip():
            try:
                os.kill(int(started.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        subprocess.run(["pkill", "-KILL", "-f", "sleep 600"], check=False)  # what the hook started, left to itself
        out.close()
        err.close()


AGENT_PY = """
def register(api):
    api.on_home(lambda run: open(run.env["LOG"], "a").write(f"home {run.agent_auth_provided()}\\n"))
    api.on_start(start)
    api.after_host_stages(lambda run: open(run.env["LOG"], "a").write("after\\n"))
    api.on_exit(lambda run: open(run.env["LOG"], "a").write("exit\\n"))
def start(run):
    open(run.env["LOG"], "a").write("start\\n")
    run.pass_value("FROM_AGENT", "a b")
"""


def test_an_agent_py_runs_in_the_host_stage_around_the_plugins(sb, run_sh):
    """AGT-74..AGT-77 end to end: an agent's agent.py, its home hooks before every plugin's host stage,
    its host hooks after, what they hand the sandbox in its create, its exit hook once the container
    is gone."""
    log = sb.tmp / "log"
    sb.docker(on_start=f'echo container >>"{log}"\n')
    agents = sb.tmp / "agents"
    shutil.copytree(REPO / "agents/claude", agents / "mine", ignore=shutil.ignore_patterns("tests", "agent.py"))
    (agents / "mine/agent.py").write_text(AGENT_PY)
    for shipped in (REPO / "agents").iterdir():
        (agents / shipped.name).symlink_to(shipped)
    root = python_plugins(sb, **{"py-demo": {"plugin.py": PY_PLUGIN}})
    run_sh.own(plugins_dir=root, agents_dir=agents)
    config = json.loads(json.dumps(BASE))
    config["agent"] = "mine"
    config["agents"] = {"mine": {"homeMount": False}}
    config["plugins"]["py-demo"] = {"enabled": True, "greeting": "hi"}
    done = run_sh(config=config, LOG=log)
    assert done.returncode == 0, done.stderr
    assert log.read_text().splitlines() == ["home False", "py-start", "start", "after", "container", "exit", "py-exit"]
    [create] = calls(done, "run")
    assert env_of(create)["FROM_AGENT"] == "a b"


AFTER = """
def listed(view):
    return {"lists": [{"title": "After", "items": [{"title": "a", "url": "ua"}]}]}
def register(api):
    api.source("listed", 60, listed)
"""


@pytest.fixture
def mixed(sb, run_sh):
    """Plugins in priority order: lister (a source and an action), tier (ties by branch, lists a
    section every 120 s), mapper (a map, a command), broken (register raises), after (lists after
    every filter's plugin)."""
    root = sb.tmp / "plugins"
    files = {
        "lister": (10, "plugin.py", """
import json
def pulls(view):
    close = {"action": "close", "arg": "7", "ask": "Close #7?"}
    return {"run_items": [{"title": "pr", "url": "u7", "branch": "claude-code/20261112-09fc4c", "on_delete": close}],
            "live": [{"title": "demo", "url": "ud", "run_id": "09fc4c"}], "notes": [view.config(".greeting", "hi")]}
def close(view, arg):
    if arg != "7":
        raise RuntimeError(f"no pull request {arg}")
    open(view.env["LOG"], "a").write(f"closed {arg}\\n")
def register(api):
    api.source("pulls", 60, pulls)
    api.action("close", close)
"""),
        "tier": (20, "plugin.py", """
def register(api):
    api.source("listed", 120, lambda view: {"lists": [{"title": "Tier", "items": [
        {"title": "b", "url": "ub", "branch": "x/20261112-0a1b2c"}]}]})
"""),
        "mapper": (30, "plugin.py", """
def register(api):
    api.map('. + {mapped: true}')
    api.command("changes", ["host/changes.py", "{arg}"])
"""),
        "broken": (40, "plugin.py", "def register(api):\n    raise RuntimeError('no App key')\n"),
        "after": (50, "plugin.py", AFTER),
    }
    for name, (priority, file, text) in files.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"priority": priority}))
        (root / name / file).write_text(text)
    config = {**BASE, "plugins": {name: {"enabled": True} for name in files} | {"lister": {"enabled": True, "greeting": "hello"}}}
    run_sh.own(plugins_dir=root)  # runs and the view's jobs: the plugins of the checkout they run from (SEC-28)
    return {"LOG": str(sb.tmp / "log"), "config": config}


def test_the_view_composes_the_plugins_with_their_maps(sb, run_sh, mixed):
    """PLG-23, PLG-30..PLG-32, PLG-17, PLG-67: each plugin's part in priority order; a map applies
    to the plugins before its own alone, and no item is handed to a run (no tie); a register that raises is a note, the others' parts
    shown."""
    said = viewed(sb, **mixed)
    assert said["plugins"] == ["lister", "tier", "mapper", "broken", "after"]
    # lister's pull request: mapped by mapper's filter, handed to no run.
    assert said["run_items"] == [{"title": "pr", "url": "u7", "branch": "claude-code/20261112-09fc4c",
                                  "mapped": True, "on_delete": {"action": "close", "arg": "7", "ask": "Close #7?",
                                                                "plugin": "lister"}}]
    # tier's own section: mapped (mapper comes after it); after's: not.
    assert said["lists"] == [{"title": "Tier", "items": [{"title": "b", "url": "ub", "branch": "x/20261112-0a1b2c", "mapped": True}]},
                             {"title": "After", "items": [{"title": "a", "url": "ua"}]}]
    assert said["live"] == [{"title": "demo", "url": "ud", "run_id": "09fc4c"}]
    assert said["notes"] == ["hello", "Plugin 'broken': register(api) failed: no App key"]
    assert said["commands"] == {"mapper": {"changes": [f"{sb.tmp}/test-checkout/plugins/mapper/host/changes.py", "{arg}"]}}
    assert said["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    seconds = {(s["plugin"], s["name"]): s["seconds"] for s in said["catalog"]["sources"]}
    assert seconds == {("lister", "pulls"): 60, ("tier", "listed"): 120, ("after", "listed"): 60}
    assert makes(FakeDocker(sb.tmp / "fake-docker").calls()) == []


def test_an_action_runs_a_plugin_pys_action_and_says_what_failed(sb, run_sh, mixed):
    """PLG-27, PLG-28: the item's argument, as data; what the action raises is its message."""
    config = mixed.pop("config")
    sb.config(config)
    env = view_env(sb, mixed)
    assert job(env, "action", "project", "lister", "close", "7") == {"ok": {}}
    assert (sb.tmp / "log").read_text() == "closed 7\n"
    assert job(env, "action", "project", "lister", "close", "8") == {"error": "no pull request 8"}
    assert job(env, "action", "project", "lister", "merge", "7") == {"error": "Plugin 'lister' registered no action 'merge'."}
    assert job(env, "action", "project", "tier", "close", "7") == {"error": "Plugin 'tier' registered no action 'close'."}


def test_the_view_says_a_failing_source_and_shows_the_others(sb, run_sh, mixed):
    (sb.tmp / "plugins/after/plugin.py").write_text(AFTER.replace('return {"lists"', 'raise RuntimeError("no token")\n    return {"lists"'))
    said = viewed(sb, **mixed)
    # POLL-12 (#271 review): why, as it raised it, not on stderr alone (which the web server drops).
    assert said["notes"][-1] == "Plugin 'after': source 'listed': no token"
    assert [s["title"] for s in said["lists"]] == ["Tier"] and len(said["run_items"]) == 1


def test_the_view_holds_a_source_to_its_timeout(sb, run_sh, mixed):
    """PLG-25 (#271 review): a plugin.py's source is killed at its deadline, whatever else of the
    project's runs."""
    finished = sb.tmp / "finished"
    (sb.tmp / "plugins/lister/plugin.py").write_text(f"""
import time
def slow(view):
    time.sleep(2)
    open("{finished}", "w").write("ran on")
def register(api):
    api.source("slow", 60, slow, timeout=1)
""")
    # after's source is slow too, but within its timeout (30 s): its part still comes.
    (sb.tmp / "plugins/after/plugin.py").write_text("import time\n" + AFTER.replace('    return {"lists"', '    time.sleep(3)\n    return {"lists"'))
    said = viewed(sb, **mixed)
    assert any(n.startswith("Plugin 'lister': source 'slow': ") and "1 s" in n for n in said["notes"]), said["notes"]
    assert not finished.exists()
    assert {"title": "After", "items": [{"title": "a", "url": "ua"}]} in said["lists"]


def test_the_mirrors_place_is_no_setting_whatever_run_sh_is_exported(sb, run_sh, mixed):
    """MIR-06 (#271 review 2): a WORKSPACE_MIRRORS exported to run.sh changes neither where a run's mirror is nor what the
    view says of it."""
    (sb.tmp / "plugins/broken/plugin.py").write_text("def register(api):\n    api.on_start(lambda run: run.workspace_mirror())\n")
    assert viewed(sb, WORKSPACE_MIRRORS="/elsewhere", **mixed)["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    done = run_sh(WORKSPACE_MIRRORS="/elsewhere", **mixed)
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    [mirror] = [b for b in run["HostConfig"]["Binds"] if b.split(":")[1] == "/workspace"]
    assert re.fullmatch(rf"{re.escape(str(sb.home))}/\.agent-workspaces/[^/]+-{env_of(run)['RUN_ID']}:/workspace(:rw)?", mirror)


# As the run's container starts: each file under what is mounted into it that holds one of the texts, and each socket there.
MOUNTED = """
import json, os, stat, sys
from pathlib import Path
out, *texts = sys.argv[1:]
create = [json.loads(line) for line in open(os.environ["FAKE_DOCKER"] + "/calls.jsonl")]
[body] = [c[2] for c in create if c[0] == "create" and c[1].startswith("sandbox-")]
found = {"files": 0, "naming it": [], "sockets": []}
for bind in body["HostConfig"]["Binds"]:
    source = Path(bind.split(":")[0])
    for path in [source, *source.rglob("*")]:
        if stat.S_ISSOCK(path.stat().st_mode):
            found["sockets"].append(str(path))
        elif path.is_file():
            found["files"] += 1
            found["naming it"] += [f"{path}: {t}" for t in texts if t.encode() in path.read_bytes()]
Path(out).write_text(json.dumps(found))
"""


def test_POLL_24_a_runs_container_is_handed_no_address_of_the_polling_service_and_no_socket_of_it(sb, run_sh):
    """Neither in what it is made with, its environment among it, nor in a file mounted into it, though run.sh has the
    addresses in its own; nor any other service's: it is handed the credential proxy's name on its own network alone (SBX-36)."""
    where = sb._env({})[ADDRESSES]
    texts = ["poll=", *(entry.partition("=")[2] for entry in where.split(","))]
    assert "poll=" in where and len(texts) == 8
    (sb.tmp / "mounted.py").write_text(MOUNTED)
    (sb.tmp / "fake-docker/on-start").write_text(f'"{sys.executable}" -I "{sb.tmp}/mounted.py" "{sb.tmp}/mounted.json" {" ".join(texts)}\n')
    (sb.home / ".claude").mkdir()
    done = run_sh(config={**BASE, "agents": {"claude": {"homeMount": True, "auth": "tok"}}})
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    assert re.fullmatch(r"credproxy=credproxy:\d+", env_of(run)[ADDRESSES]) and not [t for t in texts if t in json.dumps(run)]
    mounted = json.loads((sb.tmp / "mounted.json").read_text())
    assert mounted["files"] and mounted["naming it"] == []
    assert not [s for s in mounted["sockets"] if "poll" in s.removeprefix(str(sb.tmp))], mounted["sockets"]


def test_a_run_removes_the_old_images_and_keeps_the_others(sb, run_sh):
    """INST-46, INST-136..138 through the stand-in Docker (#357): the image a rebuild untagged, an
    untagged one and a deleted project's go; the current image, one a container uses, another
    user's and one built by hand stay."""
    inputs, uid = "claude-sandbox.inputs", str(os.getuid())

    def built(n, tags, **labels):
        return {"Id": f"sha256:{n:064x}", "RepoTags": tags, "Config": {"Labels": {inputs: "x", **labels}}}
    gone = {"kind": "project", "name": "gone", "agent": "claude", "file": str(sb.tmp / "gone.json")}
    tag = "claude-agent:claude-project-" + hashlib.sha256(b"claude:gone:project").hexdigest()[:12]
    seeded = [built(0xa1, []),  # untagged: old
              built(0xa2, [tag], **{f"claude-sandbox.{k}": v for k, v in gone.items()}),  # its file is gone: old
              built(0xa3, []),  # untagged, but a stopped container uses it
              built(0xa4, [], **{"claude-sandbox.owner": str(int(uid) + 1)}),  # another user's
              {"Id": f"sha256:{0xa5:064x}", "RepoTags": ["mine:latest"], "Config": {"Labels": {}}}]  # by hand
    fake = sb.docker(images=seeded)
    (fake.dir / "containers.json").write_text(json.dumps([{
        "Id": "c" * 64, "Name": "/stopped", "Image": f"sha256:{0xa3:064x}", "Config": {"Labels": {}},
        "State": {"Status": "exited", "Running": False}}]))
    first = run_sh()
    assert first.returncode == 0, first.stderr
    [build] = calls(first, "build")
    asked = {c[1] for c in calls(first, "rmi")}  # the one in use too, which Docker refuses
    assert asked == {f"sha256:{n:064x}" for n in (0xa1, 0xa2, 0xa3)}
    ids = {i["Id"]: i["RepoTags"] for i in json.loads((fake.dir / "images.json").read_text())}
    assert {f"sha256:{n:064x}" for n in (0xa1, 0xa2)}.isdisjoint(ids)
    assert {f"sha256:{n:064x}" for n in (0xa3, 0xa4, 0xa5)} <= set(ids)
    [current] = [i for i, tags in ids.items() if build[3] in tags]
    # A rebuild moves the tag on: the image it named before is old now, and removed (INST-46).
    newer = run_sh(config={**BASE, "agentVersion": "1.2.4"})
    assert newer.returncode == 0, newer.stderr
    assert ["rmi", current] in calls(newer, "rmi")
    ids = {i["Id"]: i["RepoTags"] for i in json.loads((fake.dir / "images.json").read_text())}
    assert current not in ids and any(build[3] in tags for tags in ids.values())


def test_the_stand_in_docker_never_hands_out_an_image_id_still_in_use(sb, run_sh):
    """Regression (#359's review): a new image's Id came from the list's length, which shrinks
    once old images are removed, so a third build got the Id of the image still there."""
    for version in ("1.0.0", "1.0.1", "1.0.2"):
        done = run_sh(config={**BASE, "agentVersion": version})
        assert done.returncode == 0, done.stderr
    [current] = json.loads((sb.tmp / "fake-docker" / "images.json").read_text())
    assert ["rmi", current["Id"]] not in calls(done, "rmi")  # only the old one's, a different Id
