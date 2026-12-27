"""src/services/interface/server/jobs.py: a service's jobs and the job executors that take them (SVC-41..SVC-46,
JOB-05..JOB-14, POLL-10), over a service of the test's own in this process; the executors are the test's, which start
nothing and say what it has them say (acceptance/services.py's Executor)."""
import base64
import concurrent.futures
import threading
import time
import types

import pytest
from support.poll import until

from acceptance.services import Executor, ask, token
from services.interface.server import Error, Service, jobs
from services.interface.server.jobs import Failed, Talking, Worker

NAME = "credentials"
RUN, OTHER = "0a1b2c-1", "0b1b2c-1"
LINES = "claude-sandbox-user-executor"


def base(data) -> str:
    return base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode()


@pytest.fixture
def service(home, serve):
    """`service.open(run, **env)`: the Run, opened as the driver opens it."""
    found = serve(Service(NAME, has_jobs=True))

    def open_run(run=RUN, **env):
        assert "ok" in ask(home, "open_run", {"run": run, "env": env}, name=NAME)
        return found.runs[run]
    found.open = open_run
    return found


@pytest.fixture
def executor(home):
    """executor(identity, running): one connected; closed at the test's end."""
    made = []

    def connect(identity="executor", running=None):
        made.append(Executor(home, NAME, identity, running))
        return made[-1]
    yield connect
    for one in made:
        one.close()


@pytest.fixture
def later():
    """later(fn, *args, **kwargs): the call in a thread of its own: its Future."""
    pool = concurrent.futures.ThreadPoolExecutor(16)
    yield pool.submit
    pool.shutdown(wait=False, cancel_futures=True)


def failure(future, within=10) -> Error:
    with pytest.raises(Error) as e:
        future.result(within)
    return e.value


def goes(service, executor) -> None:
    """The executor's connections end, and the service has heard of it."""
    executor.close()
    until(lambda: executor.identity not in service.jobs.executors)


# --- a job, and what it answers ------------------------------------------------------------------------

def test_a_runs_job_goes_to_its_runs_executor_with_the_runs_environment_and_its_callers_token(home, service, executor, later):
    """SVC-41, SVC-44, SVC-45, JOB-05: named by its kind and arguments alone, and of no other run's, or the user's."""
    run, _ = service.open(A="1"), service.open(OTHER, A="2")
    users, mine, others = executor(), executor(f"executor@{RUN}"), executor(f"executor@{OTHER}")
    asked = later(service.jobs.run, "mint", ["plugin", "p", 7], caller=f"plugin:p@{RUN}", run=run, timeout=5, input="in")
    job = mine.job()
    assert job == {"id": job["id"], "kind": "mint", "args": ["plugin", "p", "7"], "env": {"A": "1"}, "timeout": 5, "input": "in",
                   "tokens": {f"plugin:p@{RUN}": token(home, f"plugin:p@{RUN}")}}
    mine.answer(job, {"a": [1]})
    assert asked.result(10) == {"a": [1]} and service.jobs.jobs == {}
    asked = later(service.jobs.run, "catalog", ["p"], timeout=5)
    job = users.job()
    assert job == {"id": job["id"], "kind": "catalog", "args": ["p"], "tokens": {}, "timeout": 5}  # no environment: the executor's own
    users.answer(job, None)
    assert asked.result(10) is None
    assert mine.said(0.1) is None and others.said(0.1) is None


def test_what_a_job_prints_comes_in_parts_and_its_warning_beside_its_answer(service, executor, later):
    e, said = executor(), []
    asked = later(service.jobs.run, "x", [], timeout=5, said=said)
    job = e.job()
    whole = '{"é": 1}\n'.encode()
    for part in (dict(out=base(whole[:3])), dict(err=base("heads "), out=base(whole[3:])), dict(err=base("up\n")), dict(exit=0), dict(last=True)):
        assert e.tell(job, **part) == {"ok": None}
        if "last" not in part:
            assert not asked.done()
    assert asked.result(10) == {"é": 1} and said == ["heads up\n"]


@pytest.mark.parametrize("what, kind, message, own", [
    (dict(err=base("\n  the vault is sealed \nmore\n"), exit=3), "failed", "the vault is sealed", True),
    (dict(exit=4), "failed", "the job exited with status 4", False), (dict(exit=-9), "failed", "the job exited with status -9", False),
    (dict(out=base("not json"), exit=0), "failed", "the job printed no answer", False),
    (dict(out=base("no"), err=base("why not"), exit=0), "failed", "why not", False),
    (dict(error={"kind": "timeout", "message": "it ran longer than 5 s"}), "timeout", "it ran longer than 5 s", False),
    (dict(error={"kind": "too_large", "message": "more than 64 MiB"}), "too_large", "more than 64 MiB", False),
    (dict(error={"kind": "bad_request", "message": "no kind x"}), "bad_request", "no kind x", False),
    (dict(error={"kind": "weird"}), "failed", "the job was killed", False), (dict(), "failed", "status None", False)])
def test_a_job_that_fails_fails_the_call_with_its_kind_and_first_line(service, executor, later, what, kind, message, own):
    """SVC-42, SVC-43, SVC-46, JOB-09; `own`: said by the job itself, for the user (CPX-06)."""
    e = executor()
    asked = later(service.jobs.run, "x", [], timeout=5)
    e.tell(e.job(), **what, last=True)
    why = failure(asked)
    assert (why.kind, isinstance(why, Failed)) == (kind, own) and message in why.message


def test_a_job_that_answers_nothing_needs_no_json(service, executor, later):
    e = executor()
    asked = later(service.jobs.run, "x", [], timeout=5, answers=False)
    e.tell(e.job(), out=base("whatever"), exit=0, last=True)
    assert asked.result(10) is None


def test_an_executor_tells_of_the_jobs_it_was_handed_alone_and_until_they_end(home, service, executor, later):
    """JOB-05: of another's, or one that is over, it is told not_found; what is no base64 is refused and changes nothing."""
    run = service.open()
    users, mine = executor(), executor(f"executor@{RUN}")
    asked = later(service.jobs.run, "x", [], run=run, timeout=5)
    job = mine.job()
    assert users.tell(job, exit=0, last=True)["error"]["kind"] == "not_found"
    assert mine.tell(job, out="%%")["error"] == {"kind": "bad_request", "message": "job: out is base64"}
    assert mine.tell("nope", last=True)["error"]["kind"] == "not_found"
    assert ask(home, "job", {"id": job["id"], "last": True}, f"plugin:p@{RUN}", NAME)["error"]["kind"] == "refused"
    mine.answer(job, 1)
    assert asked.result(10) == 1 and mine.tell(job, exit=1, last=True)["error"]["kind"] == "not_found"


def test_a_jobs_first_line_and_standard_error_are_kept_to_a_size(service, executor, later, monkeypatch):
    monkeypatch.setattr(jobs, "SAID", 10)
    e, said = executor(), []
    asked = later(service.jobs.run, "x", [], timeout=5, said=said)
    job = e.job()
    for _ in range(3):
        e.tell(job, err=base("12345678"))
    e.tell(job, exit=1, last=True)
    assert failure(asked).message == "1234567812" and said == ["1234567812"]
    assert jobs.first_line(b"\n \n" + b"x" * 5000) == "x" * jobs.FIRST_LINE


# --- an executor that is not there, or goes ---------------------------------------------------------------

def test_JOB_06_without_its_executor_in_time_a_job_fails_naming_it_and_is_handed_to_none_that_comes_later(service, executor, monkeypatch):
    monkeypatch.setattr(jobs, "CONNECT", 0.2)
    run = service.open()
    executor()  # the user's runs no job of a run's
    with pytest.raises(Error, match=f"the run's job executor executor@{RUN} is not connected to the {NAME} service") as e:
        service.jobs.run("x", [], run=run, timeout=5)
    assert e.value.kind == "failed" and service.jobs.jobs == {}
    assert executor(f"executor@{RUN}").ok().said(0.1) is None


def test_JOB_06_the_users_executor_is_named_with_where_to_look(service, monkeypatch):
    monkeypatch.setattr(jobs, "CONNECT", 0.1)
    with pytest.raises(Error, match=f"the user's job executor is not connected to the {NAME} service: see sudo journalctl -t {LINES}"):
        service.jobs.run("x", [], timeout=5)


def test_a_job_waits_for_an_executor_that_connects_in_time(service, executor, later):
    asked = later(service.jobs.run, "x", [], timeout=5)
    until(lambda: service.jobs.jobs)
    e = executor()
    e.answer(e.job(), "late")
    assert asked.result(10) == "late"


def test_JOB_07_a_job_whose_executor_goes_may_have_been_carried_out_and_is_handed_out_no_second_time(service, executor, later):
    first = executor()
    asked = later(service.jobs.run, "x", ["1"], timeout=60)
    first.job()
    goes(service, first)
    why = failure(asked)
    assert why.kind == "failed" and "executor went before the job x ended: it may have been carried out" in why.message
    second = executor().ok()
    asked = later(service.jobs.run, "x", ["2"], timeout=60)
    job = second.job()
    assert job["args"] == ["2"]
    second.answer(job, 2)
    assert asked.result(10) == 2


@pytest.mark.parametrize("sent", [0, 1], ids=["none-sent", "the-first-sent"])
def test_JOB_06_a_job_that_never_reached_the_executor_that_went_is_the_next_ones(service, executor, later, sent):
    """Regression: a job handed to an executor's stream that ended before it was sent failed as one that may have been carried out (JOB-07)."""
    call = types.SimpleNamespace(run=None, caller=types.SimpleNamespace(identity="executor"), closed=threading.Event())
    stream = service.jobs._stream(call)
    assert next(stream) == {}
    talks = Talking(service.jobs, "talks", [], None)
    talks.say("first line")
    asked = later(service.jobs.run, "x", ["1"], timeout=60)
    until(lambda: len(service.jobs.jobs) == 2)
    if sent:
        assert next(stream)["start"]["kind"] == "talks"
        assert next(stream) == {"say": {"id": talks.job.id, "line": "first line"}}  # on its way as the stream ends
    stream.close()
    second = executor().ok()
    if sent:  # it had that one
        with pytest.raises(Error, match="it may have been carried out"):
            talks.line(5, "say")
    else:
        assert second.job()["kind"] == "talks" and second.said() == {"say": {"id": talks.job.id, "line": "first line"}}
    job = second.job()
    assert job["args"] == ["1"]
    second.answer(job, "once")
    assert asked.result(10) == "once"


def test_JOB_10_one_executor_of_an_identity_at_a_time_the_first_going_on(service, executor, later):
    service.open()
    first, runs = executor().ok(), executor(f"executor@{RUN}").ok()  # another identity is another executor
    second = executor()
    assert second.first["error"]["kind"] == "conflict" and "another executor is connected" in second.first["error"]["message"]
    asked = later(service.jobs.run, "x", [], timeout=5)
    first.answer(first.job(), 1)
    assert asked.result(10) == 1 and second.said(0.1) is None and runs.said(0.1) is None
    goes(service, first)
    executor().ok()


def test_a_job_its_executor_says_nothing_of_is_given_up_some_time_after_its_timeout_and_ended(service, executor, later, monkeypatch):
    monkeypatch.setattr(jobs, "LATE", 0.3)
    e = executor()
    asked = later(service.jobs.run, "x", [], timeout=0.2)
    job = e.job()
    why = failure(asked)
    assert (why.kind, why.message) == ("timeout", "the job ran longer than 0.2 s")
    assert e.said() == {"end": job["id"]} and e.tell(job, last=True)["error"]["kind"] == "not_found"


def test_a_job_that_is_ended_is_over_for_the_service_at_once_and_its_executor_told(service, executor):
    e = executor()
    job = service.jobs.begin("x", [])
    assert e.job()["id"] == job.id
    service.jobs.end(job)
    assert job.done and e.said() == {"end": job.id} and service.jobs.jobs == {}
    service.jobs.end(job)  # once
    assert e.said(0.1) is None


# --- a run that closes (SVC-35) -----------------------------------------------------------------------------

def test_SVC_35_a_run_that_closes_has_its_jobs_ended_and_its_executor_let_go_of_and_no_others(home, service, executor, later):
    run = service.open()
    users, mine = executor().ok(), executor(f"executor@{RUN}").ok()
    asked, other = later(service.jobs.run, "x", [], run=run, timeout=60), later(service.jobs.run, "y", [], timeout=60)
    job, theirs = mine.job(), users.job()
    ask(home, "close_run", {"run": RUN}, name=NAME)
    assert f"run {RUN} closed before its job ended" in failure(asked).message
    assert mine.said() == {"end": job["id"]} and mine.said() == {"end": True}  # the stream's own end
    until(lambda: f"executor@{RUN}" not in service.jobs.executors)
    assert mine.tell(job, exit=0, last=True)["error"]["kind"] == "not_found"  # taken, though the run is closed
    assert executor(f"executor@{RUN}").first["error"]["kind"] == "refused"
    users.answer(theirs, 1)
    assert other.result(10) == 1


def test_SBX_26_a_job_begun_as_the_run_closed_waits_for_the_executor_to_come_not_the_one_let_go_of(service, executor):
    """Regression: until the stream of the executor let go of had ended, a moment later, it was still taken for the run's: a run
    started again at once lost its job to it, and "the job ended while its executor was away"."""
    run, before = service.open(), executor(f"executor@{RUN}")
    with service.jobs.changed:  # that stream cannot end meanwhile
        service.jobs.close(run)
        job = service.jobs.begin("stage", [RUN], run=run, kept=True)
        assert not job.handed
    after = executor(f"executor@{RUN}")
    assert after.job()["id"] == job.id and not job.done and before.said(5) == {"end": True}
    until(before.ended.is_set)
    assert service.jobs.executors[f"executor@{RUN}"] is job.at  # the old stream's end took nothing of the new one's


def test_a_run_that_closes_but_for_one_job_lets_its_executor_finish_that_one(service, executor):
    """SBX-04: the run's job has its exit hooks to run."""
    run = service.open()
    e = executor(f"executor@{RUN}").ok()
    stage, page = service.jobs.begin("stage", [], run=run, kept=True), service.jobs.begin("page-server", [], run=run, kept=True)
    assert [e.job()["id"], e.job()["id"]] == [stage.id, page.id]
    service.jobs.close(run, but=stage)
    assert e.said() == {"end": page.id} and page.done and not stage.done
    e.tell(stage.id, exit=0, last=True)
    assert service.jobs.ended_within(stage, 10) and stage.exit == 0
    service.jobs.close(run)
    assert e.said() == {"end": True}


# --- the jobs an executor keeps (JOB-08, JOB-12, JOB-14) -------------------------------------------------------

@pytest.fixture
def stage(service, executor):
    """A run's job, kept, its executor connected: `.job`, `.executor`, `.printed` what it printed, `.run`."""
    class Stage:
        run, printed = service.open(), []
        executor_of = staticmethod(lambda running=None: executor(f"executor@{RUN}", running))
    Stage.job = service.jobs.begin("stage", [RUN], run=Stage.run, kept=True, sink=lambda which, data: Stage.printed.append((which, data)))
    Stage.executor = Stage.executor_of()
    assert Stage.executor.job()["id"] == Stage.job.id
    return Stage


def test_JOB_08_a_kept_job_goes_on_where_its_executor_comes_back_naming_it_and_is_not_handed_out_again(service, stage):
    stage.executor.tell(stage.job.id, out=base("one"))
    goes(service, stage.executor)
    assert not stage.job.done
    back = stage.executor_of([stage.job.id]).ok()
    assert back.said(0.1) is None and service.jobs.away == {}
    back.tell(stage.job.id, out=base("two"), err=base("!"))
    back.tell(stage.job.id, exit=3, last=True)
    assert (stage.job.done, stage.job.exit) == (True, 3) and stage.printed == [("out", b"one"), ("out", b"two"), ("err", b"!")]


def test_a_kept_job_its_executor_comes_back_without_has_ended_meanwhile(service, stage):
    goes(service, stage.executor)
    back = stage.executor_of().ok()
    assert stage.job.done and "ended while its executor was away" in stage.job.error.message
    assert back.said(0.1) is None  # and is not handed out a second time


def test_JOB_12_a_kept_job_whose_executor_stays_away_has_ended_and_not_before(service, stage):
    service.jobs.look()
    goes(service, stage.executor)
    [until_] = service.jobs.away.values()
    assert 0 < until_ - time.monotonic() <= jobs.CONNECT == 10
    service.jobs.look()
    assert not stage.job.done
    service.jobs.away[f"executor@{RUN}"] = 0
    service.jobs.look()
    assert stage.job.done and f"the job ended: its executor executor@{RUN} is gone" in stage.job.error.message


def test_a_kept_job_no_executor_ever_came_for_has_ended_too(service):
    run = service.open()
    job = service.jobs.begin("stage", [RUN], run=run, kept=True)
    service.jobs.away[f"executor@{RUN}"] = 0
    until(lambda: job.done)  # the service looks itself
    assert job.error is not None and service.jobs.jobs == {}


@pytest.mark.parametrize("before", ["a stage begun", "one of before the start", "one of before, which counts already"])
def test_SBX_35_JOB_12_another_kept_job_does_not_shorten_the_time_its_executor_has_to_connect(service, before):
    """Regression: a page server asked for before the run's executor had connected left it 10 s, after which the run's own job was taken as ended too."""
    run, identity = service.open(), f"executor@{RUN}"
    stage = service.jobs.begin("stage", [RUN], run=run, kept=True, connect=float("inf")) if before == "a stage begun" else service.jobs.expect("old1", "stage", run)
    if before == "one of before, which counts already":
        service.jobs.awaited()
    had = service.jobs.away[identity]
    page = service.jobs.begin("page-server", ["p"], run=run, kept=True)
    assert service.jobs.away[identity] == had and not stage.done and not page.done


def test_another_kept_job_with_more_time_gives_its_executor_that(service):
    run = service.open()
    service.jobs.begin("page-server", ["p"], run=run, kept=True)
    service.jobs.begin("stage", [RUN], run=run, kept=True, connect=60)
    assert service.jobs.away[f"executor@{RUN}"] > time.monotonic() + 50


def test_a_job_from_before_the_daemon_started_again_is_its_executors_to_say_whether_it_runs(service, executor):
    """JOB-12: within 30 s; a second kept one of the run that it does not name has ended."""
    run, printed = service.open(), []
    stage = service.jobs.expect("old1", "stage", run, lambda which, data: printed.append(data))
    page = service.jobs.expect("old2", "page-server", run)
    assert service.jobs.away[f"executor@{RUN}"] == float("inf")  # it cannot reach the service yet (NET-06)
    service.jobs.awaited()
    assert 20 < service.jobs.away[f"executor@{RUN}"] - time.monotonic() <= jobs.RESTARTED == 30
    e = executor(f"executor@{RUN}", ["old1"]).ok()
    assert not stage.done and page.done and e.said(0.1) is None  # neither is handed out
    e.tell("old1", out=base("more"), exit=0, last=True)
    assert stage.done and printed == [b"more"]


def test_JOB_14_an_executor_whose_runs_job_was_taken_as_ended_is_refused_whether_or_not_the_runs_new_one_is_connected(service, stage):
    """The run opened anew since has a job, and an executor, of its own, which this one hears nothing of."""
    late = stage.executor_of(["given-up"])  # its identity is connected: that would be `conflict`
    assert late.first["error"]["kind"] == "refused"
    assert f"the job of the run {RUN} that it still runs has been taken as ended" in late.first["error"]["message"]
    goes(service, stage.executor)
    assert stage.executor_of(["given-up", "its-page"]).first["error"]["kind"] == "refused"
    assert not stage.job.done and stage.executor_of([stage.job.id]).ok()


def test_a_page_server_the_service_gave_up_is_ended_where_its_runs_job_goes_on(service, stage):
    goes(service, stage.executor)
    back = stage.executor_of([stage.job.id, "gone-page"]).ok()
    assert back.said() == {"end": "gone-page"} and not stage.job.done


def test_the_users_executor_has_no_run_and_is_never_refused_for_what_it_still_runs(executor, service):
    assert executor(running=["old"]).ok().said() == {"end": "old"}


# --- a job that lives for a while (Talking), and a source's job worker (POLL-10) --------------------------------------

def test_a_job_that_talks_is_told_lines_and_its_lines_are_values_or_texts(service, executor, later):
    e = executor()
    talking = Talking(service.jobs, "agent-sign-in", ["a"], "agent:a")
    job = e.job()
    assert set(job["tokens"]) == {"agent:a"} and "timeout" not in job
    e.tell(job, out=base('"https://x"\nno json\n{"a"'))
    assert talking.line(5, "print") == "https://x" and talking.line(5, "print") == "no json"
    asked = later(talking.line, 10, "print")
    e.tell(job, out=base(": 1}\n"), err=base("old"))
    assert asked.result(10) == {"a": 1} and talking.err == b"old"
    talking.say("the code")
    assert e.said() == {"say": {"id": job["id"], "line": "the code"}} and talking.err == b"" and talking.alive
    e.tell(job, out=base("last words\n"), exit=5, last=True)
    assert talking.line(5, "print") == "last words" and (talking.alive, talking.exited) == (False, 5)
    with pytest.raises(Failed, match="it ended before it could print"):
        talking.line(5, "print")


def test_one_that_says_nothing_in_time_is_killed(service, executor):
    e = executor()
    talking = Talking(service.jobs, "x", [], "agent:a")
    job = e.job()
    with pytest.raises(Error, match="it did not answer within 0.2 s, and was killed") as why:
        talking.line(0.2, "answer")
    assert why.value.kind == "timeout" and e.said() == {"end": job["id"]} and not talking.alive and talking.exited is None


def test_one_whose_executor_is_not_there_fails_as_any_job(service, monkeypatch):
    """JOB-06; and one that goes, JOB-07."""
    monkeypatch.setattr(jobs, "CONNECT", 0.2)
    with pytest.raises(Error, match=LINES):
        Talking(service.jobs, "x", [], "agent:a").line(60, "answer")
    assert service.jobs.jobs == {}


def test_the_time_a_talking_job_has_counts_from_its_being_handed_out(service, executor, later):
    talking = Talking(service.jobs, "x", [], "agent:a")
    asked = later(talking.line, 1.0, "answer")
    time.sleep(1.2)  # more than it has: no executor yet
    e = executor()
    e.tell(e.job(), out=base("1\n"))
    assert asked.result(10) == 1


@pytest.fixture
def worker(service, executor, later):
    """A worker of the source `s`, ready, and what plays it: `.w`, `.e`, `.job`, `.answer(value)` the next call answered."""
    class Playing:
        e = executor()
        job = None

        @classmethod
        def answer(cls, line):
            said = cls.e.said()
            cls.e.tell(cls.job, out=base(line + "\n"))
            return said["say"]["line"]
    made = later(Worker, service.jobs, "worker", ["p", "plug", "s"], "plugin:plug", 10)
    Playing.job = Playing.e.job()
    Playing.e.tell(Playing.job, out=base('{"ready": true}\n'))
    Playing.w = made.result(10)
    return Playing


def test_POLL_10_a_worker_answers_each_call_in_its_one_job_a_calls_own_error_that_calls(worker, later):
    assert (worker.job["kind"], worker.job["args"], set(worker.job["tokens"])) == ("worker", ["p", "plug", "s"], {"plugin:plug"})
    for n in range(2):
        asked = later(worker.w.call, {"do": n}, 10)
        assert worker.answer('{"ok": %d}' % n) == '{"do": %d}' % n and asked.result(10) == n
    asked = later(worker.w.call, {}, 10)
    worker.answer('{"error": "it raised"}')
    assert failure(asked).message == "it raised" and worker.w.alive
    asked = later(worker.w.call, {}, 10)
    worker.answer('{"ok": null}')
    assert asked.result(10) is None


def test_POLL_11_a_worker_past_a_calls_timeout_is_killed_and_takes_no_more(worker, later):
    asked = later(worker.w.call, {}, 0.3)
    assert "say" in worker.e.said()
    why = failure(asked)
    assert why.kind == "timeout" and "it did not answer within 0.3 s" in why.message
    assert worker.e.said() == {"end": worker.job["id"]} and not worker.w.alive
    with pytest.raises(Error, match="the job worker has ended"):
        worker.w.call({}, 10)


def test_SVC_43_a_worker_its_executor_killed_fails_the_call_with_the_kind_it_says(worker, later):
    asked = later(worker.w.call, {}, 10)
    worker.e.said()
    worker.e.tell(worker.job, error={"kind": "too_large", "message": "it answered more than 64 MiB"}, last=True)
    assert failure(asked).kind == "too_large" and not worker.w.alive and worker.w.exited is None


def test_POLL_35_a_worker_that_ends_mid_call_fails_it_with_its_first_line_and_leaves_its_status(worker, later):
    asked = later(worker.w.call, {}, 10)
    worker.e.said()
    worker.e.tell(worker.job, err=base("gh: not logged in\n"), exit=4, last=True)
    assert failure(asked).message == "gh: not logged in"
    assert (worker.w.exited, worker.w.err) == (4, b"gh: not logged in\n")  # LOG-25: for whoever logs it


def test_a_worker_that_answers_no_verdict_is_killed(worker, later):
    asked = later(worker.w.call, {}, 10)
    worker.answer("[1]")
    assert "answered no verdict" in failure(asked).message
    assert worker.e.said() == {"end": worker.job["id"]} and not worker.w.alive


@pytest.mark.parametrize("line, last, why", [
    ('{"error": "no plugin here"}', {}, "no plugin here"), ('{"ready": false}', {}, "the job worker said no ready"),
    ("", dict(err=base("boom\n"), exit=1, last=True), "boom"), ("", dict(exit=0, last=True), "it ended before it could get ready")])
def test_a_worker_that_cannot_get_ready_says_why_and_is_ended(service, executor, later, line, last, why):
    e = executor()
    made = later(Worker, service.jobs, "worker", [], "plugin:p", 10)
    job = e.job()
    e.tell(job, **({"out": base(line + "\n")} if line else {}), **last)
    assert why in failure(made).message and service.jobs.jobs == {}
    assert last or e.said() == {"end": job["id"]}


def test_a_worker_takes_one_call_at_a_time(worker, later):
    first = later(worker.w.call, 1, 10)
    line = worker.e.said()["say"]["line"]
    second = later(worker.w.call, 2, 10)
    assert worker.e.said(0.2) is None  # not sent before the first is answered
    worker.e.tell(worker.job, out=base('{"ok": "one"}\n'))
    assert line == "1" and first.result(10) == "one" and worker.answer('{"ok": "two"}') == "2" and second.result(10) == "two"


def test_the_service_is_told_that_an_executor_is_connected(service, executor, monkeypatch):
    """POLL-47 goes by it."""
    told, heard = [], threading.Event()
    monkeypatch.setattr(service, "connected", lambda identity: (told.append(identity), heard.set()))
    executor().ok()
    assert heard.wait(10) and told == ["executor"]
