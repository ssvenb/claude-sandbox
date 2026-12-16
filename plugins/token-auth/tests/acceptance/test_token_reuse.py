"""Acceptance tests of token-auth's tokens as the credentials service reuses them: TOK-73 (REQUIREMENTS.md),
TOK-58 and CRED-15 (SECURITY.md), CRED-12. A project's view (its configuration without a role, the
polling service's) and runs ask the token interface for a github-app token through the probe
(conftest.py); the stand-in GitHub counts what is minted."""
import time
from pathlib import Path

GH = {"kind": "github-app", "auth": "coder"}
REPO_TOKENS = lambda api: [r for r in api.minted() if r["body"] and r["body"].get("repositories")]  # noqa: E731


def view_token(run, config):
    said, answers = run.view(config, PROBE_ASK="github-app:repo")
    [answer] = [a for a in answers if a["which"] == "repo"] or [None]
    assert answer and answer.get("token"), f"the view got no token: {said['notes']}"
    return answer["token"]


def host_tokens():
    return {"token-auth": {"hostTokens": [GH]}}


def test_TOK_73_CRED_12_a_views_github_token_is_reused_while_its_40_minutes_last(run, github_api):
    """TOK-73, CRED-12, TOK-58: a second view right after the first is answered with the same token,
    minted once."""
    config = run.tokens(**host_tokens())
    first = view_token(run, config)
    second = view_token(run, config)
    assert second == first and len(REPO_TOKENS(github_api)) == 1, \
        f"TOK-73: minted {len(REPO_TOKENS(github_api))} times for two views ({first}, {second})"


def test_TOK_58_a_reused_token_is_kept_in_memory_alone_never_in_a_file(run, sb, github_api, short_tmp):
    """TOK-58 (SECURITY.md), CRED-12: the view's reused token is in no file on this machine: not in HOME
    (the services' directories among it), not in TMPDIR, not in the test's own directory; the
    token-auth plugin keeps none itself."""
    token = view_token(run, run.tokens(**host_tokens()))
    view_token(run, run.tokens(**host_tokens()))  # reused (TOK-73)
    holding = []
    for top in {sb.tmp, sb.home, Path(short_tmp), Path(sb.env.get("TMPDIR") or short_tmp)}:
        for path in Path(top).rglob("*"):
            try:
                if path.is_file() and not path.is_symlink() and token.encode() in path.read_bytes():
                    holding.append(str(path))
            except OSError:
                pass
    assert holding == [], f"TOK-58: the token is kept in {holding}"


def test_TOK_73_a_runs_github_token_is_minted_on_each_request(run, github_api):
    """TOK-73: a run's requests get no reuse: two requests in a run, two tokens minted."""
    done = run.ok(run(config=run.tokens(GH), PROBE_ASK="github-app:repo github-app:repo"))
    tokens = [a["token"] for a in done.probe if a["which"] == "repo"]
    assert len(tokens) == 2 and tokens[0] != tokens[1], tokens
    assert len(REPO_TOKENS(github_api)) == 2


def test_CRED_15_a_run_is_never_answered_with_the_views_reused_token(run, github_api):
    """CRED-15 (SECURITY.md): a view's token reused (CRED-12), then a run of the same project and repo
    asking with its role's entry of the same App: answered with a token of its own."""
    config = run.tokens(**{"token-auth": {"tokens": [GH], "hostTokens": [GH]}})
    viewed = view_token(run, config)
    done = run.ok(run(config=config, PROBE_ASK="github-app:repo"))
    [ran] = [a["token"] for a in done.probe if a["which"] == "repo"]
    assert ran and ran != viewed, f"CRED-15: the run was answered with the view's token {viewed}"


def test_CRED_15_a_view_is_never_answered_with_a_runs_token(run, github_api):
    """CRED-15 (SECURITY.md): a run's token first, then the view: the view's is minted for it."""
    config = run.tokens(**{"token-auth": {"tokens": [GH], "hostTokens": [GH]}})
    done = run.ok(run(config=config, PROBE_ASK="github-app:repo"))
    [ran] = [a["token"] for a in done.probe if a["which"] == "repo"]
    viewed = view_token(run, config)
    assert viewed != ran, f"CRED-15: the view was answered with the run's token {ran}"


def test_CRED_12_TOK_73_a_views_token_is_minted_again_once_its_40_minutes_are_up(run, github_api, faketime,
                                                                               credentials_service):
    """CRED-12, TOK-73: the credentials service's clock 39 minutes on, the token is still reused; 41
    minutes on, minted again."""
    assert credentials_service is not None and credentials_service.daemon is not None, \
        "CRED-12: no credentials service's daemon in this checkout"
    credentials_service.restart(**faketime.env)
    config = run.tokens(**host_tokens())
    first = view_token(run, config)
    faketime.set("+39m")
    time.sleep(2)  # libfaketime reads its file again at most once a second
    assert view_token(run, config) == first and len(REPO_TOKENS(github_api)) == 1, "reused for less than 40 minutes"
    faketime.set("+41m")
    time.sleep(2)
    again = view_token(run, config)
    assert again != first and len(REPO_TOKENS(github_api)) == 2, "CRED-12: reused past its 40 minutes"
