"""The environment file (REQUIREMENTS.md and SECURITY.md › Installation and running ›
The host services' environment): the one install.sh writes into the home for the drivers that are still there (ARCHITECTURE.md, The steps of stage 5: until 5.9), and how the web UI
server, the orchestrator driver (ORC-301), the user's job executor (JOB-04) and the sweep start from theirs; each a process of the test's, started by its own command. What install.sh puts into it and hands to root's program: test_stack_options.py; the file in the containers: test_stack_beside.py. The services of layer 3 take nothing of it but whether they write debug lines (SVC-07: src/services' test_service_interface.py)."""
import contextlib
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

from acceptance.delegation_service import OrchestratorDriver, needs_split
from acceptance.installers import drivers
from acceptance.sweeping import Sweeper
from acceptance.services import (ADDRESSES, EXECUTOR, KEY, SANDBOX, StandIn, UsersExecutor,
                                 drop_block, has_executor, host_environment, new_block, service_daemon, until, write_tokens)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh and the services run as a user that is not root")

FILE = ".config/claude-sandbox/environment"
SERVICES = ["web UI server", "orchestrator driver", "job executor", "sweep"]
# What one took from the file shows where it can be seen: the web UI server names its settings directory to the polling service (POLL-22); what the orchestrator driver
# took (ORC-301), in the triggers it keeps (drivers/orchestrator/tests/acceptance/test_orchestrator_driver.py); what the job executor
# took (JOB-04), in the environment it hands its jobs (src/services/tests/acceptance/test_job_executor.py).
TAKES = ["web UI server"]


def env_file(home: Path) -> Path:
    return home / FILE


# --- INST-93 (install.sh) ---------------------------------------------------------------------------

@pytest.mark.parametrize("before", ["none", "group and world writable", "a link"])
def test_inst_93_install_sh_writes_the_environment_file_for_the_user_alone(host, before):
    """INST-93: the home's: a regular file of the user's own that no other reads or writes; a link there is replaced, never written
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
    assert stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) in (0o600, 0o400) and st.st_uid == os.getuid()
    assert elsewhere.read_text() == "theirs\n"


# --- the host services' start ----------------------------------------------------------------------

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


@contextlib.contextmanager
def greeted_by(home: Path):
    """HOME's sandbox service with the user's executor beside it, which the web UI server asks for the settings (USR-19), and a stand-in for the polling service: `named()` the settings
    directory that the server's hello names there (POLL-22), once it said one."""
    sandbox = service_daemon(home, SANDBOX, {**os.environ, "HOME": str(home)})
    try:
        with StandIn(home, "poll") as poll:
            def named():
                return next((d for who, r in poll.asked_by("hello") if who == "driver" and (d := (r.get("args") or {}).get("settings_dir"))), None)
            yield named
    finally:
        if sandbox is not None:
            sandbox.stop()


def start(service: str, home: Path, inherited: dict, named=None) -> dict:
    """`service` started in HOME `home` with `inherited` over this process's environment, as its user unit does (the web UI server,
    WEB-210; the orchestrator driver, ORC-76; the user's job executor, JOB-03): {"env": its environment} once it runs,
    or {"status", "said"} where it does not start. The web UI server's "env" is its environment as it was exec'd (what it took from the file is not in /proc's
    copy), and as "_dir" the settings directory it goes by, `named()` (greeted_by)."""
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
            return {"env": environ_of(proc.pid) | {"_dir": named and until(named, 30)}}
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(10)
            proc.stdout.close()
            proc.stderr.close()
    if service == "orchestrator driver":
        needs_split()
        return driver_started(home, env)
    if service == "sweep":
        service_key(home)
        with StandIn(home, "sandbox", {"sweep_requests": {"args": {}, "stream": True, "callers": ["driver"]}}, answer=lambda request: [{"ok": {}}]) as sandbox:
            return watched(Sweeper(home, env), lambda: sandbox.asked("sweep_requests"))
    assert has_executor(), f"JOB-01, JOB-04: there is no {EXECUTOR}"
    return executor_started(home, env)


def service_key(home: Path) -> None:
    """The service key and the tokens, where a container has them (SVC-29, SEC-99, SEC-124), whatever the environment file is."""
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
    refused nothing within 30 s, whether or not a delegation service answers it, ORC-300), {"status",
    "said"} where it does not start."""
    service_key(home)
    driver = OrchestratorDriver(home, env).start()
    try:
        status = driver.ended(30)
        if status is not None:
            return {"status": status, "said": driver.said()}
        return {"env": {}}
    finally:
        driver.stop()


def executor_started(home: Path, env: dict) -> dict:
    """The user's job executor (JOB-04) started as its unit starts it: {"env": its environment (or that of the process its command execs)}
    once it is connected to a stand-in polling service, {"status", "said"} where it does not start."""
    service_key(home)
    d = UsersExecutor(home, env)
    with StandIn(home, "poll", JOBS, answer=lambda request: [{"ok": {}}]) as poll:
        return watched(d, lambda: poll.asked("jobs"))


JOBS = {"jobs": {"args": {"running": {"type": "array", "required": False}}, "stream": True, "callers": ["executor"]},
        "job": {"args": {"id": {"type": "string", "required": True}}, "stream": False, "callers": ["executor"]}}


def watched(d, runs) -> dict:
    """`d` started: as executor_started() says it, once `runs()`."""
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
    """INST-90: SANDBOX_SETTINGS_DIR from the file over the inherited one."""
    (theirs := home / "theirs").mkdir()
    (theirs / "projects").mkdir()
    environment_file(home, {"SANDBOX_SETTINGS_DIR": str(theirs)})
    (theirs / "projects/p.json").write_text("{}")
    with greeted_by(home) as named:
        got = start(service, home, {"SANDBOX_SETTINGS_DIR": str(home / "inherited")}, named)
    assert "env" in got, got
    assert got["env"]["_dir"] == str(theirs), f"INST-90: it goes by the settings directory {got['env']['_dir']}"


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
    among them) nor the units install-host.sh writes (the broker's, the stack's) have systemd read it, nor does the compose file name it as `env_file`."""
    host.session()
    host.node()
    done = host.install("--bind", "box")
    assert done.returncode == 0, done.stdout + done.stderr
    host.root()
    system = host.install_host()
    assert system.returncode == 0, system.stdout + system.stderr
    units = [p for p in [*host.user_units().rglob("*"), *host.units.rglob("*")] if p.is_file()]
    assert {p.name for p in units} >= {"claude-sandbox-web.service", "claude-sandbox-orchestrator.service", "bind.conf",
                                       "claude-sandbox-broker.service", "claude-sandbox-stack.service"}
    assert [p for p in units if "EnvironmentFile" in p.read_text()] == []
    compose = host.compose / "compose.yml"
    assert compose.is_file(), f"STK-02: install-host.sh wrote no {compose}"
    assert "env_file" not in compose.read_text(), "INST-95: compose reads a file as root"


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


# --- LOG-17: a service that cannot start logs why ------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "world-writable"])
@pytest.mark.parametrize("service", ["web UI server"])  # LOG-17 names it and the services' daemons (SVC-74: test_addresses.py)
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
