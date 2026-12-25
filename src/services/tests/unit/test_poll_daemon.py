"""src/services/poll/host/daemon.py and its client (interfaces/service/host/poll.py): the polling service, its jobs run
by an executor of the test's own (acceptance/polling.py's Stand) with a job command standing for the driver interface's
(the service knows no plugin): its API, its scheduling and its views (POLL-02..POLL-20, POLL-22, POLL-25, POLL-26,
POLL-39..POLL-47)."""
import json
import os
import re
import threading
import time
import types

import pytest
from acceptance.polling import Stand
from acceptance.services import StandIn, Wire, address_of, token

from interfaces.service.host import poll as poll_client
from services.interface.server import jobs
from services.poll.host import daemon
from support.poll import World, endless, jq_of, pushed, until


@pytest.fixture
def world(short_tmp, monkeypatch):
    return World.made(short_tmp, monkeypatch)


@pytest.fixture
def service(world, home, env, serve, monkeypatch):
    """`service()`: the service in this process (the daemon its unit runs), serving world's projects, and an executor
    that runs its jobs with the world's job command (`service(executor=False)`: none); .client() a client of it."""
    monkeypatch.setattr(daemon, "TICK", 0.1)
    stands = []

    def start(executor=True):
        d = serve(daemon.Poll())
        d.client = lambda **hello: poll_client.Client({**world.data["paths"], **hello}, env)
        d.executor = lambda: stands.append(Stand(home, world.job, dict(os.environ))) or stands[-1]
        if executor:
            d.executor()
        return d
    yield start
    for stand in stands:
        stand.close()


@pytest.fixture
def quick(monkeypatch):
    """A want may ask for a call every 0.3 s here (POLL-08: 2 s)."""
    monkeypatch.setattr(daemon, "SECONDS", (0.3, 3600))


def timeout_of(world, seconds, project="p"):
    """The sources of the project have `seconds` a call (the world's: 2)."""
    for source in world.data["catalog"][project]["ok"]["sources"]:
        source["timeout"] = seconds
    world.save()


@pytest.mark.parametrize("fails", ["write", "replace"])
def test_the_world_a_job_reads_is_never_half_written(world, monkeypatch, fails):
    """Regression (#284): World.save() rewrote the world file in place, so a job that read it
    meanwhile read part of it (a view of MBs takes a while to write), could not parse it and ended
    without an answer. Cut short at any point, the file holds a whole world, and nothing of the
    attempt is left beside it."""
    world.project()
    before, files = json.loads(world.file.read_text()), sorted(p.name for p in world.tmp.iterdir())
    world.data["source"]["p/lister/pulls"] = {"ok": {"lists": []}}

    def cut_short(path, text, *a, **kw):  # where a job reading meanwhile finds it
        with open(path, "w") as f:
            f.write(text[:len(text) // 2])
        raise OSError("cut short")

    def not_replaced(self, target):
        raise OSError("cut short")
    with monkeypatch.context() as m, pytest.raises(OSError, match="cut short"):
        if fails == "write":
            m.setattr(type(world.file), "write_text", cut_short)
        else:
            m.setattr(type(world.file), "replace", not_replaced)
        world.save()
    assert json.loads(world.file.read_text()) == before
    assert sorted(p.name for p in world.tmp.iterdir()) == files


# --- hello ----------------------------------------------------------------------------------------

def test_a_client_of_another_settings_directory_is_refused_naming_both(service, world):
    """POLL-22: the settings directory alone is held to; a client's projects directory is not."""
    d = service()
    with pytest.raises(poll_client.Refused, match=f"settings directory is /elsewhere, the polling service's {world.tmp}/settings"):
        d.client(settings_dir="/elsewhere").get("p")
    world.project()
    assert isinstance(d.client(projects_dir="/elsewhere").get("p"), dict)


def test_a_connection_says_hello_first(service, world, home):
    """SVC-15: a first request that is not hello is refused, and nothing is polled."""
    service()
    world.project()
    with Wire(address_of(home, "poll"), token(home, "driver")) as w:
        assert w.call("get", {"project": "p"})["error"]["kind"] == "bad_request"
    assert world.calls("catalog") == []


def test_a_client_of_another_settings_directory_is_refused_and_its_connection_ended(service, world, home):
    """POLL-22: the refusal (kind refused, naming both directories), then the connection's end."""
    d = service()
    until(lambda: d.settings_dir)
    with Wire(address_of(home, "poll"), token(home, "driver")) as w:
        said = w.call("hello", {"settings_dir": "/elsewhere"})["error"]
        assert said["kind"] == "refused" and "/elsewhere" in said["message"] and str(world.tmp / "settings") in said["message"]
        assert w.recv() is None


def test_POLL_46_a_request_waits_for_the_services_directories_and_is_held_to_them_then(service, world, home):
    """POLL-22 too: a hello that came before they were known is held to them with the first request that needs them."""
    d = service(executor=False)
    world.project()
    said = []
    asking = threading.Thread(target=lambda: said.append(d.client().get("p")))
    with Wire(address_of(home, "poll"), token(home, "driver")) as w:
        assert "ok" in w.call("hello", {"settings_dir": "/elsewhere"})
        w.send(w.request("get", {"project": "p"}))
        asking.start()
        asking.join(0.3)
        assert asking.is_alive()  # neither is answered yet
        d.executor()
        assert w.recv()["error"]["kind"] == "refused" and w.recv() is None
    asking.join(10)
    assert said[0]["described"] is False


def test_POLL_47_without_an_executor_a_request_fails_naming_its_unit_until_one_connects(service, world, monkeypatch):
    monkeypatch.setattr(jobs, "CONNECT", 0.3)
    d = service(executor=False)
    world.project()
    with pytest.raises(poll_client.Failed, match="does not know its projects and settings directories: .*claude-sandbox-jobs.service"):
        d.client().get("p")
    monkeypatch.setattr(jobs, "CONNECT", 10.0)
    d.executor()
    until(lambda: d.settings_dir)  # asked for as one connects, with no request of a client's
    assert d.client().get("p")["described"] is False


def test_hello_takes_the_clients_directories_and_its_ops_are_the_drivers_alone(service):
    """POLL-01, SVC-15: hello takes settings_dir and projects_dir, neither required; get, subscribe
    (a stream), want, refresh, action, status and suggest are the driver's alone."""
    d = service()
    hello = d.hello()["ops"]
    assert hello["hello"]["args"] == {name: {"type": "string", "required": False}
                                      for name in ("settings_dir", "projects_dir")}
    for op in ("get", "subscribe", "want", "refresh", "action", "status", "suggest"):
        assert hello[op]["callers"] == ["driver"] and hello[op]["stream"] is (op == "subscribe"), (op, hello[op])


# --- views ----------------------------------------------------------------------------------------

def test_a_project_is_not_described_until_a_source_answers_and_get_never_waits(service, world):
    """POLL-03, POLL-14, POLL-15: the first ask starts its polling; the view as it is is answered at once."""
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=1)
    view = d.client().get("p")
    assert world.calls(what="end") == []
    assert view["described"] is False and view["notes"] == [daemon.NOT_DESCRIBED]
    view = until(lambda: (v := d.client().get("p"))["described"] and v)
    assert view["notes"] == [] and view["plugins"] == ["lister"] and view["agent"] == "claude"
    assert view["repo"] == "https://x/r" and view["checkout"] == "/m/*-{run_id}"


def test_the_view_is_composed_in_the_catalogs_order_with_its_filters_and_pushed_to_subscribers(service, world):
    """POLL-13, POLL-16: each plugin's part in the catalog's order, a later plugin's map applied to
    the earlier's items alone (compose.py); every change pushed."""
    d = service()
    catalog = world.project(sources=(("a", "s", 3600), ("b", "t", 3600)))
    catalog["plugins"][1].update(declarations={"commands": {"b": {"c": ["x"]}}}, filters=[["map", ". + {mapped: true}"]])
    world.data["catalog"]["p"] = {"ok": catalog}
    world.answer("p", "b", "t", {"lists": [{"title": "B", "items": [{"title": "t", "url": "u"}]}]})
    held = d.client().hold()
    first = held.subscribe("p")
    assert first["described"] is False
    pushes = iter(held)
    view = until(lambda: (m := next(pushes))["view"]["described"] and len(m["view"]["lists"]) == 2 and m["view"])
    assert view["lists"] == [{"title": "s", "items": [{"title": "a/s", "url": "u", "mapped": True}]},
                             {"title": "B", "items": [{"title": "t", "url": "u"}]}]
    assert view["commands"] == {"b": {"c": ["x"]}}
    held.close()


def test_a_failed_call_keeps_the_last_result_and_says_why(service, world):
    """POLL-12."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    assert c.get("p")["lists"][0]["title"] == "pulls"
    world.answer("p", "lister", "pulls", error="rate limited")
    c.refresh("p")
    view = c.get("p")
    assert view["lists"][0]["title"] == "pulls" and view["described"] is True
    assert view["notes"] == ["Plugin 'lister': source 'pulls': rate limited"]
    world.answer("p", "lister", "pulls", {"lists": []})
    c.refresh("p")
    assert c.get("p")["notes"] == [] and c.get("p")["lists"] == []


def test_the_view_says_how_each_sources_last_call_went(service, world):
    """POLL-39: failed, with why, beside its kept result; succeeded again once it answers."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    assert c.get("p")["sources"] == [{"plugin": "lister", "source": "pulls", "last_call": "succeeded"}]
    world.answer("p", "lister", "pulls", error="rate limited")
    c.refresh("p")
    assert c.get("p")["sources"] == [{"plugin": "lister", "source": "pulls", "last_call": "failed", "error": "rate limited"}]
    world.answer("p", "lister", "pulls", {"lists": []})
    c.refresh("p")
    assert c.get("p")["sources"] == [{"plugin": "lister", "source": "pulls", "last_call": "succeeded"}]


def test_a_source_not_called_yet_is_said_so():
    """POLL-39: the composer's inputs of an older shape (plugin, result, note) are taken too."""
    catalog = {"agent": "", "repo": "", "notes": [], "checkout": "", "plugins": [{"name": "a"}]}
    view = daemon.Poll.compose_from(catalog, [("a", None, None, "s", None, False)], None)
    assert view["sources"] == [{"plugin": "a", "source": "s", "last_call": "not yet"}]
    view = daemon.Poll.compose_from(catalog, [("a", {}, "Plugin 'a': source 's': x")], None)
    assert view["sources"] == [{"plugin": "a", "source": "", "last_call": "failed", "error": "Plugin 'a': source 's': x"}]


def test_a_failing_sources_poll_is_warned_once_a_reason_and_its_recovery_said(service, world, capsys):
    """LOG-34..LOG-37: a source's poll, a repeated operation: its failure a warning naming the project,
    the plugin's source and why; the same failure again at debug alone; its recovery one info line."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    capsys.readouterr()
    world.answer("p", "lister", "pulls", error="rate limited")
    c.refresh("p")
    c.refresh("p")
    world.answer("p", "lister", "pulls", {"lists": []})
    c.refresh("p")
    err = [line.split(" ", 1)[1] for line in capsys.readouterr().err.splitlines() if "lister's source pulls" in line]
    assert err[0] == ("WARNING polling service: project p: plugin lister's source pulls failed: rate limited; "
                      "its last result stands; it is polled again at its interval") and len(err) == 2, err
    assert re.fullmatch(r"INFO polling service: project p: plugin lister's source pulls succeeded after failing for \d+ s", err[1])


def test_a_job_worker_that_ends_failing_is_logged_with_its_status_and_last_lines(service, world, capsys):
    """LOG-25: one info line naming the source's job worker, its exit status and its standard error's
    last lines."""
    d = service()
    world.project()
    world.data["source"]["p/lister/pulls"] = {"crash": "gh: not logged in"}
    world.save()
    capsys.readouterr()
    d.client().refresh("p")
    err = capsys.readouterr().err
    assert re.search(r" INFO polling service: project p: plugin lister's source pulls: its job worker failed \(exit 4\):\n"
                     r"\S+ INFO polling service: gh: not logged in", err), err


def test_a_call_past_its_timeout_is_killed_and_said(service, world):
    """POLL-11, POLL-12: the source's job worker killed at its source's timeout."""
    d = service()
    world.project()
    timeout_of(world, 0.5)
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=30)
    began = time.monotonic()
    d.client().refresh("p")
    assert time.monotonic() - began < 15
    assert d.client().get("p")["notes"][0] == "Plugin 'lister': source 'pulls': it did not answer within 0.5 s, and was killed"
    assert world.calls("source", "end") == []


def test_a_catalog_that_fails_is_said_and_tried_again_once_its_file_changes(service, world):
    d = service()
    world.project()
    world.data["catalog"]["p"] = {"error": "Project config is not JSON"}
    world.save()
    c = d.client()
    with pytest.raises(ValueError, match="Project 'p': Project config is not JSON"):
        c.refresh("p")
    assert c.get("p")["notes"] == ["Project 'p': Project config is not JSON"]
    time.sleep(0.05)
    world.project()  # its file written anew, its catalog fine again
    until(lambda: c.get("p")["described"])


# --- scheduling -----------------------------------------------------------------------------------

def test_one_call_of_a_source_at_a_time_and_refresh_answers_once_its_call_ended(service, world):
    """POLL-09, POLL-17: refreshes asked while a call runs each wait for a call that started after
    they asked, one serving all, and no two calls of the source overlap."""
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": []}, sleep=0.5)
    c = d.client()
    c.get("p")
    until(lambda: world.calls())  # the first call runs: it started before they asked
    threads = [threading.Thread(target=d.client().refresh, args=("p",)) for _ in range(3)]
    began = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert time.monotonic() - began >= 0.5
    calls = [line for line in world.log.read_text().splitlines() if line.startswith("source ")]
    assert calls == ["source p lister pulls start", "source p lister pulls end"] * (len(calls) // 2)
    assert len(calls) // 2 == 2


def test_a_want_runs_a_source_more_often_while_its_connection_is_open(service, world, monkeypatch):
    """POLL-06..POLL-08: the shortest of the source's interval and the open wants'; below 2 s is 2 s."""
    assert daemon.clamp(0.1) == 2 and daemon.clamp(10 ** 6) == 3600 and daemon.clamp(5) == 5
    with pytest.raises(ValueError):
        daemon.clamp("5")
    monkeypatch.setattr(daemon, "SECONDS", (0.5, 3600))
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    held = d.client().hold()
    assert held.want("p", seconds=0.1) == {}
    began = time.monotonic()
    until(lambda: len(world.calls()) >= 4)
    assert time.monotonic() - began >= 0.9  # 0.5 s apart, not 0.1 s (the first may be due at once)
    held.close()
    until(lambda: not d.projects["p"].wants)
    [source] = d.projects["p"].sources.values()
    assert source.interval(d.projects["p"].wants) == 3600  # the want went with its connection


def test_a_want_of_a_source_alone_and_one_of_no_interval(service, world, quick):
    d = service()
    world.project(sources=(("lister", "pulls", 3600), ("lister", "issues", 3600)))
    c = d.client()
    c.refresh("p")
    held = d.client().hold()
    held.want("p", plugin="lister", source="issues", seconds=0.3)
    held.want("p")  # the sources' own intervals: changes nothing
    until(lambda: len([x for x in world.calls() if "issues" in x]) >= 3)
    assert len([x for x in world.calls() if "pulls" in x]) == 1
    with pytest.raises(ValueError, match="No source 'nope' of plugin 'lister' in project 'p'"):
        held.want("p", plugin="lister", source="nope")
    with pytest.raises(ValueError, match="Plugin 'other' is not enabled for project 'p'"):
        held.want("p", plugin="other")
    held.close()


def test_the_catalog_is_run_again_before_the_next_call_once_the_projects_file_changed(service, world):
    """POLL-05: a source added to the project is called; one gone is out of the view."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    assert len(world.calls("catalog")) == 1
    world.project(sources=(("other", "branches", 3600),))  # its file rewritten, its catalog another
    until(lambda: d.stale(d.projects["p"]) or len(world.calls("catalog")) > 1)  # the user's executor has told it so (USR-05)
    c.refresh("p")
    assert len(world.calls("catalog")) == 2
    assert [s["title"] for s in c.get("p")["lists"]] == ["branches"] and c.get("p")["plugins"] == ["other"]


def test_a_project_whose_file_is_gone_is_no_longer_polled(service, world):
    """POLL-03: its subscribers are told; it is no project to ask about any more."""
    d = service()
    world.project()
    held = d.client().hold()
    held.subscribe("p")
    (world.projects / "p.json").unlink()
    assert until(lambda: next(m for m in held if "gone" in m)) == {"project": "p", "gone": True}
    with pytest.raises(ValueError, match=f"no project 'p' in {world.projects}"):
        d.client().get("p")
    held.close()


@pytest.mark.parametrize("name", ["../p", ".hidden", "", "a/b"])
def test_only_a_project_of_its_projects_directory_is_taken(service, world, name):
    """POLL-25."""
    d = service()
    (world.tmp / "p.json").write_text("{}")
    with pytest.raises(ValueError):
        d.client().get(name)


def test_an_argument_of_another_type_is_a_bad_request(service, world, home):
    """SVC-19, POLL-25, whatever client sent it: nothing is polled or run."""
    service()
    world.project()
    with Wire(address_of(home, "poll"), token(home, "driver")) as w:
        w.call("hello")
        for op, args, why in (("get", {"project": 7}, "get's arg 'project' is string, not integer"),
                              ("action", {"project": "p", "plugin": "lister", "name": "close", "arg": ["-rf"]},
                               "action's arg 'arg' is string, not array")):
            assert w.call(op, args) == {"error": {"kind": "bad_request", "message": why}}
    assert world.calls("catalog") == [] and world.calls("action") == []


# --- actions --------------------------------------------------------------------------------------

def test_an_action_is_run_answered_and_its_plugins_sources_refreshed(service, world):
    """POLL-18, POLL-19, POLL-25: the argument goes to the job as it is."""
    d = service()
    world.project(sources=(("lister", "pulls", 3600), ("other", "s", 3600)))
    world.data["catalog"]["p"]["ok"]["plugins"][1]["actions"] = ["sweep"]
    world.data["action"] = {"p/lister/close": {"ok": {"closed": 7}}, "p/other/sweep": {"error": "it did not"}}
    world.save()
    c = d.client()
    c.refresh("p")
    assert c.action("p", "lister", "close", "--7 $(x)") == {"done": True, "message": "", "result": {"closed": 7}}
    assert "arg --7 $(x)" in world.log.read_text()
    until(lambda: len([x for x in world.calls() if "lister" in x]) == 2)
    assert c.action("p", "other", "sweep", "") == {"done": False, "message": "it did not", "result": None}
    with pytest.raises(ValueError, match="Plugin 'lister' registered no action 'merge'."):
        c.action("p", "lister", "merge", "7")
    with pytest.raises(ValueError, match="Plugin 'nope' is not enabled for project 'p'."):
        c.action("p", "nope", "close", "7")


# --- the service ----------------------------------------------------------------------------------

def test_a_service_started_anew_knows_no_view(service, world):
    """POLL-20."""
    d = service()
    world.project()
    d.client().refresh("p")
    d.stop()
    d = service()
    assert d.client().get("p")["described"] is False


def test_no_service_answering_fails_naming_its_unit_and_starts_none(env, home):
    """SVC-08, POLL-01: tried for its wait, then a failure naming its address and its unit; nothing started there."""
    c = poll_client.Client(env=env)
    c.wait = 0.5
    began = time.monotonic()
    with pytest.raises(poll_client.Failed, match="systemctl --user status claude-sandbox-poll.service") as e:
        c.get("p")
    assert time.monotonic() - began >= 0.5 and "%s:%s" % address_of(home, "poll") in str(e.value)
    with pytest.raises(OSError):
        Wire(address_of(home, "poll"), token(home, "driver"))


@pytest.mark.parametrize("holds", ["none", "wrong", "another"])
def test_SEC_98_what_does_not_prove_itself_is_not_told_the_directories(env, home, holds):
    c = poll_client.Client({"settings_dir": "/mine", "projects_dir": "/mine/projects"}, env)
    c.wait = 0
    with StandIn(home, "poll", {"get": {"args": {}, "stream": False, "callers": ["driver"]}}, holds=holds) as other:
        with pytest.raises(poll_client.Failed, match="is not the user's poll service"):
            c.get("p")
        with pytest.raises(poll_client.Failed, match="is not the user's poll service"):
            c.hold().want("p")
    assert other.tries >= 2 and other.heard == []


# --- what a plugin may hand it (#273 review) ------------------------------------------------------

def test_a_filter_that_never_ends_is_killed_and_said_and_holds_nothing_else(service, world, monkeypatch):
    """SEC-30: a plugin's map filter runs outside the service's locks, held to its timeout: the
    other requests are answered meanwhile, and the view says which plugin's filter failed."""
    monkeypatch.setattr(daemon.compose, "FILTER_TIMEOUT", 1)
    d = service()
    catalog = world.project(sources=(("a", "s", 3600), ("b", "t", 3600)))
    catalog["plugins"][1]["filters"] = [["map", "until(false; .)"]]
    world.data["catalog"]["p"] = {"ok": catalog}
    world.project("q")
    world.save()
    c = d.client()
    refresh = threading.Thread(target=c.refresh, args=("p",))
    began = time.monotonic()
    refresh.start()
    until(lambda: jq_of(os.getpid()))  # the filter runs
    assert d.client().get("q")["described"] is False and refresh.is_alive()  # answered while jq runs
    refresh.join(20)
    assert time.monotonic() - began >= 1
    view = c.get("p")
    assert "b's map filter failed: it ran longer than 1 s" in view["notes"]
    assert view["lists"][0]["items"] == [{"title": "a/s", "url": "u"}]  # as they were


@pytest.mark.parametrize("part, why", [
    ({"live": ["/tmp/live.json"]}, "its part's live not of their shape"),
    ({"lists": [{"title": 1, "items": []}]}, "its part's lists not of their shape"),
    ({"on_status": {"other": ["x"]}}, "its part declares for another plugin: other"),
    ({"commands": {"p": {"c": ["x"]}}}, "its part has what no part has: commands"),  # declared at register
    ({"servers": {"p": ["x"]}, "eval": "x"}, "its part has what no part has: servers"),  # declared at register
    (["not", "a", "part"], "its part is list, not an object"),
])
def test_a_part_not_of_a_parts_shape_is_a_note_and_the_last_result_stands(service, world, part, why):
    """POLL-12 (#273 review): what a source answered is checked before it is composed."""
    d = service()
    world.project(sources=(("tier", "s", 3600),))
    c = d.client()
    c.refresh("p")
    world.answer("p", "tier", "s", part)
    c.refresh("p")
    view = c.get("p")
    assert view["lists"][0]["title"] == "s" and view["notes"] == [f"Plugin 'tier': source 's': {why}"]


def test_a_view_that_cannot_be_composed_keeps_its_last_and_says_why(service, world, monkeypatch):
    """A composer error never freezes a view: the next change composes it anew."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    real = daemon.compose.compose
    monkeypatch.setattr(daemon.compose, "compose", lambda *a, **k: 1 / 0)
    world.answer("p", "lister", "pulls", {"lists": [{"title": "new", "items": []}]})  # a change, to compose
    c.refresh("p")
    view = c.get("p")
    assert view["lists"][0]["title"] == "pulls"
    assert view["notes"] == ["The view of project 'p' could not be composed: division by zero"]
    monkeypatch.setattr(daemon.compose, "compose", real)
    world.answer("p", "lister", "pulls", {"lists": []})
    c.refresh("p")
    assert c.get("p")["notes"] == [] and c.get("p")["lists"] == []


@pytest.mark.parametrize("kind, why", [("too_large", "it answered more than 64 MiB, and was killed"),
                                       ("timeout", "it ran longer than 30 s, and was killed")])
def test_a_job_its_executor_killed_is_said(serve, play, env, world, kind, why):
    """SVC-42, SVC-43, POLL-11, POLL-12: the executor holds a job to its timeout, 30 s for an action and a catalog, and to its
    cap; what it says of one it killed is the action's message and the view's note."""
    world.project()

    def answer(job):
        if job["kind"] in ("action", "worker"):
            raise daemon.Error(kind, why)
        return {"ok": world.data["paths"]} if job["kind"] == "paths" else world.data["catalog"][job["args"][0]]
    serve(daemon.Poll())
    executor = play("poll", answer)
    c = poll_client.Client(world.data["paths"], env)
    assert c.refresh("p")["notes"][0] == f"Plugin 'lister': source 'pulls': {why}"
    assert c.action("p", "lister", "close", "7") == {"done": False, "message": why, "result": None}
    started = {job["kind"]: job for job in executor.started}
    assert started["action"]["timeout"] == started["catalog"]["timeout"] == 30 and "timeout" not in started["worker"]
    assert set(started["action"]["tokens"]) == set(started["worker"]["tokens"]) == {"plugin:lister"} and started["catalog"]["tokens"] == {}
    assert all("env" not in job for job in executor.started)  # POLL-21, SVC-44: the executor's own


def test_POLL_44_each_status_command_is_told_a_sessions_change_as_that_plugin(serve, play, env, world, capsys):
    """Side by side, the change on its input; one that fails is logged, and the others and the asker hear nothing of it."""
    catalog = world.project(sources=(), plugins=["a", "b", "quiet"])
    for plugin in catalog["plugins"][:2]:
        plugin["declarations"] = {"on_status": {plugin["name"]: ["told"]}}

    def answer(job):
        if job["kind"] == "status" and job["args"][1] == "a":
            raise SystemExit("no webhook")
        return {"ok": world.data["paths"]} if job["kind"] == "paths" else {"ok": catalog}
    serve(daemon.Poll())
    executor = play("poll", answer)
    c = poll_client.Client(world.data["paths"], env)
    c.status("p", "0a1b2c", "s1", "http://x", "idle", None)
    told = {job["args"][1]: job for job in executor.started if job["kind"] == "status"}
    assert set(told) == {"a", "b"} and all(set(job["tokens"]) == {f"plugin:{name}"} for name, job in told.items())
    assert json.loads(told["b"]["input"]) == {"project": "p", "run_id": "0a1b2c", "session": "s1", "url": "http://x", "status": "idle",
                                              "before": None}
    assert "WARNING polling service: project p: plugin a: its status command failed: no webhook" in capsys.readouterr().err


def test_POLL_45_a_suggestion_is_a_job_of_its_plugin_answered_with_an_object(serve, play, env, world):
    said = {"value": {"options": ["x"]}}
    serve(daemon.Poll())
    executor = play("poll", lambda job: {"ok": world.data["paths"]} if job["kind"] == "paths" else said["value"])
    c = poll_client.Client(world.data["paths"], env)
    assert c.suggest("a", "work", {"b": 1}) == {"options": ["x"]}
    [job] = [job for job in executor.started if job["kind"] == "suggest"]
    assert (job["args"], json.loads(job["input"]), set(job["tokens"])) == (["a", "work"], {"b": 1}, {"plugin:a"})
    said["value"] = ["x"]
    with pytest.raises(poll_client.Failed, match="plugin 'a' suggested what is no object"):
        c.suggest("a", "work", 1)
    with pytest.raises(ValueError, match="not a plugin's name"):
        c.suggest("../a", "work", 1)


def test_a_project_whose_plugins_have_no_source_is_described_once_its_catalog_is_in(service, world):
    d = service()
    world.project(sources=(), plugins=["quiet"])
    view = until(lambda: (v := d.client().get("p"))["described"] and v)
    assert view["plugins"] == ["quiet"] and view["notes"] == []


def test_a_sources_interval_is_the_catalogs_unless_a_want_asks_for_less():
    """POLL-06: whatever its last answer said."""
    s = daemon.Source("tier", "s", 300, 30)
    s.result = {"poll": 2}
    assert s.interval([]) == 300
    assert s.interval([daemon.Want("tier", None, 5.0)]) == 5
    assert s.interval([daemon.Want("other", None, 5.0), daemon.Want(None, None, None)]) == 300


# --- its connections ------------------------------------------------------------------------------

def test_a_subscriber_that_does_not_read_keeps_no_other_client_waiting(service, world, home):
    d = service()
    world.project()
    world.answer("p", "lister", "pulls", {"lists": [{"title": "big", "items": [{"title": "x" * 100, "url": "u"}] * 20000}]})
    stuck = Wire(address_of(home, "poll"), token(home, "driver"))
    stuck.send(stuck.request("hello", world.data["paths"]))
    stuck.send(stuck.request("subscribe", {"project": "p"}))
    c = d.client()
    for n in range(4):  # each a view of MBs pushed to the subscriber that reads none of them
        world.answer("p", "lister", "pulls", {"lists": [{"title": f"big{n}", "items": [{"title": "x" * 100, "url": "u"}] * 20000}]})
        began = time.monotonic()
        c.refresh("p")
        assert time.monotonic() - began < 5
        assert c.get("p")["lists"][0]["title"] == f"big{n}"
    stuck.close()


def test_the_catalogs_notes_are_the_views(service, world):
    """What the catalog says of the project itself (an authentication it could not apply) is shown."""
    d = service()
    world.project(notes=["Its authentications: none"])
    d.client().refresh("p")
    assert d.client().get("p")["notes"] == ["Its authentications: none"]



# --- one project's filters hold no other back (#273 review 2) -----------------------------------

def test_a_project_whose_filter_never_ends_holds_no_other_projects_pushes_or_refreshes(service, world, monkeypatch):
    """SEC-30, POLL-16, POLL-17: project A answers anew every 2 s and its view's filter never ends;
    project B is still composed, pushed and refreshed at once, and a refresh of A answers after
    waiting for the view at most 15 s (REBUILD, here 1) with the view as it was, saying it is still
    being composed (POLL-17)."""
    monkeypatch.setattr(daemon.compose, "FILTER_TIMEOUT", 4)
    monkeypatch.setattr(daemon, "REBUILD", 1)
    d = service()
    endless(world, "a")
    world.data["source"]["a/a/s"]["vary"] = True
    world.save()
    world.project("b")
    held = d.client().hold()
    held.want("a", seconds=2)
    held.subscribe("b")
    until(lambda: jq_of(os.getpid()))  # A's filter runs, and will again
    for n in range(3):
        world.answer("b", "lister", "pulls", {"lists": [{"title": f"b{n}", "items": []}]})
        began = time.monotonic()
        view = d.client().refresh("b")
        assert time.monotonic() - began < 2 and view["lists"][0]["title"] == f"b{n}"
        assert pushed(held, lambda v: [x["title"] for x in v["lists"]] == [f"b{n}"], within=2)
    began = time.monotonic()
    view = d.client().refresh("a")
    assert time.monotonic() - began < 4
    assert view["notes"][-1] == daemon.STILL_COMPOSING
    held.close()


def test_an_unchanged_answer_composes_nothing_anew(service, world, monkeypatch):
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    composed = []
    real = daemon.Poll.compose_from
    monkeypatch.setattr(daemon.Poll, "compose_from", staticmethod(lambda *a, **k: composed.append(1) or real(*a, **k)))
    c.refresh("p")
    c.refresh("p")
    assert composed == [] and len(world.calls()) == 3


def test_a_filters_jq_is_killed_and_reaped_when_the_service_leaves(service, world):
    d = service()
    endless(world)
    d.client().get("p")
    [jq] = until(lambda: jq_of(os.getpid()))
    d.stop()
    assert not jq_of(os.getpid())
    with pytest.raises(ChildProcessError):
        os.waitpid(jq, os.WNOHANG)  # reaped too


def test_a_view_whose_build_failed_is_built_again_on_the_next_answer_and_on_refresh(service, world, quick, monkeypatch):
    """POLL-13, POLL-17 (#273 review 3): a filter that failed once (a jq that could not start, a
    timeout under load) is applied again though no source's answer changed since: on the source's
    next answer, and on a refresh, which answers the view built anew."""
    d = service()
    catalog = world.project(sources=(("a", "s", 3600),), plugins=["a", "b"])
    catalog["plugins"][1]["filters"] = [["map", ". + {mapped: true}"]]
    world.data["catalog"]["p"] = {"ok": catalog}
    world.save()
    real, failing = d.runner.jq, threading.Event()

    def jq(program, data):
        if failing.is_set():
            raise ValueError("jq could not start")
        return real(program, data)
    monkeypatch.setattr(d.runner, "jq", jq)
    c = d.client()
    assert c.refresh("p")["notes"] == []
    failed = lambda v: v["notes"] == ["b's map filter failed: jq could not start"]  # noqa: E731
    for n, recover in enumerate(("refresh", "answer")):
        items = [{"title": f"x{n}", "url": "u"}]
        failing.set()
        world.answer("p", "a", "s", {"lists": [{"title": "s", "items": items}]})
        if recover == "refresh":
            view = c.refresh("p")  # its call's answer changed: built, and failed
            assert failed(view) and view["lists"][0]["items"] == items
            failing.clear()
            view = c.refresh("p")  # the same answer: the refresh alone builds it again
        else:
            held = d.client().hold()
            held.subscribe("p")
            held.want("p", seconds=0.3)
            view = pushed(held, failed, within=10)
            assert view is not None and view["lists"][0]["items"] == items
            failing.clear()
            view = pushed(held, lambda v: not v["notes"], within=10)  # its next answer, the same as the last
            held.close()
        assert view is not None and view["notes"] == []
        assert view["lists"][0]["items"] == [{"title": f"x{n}", "url": "u", "mapped": True}]


@pytest.fixture
def blocked(service, world, quick, monkeypatch):
    """A service whose project p's last build failed, then whose next build (of a changed answer,
    by a want's call) is held inside its filter's jq until it is let go: `.builds` counts the builds
    from then on, `.settled()` lets it go and waits until no build is on its way any more."""
    monkeypatch.setattr(daemon, "REBUILD", 0.5)
    d = service()
    catalog = world.project(sources=(("a", "s", 3600),), plugins=["a", "b"])
    catalog["plugins"][1]["filters"] = [["map", ". + {mapped: true}"]]
    world.data["catalog"]["p"] = {"ok": catalog}
    world.save()
    real, mode = d.runner.jq, {"failing": False, "hold": False}
    entered, release = threading.Event(), threading.Event()

    def jq(program, data):
        if mode["hold"]:
            mode["hold"] = False
            entered.set()
            release.wait(10)
        if mode["failing"]:
            raise ValueError("jq could not start")
        return real(program, data)
    monkeypatch.setattr(d.runner, "jq", jq)
    c = d.client()
    assert c.refresh("p")["notes"] == []
    mode["failing"] = True
    world.answer("p", "a", "s", {"lists": [{"title": "s", "items": [{"title": "x", "url": "u"}]}]})
    assert c.refresh("p")["notes"] == ["b's map filter failed: jq could not start"]  # its last build failed
    builds = []
    compose_from = daemon.Poll.compose_from
    monkeypatch.setattr(daemon.Poll, "compose_from", staticmethod(lambda *a, **k: builds.append(1) or compose_from(*a, **k)))
    mode.update(failing=False, hold=True)
    world.answer("p", "a", "s", {"lists": [{"title": "s", "items": [{"title": "y", "url": "u"}]}]})
    wanted = d.client().hold()
    wanted.want("p", seconds=0.3)  # its next call answers anew: a build, held in its jq
    assert entered.wait(10)
    wanted.close()  # no further call of its own
    p = d.projects["p"]

    def settled():
        release.set()
        until(lambda: not (p.dirty or p.composing))
        return c.get("p")
    return types.SimpleNamespace(d=d, c=c, p=p, builds=builds, settled=settled)


def test_a_refresh_after_a_failed_build_starts_no_second_build_while_one_is_on_its_way(blocked, world):
    """#273 reviews: while the build of the last answer (the view's last build failed) is held on
    its way, a refresh, whose call answers the same, waits for it (here: answers before it is in,
    REBUILD) and has no other build made."""
    assert blocked.p.composing and not blocked.p.clean and blocked.builds == [1]
    view = blocked.c.refresh("p")  # its call answers the same as the last; then it looks at the view
    assert view["notes"][-1] == daemon.STILL_COMPOSING  # it looked while the build was held
    view = blocked.settled()
    assert blocked.builds == [1]
    assert view["notes"] == [] and view["lists"][0]["items"] == [{"title": "y", "url": "u", "mapped": True}]


def test_an_unchanged_answer_queues_no_build_while_one_after_a_failed_build_is_on_its_way(blocked, world):
    """#273 verification review: the same answer again, while the build of the view whose last
    build failed is held on its way, has none other made (that one has it)."""
    calls = len(world.calls("source", "end"))
    held = blocked.d.client().hold()
    held.want("p", seconds=0.3)
    until(lambda: len(world.calls("source", "end")) > calls)  # one more call, the same answer
    held.close()
    assert blocked.p.composing  # still held as it came
    view = blocked.settled()
    assert blocked.builds == [1]
    assert view["notes"] == [] and view["lists"][0]["items"] == [{"title": "y", "url": "u", "mapped": True}]


# --- the log --------------------------------------------------------------------------------------

def test_a_failing_catalog_is_logged_once_per_reason(tmp_path, capsys):
    """POLL-26, LOG-34..LOG-36: the project's name and why on a warning line of the diagnostics,
    unless its previous catalog failed for the same reason; its recovery one info line."""
    answers = []

    def job(kind, args, plugin):
        ok, said = answers.pop(0)
        if not ok:
            raise daemon.Error("failed", said)
        return said
    stub = types.SimpleNamespace(
        _job=job, plock=threading.Lock(), changed=types.SimpleNamespace(notify_all=lambda: None),
        projects_dir=str(tmp_path), files=types.SimpleNamespace(mark=lambda: 0, watch=lambda files: None), _compose=lambda p: None, _retire=lambda w: None)
    stub._take_catalog = lambda p, catalog: daemon.Poll._take_catalog(stub, p, catalog)
    p = daemon.Project("p")

    def catalog(ok, said):
        answers.append((ok, said))
        daemon.Poll._run_catalog(stub, p)
        return capsys.readouterr().err

    warned = re.compile(r"^\S+ WARNING polling service: project p: its catalog failed: (.*); tried again in 60 s or once its files change\n$")
    assert warned.match(catalog(False, "Project config is not JSON")).group(1) == "Project config is not JSON"
    assert catalog(False, "Project config is not JSON") == ""  # at debug alone, which is off
    assert warned.match(catalog(False, "no such plugin")).group(1) == "no such plugin"
    back = catalog(True, {"sources": [], "plugins": []})
    assert re.match(r"^\S+ INFO polling service: project p: its catalog succeeded after failing for \d+ s: read\n$", back), back
    assert p.error is None
    assert warned.match(catalog(False, "no such plugin")).group(1) == "no such plugin"


def test_the_view_says_which_operations_each_plugin_provides():
    """POLL-13, PLG-56: {plugin: [operation, …]} from the catalog, for those that provide any."""
    catalog = {"agent": "claude", "repo": "", "notes": [], "checkout": "",
               "plugins": [{"name": "hub", "provides": ["forge.create-branch", "forge.merge"]},
                           {"name": "a", "provides": []}, {"name": "old"}]}
    view = daemon.Poll.compose_from(catalog, [], None)
    assert view["provides"] == {"hub": ["forge.create-branch", "forge.merge"]}
    assert "provides" not in daemon.Poll.compose_from(None, [], None)  # no catalog yet


# --- events functions (POLL-40..POLL-43) -------------------------------------------------------------

def events_pushed(held, last) -> list:
    """The events pushed on `held`, [{name, branch, fields}, …] in order, up to the push `last` holds for."""
    found = []
    while True:
        m = held.pushes.get(timeout=10)
        assert m is not None, "the connection ended"
        if "events" in m:
            assert m["project"] == "p" and "view" not in m, m
            found += m["events"]
        elif last(m):
            return found


def gone(world):
    """The last push there is of the project: its file is gone, now."""
    (world.projects / "p.json").unlink(missing_ok=True)
    return lambda m: m.get("gone")


PING = {"name": "t.ping", "branch": "feat/x", "fields": {"head": "c0ffee", "number": 7}}


def test_an_events_function_is_called_after_each_call_that_answers_with_its_previous_and_its_new_result(service, world):
    """POLL-40, POLL-41: none on the first result (a baseline), then the first and the second; a call
    that fails runs none, and the next one's previous is the last that answered."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [], declared=["t.ping"])
    c = d.client()
    first = {"lists": [{"title": "pulls", "items": [{"title": "lister/pulls", "url": "u"}]}]}
    c.refresh("p")
    assert world.events_calls() == []
    world.answer("p", "lister", "pulls", error="rate limited")
    c.refresh("p")
    assert world.events_calls() == []
    second = {"lists": [], "raw": {"k": 1}}
    world.answer("p", "lister", "pulls", second)
    c.refresh("p")
    assert world.events_calls() == [[first, second]]
    assert c.get("p")["raw"] == {"k": 1}  # PLG-23: kept in the view


def test_a_source_without_an_events_function_is_asked_for_no_events(service, world):
    d = service()
    world.project()
    d.client().refresh("p")
    assert world.events_calls() == []


def test_its_events_are_sent_once_to_each_subscriber_then_and_kept_nowhere(service, world):
    """POLL-40: each subscriber gets the call's events once, as {project, events}; the view holds none."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [PING])
    c = d.client()
    c.refresh("p")  # the baseline (POLL-41)
    one, two = c.hold(), c.hold()
    one.subscribe("p")
    two.subscribe("p")
    c.refresh("p")
    late = c.hold()
    late.subscribe("p")
    assert "c0ffee" not in json.dumps(c.get("p"))
    last = gone(world)
    assert events_pushed(one, last) == events_pushed(two, last) == [PING] and events_pushed(late, last) == []


def test_an_event_its_manifest_does_not_declare_for_the_source_is_logged_and_left_out(service, world, capsys):
    """POLL-42: the others are sent."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [PING, {**PING, "name": "t.secret"}], declared=["t.ping"])
    c = d.client()
    c.refresh("p")  # the baseline (POLL-41)
    held = c.hold()
    held.subscribe("p")
    c.refresh("p")
    assert events_pushed(held, gone(world)) == [PING]
    err = capsys.readouterr().err
    assert re.search(r"WARNING polling service: project p: plugin lister's source pulls: its events function returned "
                     r"the event 't.secret', which its manifest does not declare for that source: not sent", err), err


@pytest.mark.parametrize("said, why", [
    ({"error": "it went wrong"}, "it went wrong"),
    ({"ok": {"name": "t.ping"}}, "it returned dict, not a list of events"),
    ({"ok": [PING, 1]}, "its event 1 is int, not an object"),
    ({"ok": [{**PING, "name": ""}]}, "its event 0 has no name (a non-empty string)"),
    ({"ok": [{**PING, "branch": 7}]}, "its event 0 has no branch (a non-empty string)"),
    ({"ok": [{**PING, "fields": "x"}]}, "its event 0 has no fields (an object)"),
    ({"ok": [{**PING, "fields": {"number": 7}}]}, "its event 0's fields have no head (a non-empty string)"),
    ({"ok": [], "sleep": 5}, "it did not answer within 0.5 s, and was killed"),
], ids=["raises", "not-a-list", "not-an-object", "name", "branch", "fields", "head", "past-its-timeout"])
def test_an_events_function_that_fails_sends_nothing_of_the_call_and_is_a_note_until_one_returns(service, world, said, why):
    """POLL-43: a note naming the plugin and the source; the source's result stands (its call succeeded)."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [PING])
    world.data["events"]["p/lister/pulls"] = dict(said)
    if "sleep" in said:
        timeout_of(world, 0.5)
    world.save()
    c = d.client()
    c.refresh("p")  # the baseline (POLL-41)
    held = c.hold()
    held.subscribe("p")
    view = c.refresh("p")
    note = f"Plugin 'lister': source 'pulls': its events function: {why}"
    assert note in view["notes"], view["notes"]
    assert view["lists"][0]["title"] == "pulls" and view["sources"][0]["last_call"] == "succeeded"
    assert events_pushed(held, lambda m: note in m["view"]["notes"]) == []
    world.emits("p", "lister", "pulls", [PING])
    view = c.refresh("p")
    assert note not in view["notes"] and events_pushed(held, lambda m: note not in m["view"]["notes"]) == [PING]


def test_a_catalog_made_anew_keeps_the_sources_previous_result(service, world):
    """POLL-41 (POLL-05): the source still in it keeps its previous result, so no event is replayed."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [], declared=["t.ping"])
    c = d.client()
    c.refresh("p")
    c.refresh("p")
    [[before, _]] = world.events_calls()
    world.keep_files = False
    catalog = world.project()  # its file written again: the catalog is made anew
    world.emits("p", "lister", "pulls", [], declared=["t.ping"])
    until(lambda: d.projects["p"].catalog is catalog or d.projects["p"].catalog == catalog)
    c.refresh("p")
    calls = world.events_calls()
    assert len(calls) == 2 and calls[-1][0] == before and calls[-1][0] != {}, calls


def test_a_source_new_to_the_catalog_has_no_previous_result_and_its_first_call_runs_no_events_function(service, world):
    """POLL-41: a new catalog's new source starts afresh: its first result is a baseline."""
    d = service()
    world.project()
    c = d.client()
    c.refresh("p")
    world.keep_files = False
    catalog = world.project()
    world.emits("p", "lister", "pulls", [PING], declared=["t.ping"])
    until(lambda: d.projects["p"].catalog is catalog or d.projects["p"].catalog == catalog)
    c.refresh("p")
    assert world.events_calls() == []
    c.refresh("p")
    assert len(world.events_calls()) == 1


def test_an_events_function_runs_in_its_sources_job_worker(service, world):
    """POLL-40 (POLL-10): in the process its source's call ran in."""
    d = service()
    world.project()
    world.emits("p", "lister", "pulls", [], declared=["t.ping"])
    d.client().refresh("p")
    d.client().refresh("p")  # the first was the baseline (POLL-41)
    lines = world.log.read_text().splitlines()
    worker = [line.split()[-1] for line in lines if line.startswith("worker p lister pulls ")][-1]  # the second call's
    [events] = [line.split()[4] for line in lines if line.startswith("events p lister pulls ")]
    assert events == worker
