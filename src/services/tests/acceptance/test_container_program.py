"""REQUIREMENTS.md › Services › The sandbox service, SBX-03 and SBX-10, and SECURITY.md › Services › The
sandbox service, SEC-91: the sandbox service's container program (src/services/sandbox/host/sandbox.py,
ARCHITECTURE.md › The sandbox service), which the run's process runs on its own terminal or pipes and
which builds the run's image and starts its container.

In a run end to end (conftest.py's `cred`), over a stand-in docker: its `build` and its attached `start`
look up their ancestors (PROBE), up to the run's process, and say what each is: its command line, its
environment, its standard input, output and error."""
import json
import os
import pty
import signal
import subprocess
import sys
import time

import pytest
from support.harness import FakeDocker

from acceptance.services import alive, needs_services, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

PROGRAM = "src/services/sandbox/host/sandbox.py"
SECRET = "hunter2-very-secret"
CONFIG = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
MOUNTED = "/tmp"  # a mount of the run's spec

# What docker's stand-in runs for a build and an attached start: its ancestors, nearest first, into
# $PROBE-<what>; then its input copied to its output, a word to its error, and, where $HOLD is set, it lasts
# until that file is there; its exit status $ENDS.
PROBE = r"""
import json, os, sys, time
def link(pid, fd):
    try:
        return os.readlink(f"/proc/{pid}/fd/{fd}")
    except OSError:
        return None
chain, pid = [], os.getppid()
while pid > 1:
    try:
        chain.append({"pid": pid, "argv": open(f"/proc/{pid}/cmdline").read().split("\0")[:-1],
                      "environ": open(f"/proc/{pid}/environ", errors="replace").read(), "io": [link(pid, fd) for fd in (0, 1, 2)]})
        pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        break
what = sys.argv[1]
file = os.environ["PROBE"] + "-" + what
with open(file + ".tmp", "w") as f:
    json.dump(chain, f)
os.replace(file + ".tmp", file)
if what == "start":
    if os.environ.get("COPY"):
        sys.stdout.write("container: " + sys.stdin.readline()); sys.stdout.flush()
        sys.stderr.write("container's error\n"); sys.stderr.flush()
    while os.environ.get("HOLD") and not os.path.exists(os.environ["HOLD"]):
        time.sleep(0.1)
    sys.exit(int(os.environ.get("ENDS", "0")))
"""

PASSES = f'''
def register(api):
    api.on_start(start)

def start(run):
    run.pass_value("TOKEN", {SECRET!r})
    run.pass_mount({MOUNTED!r}, "/probe-mount", "ro")
'''


class Runs:
    """`cred`'s run with the probe in docker's place: `.start(**env)` its process (popen), `.chain(what)`
    the ancestors of its `build` or `start`, `.program(what)` the container program among them."""

    def __init__(self, cred):
        self.cred, self.tmp = cred, cred.sb.tmp
        cred.plugin("passes", PASSES)
        (self.tmp / "probe.py").write_text(PROBE)
        for what in ("build", "start"):
            (self.tmp / f"fake-docker/on-{what}").write_text(f'exec "{sys.executable}" -I "{self.tmp / "probe.py"}" {what}\n')
        self.hold, self.proc = self.tmp / "hold", None

    def start(self, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **env):
        needs_services()
        self.cred.sb.config({**CONFIG, "plugins": {"passes": {"enabled": True}}})
        env = self.cred.sb._env({"PROBE": str(self.tmp / "probe"), **env})
        self.proc = subprocess.Popen([*self.cred.copy.command, "--run-id", env["RUN_ID"]], cwd=self.cred.sb.cwd, env=env,
                                     stdin=stdin, stdout=stdout, stderr=stderr, text=True, start_new_session=True)
        return self.proc

    def chain(self, what="start", within=90) -> list[dict]:
        file = self.tmp / f"probe-{what}"
        assert until(lambda: file.exists() or self.proc.poll() is not None, within) and file.exists(), \
            f"docker was never asked to {what}: {self.said()}"
        return json.loads(file.read_text())

    def said(self) -> str:
        if self.proc.poll() is None or self.proc.stdout is None:
            return "(still running)"
        out, err = self.proc.communicate()
        return f"exit {self.proc.returncode}\n{out}\n{err}"

    def program(self, what="start") -> dict:
        """The container program: the process between docker's `what` and the run's process."""
        chain = self.chain(what)
        pids = [p["pid"] for p in chain]
        assert self.proc.pid in pids, f"SBX-10: docker's {what} is not run under the run's process: {[p['argv'] for p in chain]}"
        between = chain[:pids.index(self.proc.pid)]
        found = [p for p in between if any(word.endswith(PROGRAM) for word in p["argv"])]
        assert len(found) == 1, (f"SBX-03, SBX-10: docker's {what} is not run by the sandbox service's container program "
                                 f"({PROGRAM}) under the run's process: {[p['argv'] for p in between]}")
        return found[0]

    def close(self) -> None:
        self.hold.touch()
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait()


@pytest.fixture
def runs(cred):
    made = Runs(cred)
    yield made
    made.close()


# --- SBX-03, SBX-10 -----------------------------------------------------------------------------------

def test_SBX_03_SBX_10_the_runs_process_runs_the_container_program_which_builds_and_starts(runs):
    """SBX-03, SBX-10: the image is built and the container started by the sandbox service's container
    program, one process the run's process started; the container has what the hooks passed."""
    proc = runs.start()
    build, start = runs.program("build"), runs.program("start")
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == 0, f"exit {proc.returncode}\n{out}\n{err}"
    assert build["pid"] == start["pid"], "SBX-10: the image and the container are two programs'"
    body = FakeDocker(runs.tmp / "fake-docker").created()[-1]
    assert f"TOKEN={SECRET}" in body["Env"] and f"{MOUNTED}:/probe-mount:ro" in body["HostConfig"]["Binds"], body


def test_SBX_10_the_program_has_the_runs_own_standard_input_output_and_error(runs):
    """SBX-10: started on pipes, the program has the run's process's very pipes as its standard input,
    output and error: what the caller writes reaches the container, what the container prints the caller."""
    proc = runs.start(stdin=subprocess.PIPE, COPY="1", HOLD=str(runs.hold))
    program = runs.program()
    mine = [os.readlink(f"/proc/{proc.pid}/fd/{fd}") for fd in (0, 1, 2)]
    assert program["io"] == mine, f"SBX-10: the program's standard streams {program['io']} are not the run's {mine}"
    proc.stdin.write("hello\n")
    proc.stdin.flush()
    runs.hold.touch()
    out, err = proc.communicate(timeout=60)
    assert "container: hello" in out and "container's error" in err, f"{out}\n{err}"


def test_SBX_10_the_program_has_the_runs_own_terminal_where_it_has_one(runs):
    """SBX-10: started in a terminal, the program has that terminal as its standard input, output and error."""
    main, terminal = pty.openpty()
    try:
        runs.start(stdin=terminal, stdout=terminal, stderr=terminal)
        name = os.ttyname(terminal)
        os.set_blocking(main, False)

        def drained():  # the terminal's other end read, or the run would block on it
            try:
                while os.read(main, 65536):
                    pass
            except OSError:
                pass
            return (runs.tmp / "probe-start").exists() or runs.proc.poll() is not None
        assert until(drained, 90), "the run never started"
        assert runs.program()["io"] == [name] * 3, f"SBX-10: not on the run's terminal {name}: {runs.program()['io']}"
        assert until(lambda: drained() and runs.proc.poll() is not None, 60), "the run did not end"
    finally:
        os.close(main)
        os.close(terminal)


@pytest.mark.parametrize("status", [0, 7, 143])
def test_SBX_10_the_programs_exit_status_is_the_runs(runs, status):
    """SBX-10: the container ends with this status: the program's, and the run's process's."""
    proc = runs.start(ENDS=str(status))
    runs.program()
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == status, f"SBX-10: exit {proc.returncode}, the container's {status}\n{out}\n{err}"


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGQUIT], ids=["HUP", "INT", "TERM", "QUIT"])
def test_SBX_10_a_signal_to_the_runs_process_alone_reaches_the_program(runs, sig):
    """SBX-10: while the program runs, the run's process alone is sent the signal (not its process
    group): it is passed on, and the program ends, well before the container would by itself."""
    proc = runs.start(HOLD=str(runs.hold))
    program = runs.program()
    time.sleep(0.5)
    assert alive(program["pid"])
    os.kill(proc.pid, sig)
    assert until(lambda: not alive(program["pid"]), 10), f"SBX-10: {sig.name} did not reach the program: it runs on"


# --- SEC-91 -------------------------------------------------------------------------------------------

def test_SEC_91_the_spec_and_the_containers_environment_are_on_no_command_line_and_in_no_environment(runs):
    """SEC-91 (SBX-10): what the hooks passed the sandbox (a value, a mount) and the container's own
    environment (its HOST_UID) reach the program on a descriptor: neither its command line nor its
    environment holds them, nor any process's between docker and the run's; the container has them."""
    proc = runs.start()
    program = runs.program("start")
    chain = runs.chain("start")
    proc.communicate(timeout=60)
    body = FakeDocker(runs.tmp / "fake-docker").created()[-1]
    assert f"TOKEN={SECRET}" in body["Env"], "the value did not reach the container"
    for p in chain[:[p["pid"] for p in chain].index(proc.pid)]:
        for held, what in ((" ".join(p["argv"]), "command line"), (p["environ"], "environment")):
            assert SECRET not in held and "/probe-mount" not in held, f"SEC-91: the spec is in the {what} of {p['argv'][:3]}"
    assert "HOST_UID=" not in program["environ"] and "HOST_UID" not in " ".join(program["argv"]), \
        "SEC-91: the container's environment is in the program's"
