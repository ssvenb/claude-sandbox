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
                              capture_output=True, text=True, timeout=timeout, check=False)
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
    image = build[2]
    assert re.fullmatch(r"claude-agent:claude-[0-9a-f]{12}", image)  # this variant's tag
    assert build[3] == "--label" and re.fullmatch(r"claude-sandbox\.inputs=[0-9a-f]{64}", build[4])
    assert build[:3] + build[5:] == ["build", "-t", image, "--build-arg", "AGENT=claude",
                                     "--build-arg", "AGENT_VERSION=1.2.3", "--build-arg", f"ENABLED_PLUGINS={plugins}",
                                     "--build-arg", "BUILD_TOOLS=python-pip terraform ruff chromium playwright", "."]
    assert calls(done, "image") == [["image", "inspect", "--format",
                                     '{{index .Config.Labels "claude-sandbox.inputs"}}', image]]
    assert re.fullmatch(r"RUN_ID=[0-9a-f]{6}", run[4]) and f"ENABLED_PLUGINS={plugins}" in run
    assert run[-1] == image
    tail = " ".join(run[13:])
    assert "--network" not in run and not any(a.startswith("-p") for a in run)  # publishes nothing
    for expected in ("-e CLAUDE_CODE_OAUTH_TOKEN=oauth-tok", "-e CLAUDE_EFFORT=high"):
        assert expected in tail
    # The repo's own secret is neither a sandbox setting nor forwarded anywhere.
    assert not any("hunter2" in arg for call in done.calls for arg in call)


def test_resume_reuses_the_run_id(sb, run_sh):
    done = run_sh("--resume", "0a1b2c")
    [run] = calls(done, "run")
    assert "RUN_ID=0a1b2c" in run and "RESUME=1" in run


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
    done = run_sh("--web")
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["agent"] == "claude" and "dev-server" in said["plugins"]
    assert said["live"] == [f"{sb.home}/.local/state/claude-sandbox/dev-server/items.json"]
    assert said["lists"] == [] and "checkout" not in said  # agent-workspace is off in BASE
    assert done.calls == []


def test_one_image_build_at_a_time(sb, run_sh, tmp_path):
    """Regression (#146): two sessions starting at once built at once, starving the host and each other."""
    import fcntl
    lock = sb.home / ".local/state/claude-sandbox/build.lock"
    lock.parent.mkdir(parents=True)
    held = open(lock, "w")
    fcntl.flock(held, fcntl.LOCK_EX)
    sb.config(BASE)
    out = open(tmp_path / "out", "w")
    proc = subprocess.Popen([REPO / "run.sh"], cwd=sb.cwd, env=sb._env({}), stdout=out, stderr=subprocess.STDOUT)
    try:
        for _ in range(300):
            if "Waiting for another session's image build" in (tmp_path / "out").read_text():
                break
            time.sleep(0.1)
        else:
            raise AssertionError((tmp_path / "out").read_text())
        log = sb.tmp / "docker-calls"
        assert not any((log / f).read_text().startswith("build\0") for f in os.listdir(log))
        held.close()  # the other build is done
        assert proc.wait(timeout=60) == 0, (tmp_path / "out").read_text()
        assert any((log / f).read_text().startswith("build\0") for f in os.listdir(log))
    finally:
        held.close()
        if proc.poll() is None:
            proc.kill()
        out.close()


def test_an_image_nothing_changed_for_is_not_built_again(sb, run_sh):
    """Regression (#146): every session start ran `docker build`, whose context transfer and cache
    checks alone take minutes on a slow disk, though nothing it reads had changed."""
    label = sb.tmp / "label"
    # The image's label is what its build was given.
    sb.stub("docker", f'''n=$(ls "{sb.tmp}/docker-calls" | wc -l)
printf "%s\\0" "$@" >"{sb.tmp}/docker-calls/$n"
case "$1" in
  build) printf "%s" "$5" | cut -d= -f2 >"{label}" ;;
  image) [ -f "{label}" ] && cat "{label}" || exit 1 ;;
esac
''')
    first = run_sh()
    assert first.returncode == 0, first.stderr
    [build] = calls(first, "build")
    again = run_sh()
    assert again.returncode == 0 and calls(again, "build") == [build]  # no second build
    assert f"🧱 Image up to date: {build[2]}" in again.stdout
    assert calls(again, "run")[-1][-1] == build[2]
    newer = run_sh(config={**BASE, "agentVersion": "1.2.4"})  # a new CLI release: built again
    assert len(calls(newer, "build")) == 2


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
