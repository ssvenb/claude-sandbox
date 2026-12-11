"""drivers/web/domain/system.py: the server's own update."""
import json
import subprocess

import pytest
from domain import system
from infra import paths


@pytest.fixture
def ran(monkeypatch):
    """What it ran, and what it started detached."""
    steps, spawned = [], []
    monkeypatch.setattr(subprocess, "run", lambda step, **_: steps.append(step) or subprocess.CompletedProcess(step, 0, "", ""))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: spawned.append(cmd))
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    return steps, spawned


class Systemd:
    """systemctl stubbed: the units active in each scope ("user", "system"), and what a restart in
    a scope says when it is refused. Records each systemctl it was asked; git and install.sh pass."""

    def __init__(self, monkeypatch, tmp_path, active=(), refused=None, missing=False):
        self.active, self.refused, self.missing, self.calls, self.spawned = dict(active), refused or {}, missing, [], []
        for name, units in {"orchestrator": [{"name": "a.service", "command": "serve.sh", "system": True}],
                            "web": [{"name": system.SERVICE, "command": "serve.sh"}],
                            "other": [{"name": "b.service", "command": "b.sh", "system": True},
                                      {"name": "c.service", "command": "c.sh", "system": False}]}.items():
            (tmp_path / "drivers" / name).mkdir(parents=True)
            (tmp_path / "drivers" / name / "driver.json").write_text(json.dumps({"name": name, "units": units}))
        monkeypatch.setattr(paths, "ROOT", tmp_path)
        monkeypatch.setattr(subprocess, "run", self.run)
        monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: self.spawned.append(cmd))
        monkeypatch.setenv("INVOCATION_ID", "x")

    def run(self, cmd, **_):
        if cmd[0] != "systemctl":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if self.missing:
            raise FileNotFoundError(2, "No such file or directory", "systemctl")
        self.calls.append(cmd[1:])
        where = "user" if cmd[1] == "--user" else "system"
        unit = cmd[-1]
        if "is-active" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if self.active.get(unit) == where else 3, "", "")
        if (where, unit) in self.refused:
            return subprocess.CompletedProcess(cmd, 1, "", self.refused[(where, unit)] + "\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def restarts(self):
        return [c for c in self.calls if "restart" in c]


def test_sync_pulls_main_and_installs_without_restarting_outside_systemd(ran):
    steps, spawned = ran
    assert system.sync() == {"restarting": False, "failed": []} and not spawned
    assert steps[0][-4:] == ["pull", "--ff-only", "origin", "main"] and steps[1][0].endswith("install.sh") and "--bind" not in steps[1]
    system.sync("localhost")
    assert "--bind" not in steps[-1]


def test_a_service_bound_elsewhere_stays_bound_there(ran):
    system.sync("claude-box.netbird.cloud")
    assert ran[0][-1][-2:] == ["--bind", "claude-box.netbird.cloud"]


def test_under_systemd_the_server_restarts_itself_once_it_has_answered(ran, monkeypatch):
    monkeypatch.setenv("INVOCATION_ID", "x")
    assert system.sync() == {"restarting": True, "failed": []}
    assert ran[1][0][-1].startswith("sleep 1;") and system.SERVICE in ran[1][0][-1]


@pytest.mark.parametrize("out, err", [("", "not a fast-forward"), ("install failed", "")])
def test_a_step_that_fails_says_what_it_printed(monkeypatch, out, err):
    monkeypatch.setattr(subprocess, "run", lambda step, **_: subprocess.CompletedProcess(step, 1, out, err))
    with pytest.raises(ValueError, match=f"git -C .* pull failed:\n{out or err}"):
        system.sync()


# --- WEB-236..239: the drivers' units that may run as system units ---------------------------------

def test_web_236_restarts_each_running_unit_in_the_scope_it_runs_in(monkeypatch, tmp_path):
    """WEB-236: a.service runs as a user unit, b.service as a system unit: each is restarted there,
    and only units the drivers' manifests declare may run as system units (not c.service, nor the
    server's own, which restarts itself detached after the answer)."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user", "b.service": "system"})
    assert system.sync() == {"restarting": True, "failed": []}
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "a.service"],
                             ["--no-ask-password", "restart", "b.service"]]
    assert not any("c.service" in c or system.SERVICE in c for c in sd.calls)
    assert len(sd.spawned) == 1 and system.SERVICE in sd.spawned[0][-1]


def test_web_236_a_system_unit_is_not_taken_for_a_user_unit_that_is_not_loaded(monkeypatch, tmp_path):
    """WEB-236: a `systemctl --user try-restart` of a unit that is not loaded succeeds and does
    nothing; the system unit is found with is-active and restarted as one."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "system"})
    system.sync()
    assert ["--user", "is-active", "--quiet", "a.service"] in sd.calls
    assert sd.restarts() == [["--no-ask-password", "restart", "a.service"]]


def test_web_236_the_units_restart_before_the_server_answers_and_restarts_itself(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"})
    order = []
    sd_run = sd.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: order.append("restart" in cmd) or sd_run(cmd, **kw))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: order.append("server"))
    system.sync()
    assert order.index(True) < order.index("server")


@pytest.mark.parametrize("missing", [False, True])
def test_web_237_a_unit_that_does_not_run_is_left_alone_and_no_failure(monkeypatch, tmp_path, missing):
    """WEB-237: stopped or not registered (is-active fails in both scopes), or no systemctl at all."""
    sd = Systemd(monkeypatch, tmp_path, missing=missing)
    assert system.sync() == {"restarting": True, "failed": []}
    assert sd.restarts() == [] and len(sd.spawned) == 1


def test_web_238_239_a_refused_restart_is_said_and_the_server_restarts_all_the_same(monkeypatch, tmp_path):
    """WEB-238: the unit and systemd's message are in the answer; WEB-239: the server still restarts;
    the other units are restarted too."""
    denied = "Failed to restart a.service: Access denied"
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "system", "b.service": "user"},
                 refused={("system", "a.service"): denied})
    assert system.sync() == {"restarting": True, "failed": [{"unit": "a.service", "message": denied}]}
    assert ["--user", "--no-ask-password", "restart", "b.service"] in sd.restarts()
    assert len(sd.spawned) == 1 and system.SERVICE in sd.spawned[0][-1]


def test_web_238_a_restart_that_hangs_counts_as_failed(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"})
    sd_run = sd.run

    def run(cmd, **kw):
        if "restart" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return sd_run(cmd, **kw)
    monkeypatch.setattr(subprocess, "run", run)
    assert system.sync()["failed"] == [{"unit": "a.service", "message": "systemctl restart a.service did not finish within 120 seconds"}]
    assert len(sd.spawned) == 1


def test_web_236_not_under_systemd_no_unit_is_restarted(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user", "b.service": "system"})
    monkeypatch.delenv("INVOCATION_ID")
    assert system.sync() == {"restarting": False, "failed": []}
    assert sd.calls == [] and sd.spawned == []


def test_web_236_a_failed_install_restarts_no_unit(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"})
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "boom") if cmd[0] != "systemctl" else sd.run(cmd, **kw))
    with pytest.raises(ValueError):
        system.sync()
    assert sd.calls == [] and sd.spawned == []


def test_the_units_are_read_from_this_checkouts_driver_manifests():
    assert "claude-sandbox-orchestrator.service" in system.system_units(paths.ROOT)
    assert system.SERVICE not in system.system_units(paths.ROOT)
