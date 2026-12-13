"""The drivers' systemd units (REQUIREMENTS.md › Installation and running › Drivers › Systemd units):
user units install.sh registers, system units install-host.sh registers with --checkout DIR, and
the polkit rule beside them; through the unit files they write and the systemctl calls they make."""
import os
import shlex

import pytest
from support.harness import REPO

from acceptance.installers import B, ME, SYSTEM_PATH, calls, drivers, file_hosts, systemd_value

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")

ORC = "claude-sandbox-orchestrator.service"
# Characters systemd would read otherwise, written as they are: a $ (a variable elsewhere), a %
# (a specifier), a quote, a backslash, a space.
ODD = '/opt/odd $HOME/%h/"q"/back\\slash/sp ace'


def no_systemd_user_session(host):
    """systemd runs, but systemctl --user does not answer (no user session); no system units."""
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

def other_checkouts(host):
    """a.service as another checkout registered it, with a's flag in a drop-in."""
    unit = host.user_units() / "a.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=/elsewhere/drivers/a/serve.sh\n")
    (dropins := host.user_units() / "a.service.d").mkdir()
    (dropins / "a-opt.conf").write_text("[Service]\nExecStart=\nExecStart=/elsewhere/drivers/a/serve.sh --opt v\n")
    host.stub("systemctl", 'case "$1" in cat) exit 1 ;; esac\n')
    return unit, dropins / "a-opt.conf"


def test_inst_70_inst_71_a_unit_of_another_checkout_is_pointed_at_this_one_and_restarted(host):
    """INST-70: its command (and its drop-in's) now this checkout's; INST-71: restarted."""
    unit, dropin = other_checkouts(host)
    root = drivers(host)
    done = host.install("--a-opt", "v", root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"ExecStart={root}/drivers/a/serve.sh" in unit.read_text().splitlines()
    assert "/elsewhere" not in dropin.read_text()
    assert "systemctl --user restart a.service" in done.log


def test_inst_71_a_unit_install_sh_runs_in_is_not_restarted_by_it(host):
    """INST-71: the web UI's Update and restart runs install.sh in its unit, and restarts it itself."""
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


# --- INST-72 ---------------------------------------------------------------------------------------

def test_inst_72_a_system_unit_is_left_and_a_user_unit_beside_it_disabled_removed_and_said(host):
    """INST-72."""
    user_unit = host.user_units() / "b.service"
    user_unit.parent.mkdir(parents=True)
    user_unit.write_text("[Service]\nExecStart=/x/drivers/b/b.sh\n")
    host.stub("systemctl", 'case "$1 $2" in "cat b.service") exit 0 ;; "--user cat") [ -e "$HOME/.config/systemd/user/$3" ] ;; cat*) exit 1 ;; esac\n')
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "systemctl --user disable --now b.service" in done.log and not user_unit.exists()
    assert "b.service" in done.stderr + done.stdout and "disabled" in done.stderr + done.stdout
    assert [c for c in done.log if c.startswith("systemctl") and "b.service" in c and "--user" not in c
            and not c.startswith("systemctl cat")] == []


# --- INST-73, INST-74, INST-75 ---------------------------------------------------------------------

def test_inst_73_no_user_session_for_a_unit_that_may_be_a_system_one_stops_naming_install_host_with_the_checkout(host):
    """INST-73."""
    no_systemd_user_session(host)
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode != 0
    assert f"sudo {shlex.join([str(root / 'install-host.sh'), '--user', ME, '--checkout', str(root)])}" in done.stderr


def test_inst_74_no_user_session_for_a_unit_that_may_not_be_a_system_one_is_said_and_the_run_goes_on(host):
    """INST-74."""
    no_systemd_user_session(host)
    root = drivers(host, b={})
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "a.service not registered" in done.stderr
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


# --- INST-77, INST-84, INST-86, INST-87 ------------------------------------------------------------

def test_inst_77_install_host_registers_each_system_unit_running_its_command_in_dir_as_name(host, tmp_path):
    """INST-77: a DIR with a space in its path stays one argument."""
    host.root()
    copy = drivers(host, name="root-copy")
    checkout = drivers(host, name="svc checkout")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = (host.units / "b.service").read_text().splitlines()
    assert "User=svc" in lines
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert systemd_value(start, "ExecStart") == f"{checkout}/drivers/b/b.sh"
    assert "systemctl enable --now b.service" in done.log


def test_inst_84_a_system_unit_gets_names_local_bin_then_the_system_path_as_it_is(host, tmp_path):
    """INST-84: NAME's home, with a $, a %, a quote, a backslash and a space in it."""
    host.root()
    home = tmp_path / 'svc $HOME %h "q" back\\slash'
    home.mkdir()
    host.stub("getent", f'[ "$1 $2" = "passwd svc" ] && printf "%s\\n" {shlex.quote(f"svc:x:1001:1001::{home}:/bin/sh")}\n')
    copy = drivers(host, name="root-copy")
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    [line] = [it for it in (host.units / "b.service").read_text().splitlines() if it.startswith("Environment=")]
    assert systemd_value(line, "Environment") == f"PATH={home}/.local/bin:{SYSTEM_PATH}"


@pytest.mark.parametrize("entry", ["svc:x:1001:1001::", ""], ids=["an empty home field", "no passwd entry"])
def test_inst_86_inst_87_name_without_a_home_gets_the_system_path_alone_and_a_warning(host, entry):
    """INST-86: the system directories alone, and the run goes on; INST-87: a warning that NAME has
    no home directory, so the units will not find commands in ~/.local/bin (uv)."""
    host.root()
    host.stub("getent", f'[ -n "{entry}" ] && echo "{entry}:/bin/sh"\n[ -n "{entry}" ]\n')
    copy = drivers(host, name="root-copy")
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    [line] = [it for it in (host.units / "b.service").read_text().splitlines() if it.startswith("Environment=")]
    assert systemd_value(line, "Environment") == f"PATH={SYSTEM_PATH}"
    assert "no home directory" in done.stderr and "~/.local/bin" in done.stderr and "uv" in done.stderr


# --- INST-78 ---------------------------------------------------------------------------------------

def no_checkout(tmp_path):
    (d := tmp_path / "elsewhere").mkdir()
    return d


def without_the_units_command(tmp_path):
    checkout = tmp_path / "old"
    (checkout / "drivers").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    return checkout


@pytest.mark.parametrize("make", [no_checkout, without_the_units_command], ids=["no checkout", "without a unit's command"])
def test_inst_78_a_checkout_that_is_none_stops_install_host_before_changing_anything(host, tmp_path, make):
    """INST-78."""
    host.root()
    host.cache("2GB")
    before = file_hosts(host)
    done = host.install_host("--checkout", make(tmp_path))
    assert done.returncode != 0 and done.stderr.strip()
    assert [c for c in done.log if not c.startswith(("id ", "getent"))] == [] and file_hosts(host) == before


def test_inst_78_without_python3_the_packages_come_first_then_the_checkout_is_checked(host, tmp_path):
    """INST-78: no python3: its packages first, `--checkout DIR` checked right after, before
    anything else changes."""
    host.root()
    host.cache("2GB")
    real = os.readlink(host.system / "python3")
    host.without("python3")
    host.stub("apt-get", f'[ "$1" = install ] && ln -sf "{real}" "{host.stubs}/python3"\nexit 0\n')
    before = file_hosts(host)
    done = host.install_host("--checkout", without_the_units_command(tmp_path))
    assert done.returncode != 0 and "drivers/orchestrator/serve.sh" in done.stderr
    assert [c for c in done.log if not c.startswith(("id ", "getent"))] == ["apt-get update -q", "apt-get install -y python3"]
    assert file_hosts(host) == before


# --- INST-79, INST-80 ------------------------------------------------------------------------------

def test_inst_79_a_user_unit_beside_a_system_unit_is_said_naming_install_sh(host):
    """INST-79: and left be (install-host.sh touches no home directory)."""
    host.root()
    (user_units := host.svc_home / ".config/systemd/user").mkdir(parents=True)
    (user_units / ORC).write_text(kept := "[Service]\nExecStart=/x\n")
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    assert ORC in done.stderr and "./install.sh" in done.stderr and "svc" in done.stderr
    assert (user_units / ORC).read_text() == kept


def test_inst_80_without_systemd_install_host_registers_no_unit_and_names_each_command(host):
    """INST-80."""
    host.root()
    host.systemd.rmdir()
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{REPO}/drivers/orchestrator/serve.sh" in done.stderr
    assert not (host.units / ORC).exists() and calls(done, "systemctl enable") == []


# --- INST-96, INST-98 ------------------------------------------------------------------------------

def test_inst_96_install_host_writes_a_polkit_rule_letting_name_restart_its_system_units(host):
    """INST-96 (what the rule allows: SECURITY.md's INST-97)."""
    host.root()
    assert host.install_host().returncode == 0 and list(host.polkit.iterdir()) == []
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    [rule] = list(host.polkit.iterdir())
    text = rule.read_text()
    assert rule.name.endswith(".rules") and '"svc"' in text and ORC in text and "restart" in text


def test_inst_98_without_polkits_rules_d_install_host_warns_naming_the_restart_command(host):
    """INST-98."""
    host.root()
    host.polkit.rmdir()
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not host.polkit.exists()
    assert "svc cannot restart" in done.stderr and f"sudo systemctl restart {ORC}" in done.stderr


# --- the system unit of a driver install-host.sh's copy declares --------------------------------------

def test_inst_77_only_units_marked_system_become_system_units(host):
    """INST-77: b's unit, `system`; a's, not."""
    host.root()
    copy = drivers(host, b={**B}, name="root-copy")
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0
    assert (host.units / "b.service").exists() and not (host.units / "a.service").exists()
