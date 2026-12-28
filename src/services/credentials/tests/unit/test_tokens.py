"""The token interface's words (src/services/credentials/host/tokens.py): a provider's answer checked
(a token alone, TOK-59; a host name for "host"; a reuse time, CRED-12), why there is none (PLG-35), a
failure's first line (PLG-36), what a provider is handed (Request)."""
import pytest

from services.credentials.host.tokens import REUSE_MAX, Request, TokenError, answer, why


@pytest.mark.parametrize("said, which, found", [
    ("tok", "repo", ("tok", 0)),
    (" tok\n", "repo", ("tok", 0)),
    (b"tok", "all", ("tok", 0)),
    (None, "repo", (None, 0)),
    ({"token": "tok", "reuse": 2400}, "repo", ("tok", 2400)),
    ({"token": "tok", "reuse": 99999}, "repo", ("tok", REUSE_MAX)),  # CRED-12: at most 3300 s
    ({"token": None, "reuse": 60}, "repo", (None, 0)),
    ({"token": "tok"}, "repo", ("tok", 0)),
    ("github.com", "host", ("github.com", 0)),
    ("ghe.example.com:8443", "host", ("ghe.example.com:8443", 0)),
])
def test_a_providers_answer_is_its_token_and_how_long_it_may_be_reused(said, which, found):
    assert answer("Plugin 'p'", "x", which, said) == found


@pytest.mark.parametrize("said, which, message", [
    ("", "repo", "not a token"),
    ("two\nlines", "repo", "not a token"),
    (7, "repo", "not a token"),
    ({"token": "tok", "reuse": "long"}, "repo", "reuse time"),
    ({"token": "tok", "reuse": -1}, "repo", "reuse time"),
    ({"token": "tok", "reuse": True}, "repo", "reuse time"),
    ("ghs_abc123", "host", "not a host name"),  # never a token where a host name goes
])
def test_an_answer_that_is_no_token_is_refused_naming_the_provider(said, which, message):
    with pytest.raises(ValueError, match=message) as e:
        answer("Plugin 'p'", "x", which, said)
    assert "Plugin 'p'" in str(e.value)


def test_why_there_is_none_names_the_configuration():
    assert why("x", True) == "no plugin enabled for the project without a role provides x tokens"
    assert why("x", False) == "no plugin enabled for the run provides x tokens"


def test_a_token_error_reason_is_the_first_line_of_the_complaint():
    e = TokenError("Plugin 'p'", "\n  HTTP 401 Bad credentials \nsecond line\n")
    assert e.reason == "HTTP 401 Bad credentials" and "second line" in str(e) and e.who == "Plugin 'p'"
    assert TokenError("w", "").reason == "it failed"


def test_a_request_carries_its_configuration():
    r = Request("x", "all", {"REPO_URL": "https://github.com/o/r"}, True, lambda f, d: {".k": 1}.get(f, d))
    assert [r.type, r.which, r.repo, r.without_role, r.config(".k"), r.config(".z", "d")] == \
        ["x", "all", "https://github.com/o/r", True, 1, "d"]
    assert Request("x", "repo", {}, False).config(".k", 5) == 5
