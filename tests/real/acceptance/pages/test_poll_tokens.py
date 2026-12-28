"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth, TOK-57: the web UI server refuses to
save a project group's settings whose `hostTokens` entry is not of a role's `tokens` entry's shape
(TOK-03, TOK-38), naming the entry. Through the server's HTTP API, as the settings form saves them."""
import json

import pytest

GH = {"kind": "github-app", "auth": "poller"}


@pytest.fixture
def saving(ui):
    """save(hostTokens): PUT /api/groups/work with the group's tokens without a role: (status, said)."""
    auth = ui.tmp / ".config/claude-sandbox/auth.json"
    auth.write_text(json.dumps({"poller": {"type": "github-app", "appId": "7"}, "other": {"type": "github-app", "appId": "8"},
                                "data": {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    auth.chmod(0o600)

    def save(entries):
        got = ui("/api/groups/work", json.dumps({"plugins": {"token-auth": {"hostTokens": entries}}}).encode(), "PUT")
        return got.status, got.read().decode()
    save.file = ui.tmp / ".config/claude-sandbox/groups/work.json"
    return save


@pytest.mark.parametrize("entries, named", [
    ([{**GH, "permissions": {"members": "read"}}], "members"),           # an organization permission
    ([{**GH, "permissions": {"no_such_thing": "write"}}], "no_such_thing"),  # no GitHub permission at all
    ([{**GH, "permissions": {"contents": "admin"}}], "permissions"),
    ([{**GH, "permissions": ["contents"]}], "permissions"),
    ([{**GH, "access": "admin"}], "access"),
    ([GH, {"kind": "github-app", "auth": "other"}], "hostTokens[1]"),    # a second of a kind
    ([{"kind": "gitlab-token", "auth": "poller"}], "hostTokens[0]"),     # no kind it knows
    ([{"kind": "github-app", "auth": "ghost"}], "ghost"),                 # no such authentication
    ([{"kind": "github-app", "auth": "data"}], "hostTokens[0]"),          # an authentication of another kind
], ids=["organization-permission", "unknown-permission", "level", "not-a-map", "access", "second-of-a-kind",
        "unknown-kind", "no-such-authentication", "authentication-of-another-kind"])
def test_TOK_57_a_host_tokens_entry_not_of_a_roles_entrys_shape_is_refused_naming_it(saving, entries, named):
    before = saving.file.read_text()
    status, said = saving(entries)
    assert status == 400, said[:300]
    assert "hostTokens" in said and named in said, said[:300]
    assert saving.file.read_text() == before  # nothing saved


def test_TOK_57_a_host_tokens_entry_of_a_roles_entrys_shape_is_saved(saving):
    entries = [{**GH, "access": "read", "permissions": {"issues": "read", "pull_requests": "write", "checks": "read"}},
               {"kind": "gcp-service-account", "auth": "data"}]
    status, said = saving(entries)
    assert status == 200, said
    assert json.loads(saving.file.read_text())["plugins"]["token-auth"]["hostTokens"] == entries
