"""Fixtures of the acceptance tests of the real plugins' and agents' pages, in a real browser (in CI: tests/acceptance/ci.json): the dashboard (`board`), over this checkout as it is, and the settings
form (`settings`) with a stand-in GitHub over TLS that token-auth's `suggest` (github-app/permissions.py, unchanged) asks with the App's key.
Skipped without Playwright, as web/tests/e2e is."""
import http.server
import json
import re
import ssl
import threading
import types

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from support.board import _no_google_fonts, board as _board, browser  # noqa: F401
from support.harness import REPO, load

from acceptance.entered import keep_login, served
from acceptance.services import own_block  # noqa: F401

settings_page = load("web/tests/e2e/acceptance/settings_page.py")


@pytest.fixture(autouse=True)
def _ports_of_its_own(own_block):  # noqa: F811  the fixture, by name
    """Each test's machine has a block of ports of its own, before any other fixture starts a service: on one the
    tests share, a run's executor that outlives its test would come to the next test's services (JOB-05). What a
    test leaves running with its block ends with it."""


SIGN_INS = ("claude", "copilot")  # the agents that have one


@pytest.fixture(autouse=True)
def _a_login_of_the_agents(tmp_path):
    """The agent service keeps a login of each agent that has a sign-in, as of a user who signed in: without one the dashboard, which finds the agent signed out (AGS-17), asks on every page whether to sign in (WEB-48). There being no
    image of the agent's on that machine, the check cannot tell whether it is good, and the dashboard asks nothing (SBX-59, WEB-250). A test about the sign-in plays its container (acceptance/sign_ins.py)."""
    for agent in SIGN_INS:
        keep_login(tmp_path, agent, '{"claudeAiOauth": {"accessToken": "t"}}' if agent == "claude" else '{"copilotTokens": {"https://github.com:me": "t"}}')
    (tmp_path / ".claude").mkdir(mode=0o700, exist_ok=True)
    (tmp_path / ".claude/.credentials.json").write_text('{"claudeAiOauth": {"accessToken": "t"}}')
    (tmp_path / ".claude/.credentials.json").chmod(0o600)


@pytest.fixture
def board(_board):  # noqa: F811
    """support.board's, what it wrote entered (acceptance/entered.py). The page asks for /api/state every 3 s to its end: an answer a test's route is still making up as
    the browser goes would be an error of the test's teardown."""
    served(_board.project.parent, {}, _board.web_json.parent)
    yield _board
    _board.unroute_all(behavior="ignoreErrors")


ACCEPTED = {  # what the App's installation on each repo of the group has accepted
    "acme/widgets": {"contents": "write", "pull_requests": "write", "issues": "write", "checks": "read",
                     "statuses": "read", "pages": "write", "metadata": "read"},
    "other/thing": {"contents": "write", "pull_requests": "write", "metadata": "read"},
}



@pytest.fixture
def github(tmp_path):
    """The stand-in GitHub: GET /api/v3/repos/{owner}/{name}/installation answers .accepted's (404
    for a repo it lacks), for the App whose key signed the JWT; .requests: each (path, the JWT's iss)."""
    tls = tmp_path / "tls"
    tls.mkdir()
    ca, cert, key = settings_page.certificates(tls)
    app_key = settings_page.a_key()
    api = types.SimpleNamespace(accepted={k: dict(v) for k, v in ACCEPTED.items()}, requests=[], ca=ca)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            bearer = (self.headers.get("Authorization") or "").split()[-1]
            try:
                app = str(pyjwt.decode(bearer, app_key.public_key(), algorithms=["RS256"],
                                       options={"verify_exp": False, "verify_iat": False})["iss"])
            except Exception:  # noqa: BLE001
                app = None
            path = self.path.removeprefix("/api/v3")
            api.requests.append((path, app))
            m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/installation", path)
            found = api.accepted.get(f"{m[1]}/{m[2]}") if m and app else None
            data = json.dumps({"id": 1, "permissions": found} if found else {"message": "Not Found"}).encode()
            self.send_response(200 if found else 404 if app else 401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api.host = f"localhost:{server.server_port}"
    api.pem = app_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                    serialization.NoEncryption())
    yield api
    server.shutdown()


@pytest.fixture
def settings(tmp_path, browser, ui_dist, github):  # noqa: F811
    """The page (settings_page.py): `settings.role(entry)` writes role coder's
    github-app token entry for group work, `settings.group(entry)` the group's hostTokens entry;
    `settings.open_role()` / `settings.open_group()` open its sheet with the entry unfolded."""
    home = tmp_path / ".config/claude-sandbox"
    key = home / "auth-files/coder/privateKey"
    key.parent.mkdir(parents=True)
    key.write_bytes(github.pem)
    key.chmod(0o600)
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "7", "host": github.host}}))
    (home / "auth.json").chmod(0o600)
    projects = {"proj": {"repo": "https://localhost/acme/widgets.git"}, "other": {"repo": "https://localhost/other/thing.git"}}
    with settings_page.opened(tmp_path, browser, REPO, projects, {"SSL_CERT_FILE": str(github.ca)}) as page:
        roles_file, group_file = page.roles_file, page.group_file

        def role(entry):
            roles_file.write_text(json.dumps({"coder": {"groupSettings": {"work": {"plugins": {"token-auth": {"tokens": [entry]}}}}}}))

        def group(entry):
            group_file.write_text(json.dumps({"plugins": {"token-auth": {"hostTokens": [entry]}}}))

        def open_role():
            page.click("button[aria-label='Roles']")
            page.click("button[aria-label='Edit role coder']")
            page.wait_for_selector("dialog[open] form h2:text-is('coder')")
            page.click("[data-nav='group-work']")
            page.click("[data-card='group-work'] .item .head .toggle")
            page.wait_for_selector("[data-card='group-work'] .permissions")

        def open_group():
            page.click("button[aria-label='Projects']")
            page.click("button[aria-label='Settings of group work']")
            page.wait_for_selector("dialog[open] form h2:text-is('work')")
            page.click("dialog[open] [data-nav='plugin-token-auth']")
            entry = "[data-card='plugin-token-auth'] .item .head .toggle"
            try:
                page.wait_for_selector(entry, timeout=10_000)
            except Exception:
                raise AssertionError("the group's settings show no hostTokens entry (TOK-54) for the "
                                     f"group file's {json.loads(group_file.read_text())}") from None
            page.click(entry)
            page.wait_for_selector("[data-card='plugin-token-auth'] .permissions")

        page.role, page.group, page.open_role, page.open_group, page.github, page.key = role, group, open_role, open_group, github, page.kept / "auth-files/coder/privateKey"
        yield page
