"""A run a driver asks the sandbox service for (USR-02, USR-04): what src/services/sandbox/host/daemon.py has the user's executor, a test's here, work out, and what becomes of its answer. What
the job makes of it: src/interfaces/driver/tests/unit/test_plan_job.py; what the run's containers are handed of a plan: test_contained.py."""
import json
import threading

import pytest

from acceptance.services import Executor, address_of, greeted, token
from interfaces.service.host.sandbox import Client, Failed, Records
from services.interface.server import jobs
from services.sandbox.host import daemon as sandbox_daemon

RID = "0a1b2c"
ARGS = ["--project", "p", "--run-id", RID, "--chat"]
ANSWER = {"plan": {"run": {"id": "r"}, "files": [], "paths": {}, "user": {}, "follow": []}, "argv": ["/run", *ARGS], "ui": "chat", "key": f"p/{RID}", "meta": {"project": "p", "demo": True},
          "locks": {"demo p branch x": "The demo"}, "model": "sonnet", "effort": "low"}


@pytest.fixture
def svc(serve):
    return serve(sandbox_daemon.Sandbox())


@pytest.fixture
def executor(svc, home):
    ex = Executor(home, "sandbox").ok()
    yield ex
    ex.close()


class Start(threading.Thread):
    """A driver's start, asked meanwhile: `.said()` its answer, or what it raised."""

    def __init__(self, env, **asked):
        super().__init__(daemon=True)
        self.client, self.asked, self.came = Client(env), {"args": ARGS, "env": {"A": "1"}, "run_id": RID, **asked}, None
        self.start()

    def run(self):
        try:
            self.came = self.client.start(**self.asked)
        except Exception as e:  # noqa: BLE001 - what it is, the test looks at
            self.came = e

    def said(self):
        self.join(30)
        assert not self.is_alive()
        return self.came


def test_the_executor_is_handed_what_the_driver_said_the_runs_record_and_the_files_records_name(env, svc, executor):
    mine, records = {"agent": "an-agent", "file": "/b.json"}, Records(env)
    for run_id, rec in ((RID, mine), ("0d0d0d", {"file": "/a.json"}), ("0e0e0e", {"file": 7}), ("0f0f0f", {"file": "/b.json"}), ("aaaaaa", "none")):
        records.put("run-records", run_id, rec)
    start = Start(env, directory="/d", effort="high")
    job = executor.job()
    assert (job["kind"], job["args"], job["tokens"], "env" in job, job["timeout"]) == ("plan", [], {}, False, 60)
    assert json.loads(job["input"]) == {"args": ARGS, "env": {"A": "1"}, "directory": "/d", "effort": "high", "record": mine, "files": ["/a.json", "/b.json"]}
    assert svc.sessions.list() == []
    executor.answer(job, ANSWER)
    session = start.said()["session"]
    s = svc.sessions.get(session["id"])
    assert (s.ui, s.run_id, s.key, s.meta, s.locks, s.info["model"], s.info["effort"]) == ("chat", RID, f"p/{RID}", ANSWER["meta"], ANSWER["locks"], "sonnet", "low")


def test_a_run_that_cannot_be_is_refused_with_what_the_job_said_and_is_no_session(env, svc, executor):
    start = Start(env)
    job = executor.job()
    assert json.loads(job["input"]) == {"args": ARGS, "env": {"A": "1"}, "directory": "", "effort": "", "record": None, "files": []}
    executor.answer(job, "", exit=1, err="No project 'p': there is no such file\nand more")
    said = start.said()
    assert isinstance(said, ValueError) and str(said) == "No project 'p': there is no such file" and svc.sessions.list() == []


def test_JOB_06_without_an_executor_the_start_fails_naming_it(env, svc, monkeypatch):
    monkeypatch.setattr(jobs, "CONNECT", 0.1)
    said = Start(env).said()
    assert isinstance(said, Failed) and "the user's job executor is not connected to the sandbox service" in str(said) and svc.sessions.list() == []


def test_SVC_69_a_run_whose_record_cannot_be_read_is_not_taken_for_one_without(env, svc):
    Records(env).put("run-records", RID, "none")
    said = Start(env).said()
    assert isinstance(said, Failed) and f"the record of run {RID} holds no JSON object" in str(said)


def test_a_driver_that_goes_while_its_run_is_worked_out_leaves_no_session(env, home, svc, executor, monkeypatch):
    """run.sh, ended by its user: nobody would know of the session."""
    over, start = threading.Event(), svc.start_session

    def ended(call, **asked):
        try:
            return start(call, **asked)
        finally:
            over.set()
    monkeypatch.setattr(svc.ops["start"], "fn", sandbox_daemon._session(ended))
    wire = greeted(address_of(home, "sandbox"), token(home, "driver"))
    wire.send({"v": 2, "op": "start", "args": {"args": ARGS, "env": {}, "run_id": RID}})
    job = executor.job()
    wire.close()
    executor.answer(job, ANSWER)
    assert over.wait(30) and svc.sessions.list() == []


def test_a_start_of_neither_arguments_nor_a_command_is_refused(env, svc):
    with pytest.raises(ValueError, match="a session runs a command"):
        Client(env).start(run_id=RID)
