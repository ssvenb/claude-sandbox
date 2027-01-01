"""drivers/web/api: each route, the domain behind it stood in for, and how an error becomes its answer."""
import ast
import asyncio
import json
import threading
import warnings
from pathlib import Path

import pytest

with warnings.catch_warnings():  # its httpx, which it would have be httpx2
    warnings.simplefilter("ignore")
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

from api import app as api_app
from api import chat as chat_api
from api import common
from api import models as m
from api.common import Conf
from domain import (
    authentications,
    errors,
    plugins,
    projects,
    recorded,
    roles,
    sessions,
    signin,
    state,
    system,
)
from infra import paths
from interfaces.driver.host import Die, agents
from interfaces.driver.host.sessions import Failed
from acceptance.services import until


class Chat:
    """A session as the routes see it: what it is told, and what it says of itself."""
    exit, project, group, parent, run_id = None, "proj", "", "", "0a1b2c"

    def __init__(self, sid="c1"):
        self.id, self.told, self.following, self.closed = sid, [], [], 0

    def tell(self, command):
        self.told.append(("tell", command))

    def side(self, sid, text, close=False):
        self.told.append(("side", sid, text, close))
        return sid or "1"

    def prompt(self, text, images=None, files=None, nonce=None):
        if text == "fails":
            raise OSError("disk full")
        if text == "late":
            raise errors.Conflict("this session has ended: resume it to go on")
        self.told.append(("prompt", text, images, files, nonce))

    def stop(self):
        self.told.append(("stop",))

    def pick(self, kind, value):
        if value == "late":
            raise errors.Conflict("this session has ended: resume it to pick its model or effort")
        if value == "unlisted":
            raise ValueError(f"the agent offers no {kind} 'unlisted'")
        self.told.append(("pick", kind, value))

    def worked_on(self, rec):
        return ""  # no record of its run here (SET-82)

    def records(self):
        return {}

    def json(self, recs):
        return {"id": self.id, "project": self.project, "kind": "run", "run_id": self.run_id, "role": "", "started": 1.0, "exit": self.exit,
                "status": "idle", "workspace": None, "plugins": [], "run_plugins": [], "items": [], "title": "", "activity": "", "said": "",
                "agent": None, "model": None, "cost": None, "context": None, "waiting": 0, "todos": []}

    def events(self):
        """Its snapshot, then what the daemon says after it (`following`), and what to close."""
        closing = type("Stream", (), {"close": lambda _: setattr(self, "closed", self.closed + 1)})()
        return {"type": "snapshot", "events": [{"type": "user", "text": "hi"}]}, iter(self.following), closing


@pytest.fixture
def api(tmp_path, monkeypatch):
    """The API, as the server it runs in puts it, with one project, "proj", and one chat, "c1"."""
    listing = tmp_path / "projects"
    listing.mkdir()
    (listing / "proj.json").write_text(json.dumps({"group": "home"}))
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    c = Conf({"testserver"}, False)

    async def app(scope, receive, send):
        scope["sandbox"] = c
        await api_app.app(scope, receive, send)
    monkeypatch.setattr(state, "sessions", {"c1": Chat()})
    monkeypatch.setattr(state, "described", {})
    monkeypatch.setattr(sessions, "forget_run", lambda run_id, project="": [])  # no agent's hook on this machine
    client = TestClient(app, raise_server_exceptions=False, follow_redirects=False)
    client.chat, client.conf = state.sessions["c1"], c
    return client


@pytest.mark.parametrize("method, path, body, want, status, answer", [
    ("POST", "messages", {"text": "hi", "nonce": "n1"}, ("prompt", "hi", None, None, "n1"), 200, {}),
    ("POST", "messages", {"text": "x", "images": [{"type": "image/png", "data": "AA==", "name": "a"}], "files": [{"name": "f", "data": "AA=="}]},
     ("prompt", "x", [{"type": "image/png", "data": "AA==", "name": "a"}], [{"name": "f", "data": "AA=="}], None), 200, {}),
    ("POST", "interrupt", None, ("tell", {"type": "interrupt"}), 200, {}),
    ("POST", "questions/q7/answer", {"answers": {"A?": "b"}}, ("tell", {"type": "answer", "id": "q7", "answers": {"A?": "b"}}), 200, {}),
    ("POST", "questions/q7/answer", {"cancel": True}, ("tell", {"type": "answer", "id": "q7", "cancel": True}), 200, {}),
    ("DELETE", "tasks/t3", None, ("tell", {"type": "task", "id": "t3"}), 200, {}),
    ("POST", "calls/toolu_1/background", None, ("tell", {"type": "background", "id": "toolu_1"}), 200, {}),
    ("POST", "sides", {"text": "why?"}, ("side", None, "why?", False), 201, {"id": "1"}),
    ("POST", "sides/2/messages", {"text": "and?"}, ("side", "2", "and?", False), 200, {"id": "2"}),
    ("POST", "sides/2/interrupt", None, ("tell", {"type": "interrupt", "side": "2"}), 200, {}),
    ("DELETE", "sides/2", None, ("side", "2", None, True), 200, {}),
    ("POST", "stop", None, ("stop",), 200, {}),
    ("PUT", "model", {"id": "opus"}, ("pick", "model", "opus"), 200, {}),
    ("PUT", "effort", {"level": "high"}, ("pick", "effort", "high"), 200, {}),
])
def test_each_of_a_chats_commands_is_a_resource_of_its_own(api, method, path, body, want, status, answer):
    """What the page asks of a chat, by method and path, reaches the session as the command it means."""
    got = api.request(method, f"/api/sessions/c1/{path}", json=body)
    assert (got.status_code, got.json(), api.chat.told) == (status, answer, [want])


@pytest.mark.parametrize("method, path, body, status, error", [
    ("POST", "/api/sessions/c1/messages", {"text": "late"}, 409, "this session has ended: resume it to go on"),
    ("POST", "/api/sessions/c1/messages", {"text": "fails"}, 500, "disk full"),
    ("POST", "/api/sessions/c1/messages", [1], 400, "body: Input should be a valid dictionary or object to extract fields from"),
    ("POST", "/api/sessions/c1/messages", {}, 400, "text: Field required"),
    ("POST", "/api/sessions/c2/messages", {"text": "x"}, 404, "no such session"),
    ("GET", "/api/nothing", None, 404, "Not Found"),
    ("POST", "/api/sessions/c1/interrupt/x", None, 404, "Not Found"),
    ("PUT", "/api/sessions/c1/model", {"id": "unlisted"}, 400, "the agent offers no model 'unlisted'"),  # WEB-218
    ("PUT", "/api/sessions/c1/effort", {"level": "unlisted"}, 400, "the agent offers no effort 'unlisted'"),
    ("PUT", "/api/sessions/c1/effort", {}, 400, "level: Field required"),
    ("PUT", "/api/sessions/c1/model", {"id": "late"}, 409, "this session has ended: resume it to pick its model or effort"),
    ("GET", "/api/sessions/c1/messages", None, 405, "Method Not Allowed"),
])
def test_an_error_a_route_raises_is_its_answer(api, method, path, body, status, error):
    got = api.request(method, path, json=body)
    assert (got.status_code, got.json()) == (status, {"error": error})
    if status == 405:
        assert got.headers["Allow"] == "POST"


def test_a_body_that_is_not_json_is_refused(api):
    got = api.post("/api/sessions/c1/messages", content=b"{", headers={"Content-Type": "application/json"})
    assert got.status_code == 400 and "JSON decode error" in got.json()["error"]


def test_a_key_that_is_missing_is_a_bad_request(api, monkeypatch):
    def fail(*_):
        raise KeyError("x")
    monkeypatch.setattr(signin, "signed_in", fail)
    got = api.get("/api/agents/a/sign-in-status")
    assert got.status_code == 400 and "x" in got.json()["error"]


SNAPSHOT = {"type": "snapshot", "events": [{"type": "user", "text": "hi"}]}


def closed_with(ws):
    """The code the server closes it with, no message before."""
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code


def test_WEB_346_a_chats_events_are_its_snapshot_then_each_event_as_it_comes(api):
    api.chat.following = [{"event": {"type": "text", "text": "hello"}}, {"event": {"type": "turn"}}, {"end": True}]
    with api.websocket_connect("/api/sessions/c1/events") as ws:
        assert [ws.receive_json() for _ in range(3)] == [SNAPSHOT, {"type": "text", "text": "hello"}, {"type": "turn"}]
        assert closed_with(ws) == 1000  # the page asks again and is told whether it ended or the daemon went
    assert api.chat.closed == 1


def test_WEB_346_an_ended_chats_events_are_its_snapshot_alone(api):
    api.chat.exit = 0  # nothing follows: the daemon says it has ended at once
    with api.websocket_connect("/api/sessions/c1/events") as ws:
        assert ws.receive_json() == SNAPSHOT and closed_with(ws) == 1000
    assert api.chat.closed == 1


def test_WEB_348_a_closed_tabs_events_are_let_go_though_nothing_happens(api):
    over = threading.Event()

    def following():
        over.wait(20)
        yield {"end": True}
    api.chat.following = following()
    try:
        with api.websocket_connect("/api/sessions/c1/events") as ws:
            assert ws.receive_json() == SNAPSHOT
            ws.send_text("whatever a page says is passed over")
            assert api.chat.closed == 0
            ws.close()
            assert until(lambda: api.chat.closed == 1, 5)
    finally:
        over.set()


def test_WEB_349_of_no_such_session_the_handshake_is_accepted_and_closed_with_4404(api, monkeypatch):
    with api.websocket_connect("/api/sessions/c2/events") as ws:
        assert closed_with(ws) == 4404

    def forgotten():
        raise errors.NotFound("no such session")
    monkeypatch.setattr(api.chat, "events", forgotten, raising=False)  # by the daemon, which this server has not heard yet
    with api.websocket_connect("/api/sessions/c1/events") as ws:
        assert closed_with(ws) == 4404


@pytest.mark.parametrize("error", [Failed("the sandbox service does not answer"), Die("no record"), OSError("disk full")])
def test_events_that_cannot_be_had_now_are_not_told_of_as_no_session(api, monkeypatch, error):
    def fails():
        raise error
    monkeypatch.setattr(api.chat, "events", fails, raising=False)
    with api.websocket_connect("/api/sessions/c1/events") as ws:
        assert closed_with(ws) == 1011  # the page tries again (WEB-351)


@pytest.mark.parametrize("said, code", [
    (Failed("the sandbox service does not answer"), 1011),  # it may well have the session: the page tries again (WEB-351)
    ({"id": "c2", "meta": {"project": "proj"}}, 1011),  # it has: this server hears of it in a moment
    ({"id": "c2", "meta": {}}, 4404),  # no run of a project's or a group's: never one of this server's
    (errors.NotFound("no such session"), 4404),
])
def test_WEB_349_a_session_this_server_has_not_heard_of_is_none_only_where_the_sandbox_service_says_so(api, monkeypatch, said, code):
    """A server that starts before the sandbox service answers knows of no session yet, though they run."""
    def ask(op, sid):
        assert (op, sid) == ("get", "c2")
        if isinstance(said, Exception):
            raise said
        return said
    monkeypatch.setattr(sessions.daemon, "ask", ask)
    state.sessions.clear()
    with api.websocket_connect("/api/sessions/c2/events") as ws:
        assert closed_with(ws) == code


def test_WEB_349_a_session_deleted_here_is_none_though_the_sandbox_service_still_has_it(api, monkeypatch):
    monkeypatch.setattr(sessions, "dropped", {"c2"})
    monkeypatch.setattr(sessions.daemon, "ask", lambda op, sid: {"id": sid, "meta": {"project": "proj"}})
    with api.websocket_connect("/api/sessions/c2/events") as ws:
        assert closed_with(ws) == 4404


def test_an_event_for_a_server_that_has_gone_is_dropped():
    async def make():
        return chat_api.Listener()
    listener = asyncio.run(make())
    listener.put({"type": "text"})  # its loop is closed


def test_sessions_are_listed_started_and_read(api, monkeypatch):
    started = []

    def start(*args, **kw):
        started.append((*args, kw))
        return Chat("c2")
    monkeypatch.setattr(sessions, "start", start)
    assert [s["id"] for s in api.get("/api/sessions").json()["sessions"]] == ["c1"]
    assert api.get("/api/sessions/c1").json() == Chat().json({})
    got = api.post("/api/sessions", json={"project": "proj", "kind": "run", "task": "go", "images": [{"type": "image/png", "data": "AA=="}]})
    assert (got.status_code, got.json()["id"]) == (201, "c2")
    assert started == [("proj", "run", None, "go", [{"type": "image/png", "data": "AA==", "name": None}], {"role": None, "branch": None, "group": None, "base": None})]
    assert "ui" not in got.json()  # every session is a chat
    api.post("/api/sessions", json={"project": "proj", "kind": "run", "task": "review", "role": "reviewer"})
    assert started[-1] == ("proj", "run", None, "review", None, {"role": "reviewer", "branch": None, "group": None, "base": None})
    api.post("/api/sessions", json={"project": "proj", "kind": "run", "branch": "fix/login"})
    assert started[-1] == ("proj", "run", None, None, None, {"role": None, "branch": "fix/login", "group": None, "base": None})
    api.post("/api/sessions", json={"project": "proj", "kind": "run", "base": "fix/by-hand"})  # WEB-274
    assert started[-1] == ("proj", "run", None, None, None, {"role": None, "branch": None, "group": None, "base": "fix/by-hand"})


@pytest.mark.parametrize("body", [{"project": "/etc", "kind": "run"}, {"project": "proj", "kind": "shell"},
                                  {"project": "proj", "kind": "run", "ui": "terminal"}, {"kind": "run"},
                                  {"project": "proj", "group": "work", "kind": "run"},  # proj is of home
                                  {"group": "play", "kind": "run"}])
def test_a_session_of_no_project_or_not_a_chat_is_not_started(api, monkeypatch, body):
    monkeypatch.setattr(sessions, "start", lambda *_, **__: pytest.fail("started"))
    assert api.post("/api/sessions", json=body).status_code == 400


def test_a_project_groups_session_is_started_for_a_configured_group(api, monkeypatch):
    """An orchestrator: a session of a project group rather than of a project."""
    started = []
    monkeypatch.setattr(sessions, "start", lambda *args, **kw: started.append((*args, kw)) or Chat("c2"))
    got = api.post("/api/sessions", json={"group": "work", "kind": "run", "task": "split it up", "role": "lead"})
    assert got.status_code == 201
    assert started == [(None, "run", None, "split it up", None, {"role": "lead", "branch": None, "group": "work", "base": None})]


def test_a_project_groups_session_is_started_on_one_of_its_projects(api, monkeypatch):
    """The group's run on proj, of the group, on a branch of it."""
    started = []
    monkeypatch.setattr(sessions, "start", lambda *args, **kw: started.append((*args, kw)) or Chat("c2"))
    got = api.post("/api/sessions", json={"group": "home", "project": "proj", "kind": "run", "role": "lead", "branch": "fix/x"})
    assert got.status_code == 201
    assert started == [("proj", "run", None, None, None, {"role": "lead", "branch": "fix/x", "group": "home", "base": None})]


def group_chat(sid="g1"):
    """A project group's session: no project, so no plugins."""
    chat = Chat(sid)
    chat.project, chat.group = "", "work"
    return chat


def test_a_project_groups_session_is_deleted_with_no_plugins_to_ask(api, monkeypatch):
    forgotten = []
    monkeypatch.setattr(plugins, "refresh", lambda *_: pytest.fail("refreshed"))
    monkeypatch.setattr(plugins, "plugin_command", lambda *_: pytest.fail("no plugins"))
    monkeypatch.setattr(sessions, "forget_run", lambda run_id, project="": forgotten.append(run_id) or [])
    state.sessions["g1"] = group_chat()
    assert api.get("/api/sessions/g1/cleanup-offers").json() == {"offers": []}
    assert api.get("/api/sessions/g1/plugins/p/commands/list").json() == {"result": None}
    state.sessions.pop("c1")
    assert api.delete("/api/sessions/g1").json() == {"failed": []} and forgotten == ["0a1b2c"] and state.sessions == {}


def test_ORC_103_deleting_an_orchestrators_run_deletes_the_sessions_it_started_tidying_up_nothing_of_theirs(api, monkeypatch):
    """Each as WEB-104 does (stopped, forgotten, its run's servers and agent's copy gone),
    their branches and pull requests left as they are; another orchestrator's and a person's stay.
    SVC-56: the sessions it started are deleted before its own."""
    forgotten, tidied, ended = [], [], []
    monkeypatch.setattr(sessions, "forget_run", lambda run_id, project="": forgotten.append(run_id) or [])
    monkeypatch.setattr(plugins, "offers", lambda s, said=None: ["close the pull request"])
    monkeypatch.setattr(plugins, "tidy", lambda s, urls, offered: tidied.append((s.id, urls)) or [])
    monkeypatch.setattr(plugins, "end_servers", ended.append)
    lead = state.sessions["g1"] = group_chat()
    lead.run_id = "abc123"
    for sid, run_id, parent in (("k1", "111111", "abc123"), ("k2", "222222", "abc123"), ("k3", "333333", "ffffff")):
        state.sessions[sid] = Chat(sid)
        state.sessions[sid].run_id, state.sessions[sid].parent = run_id, parent
    kids = [state.sessions["k1"], state.sessions["k2"]]
    assert api.delete("/api/sessions/g1").json() == {"failed": []}
    assert set(state.sessions) == {"c1", "k3"}
    assert all(k.told == [("stop",)] for k in kids)
    # Theirs first, so that whether the orchestrator's run is kept is decided on what is left of them (SVC-56).
    assert tidied == [("k1", []), ("k2", []), ("g1", [])]  # nothing of theirs tidied up
    assert forgotten == ["111111", "222222", "abc123"] and ended == ["111111", "222222", "abc123"]


def test_an_orchestrators_session_whose_run_goes_on_leaves_its_sessions(api, monkeypatch):
    monkeypatch.setattr(sessions, "forget_run", lambda run_id, project="": [])
    state.sessions["g1"], state.sessions["g2"] = group_chat("g1"), group_chat("g2")  # the same run, 0a1b2c
    state.sessions["k1"] = Chat("k1")
    state.sessions["k1"].run_id, state.sessions["k1"].parent = "111111", "0a1b2c"
    api.delete("/api/sessions/g1")
    assert "k1" in state.sessions


def test_a_deleted_session_is_stopped_forgotten_and_its_run_tidied_as_asked(api, monkeypatch):
    asked = []
    monkeypatch.setattr(plugins, "refresh", lambda project: {})
    monkeypatch.setattr(plugins, "offers", lambda s, said=None: ["offer"])
    monkeypatch.setattr(plugins, "tidy", lambda s, urls, offered: asked.append((s.id, urls, offered)) or ["#3: gone"])
    chat = api.chat
    assert api.request("DELETE", "/api/sessions/c1", json={"tidy": ["u3"]}).json() == {"failed": ["#3: gone"]}
    assert chat.told == [("stop",)] and state.sessions == {} and asked == [("c1", ["u3"], ["offer"])]
    state.sessions["c1"] = chat
    assert api.delete("/api/sessions/c1").json() == {"failed": ["#3: gone"]} and asked[-1] == ("c1", [], ["offer"])


def test_a_deletion_tidies_up_what_the_refreshed_view_offers_not_an_older_one(api, monkeypatch):
    """WEB-234: the pull request a run opened a moment ago, offered from the refresh's answer, is
    tidied up on delete too, though the kept view (a push of an older one) does not have it yet.
    Nothing tidied: no refresh."""
    fresh, refreshed, asked = {"run_items": ["the new pull request"]}, [], []
    monkeypatch.setattr(plugins, "refresh", lambda project: refreshed.append(project) or fresh)
    monkeypatch.setattr(plugins, "offers", lambda s, said=None: ["the new pull request"] if said is fresh else [])
    monkeypatch.setattr(plugins, "tidy", lambda s, urls, offered: asked.append(offered) or [])
    chat = api.chat
    api.request("DELETE", "/api/sessions/c1", json={"tidy": ["u3"]})
    assert refreshed == ["proj"] and asked == [["the new pull request"]]
    state.sessions["c1"] = chat
    api.delete("/api/sessions/c1")
    assert refreshed == ["proj"] and asked[-1] == []


def test_deleting_a_runs_last_session_ends_its_plugin_servers(api, monkeypatch):
    """What they kept for it goes with the run, as it is forgotten, and what of that failed is said."""
    ended = []
    monkeypatch.setattr(sessions, "forget_run", lambda run_id, project="": ["could not remove everything"])
    monkeypatch.setattr(plugins, "end_servers", ended.append)
    state.sessions["c2"] = Chat("c2")  # the run goes on in another session
    assert api.delete("/api/sessions/c1").json() == {"failed": []} and ended == []
    assert api.delete("/api/sessions/c2").json() == {"failed": ["could not remove everything"]}
    assert ended == ["0a1b2c"]
    state.sessions["c3"] = Chat("c3")
    state.sessions["c3"].run_id = None  # never got a run
    assert api.delete("/api/sessions/c3").json() == {"failed": []} and len(ended) == 1


def test_what_deleting_a_session_offers_to_tidy_is_asked_afresh(api, monkeypatch):
    """WEB-234: its project's view refreshed by the polling service before the offers are listed."""
    described, fresh = [], {"run_items": []}
    monkeypatch.setattr(plugins, "refresh", lambda project: described.append(project) or fresh)
    monkeypatch.setattr(plugins, "offers", lambda s, said=None: pytest.fail("not the refreshed view") if said is not fresh else [
        {"url": "u3", "ref": "#3", "on_delete": {"ask": "Close #3?"}}, {"url": "u4", "title": "PR 4", "on_delete": {}},
        {"url": "u5", "ref": "#5", "on_delete": {"option": "Close session and PR"}}])
    assert api.get("/api/sessions/c1/cleanup-offers").json() == {"offers": [
        {"url": "u3", "ref": "#3", "title": None, "ask": "Close #3?", "option": None},
        {"url": "u4", "ref": None, "title": "PR 4", "ask": "Tidy up PR 4 too?", "option": None},
        {"url": "u5", "ref": "#5", "title": None, "ask": "Tidy up #5 too?", "option": "Close session and PR"}]}  # PLG-66
    assert described == ["proj"]


def test_a_plugins_command_answers_what_it_printed(api, monkeypatch):
    monkeypatch.setattr(plugins, "plugin_command", lambda *args: {"args": list(args)})
    assert api.get("/api/sessions/c1/plugins/p/commands/list").json() == {"result": {"args": ["proj", "0a1b2c", "p", "list", None]}}
    assert api.get("/api/sessions/c1/plugins/p/commands/diff", params={"arg": "--x y"}).json() == {
        "result": {"args": ["proj", "0a1b2c", "p", "diff", "--x y"]}}
    monkeypatch.setattr(plugins, "plugin_command", lambda *args: None)
    assert api.get("/api/sessions/c1/plugins/p/commands/list").json() == {"result": None}


def test_the_dashboards_state_is_one_call(api, monkeypatch):
    monkeypatch.setattr(roles, "about", lambda there: [{"name": "coder", "label": "Coder"}])
    got = api.get("/api/state").json()
    assert got["groups"] == ["work", "home"]  # an orchestrator may be started for each
    assert got["project_groups"] == {"proj": "home"}  # the start box picks a group, then one of its projects
    assert got["projects"] == ["proj"] and "projects_file" not in got and [s["id"] for s in got["sessions"]] == ["c1"]
    assert got["roles"] == [{"name": "coder", "label": "Coder"}]  # every project's
    assert got["runs"] == []  # no run's record on this machine


def test_the_dashboards_state_lists_the_runs_records(api, monkeypatch):
    """WEB-44, WEB-312: the runs whose records this machine keeps, as the dashboard reads them."""
    run = {"run_id": "0a1b2c", "project": "proj", "group": "", "branch": "feat/x", "own": True, "role": "coder",
           "parent": "", "started": 5.0, "deleted": True}
    monkeypatch.setattr(roles, "about", lambda there: [])
    monkeypatch.setattr(recorded, "listed", lambda recs, of, there: [run])
    assert api.get("/api/state").json()["runs"] == [run]


def test_roles_are_read_written_and_deleted(api, monkeypatch):
    done = []
    shown = {"exists": True, "config": {"coder": {}}, "kernel": {"sections": [], "settings": []}, "agents": [], "plugins": []}
    monkeypatch.setattr(roles, "read_roles", lambda: shown)
    monkeypatch.setattr(roles, "write_role", lambda name, role: done.append(("put", name, role)))
    monkeypatch.setattr(roles, "delete_role", lambda name: done.append(("delete", name)))
    assert api.get("/api/roles").json() == shown
    assert api.put("/api/roles/coder", json={"label": "Coder"}).json() == shown
    assert api.delete("/api/roles/coder").json() == shown
    assert api.put("/api/roles/coder", json=[]).status_code == 400
    assert done == [("put", "coder", {"label": "Coder"}), ("delete", "coder")]


def test_this_machines_settings_are_read_and_written(api, monkeypatch):
    done = []
    shown = {"exists": False, "config": {}, "kernel": {"sections": [], "settings": []}, "agents": [], "plugins": []}
    monkeypatch.setattr(roles, "read_system", lambda: shown)
    monkeypatch.setattr(roles, "write_system", done.append)
    assert api.get("/api/settings").json() == shown
    assert api.put("/api/settings", json={"groups": []}).json() == shown and done == [{"groups": []}]


def test_WEB_335_the_server_says_the_commit_it_runs_and_the_commands_that_update_it(api, monkeypatch):
    monkeypatch.setattr(system, "RUNS", "0123456789ab")
    assert api.get("/api/server").json() == {"commit": "0123456789ab", "update": ["git pull", "./install.sh"]}


def test_WEB_335_the_command_that_updates_it_has_the_flags_it_was_installed_with_as_a_shell_takes_them(api, monkeypatch):
    import shlex
    monkeypatch.setattr(system, "UPDATE", ["git pull", "./install.sh"])
    flags = [["--bind", "vpn.box"], ["--mount", "/home/me/files of $a project's"], ["--skip", "a-driver"]]
    system.installed_with(flags)
    pull, command = api.get("/api/server").json()["update"]
    assert pull == "git pull" and shlex.split(command) == ["./install.sh", *(word for one in flags for word in one)]
    system.installed_with([["--sign-in", "box.example.com"], ["--env", "HTTPS_PROXY"]])
    _, beside, command = api.get("/api/server").json()["update"]
    assert beside == "# with OAUTH2_PROXY_CLIENT_ID, OAUTH2_PROXY_CLIENT_SECRET, OAUTH2_PROXY_COOKIE_SECRET, HTTPS_PROXY set as before" and command == "./install.sh --sign-in box.example.com --env HTTPS_PROXY"


def test_WEB_335_out_of_the_archive_the_newest_is_fetched_and_unpacked_and_installed_out_of(api, monkeypatch, tmp_path):
    """The commands themselves, in a shell, with the archive as CI makes it at another address."""
    import subprocess
    monkeypatch.setattr(system, "UPDATE", [])
    system.installed_with([["--port", "1"]], from_archive="nina")
    bugfix, stacks, newer, *commands, root, install = api.get("/api/server").json()["update"]
    assert (bugfix, stacks, newer) == ("# for a bugfix", "sudo docker compose -f /etc/claude-sandbox/compose.yml up -d", "# for a newer minor or major version")
    assert (root, install) == ("sudo ./install-host.sh --user nina", "./install.sh --port 1") and "/releases/latest/download/" in commands[0] and "git pull" not in commands
    (made := tmp_path / "made/claude-sandbox-0.2.0").mkdir(parents=True)
    (made / "install.sh").write_text("#!/bin/sh\necho \"${PWD##*/} $*\"\n")
    (made / "install.sh").chmod(0o755)
    (at := tmp_path / "at").mkdir()
    subprocess.run(["tar", "-czf", at / "claude-sandbox.tar.gz", "-C", made.parent, made.name], check=True)
    fetched = commands[0].replace(commands[0].split()[-1], (at / "claude-sandbox.tar.gz").as_uri())
    (into := tmp_path / "into").mkdir()
    done = subprocess.run(["sh", "-ec", "\n".join([fetched, *commands[1:], install])], cwd=into, capture_output=True, text=True, timeout=30)
    assert done.stdout == "claude-sandbox-0.2.0 --port 1\n", done.stderr


def test_a_projects_view_is_what_the_page_draws_of_it(api, monkeypatch):
    """WEB-233: the polling service's view, as it last came; nothing is run for it."""
    item = {"url": "https://x/pr/1", "title": "PR 1"}
    monkeypatch.setattr(plugins, "refresh", lambda *_: pytest.fail("refreshed"))
    monkeypatch.setattr(plugins, "view", lambda name: {
        "lists": [{"title": "PRs", "items": [item]}], "notes": [], "agent": "an-agent", "plugins": ["a-plugin"],
        "run_items": [], "live": ["/f"], "commands": {"x": {"y": ["rm", "-rf"]}}, "on_status": {}})
    got = api.get("/api/projects/proj").json()
    assert got == {"lists": [{"title": "PRs", "items": [item]}], "notes": [], "agent": "an-agent", "plugins": ["a-plugin"], "run_items": []}
    assert api.get("/api/projects/etc").status_code == api.get("/api/projects/%2Fetc").status_code == 404


def test_a_projects_view_says_how_each_sources_last_call_went(api, monkeypatch):
    """WEB-329, POLL-39: for the start box, why a source named `branches` failed."""
    sources = [{"plugin": "a-plugin", "source": "branches", "last_call": "failed", "error": "HTTP 502"},
               {"plugin": "a-plugin", "source": "pulls", "last_call": "succeeded"},
               {"plugin": "a-plugin", "source": "issues", "last_call": "not yet"}]
    monkeypatch.setattr(plugins, "view", lambda name: plugins.drawable({"lists": [], "notes": [], "sources": sources}))
    assert api.get("/api/projects/proj").json()["sources"] == sources


def test_the_groups_are_read_added_and_deleted(api, monkeypatch):
    done = []
    listed = [{"name": "work", "projects": ["proj"]}]
    monkeypatch.setattr(roles, "read_groups", lambda: listed)
    monkeypatch.setattr(roles, "add_group", lambda name: done.append(("add", name)))
    monkeypatch.setattr(roles, "delete_group", lambda name: done.append(("delete", name)))
    assert api.get("/api/groups").json() == {"groups": listed}
    got = api.post("/api/groups", json={"name": "home"})
    assert (got.status_code, got.json()) == (201, {"groups": listed})
    assert api.delete("/api/groups/home").json() == {"groups": listed}
    assert done == [("add", "home"), ("delete", "home")]


def test_projects_are_listed_added_and_deleted(api, monkeypatch):
    done = []
    monkeypatch.setattr(projects, "add_project", lambda name, repo, group: done.append(("add", name, repo, group)))
    monkeypatch.setattr(projects, "delete_project", lambda name: done.append(("delete", name)))
    assert api.get("/api/projects").json() == {"projects": ["proj"]}
    assert api.post("/api/projects", json={"name": "new"}).status_code == 400  # a project is part of a group
    got = api.post("/api/projects", json={"name": "new", "group": "work"})
    assert (got.status_code, got.json()) == (201, {"name": "new"})
    assert api.delete("/api/projects/proj").json() == {}
    assert api.delete("/api/projects/new").status_code == 404  # not a configured one
    assert done == [("add", "new", None, "work"), ("delete", "proj")]


def test_a_projects_config_is_read_and_saved(api, monkeypatch):
    saved = []
    config = {"exists": True, "config": {"repo": "/r"}, "kernel": {"sections": [], "settings": []}, "agents": [], "plugins": []}
    monkeypatch.setattr(projects, "read_config", lambda name: config)
    monkeypatch.setattr(projects, "write_config", lambda name, c: saved.append((name, c)))
    assert api.get("/api/projects/proj/config").json() == config
    assert api.put("/api/projects/proj/config", json={"repo": "/s"}).json() == config and saved == [("proj", {"repo": "/s"})]
    assert api.put("/api/projects/proj/config", json=[]).status_code == 400
    assert api.post("/api/projects/proj/config", json={}).status_code == 405
    assert api.put("/api/projects/etc/config", json={}).status_code == api.get("/api/projects/etc/config").status_code == 404


def test_authentications_and_their_files_are_read_saved_and_deleted(api, monkeypatch):
    done = []
    shown = {"config": {}, "files": {}, "types": {}}
    monkeypatch.setattr(authentications, "read_auth", lambda: shown)
    monkeypatch.setattr(authentications, "write_auth", lambda entries: done.append(entries))
    monkeypatch.setattr(authentications, "put_auth_file", lambda name, field, data: done.append((name, field, data)) or {"exists": data is not None, "file": None})
    assert api.get("/api/auth").json() == shown
    assert api.put("/api/auth", json={"x": {"type": "api-key"}}).json() == shown
    assert api.put("/api/auth/coder/files/privateKeyFile", content=b"\x00key").json() == {"exists": True, "file": None}
    assert api.delete("/api/auth/coder/files/privateKeyFile").json() == {"exists": False, "file": None}
    assert done == [{"x": {"type": "api-key"}}, ("coder", "privateKeyFile", b"\x00key"), ("coder", "privateKeyFile", None)]


def test_an_agents_sign_in_is_started_by_a_post_for_its_link_then_its_code(api, monkeypatch):
    codes = []
    monkeypatch.setattr(signin, "sign_in", lambda agent: iter([{"link": f"https://an-agent.com/{agent}"}]))
    monkeypatch.setattr(signin, "sign_in_code", lambda agent, code: codes.append((agent, code)) or "")
    monkeypatch.setattr(signin, "signed_in", lambda agent: agent == "a")
    assert api.post("/api/agents/a/sign-in/start").json() == {"url": "https://an-agent.com/a"}
    assert api.post("/api/agents/a/sign-in", json={"code": "c"}).json() == {"warning": ""} and codes == [("a", "c")]
    monkeypatch.setattr(signin, "sign_in_code", lambda agent, code: "a: the after-sign-in hook failed: x")
    assert api.post("/api/agents/a/sign-in", json={"code": "c"}).json() == {"warning": "a: the after-sign-in hook failed: x"}
    assert api.get("/api/agents/a/sign-in-status").json() == {"signedIn": True}


def test_WEB_344_a_sign_in_that_shows_a_code_hands_it_over_with_the_link_and_says_when_it_is_through(api, monkeypatch):
    monkeypatch.setattr(signin, "sign_in", lambda agent: iter([{"link": "https://a.com", "code": "AB-CD"}, {"signed_in": ""}]))
    assert [json.loads(line) for line in api.post("/api/agents/a/sign-in/start").text.splitlines()] == [{"url": "https://a.com", "code": "AB-CD"}, {"warning": ""}]


def test_WEB_47_which_agents_have_a_sign_in_and_are_run_on_their_login(api, monkeypatch):
    its = [{"name": "a", "code": "shown", "used": True}]
    monkeypatch.setattr(signin, "sign_ins", lambda: its)
    assert api.get("/api/sign-ins").json() == {"agents": its}


def test_the_sandboxs_own_identity_at_google_is_shown_registered_changed_and_checked(api, monkeypatch):
    """AUTH-37 to AUTH-46."""
    asked, state = [], {"issuer": "https://0.invalid", "provider": None, "key_sets": [{"keys": []}], "subjects": {"my cloud": None}}
    checked = {"ok": False, "step": "service account", "status": 403, "said": "denied"}
    monkeypatch.setattr(authentications, "google", lambda **what: asked.append(what) or (checked if {"check", "go_over"} & set(what) else state))
    assert api.get("/api/google").json() == api.put("/api/google", json={"provider": "p"}).json() == api.post("/api/google/keys").json() == state
    assert api.post("/api/google/checks", json={"entry": "c"}).json() == api.post("/api/google/change", json={"entry": "c"}).json() == checked
    assert asked == [{}, {"provider": "p"}, {"new_key": True}, {"check": "c"}, {"go_over": "c"}]


def test_WEB_339_a_sign_ins_start_says_what_the_build_prints_a_line_each_and_last_the_link_or_why_there_is_none(api, monkeypatch):
    def steps(*said, then=None):
        yield from said
        if then:
            raise agents.HookFailed(then)
    lines = lambda: [json.loads(line) for line in api.post("/api/agents/a/sign-in/start").text.splitlines()]  # noqa: E731
    monkeypatch.setattr(agents, "sign_in", lambda agent: steps({"building": "Step 1\n"}, {"link": "https://x"}))
    assert lines() == [{"building": "Step 1\n"}, {"url": "https://x"}]
    monkeypatch.setattr(agents, "sign_in", lambda agent: steps({"building": "Step 1\n"}, then="not built"))
    assert lines() == [{"building": "Step 1\n"}, {"error": "not built"}]
    monkeypatch.setattr(agents, "sign_in", lambda agent: steps(then="has no sign-in"))
    refused = api.post("/api/agents/a/sign-in/start")
    assert refused.status_code == 400 and refused.json() == {"error": "has no sign-in"}


def test_no_get_starts_an_agents_sign_in(api, monkeypatch):
    """#86: a GET passes guard() without an Origin, so any page could start one with an <img>."""
    started = []
    monkeypatch.setattr(signin, "sign_in", lambda agent: started.append(agent) or "https://an-agent.com/a")
    for path in ("/api/agents/a/sign-in", "/api/agents/a/sign-in/start"):
        assert api.get(path, follow_redirects=False).status_code == 405
    assert started == []


def test_the_pages_are_the_built_apps_index_or_how_to_build_it(api, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DIST", tmp_path / "dist")
    for page in ("/", "/chat", "/panel", "/page"):
        got = api.get(page)
        assert got.status_code == 503 and got.headers["Content-Type"].startswith("text/plain") and "npm ci && npm run build" in got.text
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist/index.html").write_text("<div id=root>")
    assert api.get("/").text == api.get("/chat").text == api.get("/panel").text == api.get("/page").text == "<div id=root>"
    assert api.get("/chat").headers["Content-Type"].startswith("text/html")
    assert api.get("/session").status_code == 404  # a terminal's page, gone with the terminals


def test_the_api_describes_itself_as_openapi(api):
    spec = api.get("/api/openapi.json").json()
    assert spec["openapi"].startswith("3.")
    assert {"/api/sessions", "/api/sessions/{sid}/messages", "/api/projects/{name}/config", "/api/auth"} <= set(spec["paths"])
    assert "/" not in spec["paths"] and "/chat" not in spec["paths"]  # the pages are not API
    message = spec["components"]["schemas"]["Message"]
    assert message["required"] == ["text"] and "nonce" in message["properties"]


def test_what_a_request_carries_is_handed_on_as_plain_data():
    assert common.dumps(None) is None
    assert common.dumps([m.Upload(name="f", data="AA==")]) == [{"name": "f", "data": "AA=="}]


def test_a_plugins_suggestions_are_its_suggest_commands(api, monkeypatch):
    asked = []
    monkeypatch.setattr(projects, "plugin_suggestions", lambda *a: asked.append(a) or {"names": {}, "error": "why"})
    got = api.post("/api/plugins/a-token-provider/suggestions", json={"group": "work", "value": {"kind": "github-app"}})
    assert got.json() == {"names": {}, "error": "why"}
    assert asked == [("a-token-provider", "work", {"kind": "github-app"})]


def test_an_agents_suggestions_are_its_commands(api, monkeypatch):
    monkeypatch.setattr(signin, "suggestions", lambda agent: {"servers": [agent], "connectors": "not signed in"})
    assert api.get("/api/agents/a/suggestions").json() == {"servers": ["a"], "connectors": "not signed in"}


def test_a_plugins_page_is_served_under_a_policy_that_loads_nothing_from_elsewhere(api, monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "DIST", tmp_path / "dist")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist/index.html").write_text("<div id=root>")
    policy = api.get("/page").headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy and "img-src 'self' data: blob:" in policy
    assert "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com" in policy
    for page in ("/", "/chat", "/panel"):
        assert "Content-Security-Policy" not in api.get(page).headers


def test_the_routes_go_through_the_domain_for_what_the_driver_interface_has():
    """ARCHITECTURE.md, rule 30: api/ → domain/ → infra/; of the driver interface a route has the refusal it answers alone (Die)."""
    found = set()
    for path in Path(api_app.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = [f"{node.module}.{a.name}" for a in node.names] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
            found |= {(path.name, n) for n in names if n.startswith("interfaces")}
    assert found == {("app.py", "interfaces.driver.host.Die")}


@pytest.mark.parametrize("declared", [True, False], ids=["by the length it declares", "as it comes"])
def test_USR_19_an_upload_of_more_than_a_file_may_hold_is_refused_without_being_read_on(api, monkeypatch, declared):
    """640 KiB: one that declares more is not read at all, one that declares nothing (chunked) not past the limit."""
    monkeypatch.setattr(authentications, "put_auth_file", lambda *_: pytest.fail("handed on"))
    scope = {"type": "http", "method": "PUT", "path": "/api/auth/app/files/privateKeyFile", "raw_path": b"", "query_string": b"", "http_version": "1.1", "scheme": "http",
             "headers": [(b"host", b"testserver"), *([(b"content-length", b"10485760")] if declared else [])], "sandbox": Conf({"testserver"}, False)}
    read, said = [], []

    async def receive():
        read.append(1)
        return {"type": "http.request", "body": b"x" * (64 << 10), "more_body": len(read) < 160}

    async def send(message):
        said.append(message)
    asyncio.run(api_app.app(scope, receive, send))
    assert said[0]["status"] == 400 and b"640 KiB" in said[1]["body"]
    assert len(read) == (0 if declared else 11)


def test_WEB_343_a_head_of_a_page_is_its_head_and_in_the_stack_the_web_driver_has_no_page(api, tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<div id=root>")
    monkeypatch.setattr(paths, "DIST", tmp_path)
    for page in ("/", "/chat", "/panel", "/page"):
        got = api.head(page)
        assert (got.status_code, got.text) == (200, "") and got.headers["Content-Type"].startswith("text/html"), page
    api.conf.pages = False
    for page in ("/", "/page", "/assets/app.js"):
        assert api.get(page).status_code == 404 and "root" not in api.get(page).text, page
