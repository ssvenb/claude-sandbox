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
              "brew", "dpkg", "dpkg-query", "systemctl", "usermod", "gpasswd", "service", "id"}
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
        for tool in ("git", "jq", "curl", "sysbox-runc", "usermod", "gpasswd", "apt-get", "dpkg"):
            self.stub(tool)
        # A systemd host: the broker's units go to `units`, its code to `broker`.
        self.systemd = tmp_path / "run-systemd"
        self.systemd.mkdir()
        self.units = tmp_path / "units"
        self.units.mkdir()
        self.broker = tmp_path / "broker"
        self.stub("usermod", f'echo "svc docker" >"{self.groups}"\n')
        self.stub("dpkg", 'echo amd64\n')
        self.sysbox = tmp_path / "sysbox-version"  # sysbox-ce's version, as dpkg-query says it
        self.stub("dpkg-query", f'cat "{self.sysbox}" 2>/dev/null || exit 1\n')
        self.docker()
        # Its socket is active once enabled.
        self.stub("systemctl", f'case "$1" in is-active) [ -e "{tmp_path}/active" ] ;; enable) touch "{tmp_path}/active" ;; esac\n')
        self.stub("uv", '[ "$1" != --version ] || echo "uv 0.0.0"\n')
        # sudo refusing as it does for a user without it, without a terminal.
        self.stub("sudo", 'echo "sudo: a password is required" >&2\nexit 1\n')
        self.cache("40GB")

    def stub(self, name, body=""):
        (self.stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{self.logfile}"\n{body}')
        (self.stubs / name).chmod(0o755)

    def docker(self, running=""):
        # `info --format TEMPLATE` as install-host.sh asks it (root's docker), `{{json .}}` as
        # install.sh's sandbox_docker.py does.
        self.stub("docker", 'case "$1 $2 $3" in "info --format {{json .}}") '
                            'echo \'{"Runtimes": {"runc": {}, "sysbox-runc": {}}}\' ;; "info --format"*) echo "runc sysbox-runc" ;;'
                            f' "ps -q "*) printf "%s" "{running}" ;; esac\n')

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
               "DOCKER_DAEMON_JSON": str(self.daemon), "LANG": "C.UTF-8", "CLAUDE_SANDBOX_BROKER": "",
               "SYSTEMD_RUNTIME_DIR": str(self.systemd), "SYSTEMD_UNIT_DIR": str(self.units),
               "SANDBOX_BROKER_DIR": str(self.broker)}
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
    assert done.keep == "40GB" and calls(done, "systemctl restart") == ["systemctl restart docker"]
    # The broker, not the docker group (#154): root's copy of it, on a socket only svc may open.
    assert calls(done, "usermod", "gpasswd") == []
    for name in ("broker.py", "sandbox_api.py"):  # the broker, and the API it shares with the client
        assert (host.broker / name).read_bytes() == (REPO / "src/broker" / name).read_bytes()
    socket_unit = (host.units / "claude-sandbox-broker.socket").read_text()
    assert "SocketUser=svc\nSocketMode=0600" in socket_unit and "ListenStream=/run/claude-sandbox/broker.sock" in socket_unit
    service = (host.units / "claude-sandbox-broker.service").read_text()
    assert f" -I {host.broker}/broker.py --user svc\n" in service and "KillMode=process" in service
    assert "systemctl enable --now claude-sandbox-broker.socket" in done.log
    assert "svc is not in the docker group" in done.stdout
    again = host.install_host()
    assert again.returncode == 0, again.stdout + again.stderr
    assert calls(again, "apt-get", "usermod", "systemctl restart", "systemctl daemon-reload", "systemctl enable",
                 "systemctl try-restart", "curl") == []
    assert "Docker's build cache keeps 40GB or more" in again.stdout
    assert "(installed" not in again.stdout and "added to" not in again.stdout and "set up" not in again.stdout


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


def test_a_new_broker_is_restarted_onto(host):
    host.root()
    assert host.install_host().returncode == 0
    (host.broker / "broker.py").write_text("# an older broker\n")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "systemctl daemon-reload", "systemctl try-restart") == [
        "systemctl daemon-reload", "systemctl try-restart claude-sandbox-broker.service"]
    assert (host.broker / "broker.py").read_bytes() == (REPO / "src/broker/broker.py").read_bytes()


def test_install_host_registers_the_orchestrator_as_a_system_service_of_the_checkout_it_is_given(host):
    """Where the user has no systemd user session (a web UI that is a system service), root's (ORC-88)."""
    host.root()
    plain = host.install_host()
    assert plain.returncode == 0 and not (host.units / "claude-sandbox-orchestrator.service").exists()
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.units / "claude-sandbox-orchestrator.service").read_text().splitlines()
    assert "User=svc" in unit and f'ExecStart="{REPO}/drivers/orchestrator/serve.sh"' in unit and "Restart=on-failure" in unit
    assert "WantedBy=multi-user.target" in unit
    assert "systemctl enable --now claude-sandbox-orchestrator.service" in done.log
    again = host.install_host("--checkout", REPO)
    assert again.returncode == 0, again.stdout + again.stderr
    assert calls(again, "systemctl daemon-reload", "systemctl enable", "systemctl try-restart") == []


def test_install_host_s_orchestrator_unit_runs_with_the_users_own_tools_from_any_checkout_path(host, tmp_path):
    """uv is in ~NAME/.local/bin; a path with a space stays one argument; a user unit beside it is said (ORC-88)."""
    host.root()
    home = tmp_path / "svc-home"
    (home / ".config/systemd/user").mkdir(parents=True)
    (home / ".config/systemd/user/claude-sandbox-orchestrator.service").write_text("[Service]\n")
    host.stub("getent", f'[ "$1 $2" = "passwd svc" ] && echo "svc:x:1001:1001::{home}:/bin/sh"\n')
    checkout = tmp_path / "my checkout"
    (checkout / "drivers/orchestrator").mkdir(parents=True)
    (checkout / "drivers/orchestrator/serve.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/orchestrator/serve.sh").chmod(0o755)
    done = host.install_host("--checkout", checkout)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.units / "claude-sandbox-orchestrator.service").read_text().splitlines()
    assert f'ExecStart="{checkout}/drivers/orchestrator/serve.sh"' in unit
    assert next(u for u in unit if u.startswith("Environment=")).startswith(f'Environment="PATH={home}/.local/bin:')
    assert "svc also has a user unit claude-sandbox-orchestrator.service" in done.stderr


def test_install_host_refuses_a_checkout_without_the_orchestrator_before_changing_anything(host, tmp_path):
    host.root()
    host.cache("2GB")
    done = host.install_host("--checkout", tmp_path / "elsewhere")
    assert done.returncode == 1 and "--checkout" in done.stderr and "drivers/orchestrator/serve.sh" in done.stderr
    assert calls(done, "apt-get", "curl", "dpkg", "docker", "systemctl", "usermod", "gpasswd") == [] and done.keep == "2GB"


def test_install_host_without_systemd_says_the_orchestrator_is_not_registered(host):
    host.root()
    host.systemd.rmdir()
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "claude-sandbox-orchestrator.service not registered" in done.stderr
    assert not (host.units / "claude-sandbox-orchestrator.service").exists()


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
    host.root()
    host.sysbox.write_text("0.6.7.linux")
    host.stub("curl", '[ "$1" = -fsSLo ] && echo deb >"$2"\nexit 0\n')
    host.docker(running="abc123")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert "Sysbox 0.6.7.linux is installed, not the pinned 0.7.1" in done.stderr
    assert calls(done, "apt-get remove", "apt-get install") == []
    host.docker()
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0, done.stdout + done.stderr
    sysbox = [c for c in calls(done, "apt-get remove", "apt-get install") if "sysbox" in c]
    assert sysbox[0] == "apt-get remove -y sysbox-ce" and sysbox[1].endswith("/sysbox.deb") and len(sysbox) == 2
    # The pinned one installed, nothing changes.
    host.sysbox.write_text("0.7.1.linux")
    done = host.install_host("--sysbox-version", "0.7.1")
    assert done.returncode == 0 and calls(done, "apt-get", "curl") == []


# --- install.sh --------------------------------------------------------------------------------

def test_with_the_host_ready_it_installs_without_calling_sudo(host):
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "does not answer" not in done.stderr and "does not list it as a runtime" not in done.stderr
    # Nothing machine-wide: a user's own service (the orchestrator's, systemctl --user) is not root's,
    # and `systemctl cat` only reads whether root registered it (install-host.sh --checkout).
    assert [c for c in calls(done, "sudo", "apt-get", "usermod", "systemctl") if not c.startswith(("systemctl --user", "systemctl cat "))] == []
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
    assert done.keep == "2GB" and [c for c in calls(done, "sudo", "systemctl") if not c.startswith(("systemctl --user", "systemctl cat "))] == ["sudo -n true"]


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


def test_bind_has_the_web_service_listen_there_saying_it_has_no_login(host):
    # Node and npm that build nothing; a systemd user session to register the service with.
    host.stub("node", 'case "$1" in -p) echo 1 ;; *) echo v22.0.0 ;; esac\n')
    host.stub("npm", 'echo 10.0.0\n')
    host.stub("systemctl", 'case "$*" in *cat*) exit 1 ;; esac\n')
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--bind", "box.vpn.example")
    assert done.returncode == 0, done.stdout + done.stderr
    dropin = (host.tmp / "home/.config/systemd/user/claude-sandbox-web.service.d/bind.conf").read_text()
    # main.py refuses an address off loopback without it: serve-oauth.sh is the way with a login.
    assert dropin.splitlines()[-1] == f"ExecStart={REPO}/drivers/web/serve.sh --bind box.vpn.example --insecure-no-login"


def test_the_orchestrator_service_is_a_user_service_of_this_checkout_web_ui_or_not(host):
    """One per user: what serves the orchestrator runs' sockets, run.sh's as the web UI's."""
    host.stub("systemctl", 'case "$*" in *cat*) exit 1 ;; esac\n')
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--no-web")
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service").read_text()
    assert f"ExecStart={REPO}/drivers/orchestrator/serve.sh" in unit.splitlines() and "Restart=on-failure" in unit
    assert "systemctl --user enable --now claude-sandbox-orchestrator.service" in done.log
    assert not (host.tmp / "home/.config/systemd/user/claude-sandbox-web.service").exists()


def test_a_system_orchestrator_service_is_left_be_without_a_user_one_beside_it(host):
    """install-host.sh --checkout's (ORC-90): two services would want the one socket."""
    host.stub("systemctl", 'case "$1 $2" in "--user cat") exit 1 ;; "cat claude-sandbox-orchestrator.service") exit 0 ;; esac\n')
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "claude-sandbox-orchestrator.service (system service)" in done.stdout
    assert not (host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service").exists()
    assert calls(done, "systemctl --user enable", "systemctl --user daemon-reload") == []


def test_a_user_orchestrator_unit_beside_a_system_one_is_disabled(host):
    """Both would want the one socket: the second to start fails, and restarts, forever (ORC-90)."""
    user_unit = host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service"
    user_unit.parent.mkdir(parents=True)
    user_unit.write_text(f"[Service]\nExecStart={REPO}/drivers/orchestrator/serve.sh\n")
    host.stub("systemctl", 'case "$1 $2" in "cat claude-sandbox-orchestrator.service") exit 0 ;; esac\n')
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "systemctl --user disable --now claude-sandbox-orchestrator.service" in done.log
    assert not user_unit.exists() and "claude-sandbox-orchestrator.service (system service)" in done.stdout


def test_where_systemd_does_not_run_a_missing_orchestrator_service_is_only_said(host):
    """A container, WSL without systemd: install-host.sh could not register it either (ORC-89)."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "claude-sandbox-orchestrator.service not registered" in done.stderr


def test_without_a_user_session_or_a_system_service_it_fails_naming_install_host_with_the_checkout(host):
    """Not a warning the dashboard's update would pass over (ORC-89): orchestrator runs would all fail."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    done = host.install()
    assert done.returncode == 1
    assert f"sudo {HOST_CMD} --checkout {REPO}" in done.stderr  # no space in it: %q leaves it as it is
    assert not (host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service").exists()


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
    assert json.loads((config / "projects/app.json").read_text()) == {
        "group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/o/app.git"}}}
    assert json.loads((config / "settings.json").read_text()) == {"groups": ["home", "work"], "agents": {}}
    (config / "projects/app.json").write_text('{"group": "work"}')  # yours since: kept (INST-45)
    assert host.install("--group", "work", "--project", checkout).returncode == 0
    assert json.loads((config / "settings.json").read_text())["groups"] == ["home", "work"]  # once
    assert (config / "projects/app.json").read_text() == '{"group": "work"}'


def test_a_project_without_a_group_stops_before_anything_changes(host):
    (checkout := host.tmp / "app").mkdir()
    done = host.install("--project", checkout)
    assert done.returncode == 1 and "--project needs --group NAME" in done.stderr
    assert done.log == [] and not (host.tmp / "home").exists()
