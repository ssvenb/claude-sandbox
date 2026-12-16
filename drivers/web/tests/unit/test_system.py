"""drivers/web/domain/system.py: the server's own update."""
import json
import subprocess
import sys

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


WEB = "web.service"  # the server's own unit in the stubbed checkout


class Systemd:
    """systemctl stubbed: the units active in each scope ("user", "system"), what a restart in a
    scope says when it is refused, and the unit (and scope) this server runs in (`own`, in the
    cgroup file that stands in for /proc/self/cgroup). Records each systemctl it was asked; git and install.sh pass."""

    def __init__(self, monkeypatch, tmp_path, active=(), refused=None, missing=False, own=(WEB, "user"), program=None):
        self.active, self.refused, self.missing, self.own = dict(active), refused or {}, missing, own
        self.program = program or sys.executable  # what the server's own unit's ExecStart runs
        self.calls, self.spawned = [], []
        if own:
            self.active.setdefault(own[0], own[1])
        cgroup = {None: "0::/user.slice/user-1000.slice/session-1.scope",
                  "user": f"0::/user.slice/user-1000.slice/user@1000.service/app.slice/{own and own[0]}",
                  "system": f"0::/system.slice/{own and own[0]}"}[own and own[1]]
        (tmp_path / "cgroup").write_text(cgroup + "\n")
        monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))
        for name, units in {"orchestrator": [{"name": "a.service", "command": "serve.sh", "system": True}],
                            "web": [{"name": WEB, "command": "serve.sh"}],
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
        if "show" in cmd:
            return subprocess.CompletedProcess(cmd, 0, f"{{ path={self.program} ; argv[]={self.program} --host x ; ignore_errors=no }}\n", "")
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
    for bind in ("localhost", "::1"):  # loopback, IPv6's too (WEB-241)
        system.sync(bind)
        assert "--bind" not in steps[-1]


@pytest.mark.parametrize("bind", ["claude-box.netbird.cloud", "100.64.0.7", "0.0.0.0"])
def test_web_241_a_server_listening_off_loopback_gives_install_sh_bind_with_its_address(ran, bind):
    """A run of install.sh without --bind would put the service back on loopback (INST-109)."""
    system.sync(bind)
    install = ran[0][-1]
    assert install[0].endswith("install.sh") and install[1:] == ["--yes", "--bind", bind]


def test_under_systemd_the_server_restarts_itself_once_it_has_answered(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path)
    assert system.sync() == {"restarting": True, "failed": []}
    assert sd.spawned == [system.later("systemctl", "--user", "restart", WEB)]


def test_a_server_running_as_a_system_unit_restarts_itself_as_one(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path, own=(WEB, "system"))
    assert system.sync() == {"restarting": True, "failed": []}
    assert sd.spawned == [system.later("systemctl", "restart", WEB)] and sd.restarts() == []


@pytest.mark.parametrize("out, err", [("", "not a fast-forward"), ("install failed", "")])
def test_a_step_that_fails_says_what_it_printed(monkeypatch, out, err):
    monkeypatch.setattr(subprocess, "run", lambda step, **_: subprocess.CompletedProcess(step, 1, out, err))
    with pytest.raises(ValueError, match=f"git -C .* pull failed:\n{out or err}"):
        system.sync()


# --- WEB-236..239: the units the drivers declare -------------------------------------------------

def test_web_236_restarts_each_running_unit_in_the_scope_it_runs_in(monkeypatch, tmp_path):
    """WEB-236: a.service runs as a user unit, b.service as a system unit, c.service (declared
    without "system") as a user unit: each is restarted there; the server's own is not, it restarts
    itself detached after the answer."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user", "b.service": "system", "c.service": "user"})
    assert system.sync() == {"restarting": True, "failed": []}
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "a.service"],
                             ["--no-ask-password", "restart", "b.service"],
                             ["--user", "--no-ask-password", "restart", "c.service"]]
    assert sd.spawned == [system.later("systemctl", "--user", "restart", WEB)]


def test_web_236_a_user_unit_declared_without_system_is_restarted(monkeypatch, tmp_path):
    """WEB-236: not only the units that may run as system units (INST-71 restarts a user unit only
    when its command changes)."""
    sd = Systemd(monkeypatch, tmp_path, active={"c.service": "user"})
    system.sync()
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "c.service"]]


def test_web_236_237_the_servers_own_unit_is_skipped_and_restarted_last_detached(monkeypatch, tmp_path):
    """WEB-236, WEB-237: the server's own unit, found from its cgroup whatever its name, is
    neither checked nor restarted with the others, only by the detached restart after them."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"}, own=("c.service", "user"))
    order = []
    sd_run = sd.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: order.append(cmd[-1] if "restart" in cmd else None) or sd_run(cmd, **kw))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: order.append(cmd[-1]))
    assert system.sync() == {"restarting": True, "failed": []}
    assert [o for o in order if o] == ["a.service", "c.service"]
    assert not any("is-active" in c and "c.service" in c for c in sd.calls)


def test_web_236_the_servers_own_unit_is_found_without_asking_systemctl(monkeypatch, tmp_path):
    """WEB-236, WEB-238 regression: the server's own unit was taken for another where asking
    systemctl for its invocation id failed (a slow bus), and restarted synchronously, killing the
    server mid-request. It is read from this process's cgroup: systemctl is asked only where the
    other units run and to restart them, and about the server's own unit only what its ExecStart
    runs (WEB-64), bounded by a timeout."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"})
    assert system.sync() == {"restarting": True, "failed": []}
    assert all(c[-3:-1] == ["is-active", "--quiet"] or c[-2] == "restart" for c in sd.calls if WEB not in c), sd.calls
    assert [c for c in sd.calls if WEB in c] == [["--user", "show", "-p", "ExecStart", "--value", WEB]]
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "a.service"]]
    assert sd.spawned == [system.later("systemctl", "--user", "restart", WEB)]


def test_web_236_an_unreadable_cgroup_restarts_no_unit_and_says_so(monkeypatch, tmp_path):
    """WEB-236, WEB-238, WEB-280: where it cannot tell which unit it runs in, the server restarts none
    (one may be its own), and names each running one as not restarted."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"})
    (tmp_path / "cgroup").unlink()
    done = system.sync()
    assert done["restarting"] is False and sd.restarts() == [] and sd.spawned == []
    assert [f["unit"] for f in done["failed"]] == ["a.service", WEB]
    assert "could not tell which unit it runs in" in done["failed"][0]["message"]
    assert "restart it and the drivers' other running units by hand" in done["failed"][0]["message"]  # WEB-280


def test_web_236_in_no_declared_unit_every_running_unit_is_restarted_but_not_the_server(monkeypatch, tmp_path):
    """Under systemd but in no unit a driver declares (systemd-run, say): none is taken for the
    server's own, and the server, whose unit it cannot name, does not restart itself."""
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user", WEB: "user"}, own=None)
    assert system.sync() == {"restarting": False, "failed": []}
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "a.service"],
                             ["--user", "--no-ask-password", "restart", WEB]]
    assert sd.spawned == []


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
    assert sd.spawned == [system.later("systemctl", "--user", "restart", WEB)]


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


def test_the_units_are_read_from_this_checkouts_driver_manifests(monkeypatch, tmp_path):
    """WEB-236 against the real manifests, the server in the web unit: the orchestrator's unit is
    restarted, the web unit is taken for the server's own and restarted last, detached."""
    root = paths.ROOT
    names = system.units(root)
    assert {"claude-sandbox-orchestrator.service", "claude-sandbox-web.service"} <= set(names)
    (tmp_path / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/claude-sandbox-web.service\n")
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))
    monkeypatch.setenv("INVOCATION_ID", "x")
    calls, spawned = [], []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: spawned.append(cmd))
    assert system.sync() == {"restarting": True, "failed": []}
    restarted = [c[-1] for c in calls if c[0] == "systemctl" and "restart" in c]
    assert "claude-sandbox-orchestrator.service" in restarted and "claude-sandbox-web.service" not in restarted
    assert spawned == [system.later("systemctl", "--user", "restart", "claude-sandbox-web.service")]


# --- WEB-64: the server's own unit runs what the update removed ---------------------------------

@pytest.mark.parametrize("own", [(WEB, "user"), (WEB, "system")])
def test_web_64_a_unit_whose_program_the_update_removed_is_not_restarted(monkeypatch, tmp_path, own):
    """WEB-64 regression (#411): the box's unit ran drivers/web/serve-oauth.sh, which the update
    deleted; restarting it left the server down (203/EXEC). The other units are restarted; the
    server keeps running and names its unit and the program it runs."""
    gone = str(tmp_path / "drivers/web/serve-oauth.sh")
    sd = Systemd(monkeypatch, tmp_path, active={"a.service": "user"}, own=own, program=gone)
    done = system.sync()
    assert done["restarting"] is False and sd.spawned == []
    assert sd.restarts() == [["--user", "--no-ask-password", "restart", "a.service"]]
    [failed] = done["failed"]
    assert failed["unit"] == WEB and gone in failed["message"]


def test_web_64_where_systemd_does_not_say_what_the_unit_runs_it_restarts_as_before(monkeypatch, tmp_path):
    sd = Systemd(monkeypatch, tmp_path)
    sd_run = sd.run

    def run(cmd, **kw):
        if "show" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return sd_run(cmd, **kw)
    monkeypatch.setattr(subprocess, "run", run)
    assert system.sync() == {"restarting": True, "failed": []} and len(sd.spawned) == 1
