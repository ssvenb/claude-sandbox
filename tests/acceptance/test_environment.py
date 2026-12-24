"""The host services' environment (REQUIREMENTS.md and SECURITY.md › Installation and running ›
The host services' environment): the file install.sh writes, and how the host services (the web UI
server, the delegation service, the session daemon, the polling service) and the orchestrator driver
(ORC-301) start from it; each started as its unit or its driver starts it."""
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.delegation_service import DELEGATION, OrchestratorDriver, needs_split
from acceptance.installers import drivers
from acceptance.services import (ADDRESSES, EXECUTOR, KEY, POLL, PORTS, SANDBOX, Daemon, StandIn, UsersExecutor,
                                 addresses, drop_block, has_executor, host_environment, new_block, service_name, shown,
                                 until, write_tokens)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh and the services run as a user that is not root")

FILE = ".config/claude-sandbox/environment"
SERVICES = ["web UI server", "delegation service", "session daemon", "polling service", "orchestrator driver", "job executor"]
# the orchestrator driver: ORC-301; the user's job executor: JOB-04
# What a service took from the file shows where it can be seen: the web UI server says what it serves,
# a service daemon's environment (the session daemon's, the polling service's, the delegation service's)
# is in /proc; what the orchestrator driver took (ORC-301) shows in the triggers it keeps
# (drivers/orchestrator/tests/acceptance/test_orchestrator_driver.py); what the job executor took (JOB-04), in its jobs
# (src/services/tests/acceptance/test_job_executor.py).
TAKES = ["web UI server", "session daemon", "polling service", "delegation service"]


def env_file(home: Path) -> Path:
    return home / FILE


# --- INST-88, INST-89, INST-93 (install.sh) --------------------------------------------------------

def test_inst_88_install_sh_writes_path_and_the_sandboxs_settings_each_character_as_it_is(host):
    """INST-88: PATH, and SANDBOX_SETTINGS_DIR and CLAUDE_SANDBOX_SERVICES (SVC-71) where install.sh's environment sets
    them, one NAME=VALUE line each, as they are; no other variable, not those the sandbox no longer honours (SET-31), nor
    SANDBOX_DELEGATION_DIR (part 4: the delegation service's directory is HOME's, ORC-59)."""
    host.session()
    root = drivers(host)
    odd, elsewhere = "/p a/b=c $HOME 'q' \"d\" %h \\e", "sandbox=127.0.0.1:27810,poll=localhost:27816"
    done = host.install(root=root, env={"SANDBOX_SETTINGS_DIR": odd, ADDRESSES: elsewhere, "SANDBOX_DELEGATION_DIR": "/not/this",
                                        "SANDBOX_PROJECTS_DIR": "/not/this", "SANDBOX_AUTH_FILE": "/not/this.json",
                                        "SANDBOX_ROLES_FILE": "/not/this"})
    assert done.returncode == 0, done.stdout + done.stderr
    lines = env_file(host.home).read_text().split("\n")
    assert lines[-1] == ""  # each a line, ended
    assert sorted(lines[:-1]) == sorted([f"PATH={host.stubs}:{host.system}", f"SANDBOX_SETTINGS_DIR={odd}",
                                       f"{ADDRESSES}={elsewhere}"])


def test_inst_88_a_setting_install_sh_s_environment_lacks_is_not_written(host):
    """INST-88: PATH alone where neither SANDBOX_SETTINGS_DIR nor CLAUDE_SANDBOX_SERVICES is set."""
    host.session()
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert env_file(host.home).read_text() == f"PATH={host.stubs}:{host.system}\n"


def test_inst_89_install_sh_keeps_no_line_of_the_file_it_replaces(host):
    """INST-89."""
    host.session()
    env_file(host.home).parent.mkdir(parents=True)
    env_file(host.home).write_text("SANDBOX_AUTH_FILE=/old\nPATH=/old\nOTHER=1\n# a comment\n")
    env_file(host.home).chmod(0o600)
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    assert env_file(host.home).read_text() == f"PATH={host.stubs}:{host.system}\n"


@pytest.mark.parametrize("before", ["none", "group and world writable", "a link"])
def test_inst_93_install_sh_writes_the_environment_file_for_the_user_alone(host, before):
    """INST-93: mode 0600, a regular file of the user's own; a link there is replaced, never written
    through."""
    host.session()
    file = env_file(host.home)
    elsewhere = host.tmp / "elsewhere"
    elsewhere.write_text("theirs\n")
    if before != "none":
        file.parent.mkdir(parents=True)
        if before == "a link":
            file.symlink_to(elsewhere)
        else:
            file.write_text("PATH=/x\n")
            file.chmod(0o666)
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout + done.stderr
    st = file.lstat()
    assert stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid()
    assert elsewhere.read_text() == "theirs\n"


# --- INST-140 (install.sh) ------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["PATH", "SANDBOX_SETTINGS_DIR", ADDRESSES])
def test_inst_140_a_line_break_in_a_value_stops_install_sh_naming_it_leaving_the_file(host, name):
    """INST-140: a value install.sh would write with a line break in it (here one that would add a
    PATH line): an error naming the variable, exit status 1, the environment file as it was."""
    host.session()
    file = env_file(host.home)
    file.parent.mkdir(parents=True)
    file.write_text(kept := "PATH=/kept\n")
    file.chmod(0o600)
    sneaked = "/odd\nPATH=/evil"
    env = {"PATH": f"{host.stubs}:{host.system}:{sneaked}"} if name == "PATH" else {name: f"/x{sneaked}"}
    done = host.install(root=drivers(host), env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert name in done.stderr, done.stderr
    assert file.read_text() == kept and stat.S_IMODE(file.stat().st_mode) == 0o600


def test_inst_140_a_line_break_in_SANDBOX_DELEGATION_DIR_stops_nothing_as_it_is_not_written(host):
    """INST-140, INST-88 (part 4): SANDBOX_DELEGATION_DIR is no value install.sh writes, so a line
    break in it stops nothing, and the file has no line of it."""
    host.session()
    done = host.install(root=drivers(host), env={"SANDBOX_DELEGATION_DIR": "/x\nPATH=/evil"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert env_file(host.home).read_text() == f"PATH={host.stubs}:{host.system}\n"


# --- the four services' start ----------------------------------------------------------------------

@pytest.fixture
def home():
    """A HOME with a short path, and ports of the test's own; what a test left running in it ended."""
    block = new_block()
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    yield path
    drop_block(block)
    shutil.rmtree(path, ignore_errors=True)


def environ_of(pid: int) -> dict:
    return dict(e.split("=", 1) for e in Path(f"/proc/{pid}/environ").read_text().split("\0") if "=" in e)


def start(service: str, home: Path, inherited: dict) -> dict:
    """`service` started in HOME `home` with `inherited` over this process's environment, as its
    driver starts it (the web UI server) or as its user unit does (the delegation service, ORC-58;
    the orchestrator driver, ORC-76; the session daemon, INST-142; the polling service, POLL-01; the user's job executor,
    JOB-03): {"env": its environment} once it runs,
    or {"status", "said"} where it does not start. The web UI server's "env" is what it says it
    serves too, and its environment as it was exec'd (what it took from the file is not in /proc's
    copy)."""
    # Started as from a terminal (no INVOCATION_ID: not in a systemd unit, as CI's runner is), with
    # HOME's own config directory (no XDG_CONFIG_HOME, which CI's runner sets to its own).
    env = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME")}
    env.update({"HOME": str(home), "XDG_STATE_HOME": str(home / "state"), "CLAUDE_SANDBOX_BROKER": "", **inherited})
    if service == "web UI server":
        proc = subprocess.Popen([sys.executable, str(REPO / "drivers/web/main.py"), "--port", "0"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, env=env)
        try:
            line = proc.stdout.readline()
            if not line:
                proc.wait(30)
                return {"status": proc.returncode, "said": proc.stderr.read()}
            return {"env": environ_of(proc.pid) | {"_said": line}}
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(10)
            proc.stdout.close()
            proc.stderr.close()
    if service == "delegation service":
        needs_split()
        return unit_started(home, env, DELEGATION)
    if service == "orchestrator driver":
        needs_split()
        return driver_started(home, env)
    if service == "job executor":
        assert has_executor(), f"JOB-01, JOB-04: there is no {EXECUTOR}"
        return unit_started(home, env, None)
    return unit_started(home, env, {"session daemon": SANDBOX, "polling service": POLL}[service])


def service_key(home: Path) -> None:
    """The service key and the tokens install.sh writes (SVC-29, SEC-99), whatever the environment file is."""
    key = home / KEY
    if not key.exists():
        key.parent.mkdir(parents=True, exist_ok=True)
        key.parent.chmod(0o700)
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)
    write_tokens(home)


def driver_started(home: Path, env: dict) -> dict:
    """The orchestrator driver started as its user unit starts it (ORC-76: the command
    drivers/orchestrator/driver.json gives, run from /): {"env": {}} once it runs on (it
    refused nothing within 5 s, whether or not a delegation service answers it, ORC-300), {"status",
    "said"} where it does not start."""
    service_key(home)
    driver = OrchestratorDriver(home, env).start()
    try:
        status = driver.ended(5)
        if status is not None:
            return {"status": status, "said": driver.said()}
        return {"env": {}}
    finally:
        driver.stop()


def unit_started(home: Path, env: dict, which=SANDBOX) -> dict:
    """The session daemon (the sandbox service's), the polling service or the delegation service (`which`), or, for
    None, the user's job executor (JOB-04), started as its unit starts it (INST-142, POLL-01, SVC-07: no process of the
    sandbox starts it): {"env": its environment (or that of the process its command execs)} once it answers (an
    executor: once it is connected to a stand-in polling service), {"status", "said"} where it does not start."""
    service_key(home)
    d = Daemon(home, env, name=which[1], folder=which[0]) if which else UsersExecutor(home, env)
    if which:
        return watched(d, d.answers)
    with StandIn(home, "poll", JOBS, answer=lambda request: [{"ok": {}}]) as poll:
        return watched(d, lambda: poll.asked("jobs"))


JOBS = {"jobs": {"args": {"running": {"type": "array", "required": False}}, "stream": True, "callers": ["executor"]},
        "job": {"args": {"id": {"type": "string", "required": True}}, "stream": False, "callers": ["executor"]}}


def watched(d, runs) -> dict:
    """The daemon `d` started: as unit_started() says it, once `runs()`."""
    d.start(wait=False)
    try:
        until(lambda: d.proc.poll() is not None or runs(), 20, 0.2)
        if d.proc.poll() is not None:
            return {"status": d.proc.returncode, "said": d.said()}
        children = Path(f"/proc/{d.proc.pid}/task/{d.proc.pid}/children").read_text().split()
        envs = [environ_of(int(p)) for p in [d.proc.pid, *children]]
        return {"env": envs[-1]}  # the process its command execs, where it execs one
    finally:
        d.stop()


def environment_file(home: Path, env: dict) -> Path:
    """The environment file as install.sh writes it (INST-88, INST-93): each of `env`'s lines, and the test's ports."""
    env = {ADDRESSES: os.environ[ADDRESSES], **env}
    file = env_file(home)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    file.chmod(0o600)
    return file


@pytest.mark.parametrize("service", TAKES)
def test_inst_90_each_service_takes_the_files_settings_over_those_it_inherited(home, service):
    """INST-90: PATH, SANDBOX_SETTINGS_DIR and CLAUDE_SANDBOX_SERVICES from the file over the inherited ones."""
    (theirs := home / "theirs").mkdir()
    (theirs / "projects").mkdir()
    path = f"{home}/file-bin:{os.environ['PATH']}"
    environment_file(home, {"PATH": path, "SANDBOX_SETTINGS_DIR": str(theirs)})
    got = start(service, home, {"SANDBOX_SETTINGS_DIR": str(home / "inherited"), ADDRESSES: "poll=127.0.0.1:1"})
    assert "env" in got, got
    env = got["env"]
    if service == "web UI server":  # what it serves, and hands its runs: the file's settings directory's projects
        assert f"(projects: {theirs / 'projects'})" in env["_said"], env["_said"]
    else:  # its environment, as the file made it
        assert env["PATH"] == path
        assert env["SANDBOX_SETTINGS_DIR"] == str(theirs)
        assert env[ADDRESSES] == os.environ[ADDRESSES], f"INST-90: {env[ADDRESSES]}"


@pytest.mark.parametrize("which", [SANDBOX, POLL, DELEGATION], ids=["session daemon", "polling service", "delegation service"])
def test_inst_90_a_service_leaves_CLAUDE_SANDBOX_SERVICES_unset_where_the_file_lacks_it(home, which):
    """INST-90, SVC-71: the variable inherited but not in the file: unset, so that the service takes 127.0.0.1 and its
    manifest's port: seen in the address it names, as it serves there or, where that is in use, as it refuses
    (SVC-74), so that the test needs the port for neither; never the inherited one."""
    file = environment_file(home, {"PATH": os.environ["PATH"]})
    file.write_text(f"PATH={os.environ['PATH']}\n")
    service_key(home)
    mine = service_name(which[1])
    d = Daemon(home, {**os.environ, "HOME": str(home)}, name=which[1], folder=which[0])
    d.start(wait=False)
    try:
        default, inherited = f"127.0.0.1:{PORTS[mine]}", shown(addresses(os.environ[ADDRESSES])[mine])
        assert until(lambda: default in d.said(), 30), f"INST-90: {default} is not named:\n{d.said()}"
        assert inherited not in d.said(), f"INST-90: the inherited address is used:\n{d.said()}"
    finally:
        d.stop()


@pytest.mark.parametrize("service", TAKES)
def test_inst_90_each_service_leaves_unset_the_settings_the_file_lacks(home, service):
    """INST-90: SANDBOX_SETTINGS_DIR, inherited but not in the file: unset, the default taken (the
    settings directory ~/.config/claude-sandbox, SET-31)."""
    environment_file(home, {"PATH": os.environ["PATH"]})
    (home / ".config/claude-sandbox/projects").mkdir(parents=True, exist_ok=True)
    got = start(service, home, {"SANDBOX_SETTINGS_DIR": str(home / "inherited")})
    assert "env" in got, got
    env = got["env"]
    if service == "web UI server":
        assert f"(projects: {home / '.config/claude-sandbox/projects'})" in env["_said"], env["_said"]
    else:
        assert "SANDBOX_SETTINGS_DIR" not in env, env


def unsafe(home: Path, how: str):
    file = env_file(home)
    if how == "missing":
        return
    real = host_environment(home / "elsewhere", {"PATH": os.environ["PATH"]})
    file.parent.mkdir(parents=True, exist_ok=True)
    if how == "a link":
        file.symlink_to(real)
        return
    file.write_text(real.read_text())
    file.chmod({"group-writable": 0o620, "world-writable": 0o602}.get(how, 0o600))
    if how == "not the user's":
        subprocess.run(["sudo", "-n", "chown", "0:0", str(file)], check=True)
        subprocess.run(["sudo", "-n", "chmod", "644", str(file)], check=True)


def passwordless_sudo():
    return shutil.which("sudo") is not None and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0


@pytest.mark.parametrize("service", SERVICES)
def test_inst_91_without_the_file_each_service_refuses_to_start_naming_it_and_install_sh(home, service):
    """INST-91, JOB-04."""
    got = start(service, home, {})
    assert "env" not in got, got
    assert str(env_file(home)) in got["said"] and "./install.sh" in got["said"]


@pytest.mark.parametrize("how", ["a link", "group-writable", "world-writable",
                                 pytest.param("not the user's", marks=pytest.mark.skipif(
                                     not passwordless_sudo(), reason="a file of root's needs sudo to make"))])
@pytest.mark.parametrize("service", SERVICES)
def test_inst_94_an_unsafe_file_stops_each_service_naming_it(home, service, how):
    """INST-94: a symbolic link, a file not the user's, or one its group or others may write."""
    unsafe(home, how)
    got = start(service, home, {})
    assert "env" not in got, got
    assert str(env_file(home)) in got["said"]


# --- INST-95 ---------------------------------------------------------------------------------------

def test_inst_95_no_unit_has_systemd_read_the_environment_file(host):
    """INST-95: neither the user units install.sh writes (this repository's drivers, a flag's drop-in
    among them) nor the units install-host.sh writes (the broker's)."""
    host.session()
    host.node()
    done = host.install("--bind", "box")
    assert done.returncode == 0, done.stdout + done.stderr
    host.root()
    system = host.install_host()
    assert system.returncode == 0, system.stdout + system.stderr
    units = [p for p in [*host.user_units().rglob("*"), *host.units.rglob("*")] if p.is_file()]
    assert {p.name for p in units} >= {"claude-sandbox-web.service", "claude-sandbox-orchestrator.service", "bind.conf",
                                       "claude-sandbox-broker.service", "claude-sandbox-delegation.service"}
    assert [p for p in units if "EnvironmentFile" in p.read_text()] == []


# --- INST-92 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "world-writable", "a link"])
def test_inst_92_run_sh_does_not_read_the_environment_file(home, how):
    """INST-92: run.sh starts whatever the file is (one every service would refuse), and says
    nothing of it."""
    unsafe(home, how)
    done = subprocess.run([str(REPO / "run.sh"), "--help"], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "state")},
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    assert "environment" not in done.stdout + done.stderr


# --- INST-88, INST-90: CLAUDE_SANDBOX_LOG (LOG-12) carried through the file ----------------------------

def test_inst_88_install_sh_writes_CLAUDE_SANDBOX_LOG_debug_where_its_environment_sets_it(host):
    """INST-88 (LOG-12): install.sh's environment sets CLAUDE_SANDBOX_LOG=debug: the file has the line
    `CLAUDE_SANDBOX_LOG=debug` besides PATH."""
    host.session()
    done = host.install(root=drivers(host), env={"CLAUDE_SANDBOX_LOG": "debug"})
    assert done.returncode == 0, done.stdout + done.stderr
    lines = env_file(host.home).read_text().split("\n")
    assert lines[-1] == ""
    assert sorted(lines[:-1]) == sorted([f"PATH={host.stubs}:{host.system}", "CLAUDE_SANDBOX_LOG=debug"]), lines


@pytest.mark.parametrize("value", ["info", "DEBUG", "1", ""])
def test_inst_88_install_sh_writes_no_CLAUDE_SANDBOX_LOG_of_another_value(host, value):
    """INST-88: CLAUDE_SANDBOX_LOG set to anything but `debug` (which leaves debug off, LOG-12): not
    written."""
    host.session()
    done = host.install(root=drivers(host), env={"CLAUDE_SANDBOX_LOG": value})
    assert done.returncode == 0, done.stdout + done.stderr
    assert env_file(host.home).read_text() == f"PATH={host.stubs}:{host.system}\n"


# What a service took of CLAUDE_SANDBOX_LOG is seen in its environment (/proc).
LOGS = [s for s in TAKES if s != "web UI server"]


@pytest.mark.parametrize("service", LOGS)
def test_inst_90_each_service_takes_CLAUDE_SANDBOX_LOG_from_the_file_over_the_inherited_one(home, service):
    """INST-90: CLAUDE_SANDBOX_LOG=debug in the file, another value inherited: the file's."""
    environment_file(home, {"PATH": os.environ["PATH"], "CLAUDE_SANDBOX_LOG": "debug"})
    (home / ".config/claude-sandbox/projects").mkdir(parents=True, exist_ok=True)
    got = start(service, home, {"CLAUDE_SANDBOX_LOG": "info"})
    assert "env" in got, got
    assert got["env"].get("CLAUDE_SANDBOX_LOG") == "debug", f"INST-90: {got['env'].get('CLAUDE_SANDBOX_LOG')!r}"


@pytest.mark.parametrize("service", LOGS)
def test_inst_90_each_service_leaves_CLAUDE_SANDBOX_LOG_unset_where_the_file_lacks_it(home, service):
    """INST-90: CLAUDE_SANDBOX_LOG=debug inherited but not in the file: unset (debug off, LOG-12)."""
    environment_file(home, {"PATH": os.environ["PATH"]})
    (home / ".config/claude-sandbox/projects").mkdir(parents=True, exist_ok=True)
    got = start(service, home, {"CLAUDE_SANDBOX_LOG": "debug"})
    assert "env" in got, got
    assert "CLAUDE_SANDBOX_LOG" not in got["env"], f"INST-90: {got['env'].get('CLAUDE_SANDBOX_LOG')!r}"


# --- LOG-17: a service that cannot start logs why ------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "world-writable"])
@pytest.mark.parametrize("service", [s for s in SERVICES if s != "job executor"])  # LOG-17 names the services' daemons
def test_LOG_17_a_service_that_cannot_start_logs_one_error_line_naming_why(home, service, how):
    """LOG-17 (INST-91, INST-94): the environment file missing or refused: the service logs one error
    line of its diagnostics naming why (the file) before it exits with a status other than 0. Its
    standard error is no journal here: the line is `TIMESTAMP ERROR COMPONENT: MESSAGE` (LOG-10)."""
    import re
    unsafe(home, how)
    got = start(service, home, {})
    assert "env" not in got and got["status"] != 0, got
    errors = [line for line in got["said"].splitlines()
              if re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d ERROR [a-z][\w .-]*: \S", line)]
    assert len(errors) == 1, f"LOG-17: not one error line of the diagnostics:\n{got['said']}"
    assert str(env_file(home)) in errors[0], f"LOG-17: the line names no why (the file): {errors[0]}"
