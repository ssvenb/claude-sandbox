"""What the github plugin's tests share: a fake GitHub API and a provider of github-app tokens, in place of whichever plugin provides them."""
import http.server
import json
import re
import threading
import types

import pytest

from acceptance.services import settings_of
from interfaces.agent.host import agents
from interfaces.plugin.host import plugins

PROVIDER = "a-github-provider"
_KINDS = {"github-app": {"env": "A_GITHUB_AUTH", "fills": {"appId": "A_GITHUB_APP", "privateKeyFile": "A_GITHUB_KEY_FILE", "host": "A_GITHUB_HOST"}}}
_ENTRY = {"type": "object", "title": "kind", "fields": [{"key": "kind", "type": "enum", "choices": ["github-app"], "label": "Kind", "required": True},
                                                       {"key": "auth", "type": "auth", "auth": ["github-app"], "label": "Authentication", "required": True},
                                                       {"key": "access", "type": "enum", "choices": ["write", "review", "read"], "label": "Access"}]}
MANIFEST = {"name": PROVIDER, "title": "A Provider", "scope": "project", "priority": 10, "enabledBy": "settings",
            "authTypes": {"github-app": {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []}},
            "settings": [{"key": "tokens", "scope": "role", "type": "list", "label": "Tokens", "kinds": _KINDS, "items": _ENTRY},
                         {"key": "groupTokens", "scope": "group", "type": "list", "label": "Tokens without a role", "kinds": _KINDS, "items": _ENTRY, "withoutRole": True}]}
PLUGIN = """
import subprocess
from pathlib import Path


def register(api):
    api.provide_token("github-app", mint, gives=lambda request: bool(request.env.get("A_GITHUB_AUTH")), answers=("repo", "all", "granted", "host"))


def mint(request):
    if not request.env.get("A_GITHUB_AUTH"):
        return None
    if request.which == "host":
        return request.env.get("A_GITHUB_HOST") or "github.com"
    access = request.config(f'.{"groupTokens" if request.without_role else "tokens"}[0].access', "write")
    done = subprocess.run([str(Path(__file__).with_name("mint")), *(["--" + request.which] if request.which != "repo" else [])], capture_output=True, text=True,
                          env={**request.env, "ACCESS": access, "REPO_URL": request.repo or ""})
    if done.returncode:
        raise RuntimeError(done.stderr.strip())
    return {"token": done.stdout.strip(), "reuse": 2400} if request.without_role else done.stdout.strip()
"""


@pytest.fixture
def github(sb, request):
    """A fake GitHub API for github.py (GITHUB_API_URL), and a plugin of the test's own that provides github-app tokens (PROVIDER): its `mint`, a program of the
    test's (.mint), says token "tok" for the authentication "coder" (auth.json, its key in place), which a role's `tokens` or, for the project's view, a group's
    `groupTokens` may name. Set .open/.merged/.issues/.branches (entries as `gh … --json` gives them;
    .branch_pages to page them), .runs (the repo's workflow runs, as GitHub's REST list gives them), .fail (a status to answer with); read .requests: (method, path,
    token, body)."""
    class Api(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            api.requests.append((self.command, self.path, self.headers["Authorization"].split()[-1], body))
            query = (body or {}).get("query") or ""
            if api.fail:
                out, status = {"message": "Bad credentials"}, api.fail
            elif self.path == "/graphql" and "pullRequests" in query:
                pr = lambda p: {**{k: v for k, v in p.items() if k != "statusCheckRollup"}, "commits": {"nodes": [  # noqa: E731
                    {"commit": {"statusCheckRollup": {"contexts": {"nodes": p["statusCheckRollup"]}} if p["statusCheckRollup"] else None}}]}}
                out, status = {"data": {"repository": {"open": {"nodes": [pr(p) for p in api.open]},
                                                       "merged": {"nodes": api.merged}}}}, 200
            elif self.path == "/graphql" and "issues(" in query:
                out, status = {"data": {"repository": {"issues": {"nodes": api.issues}}}}, 200
            elif self.path == "/graphql":
                pages = api.branch_pages or [api.branches]
                after = body["variables"].get("after")
                k = int(after) if after else 0
                info = {"hasNextPage": k + 1 < len(pages), "endCursor": str(k + 1)}
                out, status = {"data": {"repository": {"branches": {"nodes": pages[k], "pageInfo": info}}}}, 200
            else:
                out, status = {}, 200
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_PATCH = do_POST

        def do_GET(self):
            api.requests.append((self.command, self.path, self.headers["Authorization"].split()[-1], None))
            if api.fail:
                out, status = {"message": "Bad credentials"}, api.fail
            elif self.path.split("?")[0].endswith("/actions/runs"):  # the repo's workflow runs (GH-41)
                out, status = {"total_count": len(api.runs), "workflow_runs": api.runs}, 200
            elif re.fullmatch(r"/repos/[^/]+/[^/]+/pulls", self.path.split("?")[0]):  # whether they changed (GH-42)
                out, status = [], 200
            else:
                out, status = {"message": "Not Found"}, 404
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api)
    api = types.SimpleNamespace(open=[], merged=[], issues=[], branches=[], branch_pages=None, runs=[], fail=None, requests=[])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sb.env["GITHUB_API_URL"] = f"http://127.0.0.1:{server.server_port}"
    root = sb.tmp / "plugins"  # those the test has, and the provider
    root.mkdir()
    for one in plugins.ROOT.iterdir():
        (root / one.name).symlink_to(one.resolve())
    (root / PROVIDER).mkdir()
    (root / PROVIDER / "plugin.json").write_text(json.dumps(MANIFEST))
    (root / PROVIDER / "plugin.py").write_text(PLUGIN)
    api.mint = root / PROVIDER / "mint"
    api.mint.write_text("#!/bin/sh\necho tok\n")
    api.mint.chmod(0o755)
    settings = settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    file = settings / "auth.json"
    entries = json.loads(file.read_text()) if file.exists() else {}
    file.write_text(json.dumps({**entries, "coder": {"type": "github-app", "appId": "7"}}))
    file.chmod(0o600)
    api.key = settings / "auth-files/coder/privateKey"
    api.key.parent.mkdir(parents=True, exist_ok=True)
    api.key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    api.checkout = sb.own_checkout(plugins_dir=root, agents_dir=agents.ROOT)
    # HOME's services (the polling service's jobs among them) run from the test's checkout, whose provider mints the stand-in's token (SEC-28: a job runs plugin
    # code from its daemon's checkout).
    pending = request.getfixturevalue("credentials_service") if "credentials_service" in request.fixturenames else None
    if pending is not None:
        pending.root = api.checkout.root
    yield api
    server.shutdown()
