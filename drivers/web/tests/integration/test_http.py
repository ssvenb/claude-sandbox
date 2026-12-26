"""The web server's HTTP, its parts run together: the API's routes (drivers/web/api) on a real server,
the guard, plugin tunnels (front.py, proxy.py), the pages, serve-oauth.py."""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import main
import pytest
from api import chat as chat_api
from domain import (
    authentications,
    plugins,
    sessions,
    state,
)

from interfaces.driver.host import config
from interfaces.driver.host import sessions as held
from acceptance.services import AGENT, SANDBOX, close_run, host_environment, service_daemon, until
from acceptance import real_docker
from support import plans
from support.harness import REPO, checkout
from support.harness import load
from support.records import put_beside
import docker_beside  # tests/stubs
from support.web import FAKE_DOCKER, UI, api_server, configured, vscode_engine


vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")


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


def test_a_runs_plugin_server_starts_on_first_use_behind_the_guarded_tunnel_and_ends_with_the_run(ui):
    vscode = "/plugins/vs-code/0a1b2c/"  # vs-code serves VS Code, one for each run
    ui.viewed()  # the project's plugins listed: vs-code's server declared then, or a moment later
    docker = ui.tmp / "bin/docker"
    real_docker.needed()  # VS Code's container is a small real one
    env = {"PATH": f"{ui.tmp}/bin:/usr/bin:/bin", "HOME": str(ui.tmp), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_engine(docker)}
    # A run that runs, open on the sandbox service: what a plugin's server starts is tied to its session (SBX-13).
    run = vscode_run.Running(ui.tmp, env, wait=lambda sid: vscode_run.listed(lambda path: json.load(ui(path)), sid))
    [s], mirror = [s for s in json.load(ui("/api/state"))["sessions"] if s["id"] == run.id], run.mirror
    (ui.tmp / ".agent-workspaces/proj-20261112-ffffff").mkdir()  # another run's
    assert s["workspace"] == str(mirror) and "vs-code" in s["plugins"]

    def docker_is(script):
        """For all but the run's own containers, which run on."""
        docker.write_text(script)
        docker_beside.beside(str(docker))
    docker_is("#!/bin/sh\necho 'cannot build' >&2; exit 1\n")
    # Asked as soon as the view lists vs-code: the server waits for its part to declare it.
    failed = ui(vscode + "?folder=/x")
    assert failed.status == 502 and "did not build" in json.load(failed)["error"]  # what the plugin said
    docker_is(FAKE_DOCKER)

    seen = ui(vscode + "?folder=/x").read()  # started afresh, the failed one gone
    assert seen.startswith(b"GET /plugins/vs-code/0a1b2c/?folder=/x HTTP/1.1\r\n")  # its path as it came
    assert ui(vscode, b"body").read().startswith(b"POST /plugins/vs-code/0a1b2c/ ")  # the same server again
    assert ui("/plugins/vs-code/0a1b2c").read().startswith(b"GET /plugins/vs-code/0a1b2c ")
    created = json.loads(Path(f"{docker}.create").read_text())
    networks = {n["Name"]: n for n in json.loads(Path(f"{docker}.own/networks.json").read_text()).values()}
    assert networks[created["HostConfig"]["NetworkMode"]]["Internal"] is True  # one that leads nowhere (WEB-111)
    volumes = created["HostConfig"]["Binds"]
    store = ui.tmp / ".local/share/claude-sandbox/plugins/vs-code/0a1b2c"  # the plugin's volumes for the run (SBX-37)
    assert f"{mirror}:/workspace:rw" in volumes and not any("ffffff" in v or v.startswith(f"{mirror.parent}:") for v in volumes)
    assert any(v.startswith(f"{store}/") and v.endswith(":/data:rw") for v in volumes) and any(v.endswith(":/data/data/User:ro") for v in volumes)
    assert ui("/plugins/vs-code/ffffff/").status == 502  # no session of that run here
    assert ui("/plugins/vs-code/").status == 502  # no run named
    # What a plugin serves may be a shell on this machine: our own page only.
    assert ui(vscode, Origin="http://evil.example").status == 403
    assert ui(vscode, Host="evil.example").status == 403
    assert ui("/plugins/token-auth/0a1b2c/").status == 502  # serves nothing
    assert ui("/pluginsx").status == 404
    # The run's session deleted: its container goes with it (what the plugin kept for the run goes as the services are told of
    # the deletion, WEB-112: test_access.py). Its record goes first: not every service answers here to be told of the run (SVC-36).
    put_beside(ui.tmp, "0a1b2c", None)
    assert json.load(ui(f"/api/sessions/{s['id']}", method="DELETE")) == {"failed": []}
    assert "ok" in close_run(ui.tmp, run.service_run, "sandbox")  # as the run's process does, which ends with its session
    assert until(lambda: Path(f"{docker}.gone").exists(), 15)
    assert f"claude-sandbox-vscode-{os.getuid()}-0a1b2c" in Path(f"{docker}.rm").read_text()
    assert ui(vscode).status == 502  # nor is it started again


def test_a_plugins_websocket_passes_the_tunnel_as_it_came(tmp_path, monkeypatch):
    """VS Code in the browser lives on its WebSocket: through the tunnel it reaches the plugin's server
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
        with ws(f"ws://127.0.0.1:{port}/plugins/vs-code/0a1b2c/ws?t=1", subprotocols=["vscode"],
                origin=f"http://127.0.0.1:{port}") as c:
            assert json.loads(c.recv(timeout=5)) == {"host": f"127.0.0.1:{port}", "path": "/plugins/vs-code/0a1b2c/ws?t=1", "secret": "s3cret"}
            assert c.subprotocol == "vscode"
            c.send("text")
            c.send(b"\x00bytes")
            assert (c.recv(timeout=5), c.recv(timeout=5)) == ("text", b"\x00bytes")
        with pytest.raises(InvalidStatus):  # another site's page
            ws(f"ws://127.0.0.1:{port}/plugins/vs-code/0a1b2c/ws", origin="http://evil.example")
    finally:
        call.server.shutdown()
        plugin.shutdown()


def test_the_page_gets_the_projects_view_from_the_polling_service(ui):
    """WEB-232, WEB-233: the server wants the project from the polling service, which has the project's plugins'
    sources run; the page gets its view."""
    said = ui.viewed()
    # No plugin of this bare directory has anything to list, but the view is the polling service's own.
    assert said["lists"] == [] and said["agent"] == "claude" and "git-workspace" in said["plugins"]
    assert ui("/api/projects/etc").status == ui("/api/projects/%2Fetc").status == 404  # not a configured project


def test_a_projects_settings_are_read_and_saved_to_its_file(ui):
    file = ui.tmp / ".config/claude-sandbox/projects/proj.json"
    put = lambda config, **headers: ui(f"/api/projects/{ui.project}/config", json.dumps(config).encode(),  # noqa: E731
                                       "PUT", **headers)
    got = json.load(ui(f"/api/projects/{ui.project}/config"))
    assert (got["file"], got["exists"], got["config"]) == (str(file), True, {"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {"git-workspace": {"enabled": True}, "vs-code": {"enabled": True}}})
    virt = next(p for p in got["plugins"] if p["name"] == "virtualization")  # every plugin, as its manifest says
    assert "defaultEnabled" not in virt and virt["description"] and virt["example"]["kvm"] is True
    assert [(s["key"], s["scope"]) for s in virt["settings"]] == [("docker", "project"), ("kvm", "project")]
    assert next(p for p in got["plugins"] if p["name"] == "permissions")["scope"] == "project"
    assert any(s["key"] == "agent" and s["scope"] == "group" for s in got["kernel"]["settings"])  # and the sandbox's own
    claude = next(a for a in got["agents"] if a["name"] == "claude")
    assert any(s["key"] == "env" and s["scope"] == "profile" for s in claude["settings"])
    assert claude["takes"] == ["model", "effort"] and not any(s["key"] in ("model", "effort") for s in claude["settings"])
    assert {s["key"]: s["scope"] for s in got["kernel"]["settings"] if s.get("agentTakes")} == {"model": "role", "effort": "role"}

    config = {"group": "work", "repo": "https://github.com/o/r",
              "plugins": {"git-workspace": {"enabled": True}, "virtualization": {"kvm": True}, "dev-server": {"command": "make"},
                          "permissions": {"sudo": True}, "vs-code": {"enabled": True}},
              "mine": [1]}  # whatever else the file holds is the page's to keep
    saved = json.load(put(config))
    assert saved["exists"] and saved["config"] == config == json.loads(file.read_text())
    assert file.read_text().endswith("}\n") and [f for f in (ui.tmp / ".config/claude-sandbox/projects").iterdir() if not f.name.startswith(".")] == [file]

    # What the sandbox, its agents and its plugins declare is checked against its type, wherever its owner
    # keeps it; and a role's settings (its authentication methods, its git identity) or a setting of this
    # machine is not a project's.
    for bad in ({"plugins": {"virtualization": {"docker": "yes"}}}, {"plugins": {"git-workspace": {"baseBranch": 1}}},
                {"plugins": {"dev-server": {"command": "make", "port": "80"}}}, {"plugins": {"project-setup": {"apt": "ripgrep"}}},
                {"plugins": {"dev-server": {"command": ["make"]}}},
                {"plugins": {"upstream-proxy": {"routes": [{"name": "a", "upstream": "https://x"}]}}},
                {"plugins": {"upstream-proxy": {"routes": [{"name": "a", "port": 70000, "upstream": "https://x"}]}}},
                {"plugins": {"token-auth": {"tokens": []}}}, {"plugins": {"git-workspace": {"userName": "Bot"}}},
                {"plugins": {"upstream-proxy": {"enabled": True}}},  # no switch: its routes run it
                {"agents": {"claude": {"homeDir": "/h"}}},
                {"agent": "claude"}, {"agentVersion": "1"}, {"agents": {"claude": {"env": {"A": "1"}}}},  # CFG-18: a group's, a profile's
                {"effort": "high"}, {"model": "opus"}, {"orchestrates": True},  # a role's (SET-57, SET-77, ORC-222)
                {"branchPrefix": "bot"},  # a group's (SET-23)
                {"briefing": "B"}, {"group": "nobody"}, {"group": None}):
        assert put({"group": "work", **bad}).status == 400
    assert json.loads(file.read_text()) == config  # none of them touched it


def test_roles_are_made_and_every_project_may_be_started_as_each(ui):
    role = lambda name, body=None, method="PUT": ui(f"/api/roles/{name}", None if body is None else json.dumps(body).encode(), method)  # noqa: E731
    got = json.load(role("coder", {"label": "Coder", "briefing": "Code.", "groupSettings": {"work": {}}}))
    assert got["file"] == str(ui.tmp / ".config/claude-sandbox/roles.json") and list(got["config"]) == ["coder"]
    assert role("coder", {"repo": "u"}).status == role("coder", {"agent": "claude"}).status == 400  # a project's key
    assert role("coder", {"groupSettings": {"play": {}}}).status == 400  # no such group
    assert role("coder", {"groupSettings": {"work": {"plugins": {"git-workspace": {"baseBranch": "main"}}}}}).status == 400  # the project's
    assert role("coder", {"groupSettings": {"work": {"branchPrefix": "coder"}}}).status == 400  # the group's (SET-23)
    json.load(role("reviewer", {}))
    state = json.load(ui("/api/state"))
    assert state["roles"] == [{"name": "coder", "label": "Coder", "orchestrates": []}, {"name": "reviewer", "orchestrates": []}]
    # GH-19, WEB-185: the role Resolve runs as, this machine's: one roles.json holds, else refused naming it.
    resolve = lambda r: ui("/api/settings", json.dumps({"groups": ["work", "home"], "plugins": {"github": {"resolveRole": r}}}).encode(), "PUT")  # noqa: E731
    assert json.load(resolve("reviewer"))["config"]["plugins"] == {"github": {"resolveRole": "reviewer"}}
    refused = resolve("ghost")
    assert refused.status == 400 and "no role 'ghost'" in refused.read().decode()
    assert role("coder", method="DELETE").status == 200 and role("coder", method="DELETE").status == 404

    settings = lambda body: ui("/api/settings", json.dumps(body).encode(), "PUT")  # noqa: E731
    machine = json.load(settings({"groups": ["work", "home"], "agents": {"claude": {"homeDir": "/h"}}}))
    assert machine["config"] == {"groups": ["work", "home"], "agents": {"claude": {"homeDir": "/h"}}}
    assert settings({"agent": "claude"}).status == 400
    assert settings({"groups": ["home"]}).status == 409  # the project is still in "work"

    # The groups, each with its projects: one is added and deleted at once.
    group = lambda name, method="POST": ui("/api/groups" + ("" if method == "POST" else "/" + name),  # noqa: E731
                                           json.dumps({"name": name}).encode() if method == "POST" else None, method)
    assert json.load(group("play"))["groups"] == [{"name": "work", "agent": "claude", "projects": [ui.project]},
                                                   {"name": "home", "agent": "claude", "projects": []},
                                                   {"name": "play", "agent": "claude", "projects": []}]
    assert group("play").status == 409
    assert group("work", "DELETE").status == 409  # the project is in it
    assert [g["name"] for g in json.load(group("play", "DELETE"))["groups"]] == ["work", "home"]

    # A group's own settings: who works on the repo, for every project of it whatever its role.
    git = {"userName": "Coder", "userEmail": "coder@x", "branchGuard": False}
    settings_of = lambda name, body=None: ui(f"/api/groups/{name}", None if body is None else json.dumps(body).encode(),  # noqa: E731
                                             None if body is None else "PUT")
    assert json.load(settings_of("work"))["config"] == {"plugins": {"git-workspace": {"branchGuard": True}}}  # the fixture's
    got = json.load(settings_of("work", {"branchPrefix": "coder", "plugins": {"git-workspace": git}}))
    assert got["file"] == str(ui.tmp / ".config/claude-sandbox/groups/work.json") and got["config"]["plugins"]["git-workspace"] == git
    assert got["config"]["branchPrefix"] == "coder"  # the sandbox's own, the group's (SET-23)
    assert json.load(settings_of("home"))["config"] == {}
    assert settings_of("work", {"plugins": {"git-workspace": {"baseBranch": "main"}}}).status == 400  # the project's
    assert settings_of("work", {"plugins": {"token-auth": {"tokens": []}}}).status == 400  # a role's
    assert settings_of("play").status == settings_of("play", {}).status == 404
    assert json.loads((ui.tmp / ".config/claude-sandbox/groups/work.json").read_text())["plugins"]["git-workspace"] == git


def test_a_groups_models_are_listed_with_its_credential_which_never_reaches_the_page(ui):
    """WEB-187..WEB-189: the group's agent's own hook (agents/deepseek), its profile's key sent to
    /models under its API URL alone; a claude group without a login says why."""
    import http.server
    asked = []

    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append((self.path, self.headers.get("x-api-key"), self.headers.get("Authorization")))
            body = json.dumps({"object": "list", "data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config = ui.tmp / ".config/claude-sandbox"
    (config / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds-secret"}}))
    (config / "auth.json").chmod(0o600)
    (config / "settings.json").write_text(json.dumps({"groups": ["work", "ds"], "agents": {"deepseek": {"profiles": [
        {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}/gw"}]}}}))
    (config / "groups/ds.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
    try:
        got = ui("/api/groups/ds/models").read().decode()
    finally:
        server.shutdown()
    assert json.loads(got) == {"agent": "deepseek", "models": [{"id": "deepseek-v4-pro", "name": "deepseek-v4-pro"},
                                                               {"id": "deepseek-v4-flash", "name": "deepseek-v4-flash"}]}
    assert asked == [("/gw/models", "sk-ds-secret", "Bearer sk-ds-secret")] and "sk-ds-secret" not in got
    claude = json.load(ui("/api/groups/work/models"))  # this HOME has no Claude login
    assert claude["agent"] == "claude" and "there is no Claude login" in claude["error"] and "models" not in claude
    assert ui("/api/groups/gone/models").status == 404


def test_token_auth_takes_one_token_per_kind_of_its_kind(ui):
    """A role's authentication methods for a group, checked as run.sh would: a kind each, of an authentication of that kind."""
    auth = ui.tmp / ".config/claude-sandbox/auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"coder": {"type": "github-app"}, "data": {"type": "gcp-service-account"}}))
    auth.chmod(0o600)
    file = ui.tmp / ".config/claude-sandbox/roles.json"
    put = lambda tokens: ui("/api/roles/coder", json.dumps(  # noqa: E731
        {"groupSettings": {"work": {"plugins": {"token-auth": {"tokens": tokens}}}}}).encode(), "PUT")  # noqa: E731
    got = json.load(ui("/api/roles"))
    [tokens] = [s for s in next(p for p in got["plugins"] if p["name"] == "token-auth")["settings"] if s["key"] == "tokens"]
    assert tokens["kinds"] == ["github-app", "gcp-service-account"] and tokens["scope"] == "role"  # their names: the variables are run.sh's
    good = [{"kind": "github-app", "auth": "coder"}, {"kind": "gcp-service-account", "auth": "data"}]
    assert put(good).status == 200 and json.loads(file.read_text())["coder"]["groupSettings"]["work"]["plugins"]["token-auth"] == {"tokens": good}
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
    assert json.loads((ui.tmp / ".config/claude-sandbox/projects/new.json").read_text()) == {"group": "work", "repo": new}
    assert json.load(ui("/api/state"))["projects"] == ["new", ui.project]
    assert json.load(ui("/api/state"))["project_groups"]["new"] == "work"
    assert json.load(ui("/api/projects"))["projects"] == ["new", ui.project]
    assert post("/api/projects", {"name": "new", "repo": new, "group": "work"}).status == 409  # there is one of that name
    assert ui("/api/projects/new", method="DELETE").status == 200
    assert json.load(ui("/api/state"))["projects"] == [ui.project]

    file = ui.tmp / ".config/claude-sandbox/auth.json"
    got = json.load(ui("/api/auth"))
    files = file.parent / "auth-files"
    assert (got["file"], got["exists"], got["config"], got["files"]) == (str(file), False, {}, {})
    entries = {"coder": {"type": "github-app", "appId": "1"}, "openai": {"type": "api-key", "key": "sk"}}
    masked = {"coder": entries["coder"], "openai": {"type": "api-key", "key": authentications.MASKED}}
    # A path is not saved: a file has its one place (auth.file_path), however the entry was sent.
    sent = {**entries, "coder": {**entries["coder"], "privateKeyFile": "~/k.pem"}}
    assert json.load(post("/api/auth", sent, "PUT"))["config"] == masked  # a secret is never sent back
    assert json.loads(file.read_text()) == entries and json.load(ui("/api/auth"))["config"] == masked
    assert file.stat().st_mode & 0o777 == 0o600
    assert post("/api/auth", masked, "PUT").status == 200  # left as shown: the saved key stays
    assert json.loads(file.read_text()) == entries
    assert post("/api/auth", {"renamed": masked["openai"]}, "PUT").status == 400  # none saved under that name
    assert json.loads(file.read_text()) == entries

    # A file is uploaded to its place under the entry's name, readable by you alone; and deleted.
    upload = lambda where, data: ui(f"/api/auth/{where}", data, "PUT")  # noqa: E731
    got = json.load(upload("coder/files/privateKeyFile", b"-----BEGIN KEY-----\n"))
    key = files / "coder/privateKey"
    told = {"kind": "Key", "size": 20, "modified": int(key.stat().st_mtime)}  # what it is, never its bytes
    assert got == {"exists": True, "file": told} and key.read_bytes() == b"-----BEGIN KEY-----\n"
    assert key.stat().st_mode & 0o777 == 0o600 and key.parent.stat().st_mode & 0o777 == files.stat().st_mode & 0o777 == 0o700
    assert json.load(ui("/api/auth"))["files"] == {"coder": {"privateKeyFile": told}}
    assert upload("coder/files/privateKeyFile", b"").status == 400
    assert json.load(ui("/api/auth/coder/files/privateKeyFile", method="DELETE"))["exists"] is False
    assert not key.exists() and json.load(ui("/api/auth"))["files"] == {}


def test_a_session_outlives_its_tabs_until_stopped_or_deleted(tmp_path, monkeypatch, session_daemon):
    (tmp_path / "run").write_text("exec sleep 30\n")
    monkeypatch.setattr(held, "command", lambda *_: ["/bin/sh", str(tmp_path / "run")])  # what a session's process is, whatever it is handed
    plans.stand_in(monkeypatch)  # of no project there is
    monkeypatch.setattr(chat_api, "KEEPALIVE", 0.2)
    listing = configured(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(session_daemon.home))  # whose sandbox service keeps the runs' records
    agents = service_daemon(session_daemon.home, AGENT)  # which a run deleted for good is forgotten by (AGS-12)
    server = main.serve(0, listing)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    post = lambda path, method="POST": urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        base + path, b"", headers={"Origin": base}, method=method), timeout=5)
    # As the session daemon has them: the server only mirrors what it is told of them.
    stopped = session_daemon.of(sessions.start(str(tmp_path), "resume", "0a1b2c"))
    deleted = session_daemon.of(sessions.start(str(tmp_path), "resume", "3d4e5f"))
    try:
        urllib.request.urlopen(f"{base}/api/sessions/{stopped.id}/events", timeout=5).close()
        for _ in range(10):  # a few keepalives: the closed tab is long noticed
            time.sleep(0.1)
        assert (stopped.exit, stopped.listeners) == (None, [])  # the tab is let go, the session runs on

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


def test_a_chat_streams_its_events_and_takes_answers_interrupts_and_picks(chat, tmp_path, monkeypatch):
    listing = configured(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(chat.daemon.home))  # whose sandbox service keeps the runs' records
    server = main.serve(0, listing)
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
        events = urllib.request.urlopen(f"{base}/api/sessions/{s['id']}/events", timeout=10)

        def read(until):
            for line in events:
                if line.startswith(b"data: "):
                    event = json.loads(line[6:])
                    if until(event):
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


def test_serve_oauth_runs_the_server_behind_the_proxy_and_ends_with_it(tmp_path, request, own_services):
    # A stand-in oauth2-proxy: says how it was started, then answers until killed.
    stub = tmp_path / "bin/oauth2-proxy"
    stub.parent.mkdir()
    stub.write_text(f'#!/bin/sh\necho $$ > {tmp_path}/pid; echo "$@" > {tmp_path}/args\nexec sleep 60\n')
    stub.chmod(0o755)
    port = socket.socket()
    port.bind(("127.0.0.1", 0))
    upstream = port.getsockname()[1]
    port.close()
    env = {**os.environ, "PATH": f"{stub.parent}:{os.environ['PATH']}", "SANDBOX_WEB_UPSTREAM_PORT": str(upstream),
           "OAUTH2_PROXY_CLIENT_ID": "x", "OAUTH2_PROXY_CLIENT_SECRET": "s", "OAUTH2_PROXY_COOKIE_SECRET": "c" * 32,
           "HOME": str(tmp_path)}
    host_environment(tmp_path, env)
    sandbox = service_daemon(tmp_path, SANDBOX, env)  # the session daemon of this HOME, its unit's (INST-142)
    if sandbox is not None:
        request.addfinalizer(sandbox.stop)
    script = [str(REPO / "drivers/web/serve-oauth.py"), "--host", "box.example.com"]
    missing = {k: v for k, v in env.items() if k != "OAUTH2_PROXY_COOKIE_SECRET"}
    assert subprocess.run(script, env=missing, capture_output=True).returncode == 2
    p = subprocess.Popen([*script, "--", "--reverse-proxy"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):  # the server answers on loopback to the public name, as the proxy passes it
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{upstream}/api/state", headers={"Host": "box.example.com"}), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("the server did not come up")
        args = (tmp_path / "args").read_text()
        assert "--email-domain=levatioai.com" in args and f"--upstream=http://127.0.0.1:{upstream}/" in args
        # One sign-in for the demo servers too, subdomains of the host, under the name the server strips.
        assert "--cookie-domain=.box.example.com" in args and "--redirect-url=https://box.example.com/oauth2/callback" in args
        assert args.rstrip().endswith("--reverse-proxy --cookie-name=_oauth2_proxy")
        os.kill(int((tmp_path / "pid").read_text()), 15)  # the proxy ending ends the server too
        p.wait(timeout=10)
        for _ in range(50):  # the server, told to go, goes (once what it was answering is answered)
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{upstream}/api/state", timeout=1)
                time.sleep(0.1)
            except OSError:
                break
        else:
            pytest.fail("the server outlived the proxy")
    finally:
        p.kill()


def test_an_agents_sign_in_over_http_gives_its_link_and_takes_its_code_once(signing_agent, tmp_path, monkeypatch, request):
    """AGS-11: the agent service of this HOME has the user's job executor run it, from a checkout whose agents are the test's."""
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    call = api_server(tmp_path, monkeypatch)
    made = checkout(tmp_path / "checkout", agents_dir=tmp_path / "agents")
    request.addfinalizer(service_daemon(os.environ["HOME"], AGENT, root=made.root).stop)
    try:
        assert call("GET", "/api/agents/a/sign-in")[0] == 405  # no GET starts one: an <img> could
        assert call("POST", "/api/agents/a/sign-in/start")[:2] == (200, {"url": "https://claude.com/x?a=1"})
        assert call("POST", "/api/agents/a/sign-in", {"code": "good"})[:2] == (200, {"warning": ""})
        assert call("POST", "/api/agents/a/sign-in", {"code": "good"})[:2] == (409, {"error": "no sign-in under way: start it again"})
        assert call("GET", "/api/agents/a/sign-in-status")[0] == 400  # it declares no sign-in check
        (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signedIn": ["cli"]}))
        signing_agent.write_text("#!/bin/sh\nexit 0\n")
        assert call("GET", "/api/agents/a/sign-in-status")[:2] == (200, {"signedIn": True})
    finally:
        call.server.shutdown()


def test_claudes_suggestions_over_http_are_your_configs_servers_and_why_no_connectors(tmp_path, monkeypatch, request):
    """The claude agent's own `suggest` (host/routes.py --suggest), which the agent service has run with its
    system settings: the Claude config directory one names, which holds no login here."""
    call = api_server(tmp_path, monkeypatch)
    request.addfinalizer(service_daemon(os.environ["HOME"], AGENT).stop)
    claude_dir = tmp_path / "claude-config"
    claude_dir.mkdir()
    (claude_dir / ".claude.json").write_text(json.dumps({"mcpServers": {"linear": {"type": "http", "url": "https://x"}, "fs": {"command": "x"}}}))
    (tmp_path / "settings.json").write_text(json.dumps({"agents": {"claude": {"homeDir": str(claude_dir)}}}))
    try:
        status, got, _ = call("GET", "/api/agents/claude/suggestions")
        assert status == 200 and got["servers"] == ["fs", "linear"]
        assert got["connectors"].startswith(f"no Claude login in {claude_dir}/.credentials.json to list your connectors with")
        assert call("GET", "/api/agents/nope/suggestions")[:2] == (400, {"error": "agent 'nope' has no suggestions"})
    finally:
        call.server.shutdown()


def test_the_server_refuses_to_listen_off_loopback_without_a_login(tmp_path, own_services, request):
    cmd = [sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", tmp_path / "projects", "--bind", "0.0.0.0"]
    env = {**os.environ, "HOME": str(tmp_path), "SANDBOX_SETTINGS_DIR": str(tmp_path)}
    host_environment(tmp_path, env)
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env)
    request.addfinalizer(service_daemon(tmp_path, SANDBOX, env).stop)  # its sessions are asked for as it starts
    assert done.returncode == 2 and "serve-oauth.py" in done.stderr and "--insecure-no-login" in done.stderr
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
    done = subprocess.run([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", tmp_path],
                          capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                          env={**os.environ, "HOME": str(tmp_path)})
    assert done.returncode == 1 and done.stdout == ""
    assert f" ERROR web UI server: cannot start: {file}" in done.stderr and "./install.sh" in done.stderr  # LOG-17


def test_the_server_refuses_to_start_on_projects_the_polling_service_does_not_serve_naming_both(tmp_path, own_services):
    """WEB-04, WEB-235 (POLL-22): --projects another directory than the environment file's: no
    dashboard without views, but a refusal at the start; the same directory, by another path, is it."""
    (tmp_path / "theirs/projects").mkdir(parents=True)
    (tmp_path / "mine").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "theirs/projects")
    env = {**os.environ, "HOME": str(tmp_path)}
    host_environment(tmp_path, {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(tmp_path / "theirs")})
    sandbox = service_daemon(tmp_path, SANDBOX, env)  # its sessions are asked for as it starts
    done = subprocess.run([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", tmp_path / "mine"],
                          capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, env=env)
    assert done.returncode == 2 and done.stdout == ""
    assert f"--projects {tmp_path / 'mine'} is not the projects directory the polling service serves, {tmp_path / 'theirs/projects'}" in done.stderr
    assert f"SANDBOX_SETTINGS_DIR in {tmp_path / '.config/claude-sandbox/environment'}" in done.stderr
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", tmp_path / "link"],
                            stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert proc.stdout.readline().startswith("Sandboxes: http://127.0.0.1:")  # it starts
    finally:
        proc.terminate()
        proc.wait(10)
        sandbox.stop()


def test_the_server_takes_its_projects_from_the_environment_file_over_its_own(tmp_path, own_services):
    """INST-90 with SET-31: the environment file's SANDBOX_SETTINGS_DIR over the inherited one; an
    inherited SANDBOX_PROJECTS_DIR is not honoured."""
    for name in ("theirs", "inherited", "projects-dir"):
        (tmp_path / f"{name}/projects").mkdir(parents=True)
        (tmp_path / f"{name}/projects/{name}.json").write_text(json.dumps({"group": "work"}))
        (tmp_path / f"{name}/settings.json").write_text(json.dumps({"groups": ["work"]}))
    env = {**os.environ, "HOME": str(tmp_path), "SANDBOX_SETTINGS_DIR": str(tmp_path / "inherited"),
           "SANDBOX_PROJECTS_DIR": str(tmp_path / "projects-dir/projects")}
    host_environment(tmp_path, {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(tmp_path / "theirs")})
    sandbox = service_daemon(tmp_path, SANDBOX, {"HOME": str(tmp_path), "PATH": os.environ["PATH"]})  # it keeps the runs' records, which the state lists
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        base = proc.stdout.readline().split()[1]
        projects = json.load(urllib.request.urlopen(base.rstrip("/") + "/api/state", timeout=10))["projects"]
        assert projects == ["theirs"]
    finally:
        proc.terminate()
        proc.wait(10)
        sandbox.stop()


SYSTEMCTL = r"""#!/bin/sh
# systemctl stubbed: a.service, b.service (whose restart is refused), user.service and web.service,
# the server's own, run as user units; c.service nowhere. Each call logged.
echo "$*" >> "$0.log"
case "$*" in
  "--user is-active --quiet a.service"|"--user is-active --quiet b.service"|"--user is-active --quiet user.service") exit 0 ;;
  "--user is-active --quiet web.service") exit 0 ;;
  *is-active*) exit 3 ;;
  "--user --no-ask-password restart b.service") echo "Failed to restart b.service: Access denied" >&2; exit 1 ;;
esac
"""


def test_update_and_restart_restarts_the_drivers_running_units_and_says_which_did_not(tmp_path, monkeypatch):
    """WEB-64, WEB-236..239 through HTTP, the units read from the checkout's driver.json and found
    and restarted by the systemctl on PATH (WEB-236), not the one that does not run (WEB-237), and the
    server's own last, detached."""
    from infra import paths
    checkout, bin_dir = tmp_path / "checkout", tmp_path / "bin"
    for name, units in {"a": [{"name": "a.service", "command": "a.sh"}],
                        "b": [{"name": "b.service", "command": "b.sh"}, {"name": "user.service", "command": "u.sh"}],
                        "c": [{"name": "c.service", "command": "c.sh"}],
                        "web": [{"name": "web.service", "command": "serve.sh"}]}.items():
        (checkout / "drivers" / name).mkdir(parents=True)
        (checkout / "drivers" / name / "driver.json").write_text(json.dumps({"name": name, "units": units}))
    bin_dir.mkdir()
    for path, text in {checkout / "install.sh": "#!/bin/sh\n", bin_dir / "git": "#!/bin/sh\n", bin_dir / "systemctl": SYSTEMCTL}.items():
        path.write_text(text)
        path.chmod(0o755)
    monkeypatch.setattr(paths, "ROOT", checkout)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("INVOCATION_ID", "x")
    (tmp_path / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/web.service\n")
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "cgroup"))  # stands in for /proc/self/cgroup
    call = api_server(tmp_path, monkeypatch)
    try:
        status, body, _ = call("POST", "/api/server/sync")
    finally:
        call.server.shutdown()
    assert status == 200
    assert body == {"restarting": True, "failed": [{"unit": "b.service", "message": "Failed to restart b.service: Access denied"}]}
    log = bin_dir / "systemctl.log"
    deadline = time.monotonic() + 10
    while "--user restart web.service" not in log.read_text() and time.monotonic() < deadline:
        time.sleep(0.1)
    restarts = [line for line in log.read_text().splitlines() if " restart " in f" {line} "]
    assert restarts == ["--user --no-ask-password restart a.service", "--user --no-ask-password restart b.service",
                        "--user --no-ask-password restart user.service", "--user restart web.service"]
