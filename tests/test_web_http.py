"""The web server's HTTP: the API's routes (src/server/api), the guard, plugin tunnels and demo subdomains
(front.py, proxy.py), the pages, and the page's types generated from the API.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest
from conftest import REPO
sys.path.insert(0, str(REPO / "src/server"))
from api import chat as chat_api  # noqa: E402
from domain import authentications  # noqa: E402
from domain import errors  # noqa: E402
from domain import plugins  # noqa: E402
from domain import sessions  # noqa: E402
from domain import state  # noqa: E402
from infra import processes  # noqa: E402
import front  # noqa: E402
import main  # noqa: E402
from web_support import FAKE_DOCKER, UI, api_server, chat, configured, session_folders, signing_agent, ui, ui_dist  # noqa: E402,F401 (fixtures among them)


def test_there_is_no_shell_on_this_machine(ui):
    # The server runs as you: a shell of its own would be your account, to anyone who reaches the page.
    assert ui("/api/sessions", json.dumps({"kind": "shell"}).encode()).status == 400
    assert json.load(ui("/api/state"))["sessions"] == []


def test_a_proxy_may_put_the_page_on_another_port(ui):
    assert ui("/", Host="127.0.0.1:45319").status == 200  # e.g. a sandbox's published port


def test_a_tls_proxy_puts_the_page_on_https(ui):
    # serve-oauth.sh: oauth2-proxy terminates TLS and passes the Host through.
    assert ui("/api/state", Host="127.0.0.1", Origin="https://127.0.0.1").status == 200
    assert ui("/api/state", Host="127.0.0.1", Origin="https://evil.example").status == 403


@pytest.mark.parametrize("body, headers, status", [
    ({"project": "/etc", "kind": "run"}, {}, 400),                         # not a configured project
    ({"kind": "resume", "run_id": "x; rm -rf"}, {}, 400),                  # not a run id
    ({"kind": "shell"}, {}, 400),                                          # no shell on this machine
    ({"kind": "run", "ui": "terminal"}, {}, 400),                          # no terminals: every session is a chat
    ({"kind": "run"}, {"Origin": "http://evil.example"}, 403),             # another site's page
    ({"kind": "run"}, {"Host": "evil.example"}, 403),                      # DNS rebinding
    ({"kind": "run"}, {"Host": "127.0.0.1:1", "Origin": "http://127.0.0.1:2"}, 403),  # another port's page
])
def test_requests_that_must_not_start_anything(ui, body, headers, status):
    body = {"project": ui.project, **body}
    assert ui("/api/sessions", json.dumps(body).encode(), **headers).status == status
    assert json.load(ui("/api/state"))["sessions"] == []


def test_a_network_bind_admits_this_machines_own_names_only():
    names = main.local_names("0.0.0.0")
    assert {"127.0.0.1", "localhost", socket.gethostname()} <= names
    assert "evil.example" not in names
    assert main.local_names("127.0.0.1") == {"127.0.0.1", "localhost"}


def test_runs_learn_where_the_page_listens_as_an_address():
    assert main.web_bind("0.0.0.0") == "0.0.0.0"
    assert main.web_bind("") == "0.0.0.0"
    assert main.web_bind("192.168.1.5") == "192.168.1.5"
    assert main.web_bind("127.0.0.1") == "127.0.0.1"
    assert main.web_bind("localhost.") == "127.0.0.1"  # a name: its address


def test_allow_host_adds_a_name_to_the_allowlist(tmp_path):
    server = main.serve(0, tmp_path / "projects", allow_hosts=["box.vpn.example"])
    try:
        assert {"box.vpn.example", "127.0.0.1"} <= server.hosts
        assert "evil.example" not in server.hosts
    finally:
        server.server_close()


def test_an_allowed_dot_domain_takes_any_name_under_it():
    # A demo of this server, reached as <RUN_ID>-<port>.box.example.com through another's relay.
    assert front.allowed({".box.example.com"}, "0a1b2c-8790.box.example.com")
    assert not front.allowed({".box.example.com"}, "box.example.com.evil") and not front.allowed({".box.example.com"}, "xbox.example.com")
    assert front.allowed({"box.example.com"}, "0a1b2c-8790.box.example.com")  # a demo of it, behind its relay
    assert not front.allowed({"box.example.com"}, "x.box.example.com") and not front.allowed({"box.example.com"}, "0a1b2c-8790.evil.example")


def test_a_runs_published_port_is_a_subdomain_relayed_without_the_sign_ins_cookies(tmp_path, monkeypatch):
    app = socket.create_server(("127.0.0.1", 0))  # the demo's server: answers with the request it got

    def serve():
        while True:
            try:
                conn, _ = app.accept()
            except OSError:
                return
            with conn:
                head = b""
                while b"\r\n\r\n" not in head and (chunk := conn.recv(4096)):
                    head += chunk
                conn.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + head)
    threading.Thread(target=serve, daemon=True).start()
    items = tmp_path / "items.json"  # as dev-server's host.sh writes them
    items.write_text(json.dumps([{"run_id": "0a1b2c", "port": 3000, "upstream": ["127.0.0.1", app.getsockname()[1]]}]))
    monkeypatch.setattr(state, "described", {"proj": {"live": [str(items)]}})
    monkeypatch.setenv("SANDBOX_WEB_SUBDOMAINS", "1")  # as serve-oauth.sh starts it
    server = main.serve(0, tmp_path / "projects", allow_hosts=["box.example.com"])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("SANDBOX_WEB_SUBDOMAINS")
    demo = main.serve(0, tmp_path / "projects", allow_hosts=[".box.example.com"])  # this server as a demo
    threading.Thread(target=demo.serve_forever, daemon=True).start()

    def ask(host, cookie="a=1", to=server):
        with socket.create_connection(("127.0.0.1", to.server_address[1]), timeout=5) as c:
            c.sendall(f"GET /x?y=1 HTTP/1.1\r\nHost: {host}\r\nCookie: {cookie}\r\nConnection: close\r\n\r\n".encode())
            got = b""
            while chunk := c.recv(4096):
                got += chunk
            return got.decode()
    try:
        got = ask("0a1b2c-3000.box.example.com", "_oauth2_proxy=me; a=1; _oauth2_proxy_csrf=x; b=2")
        assert got.startswith("HTTP/1.1 200") and "GET /x?y=1 HTTP/1.1" in got
        assert "host: 0a1b2c-3000.box.example.com" in got.lower() and "Cookie: a=1; b=2" in got and "me" not in got
        assert "Cookie" not in ask("0a1b2c-3000.box.example.com:4180", "_oauth2_proxy=me")  # nothing else
        assert ask("0a1b2c-3001.box.example.com").startswith("HTTP/1.1 502")  # not published
        assert ask("0a1b2c-3000.evil.example").startswith("HTTP/1.1 403")  # not our name: our own guard's
        # Behind the relay, the demo answers the subdomain itself, rather than relaying it once more.
        got = ask("0a1b2c-3000.box.example.com", to=demo)
        assert "not published" not in got and "GET /x?y=1" not in got
    finally:
        for s in (server, demo):
            s.shutdown()
            s.server_close()
        app.close()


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


@pytest.mark.parametrize("path", ["/server.py", "/../server.py", "/assets/../../server.py", "/../../run.sh", "/index.html",
                                  "/assets/nope.js", "/%2e%2e/server.py", "/assets", "/ui/package.json", "/package.json"])
def test_only_what_the_build_made_for_the_pages_is_served(ui, path):
    assert ui(path).status == 404


def test_without_a_build_the_pages_say_how_to_make_one(tmp_path):
    for part in ("src/server", "src/orchestrator"):  # the server, with the auth.py it reads authentications with
        shutil.copytree(REPO / part, tmp_path / part, ignore=shutil.ignore_patterns("__pycache__"))
    proc = subprocess.Popen([sys.executable, tmp_path / "src/server/main.py", "--port", "0", "--projects", tmp_path / "projects"],
                            stdout=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    try:
        base = proc.stdout.readline().split()[1]
        for page in ("/", "/chat"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + page, timeout=10)
            assert e.value.code == 503 and e.value.headers["Content-Type"].startswith("text/plain")
            assert "npm ci && npm run build" in e.value.read().decode()
        assert json.load(urllib.request.urlopen(base + "/api/state", timeout=10))["sessions"] == []  # the API is there all the same
    finally:
        proc.terminate()
        proc.wait(5)


def test_a_plugins_server_starts_on_first_use_behind_the_guarded_tunnel(ui):
    vscode = "/plugins/agent-workspace/"  # agent-workspace serves VS Code
    json.load(ui("/api/projects/" + ui.project))
    mirror = ui.tmp / ".agent-workspaces/proj-20261112-0a1b2c"
    mirror.mkdir(parents=True)
    # run.sh itself fails here (no App key), but the session keeps its run id, as an ended run does.
    s = json.load(ui("/api/sessions", json.dumps({"project": ui.project, "kind": "resume",
                                                  "run_id": "0a1b2c"}).encode()))
    assert s["workspace"] == str(mirror) and "agent-workspace" in s["plugins"]
    docker = ui.tmp / "bin/docker"
    docker.parent.mkdir()
    docker.write_text("#!/bin/sh\necho 'cannot build' >&2; exit 1\n")
    docker.chmod(0o755)
    failed = ui(vscode + "?folder=/x")
    assert failed.status == 502 and "docker" in json.load(failed)["error"]  # what the plugin said
    docker.write_text(FAKE_DOCKER)

    seen = ui(vscode + "?folder=/x").read()  # started afresh, the failed one gone
    assert seen.startswith(b"GET /plugins/agent-workspace/?folder=/x HTTP/1.1\r\n")  # its path as it came
    assert ui(vscode, b"body").read().startswith(b"POST /plugins/agent-workspace/ ")  # the same server again
    assert ui("/plugins/agent-workspace").read().startswith(b"GET /plugins/agent-workspace ")
    # What a plugin serves may be a shell on this machine: our own page only.
    assert ui(vscode, Origin="http://evil.example").status == 403
    assert ui(vscode, Host="evil.example").status == 403
    assert ui("/plugins/token-auth/").status == 502  # serves nothing
    assert ui("/pluginsx").status == 404


def test_a_plugins_websocket_and_requests_pass_the_tunnel_as_they_came_and_never_a_planted_link(tmp_path, monkeypatch):
    """VS Code in the browser lives on its WebSocket: through the tunnel it reaches the plugin's server
    with the browser's Host, path and subprotocol, both ways; a link planted where its socket was is
    never followed, and another site's page is refused before anything is relayed."""
    from websockets.sync.client import connect as ws
    from websockets.sync.server import unix_serve
    from websockets.exceptions import InvalidStatus

    def echo(conn):
        conn.send(json.dumps({"host": conn.request.headers["Host"], "path": conn.request.path}))
        for message in conn:
            conn.send(message)
    path = str(tmp_path / "socket")
    plugin = unix_serve(echo, path, subprotocols=["vscode"])
    threading.Thread(target=plugin.serve_forever, daemon=True).start()
    monkeypatch.setattr(plugins, "plugin_server", lambda name: path)
    call = api_server(tmp_path, monkeypatch)
    port = call.server.server_address[1]
    try:
        with ws(f"ws://127.0.0.1:{port}/plugins/agent-workspace/ws?t=1", subprotocols=["vscode"],
                origin=f"http://127.0.0.1:{port}") as c:
            assert json.loads(c.recv(timeout=5)) == {"host": f"127.0.0.1:{port}", "path": "/plugins/agent-workspace/ws?t=1"}
            assert c.subprotocol == "vscode"
            c.send("text")
            c.send(b"\x00bytes")
            assert (c.recv(timeout=5), c.recv(timeout=5)) == ("text", b"\x00bytes")
        with pytest.raises(InvalidStatus):  # another site's page
            ws(f"ws://127.0.0.1:{port}/plugins/agent-workspace/ws", origin="http://evil.example")
        os.rename(path, path + ".real")
        os.symlink(path + ".real", path)  # this machine's docker.sock, say
        with pytest.raises(InvalidStatus):
            ws(f"ws://127.0.0.1:{port}/plugins/agent-workspace/ws", origin=f"http://127.0.0.1:{port}")
        assert call("GET", "/plugins/agent-workspace/")[0] == 502  # nor a request
    finally:
        call.server.shutdown()
        plugin.shutdown()


def test_an_upload_through_the_tunnel_streams_to_the_plugins_server_as_it_comes(tmp_path, monkeypatch):
    """A big body (a file dropped into VS Code) is not held in memory until it is all there: the
    plugin's server has its first half while the browser still sends the second."""
    path, got, first = str(tmp_path / "socket"), bytearray(), threading.Event()
    plugin = socket.socket(socket.AF_UNIX)
    plugin.bind(path)
    plugin.listen()

    def serve():
        c, _ = plugin.accept()
        with c:
            head = b""
            while b"\r\n\r\n" not in head:
                head += c.recv(65536)
            head, _, body = head.partition(b"\r\n\r\n")
            got.extend(body)
            size = int(re.search(rb"(?i)content-length: *(\d+)", head)[1])
            while len(got) < size:
                if len(got) >= size // 2:
                    first.set()
                got.extend(c.recv(65536))
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(plugins, "plugin_server", lambda name: path)
    call = api_server(tmp_path, monkeypatch)
    half = b"x" * (1 << 20)
    try:
        with socket.create_connection(("127.0.0.1", call.server.server_address[1]), timeout=10) as c:
            c.sendall(b"PUT /plugins/agent-workspace/upload HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                      b"Content-Length: %d\r\nConnection: close\r\n\r\n" % (2 * len(half)) + half)
            assert first.wait(10), "the plugin's server saw nothing of it before it was all sent"
            c.sendall(half)
            answer = b""
            while chunk := c.recv(65536):
                answer += chunk
        assert answer.startswith(b"HTTP/1.1 200") and answer.endswith(b"ok") and bytes(got) == half * 2
    finally:
        call.server.shutdown()
        plugin.close()


def test_the_page_gets_what_the_projects_plugins_describe(ui):
    # No plugin of this bare directory has anything to list, but the answer is run.sh's own.
    said = json.load(ui("/api/projects/" + ui.project))
    assert said["lists"] == [] and said["agent"] == "claude" and "git-workspace" in said["plugins"]
    assert ui("/api/projects/etc").status == ui("/api/projects/%2Fetc").status == 404  # not a configured project


def test_a_projects_settings_are_read_and_saved_to_its_file(ui):
    file = ui.tmp / "projects/proj.json"
    put = lambda config, **headers: ui(f"/api/projects/{ui.project}/config", json.dumps(config).encode(),  # noqa: E731
                                       "PUT", **headers)
    got = json.load(ui(f"/api/projects/{ui.project}/config"))
    assert (got["file"], got["exists"], got["config"]) == (str(file), True, {"repo": str(ui.tmp / "proj")})
    perms = next(p for p in got["plugins"] if p["name"] == "permissions")  # every plugin, as its manifest says
    assert perms["defaultEnabled"] is False and perms["description"] and perms["example"]["kvm"] is True
    assert [s["key"] for s in perms["settings"]] == ["sudo", "tools", "homeInstalls", "docker", "kvm"]
    assert any(s["key"] == "agent" for s in got["kernel"]["settings"])  # and the sandbox's own
    claude = next(a for a in got["agents"] if a["name"] == "claude")
    assert any(s["key"] == "effort" for s in claude["settings"])

    config = {"repo": "https://github.com/o/r", "agent": "claude", "agents": {"claude": {"effort": "high"}},
              "plugins": {"permissions": {"enabled": True, "kvm": True, "tools": ["apt"]}},
              "mine": [1]}  # whatever else the file holds is the page's to keep
    saved = json.load(put(config))
    assert saved["exists"] and saved["config"] == config == json.loads(file.read_text())
    assert file.read_text().endswith("}\n") and list((ui.tmp / "projects").iterdir()) == [file]

    for bad in ([], {"repo": 1}, {"plugins": []}, {"plugins": {"permissions": "on"}}, {"plugins": {"permissions": {"enabled": "maybe"}}},
                {"plugins": {"permissions": {"docker": "yes"}}},
                {"agents": []}, {"agents": {"claude": "high"}},
                # declared settings are checked against their type, wherever their owner keeps them
                {"agent": ["claude"]}, {"agents": {"claude": {"effort": "huge"}}},
                {"plugins": {"agent-workspace": {"cleanup": "yes"}}}, {"plugins": {"git-workspace": {"baseBranch": 1}}},
                {"plugins": {"dev-server": {"command": "make", "port": "80"}}}, {"plugins": {"project-setup": {"apt": "ripgrep"}}},
                {"plugins": {"dev-server": {"command": ["make"]}}},
                {"plugins": {"upstream-proxy": {"routes": [{"name": "a", "upstream": "https://x"}]}}},
                {"plugins": {"upstream-proxy": {"routes": [{"name": "a", "port": 70000, "upstream": "https://x"}]}}},
                {"plugins": {"upstream-proxy": {"routes": [{"name": "a", "port": 1, "upstream": "https://x",
                                                            "auth": {"type": "bearer", "credential": 7}}]}}}):
        bad = {"repo": "/r", **bad} if isinstance(bad, dict) and bad and "repo" not in bad else bad
        assert put(bad).status == 400
    assert json.loads(file.read_text()) == config  # none of them touched it
    assert ui("/api/projects/etc/config", b"{}", "PUT").status == ui("/api/projects/etc/config").status == 404
    assert ui(f"/api/projects/{ui.project}/config", b"{}").status == 405  # PUT, not POST
    assert put({}, Origin="http://evil.example").status == 403

    file.write_text("{not json")  # not ours to overwrite: fixed by hand first
    assert "not valid JSON" in json.load(ui(f"/api/projects/{ui.project}/config"))["error"]


def test_token_auth_takes_one_token_per_kind_of_its_kind_and_reads_old_files_migrated(ui):
    """The tokens list, checked as run.sh would: a kind each, of an authentication of that kind. An
    old file's github-auth section comes back as a token, and is refused when written as such."""
    auth = ui.tmp / ".config/claude-sandbox/auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"coder": {"type": "github-app"}, "data": {"type": "gcp-service-account"}}))
    auth.chmod(0o600)
    file = ui.tmp / "projects/proj.json"
    put = lambda plugins: ui(f"/api/projects/{ui.project}/config",  # noqa: E731
                             json.dumps({"repo": "/r", "plugins": plugins}).encode(), "PUT")
    got = json.load(ui(f"/api/projects/{ui.project}/config"))
    [tokens] = next(p for p in got["plugins"] if p["name"] == "token-auth")["settings"]
    assert tokens["kinds"] == ["github-app", "gcp-service-account"]  # their names: the variables are run.sh's
    good = {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}, {"kind": "gcp-service-account", "auth": "data"}]}}
    assert put(good).status == 200 and json.loads(file.read_text())["plugins"] == good
    for bad, says in (([{"kind": "github-app", "auth": "data"}], "'data' is a gcp-service-account, not a github-app"),
                      ([{"kind": "github-app", "auth": "coder"}, {"kind": "github-app", "auth": "coder"}], "one of each kind"),
                      ([{"kind": "github-app"}], "auth is required")):
        refused = put({"token-auth": {"tokens": bad}})
        assert refused.status == 400 and says in json.load(refused)["error"], bad
    refused = put({"github-auth": {"auth": "coder"}})
    assert refused.status == 400 and '.plugins["github-auth"] is retired' in json.load(refused)["error"]

    file.write_text(json.dumps({"repo": "/r", "plugins": {"github-auth": {"auth": "coder"}, "gcp-auth": {"enabled": True, "auth": "data"}}}))
    got = json.load(ui(f"/api/projects/{ui.project}/config"))
    assert got["config"]["plugins"] == good and len(got["migrated"]) == 2
    assert put(got["config"]["plugins"]).status == 200 and json.loads(file.read_text())["plugins"] == good  # saved anew


def test_projects_are_added_and_deleted_and_authentications_saved_readable_by_you_alone(ui):
    post = lambda path, body, method=None: ui(path, json.dumps(body).encode(), method)  # noqa: E731
    assert post("/api/projects", {"name": "new", "repo": "~/code/new"}).status == 201
    assert json.loads((ui.tmp / "projects/new.json").read_text()) == {"repo": "~/code/new"}
    assert json.load(ui("/api/state"))["projects"] == ["new", ui.project]
    assert json.load(ui("/api/projects"))["projects"] == ["new", ui.project]
    assert post("/api/projects", {"name": "new", "repo": "/r"}).status == 409  # there is one of that name
    for bad in ({"name": "../x", "repo": "/r"}, {"name": ".x", "repo": "/r"}, {"name": "x", "repo": 1}):
        assert post("/api/projects", bad).status == 400
    assert post("/api/projects", {"name": "scratch", "repo": " "}).status == 201  # no repo: an empty one in the container
    assert json.loads((ui.tmp / "projects/scratch.json").read_text()) == {}
    assert ui("/api/projects/scratch", method="DELETE").status == 200
    assert ui("/api/projects/new", method="DELETE").status == 200
    assert ui("/api/projects/new", method="DELETE").status == 404  # not there any more
    assert json.load(ui("/api/state"))["projects"] == [ui.project]

    file = ui.tmp / ".config/claude-sandbox/auth.json"
    got = json.load(ui("/api/auth"))
    files = file.parent / "auth-files"
    assert (got["file"], got["exists"], got["config"], got["files"]) == (str(file), False, {}, {})
    assert "auth-files" not in json.dumps(got)  # where the files are is never shown
    assert got["types"]["github-app"] == {"required": ["appId", "privateKeyFile"], "optional": ["host", "username"]}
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
    for bad in ([], {"x": "y"}, {"x": {"type": "nope"}}, {"x": {"type": "api-key"}}, {"a b": {"type": "ssh-key"}}):
        assert post("/api/auth", bad, "PUT").status == 400
    assert json.loads(file.read_text()) == entries

    # A file is uploaded to its place under the entry's name, readable by you alone; and deleted.
    upload = lambda where, data: ui(f"/api/auth/{where}", data, "PUT")  # noqa: E731
    got = json.load(upload("coder/files/privateKeyFile", b"-----BEGIN KEY-----\n"))
    key = files / "coder/privateKey"
    told = {"kind": "Key", "size": 20, "modified": int(key.stat().st_mtime)}  # what it is, never its bytes
    assert got == {"exists": True, "file": told} and key.read_bytes() == b"-----BEGIN KEY-----\n"
    assert key.stat().st_mode & 0o777 == 0o600 and key.parent.stat().st_mode & 0o777 == files.stat().st_mode & 0o777 == 0o700
    assert json.load(ui("/api/auth"))["files"] == {"coder": {"privateKeyFile": told}}
    hosts = files / "coder/knownHosts"
    hosts.write_bytes(b"# mine\ngithub.com ssh-ed25519 AAAA\n\nexample.org ssh-rsa AAAA\n")
    assert json.load(ui("/api/auth"))["files"]["coder"]["knownHostsFile"]["kind"] == "2 hosts"
    hosts.unlink()
    for pem, kind in ((b"-----BEGIN OPENSSH PRIVATE KEY-----", "OpenSSH private key"),
                      (b"-----BEGIN RSA PRIVATE KEY-----", "RSA private key"), (b"ssh-rsa AAAA", "Not a PEM key")):
        key.write_bytes(pem)
        assert authentications.describe_file(key, "privateKeyFile")["kind"] == kind
    for data, kind in ((b'{"type": "service_account"}', "Service-account key"), (b"{", "Not JSON")):
        key.write_bytes(data)
        assert authentications.describe_file(key, "credentialFile")["kind"] == kind
    key.write_bytes(b"-----BEGIN KEY-----\n")
    for where, data in (("coder/files/appId", b"x"), ("%2E%2E/files/privateKeyFile", b"x"),
                        ("coder/files/privateKeyFile", b""), ("coder/files/privateKeyFile", b"x" * (authentications.MAX_AUTH_FILE + 1))):
        assert upload(where, data).status == 400
    assert upload("..%2Fx/files/privateKeyFile", b"x").status == 404  # a name has no "/": no such path
    assert not (file.parent / "x").exists() and key.read_bytes() == b"-----BEGIN KEY-----\n"
    assert json.load(ui("/api/auth/coder/files/privateKeyFile", method="DELETE"))["exists"] is False
    assert not key.exists() and json.load(ui("/api/auth"))["files"] == {}
    assert ui("/api/auth/coder/files/privateKeyFile", b"k", "PUT", Origin="http://evil.example").status == 403


def test_a_session_outlives_its_tabs_until_stopped_or_deleted(tmp_path, monkeypatch):
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\necho "$*" >>"{tmp_path}/docker-calls"\n')
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(processes, "command", lambda *_: ["sleep", "30"])
    monkeypatch.setattr(chat_api, "KEEPALIVE", 0.2)
    server = main.serve(0, configured(tmp_path, monkeypatch))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    post = lambda path, method="POST": urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        base + path, b"", headers={"Origin": base}, method=method), timeout=5)
    stopped = sessions.start(str(tmp_path), "resume", "0a1b2c")
    deleted = sessions.start(str(tmp_path), "resume", "3d4e5f")
    try:
        urllib.request.urlopen(f"{base}/api/sessions/{stopped.id}/events", timeout=5).close()
        for _ in range(10):  # a few keepalives: the closed tab is long noticed
            time.sleep(0.1)
        assert (stopped.exit, stopped.listeners) == (None, [])  # the tab is let go, the session runs on

        post(f"/api/sessions/{stopped.id}/stop")
        post(f"/api/sessions/{deleted.id}", "DELETE")  # still running: stopped first
        calls = tmp_path / "docker-calls"
        for _ in range(50):
            if None not in (stopped.exit, deleted.exit) and len(calls.read_text().splitlines()) == 2 \
                    and not deleted.dir.exists():
                break
            time.sleep(0.1)
        assert sorted(calls.read_text().splitlines()) == ["rm -f sandbox-0a1b2c", "rm -f sandbox-3d4e5f"]
        assert list(state.sessions) == [stopped.id]  # the stopped one stays listed, to read and resume
        assert not deleted.dir.exists()  # what it held let go of once it had ended
    finally:
        stopped.stop()
        deleted.stop()
        server.shutdown()
        state.sessions.clear()


def test_a_chat_streams_its_events_and_takes_answers_and_interrupts(chat, tmp_path, monkeypatch):
    server = main.serve(0, configured(tmp_path, monkeypatch))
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
        assert read(lambda e: e["type"] == "ready")["efforts"] == ["low", "medium", "high"]
        assert post(f"/api/sessions/{s['id']}/messages", {"text": "ask me"}) == 200
        asked = read(lambda e: e["type"] == "ask")
        assert read(lambda e: e["type"] == "status")["state"] == "question"
        assert post(f"/api/sessions/{s['id']}/questions/{asked['id']}/answer", {"answers": {"Which database?": "SQLite"}}) == 200
        assert read(lambda e: e["type"] == "text" and e["id"] == "a1")["text"] == "Going with **SQLite**."
        with state.lock:  # the answer is kept with its question, for a page opened later
            assert [(e["answers"], e.get("done")) for e in live.events if e["type"] == "ask"] == [
                ({"Which database?": "SQLite"}, True)]
        read(lambda e: e["type"] == "status" and e["state"] == "idle")

        assert post(f"/api/sessions/{s['id']}/messages", {"text": "a long one"}) == 200
        read(lambda e: e["type"] == "tool" and e["name"] == "Bash")
        assert live.json()["activity"] == "Bash: Wait a long time"
        assert post(f"/api/sessions/{s['id']}/interrupt") == 200
        assert read(lambda e: e["type"] == "result" and e["id"] == "b2")["error"] is True
        assert post(f"/api/sessions/{s['id']}/model", {"id": "opus"}, method="PUT") == 200
        assert read(lambda e: e["type"] == "model")["id"] == "opus"

        assert post(f"/api/sessions/{s['id']}/messages", {"text": "  "}) == 400        # not a message
        assert post(f"/api/sessions/{s['id']}/model", {"id": "opus"}) == 405           # PUT, not POST
        assert post("/api/sessions/nosuch/messages", {"text": "x"}) == 404             # no such session
        for gone in ("input", "resize?cols=80&rows=24", "prompt"):                     # no terminals; messages, not prompts
            assert post(f"/api/sessions/{s['id']}/{gone}") == 404
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{base}/api/sessions/{s['id']}/stream", timeout=5)  # nor a terminal's stream
        assert e.value.code == 404
        assert post(f"/api/sessions/{s['id']}/messages", {"text": "x"}, "http://evil.example") == 403  # nor another site's page
    finally:
        live.stop()
        chat.until(live, lambda s: s.exit is not None)
        server.shutdown()


def test_serve_oauth_runs_the_server_behind_the_proxy_and_ends_with_it(tmp_path):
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
           "OAUTH2_PROXY_CLIENT_ID": "x", "OAUTH2_PROXY_CLIENT_SECRET": "s", "OAUTH2_PROXY_COOKIE_SECRET": "c" * 32}
    script = [str(REPO / "src/server/serve-oauth.sh"), "--host", "box.example.com"]
    missing = {k: v for k, v in env.items() if k != "OAUTH2_PROXY_COOKIE_SECRET"}
    assert subprocess.run(script, env=missing, capture_output=True).returncode == 2
    p = subprocess.Popen([*script, "--", "--extra"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        assert args.rstrip().endswith("--extra --cookie-name=_oauth2_proxy")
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


def test_each_of_a_chats_commands_is_a_resource_of_its_own(tmp_path, monkeypatch):
    """What the page asks of a chat, by method and path, reaches the session as the command it means."""
    told = []

    class Chat:
        id, exit = "c1", None

        def tell(self, command):
            told.append(("tell", command))

        def side(self, sid, text, close=False):
            told.append(("side", sid, text, close))
            return sid or "1"

        def prompt(self, text, images=None, files=None, nonce=None):
            if text == "fails":
                raise OSError("disk full")
            if text == "late":
                raise errors.Conflict("this session has ended: resume it to go on")
            told.append(("prompt", text, images, files, nonce))

    monkeypatch.setitem(state.sessions, "c1", Chat())
    call = api_server(tmp_path, monkeypatch)
    try:
        for method, path, body, want, status, answer in [
            ("POST", "messages", {"text": "hi", "nonce": "n1"}, ("prompt", "hi", None, None, "n1"), 200, {}),
            ("POST", "interrupt", None, ("tell", {"type": "interrupt"}), 200, {}),
            ("POST", "questions/q7/answer", {"answers": {"A?": "b"}}, ("tell", {"type": "answer", "id": "q7", "answers": {"A?": "b"}}), 200, {}),
            ("POST", "questions/q7/answer", {"cancel": True}, ("tell", {"type": "answer", "id": "q7", "cancel": True}), 200, {}),
            ("PUT", "model", {"id": "opus"}, ("tell", {"type": "model", "id": "opus"}), 200, {}),
            ("PUT", "effort", {"level": "high"}, ("tell", {"type": "effort", "level": "high"}), 200, {}),
            ("DELETE", "tasks/t3", None, ("tell", {"type": "task", "id": "t3"}), 200, {}),
            ("POST", "calls/toolu_1/background", None, ("tell", {"type": "background", "id": "toolu_1"}), 200, {}),
            ("POST", "sides", {"text": "why?"}, ("side", None, "why?", False), 201, {"id": "1"}),
            ("POST", "sides/2/messages", {"text": "and?"}, ("side", "2", "and?", False), 200, {"id": "2"}),
            ("POST", "sides/2/interrupt", None, ("tell", {"type": "interrupt", "side": "2"}), 200, {}),
            ("DELETE", "sides/2", None, ("side", "2", None, True), 200, {}),
        ]:
            told.clear()
            got = call(method, f"/api/sessions/c1/{path}", body)
            assert (got[0], got[1], told) == (status, answer, [want]), (method, path)
        assert call("POST", "/api/sessions/c1/messages", {"text": "late"})[:2] == (409, {"error": "this session has ended: resume it to go on"})
        assert call("POST", "/api/sessions/c1/messages", {"text": "fails"})[:2] == (500, {"error": "disk full"})
        assert call("POST", "/api/sessions/c1/messages", b"[1]")[0] == 400  # a JSON object, or nothing
        assert call("POST", "/api/sessions/c1/messages", b"{")[0] == 400
        status, _, headers = call("POST", "/api/sessions/c1/model", {"id": "opus"})
        assert (status, headers["Allow"]) == (405, "PUT")
        assert call("GET", "/api/sessions/c2/events")[0] == 404  # no such session
        assert call("GET", "/api/nothing")[0] == 404
    finally:
        call.server.shutdown()
        state.sessions.clear()


def test_the_api_describes_itself_as_openapi(tmp_path, monkeypatch):
    call = api_server(tmp_path, monkeypatch)
    try:
        status, spec, _ = call("GET", "/api/openapi.json")
        assert status == 200 and spec["openapi"].startswith("3.")
        assert {"/api/sessions", "/api/sessions/{sid}/messages", "/api/projects/{name}/config", "/api/auth"} <= set(spec["paths"])
        assert "/" not in spec["paths"] and "/chat" not in spec["paths"]  # the pages are not API
        message = spec["components"]["schemas"]["Message"]
        assert message["required"] == ["text"] and "nonce" in message["properties"]
    finally:
        call.server.shutdown()


def test_the_pages_types_are_generated_from_the_apis_description_and_current():
    """web/src/api/schema.ts is what api_types.py makes of models.py: a shape changed on one side and
    not the other fails here, in CI, rather than in the page."""
    import api_types
    assert (UI / "src/api/schema.ts").read_text() == api_types.generated(), \
        "web/src/api/schema.ts out of date: run `npm run api-types` in web"


def test_the_type_generator_writes_each_kind_of_schema():
    import api_types
    ts = api_types.ts
    assert ts({"anyOf": [{"type": "string"}, {"type": "null"}]}) == "string | null"
    assert ts({"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "number"}]}}) == "(string | number)[]"
    assert ts({"type": "array", "items": {"$ref": "#/components/schemas/Item"}}) == "Item[]"
    assert ts({"type": "object", "additionalProperties": {"type": "integer"}}) == "Record<string, number>"
    assert ts({"type": "object"}) == "Record<string, unknown>"
    assert ts({}) == "unknown" and ts({"const": "chat", "type": "string"}) == '"chat"'
    assert ts({"enum": ["a", "b"], "type": "string"}) == '"a" | "b"' and ts({"tsType": "Json", "type": "object"}) == "Json"
    out = api_types.interface("Thing", {"description": "A thing.", "required": ["id"], "additionalProperties": True,
                                        "properties": {"id": {"type": "string"}, "odd-name": {"type": "boolean", "description": "Odd."}}})
    assert out == ('/** A thing. */\nexport interface Thing {\n  id: string;\n  /** Odd. */\n  "odd-name"?: boolean;\n'
                   '  [key: string]: unknown;\n}\n')


def test_an_agents_sign_in_over_http_redirects_to_its_link_and_takes_its_code_once(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    call = api_server(tmp_path, monkeypatch)
    try:
        status, _, headers = call("GET", "/api/agents/a/sign-in")  # a link the page follows: no fetch
        assert (status, headers["Location"]) == (302, "https://claude.com/x?a=1")
        assert call("POST", "/api/agents/a/sign-in", {"code": "good"})[:2] == (200, {})
        assert call("POST", "/api/agents/a/sign-in", {"code": "good"})[:2] == (409, {"error": "no sign-in under way: start it again"})
        assert call("GET", "/api/agents/a/sign-in-status")[0] == 400  # it declares no sign-in check
        (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signedIn": ["cli"]}))
        signing_agent.write_text("#!/bin/sh\nexit 0\n")
        assert call("GET", "/api/agents/a/sign-in-status")[:2] == (200, {"signedIn": True})
    finally:
        call.server.shutdown()
