"""install-host.sh and install.sh (#151): the machine-wide setup as root, and the per-user install
without root, which never calls sudo but to run install-host.sh where sudo works without asking.
Every command either touches is stood in for, so nothing here changes the machine."""
import json
import os
import subprocess

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="needs a user that is not root")

# What the tests stand in for or take away; every other command is the system's.
CONTROLLED = {"sudo", "git", "jq", "curl", "docker", "sysbox-runc", "uv", "apt-get", "dnf", "pacman", "zypper",
              "brew", "dpkg", "systemctl", "usermod", "service", "id"}
ME = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
HOST_CMD = f"{REPO}/install-host.sh --user {ME}"


class Host:
    """A host of stand-ins: `stub` writes one, logging each call; `run` runs a script over them."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.system = tmp_path / "system"
        self.system.mkdir()
        for d in ("/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
            for name in os.listdir(d) if os.path.isdir(d) else []:
                if name not in CONTROLLED and not (self.system / name).exists() and os.access(f"{d}/{name}", os.X_OK):
                    (self.system / name).symlink_to(f"{d}/{name}")
        (self.system / "id").symlink_to(subprocess.run(["sh", "-c", "command -v id"], capture_output=True,
                                                       text=True, check=True).stdout.strip())  # root() stands in
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        self.logfile = tmp_path / "log"
        self.daemon = tmp_path / "daemon.json"
        self.groups = tmp_path / "groups"  # the service user's groups, as `id -nG` says them
        self.groups.write_text("svc")
        for tool in ("git", "jq", "curl", "sysbox-runc", "usermod", "apt-get", "dpkg"):
            self.stub(tool)
        self.stub("usermod", f'echo "svc docker" >"{self.groups}"\n')
        self.stub("dpkg", 'echo amd64\n')
        self.docker()
        self.stub("systemctl", '[ "$1" = cat ] && exit 0\n')
        self.stub("uv", '[ "$1" != --version ] || echo "uv 0.0.0"\n')
        # sudo refusing as it does for a user without it, without a terminal.
        self.stub("sudo", 'echo "sudo: a password is required" >&2\nexit 1\n')
        self.cache("40GB")

    def stub(self, name, body=""):
        (self.stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{self.logfile}"\n{body}')
        (self.stubs / name).chmod(0o755)

    def docker(self, running=""):
        self.stub("docker", 'case "$1 $2" in "info --format") echo "runc sysbox-runc" ;;'
                            f' "ps -q") printf "%s" "{running}" ;; esac\n')

    def root(self):
        """`id` as root sees itself, with a service user `svc`."""
        self.stub("id", f'case "$1" in -u) echo 0 ;; -un) echo root ;; -nG) cat "{self.groups}" ;;'
                        ' svc) echo "uid=1001(svc)" ;; *) exit 1 ;; esac\n')

    def cache(self, keep):
        self.daemon.write_text(json.dumps({"builder": {"gc": {"enabled": True, "defaultKeepStorage": keep}}}))

    def run(self, *args, missing=()):
        for tool in missing:
            (self.stubs / tool).unlink()
        self.logfile.write_text("")
        env = {"HOME": str(self.tmp / "home"), "PATH": f"{self.stubs}:{self.system}",
               "DOCKER_DAEMON_JSON": str(self.daemon), "LANG": "C.UTF-8"}
        done = subprocess.run(["bash", *map(str, args)], env=env, capture_output=True, text=True, timeout=120,
                              check=False, stdin=subprocess.DEVNULL)
        done.log = self.logfile.read_text().splitlines()
        done.keep = json.loads(self.daemon.read_text())["builder"]["gc"]["defaultKeepStorage"]
        return done

    def install(self, *args, missing=()):
        return self.run(REPO / "install.sh", "--yes", "--no-web", "--no-launchers", *args, missing=missing)

    def install_host(self, *args):
        return self.run(REPO / "install-host.sh", "--user", "svc", *args)


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def calls(done, *prefixes):
    return [c for c in done.log if c.startswith(prefixes)]


# --- install-host.sh ---------------------------------------------------------------------------

def test_install_host_refuses_to_run_without_root(host):
    host.cache("2GB")
    done = host.install_host()
    assert done.returncode == 1 and "install-host.sh needs root" in done.stderr
    assert done.log == [] and done.keep == "2GB"


def test_install_host_sets_the_host_up_once_and_a_second_run_changes_nothing(host):
    host.root()
    host.cache("2GB")
    (host.stubs / "jq").unlink()
    host.stub("apt-get", f'[ "$1" = install ] && cp "{host.stubs}/git" "{host.stubs}/jq"\nexit 0\n')
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "apt-get install") == ["apt-get install -y jq"]
    assert calls(done, "usermod") == ["usermod -aG docker svc"]
    assert done.keep == "40GB" and calls(done, "systemctl restart") == ["systemctl restart docker"]
    again = host.install_host()
    assert again.returncode == 0, again.stdout + again.stderr
    assert calls(again, "apt-get", "usermod", "systemctl restart", "curl") == []
    assert "Docker's build cache keeps 40GB or more" in again.stdout


def test_install_host_never_restarts_docker_under_running_containers(host):
    host.root()
    host.cache("2GB")
    host.docker(running="abc123")
    done = host.install_host()
    assert done.returncode == 0
    assert "containers are running" in done.stderr and "Docker's build cache is not set" in done.stderr
    assert done.keep == "2GB" and calls(done, "systemctl restart", "service") == []


def test_install_host_installs_a_pinned_sysbox_only_with_its_checksum(host):
    host.root()
    (host.stubs / "sysbox-runc").unlink()
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    done = host.install_host("--sysbox-version", "0.6.7", "--sysbox-sha256", "0" * 64)
    assert done.returncode == 1 and "does not match --sysbox-sha256" in done.stderr
    url = "https://github.com/nestybox/sysbox/releases/download/v0.6.7/sysbox-ce_0.6.7-0.linux_amd64.deb"
    assert any(c.endswith(url) for c in calls(done, "curl")) and calls(done, "apt-get install") == []
    good = subprocess.run(["sha256sum"], input="deb\n", capture_output=True, text=True).stdout.split()[0]
    done = host.install_host("--sysbox-version", "0.6.7", "--sysbox-sha256", good)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls(done, "apt-get install") if c.endswith("/sysbox.deb")]


# --- install.sh --------------------------------------------------------------------------------

def test_with_the_host_ready_it_installs_without_calling_sudo(host):
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "sudo", "apt-get", "usermod", "systemctl") == []
    assert "uv sync" in "\n".join(done.log)


def test_what_is_missing_is_named_with_the_install_host_command(host):
    done = host.install(missing=("jq", "docker"))
    assert done.returncode == 1
    assert "jq is missing" in done.stderr and "docker is missing" in done.stderr
    assert "Missing: jq docker" in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    # Nothing tried: sudo only asked whether it works, no package manager, not halfway into the install.
    assert calls(done, "sudo", "apt-get", "usermod", "uv") == ["sudo -n true"]
    assert "Python environment" not in done.stdout


def test_a_small_build_cache_is_said_with_the_install_host_command_and_left_alone(host):
    host.cache("2GB")
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Docker's build cache is not set up" in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    assert done.keep == "2GB" and calls(done, "sudo", "systemctl") == ["sudo -n true"]


def test_with_yes_and_working_sudo_it_runs_install_host_for_this_user_first(host):
    host.cache("2GB")
    # sudo that works without asking; "running" install-host.sh sets the host up.
    host.stub("sudo", f'[ "$1" = -n ] && exit 0\ncp "{host.stubs}/git" "{host.stubs}/jq"\n'
                      f'echo \'{{"builder": {{"gc": {{"defaultKeepStorage": "40GB"}}}}}}\' >"{host.daemon}"\n')
    done = host.install(missing=("jq",))
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "sudo") == ["sudo -n true", f"sudo {HOST_CMD}"]
    assert done.log.index(f"sudo {HOST_CMD}") < next(i for i, c in enumerate(done.log) if c.startswith("uv sync"))
    assert "is missing" not in done.stderr and "not set up" not in done.stderr
