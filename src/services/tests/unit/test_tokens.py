"""The token interface (src/services/credentials/host/tokens.py): providers by type, the first that
answers; none is no failure (PLG-35); a failure is the provider's first line (PLG-36); a token alone
(TOK-59)."""
import pytest

from services.credentials.host.tokens import Request, TokenError, Tokens


def requests_of(env=None, without_role=False, config=None):
    made = []

    def request_of(kind, which):
        made.append((kind, which))
        return Request(kind, which, dict(env or {"REPO_URL": "https://github.com/o/r"}), without_role,
                       (lambda f, d: (config or {}).get(f, d)))
    request_of.made = made
    return request_of


def test_the_first_provider_that_answers_is_the_answer_and_one_that_gives_none_is_skipped():
    tokens = Tokens(without_role=False)
    tokens.provide("Plugin 'a'", "x", lambda r: None, requests_of())
    tokens.provide("Plugin 'b'", "x", lambda r: f" {r.type}-{r.which}-{r.repo}-{r.without_role}-{r.config('.k', 'd')}\n", requests_of(),
                   answers=("repo", "all", "granted"))
    tokens.provide("Plugin 'c'", "x", lambda r: "never", requests_of())
    assert tokens.token("x") == "x-repo-https://github.com/o/r-False-d"
    assert tokens.token("x", "all").startswith("x-all-") and tokens.token("x", "granted").startswith("x-granted-")
    assert tokens.gives("x") and not tokens.gives("y")


def test_no_provider_is_none_with_why_failing_nothing():
    """PLG-35."""
    assert Tokens(without_role=True).token("x") is None
    assert Tokens(without_role=True).why("x") == "no plugin enabled for the project without a role provides x tokens"
    assert Tokens(without_role=False).why("x") == "no plugin enabled for the run provides x tokens"


def test_gives_asks_the_provider_without_minting():
    tokens = Tokens(without_role=False)
    minted = []
    tokens.provide("Plugin 'a'", "x", minted.append, requests_of({"ON": ""}), gives=lambda r: bool(r.env.get("ON")))
    assert not tokens.gives("x") and minted == []
    tokens.provide("Plugin 'b'", "x", minted.append, requests_of())  # no gives: it would answer
    assert tokens.gives("x") and minted == []


@pytest.mark.parametrize("raised, reason, message", [
    (RuntimeError("mint-gh-token: HTTP 401\nGH_APP_ID must be the App ID"), "mint-gh-token: HTTP 401",
     "mint-gh-token: HTTP 401\nGH_APP_ID must be the App ID"),
    (RuntimeError("\n\n  first after blanks\nsecond"), "first after blanks", "first after blanks\nsecond"),
    (KeyError(), "KeyError", "KeyError"),
])
def test_a_provider_that_fails_answers_its_first_line_of_complaint(raised, reason, message):
    """PLG-36: the reason its first line; the message all of it (TOK-11)."""
    tokens = Tokens(without_role=False)

    def mint(request):
        raise raised
    tokens.provide("Plugin 'a'", "x", mint, requests_of())
    with pytest.raises(TokenError) as e:
        tokens.token("x")
    assert (e.value.reason, str(e.value), e.value.who) == (reason, message, "Plugin 'a'")


@pytest.mark.parametrize("answer", ["", "  ", "line\nline", {"token": "t", "privateKey": "k"}, 3])
def test_what_is_not_a_token_alone_is_refused(answer):
    """TOK-59: a provider hands the token, never what holds it."""
    tokens = Tokens(without_role=False)
    tokens.provide("Plugin 'a'", "x", lambda r: answer, requests_of())
    with pytest.raises(TokenError, match="answered a x token request with what is not a token"):
        tokens.token("x")


def test_which_is_one_of_the_four():
    with pytest.raises(ValueError):
        Tokens(without_role=False).token("x", "every")


def test_a_provider_is_asked_only_what_it_answers():
    """A provider declares which it answers, "repo" alone unless it says more; anything else is
    none of its, never minted (#274 review: a token never where a host name goes)."""
    tokens, asked = Tokens(without_role=False), []
    tokens.provide("Plugin 'a'", "x", lambda r: asked.append(r.which) or "ya29.token", requests_of())
    assert [tokens.token("x", w) for w in ("all", "granted", "host")] == [None, None, None] and asked == []
    assert tokens.token("x") == "ya29.token" and asked == ["repo"]
    with pytest.raises(ValueError, match="a provider answers some of repo, all, granted, host"):
        tokens.provide("Plugin 'b'", "x", lambda r: "t", requests_of(), answers=("repo", "keys"))
    with pytest.raises(ValueError):
        tokens.provide("Plugin 'b'", "x", lambda r: "t", requests_of(), answers=())


@pytest.mark.parametrize("answer, ok", [
    ("github.com", True), ("ghe.example.com", True), ("GHE.Corp.example:8443", True), ("localhost", True),
    ("ghs_16C7e42F292c6912E7710c838347Ae178B4a", False), ("ya29.a0AfH6SMBx", False), ("ya29.c.b0Aaek", False),
    ("token", False), ("1.2.3.4", False), ("https://github.com", False)])
def test_a_host_answer_is_a_host_name_never_a_token(answer, ok):
    """What a provider answers to "host" goes where no token goes (the container's environment)."""
    tokens = Tokens(without_role=False)
    tokens.provide("Plugin 'a'", "x", lambda r: answer, requests_of(), answers=("repo", "host"))
    if ok:
        assert tokens.token("x", "host") == answer
    else:
        with pytest.raises(TokenError, match="answered a x host request with what is not a host name"):
            tokens.token("x", "host")
    assert tokens.token("x") == answer  # a token's answer is the provider's


def test_a_request_without_a_config_says_the_default():
    r = Request("x", "repo", {}, True)
    assert (r.repo, r.config(".k", "d"), r.without_role) == ("", "d", True)
