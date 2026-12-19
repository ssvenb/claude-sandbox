"""Acceptance tests of REQUIREMENTS.md's Plugins › github: GH-33, the repo's default branch named in
the project's view for the start box (WEB-30), as the polling service composes the view.

GitHub here is support.plugins' `github` stand-in behind a front of this file's own that also answers
the repo's default branch as GitHub does, however the plugin asks it: GraphQL's
`repository { defaultBranchRef { name } }`, or REST's `GET /repos/{owner}/{repo}` (`default_branch`).

The view's key for it is not fixed by the requirements nor the architecture: the test takes the default
branch as named where the view (as JSON) holds it under a key that says `default` (its value the
branch's name, or holding it), or marks an entry naming it with a `default` key that is true."""
import http.server
import json
import threading
import urllib.error
import urllib.request

import pytest

POLL = {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}
DEFAULT = "trunk-of-r"  # the repo's default branch: a name no other part of the view would give
BRANCHES = [{"name": n, "target": {"committedDate": d}} for n, d in (  # as GitHub's GraphQL lists them
    ("feature/x", "2026-12-18T10:00:00Z"), (DEFAULT, "2026-12-17T10:00:00Z"), ("release/1", "2026-12-16T10:00:00Z"))]


@pytest.fixture
def default_branch(sb, github):
    """A front for the `github` stand-in at GITHUB_API_URL: GraphQL passed on to it, `defaultBranchRef`
    added to its repository where the query asks for it; `GET /repos/o/r` answered with
    `default_branch`. `.name` the default branch it answers; `.asked` whether it was asked."""
    behind = sb.env["GITHUB_API_URL"]
    state = type("State", (), {"name": DEFAULT, "asked": False})()

    class Front(http.server.BaseHTTPRequestHandler):
        def send(self, status, out):
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0].removeprefix("/api/v3").rstrip("/")
            if path == "/repos/o/r" and not github.fail:
                state.asked = True
                return self.send(200, {"name": "r", "full_name": "o/r", "default_branch": state.name})
            return self.send(github.fail or 404, {"message": "Not Found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            request = urllib.request.Request(behind + self.path, data=raw, method="POST",
                                             headers={"Authorization": self.headers.get("Authorization") or "",
                                                      "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=30) as answer:
                    status, out = answer.status, json.loads(answer.read() or b"{}")
            except urllib.error.HTTPError as e:
                status, out = e.code, json.loads(e.read() or b"{}")
            query = (json.loads(raw) if raw else {}).get("query") or ""
            repository = ((out or {}).get("data") or {}).get("repository")
            if status == 200 and "defaultBranchRef" in query:
                state.asked = True
                if isinstance(repository, dict):
                    repository["defaultBranchRef"] = {"name": state.name}
                else:
                    out = {"data": {"repository": {"defaultBranchRef": {"name": state.name}}}}
            return self.send(status, out)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Front)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sb.env["GITHUB_API_URL"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def named_as_default(found, name) -> bool:
    """Whether `found` (the view) names `name` as the default branch: under a key that says `default`,
    or in an entry naming it marked by a true `default…` key."""
    if isinstance(found, dict):
        for key, value in found.items():
            if "default" in key.lower() and (value == name or (isinstance(value, (dict, list)) and holds(value, name))):
                return True
        if name in found.values() and any("default" in k.lower() and v is True for k, v in found.items()):
            return True
        return any(named_as_default(v, name) for v in found.values())
    if isinstance(found, list):
        return any(named_as_default(v, name) for v in found)
    return False


def holds(found, name) -> bool:
    if isinstance(found, dict):
        return any(holds(v, name) for v in found.values())
    if isinstance(found, list):
        return any(holds(v, name) for v in found)
    return found == name


def config(**plugins):
    return {"repo": "https://github.com/o/r", "plugins": {"github": {"enabled": True}, **plugins}}


def test_GH_33_the_projects_view_names_the_repos_default_branch_as_github_answers_it(sb, github, default_branch, viewed):
    """GH-33 (GH-12's conditions hold: the github plugin on, origin on GitHub, the view's github-app
    token, GitHub answering): the project's view names the repo's default branch trunk-of-r, as
    GitHub answers it, as the default branch (not only among the branches it lists, GH-13)."""
    sb.config(config(**POLL))
    github.branches = BRANCHES
    said = viewed()
    assert named_as_default(said, DEFAULT), \
        f"the view names no default branch {DEFAULT!r} (GitHub asked for it: {default_branch.asked}): {json.dumps(said)}"


def test_GH_33_the_default_branch_named_is_the_one_github_answers_not_a_guess(sb, github, default_branch, viewed):
    """GH-33: GitHub answers release/1 as the repo's default branch (neither main nor the newest
    branch): the view names release/1 as the default branch."""
    sb.config(config(**POLL))
    github.branches = BRANCHES
    default_branch.name = "release/1"
    said = viewed()
    assert named_as_default(said, "release/1") and not named_as_default(said, DEFAULT), json.dumps(said)


def test_GH_33_without_github_tokens_for_the_view_no_default_branch_is_named(sb, github, default_branch, viewed):
    """GH-33 (control, GH-21): GH-12's conditions do not hold (no github-app token for the view):
    no default branch is named, and GitHub is not asked."""
    sb.config(config())
    github.branches = BRANCHES
    said = viewed()
    assert not named_as_default(said, DEFAULT) and not default_branch.asked, json.dumps(said)
