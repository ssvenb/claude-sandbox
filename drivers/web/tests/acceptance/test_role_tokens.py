"""Acceptance: the web UI server refuses to save a role whose token-auth `tokens` entry is not of the
shape TOK-03 and TOK-38 describe, naming the entry (TOK-65), through its HTTP API (PUT /api/roles/<name>)."""
import json

import pytest

BAD = [
    # TOK-38: permissions not a map of repository permissions to read or write.
    ([{"kind": "github-app", "auth": "coder", "permissions": {"issues": "admin"}}], "tokens[0]"),
    ([{"kind": "github-app", "auth": "coder", "permissions": {"no_such_permission": "read"}}], "tokens[0]"),
    ([{"kind": "github-app", "auth": "coder", "permissions": "write"}], "tokens[0]"),
    ([{"kind": "github-app", "auth": "coder", "access": "all"}], "tokens[0]"),
    # TOK-03: an authentication of the entry's kind, one entry per kind.
    ([{"kind": "github-app"}], "tokens[0]"),
    ([{"kind": "github-app", "auth": "data"}], "tokens[0]"),
    ([{"kind": "gcp-service-account", "auth": "data"}, {"kind": "github-app", "auth": "coder"},
      {"kind": "github-app", "auth": "coder"}], "tokens[2]"),
]


@pytest.fixture
def put_tokens(ui):
    auth = ui.tmp / ".config/claude-sandbox/auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"coder": {"type": "github-app", "appId": "1"}, "data": {"type": "gcp-service-account"}}))
    auth.chmod(0o600)
    file = ui.tmp / ".config/claude-sandbox/roles.json"

    def put(tokens):
        return ui("/api/roles/coder", json.dumps(
            {"groupSettings": {"work": {"plugins": {"token-auth": {"tokens": tokens}}}}}).encode(), "PUT")
    put.file = file
    return put


@pytest.mark.parametrize("tokens, entry", BAD)
def test_TOK_65_a_role_with_a_malformed_tokens_entry_is_refused_naming_it(put_tokens, tokens, entry):
    """TOK-65: a role's tokens entry not of the shape TOK-03 and TOK-38 describe is not saved; the
    refusal names the entry."""
    before = put_tokens.file.read_text()
    refused = put_tokens(tokens)
    assert refused.status == 400, f"saved a role with {tokens}"
    error = json.load(refused)["error"]
    assert entry in error, f"the refusal does not name {entry}: {error}"
    assert put_tokens.file.read_text() == before


def test_TOK_65_a_well_formed_tokens_entry_is_saved(put_tokens):
    """TOK-65: what is of the shape is still saved."""
    good = [{"kind": "github-app", "auth": "coder", "permissions": {"issues": "read", "contents": "write"}},
            {"kind": "gcp-service-account", "auth": "data"}]
    assert put_tokens(good).status == 200
    saved = json.loads(put_tokens.file.read_text())["coder"]["groupSettings"]["work"]["plugins"]["token-auth"]
    assert saved == {"tokens": good}
