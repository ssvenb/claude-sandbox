"""src/interfaces/driver/host/watch_job.py: what the services keep, followed for one of them by the stack's executor (USR-04, USR-05, USR-09), against servers of the test's."""
import json
import queue
import subprocess
import threading
import types

import pytest

from interfaces.driver.host import views
from support.poll import until


@pytest.fixture
def world(services_home, stand_in):
    """The three services that keep something, stood in for: `.versions` {name: its version}, `.change(name, version)`; `.worker()` the job, `.say(…)` a line to it, `.said()` its next."""
    w = types.SimpleNamespace(versions={"project:p": 1, "system": 1, "auth:g": [1, 2], "login:a": "x"}, listening=[], followed=[])

    def follow(names, who):
        mine = queue.Queue()
        w.listening.append((set(names), mine))
        w.followed.append((sorted(names), who))
        yield {"ok": {name: w.versions.get(name) for name in names}}
        while (event := mine.get()) is not None:
            yield {"event": event}

    def answer(request):
        op, args = request["op"], request["args"]
        if op in ("changes", "login_changes"):
            return follow(args["names"], op)
        return {"ok": {"entry": {"type": "gcp-service-account"}, "files": {}, "version": 3, "google": w.google}} if op == "authentication" else {"ok": None}
    w.google = {"provider": "p", "token": "signed"}
    w.services = {name: stand_in(name, answer) for name in ("sandbox", "credentials", "agent")}

    def change(name, version):
        w.versions[name] = version
        for names, mine in w.listening:
            if name in names:
                mine.put({"changed": name, "version": version})
    w.change, w.lines = change, queue.Queue()

    def worker():
        w.proc = subprocess.Popen([*views.JOB, "watch"], env={**services_home.env}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=lambda: [w.lines.put(json.loads(line)) for line in w.proc.stdout], daemon=True).start()
        assert w.said() == {"ready": True}
    w.said = lambda within=15: w.lines.get(timeout=within)

    def say(**what):
        w.proc.stdin.write(json.dumps(what) + "\n")
        w.proc.stdin.flush()
    w.worker, w.say = worker, say
    worker()
    yield w
    w.proc.kill()
    w.proc.wait()
    for _, mine in w.listening:
        mine.put(None)


def test_USR_05_each_change_is_told_whichever_service_keeps_it(world):
    world.say(watch=["project:p", "auth:g", "login:a"], seen={"project:p": 1, "auth:g": [1, 2], "login:a": "x"}, **{"as": {"login:a": _token(world)}})
    until(lambda: len(world.followed) == 3)
    assert sorted(world.followed) == [(["auth:g"], "changes"), (["login:a"], "login_changes"), (["project:p"], "changes")]
    for name, version in (("project:p", 2), ("auth:g", [1, 3]), ("login:a", None)):
        world.change(name, version)
        assert world.said() == {"changed": name, "version": version}
    assert world.services["agent"].callers[-1] == "agent:a"


def _token(world) -> str:
    from acceptance.services import token
    return token(world.services["agent"].home, "agent:a")


def test_USR_09_what_changed_since_it_was_seen_is_told_at_once_and_with_one_more_nothing_twice(world):
    world.say(watch=["project:p", "system"], seen={"project:p": 0})
    assert sorted((world.said()["changed"], world.said()["changed"])) == ["project:p", "system"]
    world.say(watch=["project:q"], seen={"project:q": None})
    until(lambda: (["project:p", "project:q", "system"], "changes") in world.followed)
    world.change("system", 5)
    assert world.said() == {"changed": "system", "version": 5} and world.lines.empty()


def test_USR_09_what_changed_while_its_service_was_away_is_told_once_it_is_back(world):
    world.say(watch=["project:p"], seen={"project:p": 1})
    until(lambda: world.followed)
    world.versions["project:p"] = 7
    world.services["sandbox"].hang_up()
    assert world.said() == {"changed": "project:p", "version": 7}


def test_POLL_48_and_an_entry_is_given_as_it_is_or_why_not(world):
    world.say(look="project:p")
    world.say(look="project:none")
    assert [world.said(), world.said()] == [{"look": "project:p", "version": 1}, {"look": "project:none", "version": None}]
    world.say(get="g")
    assert world.said() == {"get": "g", "entry": {"type": "gcp-service-account"}, "files": {}, "version": 3, "google": {"provider": "p", "token": "signed"}}
    world.say(get="g", token=True)
    assert world.said() == {"get": "g", "token": "c2lnbmVk", "version": 3}
    world.google = {"why": "the sandbox is not registered with Google"}
    world.say(get="g")
    said = world.said()
    assert said["get"] == "g" and "has no Google credential" in said["error"]
