"""The host services' environment (REQUIREMENTS.md and SECURITY.md › Installation and running ›
The host services' environment): the file install.sh writes, and how the four host services (the
web UI server, the delegation service, the session daemon, the polling service) start from it;
each started as its unit or its driver starts it."""
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from support.harness import REPO, host_environment

from acceptance.installers import drivers
from acceptance.services import KEY, POLL, SANDBOX, Daemon, Wire, manifest, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh and the services run as a user that is not root")

FILE = ".config/claude-sandbox/environment"
SERVICES = ["web UI server", "delegation service", "session daemon", "polling service"]
# What a service took from the file shows where it can be seen: the web UI server says what it serves,
# the session daemon's and the polling service's environment is in /proc. The delegation service loads
# the file in its own process and, since part 4, has no directory variable of it to show (ORC-59):
# INST-90 is seen of the other three.
TAKES = ["web UI server", "session daemon", "polling service"]
ORCHESTRATOR = REPO / "drivers/orchestrator"


def env_file(home: Path) -> Path:
    return home / FILE


# --- INST-88, INST-89, INST-93 (install.sh) --------------------------------------------------------

def test_inst_88_install_sh_writes_path_and_the_sandboxs_settings_each_character_as_it_is(host):
    """INST-88: PATH, and SANDBOX_SETTINGS_DIR where install.sh's environment sets it, one NAME=VALUE
    line each, as they are; no other variable, not those the sandbox no longer honours (SET-31), nor
    SANDBOX_DELEGATION_DIR (part 4: the delegation service's directory is HOME's, ORC-59)."""
    host.session()
    root = drivers(host)
    odd = "/p a/b=c $HOME 'q' \"d\" %h \\e"
    done = host.install(root=root, env={"SANDBOX_SETTINGS_DIR": odd, "SANDBOX_DELEGATION_DIR": "/not/this",
                                        "SANDBOX_PROJECTS_DIR": "/not/this", "SANDBOX_AUTH_FILE": "/not/this.json",
                                        "SANDBOX_ROLES_FILE": "/not/this"})
    assert done.returncode == 0, done.stdout + done.stderr
    lines = env_file(host.home).read_text().split("\n")
    assert lines[-1] == ""  # each a line, ended
    assert sorted(lines[:-1]) == sorted([f"PATH={host.stubs}:{host.system}", f"SANDBOX_SETTINGS_DIR={odd}"])


def test_inst_88_a_setting_install_sh_s_environment_lacks_is_not_written(host):
    """INST-88: PATH alone where SANDBOX_SETTINGS_DIR is not set."""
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

@pytest.mark.parametrize("name", ["PATH", "SANDBOX_SETTINGS_DIR"])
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
    """A HOME with a short path (the services' sockets are under it); every service started in it
    stopped at the end."""
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    yield path
    for folder, module in ((path / "state/claude-sandbox/sessions", "sessions"), (path / "poll", "views"),
                           (path / "sessions", "sessions")):
        if any(folder.glob("*.sock")):
            subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(REPO / 'src')!r})\n"
                            f"from interfaces.driver.host import {module}\n"
                            f"try: {module}.connect({str(folder)!r}).shutdown()\nexcept Exception: pass"],
                           env={**os.environ, "HOME": str(path)}, timeout=30, check=False)
    shutil.rmtree(path, ignore_errors=True)


def environ_of(pid: int) -> dict:
    return dict(e.split("=", 1) for e in Path(f"/proc/{pid}/environ").read_text().split("\0") if "=" in e)


CLIENT = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import sessions, views
which, folder = sys.argv[2], Path(sys.argv[3])
try:
    if which == "session daemon":
        got = sessions.connect(folder).call("hello")
    else:  # greeted as a driver of the file's settings would (sys.argv[4]): the service refuses others
        greet = json.loads(sys.argv[4])
        got = views.connect(folder, env=greet).call("hello", **views.identity(greet))
    print(json.dumps({"pid": got["pid"]}))
except Exception as e:
    print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
"""


def start(service: str, home: Path, inherited: dict, greet=None) -> dict:
    """`service` started in HOME `home` with `inherited` over this process's environment, as its
    driver starts it (the web UI server) or as its user unit does (the delegation service, ORC-58;
    the session daemon and the polling service where the checkout declares their units, INST-142,
    POLL-01; before that, by the driver interface's client): {"env": its environment} once it runs,
    or {"status", "said"} where it does not start. The web UI server's "env" is what it says it
    serves too, and its environment as it was exec'd (what it took from the file is not in /proc's
    copy); the delegation service's is empty (it loads the file in its own process); `greet` is the
    polling service's client's settings."""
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
        return delegation_started(home, env)
    if service == "session daemon" and manifest(SANDBOX[0]) is not None:
        return unit_started(home, env)
    if service == "polling service" and manifest(POLL[0]) is not None:
        return unit_started(home, env, POLL)
    folder = home / ("sessions" if service == "session daemon" else "poll")
    done = subprocess.run([sys.executable, "-c", CLIENT, str(REPO / "src"), service, str(folder), json.dumps(greet or {})], env=env,
                          capture_output=True, text=True, timeout=60)
    got = json.loads(done.stdout.strip().splitlines()[-1])
    if "error" in got:
        return {"status": 1, "said": got["error"]}
    return {"env": environ_of(got["pid"])}


def service_key(home: Path) -> None:
    """The service key install.sh writes (SVC-29), whatever the environment file is."""
    key = home / KEY
    if not key.exists():
        key.parent.mkdir(parents=True, exist_ok=True)
        key.parent.chmod(0o700)
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)


def delegation_started(home: Path, env: dict) -> dict:
    """The delegation service started as its user unit starts it (ORC-58, ORC-76: the command
    drivers/orchestrator/driver.json gives, run from /): {"env": {}} once it runs (it answers at
    HOME's delegation socket, ORC-59, or says it serves), {"status", "said"} where it does not start."""
    service_key(home)
    [unit] = json.loads((ORCHESTRATOR / "driver.json").read_text())["units"]
    out = home / "delegation.out"
    with open(out, "w") as o:
        proc = subprocess.Popen([str(ORCHESTRATOR / unit["command"])], cwd="/", env=env, stdin=subprocess.DEVNULL,
                                stdout=o, stderr=subprocess.STDOUT, start_new_session=True)
    sock = home / ".local/state/claude-sandbox/delegation/daemon.sock"

    def answers():
        try:
            with Wire(sock, timeout=5) as w:
                return "ok" in (w.call("hello") or {})
        except (OSError, ValueError):
            return False
    try:
        until(lambda: proc.poll() is not None or "serving" in out.read_text() or answers(), 20, 0.2)
        if proc.poll() is not None:
            return {"status": proc.returncode, "said": out.read_text()}
        return {"env": {}}
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, 15)
            proc.wait(10)


def unit_started(home: Path, env: dict, which=SANDBOX) -> dict:
    """The session daemon (the sandbox service's) or the polling service (`which`), started as its
    unit starts it (INST-142, POLL-01, SVC-07: no process of the sandbox starts it): {"env": its
    environment (or that of the process its command execs)} once it answers, {"status", "said"}
    where it does not start."""
    service_key(home)
    d = Daemon(home, env, name=which[1], folder=which[0])
    d.start(wait=False)
    try:
        until(lambda: d.proc.poll() is not None or d.answers(), 20, 0.2)
        if d.proc.poll() is not None:
            return {"status": d.proc.returncode, "said": d.said()}
        children = Path(f"/proc/{d.proc.pid}/task/{d.proc.pid}/children").read_text().split()
        envs = [environ_of(int(p)) for p in [d.proc.pid, *children]]
        return {"env": envs[-1]}  # the process its command execs, where it execs one
    finally:
        d.stop()


def environment_file(home: Path, env: dict) -> Path:
    """The environment file as install.sh writes it (INST-88, INST-93): each of `env`'s lines."""
    file = env_file(home)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    file.chmod(0o600)
    return file


@pytest.mark.parametrize("service", TAKES)
def test_inst_90_each_service_takes_the_files_settings_over_those_it_inherited(home, service):
    """INST-90: PATH and SANDBOX_SETTINGS_DIR from the file over the inherited ones."""
    (theirs := home / "theirs").mkdir()
    (theirs / "projects").mkdir()
    path = f"{home}/file-bin:{os.environ['PATH']}"
    environment_file(home, {"PATH": path, "SANDBOX_SETTINGS_DIR": str(theirs)})
    got = start(service, home, {"SANDBOX_SETTINGS_DIR": str(home / "inherited")},
                greet={"SANDBOX_SETTINGS_DIR": str(theirs)})
    assert "env" in got, got
    env = got["env"]
    if service == "web UI server":  # what it serves, and hands its runs: the file's settings directory's projects
        assert f"(projects: {theirs / 'projects'})" in env["_said"], env["_said"]
    else:  # its environment, as the file made it
        assert env["PATH"] == path
        assert env["SANDBOX_SETTINGS_DIR"] == str(theirs)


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
    """INST-91."""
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
                                       "claude-sandbox-broker.service"}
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


# What a service took of CLAUDE_SANDBOX_LOG is seen in its environment (/proc): the session daemon's and
# the polling service's.
LOGS = ["session daemon", "polling service"]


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
@pytest.mark.parametrize("service", SERVICES)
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
