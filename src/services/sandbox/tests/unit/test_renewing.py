"""What of a run's plan is put anew as another token is signed (USR-13): src/services/sandbox/host/renewing.py, the sandbox
service in this process, the stack's executor played by the test."""
import base64
import json
import time

import pytest

from acceptance.services import Executor
from interfaces.service.host.sandbox import RunSandbox
from services.sandbox.host import daemon as sandbox_daemon, planned, renewing
from support.poll import until

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"
CREDENTIAL, TOKEN = "settings/auth-files/g/credential", f"{planned.FURTHER}/g/token"
PATH = "auth:g"


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def key_of(at, path: str) -> str:
    """Which value of the executor's secret is that file of the plan (planned.py)."""
    return next(f["key"] for f in json.loads((at / "plan").read_text())["files"] if f["path"] == path)


@pytest.fixture
def world(home, env, serve, monkeypatch):
    monkeypatch.setattr(renewing, "AGAIN", 0.1)

    class World:
        def __init__(self):
            self.driver, self.token, self.error = RunSandbox(None, env), "first", None
            self.start()

        def start(self):
            self.svc = serve(sandbox_daemon.Sandbox())

        def executor(self, version="v1"):
            ex = Executor(home, "sandbox", versions={PATH: version}).ok()
            ex.files.gives = lambda name: {"get": name, "error": self.error} if self.error else \
                {"get": name, "token": b64(self.token), "version": "any"}
            return ex

        def open(self, run=RUN, version="v1"):
            plan = {"files": [{"path": p, "data": b64(t)} for p, t in ((CREDENTIAL, "c"), (TOKEN, "first"))], "paths": {},
                    "follow": [{"entry": "g", "path": TOKEN, "version": version}], "user": {"entries": ["g"]}}
            session = self.driver.hand_plan(plan)
            self.driver.open_run(run, {**env, "RUN_ID": run[:6]}, plugins=[], agent="a", session=session)
            at = self.at = self.svc.dir / "secrets" / f"{session}-executor"
            return lambda: (at / key_of(at, TOKEN)).read_text()
    return World()


def test_another_token_is_put_anew_and_no_other_file(world):
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    assert held() == "first"
    world.token = "second"
    ex.files.changed(PATH)
    assert until(lambda: held() == "second", 5)
    assert (world.at / key_of(world.at, CREDENTIAL)).read_text() == "c" and (world.at / key_of(world.at, TOKEN)).stat().st_mode & 0o777 == 0o600
    assert ex.files.asked[-1] == {"get": "g", "token": True}


def test_USR_09_one_renewed_before_it_was_watched_or_while_the_service_was_away_counts_too(world):
    ex, world.token = world.executor(version="v2"), "second"
    held = world.open(version="v1")
    assert until(lambda: held() == "second", 5)
    world.token = "of another run's plan, made before the last change was told"
    late = world.open(OTHER, version="v1")  # its entry is watched already, so nobody is told of it again
    assert until(lambda: late().startswith("of another"), 5)
    ex.close()
    world.svc.stop()
    world.token = "third"
    world.start()
    world.executor(version="v3")
    assert until(lambda: held() == "third", 5)


def test_without_an_executor_it_is_tried_until_there_is_one(world, monkeypatch):
    from services.interface.server import jobs
    monkeypatch.setattr(jobs, "CONNECT", 0.2)
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    ex.files.gives, world.token = None, "second"  # it does not answer
    ex.files.changed(PATH)
    time.sleep(0.3)
    ex.close()
    assert until(lambda: "executor" not in world.svc.jobs.executors, 5)
    world.executor(version=ex.files.version(PATH))
    assert until(lambda: held() == "second", 30)


def test_a_token_that_cannot_be_had_is_warned_of_once_and_the_plan_stays(world, caplog):
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    world.error = "nothing is signed for it"
    ex.files.changed(PATH)
    ex.files.changed(PATH)
    assert until(lambda: "could not be put in its plan: nothing is signed for it" in caplog.text, 5)
    time.sleep(0.4)
    assert caplog.text.count("could not be put in its plan") == 1 and held() == "first"


def test_a_closed_runs_plan_is_put_nowhere(world):
    ex = world.executor()
    world.open()
    ex.files.watching(PATH)
    world.driver.close_run(RUN)
    assert until(lambda: not world.at.exists(), 5)
    ex.files.changed(PATH)
    time.sleep(0.3)
    assert not world.at.exists() and RUN not in world.svc.renewing.due


def test_USR_13_an_entry_that_is_signed_for_no_more_keeps_no_other_from_being_renewed(world, env):
    """Regression (review of #568): the first that failed ended the round."""
    ex, second = world.executor(), f"{planned.FURTHER}/h/token"
    ex.files.gives = lambda name: {"get": name, "error": "it has a credential file of its own by now"} if name == "g" else {"get": name, "token": b64("second of h"), "version": "any"}
    session = world.driver.hand_plan({"files": [{"path": p, "data": b64("first")} for p in (TOKEN, second)], "paths": {}, "user": {"entries": ["g", "h"]},
                                      "follow": [{"entry": "g", "path": TOKEN, "version": "v1"}, {"entry": "h", "path": second, "version": "v1"}]})
    world.driver.open_run(RUN, {**env, "RUN_ID": RUN[:6]}, plugins=[], agent="a", session=session)
    at = world.svc.dir / "secrets" / f"{session}-executor"
    ex.files.watching("auth:h")
    ex.files.changed("auth:h")
    assert until(lambda: (at / key_of(at, second)).read_text() == "second of h", 5)
    assert (at / key_of(at, TOKEN)).read_text() == "first"
