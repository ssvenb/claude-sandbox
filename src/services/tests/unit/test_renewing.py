"""What of a run's plan is put anew as the user's files are renewed (USR-13): src/services/sandbox/host/renewing.py and planned.py's renew, the sandbox
service in this process, the user's executor played by the test."""
import base64
import json
import time

import pytest

from acceptance.services import Executor
from interfaces.service.host.sandbox import RunSandbox
from services.interface.wire import Error
from services.sandbox.host import daemon as sandbox_daemon, planned, renewing
from support.poll import until

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"
CREDENTIAL, TOKEN = "settings/auth-files/g/credential", f"{planned.FURTHER}/g/subject-token"
PATH = "/home/u/subject-token"


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def files(token: str, credential: str = "c") -> dict:
    return {CREDENTIAL: json.dumps({"file": f"{planned.HERE}/{TOKEN}", "c": credential}), TOKEN: token}


@pytest.fixture
def world(home, env, serve, monkeypatch):
    monkeypatch.setattr(renewing, "AGAIN", 0.1)

    class World:
        def __init__(self):
            self.driver, self.token, self.credential, self.error = RunSandbox(None, env), "first", "c", None
            self.start()

        def start(self):
            self.svc = serve(sandbox_daemon.Sandbox())

        def executor(self, version="v1"):
            ex = Executor(home, "sandbox", versions={PATH: version}).ok()
            ex.files.gives = lambda name: {"get": name, "error": self.error} if self.error else \
                {"get": name, "plan_files": {p: b64(t) for p, t in files(self.token, self.credential).items()}}
            return ex

        def open(self, run=RUN, version="v1"):
            plan = {"files": [*({"path": p, "data": b64(t)} for p, t in files("first").items()), {"path": "host/other", "data": b64("other")}], "paths": {},
                    "follow": [{"entry": "g", "path": PATH, "version": version}], "user": {"settings_dir": "/s", "host_files": {"V": "/v"}}}
            said = self.driver.open_run(run, {**env, "RUN_ID": run[:6]}, plugins=[], agent="a", plan=plan)
            self.at = self.svc.run_dir(run) / "plan"
            assert said["plan"] == str(self.at)
            return lambda: (self.at / TOKEN).read_text()
    return World()


def test_a_changed_file_is_put_anew_and_no_other(world):
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    assert held() == "first" and json.loads((world.at / CREDENTIAL).read_text())["file"] == f"{world.at}/{TOKEN}"
    (world.at / "host/other").write_text("a hook wrote here")
    world.token = "second"
    ex.files.changed(PATH)
    assert until(lambda: held() == "second", 5)
    assert (world.at / "host/other").read_text() == "a hook wrote here" and (world.at / TOKEN).stat().st_mode & 0o777 == 0o600
    assert ex.files.asked[-1] == {"get": "g", "settings_dir": "/s", "host_files": {"V": "/v"}, "plan": True}
    assert sorted(p.name for p in (world.at / TOKEN).parent.iterdir()) == ["subject-token"]


def test_USR_09_one_renewed_before_it_was_watched_or_while_the_service_was_away_counts_too(world):
    ex, world.token = world.executor(version="v2"), "second"
    held = world.open(version="v1")
    assert until(lambda: held() == "second", 5)
    world.token = "of another run's plan, made before the last change was told"
    late = world.open(OTHER, version="v1")  # its file is watched already, so nobody is told of it again
    assert until(lambda: late().startswith("of another"), 5)
    ex.close()
    world.svc.stop()
    world.token = "third"
    world.start()
    world.executor(version="v3")
    held = lambda: (world.svc.run_dir(RUN) / "plan" / TOKEN).read_text()  # noqa: E731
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


def test_another_credential_than_at_the_start_leaves_the_plan_as_it_is(world, caplog):
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    world.token, world.credential = "second", "another"
    ex.files.changed(PATH)
    assert until(lambda: "is another now than at the run's start" in caplog.text, 5) and held() == "first"


def test_a_file_that_cannot_be_read_is_warned_of_once_and_the_plan_stays(world, caplog):
    ex, held = world.executor(), world.open()
    ex.files.watching(PATH)
    world.error = "it cannot be read"
    ex.files.changed(PATH)
    ex.files.changed(PATH)
    assert until(lambda: "could not be put there: it cannot be read" in caplog.text, 5)
    time.sleep(0.4)
    assert caplog.text.count("could not be put there") == 1 and held() == "first"


def test_a_closed_runs_plan_is_put_nowhere(world):
    ex = world.executor()
    world.open()
    ex.files.watching(PATH)
    world.driver.close_run(RUN)
    assert until(lambda: not world.at.exists(), 5)
    ex.files.changed(PATH)
    time.sleep(0.3)
    assert not world.at.exists() and RUN not in world.svc.renewing.due


def test_renew_says_what_it_could_not_put_and_takes_no_path_out_of_the_plan(tmp_path):
    planned.lay(tmp_path, {"files": [{"path": p, "data": b64(t)} for p, t in files("first").items()]})
    with pytest.raises(Error, match="is no path in it"):
        planned.renew(tmp_path, {"../x": b64("x")})
    assert planned.renew(tmp_path, {p: b64(t) for p, t in files("second").items()}) and (tmp_path / "plan" / TOKEN).read_text() == "second"
    planned.drop(tmp_path)
    with pytest.raises(Error, match="could not be put anew"):
        planned.renew(tmp_path, {TOKEN: b64("x")})


def test_the_plans_directory_is_named_in_json_whatever_it_is_called(tmp_path):
    odd = tmp_path / 'a "b" \\c'
    odd.mkdir()
    planned.lay(odd, {"files": [{"path": p, "data": b64(t)} for p, t in files("first").items()]})
    assert json.loads((odd / "plan" / CREDENTIAL).read_text())["file"] == f"{odd}/plan/{TOKEN}"
