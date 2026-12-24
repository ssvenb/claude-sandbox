"""src/interfaces/driver/host/run_job.py: a run on the sandbox service, as the run's process has it: its job's
executor started, what the job prints relayed, its spec waited for, and which runs still have a session."""
import base64
import os
import sys
import threading
import types

import pytest

from acceptance.services import token, until
from common.host import Die
from interfaces.driver.host import run_job
from interfaces.service.host import sandbox as client
from interfaces.service.host.client import Client, Error, Unreachable
from interfaces.service.host.sandbox import RunSandbox
from support.harness import REPO

AGENT = types.SimpleNamespace(name="a")
# The run's executor, whose jobs are a program of the test's in place of the driver interface's.
EXECUTOR = """
import sys
sys.path.insert(0, {src!r})
from interfaces.driver.host import executor
executor.COMMAND = [sys.executable, "-c", {job!r}]
sys.exit(executor.main())
"""


def executor_running(job: str) -> list[str]:
    return [sys.executable, "-c", EXECUTOR.format(src=str(REPO / "src"), job=job)]


def test_what_the_run_goes_on_with_is_the_stages_environment_but_what_the_stages_alone_are_handed():
    env = {"RUN_ID": "abc123", "PATH": "/bin", "PROJECT_CONFIG_JSON": "{}", "AGENT_DIR": "/a", "ENABLED_PLUGINS": "x",
           "RESUME": "0", "WORKSPACE_MIRRORS": "/m"}
    assert run_job.stage_env_after(env) == {"RUN_ID": "abc123", "PATH": "/bin"}


# --- which runs still have a session (MIR-11) ----------------------------------------------------------

def test_the_running_runs_are_unknown_where_no_sandbox_service_answers(services_home, monkeypatch):
    """MIR-11, fail safe: a session's process runs on under its holder while no daemon answers, and which do only
    that service says: None, no empty list."""
    monkeypatch.setattr(run_job, "SWEEP_WAIT", 0)
    assert run_job.running_runs(services_home.env) is None


def test_the_running_runs_are_the_sandbox_services_sessions_not_yet_exited(services_home, monkeypatch):
    """MIR-11: a session's run id while it has no exit; unknown (None) where the daemon cannot say."""
    monkeypatch.setattr(client.Client, "list", lambda self: [{"run_id": "1b1b1b", "exit": 0}, {"run_id": "0b0b0b", "exit": None},
                                                             {"run_id": "0a0a0a"}, {"run_id": "0a0a0a", "exit": None}])
    assert run_job.running_runs(services_home.env) == ["0a0a0a", "0b0b0b"]

    def failing(self):
        raise client.Failed("no answer")
    monkeypatch.setattr(client.Client, "list", failing)
    assert run_job.running_runs(services_home.env) is None
    monkeypatch.setattr(client.Client, "list", lambda self: [{"exit": None}])  # an answer of no form it knows
    assert run_job.running_runs(services_home.env) is None


def test_the_jobs_hooks_are_told_which_runs_have_a_session_and_that_it_is_unknown(monkeypatch):
    """MIR-11: go() hands the running runs on, None (unknown) as None."""
    job = run_job.RunJob({"HOME": "/nowhere"}, "0a1b2c-0", [], AGENT)
    went = []
    job.service = types.SimpleNamespace(go=lambda run, running: went.append((run, running)))
    for running in (["0a0a0a"], [], None):
        monkeypatch.setattr(run_job, "running_runs", lambda env, running=running: running)
        job.go()
    assert went == [("0a1b2c-0", ["0a0a0a"]), ("0a1b2c-0", []), ("0a1b2c-0", None)]


# --- what the job prints (SBX-20) ----------------------------------------------------------------------

def said(which: str, data: bytes) -> dict:
    return {which: base64.b64encode(data).decode()}


def test_what_the_runs_job_prints_is_relayed_to_this_processs_own_output_and_error(capfd):
    """SBX-20: each part as the service hands it on, in its order, all of it written before the run's process goes on
    (stop); what is no part of the job's (another event of the stream) is nothing."""
    relay = run_job.Relay()
    for event in (said("out", b"from a hook\n"), said("err", b"\xf0\x9f\x90\xb3 a warning\n"), {"end": 1}, None, said("out", b"no newline")):
        relay.heard(event)
    relay.stop()
    assert not relay.thread.is_alive()
    assert capfd.readouterr() == ("from a hook\nno newline", "🐳 a warning\n")


def test_an_output_nobody_takes_holds_up_neither_who_hears_the_job_nor_the_next_stream(monkeypatch):
    """The relay writes in a thread of its own: a full pipe keeps heard() from nothing; one nobody reads any more
    (EPIPE) loses what goes there, and what goes to the other stream is written all the same."""
    held, wrote = threading.Event(), []

    def write(fd, data):
        if fd == 1:
            held.wait(30)
            raise BrokenPipeError
        wrote.append(bytes(data))
        return 1  # a part at a time
    monkeypatch.setattr(run_job, "os", types.SimpleNamespace(write=write))
    relay = run_job.Relay()
    for _ in range(100):
        relay.heard(said("out", b"x" * 65536))
    relay.heard(said("err", b"abc"))
    assert wrote == []
    held.set()
    relay.stop()
    assert wrote == [b"abc", b"bc", b"c"]


# --- the run's process waits for its job ----------------------------------------------------------------

def waiting_on(*answers):
    left, asked = list(answers), []

    def ask(run, wait):
        asked.append((run, wait))
        answer = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(answer, Exception):
            raise answer
        return answer
    return ask, asked


def test_the_run_waits_for_its_job_through_a_restart_of_the_service_and_stops_with_what_it_says(monkeypatch):
    """SVC-38: a call that found the service away is asked again; what the service says a hook stopped the run with
    is the run's refusal (SBX-03); a service away for longer than AWAY ends the wait."""
    job = run_job.RunJob({"HOME": "/nowhere"}, "0a1b2c-0", [], AGENT)
    away = Unreachable("failed", "the sandbox service does not answer")
    ask, asked = waiting_on(None, away, away, None, {"command": []})
    assert job._waiting(ask) == {"command": []} and asked == [("0a1b2c-0", run_job.WAIT)] * 5
    with pytest.raises(Die, match="^Plugin 'p': no key$"):
        job._waiting(waiting_on(None, Error("failed", "Plugin 'p': no key"))[0])
    monkeypatch.setattr(run_job, "AWAY", -1)
    with pytest.raises(Die, match="does not answer"):
        job._waiting(waiting_on(away)[0])


def test_a_restart_of_the_sandbox_service_while_the_run_waits_for_its_spec_ends_no_run(sandbox_home, monkeypatch):
    """SVC-38: the run's process waits for its spec (container, held open by the daemon) as the unit is
    restarted: it asks the next daemon, which took the run back (SVC-37)."""
    monkeypatch.setattr(run_job, "WAIT", 2)
    monkeypatch.setattr(run_job, "EXECUTOR", None)  # its job is the test's
    env, run = sandbox_home.env_of_runs, "0a1b2c-00000000"
    job = run_job.RunJob(env, run, [], AGENT)
    job.open()
    asked, got, real = threading.Event(), {}, job.service.container
    job.service.container = lambda *a: asked.set() or real(*a)
    waiting = threading.Thread(target=lambda: got.update(spec=job.container()), daemon=True)
    waiting.start()
    assert asked.wait(30)
    sandbox_home.stop()  # the unit restarted
    sandbox_home.start()
    RunSandbox(token(env["HOME"], f"agent:a@{run}"), env).staged(None)  # its job, which ran on, says its host stages are done
    waiting.join(30)
    assert got["spec"].pop("command")[-1].endswith("/sandbox.py") and got == {"spec": {"entries": [], "build": []}}
    job.close()


def test_a_run_whose_job_ends_before_its_host_stages_are_done_is_stopped_with_that(sandbox_home, monkeypatch):
    """JOB-02, JOB-12, SBX-20: open() starts the run's executor, which runs the run's job; one that ended early is why
    the run stops, and what it printed reaches this process's own output."""
    env = sandbox_home.env_of_runs
    monkeypatch.setattr(run_job, "EXECUTOR", executor_running("import sys; print('from the job'); sys.exit(3)"))
    job = run_job.RunJob(env, "0a1b2c-00000001", [], AGENT)
    heard = []
    monkeypatch.setattr(run_job.Relay, "heard", lambda self, event: heard.append(event))
    job.open()
    assert job.open() is job.opened  # once
    with pytest.raises(Die, match="the run's job ended before its host stages were done"):
        job.container()
    job.close(why="its job ended")
    assert b"".join(base64.b64decode(e["out"]) for e in heard if "out" in e) == b"from the job\n"


def test_a_run_job_leaves_no_descriptor_open_opened_or_not(sandbox_home, tmp_path, monkeypatch):
    """The hold on the run, the relay and the service's calls: none left open once the run's process closed
    the run, nor where its open failed (the service away), whether it closes it or not."""
    monkeypatch.setattr(run_job, "EXECUTOR", None)
    env = sandbox_home.env_of_runs

    def fds():
        return len(os.listdir("/proc/self/fd"))
    before = fds()
    for i in range(5):
        job = run_job.RunJob(env, f"0a1b2c-0000000{i}", [], AGENT)
        job.open()
        job.close()
    assert until(lambda: fds() <= before, 10), f"{fds()} descriptors open, {before} before"
    monkeypatch.setattr(Client, "__init__", lambda self, service, token=None, env=None, wait=0.2, timeout=600.0, _real=Client.__init__:
                        _real(self, service, token, env, 0.2, timeout))
    sandbox_home.stop()
    for i in range(5):
        job = run_job.RunJob(env, f"0a1b2c-1000000{i}", [], AGENT)
        with pytest.raises(Die, match="systemctl --user status"):
            job.open()
        if i % 2:
            job.close()
    assert until(lambda: fds() <= before, 10), f"{fds()} descriptors open, {before} before"


def test_a_close_the_service_does_not_take_is_said_and_the_run_let_go_all_the_same(monkeypatch, capfd):
    """SVC-35: the service closes the run itself once nothing holds it (SVC-34): the hold ends whatever close_run said.
    A run never opened is not closed."""
    done = []

    def failing(run, why):
        done.append((run, why))
        raise Error("failed", "the sandbox service went before it answered close_run")
    job = run_job.RunJob({"HOME": "/nowhere"}, "0a1b2c-0", [], AGENT)
    job.service = types.SimpleNamespace(close_run=failing)
    job.close()
    assert done == []
    job.opened, job.hold, job.relay = {}, types.SimpleNamespace(closing=lambda: done.append("closing"), finish=lambda: done.append("let go")), run_job.Relay()
    job.close(why="no key")
    assert done == ["closing", ("0a1b2c-0", "no key"), "let go"] and not job.relay.thread.is_alive()
    assert "went before it answered close_run" in capfd.readouterr().err
