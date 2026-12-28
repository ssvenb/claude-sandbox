"""src/services/interface/server/checking.py: what a driver asks of what a service keeps, passed on to the worker `settings` of the stack's executor with what there is, its answers back, each to
whoever asked, and what it says kept. The executor is the test's (acceptance/services.py's); the real one behind the services: src/interfaces/driver/tests/acceptance/test_settings.py."""
import base64
import json
import threading
import types

import pytest

from acceptance.services import Executor
from services.interface.server import Error, Service, checking, jobs
from support.poll import until


@pytest.fixture
def world(home, serve, monkeypatch):
    """.settings a Checking, over what is kept in .kept; .asks(**what) a request in a thread of its own, its answer or Error in the list this gives; .executor the stack's, .started and .lines
    what it was handed; .says(line, job) what the worker prints."""
    monkeypatch.setattr(jobs, "CONNECT", 0.5)
    service = Service("sandbox", has_jobs=True)
    serve(service)
    w = types.SimpleNamespace(settings=checking.Checking(service.jobs, "settings"), kept={}, started=[], lines=[], service=service)
    w.executor = Executor(home, "sandbox").ok()
    until(lambda: "executor" in service.jobs.executors)

    def asks(**what):
        said = []

        def ask():
            try:
                said.append(w.settings.ask(what, lambda: dict(w.kept), w.kept.update))
            except Error as e:
                said.append(e)
        threading.Thread(target=ask, daemon=True).start()
        return said

    def handed(lines):
        """Once the worker was sent that many lines."""
        def looked():
            event = w.executor.said(0.05)
            if event and "start" in event:
                w.started.append(event["start"])
            if event and "say" in event:
                w.lines.append(json.loads(event["say"]["line"]))
            return len(w.lines) >= lines
        until(looked)
        return w.lines

    def says(*lines, job=-1):
        w.executor.tell(w.started[job], out=base64.b64encode("".join(json.dumps(line) + "\n" for line in lines).encode()).decode())
    w.asks, w.handed, w.says = asks, handed, says
    yield w
    w.executor.close()


def test_requests_at_once_go_to_one_worker_and_each_has_its_own_answer_in_whatever_order(world):
    a, b = world.asks(read="project:a"), None
    world.handed(1)
    b = world.asks(read="project:b")
    first, second = world.handed(2)
    assert (first["read"], second["read"], len(world.started)) == ("project:a", "project:b", 1) and first["id"] != second["id"]
    world.says({"ready": True}, {"id": second["id"], "ok": "of b"}, {"id": ["odd"], "ok": 1}, {"id": first["id"], "ok": "of a"})
    until(lambda: a and b)
    assert (a, b) == (["of a"], ["of b"])


def test_a_worker_that_ends_fails_all_who_wait_and_the_next_has_another(world):
    a = world.asks(read="project:a")
    world.handed(1)
    b = world.asks(save="project:b", value={})
    world.handed(2)
    world.executor.tell(world.started[0], exit=1, err=base64.b64encode(b"it fell over\n").decode(), last=True)
    until(lambda: a and b)
    assert [(e.kind, e.message) for e in (*a, *b)] == [("failed", "it fell over")] * 2
    c = world.asks(read="roles")
    line = world.handed(3)[-1]
    world.says({"id": line["id"], "ok": {}})
    until(lambda: c)
    assert c == [{}] and len(world.started) == 2


def test_a_worker_that_does_not_answer_is_ended_and_its_late_answer_is_nobodys(world, monkeypatch):
    monkeypatch.setattr(checking, "CONNECT", 0.1)
    monkeypatch.setattr(checking, "ANSWER", 0.2)
    a = world.asks(save="roles", value={})
    world.handed(1)
    until(lambda: a)
    assert a[0].kind == "timeout" and world.kept == {}
    monkeypatch.setattr(checking, "ANSWER", 30)
    b = world.asks(read="roles")
    line = world.handed(2)[-1]
    assert len(world.started) == 2 and not b
    world.says({"id": line["id"], "ok": "its own"})
    until(lambda: b)
    assert b == ["its own"]


def test_USR_19_what_there_is_goes_with_a_request_and_what_it_says_is_kept(world):
    world.kept["roles"] = {"a": 1}
    a = world.asks(save="system", value={"groups": []})
    line = world.handed(1)[0]
    assert (line["of"], line["held"], line["save"], line["value"]) == ("settings", {"roles": {"a": 1}}, "system", {"groups": []})
    world.says({"id": line["id"], "ok": True, "keep": {"system": {"groups": []}}})
    until(lambda: a)
    assert a == [True] and world.kept == {"roles": {"a": 1}, "system": {"groups": []}}
    b = world.asks(save="system", value=5)
    world.says({"id": world.handed(2)[1]["id"], "error": {"kind": "bad_request", "message": "no"}})
    until(lambda: b)
    assert (b[0].kind, b[0].message) == ("bad_request", "no") and world.kept["system"] == {"groups": []}


def test_USR_19_of_two_saves_at_once_the_later_is_checked_against_what_the_first_left(world):
    """Regression: a role saved alone while another was: the roles would have been those of before it."""
    a, b = world.asks(save="role:a", value={}), None
    world.handed(1)
    b = world.asks(save="role:b", value={})
    first, second = world.handed(2)
    world.says({"id": first["id"], "ok": True, "keep": {"roles": {"a": {}}}})
    until(lambda: a)
    world.says({"id": second["id"], "ok": True, "keep": {"roles": {"b": {}}}})
    again = world.handed(3)[2]
    assert again["save"] == "role:b" and again["held"] == {"roles": {"a": {}}} and not b
    world.says({"id": again["id"], "ok": True, "keep": {"roles": {"a": {}, "b": {}}}})
    until(lambda: b)
    assert world.kept == {"roles": {"a": {}, "b": {}}}


def test_an_answer_of_no_form_is_an_error(world):
    a = world.asks(read="roles")
    line = world.handed(1)[0]
    world.says({"id": line["id"]})
    until(lambda: a)
    assert a[0].kind == "failed" and a[0].message


def test_JOB_06_without_an_executor_all_who_ask_hear_so_at_once_not_one_after_the_other(world):
    world.executor.close()
    until(lambda: "executor" not in world.service.jobs.executors)
    asked = [world.asks(**({"read": f"project:{n}"} if n % 2 else {"remove": f"project:{n}"})) for n in range(8)]
    until(lambda: all(asked))
    assert {(e.kind, "claude-sandbox-" in e.message) for [e] in asked} == {("failed", True)}
    assert world.settings.waiting == {}
