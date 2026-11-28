"""run.sh end to end, with `docker` replaced by a stub that records its command lines."""
import glob
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
from datetime import datetime, timezone

import pytest
from support.harness import REPO

# Everything that needs the network, a GitHub App or a Docker socket is off; what is left on is
# the default set minus those.
# The agent runs on a token: an authentication of the fixture's auth.json the project only names.
BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}, "plugins": {
    "token-auth": {"enabled": False}, "git-workspace": {"enabled": False},
    "agent-workspace": {"enabled": False}}}


@pytest.fixture
def run_sh(sb, short_tmp):
    log = sb.tmp / "docker-calls"
    log.mkdir()
    sb.stub("docker", f'n=$(ls "{log}" | wc -l)\nprintf "%s\\0" "$@" >"{log}/$n"\n'
                      '[ "$1" != info ] || echo "Ubuntu 24.04 LTS"\n')
    sb.env["TMPDIR"] = str(short_tmp)
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"},
                                "max": {"type": "claude-token", "token": "oauth-tok"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_AUTH_FILE"] = str(auth)

    def run(*args, config=BASE, timeout=60, **env):
        if config is not None:
            sb.config(config)
        done = subprocess.run([REPO / "run.sh", *args], cwd=sb.cwd, env=sb._env(env),
                              capture_output=True, text=True, timeout=timeout)
        done.calls = [(log / str(i)).read_text().split("\0")[:-1] for i in range(len(os.listdir(log)))]
        return done
    return run


def calls(done, command):
    return [c for c in done.calls if c[0] == command]


def test_the_host_pipeline_builds_and_runs_the_image(sb, run_sh):
    sb.dotenv("API_SECRET=hunter2\nCLAUDE_EFFORT=low\n")  # the repo's own: not read
    done = run_sh(config={**BASE, "agents": {"claude": {"homeMount": False, "auth": "max", "effort": "high"}}},
                  CLAUDE_EFFORT="low")  # your shell's: not read
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    plugins = "upstream-proxy project-setup dev-server agent-status"
    assert build == ["build", "-t", "claude-agent:claude", "--build-arg", "AGENT=claude",
                     "--build-arg", "AGENT_VERSION=1.2.3", "--build-arg", f"ENABLED_PLUGINS={plugins}", "."]
    run_id = re.fullmatch(r"RUN_ID=([0-9a-f]{6})", run[4])[1]
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    assert run[:15] == ["run", "-it", "--rm", "-e", f"RUN_ID={run_id}", "-e", f"RUN_DATE={today}",
                        "-e", "RESUME=0", "-e", "AGENT=claude", "-e", f"HOST_UID={os.getuid()}",
                        "-e", f"ENABLED_PLUGINS={plugins}"]
    assert run[-1] == "claude-agent:claude"
    tail = " ".join(run[13:])
    assert "--network" not in run and not any(a.startswith("-p") for a in run)  # publishes nothing
    for expected in ("-e CLAUDE_CODE_OAUTH_TOKEN=oauth-tok", "-e CLAUDE_EFFORT=high"):
        assert expected in tail
    # The repo's own secret is neither a sandbox setting nor forwarded anywhere.
    assert not any("hunter2" in arg for call in done.calls for arg in call)
    assert f"🔌 Plugins: {plugins}" in done.stdout


def test_resume_reuses_the_run_id(sb, run_sh):
    done = run_sh("--resume", "0a1b2c")
    [run] = calls(done, "run")
    assert "RUN_ID=0a1b2c" in run and "RESUME=1" in run


def test_run_id_starts_a_fresh_run_under_the_given_id(sb, run_sh):
    done = run_sh("--run-id", "0a1b2c")
    [run] = calls(done, "run")
    assert "RUN_ID=0a1b2c" in run and "RESUME=0" in run
    assert run[-3:-1] == ["--name", "sandbox-0a1b2c"]


@pytest.mark.parametrize("args, code, message", [
    (["--run-id", "nothex"], 1, "Invalid RUN_ID 'nothex'"),
    (["--resume", "ABC123"], 1, "Invalid RUN_ID 'ABC123'"),
    (["--resume", "abc12"], 1, "Invalid RUN_ID"),
    (["--bogus"], 1, "Unknown argument: --bogus"),
    (["--help"], 0, "Usage:"),
    (["--resume"], 1, "Invalid RUN_ID ''"),
    (["--task"], 1, "--task needs the task's text."),
    (["--resume", "0a1b2c", "--task", "Fix it"], 1, "--task starts a fresh run"),
    (["--chat", "--task", "Fix it"], 1, "--chat takes its prompts as commands"),
    (["--set", "CLAUDE_EFFORT"], 1, "--set needs NAME=VALUE."),
    (["--set", "API_SECRET=1"], 1, "--set API_SECRET: not a sandbox setting"),
])
def test_command_line(run_sh, args, code, message):
    done = run_sh(*args, timeout=15)
    assert (done.returncode, done.calls) == (code, [])
    assert message in done.stderr


def test_the_agent_is_chosen_per_project(sb, run_sh):
    (sb.home / ".copilot").mkdir()
    config = json.loads(json.dumps(BASE))
    config["agent"] = "copilot"
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    assert build[:5] == ["build", "-t", "claude-agent:copilot", "--build-arg", "AGENT=copilot"]
    plugins = dict(a.split("=", 1) for a in build if a.startswith("ENABLED_PLUGINS="))["ENABLED_PLUGINS"].split()
    assert "agent-status" not in plugins
    assert any(a.startswith(f"{sb.home}/.local/state/claude-sandbox/copilot-home/") and a.endswith(":/home/node/.copilot")
               for a in run)  # the run's copy of ~/.copilot, not yours
    assert run[-1] == "claude-agent:copilot"


def test_configuration_errors_stop_the_run_before_docker(run_sh):
    done = run_sh(config={"agents": {"claude": "high"}})
    assert done.returncode == 1 and done.calls == []
    assert ".agents must be an object of objects" in done.stderr


def test_unmet_capabilities_stop_the_run_before_docker(run_sh):
    config = json.loads(json.dumps(BASE))
    config["plugins"]["pr-review"] = {"enabled": True}
    done = run_sh(config=config)
    assert done.returncode == 1 and done.calls == []
    assert "Plugin 'pr-review' requires the 'token-auth' capability. Enable one of: token-auth" \
        in done.stderr


def test_host_proxy_runs_exactly_as_long_as_the_container(sb, run_sh, short_tmp):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = json.loads(json.dumps(BASE))
    config["plugins"]["upstream-proxy"] = {"routes": [{"name": "api", "port": port,
                                                       "upstream": "http://127.0.0.1:9"}]}
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    assert "UPSTREAM_PROXY_PORTS=api:" + str(port) in run
    [proxy_dir] = glob.glob(f"{short_tmp}/upstream-proxy-*")
    assert os.listdir(proxy_dir) == ["lock"], "the proxy outlived run.sh"


def test_web_describes_the_project_and_starts_nothing(sb, run_sh):
    # Its settings are announced on a normal run: that must not leak into the JSON.
    done = run_sh("--web", config={**BASE, "agents": {"claude": {**BASE["agents"]["claude"], "effort": "high"}}})
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["agent"] == "claude" and "dev-server" in said["plugins"]
    assert said["live"] == [f"{sb.home}/.local/state/claude-sandbox/dev-server/items.json"]
    assert said["lists"] == [] and "checkout" not in said  # agent-workspace is off in BASE
    assert done.calls == []


def test_a_task_reaches_the_agent_as_agent_task(sb, run_sh):
    done = run_sh("--run-id", "0a1b2c", "--task", "Fix #7: it's \"broken\"")
    [run] = calls(done, "run")
    assert "AGENT_TASK=Fix #7: it's \"broken\"" in run
    run = calls(run_sh("--run-id", "0a1b2c"), "run")[-1]  # the log is shared
    assert not any(arg.startswith("AGENT_TASK=") for arg in run)  # no task, no variable


def test_set_is_a_setting_of_this_run_alone_over_the_projects_own(sb, run_sh):
    """--set: what a plugin's web_start starts a run with, and SANDBOX_STARTED_BY only that way."""
    project = {**BASE, "agents": {"claude": {**BASE["agents"]["claude"], "effort": "high"}}}
    seen = sb.tmp / "by"
    sb.stub("docker", f'[ "$1" != run ] || {{ printf "%s\\n" "$@" | grep EFFORT; echo "${{SANDBOX_STARTED_BY-unset}}"; }} >"{seen}"\n')
    assert run_sh("--set", "CLAUDE_EFFORT=low", "--set", "SANDBOX_STARTED_BY=pr-review", config=project).returncode == 0
    assert seen.read_text() == "CLAUDE_EFFORT=low\npr-review\n"
    assert run_sh(config=project, SANDBOX_STARTED_BY="someone").returncode == 0
    assert seen.read_text() == "CLAUDE_EFFORT=high\nunset\n"  # not from your shell


def test_a_chat_runs_without_a_terminal_behind_the_agents_bridge(sb, run_sh):
    """--chat (what the web UI starts): stdin stays open and no pty is allocated, since the
    container's stdio is the chat bridge's wire; the launch stage reads AGENT_UI."""
    run = calls(run_sh("--resume", "0a1b2c", "--chat"), "run")[-1]
    assert run[:5] == ["run", "-i", "-e", "AGENT_UI=chat", "--rm"] and "-it" not in run
    assert "RESUME=1" in run
    run = calls(run_sh("--run-id", "0a1b2c"), "run")[-1]
    assert run[:3] == ["run", "-it", "--rm"] and "AGENT_UI=chat" not in run


def test_a_plugin_refusing_stops_the_run_before_docker(run_sh):
    # No token named, and one exported in your shell is not read: the agent's host.sh dies.
    done = run_sh(config={**BASE, "agents": {"claude": {"homeMount": False}}})
    assert done.returncode == 1 and done.calls == []
    assert "Claude Code needs credentials: pick a claude-token" in done.stderr and "Traceback" not in done.stderr


def test_the_container_exit_status_is_the_runs(sb, run_sh):
    sb.stub("docker", '[ "$1" != run ] || exit 3\n')
    assert run_sh().returncode == 3
    sb.stub("docker", '[ "$1" != build ] || exit 5\n')
    assert run_sh().returncode == 5


def test_a_hangup_cleans_up_and_leaves_the_docker_client_be(sb, run_sh, short_tmp):
    """The web UI stops a session with a SIGHUP to its process group: the stage's exit hooks run
    (upstream-proxy's proxy stops), while `docker run` is left to the `docker rm` that follows."""
    started = sb.tmp / "started"
    sb.stub("docker", f'[ "$1" != run ] || {{ trap "" HUP; echo $$ >"{started}"; sleep 30; }}\n')
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config = json.loads(json.dumps(BASE))  # upstream-proxy: a proxy on this machine, stopped by an exit hook
    config["plugins"]["upstream-proxy"] = {"routes": [{"name": "api", "port": port, "upstream": "http://127.0.0.1:9"}]}
    sb.config(config)
    env = sb._env({"TMPDIR": str(short_tmp)})
    # Files, not pipes: the docker client, left running, would hold a pipe open past run.sh.
    out, err = open(sb.tmp / "out", "w"), open(sb.tmp / "err", "w")
    proc = subprocess.Popen([REPO / "run.sh", "--run-id", "0a1b2c", "--chat"], cwd=sb.cwd, env=env,
                            stdin=subprocess.PIPE, stdout=out, stderr=err, start_new_session=True)
    try:
        for _ in range(300):
            if started.exists() and started.read_text().strip():
                break
            time.sleep(0.1)
        else:
            raise AssertionError((sb.tmp / "err").read_text())
        [proxy_dir] = glob.glob(f"{short_tmp}/upstream-proxy-*")
        assert "proxy.pid" in os.listdir(proxy_dir)
        os.killpg(proc.pid, signal.SIGHUP)
        assert proc.wait(timeout=30) == 128 + signal.SIGHUP, (sb.tmp / "err").read_text()
        assert os.listdir(proxy_dir) == ["lock"]  # the stage's exit hook stopped upstream-proxy's
        os.kill(int(started.read_text()), 0)  # the docker client is still there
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


def test_a_web_action_needs_its_plugin_enabled(run_sh):
    done = run_sh("--web-action", "token-auth", "close-pr", "3")  # token-auth is off in BASE
    assert done.returncode == 1 and done.stdout == ""
    assert "Plugin 'token-auth' is not enabled for this project." in done.stderr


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
    auth = json.loads((sb.tmp / "auth.json").read_text())
    (sb.tmp / "auth.json").write_text(json.dumps({**auth, "data": {"type": "gcp-service-account",
                                                                   "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    config = json.loads(json.dumps(BASE))
    config["plugins"]["token-auth"] = {"tokens": [{"kind": "gcp-service-account", "auth": "data"}]}
    done = run_sh(config=config, PLUGIN_ROOT=root)
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    assert "TOKEN_AUTH_KINDS=gcp-service-account" in build
    tail = " ".join(run)
    assert "-e GCP_SERVICE_ACCOUNT=sa@p.iam.gserviceaccount.com -e GCP_PROJECT=p" in tail
    assert re.search(r"-v \S+/credentials:/run/credentials:ro", tail)
    assert "🔑 Credentials: gcp-token" in done.stdout and "🔐 Authentication: data" in done.stdout


def test_an_old_project_file_runs_migrated(sb, run_sh):
    config = json.loads(json.dumps(BASE))
    del config["plugins"]["token-auth"]
    config["plugins"]["github-auth"] = {"enabled": False}
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    assert '🔁 Migrated (save the project\'s settings to keep it): .plugins["github-auth"] dropped: it was off' in done.stdout
    [build] = calls(done, "build")
    assert "TOKEN_AUTH_KINDS=" in build  # token-auth runs, on by default, with no tokens: builds in nothing


def test_project_names_its_file_and_the_repo_it_works_on(sb, run_sh):
    """`--project NAME`: ~/.config/claude-sandbox/projects/NAME.json is its config, and its repo,
    not the directory run.sh was started in, is the one the agent works on."""
    listing = sb.home / ".config/claude-sandbox/projects"
    listing.mkdir(parents=True)
    repo = sb.tmp / "repo"
    repo.mkdir()
    mirror = {**BASE["plugins"], "agent-workspace": {"enabled": True}}  # names its mirror after the repo
    (listing / "app.json").write_text(json.dumps({"repo": str(repo), **BASE, "plugins": mirror}))
    done = run_sh("--project", "app", config=None)
    assert done.returncode == 0, done.stderr
    [run] = calls(done, "run")
    assert any("/repo-" in a and a.endswith(":/workspace") for a in run) and f"📄 Project config: {listing / 'app.json'}" in done.stdout
    for name, message in (("nope", "No project 'nope'"), ("../app", "is not a project name")):
        done = run_sh("--project", name, config=None)
        assert done.returncode and message in done.stderr
    (listing / "app.json").write_text(json.dumps(BASE))  # no repo: git-workspace starts an empty one
    done = run_sh("--project", "app", config=None)
    assert done.returncode == 0, done.stderr
    assert not any(a.startswith("REPO_URL=") for a in calls(done, "run")[0])


def test_a_projects_repo_may_be_a_git_url_never_cloned_on_this_machine(sb, run_sh):
    """A URL repo (private ones too) is cloned only in the container: HOST_CWD is empty, REPO_URL
    the URL."""
    listing = sb.home / ".config/claude-sandbox/projects"
    listing.mkdir(parents=True)
    url = "https://github.com/acme/private-widgets.git"  # unreachable: nothing may fetch it
    plugins = {**BASE["plugins"], "agent-workspace": {"enabled": True}}
    (listing / "app.json").write_text(json.dumps({**BASE, "repo": url, "plugins": plugins}))
    done = run_sh("--project", "app", config=None, GIT_TERMINAL_PROMPT="0")
    assert done.returncode == 0, done.stderr
    assert any("/private-widgets-" in a and a.endswith(":/workspace") for a in calls(done, "run")[0])
    assert not (sb.home / ".cache/claude-sandbox/repos").exists()
