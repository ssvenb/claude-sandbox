"""install-host.sh, through its command line (REQUIREMENTS.md › Installation and running ›
install-host.sh; SECURITY.md › Installation and running › install-host.sh): run over a host of
stand-ins (conftest.py), as root where `id -u` says 0."""
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

from acceptance.installers import calls, changes, drivers, file_hosts, tree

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
    """INST-16: root's HOME and NAME's home (with a user unit of a driver in it) are as they were,
    after a run that sets everything up."""
    host.root()
    host.cache("2GB")
    host.groups.write_text("svc docker")
    (host.home / ".config").mkdir(parents=True)
    (host.home / ".config/kept").write_text("root's\n")
    user_units = host.svc_home / ".config/systemd/user"
    user_units.mkdir(parents=True)
    (user_units / "b.service").write_text("[Service]\nExecStart=/x\n")
    (host.svc_home / ".local/bin").mkdir(parents=True)
    copy = drivers(host, name="root-copy")
    before = {**tree(host.home), **tree(host.svc_home)}
    done = host.install_host("--remove-from-docker-group", root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.keep() == "40GB"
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
    the broker); a second run with the same arguments calls
    nothing that changes anything and leaves every file it wrote as it was."""
    host.root()
    host.cache("2GB")
    host.without("jq", "sysbox-runc")
    sysbox_release(host, "0.7.1")
    (host.stubs / "jq").unlink()
    host.stub("apt-get", f'case "$*" in *sysbox.deb*) cp "{host.stubs}/gpasswd" "{host.stubs}/sysbox-runc"; '
                         f'echo "0.7.1.linux" >"{host.sysbox}" ;; '
                         f'*" jq"*) ln -s /usr/bin/jq "{host.stubs}/jq" ;; esac\nexit 0\n')
    copy = drivers(host, name="root-copy")
    args = ("--sysbox-version", "0.7.1", "--sysbox-sha256", deb_sha256(), "--remove-from-docker-group")
    first = host.install_host(*args, root=copy)
    assert first.returncode == 0, first.stdout + first.stderr
    assert (host.units / "claude-sandbox-broker.socket").exists() and host.keep() == "40GB"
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
    checkout = drivers(host, name="svc-checkout")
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
    done = host.install_host(root=copy, cwd=planted,
                             env={"PYTHONPATH": str(planted), "PYTHONSTARTUP": str(planted / "json.py"),
                                  "PYTHONUSERBASE": str(planted), "VIRTUAL_ENV": str(planted)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not ran.exists(), ran.read_text()
    assert host.keep() == "40GB"
    assert not (copy / ".venv").exists()
    service = (host.units / "claude-sandbox-broker.service").read_text()
    assert " -I " in next(line for line in service.splitlines() if line.startswith("ExecStart="))


# --- SECURITY.md: INST-81 -------------------------------------------------------------------------

def test_inst_81_install_host_runs_no_drivers_code_as_root(host, tmp_path):
    """INST-81: none of its own copy's drivers' install hooks, nor any other file of a driver, runs."""
    host.root()
    ran = tmp_path / "driver-code-ran"
    mark = f'echo "$0" >>"{ran}"\n'
    copy = drivers(host, a_hook=mark, name="root-copy")
    for f in (copy / "drivers").rglob("*.sh"):
        f.write_text(f"#!/bin/sh\n{mark}")
    done = host.install_host(root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not ran.exists(), ran.read_text()


# --- INST-11 with containers running -------------------------------------------------------------

def test_inst_11_containers_running_hold_back_sysbox_and_the_build_cache_only(host):
    """INST-11 (but what containers running hold back, INST-41, INST-108): the rest is set up."""
    host.root()
    host.cache("2GB")
    host.without("sysbox-runc")
    sysbox_release(host)
    host.docker(running="abc123")
    done = host.install_host()
    assert host.keep() == "2GB" and not (host.stubs / "sysbox-runc").exists()
    assert (host.units / "claude-sandbox-broker.socket").exists()
    assert calls(done, *RESTARTS_DOCKER) == [] and done.returncode == 0, done.stdout + done.stderr
