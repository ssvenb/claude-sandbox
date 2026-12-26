"""The systemd user units install.sh registers of its own and the service key, as it installs them (REQUIREMENTS.md › Services › Service daemons: SVC-03 to SVC-06; the user's job
executor's, JOB-03; the orchestrator driver's ORC-76; SECURITY.md: SVC-29, SEC-99), over a host of stand-ins (installers.py): the unit files it writes and the systemctl and
loginctl calls it makes. The services run in containers from stage 4's part 4.3a on (test_stack_install.py, test_stack.py), all but the sandbox service, which is a user unit
until part 4.3b2: SVC-03 and SVC-06 are of its unit alone."""
import os
import shutil
import stat
import time

import pytest
from support.harness import REPO

from acceptance.installers import ME, calls, drivers, systemd_value
from acceptance.services import EXECUTOR, EXECUTOR_UNIT, PORTS, SANDBOX_UNIT, token

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")


# --- the sandbox service's unit (until part 4.3b2) -------------------------------------------------------

def test_SVC_03_install_sh_registers_the_sandbox_services_user_unit_and_no_other_services(host):
    """SVC-03, until part 4.3b2: the sandbox service's unit, claude-sandbox-sandbox.service, running its daemon in this checkout with install.sh's PATH (as INST-69), enabled and
    started after the drivers' units (INST-68); no other service has one."""
    host.session()
    root = drivers(host)
    path = f"{host.stubs}:{host.system}:/opt/odd $HOME/%h"
    done = host.install(root=root, env={"PATH": path})
    assert done.returncode == 0, done.stdout + done.stderr
    unit = host.user_units() / SANDBOX_UNIT
    assert unit.is_file(), f"SVC-03: no {unit}"
    lines = unit.read_text().splitlines()
    [start] = [it for it in lines if it.startswith("ExecStart=")]
    assert f"{root}/src/services/sandbox/" in start, start
    [env] = [it for it in lines if it.startswith("Environment=")]
    assert systemd_value(env, "Environment") == f"PATH={path}"
    enabled = calls(done, "systemctl --user enable")
    assert f"systemctl --user enable --now {SANDBOX_UNIT}" in enabled, done.log
    mine = enabled.index(f"systemctl --user enable --now {SANDBOX_UNIT}")
    for name in ("a.service", "b.service"):  # the drivers' (installers.py's)
        assert [i for i, c in enumerate(enabled) if name in c.split() and i < mine], f"SVC-03: {name}, a driver's, is not started before it: {enabled}"
    others = {f"claude-sandbox-{name}.service" for name in PORTS if name != "sandbox"}
    there = {p.name for p in host.user_units().rglob("*")}
    assert not others & there and not [c for c in enabled if others & set(c.split())], f"SVC-03: another service's unit is registered: {sorted(others & there)} {enabled}"


ORC = "claude-sandbox-orchestrator.service"


def with_the_orchestrator_driver(host):
    """A checkout whose one driver is the repository's orchestrator driver: its driver.json as it is,
    a serve.sh."""
    return host.checkout(orchestrator=((REPO / "drivers/orchestrator/driver.json").read_text(), {"serve.sh": ""}))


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
    host.session()  # root's part, and the stack, are there
    host.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')  # but no user session of systemd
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
    assert not (host.user_units() / SANDBOX_UNIT).exists()
    assert not [c for c in done.log if SANDBOX_UNIT in c], done.log


# --- SVC-05 ----------------------------------------------------------------------------------------

def test_SVC_05_without_systemd_install_sh_registers_no_service_unit_says_why_and_goes_on(host):
    """SVC-05: no unit; said that the services need systemd and no run starts without them; exit 0."""
    host.no_systemd()
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (host.user_units() / SANDBOX_UNIT).exists()
    assert not [c for c in done.log if SANDBOX_UNIT in c], done.log
    said = (done.stdout + done.stderr).lower()
    assert "no run" in said and [line for line in said.splitlines() if "systemd" in line and "services" in line], \
        f"SVC-05: not said that the services need systemd and no run starts without them:\n{done.stdout}{done.stderr}"


# --- a daemon whose files changed (SVC-06, JOB-03) ------------------------------------------------------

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


@pytest.mark.parametrize("folder", ["src/services/sandbox", "src/services/interface", "src/storage", "src/orchestration", None], ids=lambda f: f or "unchanged")
def test_SVC_06_the_running_sandbox_service_is_restarted_where_what_it_runs_changed_since_it_started(host, folder):
    """SVC-06, until part 4.3b2: an update that changes the sandbox service's code, or a port or the interface it runs on, after its daemon started: its unit is restarted; nothing changed since: left running."""
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    if folder is None:
        time.sleep(1.1)
        running_since(host, time.time())
    else:
        running_since(host, time.time() - 3600)
        update_alone(root, root / folder)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (f"systemctl --user restart {SANDBOX_UNIT}" in done.log) is (folder is not None), done.log


@pytest.mark.parametrize("unit", [SANDBOX_UNIT, EXECUTOR_UNIT], ids=["the sandbox service", "the job executor"])
def test_SVC_06_JOB_03_a_new_service_key_restarts_a_host_unit_also_where_the_run_that_wrote_it_failed(host, unit):
    """SVC-06 (until part 4.3b2), JOB-03, SVC-29: both units run with the service key of an hour ago; the key is gone, and install.sh writes a new one and then stops, the stack not coming up, before it comes to the units: the next run, which finds a key there, restarts them; one after
    that, the units started since, does not."""
    host.session()
    root = drivers(host)
    own_src(root)
    assert host.install(root=root).returncode == 0
    key = host.home / ".local/state/claude-sandbox/service.key"
    old = time.time() - 7200
    for f in (root / "src").rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))  # nothing of the code is new: the key alone
    running_since(host, time.time() - 3600)
    first = key.read_bytes()
    key.unlink()
    host.stack.fails["stack.up"] = {"error": "port 17813 of 127.0.0.1, the plugin-data service's, is taken by another program"}
    failed = host.install(root=root)
    assert failed.returncode == 1 and key.read_bytes() != first, f"the check itself: {failed.stdout[-500:]}{failed.stderr[-1500:]}"
    assert f"systemctl --user restart {unit}" not in failed.log, f"the check itself: it was restarted by the run that failed: {failed.log}"
    del host.stack.fails["stack.up"]
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.log.count(f"systemctl --user restart {unit}") == 1, f"SVC-06, JOB-03: {unit} runs on with the key of before: {calls(done, 'systemctl --user restart')}"
    time.sleep(1.1)  # systemd says a unit's start in whole seconds
    running_since(host, time.time())
    again = host.install(root=root)
    assert again.returncode == 0 and f"systemctl --user restart {unit}" not in again.log, f"SVC-06, JOB-03: restarted though nothing changed: {again.log}"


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
    host.no_systemd()  # the stack that is there is the first HOME's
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
    host.no_systemd()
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


# --- INST-152: the drivers' units ------------------------------------------------------------------------

def of_drivers(host):
    """A checkout with the drivers a and b (installers.py's), installed once, with every file of it two hours old and each unit running since one hour ago."""
    host.session()
    root = drivers(host)
    own_src(root)
    for test in ("drivers/a/tests/unit/test_x.py", "drivers/a/__pycache__/x.pyc"):
        (root / test).parent.mkdir(parents=True)
        (root / test).write_text("x")
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    old = time.time() - 7200
    for top in ("src", "drivers"):
        for f in (root / top).rglob("*"):
            if f.is_file():
                os.utime(f, (old, old))
    running_since(host, time.time() - 3600)
    return root


def restarted(done) -> list:
    """The drivers' units a run restarted, each as often as it did."""
    return sorted(c.split()[-1] for c in calls(done, "systemctl --user restart", "systemctl --user try-restart", "systemctl --user start") if c.split()[-1] in ("a.service", "b.service"))


# A file that changed since the units started: which of the drivers' units it restarts (ARCHITECTURE.md, The update: their own directory, src/interfaces, src/services/interface, src/common).
STARTED_FROM = {"drivers/a/serve.sh": ["a.service"], "src/interfaces/driver/host/sessions.py": ["a.service", "b.service"], "src/interfaces/service/host/client.py": ["a.service", "b.service"],
                "src/services/interface/wire.py": ["a.service", "b.service"], "src/common/host/__init__.py": ["a.service", "b.service"],
                "nothing": [], "src/services/poll/host/daemon.py": [], "drivers/a/tests/unit/test_x.py": [], "drivers/a/__pycache__/x.pyc": []}


@pytest.mark.parametrize("file", STARTED_FROM)
def test_INST_152_install_sh_restarts_the_drivers_units_whose_code_changed_since_they_started(host, file):
    """INST-152: a plain ./install.sh after one file was written anew: the running units of the drivers that were started from it are restarted, once each, and no other's: a driver's own code its own, what every driver asks the services with each; not for a service's own code, which runs
    elsewhere, a test or a compiled file; nothing changed: none."""
    root = of_drivers(host)
    if file != "nothing":
        assert (root / file).is_file(), f"the check itself: there is no {file}"
        os.utime(root / file)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert restarted(done) == STARTED_FROM[file], f"INST-152: {file} changed, and restarted were {restarted(done)}"


def test_INST_152_the_drivers_are_restarted_only_once_the_services_are_there(host):
    """INST-152, STK-06: the drivers' code changed, and the stack does not come up: exit status 1, and no driver's unit is restarted, to find no service; the next run, which brings it up, restarts them, after it asked for `stack.up`."""
    root = of_drivers(host)
    os.utime(root / "src/common/host/__init__.py")
    host.stack.fails["stack.up"] = {"error": "port 17813 of 127.0.0.1, the plugin-data service's, is taken by another program"}
    failed = host.install(root=root)
    assert failed.returncode == 1 and restarted(failed) == [], f"INST-152: {restarted(failed)}\n{failed.stderr[-800:]}"
    del host.stack.fails["stack.up"]
    by_then, answer = [], host.stack._answer
    host.stack._answer = lambda op, *a: (by_then.append([ln for ln in host.logfile.read_text().splitlines() if " restart " in ln and ln.endswith(("a.service", "b.service"))]) if op == "stack.up" else None) or answer(op, *a)
    done = host.install(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert by_then == [[]] and restarted(done) == ["a.service", "b.service"], f"INST-152: restarted before the stack was up: {by_then}, in the end: {restarted(done)}"


def test_INST_152_while_a_service_does_not_answer_no_driver_is_restarted(host):
    """INST-152, STK-06: the stack is up and one service answers no `ping`: install.sh stops after its 60 s with exit status 1, the drivers' units as they were."""
    root = of_drivers(host)
    os.utime(root / "drivers/a/serve.sh")
    host.stack.silent("poll")
    done = host.install(root=root)
    assert done.returncode == 1 and "claude-sandbox-poll" in done.stderr, f"STK-06: {done.stderr[-1500:]}"
    assert restarted(done) == [], f"INST-152: restarted though a service does not answer: {restarted(done)}"


def test_INST_152_a_unit_that_does_not_run_or_whose_driver_is_not_installed_is_left_as_it_is(host):
    """INST-152: "a running unit of a driver it installs": with `--skip a`, a's unit is not restarted, b's is; and units that somebody stopped are not started."""
    root = of_drivers(host)
    os.utime(root / "drivers/a/serve.sh")
    os.utime(root / "drivers/b/b.sh")
    done = host.install("--skip", "a", root=root)
    assert done.returncode == 0 and restarted(done) == ["b.service"], f"INST-152: with --skip a: {restarted(done)}"
    systemctl = host.stubs / "systemctl"
    text = systemctl.read_text()
    assert "echo active ;;" in text and "ActiveState=active" in text, "the check itself: running_since() has another form"
    systemctl.write_text(text.replace("echo active ;;", "echo inactive; exit 3 ;;").replace("ActiveState=active", "ActiveState=inactive").replace("SubState=running", "SubState=dead"))
    done = host.install(root=root)
    assert done.returncode == 0 and restarted(done) == [], f"INST-152: units that somebody stopped: {restarted(done)}"
