"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs: a project group's run's github-app
token, minted through token-auth (the fixtures of conftest.py: a stand-in GitHub App, a probe plugin
that asks the token interface)."""
import pytest

GH = {"kind": "github-app", "auth": "coder"}
READ_ALL = {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read", "checks": "read",
            "statuses": "read", "metadata": "read"}


@pytest.mark.parametrize("access", ["read", "write"])
def test_ORC_54_TOK_69_a_group_runs_github_token_covers_every_repo_of_the_apps_first_installation(run, github_api,
                                                                                                  access):
    """ORC-54 (as TOK-69 mints it): no repositories named, from the App's first installation (9, not
    7, the one that owns the project's repo). TOK-69: minted as github-token-all is (TOK-33): every
    repository read, issues written where the token writes."""
    github_api.order = [9, 7]
    done = run.ok(run("--group", "test", config=run.tokens({**GH, "access": access}, repo=""), PROBE_ASK="github-app:repo"))
    assert run.answer(done, "repo")["token"].startswith("ghs_9_")
    minted = github_api.minted()
    assert [r["path"] for r in minted] == ["/app/installations/9/access_tokens"]
    assert minted[0]["body"].get("repositories") is None
    assert minted[0]["body"].get("permissions") == {**READ_ALL, "issues": access}
