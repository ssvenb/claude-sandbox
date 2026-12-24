"""The services' systemd user units and the service key, as install.sh installs them (REQUIREMENTS.md ›
Services › Service daemons: SVC-03..SVC-06, the sandbox service's SBX-07, the polling service's POLL-01,
the credential proxy's CPX-01, the delegation service's ORC-58 and the orchestrator driver's ORC-76; SECURITY.md: SVC-29, SEC-99, and the user's
job executor's, JOB-03), over a host of stand-ins
(installers.py): the unit files install.sh writes and the systemctl and loginctl calls it makes."""
import os
import shutil
import stat
import time

import pytest
from support.harness import REPO

from acceptance.installers import ME, calls, drivers, systemd_value
from acceptance.services import (AGENT, CREDPROXY, EXECUTOR, EXECUTOR_UNIT, POLL, SANDBOX, data_folder, manifest,
                                 manifest_file, token)
from acceptance.delegation_service import DELEGATION, SERVICE_UNIT

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")

UNIT = (manifest() or {}).get("name", "claude-sandbox-credentials.service")
DATA_UNIT = (manifest(data_folder()) or {}).get("name", "claude-sandbox-plugin-data.service")


def no_systemd(host):
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
    host.systemd.rmdir()


# --- SVC-03 ----------------------------------------------------------------------------------------

def test_SVC_03_install_sh_registers_the_credentials_services_user_unit_enabled_and_started(host):
    """SVC-03, SVC-02: the unit service.json names, running its command in this checkout with
    install.sh's PATH (as INST-69), enabled and started after the drivers' units."""
    assert manifest() is not None, "SVC-02: src/services/credentials/service.json is missing"
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / UNIT
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/credentials/" in start, start
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enables = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {UNIT}" in enables, enables
    assert enables.index(f"systemctl --user enable --now {UNIT}") > enables.index("systemctl --user enable --now a.service"), \
        f"SVC-03: the service's unit before the drivers': {enables}"


def test_SVC_03_install_sh_registers_the_plugin_data_services_user_unit_enabled_and_started(host):
    """SVC-03, SVC-02 (part 2): the plugin data service's unit, as its service.json names it, running its
    command in this checkout with install.sh's PATH, enabled and started after the drivers' units."""
    assert manifest(data_folder()) is not None, f"SVC-02: src/services/{data_folder()}/service.json is missing"
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / DATA_UNIT
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/{data_folder()}/" in start, start
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enables = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {DATA_UNIT}" in enables, enables
    assert enables.index(f"systemctl --user enable --now {DATA_UNIT}") > enables.index("systemctl --user enable --now a.service"), \
        f"SVC-03: the service's unit before the drivers': {enables}"


@pytest.mark.parametrize("folder", [SANDBOX[0], AGENT[0]], ids=["sandbox", "agent"])
def test_SVC_03_SBX_07_install_sh_registers_the_sandbox_and_agent_services_user_units_enabled_and_started(host, folder):
    """SVC-03, SVC-02 (part 3), SBX-07: the sandbox service's unit (the session daemon's) and the agent
    service's, as their service.json names them, each running its command in this checkout with
    install.sh's PATH, enabled and started after the drivers' units."""
    found = manifest(folder)
    assert found is not None, f"SVC-02: {manifest_file(folder)} is missing"
    name = found["name"]
    others = {(manifest(f) or {}).get("name") for f in ("credentials", data_folder(), SANDBOX[0], AGENT[0]) if f != folder}
    assert name not in others, f"SVC-02: {name} is another service's unit too"
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / name
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/{folder}/" in start, start
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enables = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {name}" in enables, enables
    assert enables.index(f"systemctl --user enable --now {name}") > enables.index("systemctl --user enable --now a.service"), \
        f"SVC-03: the service's unit before the drivers': {enables}"


@pytest.mark.parametrize("folder", [POLL[0], CREDPROXY[0]], ids=["poll", "credproxy"])
def test_SVC_03_POLL_01_CPX_01_install_sh_registers_the_polling_service_and_credential_proxy_user_units(host, folder):
    """SVC-03, SVC-02 (part 4), POLL-01, CPX-01: the polling service's unit and the credential proxy's,
    as their service.json names them, each running its command in this checkout with install.sh's
    PATH, enabled and started after the drivers' units."""
    found = manifest(folder)
    assert found is not None, f"SVC-02: {manifest_file(folder)} is missing"
    name = found["name"]
    others = {(manifest(f) or {}).get("name") for f in ("credentials", data_folder(), SANDBOX[0], AGENT[0], POLL[0],
                                                         CREDPROXY[0]) if f != folder}
    assert name not in others, f"SVC-02: {name} is another service's unit too"
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / name
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/{folder}/" in start, start
    # SVC-41, POLL-31, CPX-05: it names its jobs by their kind, for a job executor to run (JOB-01): neither its manifest
    # nor its unit names a command or a path of the driver interface's.
    assert "src/interfaces" not in manifest_file(folder).read_text() and "src/interfaces" not in start, \
        f"SVC-41: the service is handed a command of the driver interface's: {start}"
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enables = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {name}" in enables, enables
    assert enables.index(f"systemctl --user enable --now {name}") > enables.index("systemctl --user enable --now a.service"), \
        f"SVC-03: the service's unit before the drivers': {enables}"


ORC = "claude-sandbox-orchestrator.service"


def with_the_orchestrator_driver(host):
    """A checkout whose one driver is the repository's orchestrator driver: its driver.json as it is,
    a serve.sh."""
    return host.checkout(orchestrator=((REPO / "drivers/orchestrator/driver.json").read_text(), {"serve.sh": ""}))


def test_ORC_58_SVC_03_install_sh_registers_the_delegation_services_user_unit_enabled_and_started(host):
    """ORC-58, SVC-03, SVC-02: the delegation service's unit, claude-sandbox-delegation.service, as its
    service.json names it, running its command in this checkout with install.sh's PATH, enabled and
    started after the drivers' units."""
    found = manifest(DELEGATION[0])
    assert found is not None, f"ORC-58, SVC-02: {manifest_file(DELEGATION[0])} is missing"
    assert found["name"] == SERVICE_UNIT, f"ORC-58: {found}"
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / SERVICE_UNIT
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/{DELEGATION[0]}/" in start, start
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enables = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {SERVICE_UNIT}" in enables, enables
    assert enables.index(f"systemctl --user enable --now {SERVICE_UNIT}") > enables.index("systemctl --user enable --now a.service"), \
        f"SVC-03: the service's unit before the drivers': {enables}"


def test_ORC_76_install_sh_registers_the_orchestrator_driver_as_a_user_unit_enabled_and_started(host):
    """ORC-76: the orchestrator driver is the user unit claude-sandbox-orchestrator.service, running its
    serve.sh in this checkout, enabled and started."""
    host.session()
    root = with_the_orchestrator_driver(host)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / ORC
    assert unit.is_file(), f"ORC-76: no {unit}"
    [start] = [it for it in unit.read_text().splitlines() if it.startswith("ExecStart=")]
    assert f"{root}/drivers/orchestrator/serve.sh" in start, start
    assert f"systemctl --user enable --now {ORC}" in calls(done, "systemctl --user enable"), done.log


def test_ORC_76_without_a_user_session_install_sh_goes_on_without_naming_install_host(host):
    """ORC-76, INST-74: where install.sh cannot register the orchestrator driver's user unit, it says
    so and goes on (exit 0), naming no `sudo ./install-host.sh`."""
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')  # no user session
    root = with_the_orchestrator_driver(host)
    done = host.install(root=root)
    said = done.stdout + done.stderr
    assert "install-host.sh" not in said, f"ORC-76: the orchestrator driver's unit is offered as a system unit:\n{said}"
    assert done.returncode == 0, f"ORC-76: install.sh stopped over the orchestrator driver's unit:\n{said}"
    assert ORC in said and "not registered" in said, said


# --- SVC-04 ----------------------------------------------------------------------------------------

def test_SVC_04_without_lingering_install_sh_stops_naming_enable_linger_before_any_service_unit(host):
    """SVC-04."""
    host.session()
    host.linger("no")
    done = host.install(root=drivers(host))
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"sudo loginctl enable-linger {ME}" in done.stdout + done.stderr
    assert not (host.user_units() / UNIT).exists()
    assert not [c for c in done.log if UNIT in c], done.log


# --- SVC-05 ----------------------------------------------------------------------------------------

def test_SVC_05_without_systemd_install_sh_registers_no_service_unit_says_why_and_goes_on(host):
    """SVC-05: no unit; said that the services need systemd and no run starts without them; exit 0."""
    no_systemd(host)
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (host.user_units() / UNIT).exists()
    assert not [c for c in done.log if UNIT in c], done.log
    said = (done.stdout + done.stderr).lower()
    assert "no run" in said and [line for line in said.splitlines() if "systemd" in line and "services" in line], \
        f"SVC-05: not said that the services need systemd and no run starts without them:\n{done.stdout}{done.stderr}"


# --- SVC-06 ----------------------------------------------------------------------------------------

def own_src(root):
    """The checkout's src/ a copy of its own (not a link to this one's), to change a service's file in."""
    (root / "src").unlink()
    shutil.copytree(REPO / "src", root / "src", ignore=shutil.ignore_patterns("tests", "__pycache__"))


def update_alone(root, folder):
    """An update that changes the code under `folder` alone (its *.py files), now: every other file of
    the checkout's src/, whatever a daemon loads of it, is from two hours ago, however fresh this
    repository's checkout is (CI's is minutes old). `root`'s src/ is its own (own_src)."""
    assert not (root / "src").is_symlink(), "own_src(root) first: these are this repository's files"
    changed = set(folder.rglob("*.py"))
    assert changed, f"no code in {folder}"
    old = time.time() - 7200
    for f in (root / "src").rglob("*"):
        if f in changed:
            f.write_text(f.read_text() + "\n# changed\n")
        elif f.is_file():
            os.utime(f, (old, old))


def running_since(host, started: float):
    """systemctl --user: the units install.sh registered there, each active, started at `started`
    (as `show` says it, every way it may be asked)."""
    stamp = time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(started))
    usec = int(started * 1_000_000)
    host.stub("systemctl", 'case "$1 $2" in\n'
                           '  "--user cat") [ -e "$HOME/.config/systemd/user/$3" ] ;;\n'
                           '  "--user is-active") echo active ;;\n'
                           '  "--user show") for p in ActiveEnterTimestamp ExecMainStartTimestamp StateChangeTimestamp '
                           f'InactiveExitTimestamp; do echo "$p={stamp}"; echo "${{p}}Realtime={usec}"; done; '
                           'echo ActiveState=active; echo SubState=running ;;\n'
                           '  cat*) exit 1 ;;\n'
                           'esac\n')


def test_SVC_06_a_running_daemon_whose_files_changed_since_it_started_is_restarted(host):
    """SVC-06: an update changes the service's files after its daemon started: restarted."""
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    running_since(host, time.time() - 3600)
    time.sleep(1.1)
    update_alone(root, root / "src/services/credentials")
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"systemctl --user restart {UNIT}" in done.log, done.log


def test_SVC_06_the_plugin_data_daemon_whose_files_changed_is_restarted_and_the_credentials_one_not(host):
    """SVC-06 (part 2): an update changes the plugin data service's files alone: its unit restarted,
    the credentials service's left running."""
    assert manifest(data_folder()) is not None, f"SVC-02: src/services/{data_folder()}/service.json is missing"
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    running_since(host, time.time() - 3600)
    time.sleep(1.1)
    update_alone(root, root / "src/services" / data_folder())
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"systemctl --user restart {DATA_UNIT}" in done.log, done.log
    assert calls(done, f"systemctl --user restart {UNIT}") == [], done.log


def test_SVC_06_the_sandbox_daemon_whose_files_changed_is_restarted_and_the_others_not(host):
    """SVC-06 (part 3): an update changes the sandbox service's files alone: its unit (the session
    daemon's) restarted, the credentials service's left running."""
    found = manifest(SANDBOX[0])
    assert found is not None, f"SVC-02: {manifest_file(SANDBOX[0])} is missing"
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    running_since(host, time.time() - 3600)
    time.sleep(1.1)
    update_alone(root, root / "src/services" / SANDBOX[0])
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"systemctl --user restart {found['name']}" in done.log, done.log
    assert calls(done, f"systemctl --user restart {UNIT}") == [], done.log


@pytest.mark.parametrize("folder", ["src/storage", "src/orchestration"])
def test_SVC_06_an_update_to_the_storage_port_or_its_backend_restarts_the_services_that_keep_their_state_through_it(host, folder):
    """SVC-06 (STO-01, STO-03): the backend, or the port, runs in each service's own process: an update that changes
    its code alone restarts every service that keeps state (each but the polling service, which keeps none)."""
    keeping = ["agent", "credentials", "credproxy", "delegation", data_folder(), SANDBOX[0]]
    host.session()
    root = drivers(host)
    own_src(root)
    assert (root / folder).is_dir(), f"STO-03: there is no {folder}"
    assert host.install(root=root).returncode == 0
    running_since(host, time.time() - 3600)
    time.sleep(1.1)
    update_alone(root, root / folder)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    left = [name for name in keeping if f"systemctl --user restart {manifest(name)['name']}" not in done.log]
    assert not left, f"SVC-06: {folder} changed, and these services run on with the old code: {left}\n{done.log}"


def test_SVC_06_a_running_daemon_whose_files_are_unchanged_is_not_restarted(host):
    """SVC-06: nothing changed since it started: left running."""
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    time.sleep(1.1)
    running_since(host, time.time())
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.user_units() / UNIT).exists()
    assert calls(done, f"systemctl --user restart {UNIT}") == []


# --- SVC-29 ----------------------------------------------------------------------------------------

def test_SVC_29_install_sh_writes_a_service_key_of_32_random_bytes_for_the_user_alone_and_keeps_it(host):
    """SVC-29 (SECURITY.md): $HOME/.local/state/claude-sandbox/service.key, 32 bytes, 0600, where it is
    missing; kept as it is by the next run."""
    host.session()
    root = drivers(host)
    assert host.install(root=root).returncode == 0
    key = host.home / ".local/state/claude-sandbox/service.key"
    assert key.is_file() and not key.is_symlink(), f"SVC-29: no {key}"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600 and key.stat().st_uid == os.getuid()
    first = key.read_bytes()
    assert len(first) == 32 and first != bytes(32)
    assert host.install(root=root).returncode == 0
    assert key.read_bytes() == first, "SVC-29: a second run replaced the key"
    other = host.tmp / "home2"  # another user's HOME (Host.env's HOME is host.home): a key of its own
    other.mkdir()
    first_home, host.home = host.home, other
    try:
        done = host.install(root=root)
    finally:
        host.home = first_home
    assert done.returncode == 0, done.stdout + done.stderr
    assert (other / ".local/state/claude-sandbox/service.key").read_bytes() != first, "the key is not random"


# --- SEC-99 ----------------------------------------------------------------------------------------

STATE = ".local/state/claude-sandbox"


@pytest.mark.parametrize("identity", ["driver", "executor"])
def test_SEC_99_install_sh_writes_the_drivers_and_the_users_executors_tokens_for_the_user_alone(host, identity):
    """SEC-99: driver.token and executor.token beside the service key: the token of `driver`, of `executor` (SVC-29: the
    identity, `.`, its HMAC-SHA256 under the key), 0600, the user's own; the next run leaves a file that holds it as it
    is, and writes one that holds another, is gone or is open to others anew; a link there is replaced, never written
    through."""
    host.session()
    root = drivers(host)
    file = host.home / STATE / f"{identity}.token"
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr

    def sound(when):
        assert file.is_file() and not file.is_symlink(), f"SEC-99: {when}: no {file}"
        st = file.stat()
        assert stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid(), f"SEC-99: {when}: {oct(st.st_mode)}"
        assert file.read_text().strip() == token(host.home, identity), f"SEC-99: {when}: not the token of {identity}"
    sound("after the first run")
    os.utime(file, (1_700_000_000, 1_700_000_000))
    assert host.install(root=root).returncode == 0
    sound("after the second run")
    assert file.stat().st_mtime == 1_700_000_000, "SEC-99: a file that holds the token already was written again"
    elsewhere = host.tmp / "theirs"
    elsewhere.write_text("theirs")
    for how in ("another token", "gone", "a link", "a new key"):
        if how == "another token":
            file.write_text(f"{identity}." + "0" * 64)
        elif how == "a new key":  # the key removed: a new one is made, and the old tokens are of no use
            (host.home / STATE / "service.key").unlink()
        else:
            file.unlink()
            if how == "a link":
                file.symlink_to(elsewhere)
        assert host.install(root=root).returncode == 0, how
        sound(f"where there was {how}")
    assert elsewhere.read_text() == "theirs", "SEC-99: written through a link"
    said = done.stdout + done.stderr + "\n".join(done.log)
    assert token(host.home, identity).rpartition(".")[2] not in said, "SVC-32: the token is on a command line or in what is said"


# --- JOB-03 ----------------------------------------------------------------------------------------

def test_JOB_03_install_sh_registers_the_users_job_executors_unit_enabled_and_started(host):
    """JOB-03 (SVC-03, INST-95): claude-sandbox-jobs.service: the user's job executor's program in this checkout, with
    install.sh's PATH, enabled and started; the token it runs with is not in the unit (SVC-32: it reads its own,
    SEC-101)."""
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / EXECUTOR_UNIT
    assert unit.is_file(), f"JOB-03: no {unit}"
    text = unit.read_text()
    [start] = [it for it in text.splitlines() if it.startswith("ExecStart=")]
    assert f"{root}/{EXECUTOR}" in start, f"JOB-03: {start}"
    [env] = [it for it in text.splitlines() if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    assert "EnvironmentFile" not in text and ".token" not in text and token(host.home, "executor") not in text, text
    assert f"systemctl --user enable --now {EXECUTOR_UNIT}" in calls(done, "systemctl --user enable"), done.log


def test_JOB_03_SVC_05_without_systemd_the_executors_unit_is_not_registered_either(host):
    """JOB-03, SVC-05: no user session of systemd: no unit of the executor's, and install.sh goes on."""
    no_systemd(host)
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (host.user_units() / EXECUTOR_UNIT).exists() and not [c for c in done.log if EXECUTOR_UNIT in c], done.log


@pytest.mark.parametrize("changed", [True, False], ids=["changed", "unchanged"])
def test_JOB_03_SVC_06_the_running_executor_is_restarted_where_its_files_changed_since_it_started(host, changed):
    """JOB-03, SVC-06: an update that changes the executor's program after it started: its unit is restarted; nothing
    changed since: left running."""
    host.session()
    root = drivers(host)
    own_src(root)
    assert (root / EXECUTOR).is_file(), f"JOB-01: there is no {EXECUTOR}"
    assert host.install(root=root).returncode == 0
    if changed:
        running_since(host, time.time() - 3600)
        old = time.time() - 7200
        for f in (root / "src").rglob("*"):
            if f.is_file():
                os.utime(f, (old, old))
        os.utime(root / EXECUTOR)
    else:
        time.sleep(1.1)
        running_since(host, time.time())
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (f"systemctl --user restart {EXECUTOR_UNIT}" in done.log) is changed, done.log
