"""Acceptance tests of who gets past the port of a run's VS Code container (REQUIREMENTS.md › Web UI › VS Code: WEB-116; SECURITY.md: SEC-114): asked as whoever reaches that port asks it, a process of this machine that
connects to the container's address. The session, its run and the stand-in docker, whose VS Code container is a real one in which the plugin's own program has the port and `code` is a stand-in: vscode_run.py. The
container itself and how the web UI server gets there: test_vscode_access.py, drivers/web's test_page_commands.py; all of it on the services' stack: tests/real/acceptance/stack/test_stack_vscode.py."""
import http.client
import json
import os
import socket

import pytest
from support.harness import load

from acceptance import real_docker, vscode_code
from acceptance.entered import Kept

access = load("tests/real/acceptance/pages/test_vscode_access.py")
vscode_run = access.vscode_run

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
PAGE, BASE = "X-Claude-Sandbox-Page", "/plugins/vs-code/0a1b2c"
UPGRADE = access.access.UPGRADE
ui, home, server = access.ui, access.home, access.server  # the fixtures, by name


@pytest.fixture
def code(ui):  # noqa: F811
    """`code()`: the run's VS Code, brought up in the test itself: `.where` its {"host", "port", "secret"}, `.got()` what `code` in its container was asked, `.ask(…)`."""
    real_docker.needed()
    ui.viewed()
    docker = access.stand_in_docker(ui)

    class Code:
        def __init__(self):
            self.where = vscode_run.reached_at(access.a_run(ui, docker=docker), "vs-code")

        def got(self) -> list[dict]:
            return vscode_run.code_got(docker)

        def ask(self, path: str, method="GET", body=None, conn=None, **headers):
            """(status, body) of one request at the port, on `conn` where it is given."""
            c = conn or http.client.HTTPConnection(self.where["host"], self.where["port"], timeout=30)
            try:
                c.request(method, path, body=body, headers=headers)
                r = c.getresponse()
                return r.status, b"" if r.status == 101 else r.read()
            finally:
                if conn is None:
                    c.close()
    return Code


def without(secret: str) -> dict:
    """{what a request without the server's secret says: its headers}"""
    return {"nothing": {}, "an empty secret": {PAGE: ""}, "another secret": {PAGE: "0" * len(secret)}, "all but its last character": {PAGE: secret[:-1]}, "the secret and one more": {PAGE: secret + "0"},
            "the secret in another header": {"Authorization": f"Bearer {secret}", "X-Claude-Sandbox-Pages": secret}, "the secret in a cookie": {"Cookie": f"{PAGE}={secret}; vscode-tkn={secret}"}}


def test_WEB_116_SEC_114_a_request_without_the_secret_is_answered_403_and_none_of_it_comes_to_vs_code(code):
    """WEB-116, SEC-114: whatever is asked, by whichever method and with a body, below VS Code's path or beside it, a WebSocket among it: without the secret, with another, or with it in the wrong place, it is answered
    403, and VS Code hears nothing of it; with the secret VS Code answers the same."""
    code = code()
    secret = code.where["secret"]
    for n, (what, headers) in enumerate(without(secret).items()):
        for path in (f"{BASE}/?refused={n}", f"/?refused={n}", f"{BASE}/static/out/vs/code.js?refused={n}&{PAGE}={secret}&tkn={secret}"):
            for how in ({}, {"method": "POST", "body": b"refused"}, {"method": "HEAD"}, {"method": "OPTIONS"}, UPGRADE):
                status, said = code.ask(path, **how, **headers)
                assert status == 403, f"WEB-116: with {what}, {how or 'a GET'} of {path.partition('?')[0]}: {status} {said[:300]}"
    let_in = {"GET": code.ask(f"{BASE}/?let-in", **{PAGE: secret}), "POST": code.ask(f"{BASE}/?let-in", method="POST", body=b"x", **{PAGE.lower(): secret})}
    assert {how: (status, said.split(b"\r\n")[0]) for how, (status, said) in let_in.items()} == {how: (200, f"{how} {BASE}/?let-in HTTP/1.1".encode()) for how in let_in}, f"WEB-116: with the secret: {let_in}"
    assert code.ask(f"{BASE}/ws?let-in", **UPGRADE, **{PAGE: secret})[0] == 101, "WEB-116: with the secret no WebSocket is opened"
    got = code.got()
    assert not [g for g in got if "refused" in g["path"]], f"WEB-116: VS Code was handed {[g for g in got if 'refused' in g['path']]}"
    assert [g["method"] for g in got if "let-in" in g["path"]] == ["GET", "POST", "GET"], got


def test_WEB_116_each_request_of_a_connection_is_looked_at_not_the_first_alone(code):
    """WEB-116: on a connection that is kept, a request with the secret is answered, and the next one without it is not: 403, or the connection is over; two sent at once, the second without the secret, neither.
    VS Code gets none of those."""
    code = code()
    secret, (host, port) = code.where["secret"], (code.where["host"], code.where["port"])
    kept = http.client.HTTPConnection(host, port, timeout=30)
    try:
        assert code.ask(f"{BASE}/?let-in", conn=kept, **{PAGE: secret})[0] == 200
        try:
            status = code.ask(f"{BASE}/?refused", conn=kept)[0]
        except (ConnectionError, http.client.HTTPException):
            status = 403  # its connection was over with the first
        assert status == 403, "WEB-116: the second request of a connection needs no secret"
    finally:
        kept.close()
    one = f"GET {BASE}/?let-in HTTP/1.1\r\nHost: x\r\n{PAGE}: {secret}\r\n\r\n"
    two = f"GET {BASE}/?refused HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
    with socket.create_connection((host, port), 30) as s:
        s.sendall((one + two).encode())
        said = b""
        while more := s.recv(65536):
            said += more
    assert said.count(b"HTTP/1.1 200") == 1 and b"?refused" not in said, f"WEB-116: two requests at once: {said[:1500]}"
    assert not [g for g in code.got() if "refused" in g["path"]], f"WEB-116: VS Code was handed {code.got()}"


def test_SEC_114_WEB_110_vs_code_is_reached_through_the_web_ui_server_from_its_first_request_on(ui, code):  # noqa: F811
    """WEB-110, SBX-23, SEC-114: VS Code's first request through the web UI server is answered, a browser's own header or not, and a WebSocket opens: the server is there once it is said to be, though `code` takes its
    time to serve."""
    code()
    from websockets.sync.client import connect
    got = ui(f"{BASE}/?folder=/workspace", **{PAGE: "forged"})
    assert got.status == 200 and got.read().startswith(f"GET {BASE}/?folder=/workspace ".encode()), f"WEB-110: {got.status}"
    base = got.geturl().split("/plugins/")[0]
    with connect(f"ws{base.removeprefix('http')}{BASE}/ws", origin=base, open_timeout=60) as ws:
        assert ws.recv(timeout=60) == vscode_code.WS


SIGN_INS = ["_oauth2_proxy=signed", "_oauth2_proxy_0=part", "_oauth2_proxy_1=part", "_oauth2_proxy_csrf=c", "_oauth2_proxy_csrf_a1b2=c"]


@pytest.mark.parametrize("how", ["a request", "a WebSocket"])
def test_WEB_22_behind_the_sign_in_vs_code_gets_none_of_the_sign_ins_cookies(own_services, home, server, how):  # noqa: F811
    """WEB-22: behind the sign-in, a request for the run's VS Code, and a WebSocket to it, comes to VS Code without every cookie whose name begins with `_oauth2_proxy`: the sign-in's, its split parts and its CSRF cookie; the browser's other cookies, VS Code's own among them, come along."""
    real_docker.needed()
    docker = home / "bin/docker"
    docker.parent.mkdir()
    docker.write_text(vscode_run.DOCKER)
    docker.chmod(0o755)
    (Kept(home) / "projects/proj.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {"vs-code": {"enabled": True}}}))
    env = {"PATH": f"{home}/bin:{os.environ['PATH']}", "HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_run.engine(docker)}
    (home / "engine.sock").symlink_to(env["DOCKER_HOST"].removeprefix("unix://"))
    started = server("--port", 0, "--allow-host", "box.example.com", env={**env, "SANDBOX_WEB_SUBDOMAINS": "1"})
    assert started.port, started.said
    run = vscode_run.Running(home, env, wait=lambda sid: vscode_run.listed(lambda path: json.loads(access.ask(started.port, path)[1]), sid))
    try:
        cookies = "; ".join([SIGN_INS[0], "vscode-tkn=its-own", *SIGN_INS[1:], "theirs=_oauth2_proxy"])
        said = {"host": "box.example.com", "origin": "https://box.example.com", "Cookie": cookies}
        assert access.until(lambda: access.ask(started.port, f"{BASE}/", **{**said, "Cookie": "up=1"})[0] == 200, 60, 0.5), access.ask(started.port, f"{BASE}/")
        status, text, _ = access.ask(started.port, f"{BASE}/{'ws' if how == 'a WebSocket' else ''}?looked-at", **said, **(UPGRADE if how == "a WebSocket" else {}))
        assert status == (101 if how == "a WebSocket" else 200), f"WEB-22: {status} {text[:300]}"
        [got] = [g for g in vscode_run.code_got(docker) if "looked-at" in g["path"]]
        assert sorted(c.strip() for line in got["cookie"] for c in line.split(";")) == ["theirs=_oauth2_proxy", "vscode-tkn=its-own"], f"WEB-22: VS Code is handed {got['cookie']}"
    finally:
        run.stop()
