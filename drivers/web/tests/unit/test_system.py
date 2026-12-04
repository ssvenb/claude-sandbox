"""drivers/web/domain/system.py: the server's own update."""
import subprocess

import pytest
from domain import system


@pytest.fixture
def ran(monkeypatch):
    """What it ran, and what it started detached."""
    steps, spawned = [], []
    monkeypatch.setattr(subprocess, "run", lambda step, **_: steps.append(step) or subprocess.CompletedProcess(step, 0, "", ""))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: spawned.append(cmd))
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    return steps, spawned


def test_sync_pulls_main_and_installs_without_restarting_outside_systemd(ran):
    steps, spawned = ran
    assert system.sync() == {"restarting": False} and not spawned
    assert steps[0][-4:] == ["pull", "--ff-only", "origin", "main"] and steps[1][0].endswith("install.sh") and "--bind" not in steps[1]
    system.sync("localhost")
    assert "--bind" not in steps[-1]


def test_a_service_bound_elsewhere_stays_bound_there(ran):
    system.sync("claude-box.netbird.cloud")
    assert ran[0][-1][-2:] == ["--bind", "claude-box.netbird.cloud"]


def test_under_systemd_the_server_restarts_itself_once_it_has_answered(ran, monkeypatch):
    monkeypatch.setenv("INVOCATION_ID", "x")
    assert system.sync() == {"restarting": True}
    assert ran[1][0][-1].startswith("sleep 1;") and system.SERVICE in ran[1][0][-1]


@pytest.mark.parametrize("out, err", [("", "not a fast-forward"), ("install failed", "")])
def test_a_step_that_fails_says_what_it_printed(monkeypatch, out, err):
    monkeypatch.setattr(subprocess, "run", lambda step, **_: subprocess.CompletedProcess(step, 1, out, err))
    with pytest.raises(ValueError, match=f"git -C .* pull failed:\n{out or err}"):
        system.sync()
