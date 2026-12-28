"""src/services/interface/server/jobs.py's Watching: what other services keep of what the user has entered, as a service may know of it (USR-04, USR-05, USR-09), asked of a stack's
executor of the test's (acceptance/services.py's, whose worker `watch` is played: `.files`)."""
import threading
import time
import types

import pytest

from acceptance.services import Executor
from services.interface.server import Error, Service, jobs
from support.poll import until


@pytest.fixture
def world(home, serve, monkeypatch):
    """.files, a service's Watching; .told, each change it heard of; .executor(versions) the stack's executor connected, .gone(it) let go."""
    monkeypatch.setattr(jobs, "CONNECT", 0.5)

    class Asking(Service):
        def connected(self, identity):
            self.files.connected()
    service = Asking("poll", has_jobs=True)
    w = types.SimpleNamespace(told=[], service=service)
    w.files = service.files = jobs.Watching(service.jobs, lambda name, version: w.told.append((name, version)))
    serve(service)
    made = []

    def executor(versions=None):
        made.append(Executor(home, "poll", versions=versions).ok())
        until(lambda: "executor" in service.jobs.executors)
        return made[-1]

    def gone(one):
        one.close()
        until(lambda: "executor" not in service.jobs.executors and w.files.worker is None)
    w.executor, w.gone = executor, gone
    yield w
    for one in made:
        one.close()


def test_USR_05_what_is_watched_is_fresh_until_the_executor_tells_of_a_change(world):
    e = world.executor({"system": 1, "project:b": 2})
    mark = world.files.mark()
    assert not world.files.fresh(["system"], mark)  # nobody looks at it yet
    world.files.watch({"system": 1, "project:b": 2})
    assert world.files.fresh(["system", "project:b"], mark)
    until(lambda: e.files.watched == {"system", "project:b"})
    e.files.changed("system", 3)
    until(lambda: world.told == [("system", 3)])
    assert not world.files.fresh(["system", "project:b"], mark) and world.files.fresh(["project:b"], mark)
    assert world.files.fresh(["system"], world.files.mark())  # for what was read since


def test_USR_09_a_change_between_the_read_and_the_watch_is_told(world):
    world.executor({"system": "newer"})
    mark = world.files.mark()
    world.files.watch({"system": "as read"})
    until(lambda: world.told == [("system", "newer")])
    assert not world.files.fresh(["system"], mark)


def test_a_file_read_without_a_version_is_asked_for_once_more(world):
    e = world.executor({"system": 1})
    world.files.watch({"system": jobs.UNHEARD})
    until(lambda: world.told == [("system", 1)])
    assert e.files.asked == [{"watch": ["system"], "seen": {}}]


def test_USR_09_with_no_executor_it_goes_on_and_the_next_is_told_what_was_seen_last(world):
    first = world.executor({"system": 1, "project:b": 2, "project:gone": 3})
    world.files.watch({"system": 1, "project:b": 2, "project:gone": 3})
    until(lambda: len(first.files.watched) == 3)
    first.files.changed("system", 4)
    until(lambda: world.told)
    mark = world.files.mark()
    world.gone(first)
    assert world.files.fresh(["system", "project:b", "project:gone"], mark)
    world.files.watch({"auth:late": 5})  # read by the one that went
    second = world.executor({"system": 4, "project:b": 7, "project:gone": None, "auth:late": 5})
    until(lambda: len(world.told) == 3)
    assert second.files.seen == {"system": 4, "project:b": 2, "project:gone": 3, "auth:late": 5} and sorted(world.told[1:], key=str) == [("project:b", 7), ("project:gone", None)]
    assert world.files.fresh(["system", "auth:late"], mark) and not world.files.fresh(["project:b"], mark)


def test_POLL_48_a_file_is_looked_at_each_in_its_turn(world):
    e = world.executor({"system": 1, "project:none": None})
    assert world.files.look("system") == 1 and world.files.look("project:none") is None
    assert len(e.files.starts) == 1  # one worker for the service
    e.files.held = True
    said = []
    asking = [threading.Thread(target=lambda p=p: said.append((p, world.files.look(p)))) for p in ("system", "project:none")]
    for t in asking:
        t.start()
    until(lambda: len(e.files.waiting) == 1)
    e.files.go_on()
    for t in asking:
        t.join(10)
    assert dict(said) == {"system": 1, "project:none": None}


@pytest.mark.parametrize("how", ["killed", "it ended"])
def test_USR_05_a_worker_that_ends_while_its_executor_stays_is_started_again(world, monkeypatch, how):
    """Regression: nothing was watched any more until something else was asked: each change since went untold."""
    monkeypatch.setattr(jobs, "AGAIN", 0.05)
    e = world.executor({"system": 1})
    world.files.watch({"system": 1})
    until(lambda: e.files.watched == {"system"})
    e.files.becomes("system", 2)
    e.tell(e.files.starts[0]["id"], **({"error": {"kind": "failed", "message": "killed"}} if how == "killed" else {"exit": 0}), last=True)
    until(lambda: world.told == [("system", 2)])
    assert len(e.files.starts) == 2 and e.files.seen == {"system": 1}
    e.files.changed("system", 3)
    until(lambda: world.told[-1] == ("system", 3))


def test_a_worker_is_started_again_for_no_service_that_watches_nothing_nor_without_an_executor(world, monkeypatch):
    monkeypatch.setattr(jobs, "AGAIN", 0.05)
    e = world.executor({"system": 1})
    assert world.files.look("system") == 1
    e.tell(e.files.starts[0]["id"], exit=0, last=True)
    until(lambda: world.files.worker is None)
    time.sleep(0.3)
    assert len(e.files.starts) == 1
    world.files.watch({"system": 1})
    until(lambda: len(e.files.starts) == 2)
    world.gone(e)
    time.sleep(0.3)
    assert world.files.worker is None


def test_a_question_nobody_answers_ends_and_its_late_answer_is_nobody_elses(world):
    e = world.executor({"system": 1, "project:b": 2})
    e.files.held = True
    with pytest.raises(Error, match="did not answer about system within 0.1 s") as late:
        world.files.look("system", timeout=0.1)
    assert late.value.kind == "timeout"
    e.files.go_on()
    assert world.files.look("project:b") == 2 and len(e.files.starts) == 2  # another worker


def test_UPX_29_an_entry_with_its_files_and_why_there_is_none(world):
    e = world.executor()
    e.files.gives = lambda name: {"get": name, "entry": {"type": "t"}, "files": {"credential": "eA=="}} if name == "k" else \
        {"get": name, "error": "no such entry"} if name == "none" else {"get": name}
    assert world.files.get("k") == {"entry": {"type": "t"}, "files": {"credential": "eA=="}} and e.files.asked == [{"get": "k"}]
    with pytest.raises(jobs.Failed, match="no such entry"):
        world.files.get("none")
    with pytest.raises(Error, match="gave no authentication 'odd'"):
        world.files.get("odd")


def test_JOB_06_without_an_executor_a_question_fails_saying_so(world):
    with pytest.raises(Error, match="the stack's job executor is not connected to the poll service"):
        world.files.look("system")


def test_USR_13_the_token_signed_for_an_entry_is_asked_for_alone(world):
    e = world.executor()
    e.files.gives = lambda name: {"get": name, "token": "dA==", "version": 1}
    assert world.files.token("g") == "dA==" and e.files.asked == [{"get": "g", "token": True}]


def test_AGS_08_an_agents_login_is_watched_as_that_agent(world):
    e = world.executor({"login:a": 1, "system": 1})
    world.files.watch({"login:a": 1, "system": 1})
    until(lambda: e.files.asked)
    [said] = e.files.asked
    assert said["as"] == {"login:a": world.service.sign("agent:a")}
