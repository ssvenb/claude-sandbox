"""The web server's HTTP, its parts run together: the API's routes (drivers/web/api) on a real server,
the guard, plugin tunnels (front.py, proxy.py), the pages."""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import main
import pytest
from domain import (
    plugins,
    sessions,
    state,
)

from interfaces.driver.host import config, runs
from interfaces.driver.host.settings_job import MASKED
from acceptance import entered
from acceptance.services import ADDRESSES, AGENT, SANDBOX, addresses, host_environment, service_daemon, until, value_of
from acceptance.sign_ins import CODE, Alone, Container
from support import plans
from support.harness import REPO, checkout
from support.standins import A_PLUGIN, A_PROVIDER, AN_AGENT, ANOTHER_PLUGIN, default_agent
from support.web import UI, api_server, configured
from websockets.sync.client import connect

# Authentication types that a plugin of a test's declares: one with a file, one with nothing that must be, one with a secret.
TYPES = {"github-app": {"required": ["appId", "privateKeyFile"], "optional": [], "secrets": []}, "gcp-service-account": {"required": [], "optional": [], "secrets": []},
         "api-key": {"required": ["key"], "optional": [], "secrets": ["key"]}}


def shipped(ui, name, manifest):
    """A plugin of the test's beside the stand-ins in the server's checkout."""
    (ui.root / "plugins" / name).mkdir()
    (ui.root / "plugins" / name / "plugin.json").write_text(json.dumps({"name": name, "title": name, **manifest}))


def test_the_pages_are_one_built_app_and_what_it_loads_is_served_under_its_own_path(ui):
    page = ui("/").read()
    assert b'<div id="root">' in page and ui("/").headers["Content-Type"].startswith("text/html")
    assert ui("/chat").read() == page  # the app picks the page by its path
    assert ui("/session").status == 404  # a terminal's page, gone with the terminals
    assert b"localStorage.getItem('theme')" in page  # the pinned day or night, set before the first paint
    scripts, styles = re.findall(rb'src="(/assets/[^"]+\.js)"', page), re.findall(rb'href="(/assets/[^"]+\.css)"', page)
    assert len(scripts) == 1 and styles
    script = ui(scripts[0].decode())
    assert script.status == 200 and script.headers["Content-Type"].startswith("text/javascript")
    code = script.read()
    assert b"/api/project" in code  # the dashboard; a session's page loads its own part, only where there is one
    assert b"Message to the agent" not in code  # the chat's composer
    [chunk] = [f.name for f in (UI / "dist/assets").glob("*.js") if b"Message to the agent" in f.read_bytes()]
    got = ui(f"/assets/{chunk}")
    assert got.status == 200 and got.headers["Content-Type"].startswith("text/javascript") and chunk.encode() in code
    assert not [f for f in (UI / "dist/assets").glob("*.js") if b"xterm" in f.read_bytes()]  # no terminal's xterm.js
    for style in styles:
        got = ui(style.decode())
        assert got.status == 200 and got.headers["Content-Type"].startswith("text/css")


@pytest.mark.parametrize("path", ["/assets/../../server.py", "/%2e%2e/server.py", "/package.json"])
def test_only_what_the_build_made_for_the_pages_is_served(ui, path):
    assert ui(path).status == 404


def test_a_plugins_websocket_passes_the_tunnel_as_it_came(tmp_path, monkeypatch):
    """An editor in the browser lives on its WebSocket: through the tunnel it reaches the plugin's server
    with the browser's Host, path and subprotocol, both ways; another site's page is refused."""
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect as ws
    from websockets.sync.server import serve

    def echo(conn):
        conn.send(json.dumps({"host": conn.request.headers["Host"], "path": conn.request.path, "secret": conn.request.headers["X-Claude-Sandbox-Page"]}))
        for message in conn:
            conn.send(message)
    plugin = serve(echo, "127.0.0.1", 0, subprotocols=["vscode"])
    host, at = plugin.socket.getsockname()
    threading.Thread(target=plugin.serve_forever, daemon=True).start()
    monkeypatch.setattr(plugins, "plugin_server", lambda name, run_id: {"host": host, "port": at, "secret": "s3cret"})
    call = api_server(tmp_path, monkeypatch)
    port = call.server.server_address[1]
    try:
        with ws(f"ws://127.0.0.1:{port}/plugins/a-plugin/0a1b2c/ws?t=1", subprotocols=["vscode"],
                origin=f"http://127.0.0.1:{port}") as c:
            assert json.loads(c.recv(timeout=5)) == {"host": f"127.0.0.1:{port}", "path": "/plugins/a-plugin/0a1b2c/ws?t=1", "secret": "s3cret"}
            assert c.subprotocol == "vscode"
            c.send("text")
            c.send(b"\x00bytes")
            assert (c.recv(timeout=5), c.recv(timeout=5)) == ("text", b"\x00bytes")
        with pytest.raises(InvalidStatus):  # another site's page
            ws(f"ws://127.0.0.1:{port}/plugins/a-plugin/0a1b2c/ws", origin="http://evil.example")
    finally:
        call.server.shutdown()
        plugin.shutdown()


def test_the_page_gets_the_projects_view_from_the_polling_service(ui):
    """WEB-232, WEB-233: the server wants the project from the polling service, which has the project's plugins'
    sources run; the page gets its view."""
    said = ui.viewed()
    # No plugin has anything to list, but the view is the polling service's own.
    assert said["lists"] == [] and said["agent"] == AN_AGENT and A_PLUGIN in said["plugins"]
    assert ui("/api/projects/etc").status == ui("/api/projects/%2Fetc").status == 404  # not a configured project


def kept(ui, what):
    """What the sandbox service keeps under this name, or the credentials service of the authentications, asked past the server."""
    return entered.ok((entered.authentications if what == "auth" else entered.settings)(ui.tmp, read=what))


def test_a_projects_settings_are_read_and_saved_where_the_sandbox_service_keeps_them(ui):
    put = lambda config, **headers: ui(f"/api/projects/{ui.project}/config", json.dumps(config).encode(),  # noqa: E731
                                       "PUT", **headers)
    got = json.load(ui(f"/api/projects/{ui.project}/config"))
    assert (got["exists"], got["config"]) == (True, {"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {A_PLUGIN: {"enabled": True}}})
    its = next(p for p in got["plugins"] if p["name"] == A_PLUGIN)  # every plugin, as its manifest says
    assert "defaultEnabled" not in its and its["description"]
    assert [(s["key"], s["scope"]) for s in its["settings"]][:2] == [("careful", "project"), ("command", "project")]
    assert next(p for p in got["plugins"] if p["name"] == A_PROVIDER)["scope"] == "project"
    assert any(s["key"] == "agent" and s["scope"] == "group" for s in got["kernel"]["settings"])  # and the sandbox's own
    agent = next(a for a in got["agents"] if a["name"] == AN_AGENT)
    assert any(s["key"] == "env" and s["scope"] == "profile" for s in agent["settings"])
    assert agent["takes"] == ["model", "effort"] and not any(s["key"] in ("model", "effort") for s in agent["settings"])
    assert {s["key"]: s["scope"] for s in got["kernel"]["settings"] if s.get("agentTakes")} == {"model": "role", "effort": "role"}

    config = {"group": "work", "repo": "https://github.com/o/r",
              "plugins": {A_PLUGIN: {"enabled": True, "careful": False, "command": "make"}, ANOTHER_PLUGIN: {"enabled": True}},
              "mine": [1]}  # whatever else it holds is the page's to keep
    saved = json.load(put(config))
    assert saved["exists"] and saved["config"] == config == kept(ui, "project:proj") and list(kept(ui, "projects")) == ["proj"]

    # What the sandbox, its agents and its plugins declare is checked against its type, wherever its owner
    # keeps it; and a role's settings (its authentication methods, its git identity) or a setting of this
    # machine is not a project's.
    for bad in ({"plugins": {A_PLUGIN: {"careful": "yes"}}}, {"plugins": {A_PLUGIN: {"command": 1}}},
                {"plugins": {A_PLUGIN: {"command": "make", "port": "80"}}}, {"plugins": {A_PLUGIN: {"names": "one"}}},
                {"plugins": {A_PLUGIN: {"command": ["make"]}}}, {"plugins": {A_PLUGIN: {"port": 70000}}},
                {"plugins": {A_PROVIDER: {"tokens": []}}}, {"plugins": {A_PLUGIN: {"roleNote": "Bot"}}}, {"plugins": {A_PLUGIN: {"groupNote": "Bot"}}},
                {"plugins": {A_PROVIDER: {"enabled": True}}},  # no switch: its settings run it
                {"agents": {AN_AGENT: {"greeting": "hi"}}},
                {"agent": AN_AGENT}, {"agentVersion": "1"}, {"agents": {AN_AGENT: {"env": {"A": "1"}}}},  # CFG-18: a group's, a profile's
                {"effort": "high"}, {"model": "large"}, {"orchestrates": True},  # a role's (SET-57, SET-77)
                {"branchPrefix": "bot"},  # a group's (SET-23)
                {"briefing": "B"}, {"group": "nobody"}, {"group": None}):
        assert put({"group": "work", **bad}).status == 400
    assert kept(ui, "project:proj") == config  # none of them touched it


def test_roles_are_made_and_every_project_may_be_started_as_each(ui):
    role = lambda name, body=None, method="PUT": ui(f"/api/roles/{name}", None if body is None else json.dumps(body).encode(), method)  # noqa: E731
    got = json.load(role("coder", {"label": "Coder", "briefing": "Code.", "groupSettings": {"work": {}}}))
    assert list(got["config"]) == ["coder"]
    assert role("coder", {"repo": "u"}).status == role("coder", {"agent": AN_AGENT}).status == 400  # a project's key
    assert role("coder", {"groupSettings": {"play": {}}}).status == 400  # no such group
    assert role("coder", {"groupSettings": {"work": {"plugins": {A_PLUGIN: {"command": "make"}}}}}).status == 400  # the project's
    assert role("coder", {"groupSettings": {"work": {"branchPrefix": "coder"}}}).status == 400  # the group's (SET-23)
    json.load(role("reviewer", {}))
    state = json.load(ui("/api/state"))
    assert state["roles"] == [{"name": "coder", "label": "Coder", "orchestrates": []}, {"name": "reviewer", "orchestrates": []}]
    shipped(ui, "with-role", {"scope": "group", "settings": [{"key": "ownRole", "scope": "system", "type": "role"}]})
    # WEB-185: a plugin's setting that names a role, this machine's: one roles.json holds, else refused naming it.
    resolve = lambda r: ui("/api/settings", json.dumps({"groups": ["work", "home"], "plugins": {"with-role": {"ownRole": r}}}).encode(), "PUT")  # noqa: E731
    assert json.load(resolve("reviewer"))["config"]["plugins"] == {"with-role": {"ownRole": "reviewer"}}
    refused = resolve("ghost")
    assert refused.status == 400 and "no role 'ghost'" in refused.read().decode()
    assert role("coder", method="DELETE").status == 200 and role("coder", method="DELETE").status == 404

    settings = lambda body: ui("/api/settings", json.dumps(body).encode(), "PUT")  # noqa: E731
    machine = json.load(settings({"groups": ["work", "home"], "agents": {AN_AGENT: {"greeting": "hi"}}}))
    assert machine["config"] == {"groups": ["work", "home"], "agents": {AN_AGENT: {"greeting": "hi"}}}
    assert settings({"agent": AN_AGENT}).status == 400
    assert settings({"groups": ["home"]}).status == 409  # the project is still in "work"

    # The groups, each with its projects: one is added and deleted at once.
    group = lambda name, method="POST": ui("/api/groups" + ("" if method == "POST" else "/" + name),  # noqa: E731
                                           json.dumps({"name": name}).encode() if method == "POST" else None, method)
    assert json.load(group("play"))["groups"] == [{"name": "work", "agent": AN_AGENT, "projects": [ui.project]},
                                                   {"name": "home", "agent": default_agent(), "projects": []},
                                                   {"name": "play", "agent": default_agent(), "projects": []}]
    assert group("play").status == 409
    assert group("work", "DELETE").status == 409  # the project is in it
    assert [g["name"] for g in json.load(group("play", "DELETE"))["groups"]] == ["work", "home"]

    # A group's own settings: who works on the repo, for every project of it whatever its role.
    own = {"groupNote": "Coder"}
    settings_of = lambda name, body=None: ui(f"/api/groups/{name}", None if body is None else json.dumps(body).encode(),  # noqa: E731
                                             None if body is None else "PUT")
    assert json.load(settings_of("work"))["config"] == {"agent": AN_AGENT}  # the fixture's
    got = json.load(settings_of("work", {"branchPrefix": "coder", "plugins": {A_PLUGIN: own}}))
    assert got["config"]["plugins"][A_PLUGIN] == own
    assert got["config"]["branchPrefix"] == "coder"  # the sandbox's own, the group's (SET-23)
    assert json.load(settings_of("home"))["config"] == {}
    assert settings_of("work", {"plugins": {A_PLUGIN: {"command": "make"}}}).status == 400  # the project's
    assert settings_of("work", {"plugins": {A_PROVIDER: {"tokens": []}}}).status == 400  # a role's
    assert settings_of("play").status == settings_of("play", {}).status == 404
    assert kept(ui, "group:work")["plugins"][A_PLUGIN] == own


def test_a_groups_models_are_listed_with_its_credential_which_never_reaches_the_page(ui):
    """WEB-187..WEB-189: what the group's agent's own program lists with its profile's credential; a group whose agent has none says why."""
    config = ui.tmp / ".config/claude-sandbox"
    (config / "auth.json").write_text(json.dumps({"mine": {"type": "an-agent-token", "token": "s3cret-t0ken"}}))
    (config / "settings.json").write_text(json.dumps({"groups": ["work", "listed"], "agents": {AN_AGENT: {"profiles": [{"name": "p", "auth": "mine"}]}}}))
    (config / "groups/listed.json").write_text(json.dumps({"agent": AN_AGENT, "agentProfile": "p"}))
    entered.enter(ui.tmp, config)
    got = ui("/api/groups/listed/models").read().decode()
    assert json.loads(got) == {"agent": AN_AGENT, "models": [{"id": "large", "name": "Large"}, {"id": "small", "name": "Small"}]} and "s3cret" not in got
    without = json.load(ui("/api/groups/work/models"))
    assert without["agent"] == AN_AGENT and "no token to list them with" in without["error"] and "models" not in without
    assert ui("/api/groups/gone/models").status == 404


def test_a_plugins_list_of_kinds_takes_one_entry_per_kind_of_its_kind(ui):
    """A role's tokens for a group, checked as run.sh would: a kind each, of an authentication of that kind."""
    kinds = list(TYPES)[:2]
    shipped(ui, "keeper", {"authTypes": TYPES, "enabledBy": "settings", "settings": [{"key": "tokens", "scope": "role", "type": "list", "items": {"type": "object", "title": "kind", "fields": [
        {"key": "kind", "type": "enum", "choices": kinds, "required": True}, {"key": "auth", "type": "auth", "auth": kinds, "required": True}]},
        "kinds": {kind: {"env": f"KEEPER_{n}", "fills": {}} for n, kind in enumerate(kinds)}}]})
    saved = ui("/api/auth", json.dumps({"coder": {"type": "github-app", "appId": "1"}, "data": {"type": "gcp-service-account", "serviceAccount": "a@b"}}).encode(), "PUT")
    assert saved.status == 200, saved.read()
    put = lambda tokens: ui("/api/roles/coder", json.dumps(  # noqa: E731
        {"groupSettings": {"work": {"plugins": {"keeper": {"tokens": tokens}}}}}).encode(), "PUT")  # noqa: E731
    got = json.load(ui("/api/roles"))
    [tokens] = [s for s in next(p for p in got["plugins"] if p["name"] == "keeper")["settings"] if s["key"] == "tokens"]
    assert tokens["kinds"] == ["github-app", "gcp-service-account"] and tokens["scope"] == "role"  # their names: the variables are run.sh's
    good = [{"kind": "github-app", "auth": "coder"}, {"kind": "gcp-service-account", "auth": "data"}]
    assert put(good).status == 200 and kept(ui, "roles")["coder"]["groupSettings"]["work"]["plugins"]["keeper"] == {"tokens": good}
    for bad, says in (([{"kind": "github-app", "auth": "data"}], "'data' is a gcp-service-account, not a github-app"),
                      ([{"kind": "github-app", "auth": "coder"}, {"kind": "github-app", "auth": "coder"}], "one of each kind"),
                      ([{"kind": "github-app"}], "auth is required")):
        refused = put(bad)
        assert refused.status == 400 and says in json.load(refused)["error"], bad


def test_projects_are_added_and_deleted_and_authentications_saved_readable_by_you_alone(ui):
    post = lambda path, body, method=None: ui(path, json.dumps(body).encode(), method)  # noqa: E731
    new = "https://github.com/o/new"
    assert post("/api/projects", {"name": "new", "repo": new}).status == 400  # in no group
    assert post("/api/projects", {"name": "new", "repo": "~/code/new", "group": "work"}).status == 400  # a git URL alone
    assert post("/api/projects", {"name": "new", "repo": new, "group": "work"}).status == 201
    assert kept(ui, "project:new") == {"group": "work", "repo": new}
    assert json.load(ui("/api/state"))["projects"] == ["new", ui.project]
    assert json.load(ui("/api/state"))["project_groups"]["new"] == "work"
    assert json.load(ui("/api/projects"))["projects"] == ["new", ui.project]
    assert post("/api/projects", {"name": "new", "repo": new, "group": "work"}).status == 409  # there is one of that name
    assert ui("/api/projects/new", method="DELETE").status == 200
    assert json.load(ui("/api/state"))["projects"] == [ui.project]

    shipped(ui, "keeper", {"authTypes": TYPES})
    got = json.load(ui("/api/auth"))
    assert (got["config"], got["files"]) == ({}, {})
    entries = {"coder": {"type": "github-app", "appId": "1"}, "openai": {"type": "api-key", "key": "sk"}}
    masked = {"coder": entries["coder"], "openai": {"type": "api-key", "key": MASKED}}
    # A path is not saved: a file has its one place, however the entry was sent.
    sent = {**entries, "coder": {**entries["coder"], "privateKeyFile": "~/k.pem"}}
    assert json.load(post("/api/auth", sent, "PUT"))["config"] == masked  # a secret is never sent back
    port = entered.store(ui.tmp, "credentials")
    held = lambda: port.ask("record.get", {"collection": "authentications", "key": ["authentications"]})["value"]  # noqa: E731
    assert held() == entries and json.load(ui("/api/auth"))["config"] == masked
    assert post("/api/auth", masked, "PUT").status == 200  # left as shown: the saved key stays
    assert held() == entries
    assert post("/api/auth", {"renamed": masked["openai"]}, "PUT").status == 400  # none saved under that name
    assert held() == entries

    # A file is uploaded to its place under the entry's name; and deleted.
    upload = lambda where, data: ui(f"/api/auth/{where}", data, "PUT")  # noqa: E731
    key = lambda: port.ask("blob.get", {"collection": "authentication-files", "key": ["coder", "privateKeyFile"]})  # noqa: E731
    got = json.load(upload("coder/files/privateKeyFile", b"-----BEGIN KEY-----\n"))
    told = {"kind": "Key", "size": 20, "modified": got["file"]["modified"]}  # what it is, never its bytes
    assert got == {"exists": True, "file": told} and key() == b"-----BEGIN KEY-----\n"
    assert {p.stat().st_mode & 0o777 for p in (ui.tmp / ".local/state/claude-sandbox/credentials").rglob("*") if p.is_file()} <= {0o600}, "SEC-93"
    assert json.load(ui("/api/auth"))["files"] == {"coder": {"privateKeyFile": told}}
    assert upload("coder/files/privateKeyFile", b"").status == 400
    assert json.load(ui("/api/auth/coder/files/privateKeyFile", method="DELETE"))["exists"] is False
    assert key() is None and json.load(ui("/api/auth"))["files"] == {}


def events_at(base, sid):
    """Where a page opens the WebSocket of a session's events."""
    return f"{base.replace('http', 'ws', 1)}/api/sessions/{sid}/events"


def test_WEB_347_an_open_websocket_is_pinged_while_nothing_happens_though_none_is_answered(chat, tmp_path, monkeypatch):
    """The page's answers may wait behind a long snapshot on a slow line: the WebSocket goes on, and so do the pings."""
    configured(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(chat.daemon.home))
    monkeypatch.setattr(main, "PING", 0.2)
    server = main.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    try:
        with socket.create_connection((host, port), 5) as page:
            page.sendall(f"GET /api/sessions/{chat().id}/events HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n".encode())
            heard = b""
            while heard.count(b"\x89\x04") < 4:  # a ping, with four bytes of its own
                got = page.recv(1 << 16)
                assert got, "it was closed"
                heard += got
    finally:
        server.shutdown()


def test_a_session_outlives_its_tabs_until_stopped_or_deleted(tmp_path, monkeypatch, session_daemon):
    (tmp_path / "run").write_text("exec sleep 30\n")
    monkeypatch.setattr(runs, "command", lambda: ["/bin/sh", str(tmp_path / "run")])  # what a session's process is, whatever it is handed
    plans.stand_in(monkeypatch)  # of no project there is
    configured(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(session_daemon.home))  # whose sandbox service keeps the runs' records
    agents = service_daemon(session_daemon.home, AGENT)  # which a run deleted for good is forgotten by (AGS-12)
    server = main.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    post = lambda path, method="POST": urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        base + path, b"", headers={"Origin": base}, method=method), timeout=30)  # a deletion is answered once a job of the agent service's has run
    # As the session daemon has them: the server only mirrors what it is told of them.
    stopped = session_daemon.of(sessions.start(str(tmp_path), "resume", "0a1b2c"))
    deleted = session_daemon.of(sessions.start(str(tmp_path), "resume", "3d4e5f"))
    try:
        assert until(lambda: stopped.held and deleted.held, 20)  # both run: one deleted before is forgotten at once, its end heard of by nobody
        with connect(events_at(base, stopped.id), origin=base) as events:
            assert json.loads(events.recv(timeout=5))["type"] == "snapshot" and stopped.listeners
        assert until(lambda: not stopped.listeners, 15)  # the closed tab is let go
        assert stopped.exit is None  # the session runs on

        post(f"/api/sessions/{stopped.id}/stop")
        post(f"/api/sessions/{deleted.id}", "DELETE")  # still running: stopped first
        assert until(lambda: None not in (stopped.exit, deleted.exit) and not deleted.dir.exists(), 20)
        assert not [c for c in session_daemon.docker.calls() if any("sandbox-0a1b2c" == word or "sandbox-3d4e5f" == word for word in c)]  # no container goes by its name (INST-147)
        assert list(state.sessions) == [stopped.id]  # the stopped one stays listed, to read and resume
        assert not deleted.dir.exists()  # what it held let go of once it had ended
    finally:
        stopped.stop()
        deleted.stop()
        server.shutdown()
        agents.stop()
        state.sessions.clear()


def test_a_chat_streams_its_events_and_takes_answers_interrupts_and_picks(chat, tmp_path, monkeypatch, request):
    configured(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(chat.daemon.home))  # whose sandbox service keeps the runs' records
    server = main.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body=None, origin=base, method="POST"):
        req = urllib.request.Request(base + path, json.dumps(body or {}).encode(), method=method,
                                     headers={"Origin": origin, "Content-Type": "application/json"})
        try:
            return urllib.request.urlopen(req, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code
    try:
        s = json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/sessions", json.dumps(
            {"project": "proj", "kind": "run"}).encode(), {"Content-Type": "application/json"})))
        assert s["status"] == "starting" and "ui" not in s  # every session is a chat
        assert json.load(urllib.request.urlopen(f"{base}/api/sessions/{s['id']}"))["id"] == s["id"]
        assert [x["id"] for x in json.load(urllib.request.urlopen(f"{base}/api/sessions"))["sessions"]] == [s["id"]]
        live = state.sessions[s["id"]]
        page = connect(events_at(base, s["id"]), origin=base, max_size=None)
        events = page.__enter__()
        request.addfinalizer(lambda: page.__exit__(None, None, None))

        def read(until):
            while not until(event := json.loads(events.recv(timeout=10))):
                pass
            return event
        assert read(lambda e: True)["type"] == "snapshot"  # the page starts from the whole session
        assert read(lambda e: e["type"] == "ready")["effort"] == "medium"
        assert post(f"/api/sessions/{s['id']}/messages", {"text": "ask me"}) == 200
        asked = read(lambda e: e["type"] == "ask")
        assert read(lambda e: e["type"] == "status")["state"] == "question"
        assert post(f"/api/sessions/{s['id']}/questions/{asked['id']}/answer", {"answers": {"Which database?": "SQLite"}}) == 200
        assert read(lambda e: e["type"] == "text" and e["id"] == "a1")["text"] == "Going with **SQLite**."
        with chat.daemon.all.lock:  # the answer is kept with its question, for a page opened later
            assert [(e["answers"], e.get("done")) for e in chat.real(live).events if e["type"] == "ask"] == [
                ({"Which database?": "SQLite"}, True)]
        read(lambda e: e["type"] == "status" and e["state"] == "idle")

        assert post(f"/api/sessions/{s['id']}/messages", {"text": "a long one"}) == 200
        read(lambda e: e["type"] == "tool" and e["name"] == "Bash")
        sessions.sync()  # as a running server follows the daemon (restore())
        assert live.json({})["activity"] == "Bash: Wait a long time"
        assert post(f"/api/sessions/{s['id']}/interrupt") == 200
        assert read(lambda e: e["type"] == "result" and e["id"] == "b2")["error"] is True
        # A pick in the composer (WEB-216): the agent takes it, the run keeps it for its resumption
        # (SET-75), roles.json is left alone (WEB-217); one the agent did not list is refused (WEB-218).
        assert post(f"/api/sessions/{s['id']}/model", {"id": "opus"}, method="PUT") == 200
        assert read(lambda e: e["type"] == "model")["id"] == "opus"
        assert post(f"/api/sessions/{s['id']}/effort", {"level": "high"}, method="PUT") == 200
        assert read(lambda e: e["type"] == "effort")["level"] == "high"
        assert post(f"/api/sessions/{s['id']}/model", {"id": "gpt-5"}, method="PUT") == 400
        assert post(f"/api/sessions/{s['id']}/effort", {"level": "ultra"}, method="PUT") == 400
        assert config.read_picked(dict(os.environ), live.run_id) == {"model": "opus", "effort": "high"}
        with chat.daemon.all.lock:
            assert (chat.real(live).info["model"], chat.real(live).info["effort"]) == ("opus", "high")

        assert post(f"/api/sessions/{s['id']}/messages", {"text": "  "}) == 400  # not a message
        assert post(f"/api/sessions/{s['id']}/messages", {"text": "x"}, "http://evil.example") == 403  # nor another site's page
    finally:
        live.stop()
        chat.until(live, lambda s: s.exit is not None)
        server.shutdown()


def test_an_agents_sign_in_over_http_gives_its_link_and_takes_its_code_once(signing_agent, tmp_path, monkeypatch, request):
    """AGS-11: the agent service of this HOME has the stack's executor run it, from a checkout whose agents are the test's."""
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    call = api_server(tmp_path, monkeypatch)
    made = checkout(tmp_path / "checkout", agents_dir=tmp_path / "agents")
    with socket.create_server(("127.0.0.1", 0)) as s:  # the server's own sandbox service has the address there is
        ports = {name: at[1] for name, at in addresses(os.environ[ADDRESSES]).items()} | {"sandbox": s.getsockname()[1]}
    monkeypatch.setenv(ADDRESSES, value_of(ports))
    Path(os.environ["HOME"], ".a").mkdir()  # the agent's config directory, which install.sh makes where it is missing (USR-20)
    request.addfinalizer(Alone(os.environ["HOME"], Container("https://example.com/x?a=1")).__enter__().__exit__)  # it plays the sign-in's container
    request.addfinalizer(service_daemon(os.environ["HOME"], AGENT, root=made.root).stop)
    try:
        assert call("GET", "/api/agents/a/sign-in")[0] == 405  # no GET starts one: an <img> could
        assert call("POST", "/api/agents/a/sign-in/start")[:2] == (200, {"url": "https://example.com/x?a=1"})
        assert call("POST", "/api/agents/a/sign-in", {"code": CODE})[:2] == (200, {"warning": ""})
        assert call("POST", "/api/agents/a/sign-in", {"code": "good"})[:2] == (409, {"error": "no sign-in under way: start it again"})
        assert call("GET", "/api/agents/a/sign-in-status")[:2] == (200, {"signedIn": True})  # it declares no check: whether a login is kept
        manifest = json.loads((tmp_path / "agents/a/agent.json").read_text())
        (made.agents / "a/agent.json").write_text(json.dumps({**manifest, "signedIn": ["prog", "status"]}))
        assert call("GET", "/api/agents/a/sign-in-status")[:2] == (200, {"signedIn": True})
    finally:
        call.server.shutdown()


def test_the_server_refuses_to_listen_off_loopback_without_a_login(tmp_path, own_services, request):
    cmd = [sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--bind", "0.0.0.0"]
    env = {**os.environ, "HOME": str(tmp_path), "SANDBOX_SETTINGS_DIR": str(tmp_path)}
    host_environment(tmp_path, env)
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env)
    request.addfinalizer(service_daemon(tmp_path, SANDBOX, env).stop)  # its sessions are asked for as it starts
    assert done.returncode == 2 and "./install.sh --sign-in" in done.stderr and "--insecure-no-login" in done.stderr
    proc = subprocess.Popen([*cmd, "--insecure-no-login"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert proc.stdout.readline().startswith("Sandboxes: http://127.0.0.1:")  # it starts
        assert "no login" in proc.stdout.readline()
    finally:
        proc.terminate()
        proc.wait(10)


# --- the server's start: the host services' environment file (INST-90, INST-91, INST-94) --------

@pytest.mark.parametrize("unsafe", ["missing", "link", "writable"])
def test_the_server_refuses_to_start_without_a_safe_environment_file_naming_it(tmp_path, unsafe):
    file = tmp_path / ".config/claude-sandbox/environment"
    if unsafe != "missing":
        real = host_environment(tmp_path / "elsewhere", os.environ)
        file.parent.mkdir(parents=True)
        if unsafe == "link":
            file.symlink_to(real)
        else:
            file.write_text(real.read_text())
            file.chmod(0o646)
    done = subprocess.run([sys.executable, REPO / "drivers/web/main.py", "--port", "0"],
                          capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                          env={**os.environ, "HOME": str(tmp_path)})
    assert done.returncode == 1 and done.stdout == ""
    assert f" ERROR web UI server: cannot start: {file}" in done.stderr and "./install.sh" in done.stderr  # LOG-17
