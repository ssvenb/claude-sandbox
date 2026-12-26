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
from interfaces.driver.host import plan, run_job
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


# --- the run is opened with its plan (USR-02, SEC-117) ----------------------------------------------------------

class Asked:
    """The sandbox service as RunJob opens a run on it: `.asked` each call, its keywords and all."""

    def __init__(self):
        self.asked, self.client = [], None

    def hand_plan(self, plan):
        self.asked.append(("hand_plan", plan))
        return "5e551011"

    def open_run(self, *args):
        self.asked.append(("open_run", *args))
        return {"dir": "/d"}


@pytest.fixture
def opens(monkeypatch):
    monkeypatch.setattr(run_job, "Hold", lambda *a: types.SimpleNamespace(closing=lambda: None, finish=lambda: None))
    monkeypatch.setattr(run_job, "Relay", lambda: types.SimpleNamespace(heard=None, stop=lambda: None))
    monkeypatch.setattr(run_job, "RunSandbox", lambda token, env: Asked())


PLAN = {"run": {"agent": "a"}, "paths": {"SANDBOX_SETTINGS_DIR": "settings", "KEY": "host/KEY"}, "user": {"settings_dir": "/u"}}
FILES = {"files": [{"path": "host/KEY", "data": "aw=="}], "follow": [{"entry": "g", "path": "/t", "version": "1"}]}


def test_USR_02_a_sessions_run_is_opened_as_that_sessions_with_the_plans_files_where_its_jobs_find_them(opens, monkeypatch):
    """The run's own container has none of the files (SEC-117): it names the session, and each variable of the plan's `paths` its place in the
    executor's container; what another plugin's variable says stays."""
    monkeypatch.setenv(run_job.SESSION, "0badcafe")
    job = run_job.RunJob({"HOME": "/h", "KEY": "/u/key", "X": "1"}, "0a1b2c-0", [types.SimpleNamespace(name="p", sibling=None)], AGENT, PLAN)
    env = {"HOME": "/h", "KEY": f"{plan.PLACE}/host/KEY", "SANDBOX_SETTINGS_DIR": f"{plan.PLACE}/settings", "X": "1"}
    assert job.env == env  # before it is open anywhere
    job.open()
    assert job.service.asked == [("open_run", "0a1b2c-0", env, [{"name": "p", "sibling": False}], "a", run_job.EXECUTOR, "0badcafe")]


def test_USR_02_a_run_without_a_session_hands_its_plans_files_itself_and_opens_with_the_id_it_gets(opens, monkeypatch):
    """What of its plan is no file's, `run`, stays with it, and a session's id in its environment is no word of its own."""
    monkeypatch.setenv(run_job.SESSION, "0badcafe")
    job = run_job.RunJob({"HOME": "/h"}, "0a1b2c-0", [], AGENT, {**PLAN, **FILES})
    job.open()
    [handed, opened] = job.service.asked
    assert handed == ("hand_plan", {**FILES, "paths": PLAN["paths"], "user": PLAN["user"]}) and opened[-1] == "5e551011"
    monkeypatch.delenv(run_job.SESSION)
    job = run_job.RunJob({"HOME": "/h"}, "0a1b2c-0", [], AGENT)  # a test's, of no plan and no session
    job.open()
    assert job.env == {"HOME": "/h"} and [(what, args[-1]) for what, *args in job.service.asked] == [("open_run", None)]


def test_a_plan_the_service_does_not_take_opens_no_run_and_says_why(opens):
    job = run_job.RunJob({"HOME": "/h"}, "0a1b2c-0", [], AGENT, {**PLAN, **FILES})
    job.service.hand_plan = lambda plan: (_ for _ in ()).throw(Error("bad_request", "hand_plan: no path in it"))
    with pytest.raises(Die, match="^hand_plan: no path in it$"):
        job.open()
    assert job.opened is None and job.service.asked == []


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


def test_a_restart_of_the_sandbox_service_while_the_run_waits_for_its_host_stages_ends_no_run(sandbox_home, monkeypatch):
    """SVC-38: the run's process waits for its job's host stages (host_stages, held open by the daemon) as its container
    is made anew: it asks the next daemon, which took the run back (SVC-37)."""
    monkeypatch.setattr(run_job, "WAIT", 2)
    monkeypatch.setattr(run_job, "EXECUTOR", None)  # its job is the test's
    env, run = sandbox_home.env_of_runs, "0a1b2c-00000000"
    job = run_job.RunJob(env, run, [], AGENT)
    job.open()
    asked, got, real = threading.Event(), [], job.service.host_stages
    job.service.host_stages = lambda *a: asked.set() or real(*a)
    waiting = threading.Thread(target=lambda: got.append(job.stages()), daemon=True)
    waiting.start()
    assert asked.wait(30)
    sandbox_home.stop()  # its container made anew
    sandbox_home.start()
    RunSandbox(token(env["HOME"], f"agent:a@{run}"), env).staged(None)  # its job, which ran on, says its host stages are done
    waiting.join(30)
    assert got == [None]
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
        job.stages()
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
        with pytest.raises(Die, match="systemctl status claude-sandbox-stack.service, sudo journalctl -t claude-sandbox-sandbox"):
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
