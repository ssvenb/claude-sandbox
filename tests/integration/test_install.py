"""install-host.sh and install.sh (#151): the machine-wide setup as root, and the per-user install
without root, which never calls sudo nor runs install-host.sh.
Every command either touches is stood in for, so nothing here changes the machine."""
import json
import os
import shutil
import socket
import stat
import subprocess
import sys

import pytest
from support.harness import REPO

from acceptance import installers
from acceptance.installers import drivers_units, service_units, tree
from acceptance.services import BLOCKS, drop_block, new_block
from acceptance.stack_stub import Stack

from interfaces.driver.host import installer

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="needs a user that is not root")

ME = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
HOST_CMD = f"{REPO}/install-host.sh --user {ME}"


class Host(installers.Host):
    """The acceptance tests' host of stand-ins, with what install.sh finds of the services' stack on one that root has set up (stack_stub.py): a Docker
    broker, and services that answer."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.stack = Stack(self.home, BLOCKS[-1].value)

    def run(self, *args, missing=(), env=None):
        self.without(*missing)
        done = super().run(*args, env=env)
        try:
            done.keep = self.keep()
        except AttributeError:  # daemon.json is no JSON object
            done.keep = None
        return done

    def install(self, *args, missing=()):
        return self.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", *args, missing=missing)

    def install_host(self, *args, root=REPO):
        return self.run(root / "install-host.sh", "--user", "svc", *args)


@pytest.fixture
def host(tmp_path):
    block = new_block()
    found = Host(tmp_path)
    yield found
    found.close()
    drop_block(block)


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
    assert calls(done, "apt-get install") == ["apt-get install -y jq"] and "flock" not in done.stdout  # no script needs it
    assert done.keep == "40GB" and calls(done, "systemctl restart") == ["systemctl restart docker"]
    # The broker, not the docker group (#154): root's copy of it, on a socket only svc may open.
    assert calls(done, "usermod", "gpasswd") == []
    for name in ("broker.py", "sandbox_api.py", "mounts.py", "stack.py"):  # the broker, the API it shares with the client, and the services' stack
        assert (host.broker / name).read_bytes() == (REPO / "src/broker" / name).read_bytes()
    for name in ("common/__init__.py", "common/host/__init__.py"):  # what its log lines are written with
        assert (host.broker / name).read_bytes() == (REPO / "src" / name).read_bytes()
    alone = subprocess.run([sys.executable, "-I", host.broker / "stack.py"], capture_output=True, text=True)
    assert alone.stderr.startswith("usage: stack.py"), f"root's copy does not run by itself: {alone.stderr}"
    socket_unit = (host.units / "claude-sandbox-broker.socket").read_text()
    assert "SocketUser=svc\nSocketMode=0600" in socket_unit and "ListenStream=/run/claude-sandbox/broker.sock" in socket_unit
    service = (host.units / "claude-sandbox-broker.service").read_text()
    assert f" -I {host.broker}/broker.py --user svc --network-range 10.213.0.0/16\n" in service and "KillMode=process" in service
    assert "systemctl enable --now claude-sandbox-broker.socket" in done.log
    assert "svc is not in the docker group" in done.stdout
    again = host.install_host()
    assert again.returncode == 0, again.stdout + again.stderr
    assert calls(again, "apt-get", "usermod", "systemctl restart", "systemctl daemon-reload", "systemctl enable",
                 "systemctl try-restart", "curl") == []
    assert "Docker's build cache keeps 40GB or more" in again.stdout
    assert "(installed" not in again.stdout and "added to" not in again.stdout and "set up" not in again.stdout


def socket_of_the_broker(host):
    """A socket where the broker's is: whose, `stat` stands in for, since whoever runs the tests may have svc's uid (a CI runner's user has)."""
    at = host.systemd / "../../claude-sandbox/broker.sock"
    at.parent.mkdir(exist_ok=True)
    os.mknod(at, stat.S_IFSOCK | 0o600)
    return at


def test_STK_18_a_socket_that_was_made_for_another_user_is_made_anew_though_the_units_say_so_already(host):
    """A socket that listens keeps its owner, whatever its unit says by now: also after a run that was cut short once it had written the unit."""
    host.root()
    assert host.install_host().returncode == 0
    at = socket_of_the_broker(host)
    stacks = at.parent.parent / "claude-sandbox-host/stack.sock"
    stacks.parent.mkdir()
    try:
        host.stub("stat", "echo 1001\n")
        done = host.install_host()  # the socket unit of before had no socket of the stack's (SEC-123)
        assert calls(done, "systemctl daemon-reload", "systemctl restart") == ["systemctl daemon-reload", "systemctl restart claude-sandbox-broker.socket"]
        os.mknod(stacks, stat.S_IFSOCK | 0o600)
        host.stub("stat", "echo 4711\n")  # the user's of before
        done = host.install_host()
        assert done.returncode == 0, done.stdout + done.stderr
        assert calls(done, "systemctl daemon-reload", "systemctl restart") == ["systemctl daemon-reload", "systemctl restart claude-sandbox-broker.socket"]
        host.stub("stat", "echo 1001\n")  # svc's own
        assert calls(host.install_host(), "systemctl daemon-reload", "systemctl restart") == []
    finally:
        stacks.unlink(missing_ok=True)
        stacks.parent.rmdir()
        at.unlink()
        at.parent.rmdir()


@pytest.mark.parametrize("cut_short", [False, True])
def test_STK_18_whose_the_stack_was_is_said_before_anything_is_anothers(host, cut_short):
    """The warning comes before the first file is written: a run that ends in between has said it; the next says it still."""
    host.root()
    assert host.install_host().returncode == 0
    file = host.compose / "compose.yml"
    file.write_text(file.read_text().replace('"1001:1001"', '"4711:4711"'))
    if cut_short:
        (host.broker / "broker.py").write_text("old")
        host.stub("systemctl", 'exit 1\n')
    done = host.install_host()
    assert done.returncode == (1 if cut_short else 0)
    [said] = [line for line in done.stderr.splitlines() if "no longer works" in line]
    assert said.startswith("⚠️  install-host.sh: ") and "svc's from now on" in said and "the sandbox of uid 4711" in said
    if not cut_short:
        assert "no longer works" not in host.install_host().stderr and '"1001:1001"' in file.read_text()


@pytest.mark.parametrize("cut", ["daemon-reload", "enable --now claude-sandbox-broker.socket", "try-restart claude-sandbox-broker.service", "enable claude-sandbox-stack.service"])
def test_SEC_119_a_broker_whose_install_was_cut_short_runs_the_new_code_after_the_next(host, cut):
    """Regression: the files written and the broker not restarted, the next run found them as they should be and left the old code running for good."""
    host.root()
    assert host.install_host().returncode == 0
    works = (host.stubs / "systemctl").read_text()
    (host.broker / "broker.py").write_text("old")
    (host.units / "claude-sandbox-stack.service").write_text("old")
    (host.stubs / "systemctl").write_text(works.replace("\n", f'\n[ "$*" != "{cut}" ] || exit 1\n', 2).replace(f'\n[ "$*" != "{cut}" ] || exit 1\n', "\n", 1))
    assert host.install_host().returncode != 0
    (host.stubs / "systemctl").write_text(works)
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    asked = calls(done, "systemctl daemon-reload", "systemctl enable", "systemctl try-restart")
    assert "systemctl try-restart claude-sandbox-broker.service" in asked and "systemctl enable claude-sandbox-stack.service" in asked and "systemctl daemon-reload" in asked
    assert calls(host.install_host(), "systemctl daemon-reload", "systemctl enable", "systemctl try-restart") == [], "and once"


@pytest.mark.parametrize("state, version, again", [("half-configured", "0.7.1.linux", True), ("unpacked", "0.7.1.linux", True), ("half-installed", "", True), ("half-installed", "0.7.1.linux", True),
                                                   ("triggers-pending", "0.7.1.linux", True), ("installed", "0.7.1.linux", False), ("config-files", "0.6.7.linux", False)])
@pytest.mark.parametrize("registered", [True, False])
def test_a_sysbox_package_left_half_installed_is_installed_again(host, state, version, again, registered):
    """Its programs lie there though its scripts failed: a restart of Docker, which was advised, never lists the runtime. INST-153: apt neither removes nor installs
    beside what dpkg was killed at, and dpkg says no version of a package whose first unpacking was cut short: dpkg removes it, and finishes what it had begun, before apt is asked."""
    host.root()
    host.stub("dpkg-query", f'echo "{version}|{state}"\n')
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    host.stub("jq", "echo https://x/sysbox.deb\n")
    if not registered:
        text = (host.stubs / "docker").read_text()
        (host.stubs / "docker").write_text(text.replace("\n", '\ncase "$1" in info) echo "runc"; exit 0 ;; esac\n', 1))
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c.rsplit("/", 1)[-1] for c in calls(done, "apt-get remove", "apt-get install", "dpkg --remove", "dpkg --configure")] == (
        ["dpkg --remove --force-remove-reinstreq sysbox-ce", "dpkg --configure -a", "sysbox.deb"] if again else [])
    assert ("restart Docker (systemctl restart docker)" in done.stderr) is (not again and not registered)


def test_INST_153_what_dpkg_cannot_remove_is_not_installed_over_and_is_said(host):
    host.root()
    host.stub("dpkg-query", 'echo "|half-installed"\n')
    host.stub("dpkg", 'case "$1" in --remove) exit 1 ;; esac\necho amd64\n')
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    host.stub("jq", "echo https://x/sysbox.deb\n")
    done = host.install_host()
    assert done.returncode == 0 and "Sysbox did not install" in done.stderr and calls(done, "apt-get install -y /", "dpkg --configure") == []


def test_what_the_services_were_removed_for_is_followed_by_their_return_however_it_ends(host):
    """INST-151: also where install-host.sh stops in the middle: root's program is asked to bring them back once, after what restarts Docker."""
    root = host.tmp / "of the user"
    shutil.copytree(REPO, root, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".git", ".venv", "node_modules", "tests", "lab", "web", "research"))
    program = root / "src/broker/stack.py"
    program.write_text(f"import sys\nwith open({str(host.logfile)!r}, 'a') as f:\n    f.write(f'stack.py {{sys.argv[1]}}\\n')\nsys.exit(sys.argv[1] == 'back' and 'root\\'s unit failed' or 0)\n")
    host.root()
    (host.stubs / "sysbox-runc").unlink()
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    host.stub("apt-get", "exit 1\n")
    done = host.install_host("--sysbox-version", "0.7.1", root=root)
    assert done.returncode == 1 and "Sysbox did not install" in done.stderr
    asked = [c for c in done.log if c.startswith(("stack.py", "apt-get install -y /"))]
    assert [c.split("/")[0] for c in asked] == ["stack.py make-way", "apt-get install -y ", "stack.py back"]
    [said] = [line for line in done.stderr.splitlines() if "services are down" in line]
    assert "systemctl restart claude-sandbox-stack.service" in said and "root's unit failed" in done.stderr


def test_INST_16_install_host_leaves_nothing_in_the_checkout_it_runs_from(host):
    """Regression: root's bytecode of what it ran (__pycache__) lay in the user's checkout, who could neither remove nor renew it."""
    root = host.tmp / "of the user"
    shutil.copytree(REPO, root, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".git", ".venv", "node_modules", "tests", "lab", "web", "research"))
    before = tree(root)
    host.root()
    host.cache("2GB")
    for args in ((), ("--network-range", "10.77.0.0/16")):
        done = host.install_host(*args, root=root)
        assert done.returncode == 0, done.stdout + done.stderr
    assert tree(root) == before
    assert host.install_host("--network-range", "nonsense", root=root).returncode == 1 and tree(root) == before


def test_STK_02_a_link_in_the_compose_files_place_is_replaced_and_what_it_leads_to_left(host):
    host.root()
    (host.compose).mkdir()
    (host.tmp / "elsewhere").write_text("not the stack's")
    (host.compose / "compose.yml").symlink_to(host.tmp / "elsewhere")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (host.compose / "compose.yml").is_symlink() and (host.tmp / "elsewhere").read_text() == "not the stack's"


def test_install_host_takes_the_user_out_of_the_docker_group_only_when_asked(host):
    host.root()
    host.groups.write_text("svc docker")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "svc is in the docker group, which is root on this host" in done.stderr and calls(done, "gpasswd") == []
    done = host.install_host("--remove-from-docker-group")
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "gpasswd") == ["gpasswd -d svc docker"] and "svc taken out of the docker group" in done.stdout


def test_install_host_without_systemd_falls_back_on_the_docker_group(host):
    host.root()
    host.systemd.rmdir()
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "No systemd here, so no Docker broker" in done.stderr
    assert calls(done, "usermod") == ["usermod -aG docker svc"] and not host.broker.exists()
    assert "CLAUDE_SANDBOX_NETWORK_RANGE" not in done.stderr
    given = host.install_host("--network-range", "10.77.0.0/16")
    assert given.returncode == 0 and "set CLAUDE_SANDBOX_NETWORK_RANGE=10.77.0.0/16" in given.stderr


def test_a_docker_that_does_not_answer_is_said_and_holds_nothing_up(host):
    """INST-146: whether it is too old is then not known."""
    host.root()
    host.stub("docker", '[ "$1" = compose ]\n')  # the plugin needs no daemon to say its version
    done = host.install_host()
    assert done.returncode == 0 and "Docker does not say its version" in done.stderr, done.stdout + done.stderr


def test_a_new_broker_is_restarted_onto(host):
    host.root()
    assert host.install_host().returncode == 0
    (host.broker / "broker.py").write_text("# an older broker\n")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "systemctl daemon-reload", "systemctl try-restart") == [
        "systemctl daemon-reload", "systemctl try-restart claude-sandbox-broker.service"]
    assert (host.broker / "broker.py").read_bytes() == (REPO / "src/broker/broker.py").read_bytes()


@pytest.mark.parametrize("copy, goes_on", [((), False), ((".unfinished",), True), (("stack.py",), True)], ids=["of the version before", "begun by this version", "this version's"])
def test_MIG_02_only_beside_the_broker_of_the_version_before_it_stops_and_names_the_script(host, copy, goes_on):
    host.root()
    host.broker.mkdir(parents=True, exist_ok=True)
    for name in ("broker.py", "sandbox_api.py", *copy):
        (host.broker / name).write_text("# of another version\n")
    done = host.install_host()
    assert (done.returncode == 0) is goes_on, done.stdout + done.stderr
    assert (f"sudo {REPO}/migrate-to-stack.py --user svc" in done.stderr) is not goes_on
    if not goes_on:
        assert not [c for c in done.log if not c.startswith("id ")] and sorted(p.name for p in host.broker.iterdir()) == ["broker.py", "sandbox_api.py"]


def test_MIG_03_beside_the_sandbox_services_old_unit_install_sh_stops_and_names_the_script(host):
    """The unit is found where the installer writes its own (XDG_CONFIG_HOME)."""
    unit = host.home / ".config/systemd/user/claude-sandbox-sandbox.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.symlink_to("nowhere")
    before = tree(host.home)
    done = host.install()
    assert done.returncode == 1 and f"sudo {REPO}/migrate-to-stack.py --user {ME}" in done.stderr, done.stdout + done.stderr
    assert tree(host.home) == before


def test_install_host_never_restarts_docker_under_running_containers(host):
    """INST-15, INST-41."""
    host.root()
    host.cache("2GB")
    host.docker(running="abc123")
    done = host.install_host()
    assert done.returncode == 0
    assert "containers are running" in done.stderr and "Docker's build cache is not set" in done.stderr
    assert done.keep == "2GB" and calls(done, "systemctl restart", "service") == []


def test_install_host_says_the_build_cache_is_set_where_it_finds_no_way_to_restart_docker(host):
    """INST-39, INST-49 regression: daemon.json was written, but with no way to restart Docker found
    install-host.sh said the build cache "is not set"; it is, and Docker is what was not restarted."""
    host.root()
    host.cache("2GB")
    # systemd without a docker.service, and no `service`.
    host.stub("systemctl", 'case "$1" in cat) exit 1 ;; esac\n')
    done = host.install_host()
    assert done.keep == "40GB"
    assert "Docker's build cache is not set" not in done.stderr
    assert "Docker's build cache is set" in done.stderr and "Docker was not restarted" in done.stderr


def test_install_host_says_docker_is_down_where_its_restart_is_refused(host):
    """INST-49 regression: systemd refused the restart, and install-host.sh said the build cache "is not set"; it is, and Docker is down."""
    host.root()
    host.cache("2GB")
    host.stub("systemctl", 'case "$1 $2" in "restart docker") echo "start of the service was attempted too often" >&2; exit 1 ;; esac\n')
    done = host.install_host()
    assert done.keep == "40GB"
    assert "Docker's build cache is not set" not in done.stderr
    assert "Docker did not start and is down" in done.stderr and "Docker's build cache is set" in done.stderr


def test_a_missing_sysbox_under_running_containers_is_left_said_and_the_run_goes_on(host):
    """INST-108, INST-15: unpinned too; the run goes on to what follows (the broker)."""
    host.root()
    (host.stubs / "sysbox-runc").unlink()
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\n'
                      '[ "$2" = https://api.github.com/repos/nestybox/sysbox/releases/latest ] && '
                      'echo \'{"assets": [{"browser_download_url": "https://x/sysbox-ce_0.7.1.linux_amd64.deb"}]}\'\nexit 0\n')
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.docker(running="abc123")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "sysbox-runc is missing, and installing it restarts Docker: containers are running, so Sysbox is left as it is" in done.stderr
    assert calls(done, "apt-get remove", "apt-get install") == [] and "systemctl restart docker" not in done.log
    assert (host.broker / "broker.py").exists() and "Set up, but for what is said above" in done.stdout


@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
def test_a_daemon_json_that_is_no_json_object_stops_install_host_naming_it_before_changing_it(host, content):
    """INST-104: nothing written over it, no .bak, no restart, and nothing after (the broker)."""
    host.root()
    host.daemon.write_text(content)
    done = host.install_host()
    assert done.returncode == 1 and f"{host.daemon} is not valid JSON or not a JSON object" in done.stderr
    assert host.daemon.read_text() == content and not host.daemon.with_name("daemon.json.bak").exists()
    assert calls(done, "systemctl") == [] and not host.broker.exists()


def test_a_build_cache_with_its_garbage_collector_off_is_left_alone(host):
    """INST-42."""
    host.root()
    host.daemon.write_text(text := '{"builder": {"gc": {"enabled": false}}}')
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.daemon.read_text() == text and not host.daemon.with_name("daemon.json.bak").exists()
    assert calls(done, "systemctl restart") == []


def test_setting_the_build_cache_keeps_the_old_file_replacing_an_older_bak(host):
    """INST-40, INST-48, INST-49."""
    host.root()
    host.daemon.write_text(old := '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}, "log-driver": "local"}')
    host.daemon.with_name("daemon.json.bak").write_text("an older backup\n")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.daemon.with_name("daemon.json.bak").read_text() == old
    assert done.keep == "40GB" and json.loads(host.daemon.read_text())["log-driver"] == "local"
    assert calls(done, "systemctl restart") == ["systemctl restart docker"]


def test_install_host_installs_a_pinned_sysbox_only_with_its_checksum(host):
    host.root()
    (host.stubs / "sysbox-runc").unlink()
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    done = host.install_host("--sysbox-version", "0.6.7", "--sysbox-sha256", "0" * 64)
    assert done.returncode == 1 and "does not match --sysbox-sha256" in done.stderr
    # The release's own name for it, without the "-0" it never had (#153).
    url = "https://github.com/nestybox/sysbox/releases/download/v0.6.7/sysbox-ce_0.6.7.linux_amd64.deb"
    assert any(c.endswith(url) for c in calls(done, "curl")) and calls(done, "apt-get install") == []
    good = subprocess.run(["sha256sum"], input="deb\n", capture_output=True, text=True).stdout.split()[0]
    done = host.install_host("--sysbox-version", "0.6.7", "--sysbox-sha256", good)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls(done, "apt-get install") if c.endswith("/sysbox.deb")]


def test_a_pinned_sysbox_that_does_not_download_fails_the_run(host):
    host.root()
    (host.stubs / "sysbox-runc").unlink()
    host.stub("curl", "exit 22\n")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 1 and "Sysbox's .deb did not download" in done.stderr
    # Without a pin a missing Sysbox only warns.
    done = host.install_host()
    assert done.returncode == 0 and "Sysbox's .deb did not download" in done.stderr


def test_a_pinned_sysbox_replaces_another_version_but_never_under_running_containers(host):
    """INST-12, INST-108: under running containers the installed one is left as it is, said, and the
    run goes on; INST-15: whether containers run is asked right before the package is replaced."""
    host.root()
    host.sysbox.write_text("0.6.7.linux")
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    host.docker(running="abc123")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Sysbox 0.6.7.linux is installed, not the pinned 0.7.1" in done.stderr
    assert "containers are running, so Sysbox is left as it is" in done.stderr
    assert calls(done, "apt-get remove", "apt-get install") == []
    assert "systemctl enable --now claude-sandbox-broker.socket" in done.log  # gone on
    host.docker()
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0, done.stdout + done.stderr
    sysbox = [c for c in calls(done, "apt-get remove", "apt-get install") if "sysbox" in c]
    assert sysbox[0] == "apt-get remove -y sysbox-ce" and sysbox[1].endswith("/sysbox.deb") and len(sysbox) == 2
    # Asked after the download, and nothing but the package's own steps between it and the remove.
    at = done.log.index("apt-get remove -y sysbox-ce")
    assert done.log[at - 1].startswith("docker ps ") and next(i for i, c in enumerate(done.log) if c.startswith("docker ps ")) > max(
        i for i, c in enumerate(done.log) if c.startswith("curl -fsSLo"))
    # The pinned one installed, nothing changes.
    host.sysbox.write_text("0.7.1.linux")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0 and calls(done, "apt-get", "curl") == []


# --- install.sh --------------------------------------------------------------------------------

def test_with_the_host_ready_it_installs_without_calling_sudo(host):
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "does not answer" not in done.stderr and "does not list it as a runtime" not in done.stderr
    # Nothing machine-wide: a user's own service (the orchestrator's, systemctl --user) is not root's.
    assert [c for c in calls(done, "sudo", "apt-get", "usermod", "systemctl") if not c.startswith("systemctl --user")] == []
    assert "uv sync" in "\n".join(done.log)


def test_a_second_run_succeeds_and_leaves_what_the_first_set_up(host):
    def home():
        root = host.tmp / "home"
        return {p: (os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
                for p in root.rglob("*")}

    # A systemd user session without the orchestrator's unit yet: the first run registers it.
    host.stub("systemctl", 'case "$1 $2" in "--user cat") [ -e "$HOME/.config/systemd/user/$3" ] ;; cat*) exit 1 ;; esac\n')
    first = host.install()
    assert first.returncode == 0, first.stdout + first.stderr
    before = home()
    assert before  # not vacuous: the first run left something in $HOME
    again = host.install()
    assert again.returncode == 0, again.stdout + again.stderr
    assert home() == before


# --- the host services' environment file (INST-88, INST-89, INST-93) ----------------------------

def environment_file(host):
    return host.tmp / "home/.config/claude-sandbox/environment"


def test_it_writes_the_environment_file_for_the_user_alone_with_the_settings_directory_and_what_env_names_as_they_are(host):
    """Values without a line break, spaces and all, are written as they are (INST-140); no variable that is not named (INST-88)."""
    done = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", "--env", "SANDBOX_ROLES_FILE",
                    env={"SANDBOX_SETTINGS_DIR": "/p a/b=c $HOME 'q'", "SANDBOX_AUTH_FILE": "/auth.json",
                         "SANDBOX_PROJECTS_DIR": "/not/this", "SANDBOX_DELEGATION_DIR": "", "SANDBOX_ROLES_FILE": "/not/this"})
    assert done.returncode == 0, done.stdout + done.stderr
    file = environment_file(host)
    assert file.read_text().splitlines() == [f"SANDBOX_HOST_NAME={socket.gethostname()}", "SANDBOX_SETTINGS_DIR=/p a/b=c $HOME 'q'", "SANDBOX_ROLES_FILE=/not/this"]
    assert oct(file.stat().st_mode & 0o777) == "0o600"
    assert not list(file.parent.glob(".environment.*"))  # nothing left of its writing


@pytest.mark.parametrize("name", ["MINE", "SANDBOX_SETTINGS_DIR"])
@pytest.mark.parametrize("brk", ["\n", "\r"])
def test_a_value_with_a_line_break_stops_install_sh_naming_it_and_leaves_the_environment_file(host, name, brk):
    """INST-140: no value may add a line to the environment file."""
    environment_file(host).parent.mkdir(parents=True)
    environment_file(host).write_text("PATH=/kept\n")
    done = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", *(["--env", "MINE"] if name == "MINE" else []), env={name: f"/x{brk}PATH=/evil"})
    assert done.returncode == 1 and f"{name} contains a line break" in done.stderr, done.stdout + done.stderr
    assert environment_file(host).read_text() == "PATH=/kept\n"


def test_a_second_run_writes_the_environment_file_anew_from_its_own_environment(host):
    first = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", env={"SANDBOX_SETTINGS_DIR": "/settings"})
    assert first.returncode == 0, first.stdout + first.stderr
    environment_file(host).chmod(0o666)
    again = host.install()
    assert again.returncode == 0, again.stdout + again.stderr
    assert environment_file(host).read_text() == f"SANDBOX_HOST_NAME={socket.gethostname()}\n"
    assert oct(environment_file(host).stat().st_mode & 0o777) == "0o600"


def test_a_link_at_the_environment_file_is_replaced_never_written_through(host):
    elsewhere = host.tmp / "elsewhere"
    elsewhere.write_text("theirs\n")
    environment_file(host).parent.mkdir(parents=True)
    environment_file(host).symlink_to(elsewhere)
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert elsewhere.read_text() == "theirs\n"
    assert not environment_file(host).is_symlink() and environment_file(host).read_text().startswith("SANDBOX_HOST_NAME=")


def test_what_is_missing_is_named_with_the_install_host_command(host):
    """INST-21."""
    done = host.install(missing=("jq", "docker"))
    assert done.returncode == 1
    assert "jq is missing" in done.stderr and "docker is missing" in done.stderr
    assert "Missing: jq docker" in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    # Nothing tried: no sudo, no package manager, not halfway into the install.
    assert calls(done, "sudo", "apt-get", "usermod", "uv") == []
    assert "Python environment" not in done.stdout


@pytest.mark.parametrize("missing", ["git", "jq", "curl", "docker", "python3"])
@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_each_tool_install_host_provides_that_is_missing_stops_install_sh_naming_it(host, missing, system):
    """INST-21: git, jq, curl, docker or python3 missing, on Linux or not: exit status 1, each named,
    with the install-host.sh command."""
    host.stub("uname", f'echo {system}\n')
    if missing == "python3":
        without_python3(host)
        done = host.install(missing=("curl",))
        named = "Missing: curl python3"
    else:
        done = host.install(missing=(missing,))
        named = f"Missing: {missing}."
    assert done.returncode == 1 and named in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    assert calls(done, "sudo", "apt-get", "uv") == [] and "Python environment" not in done.stdout


def test_a_small_build_cache_is_said_with_the_install_host_command_and_left_alone(host):
    """INST-43."""
    host.cache("2GB")
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Docker's build cache is not set up" in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    assert done.keep == "2GB" and [c for c in calls(done, "sudo", "systemctl") if not c.startswith("systemctl --user")] == []


def test_a_missing_sysbox_is_only_said_with_the_install_host_command(host):
    """INST-43: only checked, and named with the command."""
    (host.stubs / "sysbox-runc").unlink()
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "sysbox-runc is not set up" in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    assert calls(done, "sudo", "apt-get", "dpkg", "curl") == []


@pytest.mark.parametrize("missing", [("jq",), ()], ids=["a tool missing", "the build cache small"])
def test_install_sh_never_runs_install_host_even_with_yes_and_sudo_that_does_not_ask(host, missing):
    """INST-21, INST-43: what install-host.sh does is named, never run, whatever --yes and sudo allow."""
    host.cache("2GB")
    # sudo that works without asking; were install-host.sh run through it, it would set the host up.
    host.stub("sudo", f'[ "$1" = -n ] && exit 0\ncp "{host.stubs}/git" "{host.stubs}/jq"\n'
                      f'echo \'{{"builder": {{"gc": {{"defaultKeepStorage": "40GB"}}}}}}\' >"{host.daemon}"\n')
    done = host.install(missing=missing)
    assert calls(done, "sudo") == [] and done.keep == "2GB"
    assert f"run: sudo {HOST_CMD}" in done.stderr
    assert done.returncode == (1 if missing else 0), done.stdout + done.stderr


def test_help_changes_nothing(host):
    """INST-103: with every argument that would change something besides."""
    host.cache("2GB")
    (checkout := host.tmp / "app").mkdir()
    done = host.run(REPO / "install.sh", "--help", "--yes", "--dev", "--bind", "h", "--group", "g", "--project", checkout)
    assert done.returncode == 0 and "--skip DRIVER" in done.stdout and "--bind HOST" in done.stdout
    assert done.log == [] and not (host.tmp / "home").exists() and done.keep == "2GB"


def node(host):
    """Node and npm that build nothing; a systemd user session to register the services with."""
    host.stub("node", 'case "$1" in -p) echo 1 ;; *) echo v22.0.0 ;; esac\n')
    host.stub("npm", f'[ "$1" = --version ] && echo 10.0.0; [ "$1" = ci ] && echo "npm in $(pwd)" >>"{host.logfile}"; exit 0\n')
    host.stub("systemctl", 'case "$*" in *cat*) exit 1 ;; esac\n')


def test_bind_has_the_web_service_listen_there_without_a_login_until_a_run_without_it(host):
    """INST-29, INST-30, INST-102, INST-109: the web driver's flag, whose arguments the core puts in a
    drop-in of that run's; a run without it removes it, and the service is back on loopback, with its login."""
    node(host)
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--bind", "box.vpn.example")
    assert done.returncode == 0, done.stdout + done.stderr
    dropin = host.user_units() / "claude-sandbox-web.service.d/bind.conf"
    # main.py refuses an address off loopback without it: serve-oauth.py is the way with a login.
    assert dropin.read_text().splitlines()[-1] == f"ExecStart={REPO}/drivers/web/serve.sh --bind box.vpn.example --insecure-no-login"
    assert "systemctl --user restart claude-sandbox-web.service" in done.log
    same = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--bind", "box.vpn.example")
    assert same.returncode == 0 and calls(same, "systemctl --user restart") == []  # INST-25
    again = host.run(REPO / "install.sh", "--yes", "--no-launchers")
    assert again.returncode == 0, again.stdout + again.stderr
    assert not dropin.exists()
    assert f"ExecStart={REPO}/drivers/web/serve.sh" in (host.user_units() / "claude-sandbox-web.service").read_text().splitlines()
    assert calls(again, "systemctl --user daemon-reload", "systemctl --user restart")[-2:] == [
        "systemctl --user daemon-reload", "systemctl --user restart claude-sandbox-web.service"]
    assert calls(again, "systemctl --user restart") == ["systemctl --user restart claude-sandbox-web.service"]
    assert f"claude-sandbox-web.service: without --bind (its drop-in {dropin} removed)" in again.stdout
    last = host.run(REPO / "install.sh", "--yes", "--no-launchers")
    assert last.returncode == 0 and calls(last, "systemctl --user restart") == []  # INST-25: nothing to remove


def test_a_flag_not_given_removes_its_drop_in_but_does_not_restart_the_unit_install_sh_runs_in(host):
    """INST-102, INST-109, INST-71: a restart of the unit would end the install.sh
    that runs in it, which says so instead."""
    session(host)
    root = drivers(host)
    assert host.run(root / "install.sh", "--yes", "--a-opt", "v").returncode == 0
    dropin = host.user_units() / "a.service.d/a-opt.conf"
    assert dropin.exists()
    (cgroup := host.tmp / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/a.service\n")
    done = host.run(root / "install.sh", "--yes", env={"INVOCATION_ID": "inv-1", "CLAUDE_SANDBOX_CGROUP": str(cgroup)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not dropin.exists() and calls(done, "systemctl --user restart") == []
    assert "a.service not restarted: this install runs in it; restart it yourself." in done.stderr


def test_the_orchestrator_service_is_a_user_service_of_this_checkout_web_ui_or_not(host):
    """One per user: what serves the orchestrator runs' sockets, run.sh's as the web UI's (ORC-76,
    INST-68); --skip web skips the web driver alone (INST-26)."""
    host.stub("systemctl", 'case "$*" in *cat*) exit 1 ;; esac\n')
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--skip", "web")
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service").read_text()
    assert f"ExecStart={REPO}/drivers/orchestrator/serve.sh" in unit.splitlines() and "Restart=on-failure" in unit
    assert "systemctl --user enable --now claude-sandbox-orchestrator.service" in done.log
    assert not (host.tmp / "home/.config/systemd/user/claude-sandbox-web.service").exists()


def test_where_systemd_does_not_run_a_missing_orchestrator_service_is_only_said(host):
    """A container, WSL without systemd (INST-75)."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"claude-sandbox-orchestrator.service not registered; start {REPO}/drivers/orchestrator/serve.sh yourself" in done.stderr


# --- install.sh --project, --group (INST-28, INST-45, INST-50, INST-51) -------------------------

def test_a_project_is_configured_in_its_group_which_is_added_once(host):
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("git", 'echo https://github.com/o/app.git\n')  # `remote get-url origin`
    (checkout := host.tmp / "app").mkdir()
    config = host.tmp / "home/.config/claude-sandbox"
    config.mkdir(parents=True)
    (config / "settings.json").write_text(json.dumps({"groups": ["home"], "agents": {}}))
    done = host.install("--group", "work", "--project", checkout)
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads((config / "projects/app.json").read_text()) == {"group": "work", "repo": "https://github.com/o/app.git"}  # CFG-04
    assert json.loads((config / "settings.json").read_text()) == {"groups": ["home", "work"], "agents": {}}
    (config / "projects/app.json").write_text('{"group": "work"}')  # yours since: kept (INST-45)
    assert host.install("--group", "work", "--project", checkout).returncode == 0
    assert json.loads((config / "settings.json").read_text())["groups"] == ["home", "work"]  # once
    assert (config / "projects/app.json").read_text() == '{"group": "work"}'


def test_a_project_and_its_group_go_into_the_settings_directory_SANDBOX_SETTINGS_DIR_names(host):
    """SET-31, CFG-01 (INST-28): with SANDBOX_SETTINGS_DIR naming another directory, --project's file
    and --group's entry in settings.json are written there; under ~/.config/claude-sandbox only the
    host services' environment file (INST-88)."""
    host.stub("jq", 'exec /usr/bin/jq "$@"\n')
    host.stub("git", 'echo https://github.com/o/app.git\n')  # `remote get-url origin`
    (checkout := host.tmp / "app").mkdir()
    settings = host.tmp / "settings-dir"
    done = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", "--group", "work", "--project", checkout,
                    env={"SANDBOX_SETTINGS_DIR": str(settings)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads((settings / "projects/app.json").read_text()) == {"group": "work", "repo": "https://github.com/o/app.git"}
    assert json.loads((settings / "settings.json").read_text())["groups"] == ["work"]
    default = host.tmp / "home/.config/claude-sandbox"
    assert sorted(p.name for p in default.iterdir()) == ["environment"]


def test_a_project_without_a_group_stops_before_anything_changes(host):
    (checkout := host.tmp / "app").mkdir()
    done = host.install("--project", checkout)
    assert done.returncode == 1 and "--project needs --group NAME" in done.stderr
    assert done.log == [] and not (host.tmp / "home").exists()


# --- the drivers: what each declares in its driver.json, installed in one place (INST-53..83) ----------

def test_the_drivers_here_declare_what_they_want_installed():
    """INST-76, WEB-209, WEB-210, ORC-76: the manifests as the installers read them."""
    drivers = {d.name: d for d in installer.load(REPO)}
    assert sorted(drivers) == ["cli", "orchestrator", "web"]
    cli, orchestrator, web = drivers["cli"], drivers["orchestrator"], drivers["web"]
    assert [(it["name"], f"{REPO}/drivers/cli/{it['command']}") for it in cli.get("launchers")] == [
        ("claude-sandbox", f"{REPO}/drivers/cli/../../run.sh")]
    assert cli.get("units") == [] and cli.get("flags") == []
    assert [(u["name"], u["command"]) for u in orchestrator.get("units")] == [("claude-sandbox-orchestrator.service", "serve.sh")]
    assert [(it["name"], it["command"]) for it in web.get("launchers")] == [("claude-sandbox-web", "serve.sh")]
    assert [(u["name"], u["command"]) for u in web.get("units")] == [("claude-sandbox-web.service", "serve.sh")]
    assert "skipFlag" not in json.loads((REPO / "drivers/web/driver.json").read_text())  # --skip web skips it
    [bind] = web.get("flags")
    assert bind["name"] == "--bind" and bind["unitArgs"] == {
        "unit": "claude-sandbox-web.service", "args": ["--bind", "{value}", "--insecure-no-login"]}
    assert (REPO / "drivers/web/setup.sh").stat().st_mode & 0o111 and not (REPO / "drivers/cli/setup.sh").exists()


def test_a_plain_install_installs_every_driver_here(host):
    """INST-19, INST-63, INST-68, INST-76, WEB-209, WEB-210, WEB-212: the launchers, the units, and
    the web driver's hook, which builds the pages."""
    node(host)
    done = host.run(REPO / "install.sh", "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    assert os.readlink(host.bin() / "claude-sandbox") == f"{REPO}/run.sh"
    assert os.readlink(host.bin() / "claude-sandbox-web") == f"{REPO}/drivers/web/serve.sh"
    assert sorted(p.name for p in host.bin().iterdir()) == ["claude-sandbox", "claude-sandbox-web"]
    for unit, command in (("claude-sandbox-web.service", "drivers/web/serve.sh"),
                          ("claude-sandbox-orchestrator.service", "drivers/orchestrator/serve.sh")):
        assert f"ExecStart={REPO}/{command}" in (host.user_units() / unit).read_text().splitlines()
        assert f"systemctl --user enable --now {unit}" in done.log
    assert "After=network-online.target" in (host.user_units() / "claude-sandbox-web.service").read_text()
    assert f"npm in {REPO}/web" in done.log and "npm run build" in done.log


# Two drivers of a checkout of their own: `a` with a hook and a flag to its unit; `b` with a unit;
# `c` without a manifest.
A = {"name": "a",
     "flags": [{"name": "--a-opt", "value": "V", "help": "a's option",
                "unitArgs": {"unit": "a.service", "args": ["--opt", "{value}"]}}],
     "launchers": [{"name": "a-cmd", "command": "run.sh"}],
     "units": [{"name": "a.service", "description": "a's service", "command": "serve.sh"}]}
B = {"flags": [{"name": "--b-switch", "help": "b's switch"}],
     "launchers": [{"name": "b-cmd", "command": "b.sh"}],
     "units": [{"name": "b.service", "command": "b.sh"}]}


def drivers(host, a=A, b=B, a_hook=None, name="checkout"):
    """The checkout of `a`, `b` and `c`; each hook says in the log what it was run with."""
    said = (f'echo "hook $(basename "$(dirname "$0")") $(env | grep -E "^(SANDBOX|INSTALL_|DRIVER_FLAG_)" | sort | tr "\\n" " ")'
            f'$([ -e "$HOME/.local/bin/a-cmd" ] && echo linked)" >>"{host.logfile}"\n')
    return host.checkout(name, a=(a, {"run.sh": "", "serve.sh": "", "extra.sh": "", "setup.sh": a_hook or said}),
                         b=(b, {"b.sh": "", "setup.sh": said}), c=(None, {"setup.sh": said, "run.sh": ""}))


def drivers_calls(made: list, root=REPO) -> list:
    """The calls of `made` that name neither the user's executor's unit (JOB-03) nor the sweep's timer (SVC-63):
    the drivers' alone."""
    services = service_units(root) | {"claude-sandbox-sweep-runs.timer", "claude-sandbox-sweep-runs.service"}
    return [c for c in made if not services & set(c.split())]


def session(host):
    """A systemd user session, without any of the units yet."""
    host.stub("systemctl", 'case "$*" in *cat*) exit 1 ;; esac\n')


def test_each_driver_gets_what_its_manifest_declares_and_nothing_else(host):
    """INST-19, INST-57, INST-58, INST-63, INST-68: a driver without a manifest gets nothing, not even its hook run."""
    session(host)
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    assert {p.name: os.readlink(p) for p in host.bin().iterdir()} == {
        "a-cmd": f"{root}/drivers/a/run.sh", "b-cmd": f"{root}/drivers/b/b.sh"}
    assert drivers_units(host.user_units(), root) == ["a.service", "b.service"]  # the core's own aside (JOB-03)
    assert f"ExecStart={root}/drivers/a/serve.sh" in (host.user_units() / "a.service").read_text().splitlines()
    assert "Description=a's service" in (host.user_units() / "a.service").read_text().splitlines()
    assert drivers_calls(calls(done, "systemctl --user enable"), root) == ["systemctl --user enable --now a.service",
                                                                          "systemctl --user enable --now b.service"]
    assert [c.split()[1] for c in calls(done, "hook ")] == ["a", "b"]


def test_a_hook_runs_after_the_environment_before_its_launchers_and_units_with_its_own_flags(host):
    """INST-65, INST-66."""
    session(host)
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", "--a-opt", "x y", "--b-switch", env={"DRIVER_FLAG_LEFT": "over"})
    assert done.returncode == 0, done.stdout + done.stderr
    [hook_a] = calls(done, "hook a ")
    [hook_b] = calls(done, "hook b ")
    assert f"SANDBOX={root} " in hook_a and "INSTALL_YES=1 " in hook_a and "INSTALL_DEV=0 " in hook_a
    assert "DRIVER_FLAG_A_OPT=x y " in hook_a and "B_SWITCH" not in hook_a and "LEFT" not in hook_a
    assert "DRIVER_FLAG_B_SWITCH=1 " in hook_b and "A_OPT" not in hook_b
    assert not hook_a.endswith("linked")  # its launcher is linked after it
    order = [next(i for i, c in enumerate(done.log) if c.startswith(p))
             for p in ("uv sync", "hook a", "systemctl --user enable --now a.service")]
    assert order == sorted(order)


def test_a_failing_hook_stops_the_install_naming_its_driver(host):
    """INST-67."""
    session(host)
    root = drivers(host, a_hook="exit 3\n")
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 1 and "the a driver's install hook (drivers/a/setup.sh) failed with status 3" in done.stderr
    assert not host.bin().exists() and calls(done, "systemctl --user enable") == []


def test_no_launchers_links_none(host):
    """INST-64."""
    session(host)
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", "--no-launchers")
    assert done.returncode == 0, done.stdout + done.stderr
    assert not host.bin().exists() and (host.user_units() / "a.service").exists()


def test_a_skipped_driver_gets_nothing_and_keeps_what_an_earlier_run_installed(host):
    """INST-26, INST-54: not even a unit of another checkout's is pointed at this one."""
    session(host)
    root = drivers(host)
    assert host.run(root / "install.sh", "--yes").returncode == 0
    unit = host.user_units() / "a.service"
    unit.write_text(unit.read_text().replace(f"{root}/drivers/a/serve.sh", "/elsewhere/drivers/a/serve.sh"))
    before = unit.read_text()
    done = host.run(root / "install.sh", "--yes", "--skip", "a")
    assert done.returncode == 0, done.stdout + done.stderr
    assert unit.read_text() == before and (host.bin() / "a-cmd").is_symlink()
    # The services' units aside (SVC-03): claude-sandbox-plugin-data.service ends in "a.service" too.
    assert calls(done, "hook a") == [] and [c for c in drivers_calls(done.log, root) if "a.service" in c] == []
    assert calls(done, "hook b")


def test_a_flag_of_a_skipped_driver_is_ignored_and_said(host):
    """INST-26, INST-55."""
    session(host)
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", "--skip", "a", "--a-opt", "v")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--a-opt is the a driver's, which is skipped: ignored." in done.stderr
    assert calls(done, "hook a") == [] and not (host.user_units() / "a.service").exists()
    assert sorted(p.name for p in host.bin().iterdir()) == ["b-cmd"]


@pytest.mark.parametrize("args, says", [
    (["--skip", "zzz"], "--skip zzz: no such driver; the drivers under drivers/ are: a, b, c"),  # INST-53
    (["--zzz"], "Unknown argument: --zzz"),  # INST-61
    (["--a-opt"], "--a-opt needs V."),  # INST-61
])
def test_what_install_sh_does_not_take_stops_it_before_anything_changes(host, args, says):
    """INST-53, INST-61."""
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", *args)
    assert done.returncode == 1 and says in done.stderr
    assert done.log == [] and not (host.tmp / "home").exists()


@pytest.mark.parametrize("a, b, says", [
    ("{not json", B, "drivers/a/driver.json: not valid JSON"),  # INST-59
    ({**A, "skipFlag": "--no-a"}, B, "drivers/a/driver.json: the manifest has no key skipFlag"),  # --skip a alone skips it
    ({**A, "units": [{"name": "a.service", "command": "serve.sh", "user": "root"}]}, B, "drivers/a/driver.json: units[0] has no key user"),
    ({**A, "launchers": [{"name": "b-cmd", "command": "run.sh"}]}, B,
     "drivers/a/driver.json and drivers/b/driver.json both declare the launcher b-cmd"),  # INST-60
    ({**A, "units": [{"name": "b.service", "command": "serve.sh"}], "flags": []}, B,
     "drivers/a/driver.json and drivers/b/driver.json both declare the unit b.service"),
    (A, {**B, "flags": [{"name": "--a-opt"}]}, "drivers/a/driver.json and drivers/b/driver.json both declare the flag --a-opt"),
    (A, {**B, "flags": [{"name": "--dev"}]}, "drivers/b/driver.json declares the flag --dev, which is install.sh's own"),
])
def test_a_manifest_that_is_none_or_that_clashes_stops_install_sh_before_anything_changes(host, a, b, says):
    """INST-59, INST-60."""
    root = drivers(host, a=a, b=b)
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 1 and says in done.stderr
    assert done.log == [] and not (host.tmp / "home").exists()


def test_help_lists_the_drivers_flags_with_their_driver_and_help(host):
    """INST-62."""
    root = drivers(host)
    done = host.run(root / "install.sh", "--help")
    assert done.returncode == 0 and done.log == []
    lines = done.stdout.splitlines()
    assert any(it.split()[:3] == ["--a-opt", "V", "[a]"] and it.endswith("a's option") for it in lines)
    assert any(it.split()[:2] == ["--b-switch", "[b]"] and it.endswith("b's switch") for it in lines)
    assert "--skip DRIVER" in done.stdout and "--no-a" not in done.stdout


# --- install-host.sh and the drivers (INST-59) ------------------------------------------------------

def test_install_host_refuses_a_manifest_that_is_none_before_changing_anything(host):
    """INST-59."""
    host.root()
    host.cache("2GB")
    copy = drivers(host, b="[", name="root-copy")
    done = host.install_host(root=copy)
    assert done.returncode == 1 and "drivers/b/driver.json: not valid JSON" in done.stderr
    assert calls(done, "apt-get", "curl", "dpkg", "docker", "systemctl", "usermod", "gpasswd") == [] and done.keep == "2GB"



# --- a host without python3 ----------------------------------------------------------------------

def without_python3(host):
    """The system's python3 taken away; what it was, for a package manager to bring back."""
    real = os.readlink(host.system / "python3")
    (host.system / "python3").unlink()
    return real


def test_install_sh_without_python3_stops_naming_install_host_before_anything_changes(host):
    """INST-21: it reads the drivers' manifests and its arguments with the system's python3 first."""
    without_python3(host)
    done = host.install()
    assert done.returncode == 1
    assert "Missing: python3." in done.stderr and f"run: sudo {HOST_CMD}" in done.stderr
    assert done.log == [] and not (host.tmp / "home").exists()


def before_validation(done):
    """What ran but `id` (a read): on a host without python3, only the package step."""
    return [c for c in done.log if not c.startswith("id ")]


def test_install_host_without_python3_checks_the_manifests_right_after_its_packages(host):
    """INST-59, INST-17: where the host has no python3, the packages first (python3 among them),
    then the manifests, before changing anything else; one that is none stops it there."""
    host.root()
    host.cache("2GB")
    real = without_python3(host)
    host.stub("apt-get", f'[ "$1" = install ] && ln -sf "{real}" "{host.stubs}/python3"\nexit 0\n')
    copy = drivers(host, b="[", name="root-copy")
    done = host.install_host(root=copy)
    assert done.returncode == 1 and "drivers/b/driver.json: not valid JSON" in done.stderr
    assert before_validation(done) == ["apt-get update -q", "apt-get install -y python3"]
    assert done.keep == "2GB" and not host.broker.exists() and list(host.units.iterdir()) == []
    (host.stubs / "python3").unlink()
    (copy / "drivers/b/driver.json").write_text(json.dumps(B))  # with valid manifests it goes on
    done = host.install_host(root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "apt-get install") == ["apt-get install -y python3"]
