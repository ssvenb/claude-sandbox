"""The drivers' systemd units (REQUIREMENTS.md › Installation and running › Drivers › Systemd units):
the user units install.sh registers; through the unit files they write and the systemctl calls they make."""
import json
import os

import pytest
from support.harness import REPO

from acceptance.installers import calls, drivers, systemd_value

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")

ORC = "claude-sandbox-orchestrator.service"
DELEGATION = "claude-sandbox-delegation.service"
# Characters systemd would read otherwise, written as they are: a $ (a variable elsewhere), a %
# (a specifier), a quote, a backslash, a space.
ODD = '/opt/odd $HOME/%h/"q"/back\\slash/sp ace'


def no_systemd_user_session(host):
    """systemd runs, but systemctl --user does not answer (no user session)."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')


def no_systemd(host):
    no_systemd_user_session(host)
    host.systemd.rmdir()


# --- INST-68, INST-69 ------------------------------------------------------------------------------

def test_inst_68_each_unit_is_a_user_unit_of_this_checkout_enabled_and_started(host):
    """INST-68."""
    host.session()
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    for unit, command in (("a.service", "a/serve.sh"), ("b.service", "b/b.sh")):
        lines = (host.user_units() / unit).read_text().splitlines()
        assert f"ExecStart={root}/drivers/{command}" in lines
        assert f"systemctl --user enable --now {unit}" in done.log


def test_inst_69_a_user_unit_gets_install_sh_s_path_each_character_as_it_is(host):
    """INST-69: the PATH install.sh runs with, as systemd reads the unit's Environment= line: a $, a
    %, a quote, a backslash and a space included."""
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:{ODD}"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    [line] = [it for it in (host.user_units() / "a.service").read_text().splitlines() if it.startswith("Environment=")]
    assert systemd_value(line, "Environment") == f"PATH={path}"


# --- INST-70, INST-71 ------------------------------------------------------------------------------

def other_checkouts(host, system_unit=False):
    """a.service as another checkout registered it, with a's flag in a drop-in; with `system_unit`, a
    system unit a.service is registered too (`systemctl cat a.service` finds it)."""
    unit = host.user_units() / "a.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=/elsewhere/drivers/a/serve.sh\n")
    (dropins := host.user_units() / "a.service.d").mkdir()
    (dropins / "a-opt.conf").write_text("[Service]\nExecStart=\nExecStart=/elsewhere/drivers/a/serve.sh --opt v\n")
    system = 'case "$1 $2" in "cat a.service") exit 0 ;; esac\n' if system_unit else ""
    host.session()  # root's part, and the services' stack, are there
    host.stub("systemctl", system + 'case "$1" in cat) exit 1 ;; esac\n')
    return unit, dropins / "a-opt.conf"


@pytest.mark.parametrize("system_unit", [False, True], ids=["no system unit", "a system unit of that name too"])
def test_inst_70_inst_71_a_unit_of_another_checkout_is_pointed_at_this_one_and_restarted(host, system_unit):
    """INST-70: its command (and its drop-in's) now this checkout's, whether or not a system unit of
    that name is registered; INST-71: restarted."""
    unit, dropin = other_checkouts(host, system_unit)
    root = drivers(host)
    done = host.install("--a-opt", "v", root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert unit.exists(), "INST-70: the user unit is gone, not pointed at this checkout"
    assert f"ExecStart={root}/drivers/a/serve.sh" in unit.read_text().splitlines()
    assert "/elsewhere" not in dropin.read_text()
    assert "systemctl --user restart a.service" in done.log


def test_inst_71_a_unit_install_sh_runs_in_is_not_restarted_by_it(host):
    """INST-71: install.sh run by a unit's own process, which its restart would end, leaves that unit running."""
    unit, _ = other_checkouts(host)
    (cgroup := host.tmp / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/a.service\n")
    root = drivers(host)
    done = host.install("--a-opt", "w", root=root, env={"INVOCATION_ID": "inv-1", "CLAUDE_SANDBOX_CGROUP": str(cgroup)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"ExecStart={root}/drivers/a/serve.sh" in unit.read_text().splitlines()
    assert calls(done, "systemctl --user restart a.service") == []


def test_inst_71_a_unit_whose_command_is_unchanged_is_not_restarted(host):
    """INST-71: restarted only where its command changes."""
    host.session()
    root = drivers(host)
    assert host.install("--a-opt", "v", root=root).returncode == 0
    done = host.install("--a-opt", "v", root=root)
    assert done.returncode == 0 and calls(done, "systemctl --user restart") == []


# --- INST-74, INST-75 ----------------------------------------------------------------------------

def test_inst_74_no_user_session_each_unit_is_said_not_registered_and_the_run_goes_on(host):
    """INST-74: every unit, whatever its driver declares (no unit stops the run any more)."""
    host.session()  # root's part, and the services' stack, are there
    no_systemd_user_session(host)
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "a.service not registered" in done.stderr and "b.service not registered" in done.stderr
    assert "install-host.sh" not in done.stdout + done.stderr
    assert "Done" in done.stdout  # gone on


def test_inst_75_where_systemd_does_not_run_each_unit_is_only_said_with_its_command(host):
    """INST-75: each unit said not registered, with the command to start it by hand; nothing
    registered, and the run goes on."""
    no_systemd(host)
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    for unit, command in (("a.service", "a/serve.sh"), ("b.service", "b/b.sh")):
        assert f"{unit} not registered; start {root}/drivers/{command}" in done.stderr
    assert not host.user_units().exists() or list(host.user_units().iterdir()) == []
    assert calls(done, "systemctl --user enable", "systemctl --user daemon-reload") == []


def test_inst_75_where_systemd_does_not_run_a_unit_not_repointed_is_left_as_it_is(host):
    """INST-75: a user unit file of this checkout's command, without systemd: left, only said."""
    no_systemd(host)
    root = drivers(host)
    host.user_units().mkdir(parents=True)
    (host.user_units() / "b.service").write_text(kept := f"[Service]\nExecStart={root}/drivers/b/b.sh\nX=mine\n")
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.user_units() / "b.service").read_text() == kept
    assert f"b.service not registered; start {root}/drivers/b/b.sh" in done.stderr


# --- ORC-76, ORC-58: the orchestrator driver's and the delegation service's units, user units alone ---

def test_ORC_76_the_orchestrator_driver_declares_its_user_unit_running_serve_sh():
    """ORC-76: drivers/orchestrator/driver.json declares claude-sandbox-orchestrator.service, running
    serve.sh (one process per user, under systemd's user manager), and no other unit: the delegation
    service's is its own manifest's (ORC-58, SVC-02)."""
    units = json.loads((REPO / "drivers/orchestrator/driver.json").read_text())["units"]
    assert [(u.get("name"), u.get("command")) for u in units] == [(ORC, "serve.sh")], units


def test_ORC_76_ORC_58_install_host_registers_no_system_unit_of_the_two(host):
    """ORC-76, ORC-58: `sudo ./install-host.sh --user NAME` from the repository registers no
    system unit of the orchestrator driver's or the delegation service's."""
    host.root()
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    for unit in (ORC, DELEGATION):
        assert not (host.units / unit).exists(), f"{unit} registered as a system unit"
        assert [c for c in done.log if c.startswith("systemctl") and unit in c and "disable" not in c] == [], done.log
