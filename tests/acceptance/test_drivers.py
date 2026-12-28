"""The drivers as both installers install them (REQUIREMENTS.md › Installation and running ›
Drivers): what each driver's manifest declares, in a checkout of drivers of its own (a, b, and c
without a manifest; installers.drivers), and this repository's cli driver."""
import json
import os
import re

import pytest
from support.harness import REPO

from acceptance.installers import ME, A, B, calls, drivers, drivers_units, file_hosts

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")


# --- INST-57, INST-58 ------------------------------------------------------------------------------

def test_inst_57_inst_58_install_sh_installs_of_each_driver_what_its_manifest_declares_and_nothing_else(host):
    """INST-57: a's and b's launchers, and their hooks, and no user unit; INST-58: nothing of c, which has
    no manifest (not even its hook run)."""
    host.session()
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert {p.name: os.readlink(p) for p in host.bin().iterdir()} == {
        "a-cmd": f"{root}/drivers/a/run.sh", "b-cmd": f"{root}/drivers/b/b.sh"}
    assert drivers_units(host.user_units(), root) == [] and not calls(done, "systemctl --user enable", "systemctl --user start"), done.log
    assert sorted(c.split()[1] for c in calls(done, "hook ")) == ["a", "b"]


def test_inst_57_inst_58_install_host_installs_nothing_the_manifests_do_not_declare(host):
    """INST-57, INST-58: install-host.sh, from a copy with drivers a and b
    and c (no manifest): no unit of any of them, no hook run."""
    host.root()
    root = drivers(host)
    done = host.install_host(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in host.units.iterdir() if not p.name.startswith(("claude-sandbox-broker", "claude-sandbox-stack"))) == []
    assert calls(done, "hook ") == []


# --- INST-59 ---------------------------------------------------------------------------------------

BAD = [("{not json", "not valid JSON"),
       ({**A, "units": [{"name": "a.service", "command": "run.sh"}]}, "units"),
       ({**A, "launchers": "a-cmd"}, "launchers")]


@pytest.mark.parametrize("manifest, says", BAD, ids=["not JSON", "an unknown key", "a launcher list that is none"])
def test_inst_59_a_manifest_that_is_none_stops_install_sh_naming_it_before_changing_anything(host, manifest, says):
    """INST-59: install.sh."""
    root = drivers(host, a=manifest)
    done = host.install(root=root)
    assert done.returncode != 0 and "drivers/a/driver.json" in done.stderr and says in done.stderr
    assert done.log == [] and not host.home.exists()


@pytest.mark.parametrize("manifest, says", BAD, ids=["not JSON", "an unknown key", "a launcher list that is none"])
def test_inst_59_a_manifest_that_is_none_stops_install_host_naming_it_before_changing_anything(host, manifest, says):
    """INST-59: install-host.sh."""
    host.root()
    host.cache("2GB")
    before = file_hosts(host)
    root = drivers(host, a=manifest)
    done = host.install_host(root=root)
    assert done.returncode != 0 and "drivers/a/driver.json" in done.stderr and says in done.stderr
    assert [c for c in done.log if not c.startswith("id ")] == [] and file_hosts(host) == before


def test_inst_59_install_host_without_python3_installs_its_packages_then_checks_the_manifests(host):
    """INST-59: no python3 on the host: its packages first (python3 among them), the manifests
    right after, before anything else changes."""
    host.root()
    host.cache("2GB")
    real = os.readlink(host.system / "python3")
    host.without("python3")
    host.stub("apt-get", f'[ "$1" = install ] && ln -sf "{real}" "{host.stubs}/python3"\nexit 0\n')
    before = file_hosts(host)
    root = drivers(host, a="[")
    done = host.install_host(root=root)
    assert done.returncode != 0 and "drivers/a/driver.json" in done.stderr
    assert [c for c in done.log if not c.startswith("id ")] == ["apt-get update -q", "apt-get install -y python3"]
    assert file_hosts(host) == before


# --- INST-60, INST-61 ------------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, names", [
    ({**A, "launchers": [{"name": "b-cmd", "command": "run.sh"}]}, B, ("drivers/a/driver.json", "drivers/b/driver.json", "b-cmd")),
    (A, {**B, "flags": [{"name": "--a-opt", "help": "x"}]}, ("drivers/a/driver.json", "drivers/b/driver.json", "--a-opt")),
    (A, {**B, "flags": [{"name": "--dev", "help": "x"}]}, ("drivers/b/driver.json", "--dev", "install.sh")),
    (A, {**B, "flags": [{"name": "--skip", "value": "X", "help": "x"}]}, ("drivers/b/driver.json", "--skip", "install.sh")),
], ids=["a launcher", "a flag", "install.sh's --dev", "install.sh's --skip"])
def test_inst_60_two_drivers_declaring_one_thing_stop_install_sh_naming_both(host, a, b, names):
    """INST-60: the same launcher or flag in two drivers, or one of install.sh's own flags in
    a driver: an error naming both, before changing anything."""
    root = drivers(host, a=a, b=b)
    done = host.install(root=root)
    assert done.returncode != 0 and all(n in done.stderr for n in names), done.stderr
    assert done.log == [] and not host.home.exists()


@pytest.mark.parametrize("args", [["--zzz"], ["zzz"], ["--a-opt"], ["--b-switch=1"]],
                         ids=["an unknown flag", "a word", "a driver's flag without its value", "a switch with a value"])
def test_inst_61_an_argument_neither_install_sh_s_nor_a_drivers_stops_it_with_status_1(host, args):
    """INST-61."""
    root = drivers(host)
    done = host.install(*args, root=root)
    assert done.returncode == 1 and done.stderr.strip()
    assert done.log == [] and not host.home.exists()


# --- INST-62, INST-103 -----------------------------------------------------------------------------

def test_inst_62_help_lists_each_drivers_flag_with_its_driver_and_help(host):
    """INST-62."""
    root = drivers(host)
    done = host.run(root / "install.sh", "--help")
    assert done.returncode == 0
    lines = done.stdout.splitlines()
    for flag, driver, text in (("--a-opt", "a", "a's option"), ("--b-switch", "b", "b's switch")):
        named = [line for line in lines if line.split()[:1] == [flag]]
        assert len(named) == 1, done.stdout
        rest = named[0].replace(flag, "").replace(text, "")
        assert text in named[0] and re.search(rf"\b{driver}\b", rest), named[0]


def test_inst_62_help_lists_this_repositorys_web_drivers_flags(host):
    """INST-62: each flag of the web driver's (WEB-336, WEB-16, WEB-120, WEB-276), with its driver's name and the help its manifest gives."""
    done = host.run(REPO / "install.sh", "--help")
    assert done.returncode == 0
    lines = done.stdout.splitlines()
    for flag in ("--bind", "--port", "--allow-host", "--sign-in", "--sign-in-port", "--sign-in-domain", "--sign-in-flag", "--tls-cert", "--tls-key"):
        named = [line for line in lines if line.split()[:1] == [flag]]
        assert len(named) == 1 and re.search(r"\bweb\b", named[0]), f"INST-62: {flag}: {named}\n{done.stdout}"
    declared = {f["name"]: f.get("help") for f in json.loads((REPO / "drivers/web/driver.json").read_text())["flags"]}
    said = " ".join(done.stdout.split())
    assert not [flag for flag, text in declared.items() if not text or " ".join(text.split()) not in said], "INST-62: the manifest's help is not there"


def test_inst_103_help_changes_nothing(host):
    """INST-103: --help with arguments that would change something besides."""
    host.session()
    host.cache("2GB")
    root = drivers(host)
    (app := host.tmp / "app").mkdir()
    before = file_hosts(host)
    done = host.run(root / "install.sh", "--help", "--yes", "--dev", "--a-opt", "v", "--group", "g", "--project", app)
    assert done.returncode == 0 and "--a-opt" in done.stdout
    assert done.log == [] and not host.home.exists() and file_hosts(host) == before


# --- INST-63, INST-64 ------------------------------------------------------------------------------

def test_inst_63_each_launcher_is_linked_into_local_bin_at_this_checkouts_command(host):
    """INST-63: a link of the launcher's name in ~/.local/bin, to its command in this checkout; one
    an earlier checkout linked is pointed at this one."""
    host.session()
    host.bin().mkdir(parents=True)
    (host.bin() / "a-cmd").symlink_to("/elsewhere/drivers/a/run.sh")
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert os.readlink(host.bin() / "a-cmd") == f"{root}/drivers/a/run.sh"
    assert os.readlink(host.bin() / "b-cmd") == f"{root}/drivers/b/b.sh"


def test_inst_64_no_launchers_links_none(host):
    """INST-64."""
    host.session()
    root = drivers(host)
    done = host.install("--no-launchers", root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not host.bin().exists() or list(host.bin().iterdir()) == []
    assert calls(done, "hook a "), "the check itself: the driver is not installed"


# --- INST-65, INST-66, INST-67 ---------------------------------------------------------------------

def test_inst_65_a_hook_runs_as_name_after_the_environment_before_its_launchers(host):
    """INST-65."""
    host.session()
    root = drivers(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    [hook_a] = calls(done, "hook a ")
    assert hook_a.split()[2] == ME
    assert not hook_a.rstrip().endswith("linked")
    at = {p: next(i for i, c in enumerate(done.log) if c.startswith(p)) for p in ("uv sync", "hook a")}
    assert at["uv sync"] < at["hook a"] and (host.bin() / "a-cmd").is_symlink()


def test_inst_66_a_hook_gets_the_checkout_yes_dev_and_its_own_flags_alone(host):
    """INST-66."""
    host.session()
    root = drivers(host)
    done = host.install("--dev", "--a-opt", "x y", "--b-switch", root=root,
                        env={"DRIVER_FLAG_LEFT": "over", "DRIVER_FLAG_B_SWITCH": "inherited"})
    assert done.returncode == 0, done.stdout + done.stderr
    [hook_a] = calls(done, "hook a ")
    [hook_b] = calls(done, "hook b ")
    for hook in (hook_a, hook_b):
        assert f"SANDBOX={root} " in hook and "INSTALL_YES=1 " in hook and "INSTALL_DEV=1 " in hook
        assert "LEFT" not in hook
    assert "DRIVER_FLAG_A_OPT=x y " in hook_a and "B_SWITCH" not in hook_a
    assert "DRIVER_FLAG_B_SWITCH=1 " in hook_b and "A_OPT" not in hook_b
    plain = host.run(root / "install.sh")
    [hook_a] = calls(plain, "hook a ")
    assert "INSTALL_YES=0 " in hook_a and "INSTALL_DEV=0 " in hook_a


def test_inst_67_a_failing_hook_stops_install_sh_naming_its_driver_with_status_1(host):
    """INST-67."""
    host.session()
    root = drivers(host, a_hook="exit 3\n")
    done = host.install(root=root)
    assert done.returncode == 1 and ("the a driver" in done.stderr or "drivers/a/" in done.stderr), done.stderr
    assert not host.bin().exists() and "stack.up" not in host.stack.ops(), host.stack.ops()


# --- INST-76 ---------------------------------------------------------------------------------------

def test_inst_76_the_cli_driver_links_claude_sandbox_to_this_checkouts_run_sh(host):
    """INST-76: claude-sandbox, in ~/.local/bin, runs this checkout's run.sh."""
    host.session()
    done = host.install("--skip", "web", "--skip", "orchestrator")
    assert done.returncode == 0, done.stdout + done.stderr
    assert os.path.realpath(host.bin() / "claude-sandbox") == str((REPO / "run.sh").resolve())
