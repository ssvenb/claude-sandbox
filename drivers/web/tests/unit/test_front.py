"""drivers/web/front.py: the guard, a run's plugin server under /plugins/<name>/<run id>/, a run's demo subdomain, what a page loads."""
import asyncio
import socket
import warnings

import front
import pytest
from api.common import Conf
from domain import plugins, state
from infra import paths
from starlette.responses import PlainTextResponse

with warnings.catch_warnings():  # its httpx, which it would have be httpx2
    warnings.simplefilter("ignore")
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

HOSTS = {"127.0.0.1", "localhost", "[::1]", "box.vpn.example"}


@pytest.mark.parametrize("host, origin, through", [
    ("127.0.0.1:8787", None, True),
    ("127.0.0.1:8787", "http://127.0.0.1:8787", True),
    ("127.0.0.1", "https://127.0.0.1", True),                 # behind a TLS proxy (serve-oauth.py)
    ("127.0.0.1:45319", None, True),                          # a proxy may put the page on another port
    ("box.vpn.example", "http://box.vpn.example", True),
    ("evil.example", None, False),                            # DNS rebinding
    ("127.0.0.1:8787", "http://evil.example", False),         # another site's page
    ("127.0.0.1:1", "http://127.0.0.1:2", False),             # another port's page
    ("127.0.0.1", "https://evil.example", False),
    ("", None, False),
    ("[::1]", None, True),                                    # IPv6 loopback, its port or not (WEB-242)
    ("[::1]:8787", "http://[::1]:8787", True),
    ("[::2]:8787", None, False),
])
def test_only_our_own_page_gets_past_the_guard(monkeypatch, host, origin, through):
    monkeypatch.setattr(state, "page_origin", None)
    headers = {"host": host, **({"origin": origin} if origin else {})}
    assert front.guard(Conf(HOSTS, False, None, None), headers) is through
    assert state.page_origin == ((origin or f"http://{host}") if through else None)


def test_the_page_is_remembered_where_a_tls_proxy_put_it(monkeypatch):
    monkeypatch.setattr(state, "page_origin", None)
    front.guard(Conf(HOSTS, False, None, None), {"host": "127.0.0.1", "x-forwarded-proto": "https"})
    assert state.page_origin == "https://127.0.0.1"


def test_an_allowed_dot_domain_takes_any_name_under_it():
    # A demo of this server, reached as <RUN_ID>-<port>.box.example.com through another's relay.
    assert front.allowed({".box.example.com"}, "0a1b2c-8790.box.example.com")
    assert not front.allowed({".box.example.com"}, "box.example.com.evil") and not front.allowed({".box.example.com"}, "xbox.example.com")
    assert front.allowed({"box.example.com"}, "0a1b2c-8790.box.example.com")  # a demo of it, behind its relay
    assert not front.allowed({"box.example.com"}, "x.box.example.com") and not front.allowed({"box.example.com"}, "0a1b2c-8790.evil.example")
    assert not front.allowed({"box.example.com"}, "0a1b2c-0.box.example.com") and not front.allowed({"box.example.com"}, "0A1B2C-80.box.example.com")


@pytest.fixture
def dist(tmp_path, monkeypatch):
    """A build: its index.html, a script and a style, a file it does not serve, and a link out of it."""
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<div id=root>")
    (root / "assets/app.js").write_text("js")
    (root / "assets/app.css").write_text("css")
    (root / "assets/notes.md").write_text("")
    (tmp_path / "secret.js").write_text("")
    (root / "assets/out.js").symlink_to(tmp_path / "secret.js")
    monkeypatch.setattr(paths, "DIST", root)
    return root


def test_what_the_build_made_for_the_pages_is_served(dist):
    assert front.static("/assets/app.js") == dist / "assets/app.js"
    assert front.static("/assets/x/../app.css") == dist / "assets/app.css"


@pytest.mark.parametrize("path", ["/index.html", "/assets/notes.md", "/assets/nope.js", "/assets", "/../secret.js", "/assets/../../secret.js",
                                  "/assets/out.js", "assets/app.js", "/assets\\app.js", "/assets/app.js\0"])
def test_nothing_else_is_served_as_a_pages_file(dist, path):
    assert front.static(path) is None


@pytest.fixture
def through(monkeypatch, dist):
    """A client of Front before an app that answers "app", with what it relayed (relay stood in for)."""
    relayed = []

    async def relay(scope, receive, send, open_socket, uds=None, drop_cookies=False):
        relayed.append((scope["path"], uds, drop_cookies, open_socket))
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 4000})
        await PlainTextResponse("relayed")(scope, receive, send)
    monkeypatch.setattr(front, "relay", relay)
    monkeypatch.setattr(state, "described", {})

    async def app(scope, receive, send):
        assert scope["sandbox"] is conf
        await PlainTextResponse("app")(scope, receive, send)
    conf = Conf({"testserver", "box.example.com"}, False, None, None)
    client = TestClient(front.Front(app, conf))
    client.conf, client.relayed = conf, relayed
    return client


def test_a_request_past_the_guard_reaches_the_app_or_a_pages_file(through):
    assert through.get("/api/state").text == "app"
    got = through.get("/assets/app.js")
    assert got.text == "js" and got.headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert through.head("/assets/app.css").headers["Content-Type"] == "text/css; charset=utf-8"
    assert through.post("/assets/app.js").text == "app"  # a file is read, never posted to
    assert through.get("/index.html").text == "app"


def test_a_request_from_another_site_is_forbidden_and_logged(through, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")  # a refusal answered with its reason: at debug (LOG-31)
    got = through.get("/api/state", headers={"Origin": "http://evil.example"})
    assert (got.status_code, got.json()) == (403, {"error": "forbidden"})
    assert "forbidden: Host='testserver' Origin='http://evil.example' GET /api/state" in capsys.readouterr().err
    with pytest.raises(WebSocketDisconnect) as e, through.websocket_connect("/plugins/p/ws", headers={"Origin": "http://evil.example"}):
        pass
    assert e.value.code == 1008 and through.relayed == []


def test_a_runs_plugin_server_is_started_on_first_use_and_relayed_to_on_its_socket(through, monkeypatch):
    monkeypatch.setattr(plugins, "plugin_server", lambda name, run_id: f"/run/{name}-{run_id}/socket")
    assert through.get("/plugins/vs-code/0a1b2c/?folder=/x").text == "relayed"
    assert through.get("/plugins/vs-code/0a1b2c").text == "relayed"
    assert through.get("/plugins/vs-code/ffffff/").text == "relayed"  # another run's, its own
    assert through.get("/pluginsx").text == "app"
    assert [(p, uds, drop) for p, uds, drop, _ in through.relayed] == [
        ("/plugins/vs-code/0a1b2c/", "/run/vs-code-0a1b2c/socket", False),
        ("/plugins/vs-code/0a1b2c", "/run/vs-code-0a1b2c/socket", False),
        ("/plugins/vs-code/ffffff/", "/run/vs-code-ffffff/socket", False)]


@pytest.mark.parametrize("path", ["/plugins/vs-code/", "/plugins/vs-code", "/plugins/vs-code/0A1B2C/", "/plugins/vs-code/x/"])
def test_a_plugin_server_without_a_run_is_a_bad_gateway(through, monkeypatch, path):
    monkeypatch.setattr(plugins, "plugin_server", lambda *_: pytest.fail("started"))
    got = through.get(path)
    assert got.status_code == 502 and "/plugins/<plugin>/<run id>/" in got.json()["error"]


def test_a_plugins_server_not_declared_yet_is_unavailable_for_now(through, monkeypatch):
    """#277 review: its part of the project's view has not come yet: 503, to try again shortly."""
    def early(name, run_id):
        raise plugins.NotReady(f"{name}'s part of project p's view has not come yet: try again in a moment")
    monkeypatch.setattr(plugins, "plugin_server", early)
    got = through.get("/plugins/vs-code/0a1b2c/")
    assert (got.status_code, got.headers["retry-after"]) == (503, "5")
    assert got.json() == {"error": "vs-code's part of project p's view has not come yet: try again in a moment"}
    with pytest.raises(WebSocketDisconnect) as e, through.websocket_connect("/plugins/vs-code/0a1b2c/ws"):
        pass
    assert e.value.code == 1013


def test_a_plugins_server_that_will_not_start_is_a_bad_gateway(through, monkeypatch):
    def fail(name, run_id):
        raise ValueError(f"no session of run {run_id} here has a server of the plugin {name}")
    monkeypatch.setattr(plugins, "plugin_server", fail)
    got = through.get("/plugins/github-auth/0a1b2c/")
    assert (got.status_code, got.json()) == (502, {"error": "no session of run 0a1b2c here has a server of the plugin github-auth"})
    with pytest.raises(WebSocketDisconnect) as e, through.websocket_connect("/plugins/github-auth/0a1b2c/ws"):
        pass
    assert e.value.code == 1011


def test_a_runs_published_port_is_its_subdomain_relayed_without_our_guard_only_where_we_relay_demos(through, monkeypatch):
    monkeypatch.setattr(plugins, "published", lambda run_id, port: ("127.0.0.1", port + 1) if run_id == "0a1b2c" else None)
    demo = {"Host": "0a1b2c-3000.box.example.com", "Origin": "https://elsewhere.example"}
    assert through.get("/x", headers=demo).status_code == 403  # this server as a demo: not ours to relay
    through.conf.subdomains = True
    assert through.get("/x", headers=demo).text == "relayed"
    [(path, uds, drop, open_port)] = through.relayed
    assert (path, uds, drop, open_port()) == ("/x", None, True, ("127.0.0.1", 3001))
    assert through.get("/x", headers={"Host": "0a1b2c-3000.evil.example"}).status_code == 403  # not our name
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(plugins, "published", lambda run_id, port: server.getsockname())
        with open_port(ws=True) as c:  # a WebSocket's: a connection of its own
            assert c.getpeername() == server.getsockname()


def test_what_is_not_a_request_goes_straight_to_the_app():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope)
    asyncio.run(front.Front(app, Conf(set(), False, None, None))({"type": "lifespan"}, None, None))
    assert seen == [{"type": "lifespan"}]
