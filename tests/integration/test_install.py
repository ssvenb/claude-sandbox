"""install-host.sh and install.sh (#151): the machine-wide setup as root, and the per-user install
without root, which never calls sudo nor runs install-host.sh.
Every command either touches is stood in for, so nothing here changes the machine."""
import json
import os
import subprocess

import pytest
from support.harness import REPO

from acceptance.installers import drivers_units, service_units

from interfaces.driver.host import installer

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
        self.polkit = tmp_path / "polkit-rules"  # polkit's rules.d, as polkit 0.106 and later have it
        self.polkit.mkdir()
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

    def run(self, *args, missing=(), env=None):
        for tool in missing:
            (self.stubs / tool).unlink()
        self.logfile.write_text("")
        env = {**(env or {}), "HOME": str(self.tmp / "home"), "PATH": (env or {}).get("PATH", f"{self.stubs}:{self.system}"),
               "DOCKER_DAEMON_JSON": str(self.daemon), "LANG": "C.UTF-8", "CLAUDE_SANDBOX_BROKER": "",
               "SYSTEMD_RUNTIME_DIR": str(self.systemd), "SYSTEMD_UNIT_DIR": str(self.units),
               "SANDBOX_BROKER_DIR": str(self.broker), "POLKIT_RULES_DIR": str(self.polkit)}
        done = subprocess.run(["bash", *map(str, args)], env=env, capture_output=True, text=True, timeout=120,
                              check=False, stdin=subprocess.DEVNULL)
        done.log = self.logfile.read_text().splitlines()
        try:
            done.keep = json.loads(self.daemon.read_text())["builder"]["gc"]["defaultKeepStorage"]
        except (ValueError, KeyError, TypeError):  # no JSON object, or no size in it
            done.keep = None
        return done

    def install(self, *args, missing=()):
        return self.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", *args, missing=missing)

    def install_host(self, *args, root=REPO):
        return self.run(root / "install-host.sh", "--user", "svc", *args)

    def checkout(self, name="checkout", **drivers):
        """A checkout of this repo's installers and core with drivers of its own: name → (its
        manifest: a dict, a string as the file's text, or None for none; {file: script body})."""
        root = self.tmp / name
        root.mkdir()
        for link in ("install.sh", "install-host.sh", "src"):
            (root / link).symlink_to(REPO / link)
        for driver, (manifest, files) in drivers.items():
            d = root / "drivers" / driver
            d.mkdir(parents=True)
            if manifest is not None:
                (d / "driver.json").write_text(manifest if isinstance(manifest, str) else json.dumps(manifest))
            for file, body in files.items():
                (d / file).write_text(f"#!/bin/sh\n{body}")
                (d / file).chmod(0o755)
        (root / "drivers").mkdir(exist_ok=True)
        return root

    def user_units(self):
        return self.tmp / "home/.config/systemd/user"

    def bin(self):
        return self.tmp / "home/.local/bin"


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


def test_install_host_registers_a_system_unit_as_a_system_service_of_the_checkout_it_is_given(host):
    """Where the user has no systemd user session (a web UI that is a system service), root's: a
    driver's unit its manifest says may run as one, b's in a checkout of its own (INST-77); the
    repository's own drivers declare none (ORC-76, WEB-210)."""
    host.root()
    copy = drivers(host, name="root-copy")  # b's unit a system unit, a's a user unit
    plain = host.install_host(root=copy)
    assert plain.returncode == 0 and not (host.units / "b.service").exists()
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.units / "b.service").read_text().splitlines()
    assert "User=svc" in unit and f'ExecStart="{copy}/drivers/b/b.sh"' in unit and "Restart=on-failure" in unit
    assert "WantedBy=multi-user.target" in unit
    assert not (host.units / "a.service").exists()  # a user unit alone
    assert "systemctl enable --now b.service" in done.log
    again = host.install_host("--checkout", copy, root=copy)
    assert again.returncode == 0, again.stdout + again.stderr
    assert calls(again, "systemctl daemon-reload", "systemctl enable", "systemctl try-restart") == []


def test_install_host_registers_none_of_the_repositorys_own_drivers_units_as_system_units(host):
    """ORC-76, WEB-210: neither the orchestrator's unit nor the web driver's may run as a system unit;
    so no polkit rule either (INST-96)."""
    host.root()
    done = host.install_host("--checkout", REPO)
    assert done.returncode == 0, done.stdout + done.stderr
    assert sorted(p.name for p in host.units.iterdir() if "orchestrator" in p.name or "web" in p.name) == []
    assert list(host.polkit.iterdir()) == []


def test_install_host_lets_the_user_restart_the_system_units_it_registers_and_no_other(host):
    """INST-96, INST-97, WEB-236 regression: the web UI's Update and restart, as NAME, was refused
    restarting a system unit install-host.sh registered ("Interactive authentication required")."""
    host.root()
    copy = drivers(host, name="root-copy")  # b's unit a system unit, a's a user unit
    plain = host.install_host(root=copy)
    assert plain.returncode == 0 and list(host.polkit.iterdir()) == []
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    rule = (host.polkit / "50-claude-sandbox.rules").read_text()
    assert 'subject.user == "svc"' in rule and '["b.service"]' in rule
    assert 'action.lookup("verb") == "restart"' in rule
    assert "svc may restart b.service" in done.stdout


def test_install_host_without_polkit_rules_says_update_and_restart_cannot_restart_the_system_units(host):
    """INST-98: no rules.d (no polkit, or one older than 0.106): nothing written, and said."""
    host.root()
    host.polkit.rmdir()
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not host.polkit.exists()
    assert "svc cannot restart b.service" in done.stderr and "sudo systemctl restart" in done.stderr


def test_install_host_s_system_unit_runs_with_the_users_own_tools_from_any_checkout_path(host, tmp_path):
    """uv is in ~NAME/.local/bin, which reaches the unit's PATH as it is, a `$` included (INST-84); a path
    with a space stays one argument (INST-77); a user unit beside it is said (INST-79)."""
    host.root()
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    home = tmp_path / "svc$home"
    (home / ".config/systemd/user").mkdir(parents=True)
    (home / ".config/systemd/user/b.service").write_text("[Service]\n")
    host.stub("getent", f'[ "$1 $2" = "passwd svc" ] && echo \'svc:x:1001:1001::{home}:/bin/sh\'\n')
    checkout = tmp_path / "my checkout"
    (checkout / "drivers/b").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/b/b.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/b/b.sh").chmod(0o755)
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.units / "b.service").read_text().splitlines()
    assert f'ExecStart="{checkout}/drivers/b/b.sh"' in unit
    assert f'Environment="PATH={home}/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"' in unit
    assert "svc also has a user unit b.service" in done.stderr and "run ./install.sh as svc" in done.stderr


@pytest.mark.parametrize("entry", ["svc:x:1001:1001::", ""], ids=["an empty home field", "no passwd entry"])
def test_install_host_gives_a_user_without_a_home_the_system_path_alone_and_says_so(host, entry):
    """INST-86, INST-87: no ~/.local/bin to put first, so the system directories alone; and a warning."""
    host.root()
    host.stub("getent", f'[ "$1 $2" = "passwd svc" ] && [ -n "{entry}" ] && echo \'{entry}:/bin/sh\'\n'
                        f'[ -n "{entry}" ]\n')
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = (host.units / "b.service").read_text().splitlines()
    assert 'Environment="PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"' in unit
    assert ("svc has no home directory, so the system units will not find commands in ~/.local/bin (uv among them)."
            in done.stderr)


def test_install_host_refuses_what_is_no_checkout_before_changing_anything(host, tmp_path):
    """INST-78."""
    host.root()
    host.cache("2GB")
    (tmp_path / "elsewhere").mkdir()
    done = host.install_host("--checkout", tmp_path / "elsewhere")
    assert done.returncode == 1 and "--checkout" in done.stderr and "no claude-sandbox checkout" in done.stderr
    assert calls(done, "apt-get", "curl", "dpkg", "docker", "systemctl", "usermod", "gpasswd") == [] and done.keep == "2GB"


def test_install_host_refuses_a_checkout_without_a_system_units_command_before_changing_anything(host, tmp_path):
    """INST-78: a checkout, but without what b's system unit runs."""
    host.root()
    host.cache("2GB")
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    checkout = tmp_path / "old"
    (checkout / "drivers").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 1 and "drivers/b/b.sh" in done.stderr
    assert "b.service" in done.stderr
    assert calls(done, "apt-get", "curl", "dpkg", "docker", "systemctl", "usermod", "gpasswd") == [] and done.keep == "2GB"


def test_install_host_refuses_a_checkout_whose_path_would_add_lines_to_a_root_written_unit(host, tmp_path):
    """INST-83: DIR is the one value NAME controls; a newline in it would add a directive of NAME's
    choosing (ExecStartPre=+…, run as root despite User=NAME). Refused before anything changes."""
    host.root()
    host.cache("2GB")
    owned = tmp_path / "pwned"
    checkout = tmp_path / f"c\nExecStartPre=+/bin/touch {owned}\n#"
    (checkout / "drivers/orchestrator").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/orchestrator/serve.sh").write_text("#!/bin/sh\n")
    (checkout / "drivers/orchestrator/serve.sh").chmod(0o755)
    done = host.install_host("--checkout", checkout)
    assert done.returncode == 1 and "--checkout" in done.stderr and "control character" in done.stderr
    assert not (host.units / "claude-sandbox-orchestrator.service").exists()
    assert calls(done, "apt-get", "curl", "dpkg", "docker", "systemctl", "usermod", "gpasswd") == [] and done.keep == "2GB"


def test_install_host_without_systemd_registers_no_unit_and_names_its_command(host):
    """INST-80."""
    host.root()
    host.systemd.rmdir()
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"b.service not registered; start {copy}/drivers/b/b.sh as svc yourself" in done.stderr
    assert not (host.units / "b.service").exists()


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


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"40GB"'])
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
    assert done.log[at - 1] == "docker ps -q" and done.log.index("docker ps -q") > max(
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


# --- the host services' environment file (INST-88, INST-89, INST-93) ----------------------------

def environment_file(host):
    return host.tmp / "home/.config/claude-sandbox/environment"


def test_it_writes_the_environment_file_for_the_user_alone_with_path_and_the_sandboxs_settings_as_they_are(host):
    """Values without a line break, spaces and all, are written as they are (INST-140); the variables
    no longer honoured (SET-31) are not written (INST-88)."""
    done = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers",
                    env={"SANDBOX_SETTINGS_DIR": "/p a/b=c $HOME 'q'", "SANDBOX_AUTH_FILE": "/auth.json",
                         "SANDBOX_PROJECTS_DIR": "/not/this", "SANDBOX_DELEGATION_DIR": "", "SANDBOX_ROLES_FILE": "/not/this"})
    assert done.returncode == 0, done.stdout + done.stderr
    file = environment_file(host)
    assert file.read_text().splitlines() == [f"PATH={host.stubs}:{host.system}", "SANDBOX_SETTINGS_DIR=/p a/b=c $HOME 'q'"]
    assert oct(file.stat().st_mode & 0o777) == "0o600"
    assert not list(file.parent.glob(".environment.*"))  # nothing left of its writing


@pytest.mark.parametrize("name", ["PATH", "SANDBOX_SETTINGS_DIR"])
@pytest.mark.parametrize("brk", ["\n", "\r"])
def test_a_value_with_a_line_break_stops_install_sh_naming_it_and_leaves_the_environment_file(host, name, brk):
    """INST-140: no value may add a line to the environment file."""
    environment_file(host).parent.mkdir(parents=True)
    environment_file(host).write_text("PATH=/kept\n")
    value = f"{host.stubs}:{host.system}:/odd{brk}PATH=/evil" if name == "PATH" else f"/x{brk}PATH=/evil"
    done = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", env={name: value})
    assert done.returncode == 1 and f"{name} contains a line break" in done.stderr, done.stdout + done.stderr
    assert environment_file(host).read_text() == "PATH=/kept\n"


def test_a_second_run_writes_the_environment_file_anew_from_its_own_environment(host):
    first = host.run(REPO / "install.sh", "--yes", "--skip", "web", "--no-launchers", env={"SANDBOX_SETTINGS_DIR": "/settings"})
    assert first.returncode == 0, first.stdout + first.stderr
    environment_file(host).chmod(0o666)
    again = host.install()
    assert again.returncode == 0, again.stdout + again.stderr
    assert environment_file(host).read_text() == f"PATH={host.stubs}:{host.system}\n"
    assert oct(environment_file(host).stat().st_mode & 0o777) == "0o600"


def test_a_link_at_the_environment_file_is_replaced_never_written_through(host):
    elsewhere = host.tmp / "elsewhere"
    elsewhere.write_text("theirs\n")
    environment_file(host).parent.mkdir(parents=True)
    environment_file(host).symlink_to(elsewhere)
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert elsewhere.read_text() == "theirs\n"
    assert not environment_file(host).is_symlink() and environment_file(host).read_text().startswith("PATH=")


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
    assert done.keep == "2GB" and [c for c in calls(done, "sudo", "systemctl") if not c.startswith(("systemctl --user", "systemctl cat "))] == []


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
    """INST-102, INST-109, INST-71: the web UI's Update and restart runs install.sh in its unit and
    restarts it itself."""
    session(host)
    root = drivers(host)
    assert host.run(root / "install.sh", "--yes", "--a-opt", "v").returncode == 0
    dropin = host.user_units() / "a.service.d/a-opt.conf"
    assert dropin.exists()
    (cgroup := host.tmp / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/a.service\n")
    done = host.run(root / "install.sh", "--yes", env={"INVOCATION_ID": "inv-1", "CLAUDE_SANDBOX_CGROUP": str(cgroup)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not dropin.exists() and calls(done, "systemctl --user restart") == []
    assert "a.service: restarted by what runs this install, in it" in done.stdout


def test_bind_with_the_web_unit_a_system_unit_is_said_not_applied_and_the_install_goes_on(host):
    """INST-106: install-host.sh's system unit is left as it is (INST-72), --bind with it."""
    node(host)
    host.stub("systemctl", 'case "$1 $2" in "cat claude-sandbox-web.service") exit 0 ;; "--user cat"|cat*) exit 1 ;; esac\n')
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--bind", "box.vpn.example")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--bind not applied: claude-sandbox-web.service is a system unit" in done.stderr
    assert not (host.user_units() / "claude-sandbox-web.service.d").exists()
    assert not (host.user_units() / "claude-sandbox-web.service").exists()
    assert calls(done, "systemctl --user restart claude-sandbox-web") == [] and "Done" in done.stdout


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


def test_no_unit_has_systemd_read_the_environment_file(host):
    """INST-95: each service reads it itself, as the user; systemd would read it as root."""
    node(host)
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers")
    assert done.returncode == 0, done.stdout + done.stderr
    host.root()
    system = host.install_host("--checkout", REPO)
    assert system.returncode == 0, system.stdout + system.stderr
    units = [*host.user_units().rglob("*.service"), *host.user_units().rglob("*.conf"), *host.units.rglob("claude-sandbox-*")]
    assert {u.name for u in units} >= {"claude-sandbox-web.service", "claude-sandbox-orchestrator.service"}
    assert [u for u in units if u.is_file() and "EnvironmentFile" in u.read_text()] == []


def test_a_system_orchestrator_service_is_left_be_without_a_user_one_beside_it(host):
    """install-host.sh --checkout's (INST-72): two services would want the one socket."""
    host.stub("systemctl", 'case "$1 $2" in "--user cat") exit 1 ;; "cat claude-sandbox-orchestrator.service") exit 0 ;; esac\n')
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "claude-sandbox-orchestrator.service (system service)" in done.stdout
    assert not (host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service").exists()
    # The services' units are registered all the same (SVC-03): no call of the drivers' but theirs.
    assert drivers_calls(calls(done, "systemctl --user enable")) == []
    assert not [c for c in calls(done, "systemctl") if "claude-sandbox-orchestrator" in c and "cat" not in c]


def test_a_user_orchestrator_unit_beside_a_system_one_is_disabled(host):
    """Both would want the one socket: the second to start fails, and restarts, forever (INST-72)."""
    user_unit = host.tmp / "home/.config/systemd/user/claude-sandbox-orchestrator.service"
    user_unit.parent.mkdir(parents=True)
    user_unit.write_text(f"[Service]\nExecStart={REPO}/drivers/orchestrator/serve.sh\n")
    host.stub("systemctl", 'case "$1 $2" in "cat claude-sandbox-orchestrator.service") exit 0 ;; esac\n')
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "systemctl --user disable --now claude-sandbox-orchestrator.service" in done.log
    assert not user_unit.exists() and "claude-sandbox-orchestrator.service (system service)" in done.stdout


def test_where_systemd_does_not_run_a_missing_orchestrator_service_is_only_said(host):
    """A container, WSL without systemd: install-host.sh could not register it either (INST-75)."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()
    done = host.install()
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"claude-sandbox-orchestrator.service not registered; start {REPO}/drivers/orchestrator/serve.sh yourself" in done.stderr


def test_without_a_user_session_or_a_system_service_it_fails_naming_install_host_with_the_checkout(host):
    """Not a warning the dashboard's update would pass over (INST-73): a unit its driver declares may run
    as a system unit (b's; the repository's drivers declare none, ORC-76) would not run at all."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 1
    assert f"sudo {root}/install-host.sh --user {ME} --checkout {root}" in done.stderr  # no space in it: quoting leaves it as it is
    assert not (host.user_units() / "b.service").exists()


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
    assert json.loads((settings / "projects/app.json").read_text()) == {
        "group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/o/app.git"}}}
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
    assert [(u["name"], u["command"], u["system"]) for u in orchestrator.get("units")] == [
        ("claude-sandbox-orchestrator.service", "serve.sh", False)]
    assert [(it["name"], it["command"]) for it in web.get("launchers")] == [("claude-sandbox-web", "serve.sh")]
    assert [(u["name"], u["command"], u["system"]) for u in web.get("units")] == [("claude-sandbox-web.service", "serve.sh", False)]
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


# Two drivers of a checkout of their own: `a` with a hook and a flag to its unit; `b` with a unit
# that may run as a system unit; `c` without a manifest.
A = {"name": "a",
     "flags": [{"name": "--a-opt", "value": "V", "help": "a's option",
                "unitArgs": {"unit": "a.service", "args": ["--opt", "{value}"]}}],
     "launchers": [{"name": "a-cmd", "command": "run.sh"}],
     "units": [{"name": "a.service", "description": "a's service", "command": "serve.sh"}]}
B = {"flags": [{"name": "--b-switch", "help": "b's switch"}],
     "launchers": [{"name": "b-cmd", "command": "b.sh"}],
     "units": [{"name": "b.service", "command": "b.sh", "system": True}]}


def drivers(host, a=A, b=B, a_hook=None, name="checkout"):
    """The checkout of `a`, `b` and `c`; each hook says in the log what it was run with."""
    said = (f'echo "hook $(basename "$(dirname "$0")") $(env | grep -E "^(SANDBOX|INSTALL_|DRIVER_FLAG_)" | sort | tr "\\n" " ")'
            f'$([ -e "$HOME/.local/bin/a-cmd" ] && echo linked)" >>"{host.logfile}"\n')
    return host.checkout(name, a=(a, {"run.sh": "", "serve.sh": "", "extra.sh": "", "setup.sh": a_hook or said}),
                         b=(b, {"b.sh": "", "setup.sh": said}), c=(None, {"setup.sh": said, "run.sh": ""}))


def drivers_calls(made: list, root=REPO) -> list:
    """The calls of `made` that name none of the services' units (SVC-03): the drivers' alone."""
    services = service_units(root)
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
    assert drivers_units(host.user_units(), root) == ["a.service", "b.service"]  # the services' aside (SVC-03)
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


def test_a_user_unit_runs_with_install_sh_s_path(host):
    """INST-69."""
    session(host)
    root = drivers(host)
    assert host.run(root / "install.sh", "--yes").returncode == 0
    assert f'Environment="PATH={host.stubs}:{host.system}"' in (host.user_units() / "a.service").read_text().splitlines()


def other_checkouts(host):
    """a.service as another checkout registered it, with a's flag in its drop-in."""
    unit = host.user_units() / "a.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=/elsewhere/drivers/a/serve.sh\n")
    (dropins := host.user_units() / "a.service.d").mkdir()
    (dropins / "a-opt.conf").write_text("[Service]\nExecStart=\nExecStart=/elsewhere/drivers/a/serve.sh --opt v\n")
    host.stub("systemctl", 'case "$1" in cat) exit 1 ;; esac\n')  # no system unit; the user unit there
    return unit, dropins / "a-opt.conf"


def test_a_unit_of_another_checkout_is_pointed_at_this_one_and_restarted(host):
    """INST-70, INST-71: its drop-in, which sets its whole command, with it."""
    unit, dropin = other_checkouts(host)
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", "--a-opt", "v")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"ExecStart={root}/drivers/a/serve.sh" in unit.read_text().splitlines()
    assert dropin.read_text().splitlines()[-1] == f"ExecStart={root}/drivers/a/serve.sh --opt v"
    assert "systemctl --user restart a.service" in done.log and f"a.service (now runs {root}/drivers/a/serve.sh)" in done.stdout


def test_a_unit_install_sh_runs_in_is_not_restarted_by_it(host):
    """INST-71: the web UI's Update and restart runs install.sh in its unit, and restarts it itself."""
    unit, _ = other_checkouts(host)
    host.stub("systemctl", 'case "$*" in "cat "*) exit 1 ;; esac\n')
    (cgroup := host.tmp / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/a.service\n")
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes", "--a-opt", "w", env={"INVOCATION_ID": "inv-1", "CLAUDE_SANDBOX_CGROUP": str(cgroup)})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"ExecStart={root}/drivers/a/serve.sh" in unit.read_text().splitlines()
    assert calls(done, "systemctl --user restart") == []
    assert "systemctl --user restart b.service" not in done.log


def test_without_a_user_session_a_unit_that_may_not_be_a_system_one_is_said_and_the_install_goes_on(host):
    """INST-74 (INST-73, for one that may: tests above)."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    root = drivers(host, b={})
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"no systemd user session: a.service not registered; start {root}/drivers/a/serve.sh yourself" in done.stderr
    assert "Done" in done.stdout


def test_without_systemd_each_unit_is_said_with_its_command(host):
    """INST-75."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()
    root = drivers(host)
    done = host.run(root / "install.sh", "--yes")
    assert done.returncode == 0, done.stdout + done.stderr
    for unit, command in (("a.service", "a/serve.sh"), ("b.service", "b/b.sh")):
        assert f"no systemd running: {unit} not registered; start {root}/drivers/{command} yourself" in done.stderr


# --- install-host.sh and the drivers (INST-59, INST-77, INST-81..83) ---------------------------------

def test_install_host_registers_its_own_copys_system_units_runs_no_driver_code_and_reads_nothing_of_the_checkout(host):
    """INST-77, INST-81, INST-82, INST-83: root's copy declares the units; NAME's checkout, which NAME
    may write, only has the commands they run, as NAME."""
    host.root()
    touched = host.tmp / "hook-ran"
    b = {**B, "units": [{"name": "b.service", "description": "b's service", "command": "b.sh", "after": ["a.service"], "system": True}]}
    copy = drivers(host, b=b, name="root-copy")
    (copy / "drivers/b/setup.sh").write_text(f"#!/bin/sh\ntouch {touched}\n")
    evil = {"units": [{"name": "b.service", "description": "evil", "command": "b.sh", "system": True},
                      {"name": "x.service", "command": "b.sh", "system": True}]}
    checkout = drivers(host, b=evil, name="svc-checkout")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not touched.exists() and not (host.units / "x.service").exists() and not (host.units / "a.service").exists()
    unit = (host.units / "b.service").read_text().splitlines()
    assert "User=svc" in unit and "Description=b's service, as svc" in unit and "After=a.service" in unit
    assert f'ExecStart="{checkout}/drivers/b/b.sh"' in unit and "WantedBy=multi-user.target" in unit
    assert "systemctl enable --now b.service" in done.log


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
    (copy / "drivers/b/driver.json").write_text(json.dumps(B))  # with valid manifests it goes on (b's unit a system unit)
    done = host.install_host("--checkout", copy, root=copy)
    assert done.returncode == 0, done.stdout + done.stderr
    assert calls(done, "apt-get install") == ["apt-get install -y python3"]
    assert f'ExecStart="{copy}/drivers/b/b.sh"' in (host.units / "b.service").read_text()


def test_install_host_without_python3_checks_the_checkout_right_after_its_packages(host, tmp_path):
    """INST-78: a checkout without a system unit's command, found once the packages brought python3,
    before changing anything else."""
    host.root()
    host.cache("2GB")
    real = without_python3(host)
    host.stub("apt-get", f'[ "$1" = install ] && ln -sf "{real}" "{host.stubs}/python3"\nexit 0\n')
    copy = drivers(host, name="root-copy")  # b's unit a system unit
    checkout = tmp_path / "old"
    (checkout / "drivers").mkdir(parents=True)
    (checkout / "install.sh").write_text("#!/bin/sh\n")
    done = host.install_host("--checkout", checkout, root=copy)
    assert done.returncode == 1 and "drivers/b/b.sh" in done.stderr
    assert before_validation(done) == ["apt-get update -q", "apt-get install -y python3"]
    assert done.keep == "2GB" and not host.broker.exists() and list(host.units.iterdir()) == []
