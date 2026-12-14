"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs and › Delegation service: a project
group's run with the orchestrator plugin (`--group test`, as the session daemon starts a run, with
`docker` stood in for: tests/stubs/fake_docker.py), the user's orchestrator service running
(drivers/orchestrator/serve.sh) or not; and the agent's stage, which registers its MCP server."""
import json
import os
import socket
import subprocess

import pytest
from support.harness import REPO, FakeDocker, host_environment

from interfaces.driver.host import runs

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}


def orchestrator(**settings):
    return {**BASE, "plugins": {"orchestrator": {"enabled": True, **settings}}}


@pytest.fixture
def run_sh(sb, short_tmp):
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)

    def run(*args, config, **env):
        sb.config(config)
        done = subprocess.run([*runs.command(), *args], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=90, check=False)
        done.created = [c for c in FakeDocker(sb.tmp / "fake-docker").calls() if c[0] in ("create", "start")]
        return done
    return run


@pytest.fixture
def service(sb, short_tmp):
    """The user's orchestrator service, as its systemd unit starts it, at short_tmp/d."""
    root = short_tmp / "d"
    host_environment(sb.home, os.environ)
    proc = subprocess.Popen([REPO / "drivers/orchestrator/serve.sh", "--root", root], stdout=subprocess.PIPE, text=True,
                            env={**os.environ, "HOME": str(sb.home), "XDG_STATE_HOME": str(sb.tmp / "state")})
    assert "serving the delegation contract" in proc.stdout.readline()
    proc.root = root
    yield proc
    proc.terminate()
    proc.wait(10)


def test_ORC_61_a_group_run_has_the_service_open_its_socket_and_mounts_its_directory(run_sh, service):
    """ORC-61: the service answers: its directory for the run, mounted into the container."""
    done = run_sh("--group", "test", config=orchestrator(), SANDBOX_DELEGATION_DIR=str(service.root))
    assert done.returncode == 0, done.stderr
    [create] = [c[2] for c in done.created if c[0] == "create"]
    run_id = dict(e.split("=", 1) for e in create["Env"])["RUN_ID"]
    assert f"{service.root}/{run_id}:/run/delegation:ro" in create["HostConfig"]["Binds"]


@pytest.mark.parametrize("settings", [{"maxSessions": 0}, {"maxSessions": -2}, {"maxSessions": 1.5}, {"maxSessions": "many"},
                                      {"roles": "coder"}, {"roles": {"coder": True}}],
                         ids=["max-0", "max-negative", "max-fraction", "max-text", "roles-text", "roles-object"])
def test_ORC_160_ORC_61_bad_limits_stop_the_run_before_its_container_and_open_no_socket(run_sh, service, settings):
    """ORC-160: maxSessions no whole number from 1 on, or roles no list: an error message, the run
    stopped before its container starts; ORC-61: no socket asked for."""
    done = run_sh("--group", "test", config=orchestrator(**settings), SANDBOX_DELEGATION_DIR=str(service.root))
    assert done.returncode != 0
    assert done.stderr.strip()
    assert done.created == []
    assert [p.name for p in service.root.iterdir() if p.name not in ("service.sock", "state")] == []
    assert not any((service.root / "state").glob("*.json"))


def test_ORC_63_without_the_service_the_run_stops_naming_how_to_start_it(run_sh, short_tmp):
    """ORC-63: the service does not answer: an error naming the systemd service
    claude-sandbox-orchestrator and `sudo ./install-host.sh --user NAME --checkout DIR`, before the
    container starts."""
    done = run_sh("--group", "test", config=orchestrator(), SANDBOX_DELEGATION_DIR=str(short_tmp / "none"))
    assert done.returncode != 0
    assert "claude-sandbox-orchestrator" in done.stderr
    assert "sudo ./install-host.sh --user NAME --checkout DIR" in done.stderr
    assert done.created == []


def test_ORC_102_the_agent_waits_up_to_900_s_for_the_orchestrator_tools(sb, short_tmp):
    """ORC-102: the agent's stage registers the MCP server `orchestrator` with a 900 s tool timeout."""
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    try:
        run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"',
                    DELEGATION_DIR=str(short_tmp)).ok()
    finally:
        s.close()
    assert json.loads(run.out.splitlines()[-1])["orchestrator"]["timeout"] == 900_000
