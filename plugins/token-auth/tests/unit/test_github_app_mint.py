"""plugins/token-auth/github-app/mint.py, run in-process against a fake GitHub API."""
import io
import json
import os
import runpy
import urllib.error
import urllib.parse
import urllib.request

import jwt as pyjwt
import pytest
import sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from support.harness import REPO

GH_MINT = REPO / "plugins/token-auth/github-app/mint.py"


class FakeAPI:
    def __init__(self, monkeypatch, responses):
        self.responses = responses  # {(method, url): (status, body)}
        self.requests = []
        monkeypatch.setattr(urllib.request, "urlopen", self.urlopen)

    def urlopen(self, req, *args, **kwargs):
        self.requests.append(req)
        status, body = self.responses[(req.get_method(), req.full_url)]
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", {}, io.BytesIO(data))
        return io.BytesIO(data)


def run(script):
    runpy.run_path(str(script), run_name="__main__")


@pytest.fixture(scope="module")
def app_key(tmp_path_factory):
    d = tmp_path_factory.mktemp("key")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (d / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                  serialization.NoEncryption()))
    (d / "pub.pem").write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                              serialization.PublicFormat.SubjectPublicKeyInfo))
    return d


@pytest.fixture
def gh_env(monkeypatch, app_key):
    monkeypatch.setenv("GH_APP_ID", "4242")
    monkeypatch.setenv("GH_PRIVATE_KEY_FILE", str(app_key / "key.pem"))
    monkeypatch.delenv("GH_HOST", raising=False)
    monkeypatch.delenv("REPO_URL", raising=False)
    monkeypatch.delenv("GH_ACCESS", raising=False)
    monkeypatch.delenv("GH_PERMISSIONS", raising=False)


API = "https://api.github.com"


@pytest.mark.parametrize("url", [
    "https://github.com/acme/widgets.git",
    "https://github.com/acme/widgets",
    "https://github.com/acme/widgets/",
    "git@github.com:acme/widgets.git",
    "https://x-access-token:t@github.com/acme/widgets.git",
])
def test_github_token_comes_from_the_installation_owning_the_repo(gh_env, monkeypatch, capsys, url):
    monkeypatch.setenv("REPO_URL", url)
    api = FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7}),
        ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "ghs_minted"}),
    })
    run(GH_MINT)
    assert capsys.readouterr().out == "ghs_minted\n"
    assert [r.get_method() for r in api.requests] == ["GET", "POST"]


@pytest.mark.parametrize("argv, body", [
    ([], {"repositories": ["widgets"], "permissions": {"contents": "write", "issues": "read", "metadata": "read"}}),
    (["--all"], {"permissions": {"contents": "read", "issues": "read", "metadata": "read"}}),
])
def test_github_token_is_scoped_and_capped_at_what_the_app_has(gh_env, monkeypatch, argv, body):
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    monkeypatch.setattr("sys.argv", ["mint-gh-token.py", *argv])
    granted = {"contents": "write", "issues": "read", "metadata": "read", "administration": "write"}
    api = FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7, "permissions": granted}),
        ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "t"}),
    })
    run(GH_MINT)
    assert json.loads(api.requests[1].data) == body


def test_github_token_names_the_permissions_the_app_lacks(gh_env, monkeypatch, capsys):
    """#166: an App without checks/statuses still mints, but `gh pr checks` then fails in the
    sandbox; say so on stderr instead of narrowing the token silently."""
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    granted = {"contents": "write", "pull_requests": "read", "issues": "write", "workflows": "write",
               "actions": "write", "metadata": "read"}
    FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7, "permissions": granted}),
        ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "t"}),
    })
    run(GH_MINT)
    out = capsys.readouterr()
    assert out.out == "t\n"
    assert "checks: read, pull_requests: write, statuses: read" in out.err


def test_github_token_with_every_permission_warns_of_nothing(gh_env, monkeypatch, capsys):
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    granted = {k: "write" for k in ("contents", "pull_requests", "issues", "workflows", "actions", "checks", "statuses")}
    FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7, "permissions": {**granted, "metadata": "read"}}),
        ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "t"}),
    })
    run(GH_MINT)
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("access, repo, every", [
    ("write", {"contents": "write", "pull_requests": "write", "issues": "write", "workflows": "write", "actions": "write"},
     {"contents": "read", "pull_requests": "read", "issues": "write", "actions": "read"}),
    ("merge", {"contents": "write", "pull_requests": "write", "issues": "read", "actions": "read"},
     {"contents": "read", "pull_requests": "read", "issues": "write", "actions": "read"}),
    ("review", {"contents": "read", "pull_requests": "write", "issues": "read", "actions": "read"},
     {"contents": "read", "pull_requests": "read", "issues": "write", "actions": "read"}),
    ("read", {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read"},
     {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read"}),
])
def test_github_token_access_is_the_roles(gh_env, monkeypatch, access, repo, every):
    """GH_ACCESS (a role's token entry's access) narrows both tokens: a reviewer's cannot push."""
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    monkeypatch.setenv("GH_ACCESS", access)
    always = {"checks": "read", "statuses": "read", "metadata": "read"}
    granted = {k: "write" for k in ("contents", "pull_requests", "issues", "workflows", "actions", "checks", "statuses")}
    for argv, wanted in (([], {**repo, **always}), (["--all"], {**every, **always})):
        monkeypatch.setattr("sys.argv", ["mint.py", *argv])
        api = FakeAPI(monkeypatch, {
            ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7, "permissions": {**granted, "metadata": "read"}}),
            ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "t"}),
        })
        run(GH_MINT)
        assert json.loads(api.requests[1].data)["permissions"] == wanted


EVERYTHING = {k: "write" for k in ("contents", "pull_requests", "issues", "workflows", "actions", "checks", "statuses",
                                   "pages")} | {"metadata": "read"}


def mint_with(monkeypatch, argv=(), granted=EVERYTHING):
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    monkeypatch.setattr("sys.argv", ["mint.py", *argv])
    api = FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/widgets/installation"): (200, {"id": 7, "permissions": granted}),
        ("POST", f"{API}/app/installations/7/access_tokens"): (201, {"token": "t"}),
    })
    run(GH_MINT)
    return api


@pytest.mark.parametrize("access", [None, "write", "read"])
def test_github_token_permissions_win_over_access(gh_env, monkeypatch, access):
    """TOK-35, TOK-37: the role's permissions, exactly, plus metadata: read; its access, set or not, is not asked."""
    if access:
        monkeypatch.setenv("GH_ACCESS", access)
    monkeypatch.setenv("GH_PERMISSIONS", json.dumps({"contents": "write", "pages": "read"}))
    api = mint_with(monkeypatch)
    assert json.loads(api.requests[1].data)["permissions"] == {"contents": "write", "pages": "read", "metadata": "read"}


def test_github_token_permissions_that_are_empty_are_metadata_alone(gh_env, monkeypatch):
    """TOK-35: every box unticked is the least, metadata: read, never its access's (write by default)."""
    monkeypatch.setenv("GH_PERMISSIONS", "{}")
    api = mint_with(monkeypatch)
    assert json.loads(api.requests[1].data)["permissions"] == {"metadata": "read"}


def test_github_token_permissions_are_capped_and_warned_of(gh_env, monkeypatch, capsys):
    """TOK-13 holds for chosen permissions too."""
    monkeypatch.setenv("GH_PERMISSIONS", json.dumps({"contents": "write", "pull_requests": "read"}))
    api = mint_with(monkeypatch, granted={"contents": "read", "metadata": "read"})
    assert json.loads(api.requests[1].data)["permissions"] == {"contents": "read", "metadata": "read"}
    assert "lacks contents: write, pull_requests: read" in capsys.readouterr().err


def test_github_token_all_ignores_the_chosen_permissions(gh_env, monkeypatch):
    """TOK-33: read-only plus issues, whatever the role chooses."""
    monkeypatch.setenv("GH_PERMISSIONS", json.dumps({"pages": "write"}))
    api = mint_with(monkeypatch, ["--all"])
    assert json.loads(api.requests[1].data)["permissions"] == {
        "contents": "read", "pull_requests": "read", "issues": "write", "actions": "read", "checks": "read",
        "statuses": "read", "metadata": "read"}


def test_github_granted_says_what_the_token_gets_and_mints_nothing(gh_env, monkeypatch, capsys):
    """TOK-60: what the token is granted, the briefing's source (GH-09), capped at the installation."""
    monkeypatch.setenv("GH_PERMISSIONS", json.dumps({"contents": "write", "pages": "write"}))
    api = mint_with(monkeypatch, ["--granted"], granted={"contents": "write", "pages": "read", "metadata": "read"})
    assert json.loads(capsys.readouterr().out) == {"contents": "write", "metadata": "read", "pages": "read"}
    assert [r.get_method() for r in api.requests] == ["GET"]


def test_github_token_access_that_is_none_says_so(gh_env, monkeypatch):
    monkeypatch.setenv("GH_ACCESS", "admin")
    with pytest.raises(SystemExit, match="GH_ACCESS must be one of write, merge, review, read"):
        run(GH_MINT)


def test_github_jwt_is_signed_by_the_app_key(gh_env, monkeypatch, app_key):
    api = FakeAPI(monkeypatch, {
        ("GET", f"{API}/app/installations"): (200, [{"id": 3}]),
        ("POST", f"{API}/app/installations/3/access_tokens"): (201, {"token": "t"}),
    })
    run(GH_MINT)
    jwt = api.requests[0].get_header("Authorization").removeprefix("Bearer ")
    assert pyjwt.get_unverified_header(jwt)["alg"] == "RS256"
    claims = pyjwt.decode(jwt, (app_key / "pub.pem").read_bytes(), algorithms=["RS256"])  # checks the signature
    assert claims["iss"] == "4242"
    assert claims["exp"] - claims["iat"] == 360  # backdated a minute, valid for five


def test_github_without_repo_url_takes_the_first_installation(gh_env, monkeypatch, capsys):
    FakeAPI(monkeypatch, {
        ("GET", f"{API}/app/installations"): (200, [{"id": 3}, {"id": 4}]),
        ("POST", f"{API}/app/installations/3/access_tokens"): (201, {"token": "first"}),
    })
    run(GH_MINT)
    assert capsys.readouterr().out == "first\n"


def test_github_enterprise_uses_the_v3_api(gh_env, monkeypatch, capsys):
    monkeypatch.setenv("GH_HOST", "ghe.example.com")
    monkeypatch.setenv("REPO_URL", "https://ghe.example.com/acme/widgets.git")
    base = "https://ghe.example.com/api/v3"
    FakeAPI(monkeypatch, {
        ("GET", f"{base}/repos/acme/widgets/installation"): (200, {"id": 9}),
        ("POST", f"{base}/app/installations/9/access_tokens"): (201, {"token": "ghe"}),
    })
    run(GH_MINT)
    assert capsys.readouterr().out == "ghe\n"


@pytest.mark.parametrize("responses, message", [
    ({("GET", f"{API}/app/installations"): (200, [])}, "has no installations"),
    ({("GET", f"{API}/app/installations"): (401, "bad creds")}, "GH_APP_ID must be the App ID"),
])
def test_github_failures_explain_themselves(gh_env, monkeypatch, responses, message):
    FakeAPI(monkeypatch, responses)
    with pytest.raises(SystemExit) as exc:
        run(GH_MINT)
    assert message in str(exc.value.code)


def test_github_app_not_installed_on_the_repo(gh_env, monkeypatch):
    monkeypatch.setenv("REPO_URL", "https://github.com/acme/widgets.git")
    FakeAPI(monkeypatch, {("GET", f"{API}/repos/acme/widgets/installation"): (404, "Not Found")})
    with pytest.raises(SystemExit) as exc:
        run(GH_MINT)
    assert "HTTP 404" in exc.value.code and "not installed" in exc.value.code


def test_github_key_that_is_no_key_says_why(gh_env, monkeypatch, tmp_path):
    key = tmp_path / "bad.pem"
    key.write_text("not a key\n")
    monkeypatch.setenv("GH_PRIVATE_KEY_FILE", str(key))
    with pytest.raises(SystemExit) as e:
        run(GH_MINT)
    msg = str(e.value)
    assert f"could not sign the App's JWT with {key}" in msg
    assert "PEM private key" in msg
    assert "Traceback" not in msg


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_github_key_this_user_cannot_read_says_so(gh_env, monkeypatch, app_key, tmp_path):
    key = tmp_path / "locked.pem"
    key.write_bytes((app_key / "key.pem").read_bytes())
    key.chmod(0)
    monkeypatch.setenv("GH_PRIVATE_KEY_FILE", str(key))
    with pytest.raises(SystemExit) as e:
        run(GH_MINT)
    assert "is not readable by this user" in str(e.value)


# --- permissions.py: what the settings form offers a role's github-app token (TOK-41, TOK-42, TOK-44, TOK-49) ---
LISTER = REPO / "plugins/token-auth/github-app/permissions.py"


def listed(monkeypatch, capsys, asked):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(asked)))
    runpy.run_path(str(LISTER), run_name="__main__")
    return json.loads(capsys.readouterr().out)


def test_the_union_of_what_the_groups_installations_accepted(gh_env, monkeypatch, capsys):
    api = FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/a/installation"): (200, {"permissions": {"contents": "write", "metadata": "read", "members": "read"}}),
        ("GET", f"{API}/repos/acme/b/installation"): (200, {"permissions": {"pages": "read", "metadata": "read"}}),
    })
    got = listed(monkeypatch, capsys, {"repos": ["https://github.com/acme/a.git", "git@github.com:acme/b.git",
                                                 "https://github.com/acme/a"], "value": {}})
    assert got == {"permissions": {  # repository permissions only: no org's members
        "contents": {"name": "Contents", "lacking": ["acme/b"]},
        "metadata": {"name": "Metadata", "lacking": []},
        "pages": {"name": "Pages", "lacking": ["acme/a"]}}}
    assert len(api.requests) == 2  # each repo asked once


def test_what_cannot_be_asked_is_said(gh_env, monkeypatch, capsys):
    FakeAPI(monkeypatch, {
        ("GET", f"{API}/repos/acme/a/installation"): (404, {"message": "Not Found"}),
        ("GET", f"{API}/repos/acme/b/installation"): (200, {"permissions": {"issues": "write"}}),
    })
    got = listed(monkeypatch, capsys, {"repos": ["https://github.com/acme/a", "https://github.com/acme/b"]})
    assert got == {"permissions": {"issues": {"name": "Issues", "lacking": []}},
                   "error": "acme/a: the App is not installed on it"}


@pytest.mark.parametrize("asked, error", [
    ({"repos": []}, "no project of the group has a GitHub repo"),
    ({"repos": ["https://github.com/acme/a"]}, "cannot sign with the App's key"),
])
def test_nothing_to_ask_with_says_why(gh_env, monkeypatch, capsys, tmp_path, asked, error):
    monkeypatch.setenv("GH_PRIVATE_KEY_FILE", str(tmp_path / "none.pem"))
    got = listed(monkeypatch, capsys, asked)
    assert got["permissions"] == {} and error in got["error"]


def test_without_an_authentication_it_asks_to_pick_one(monkeypatch, capsys):
    monkeypatch.delenv("GH_APP_ID", raising=False)
    assert listed(monkeypatch, capsys, {"repos": ["https://github.com/acme/a"]})["error"] == "pick the token's authentication first"
