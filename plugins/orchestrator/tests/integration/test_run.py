"""An orchestrator's run, end to end, with `docker` stood in for: the plugin, the delegation service and the orchestrator driver together."""
import os

from acceptance.services import ADDRESSES
from support.harness import host_environment
from support.runs import BASE, calls, env_of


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
    assert "sudo journalctl -t claude-sandbox-delegation" in done.stderr and "sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all" in done.stderr
    assert calls(done, "run") == []
