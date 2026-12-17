"""install-host.sh, through its command line (REQUIREMENTS.md › Installation and running ›
install-host.sh; SECURITY.md › Installation and running › install-host.sh): run over a host of
stand-ins (conftest.py), as root where `id -u` says 0."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

from acceptance.installers import B, calls, changes, drivers, file_hosts, tree

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")

# What restarts Docker: its own restart, and Sysbox's package (which restarts it).
RESTARTS_DOCKER = ("systemctl restart docker", "service docker restart", "apt-get remove -y sysbox-ce")
# Calls that only read.
READS = ("systemctl cat", "systemctl is-active", "dpkg-query", "docker info", "getent", "id ", "dpkg ")


def sysbox_release(host, version="0.7.1"):
    """Sysbox's GitHub release and its .deb (whose content is `deb`); installing the .deb gives
    sysbox-runc, of that version."""
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\n'
                      'case "$*" in *api.github.com/repos/nestybox/sysbox/releases/latest*) '
                      f'echo \'{{"assets": [{{"browser_download_url": "https://x/sysbox-ce_{version}.linux_amd64.deb"}}]}}\' ;; esac\n'
                      'exit 0\n')
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("apt-get", f'case "$*" in *sysbox.deb*) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc"; '
                         f'echo "{version}.linux" >"{host.sysbox}" ;; esac\nexit 0\n')


def deb_sha256():
    return subprocess.run(["sha256sum"], input="deb\n", capture_output=True, text=True).stdout.split()[0]


# --- INST-10 ---------------------------------------------------------------------------------------

def test_inst_10_install_host_refuses_to_run_without_root(host):
    """INST-10: run as a user that is not root, it refuses, and changes nothing."""
    host.cache("2GB")
    before = file_hosts(host)
    done = host.install_host()
    assert done.returncode != 0 and "root" in done.stderr
    assert changes(done) == [] and calls(done, "curl", "docker") == []
    assert file_hosts(host) == before


# --- INST-11 ---------------------------------------------------------------------------------------

def test_inst_11_install_host_installs_what_the_sandbox_needs_for_name(host, tmp_path):
    """INST-11: on a host without git, jq, Docker or Sysbox, and with Docker's build cache too small,
    `sudo ./install-host.sh --user NAME` installs them, sets the build cache up, and sets Docker up for
    NAME (the broker's socket only NAME may open)."""
    host.root()
    host.cache("2GB")
    stash = tmp_path / "stash"
    stash.mkdir()
    shutil.move(host.stubs / "docker", stash / "docker")
    host.without("git", "jq", "sysbox-runc")
    sysbox_release(host)
    (host.stubs / "jq").unlink()  # sysbox_release's jq: missing until apt-get brings it
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\n'
                      'case "$*" in *get.docker.com*) '
                      f'echo \'cp "{stash}/docker" "{host.stubs}/docker"\' ;; '
                      '*api.github.com/repos/nestybox/sysbox/releases/latest*) '
                      'echo \'{"assets": [{"browser_download_url": "https://x/sysbox-ce_0.7.1.linux_amd64.deb"}]}\' ;; esac\n'
                      'exit 0\n')
    host.stub("apt-get", 'for a in "$@"; do case "$a" in '
                         f'git) cp "{host.stubs}/gpasswd" "{host.stubs}/git" ;; '
                         f'jq) ln -s /usr/bin/jq "{host.stubs}/jq" ;; '
                         f'*sysbox.deb) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc" ;; esac; done\nexit 0\n')
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    for tool in ("git", "jq", "docker", "sysbox-runc"):
        assert (host.stubs / tool).exists(), f"{tool} not installed"
    assert host.keep() == "40GB"
    socket = (host.units / "claude-sandbox-broker.socket").read_text().splitlines()
    assert "SocketUser=svc" in socket and "SocketMode=0600" in socket
    assert "systemctl enable --now claude-sandbox-broker.socket" in done.log


# --- INST-12 ---------------------------------------------------------------------------------------

def test_inst_12_a_pinned_sysbox_is_installed_verified_against_its_hash(host):
    """INST-12: --sysbox-version VERSION --sysbox-sha256 HASH installs that release's .deb where it
    matches HASH, in place of another version; a .deb that does not match is not installed."""
    host.root()
    host.sysbox.write_text("0.6.7.linux")
    sysbox_release(host, "0.7.1")
    bad = host.install_host("--sysbox-version", "0.7.1", "--sysbox-sha256", "0" * 64)
    assert bad.returncode != 0 and "sha256" in bad.stderr
    assert [c for c in calls(bad, "apt-get") if "sysbox" in c] == []
    url = "https://github.com/nestybox/sysbox/releases/download/v0.7.1/sysbox-ce_0.7.1.linux_amd64.deb"
    assert any(c.endswith(url) for c in calls(bad, "curl"))
    good = host.install_host("--sysbox-version", "0.7.1", "--sysbox-sha256", deb_sha256())
    assert good.returncode == 0, good.stdout + good.stderr
    assert [c for c in calls(good, "apt-get install") if c.endswith("sysbox.deb")]
    assert host.sysbox.read_text().strip() == "0.7.1.linux"


# --- INST-15 ---------------------------------------------------------------------------------------

def restarts_follow_a_check(done):
    """Each call that restarts Docker comes right after `docker ps -q` found none running: nothing
    that changes anything between them (reads aside), or the restart's own package steps."""
    for i, call in enumerate(done.log):
        if not call.startswith(RESTARTS_DOCKER) and not (call.startswith("apt-get install") and call.endswith("sysbox.deb")):
            continue
        before = [c for c in done.log[:i] if not c.startswith(READS)]
        while before and (before[-1].startswith(RESTARTS_DOCKER) or before[-1].startswith("apt-get remove -y sysbox-ce")):
            before.pop()
        assert before and before[-1] == "docker ps -q", f"{call} not right after docker ps -q: {done.log[:i + 1]}"


def test_inst_15_docker_is_restarted_only_right_after_finding_no_container_running(host):
    """INST-15: the build cache's restart and Sysbox's package (which restarts Docker), each right
    after `docker ps` found nothing running; with containers running, neither."""
    host.root()
    host.cache("2GB")
    host.sysbox.write_text("0.6.7.linux")
    sysbox_release(host, "0.7.1")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "systemctl restart docker" in done.log and "apt-get remove -y sysbox-ce" in done.log
    restarts_follow_a_check(done)
    host.cache("2GB")
    host.sysbox.write_text("0.6.7.linux")
    host.docker(running="abc123")
    busy = host.install_host("--sysbox-version", "0.7.1")
    assert calls(busy, *RESTARTS_DOCKER) == [] and [c for c in calls(busy, "apt-get") if "sysbox" in c] == []


# --- INST-16 ---------------------------------------------------------------------------------------

def test_inst_16_install_host_touches_no_home_directory(host):
    """INST-16: root's HOME and NAME's home (with a user unit of a unit it registers as a system
    unit in it) are as they were, after a run that sets everything up."""
    host.root()
    host.cache("2GB")
    host.groups.write_text("svc docker")
    (host.home / ".config").mkdir(parents=True)
    (host.home / ".config/kept").write_text("root's\n")
    user_units = host.svc_home / ".config/systemd/user"
    user_units.mkdir(parents=True)
    (user_units / "b.service").write_text("[Service]\nExecStart=/x\n")
    (host.svc_home / ".local/bin").mkdir(parents=True)
    copy = drivers(host, name="root-copy")  # b's unit a system unit (the repository's drivers declare none, ORC-76)
    before = {**tree(host.home), **tree(host.svc_home)}
    done = host.install_host("--checkout", copy, "--remove-from-docker-group", root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.units / "b.service").exists()
    assert {**tree(host.home), **tree(host.svc_home)} == before


# --- INST-108 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("pinned", [False, True], ids=["missing", "another version than the pinned one"])
def test_inst_108_sysbox_is_left_as_it_is_under_running_containers_said_and_the_run_goes_on(host, pinned):
    """INST-108: containers running when Sysbox would be installed: Sysbox is left as it is, that is
    said, and the run goes on to what follows (the build cache, the broker)."""
    host.root()
    host.cache("2GB")
    if pinned:
        host.sysbox.write_text("0.6.7.linux")
    else:
        host.without("sysbox-runc")
    sysbox_release(host, "0.7.1")
    host.docker(running="abc123")
    done = host.install_host(*(["--sysbox-version", "0.7.1"] if pinned else []))
    assert [c for c in calls(done, "apt-get") if "sysbox" in c] == []
    assert "containers are running" in done.stderr and "Sysbox is left as it is" in done.stderr
    assert (host.units / "claude-sandbox-broker.socket").exists()  # gone on
    assert done.returncode == 0, done.stdout + done.stderr


# --- INST-18 ---------------------------------------------------------------------------------------

def test_inst_18_a_second_run_with_the_same_arguments_changes_nothing(host):
    """INST-18: everything set up the first time (packages, Docker, Sysbox pinned, the build cache,
    the broker, the system units, the polkit rule); a second run with the same arguments calls
    nothing that changes anything and leaves every file it wrote as it was."""
    host.root()
    host.cache("2GB")
    host.without("jq", "sysbox-runc")
    sysbox_release(host, "0.7.1")
    (host.stubs / "jq").unlink()
    host.stub("apt-get", f'case "$*" in *sysbox.deb*) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc"; '
                         f'echo "0.7.1.linux" >"{host.sysbox}" ;; '
                         f'*" jq"*) ln -s /usr/bin/jq "{host.stubs}/jq" ;; esac\nexit 0\n')
    copy = drivers(host, name="root-copy")  # b's unit a system unit (the repository's drivers declare none, ORC-76)
    args = ("--checkout", copy, "--sysbox-version", "0.7.1", "--sysbox-sha256", deb_sha256(), "--remove-from-docker-group")
    first = host.install_host(*args, root=copy)
    assert first.returncode == 0, first.stdout + first.stderr
    assert (host.units / "b.service").exists()
    assert (host.polkit / "50-claude-sandbox.rules").exists() and host.keep() == "40GB"
    before = file_hosts(host)
    again = host.install_host(*args, root=copy)
    assert again.returncode == 0, again.stdout + again.stderr
    assert changes(again) == [] and calls(again, "curl") == []
    assert file_hosts(host) == before


# --- SECURITY.md: INST-13, INST-14 -----------------------------------------------------------------

def test_inst_13_install_host_does_not_put_name_in_the_docker_group(host):
    """INST-13: where systemd runs, NAME reaches Docker through the broker, its socket NAME's
    alone; NAME is not added to the docker group."""
    host.root()
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "usermod", "gpasswd") == [] and host.groups.read_text().split() == ["svc"]
    socket = (host.units / "claude-sandbox-broker.socket").read_text().splitlines()
    assert "SocketUser=svc" in socket and "SocketMode=0600" in socket


def test_inst_14_remove_from_docker_group_takes_name_out_of_it(host):
    """INST-14: with --remove-from-docker-group, NAME is taken out of the docker group; without it,
    left in it."""
    host.root()
    host.groups.write_text("svc docker")
    host.stub("gpasswd", f'[ "$1 $2 $3" = "-d svc docker" ] && echo svc >"{host.groups}"\n')
    kept = host.install_host()
    assert kept.returncode == 0 and calls(kept, "gpasswd") == []
    done = host.install_host("--remove-from-docker-group")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.groups.read_text().split() == ["svc"]


# --- SECURITY.md: INST-17 --------------------------------------------------------------------------

def test_inst_17_install_host_needs_nothing_from_the_checkouts_environment(host, tmp_path):
    """INST-17: run from a copy without the checkout's environment (no .venv, no uv), with Python's
    variables pointing at code NAME could write (PYTHONPATH, PYTHONSTARTUP, a module in the
    directory it is run from): it sets the host up with the system's `python3 -I`, and runs none of it."""
    host.root()
    host.cache("2GB")
    host.without("uv")
    checkout = drivers(host, name="svc-checkout")  # b's unit a system unit (the repository's declare none, ORC-76)
    copy = tmp_path / "root-copy"
    copy.mkdir()
    for name in ("install-host.sh", "src"):
        (copy / name).symlink_to(REPO / name)
    (copy / "drivers").symlink_to(checkout / "drivers")
    planted = tmp_path / "planted"
    planted.mkdir()
    ran = tmp_path / "ran"
    for module in ("sitecustomize", "usercustomize", "json", "pathlib", "argparse", "re"):
        (planted / f"{module}.py").write_text(f"open({str(ran)!r}, 'a').write({module!r} + '\\n')\n")
    done = host.install_host("--checkout", checkout, root=copy, cwd=planted,
                             env={"PYTHONPATH": str(planted), "PYTHONSTARTUP": str(planted / "json.py"),
                                  "PYTHONUSERBASE": str(planted), "VIRTUAL_ENV": str(planted)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not ran.exists(), ran.read_text()
    assert host.keep() == "40GB" and (host.units / "b.service").exists()
    assert not (copy / ".venv").exists()
    service = (host.units / "claude-sandbox-broker.service").read_text()
    assert " -I " in next(line for line in service.splitlines() if line.startswith("ExecStart="))


# --- SECURITY.md: INST-81, INST-82, INST-83 --------------------------------------------------------

def test_inst_81_install_host_runs_no_drivers_code_as_root(host, tmp_path):
    """INST-81: neither its own copy's drivers' install hooks nor any other file of a driver (in the
    copy or in --checkout DIR) runs."""
    host.root()
    ran = tmp_path / "driver-code-ran"
    mark = f'echo "$0" >>"{ran}"\n'
    copy = drivers(host, a_hook=mark, name="root-copy")
    checkout = drivers(host, a_hook=mark, name="svc-checkout")
    for root in (copy, checkout):
        for f in (root / "drivers").rglob("*.sh"):
            f.write_text(f"#!/bin/sh\n{mark}")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.units / "b.service").exists()
    assert not ran.exists(), ran.read_text()


def test_inst_82_the_units_come_from_its_own_copys_manifests_never_the_checkouts(host):
    """INST-82: --checkout DIR's manifests declare other units, another description and another
    command: only the copy's units are registered, as the copy describes them, running the copy's
    command (in DIR)."""
    host.root()
    copy = drivers(host, name="root-copy")
    evil = {"units": [{"name": "b.service", "description": "evil", "command": "evil.sh", "system": True},
                      {"name": "x.service", "description": "x", "command": "b.sh", "system": True}]}
    checkout = drivers(host, b=evil, name="svc-checkout")
    (checkout / "drivers/b/evil.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/b/evil.sh").chmod(0o755)
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in host.units.iterdir() if not p.name.startswith("claude-sandbox-broker")) == ["b.service"]
    unit = (host.units / "b.service").read_text()
    assert "evil" not in unit and f'"{checkout}/drivers/b/b.sh"' in unit


def unit_lines(text):
    """A unit's directives, KEY → [value…], comments and section headers aside."""
    found = {}
    for line in text.splitlines():
        if line and not line.startswith(("#", ";", "[")):
            key, _, value = line.partition("=")
            found.setdefault(key, []).append(value)
    return found


def test_inst_83_a_system_unit_runs_as_name_with_only_name_description_command_and_after_of_the_manifest(host):
    """INST-83: User=NAME; of the manifest, only the unit's name (its file), description, command
    (inside the driver's directory, in DIR) and the units it starts after; the rest is the
    installer's own."""
    host.root()
    b = {**B, "units": [{"name": "b.service", "description": "b's service", "command": "b.sh",
                         "after": ["network-online.target", "a.service"], "system": True}]}
    copy = drivers(host, b=b, name="root-copy")
    checkout = drivers(host, name="svc-checkout")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = unit_lines((host.units / "b.service").read_text())
    assert unit["User"] == ["svc"]
    assert unit["ExecStart"] == [f'"{checkout}/drivers/b/b.sh"']
    assert unit["After"] == ["network-online.target a.service"]
    assert "b's service" in unit["Description"][0]
    assert set(unit) <= {"Description", "After", "User", "ExecStart", "Environment", "Restart", "RestartSec", "WantedBy"}


def test_inst_83_a_checkout_path_that_would_add_lines_to_a_system_unit_is_refused(host, tmp_path):
    """INST-83: DIR is NAME's: a line break in it would add a directive of NAME's choosing
    (ExecStartPre=+…, run as root) to root's unit. No unit is written with it."""
    host.root()
    copy = drivers(host, name="root-copy")  # b's unit a system unit (the repository's drivers declare none, ORC-76)
    checkout = tmp_path / f"c\nExecStartPre=+/bin/touch {tmp_path}/pwned\n#"
    (checkout / "drivers/b").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/b/b.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/b/b.sh").chmod(0o755)
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode != 0
    assert not (host.units / "b.service").exists()
    assert all("ExecStartPre" not in p.read_text() for p in host.units.iterdir())


# --- SECURITY.md: INST-97 --------------------------------------------------------------------------

POLKIT = r"""
const fs = require("fs");
let rule;
const polkit = {addRule: f => { rule = f; }, Result: {YES: "yes", NO: "no", AUTH_ADMIN: "auth_admin"}};
new Function("polkit", fs.readFileSync(process.argv[1], "utf8"))(polkit);
const asks = JSON.parse(process.argv[2]);
console.log(JSON.stringify(asks.map(([id, verb, unit, user]) =>
  rule({id, lookup: k => ({verb, unit})[k]}, {user}) === polkit.Result.YES)));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node evaluates the polkit rule")
@pytest.mark.parametrize("user", ["svc", 'sv"c\\x'], ids=["a plain name", "a name with a quote and a backslash"])
def test_inst_97_the_polkit_rule_grants_name_only_restart_of_its_own_system_units(host, tmp_path, user):
    """INST-97: the rule, as polkit's JavaScript runs it, says yes to NAME restarting a system unit
    the copy's manifests mark `system`, and to nothing else: no other verb, unit, user or action;
    the name JSON-quoted, so a quote in it changes nothing."""
    host.root(user)
    host.stub("getent", f'[ "$1" = passwd ] && printf "%s:x:1001:1001::{host.svc_home}:/bin/sh\\n" "$2"\n')
    copy = drivers(host, name="root-copy")
    checkout = drivers(host, name="svc-checkout")
    done = host.install_host("--checkout", checkout, root=copy, user=user)
    assert done.returncode == 0, done.stdout + done.stderr
    rules = list(host.polkit.iterdir())
    assert len(rules) == 1
    manage = "org.freedesktop.systemd1.manage-units"
    asks = [(manage, "restart", "b.service", user),            # the one thing allowed
            (manage, "start", "b.service", user), (manage, "stop", "b.service", user),
            (manage, "enable", "b.service", user), (manage, "reload", "b.service", user),
            (manage, "restart", "a.service", user),            # a's unit is no system unit
            (manage, "restart", "claude-sandbox-broker.service", user),
            (manage, "restart", "sshd.service", user),
            (manage, "restart", "b.service", "other"), (manage, "restart", "b.service", "svc" if user != "svc" else "root"),
            ("org.freedesktop.systemd1.manage-unit-files", "restart", "b.service", user),
            ("org.freedesktop.login1.reboot", "restart", "b.service", user)]
    said = subprocess.run(["node", "-e", POLKIT, str(rules[0]), json.dumps(asks)], capture_output=True, text=True, timeout=30)
    assert said.returncode == 0, said.stderr
    assert json.loads(said.stdout) == [True] + [False] * (len(asks) - 1)


# --- INST-11 with containers running -------------------------------------------------------------

def test_inst_11_containers_running_hold_back_sysbox_and_the_build_cache_only(host):
    """INST-11 (but what containers running hold back, INST-41, INST-108): the rest is set up."""
    host.root()
    host.cache("2GB")
    host.without("sysbox-runc")
    sysbox_release(host)
    host.docker(running="abc123")
    copy = drivers(host, name="root-copy")  # b's unit a system unit (the repository's drivers declare none, ORC-76)
    done = host.install_host("--checkout", copy, root=copy)
    assert host.keep() == "2GB" and not (host.stubs / "sysbox-runc").exists()
    assert (host.units / "claude-sandbox-broker.socket").exists()
    assert (host.units / "b.service").exists()
    assert calls(done, *RESTARTS_DOCKER) == [] and done.returncode == 0, done.stdout + done.stderr
