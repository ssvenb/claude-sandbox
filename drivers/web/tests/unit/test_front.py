"""drivers/web/front.py: a demo's name, the guard, a run's plugin server under /plugins/<name>/<run id>/, what a page loads."""
import asyncio
import socket
import warnings

import front
import pytest
from api.common import Conf
from domain import demos, plugins, state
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


def test_an_allowed_dot_domain_takes_any_name_under_it_but_one_of_a_demos_form():
    """WEB-122."""
    assert front.allowed({".example.com"}, "x.example.com") and front.allowed({".example.com"}, "0a1b2c-0.example.com")  # no port 0
    assert not front.allowed({".example.com"}, "0a1b2c-8790.example.com") and not front.allowed({".example.com"}, "0a1b2c-8790.box.example.com")
    assert not front.allowed({".example.com"}, "example.com.evil") and not front.allowed({".example.com"}, "xexample.com")
    assert not front.allowed({"box.example.com"}, "x.box.example.com") and not front.allowed({"box.example.com"}, "0a1b2c-80.box.example.com")
    assert front.allowed({"0a1b2c-80.box.example.com"}, "0a1b2c-80.box.example.com")  # its own, as a demo itself (WEB-25)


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

    async def relay(scope, receive, send, open_socket, secret=None, drop_cookies=False):
        relayed.append((scope["path"], secret, drop_cookies, open_socket))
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


def test_a_runs_plugin_server_is_started_on_first_use_and_relayed_to_with_its_secret(through, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as server:
        host, port = server.getsockname()
        monkeypatch.setattr(plugins, "plugin_server", lambda name, run_id: {"host": host, "port": port, "secret": f"{name}-{run_id}"})
        assert through.get("/plugins/vs-code/0a1b2c/?folder=/x").text == "relayed"
        assert through.get("/plugins/vs-code/0a1b2c").text == "relayed"
        assert through.get("/plugins/vs-code/ffffff/").text == "relayed"  # another run's, its own
        assert through.get("/pluginsx").text == "app"
        assert [(p, secret, drop, where()) for p, secret, drop, where in through.relayed] == [
            ("/plugins/vs-code/0a1b2c/", "vs-code-0a1b2c", False, (host, port)),
            ("/plugins/vs-code/0a1b2c", "vs-code-0a1b2c", False, (host, port)),
            ("/plugins/vs-code/ffffff/", "vs-code-ffffff", False, (host, port))]
        with through.relayed[0][3](ws=True) as c:  # a WebSocket's: a connection of its own
            assert c.getpeername() == (host, port)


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


@pytest.fixture
def demo(monkeypatch):
    """The one live demo: port 3000 of run 0a1b2c, a server on this machine in its container's place."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(demos, "live", lambda: {("0a1b2c", 3000): server.getsockname()})
        yield server.getsockname()


@pytest.mark.parametrize("signed_in", [False, True])
def test_a_live_demos_name_is_relayed_to_it_without_our_guard(through, demo, signed_in):
    """WEB-330, WEB-22, SEC-75: the sign-in's cookies taken out behind it alone."""
    through.conf.subdomains = signed_in
    for host in ("0a1b2c-3000.box.example.com", "0a1b2c-3000.testserver:9443"):
        assert through.get("/x", headers={"Host": host, "Origin": "https://elsewhere.example"}).text == "relayed"
    path, secret, drop, open_port = through.relayed[-1]
    assert (path, secret, drop, open_port()) == ("/x", None, signed_in, demo)
    with open_port(ws=True) as c:  # a WebSocket's: a connection of its own
        assert c.getpeername() == demo


@pytest.mark.parametrize("name", ["box.example.com", "x.wild.example"])
@pytest.mark.parametrize("which", ["0a1b2c-1", "ffffff-3000", "0a1b2c-99999"])
def test_a_demos_name_with_no_live_demo_is_a_bad_gateway_never_a_page_of_ours(through, demo, name, which):
    """WEB-249, SEC-112: under a name of ours, one under a listed .domain (WEB-122) too."""
    through.conf.hosts.add(".wild.example")
    assert through.get("/api/state", headers={"Host": f"{which}.{name}"}).text == "relayed"
    run_id, port = which.split("-")
    with pytest.raises(ValueError, match=f"no live session's demo has port {port} of run {run_id}"):  # relay() answers it 502
        through.relayed[-1][3]()


def test_a_demos_name_under_a_name_not_ours_is_forbidden_and_so_is_a_live_ones_under_a_dot_domain(through, demo):
    """SEC-75; WEB-330 relays under the names of WEB-242 and WEB-05 alone."""
    through.conf.hosts.add(".wild.example")
    for host in ("0a1b2c-3000.evil.example", "0a1b2c-1.evil.example", "0a1b2c-3000.x.wild.example", "0a1b2c-3000.wild.example"):
        assert through.get("/x", headers={"Host": host}).status_code == 403, host
    assert through.relayed == []


def test_a_server_that_is_a_demo_itself_answers_on_its_own_name(through, demo):
    """WEB-25: main.py lists it whole; its guard holds there."""
    through.conf.hosts.add("0d1e2f-5173.box.example.com")
    host = "0d1e2f-5173.box.example.com"
    assert through.get("/x", headers={"Host": host}).text == "app"
    assert through.get("/x", headers={"Host": host, "Origin": "https://elsewhere.example"}).status_code == 403
    assert through.get("/x", headers={"Host": "0d1e2f-1.box.example.com"}).text == "relayed"


def test_what_is_not_a_request_goes_straight_to_the_app():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope)
    asyncio.run(front.Front(app, Conf(set(), False, None, None))({"type": "lifespan"}, None, None))
    assert seen == [{"type": "lifespan"}]
