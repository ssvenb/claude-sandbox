"""install.sh as a dedicated host runs it after the privileged setup: a user with no root and no
sudo (#150). It installs nothing that needs root, never calls sudo past asking whether it may, and
says what is missing with the command an administrator should run."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="needs a user that is not root")

# What the test stands in for or takes away; every other command is the system's.
CONTROLLED = {"sudo", "git", "jq", "curl", "docker", "sysbox-runc", "uv", "apt-get", "dnf", "pacman", "zypper",
              "brew", "dpkg", "systemctl", "usermod", "service"}


@pytest.fixture
def install(tmp_path):
    system = tmp_path / "system"
    system.mkdir()
    for d in ("/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
        for name in os.listdir(d) if os.path.isdir(d) else []:
            if name not in CONTROLLED and not (system / name).exists() and os.access(f"{d}/{name}", os.X_OK):
                (system / name).symlink_to(f"{d}/{name}")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    log = tmp_path / "log"

    def stub(name, body=""):
        (stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n{body}')
        (stubs / name).chmod(0o755)
    # sudo refusing as it does for a user without it, without a terminal.
    stub("sudo", 'echo "sudo: a password is required" >&2\nexit 1\n')
    stub("apt-get")
    stub("usermod")
    stub("uv", '[ "$1" != --version ] || echo "uv 0.0.0"\n')
    for tool in ("git", "jq", "curl", "sysbox-runc"):
        stub(tool)
    stub("docker", 'case "$1 $2" in "info --format") echo "runc sysbox-runc" ;; "ps -q") ;; esac\n')
    daemon = tmp_path / "daemon.json"

    def run(gc_keep="40GB", missing=()):
        for tool in missing:
            (stubs / tool).unlink()
        daemon.write_text(json.dumps({"builder": {"gc": {"enabled": True, "defaultKeepStorage": gc_keep}}}))
        log.write_text("")
        env = {"HOME": str(tmp_path / "home"), "PATH": f"{stubs}:{system}", "DOCKER_DAEMON_JSON": str(daemon),
               "LANG": "C.UTF-8"}
        done = subprocess.run(["bash", REPO / "install.sh", "--yes", "--no-web", "--no-launchers"], env=env,
                              capture_output=True, text=True, timeout=120, check=False, stdin=subprocess.DEVNULL)
        done.log = log.read_text().splitlines()
        done.daemon = daemon.read_text()
        return done
    return run


def test_everything_present_installs_without_sudo(install):
    done = install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.log.count("sudo -n true") == 1 and not [c for c in done.log if c.startswith(("sudo ", "apt-get", "usermod"))
                                                        and c != "sudo -n true"]
    assert "Docker's build cache keeps 40GB or more" in done.stdout
    assert "uv sync" in "\n".join(done.log)


def test_a_small_build_cache_is_said_for_an_administrator_and_left_alone(install):
    done = install(gc_keep="2GB")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "have an administrator set" in done.stderr and "keeps only 2GB" in done.stderr
    assert json.loads(done.daemon)["builder"]["gc"]["defaultKeepStorage"] == "2GB"  # unchanged
    assert [c for c in done.log if c.startswith(("sudo ", "systemctl", "service"))] == ["sudo -n true"]


def test_what_is_missing_is_named_with_the_administrators_command(install):
    done = install(missing=("jq", "docker"))
    assert done.returncode == 1
    assert "jq is missing" in done.stderr and "Have an administrator install it: sudo apt-get install -y jq" in done.stderr
    assert "docker is missing" in done.stderr and "curl -fsSL https://get.docker.com | sudo sh" in done.stderr
    assert "Missing: jq docker. This user cannot install them (no root, no sudo)" in done.stderr
    # Nothing tried: no sudo past asking, no package manager, no usermod, not halfway into the install.
    assert [c for c in done.log if c.startswith(("sudo ", "apt-get", "usermod", "uv"))] == ["sudo -n true"]
    assert "Python environment" not in done.stdout
