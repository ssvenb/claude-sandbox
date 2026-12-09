"""plugins/token-auth's github-app: its container stage, and its web stage and actions against a fake
GitHub API. Its host stage is in test_token_auth.py, beside this."""
import subprocess
import time

import pytest
from support.harness import REPO

# --- agent-init.sh: gh and git logged in with the minted token, in /run/credentials (here the test's) ---

@pytest.fixture
def creds(sb):
    """The container's /run/credentials, and a gh that records its calls (with stdin for a login)."""
    path = sb.tmp / "creds"
    path.mkdir()
    (path / "github-token").write_text("tok-1\n")
    (path / "github-permissions").write_text('{"contents": "write", "metadata": "read", "pull_requests": "write"}')
    sb.stub("gh", 'echo "$*" >>"$HOME/gh-calls"; case "$*" in *--with-token*) cat >>"$HOME/gh-calls" ;; esac')
    return path


def gh_calls(sb):
    return (sb.home / "gh-calls").read_text().splitlines()


def helpers(sb, url):
    done = subprocess.run(["git", "config", "--global", "--get-all", f"credential.{url}.helper"],
                          env=sb._env({}), capture_output=True, text=True)
    return done.stdout.splitlines()


def test_github_auth_logs_gh_and_git_in_and_briefs_the_agent(sb, relocated, creds):
    sb.stub("sleep", "exit 1")  # no token watcher here
    run = relocated("token-auth/github-app", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git",
                    GH_USERNAME="bot", after='echo "GH_HOST=$GH_HOST"').ok()
    assert run.out.splitlines()[-1] == "GH_HOST=github.com"
    assert gh_calls(sb) == ["auth login --hostname github.com --with-token", "tok-1",
                            "config set -h github.com user bot", "auth setup-git --hostname github.com"]
    # every repo with the read-only token, the run's own (either spelling) with gh's login
    assert helpers(sb, "https://github.com") == ["", f"!GH_TOKEN=$(cat {creds}/github-token-all) /usr/bin/gh auth git-credential"]
    for url in ("https://github.com/o/r", "https://github.com/o/r.git"):
        assert helpers(sb, url) == ["", "!/usr/bin/gh auth git-credential"]
    # What the tokens may do, never what to do with them: that is the role's briefing.
    assert "## GitHub" in run.prompt
    assert "which it may use with these permissions and no others: contents: write, metadata: read, pull_requests: write" in run.prompt
    assert "Pull request and CI" not in run.prompt and "gh pr create" not in run.prompt
    assert "except that it may create issues" in run.prompt and "gh issue create --repo ssvenb/claude-sandbox" in run.prompt


@pytest.mark.parametrize("granted, may, issues", [
    ('{"contents": "read", "pull_requests": "write"}', "contents: read, pull_requests: write", True),
    ('{"contents": "read", "metadata": "read"}', "contents: read, metadata: read", False),
])
def test_github_auth_briefs_the_agent_on_the_permissions_granted(sb, relocated, creds, granted, may, issues):
    """TOK-25: by what the minter grants (github-permissions), not by the role's access."""
    sb.stub("sleep", "exit 1")
    (creds / "github-permissions").write_text(granted)
    run = relocated("token-auth/github-app", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git",
                    GH_ACCESS="write").ok()
    assert "no others: " + may + "." in run.prompt
    assert ("gh issue create" in run.prompt) == issues and ("may create issues" in run.prompt) == issues


def test_github_auth_gives_no_own_helper_to_a_repo_elsewhere_and_briefs_only_an_agent(sb, relocated, creds):
    sb.stub("sleep", "exit 1")
    run = relocated("token-auth/github-app", {"/run/credentials": creds}, REPO_URL="git@github.com:o/r.git", GH_HOST="ghe.example.com",
                    AGENT_PROMPT_FILE="").ok()
    assert gh_calls(sb)[0] == "auth login --hostname ghe.example.com --with-token"
    assert not any(c.startswith("config set") for c in gh_calls(sb))  # no GH_USERNAME: gh's own
    assert helpers(sb, "https://ghe.example.com")[1].endswith("/usr/bin/gh auth git-credential")
    assert subprocess.run(["git", "config", "--global", "--get-regexp", r"credential\..*/o/r"], env=sb._env({}),
                          capture_output=True, text=True).stdout == ""
    assert run.prompt == ""


def test_github_auth_hands_gh_each_new_token_as_it_arrives(sb, relocated, creds):
    """The host re-mints every 40 minutes and replaces the file; a minute later gh is logged in with it."""
    sb.stub("sleep", f'''n=$(cat "$HOME/sleeps" 2>/dev/null || echo 0); echo $((n + 1)) >"$HOME/sleeps"
case $n in 0) exit 0 ;; 1) echo tok-2 >"{creds}/github-token"; exit 0 ;; *) exit 1 ;; esac
''')
    relocated("token-auth/github-app", {"/run/credentials": creds}, GH_USERNAME="bot").ok()
    for _ in range(100):
        if (sb.home / "sleeps").exists() and (sb.home / "sleeps").read_text() == "3\n":
            break
        time.sleep(0.05)
    calls = gh_calls(sb)
    assert calls.count("auth login --hostname github.com --with-token") == 2  # once: the same token is no news
    assert calls[-3:] == ["auth login --hostname github.com --with-token", "tok-2", "config set -h github.com user bot"]

# --- web stages: what plugins put on the web UI's page -------------------------------------

GH_OPEN = [{"number": 3, "title": "t", "url": "u3", "headRefName": "claude-code/20261112-09fc4c", "headRefOid": "c3", "isDraft": True,
            "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"},
                                  {"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": None}]},
           {"number": 4, "title": "by hand", "url": "u4", "headRefName": "feature/login", "headRefOid": "c4", "isDraft": False,
            "statusCheckRollup": []}]


GH_MERGED = [{"number": 2, "title": "m", "url": "u2", "headRefName": "claude-code/20261111-0a0a0a"}]


GH_ISSUES = [{"number": 7, "title": "i", "url": "u7"}]


def test_github_asks_about_a_url_repo_without_a_checkout(sb, described, github):
    described("token-auth", REPO_URL="git@github.com:o/r.git")
    [(_, _, token, body)] = github.requests
    assert (token, body["variables"]) == ("tok", {"owner": "o", "name": "r"})


def test_github_lists_pull_requests_and_issues_and_git_workspace_ties_them_to_runs(sb, described, github):
    assert described("token-auth git-workspace")["lists"] == []  # no repo: nothing to ask GitHub
    sb.env["REPO_URL"] = "https://github.com/o/r"  # the project's
    github.open, github.merged, github.issues = GH_OPEN, GH_MERGED, GH_ISSUES
    github.branches = [{"name": "claude-code/20261112-09fc4c", "target": {"committedDate": "2026-12-02T00:00:00Z"}},
                       {"name": "main", "target": {"committedDate": "2026-12-01T00:00:00Z"}}]
    said = described("token-auth git-workspace")
    # TOK-39: the repo's branches, for the start box; git-workspace ties a run's own to its run.
    assert said["branches"] == [{"branch": "claude-code/20261112-09fc4c", "date": "2026-12-02T00:00:00Z", "run_id": "09fc4c"},
                                {"branch": "main", "date": "2026-12-01T00:00:00Z"}]
    [(method, path, token, body)] = github.requests  # one query for all of it, as the App
    assert (method, path, token, body["variables"]) == ("POST", "/graphql", "tok", {"owner": "o", "name": "r"})
    [issues] = said["lists"]  # pull requests are run items: on their run's row, or (open) under the section they name
    close = lambda n, t: {"action": "close-pr", "arg": n, "plugin": "token-auth",  # noqa: E731
                          "ask": f'Pull request #{n}, "{t}", is still open. Close it on GitHub too? (Cancel leaves it open.)'}
    assert said["run_items"] == [
        {"ref": "#3", "title": "t", "url": "u3", "branch": "claude-code/20261112-09fc4c", "sha": "c3", "section": "Pull requests", "on_delete": close("3", "t"),
         "note": "Draft", "status": "pending", "status_text": "CI: 1 of 2 checks running", "run_id": "09fc4c"},
        {"ref": "#4", "title": "by hand", "url": "u4", "branch": "feature/login", "sha": "c4", "section": "Pull requests", "on_delete": close("4", "by hand")},
        # merged: shown on its run's row as done, with nothing left to close
        {"ref": "#2", "title": "m", "url": "u2", "branch": "claude-code/20261111-0a0a0a",
         "note": "Merged", "status": "done", "status_text": "Merged", "run_id": "0a0a0a"}]
    assert said["poll"] == 60  # CI is watched, page or no page
    [issue] = issues["items"]
    assert issues["title"] == "Issues" and {k: issue[k] for k in ("ref", "title", "url")} == {
        "ref": "#7", "title": "i", "url": "u7"}
    # Resolve: a session whose agent is told to fix the issue, reading it in full itself.
    assert issue["start"]["label"] == "Resolve"
    task = issue["start"]["task"]
    assert task.startswith("Resolve GitHub issue #7: i (u7).")
    assert "gh issue view 7 --comments" in task and 'Closes #7' in task
    # Questions or decisions the issue leaves open go to the user before any change is made.
    assert "open questions or decisions" in task and "ask the user" in task
    # Watching CI to green is the briefing's, for every session, not repeated here.
    assert "gh pr checks" not in task
    # Without git-workspace nobody claims the branch, so the page offers no resume.
    assert "run_id" not in described("token-auth")["run_items"][0]


def test_resolve_runs_as_the_machines_resolve_role_and_asks_while_it_is_unset(sb, described, github):
    """TOK-53: an issue's Resolve carries .plugins["token-auth"].resolveRole as its role; unset, none (the page asks, WEB-177)."""
    sb.env["REPO_URL"] = "https://github.com/o/r"
    github.issues = GH_ISSUES
    [issue] = described("token-auth")["lists"][0]["items"]
    assert "role" not in issue["start"]
    sb.config({"plugins": {"token-auth": {"resolveRole": "reviewer"}}})  # this machine's settings.json, by its scope
    assert '"resolveRole"' in (sb.tmp / "settings.json").read_text()
    [issue] = described("token-auth")["lists"][0]["items"]
    assert issue["start"]["role"] == "reviewer" and issue["start"]["label"] == "Resolve"
    assert issue["start"]["task"].startswith("Resolve GitHub issue #7")


def test_a_failing_github_api_becomes_a_note_on_the_page(sb, described, github):
    sb.env["REPO_URL"] = "https://github.com/o/r"  # the project's
    github.fail = 401
    said = described("token-auth")
    assert said["lists"] == said["run_items"] == []
    assert said["branches_error"].startswith("GitHub did not list them")  # WEB-152: the start box says why
    [note] = said["notes"]
    assert note.startswith("github list: POST ") and note.endswith("/graphql: HTTP 401 Bad credentials")


def test_a_web_action_runs_in_its_plugin_alone_and_fails_unless_done(sb, github):
    """plugins_web_action sources one enabled plugin's web.sh with WEB_ACTION set; it must say
    web_action_done, else the run fails with its first note."""
    act = lambda *args, plugins="token-auth git-workspace": sb.bash(  # noqa: E731  the repo: the core's REPO_URL
        f"ENABLED_PLUGINS='{plugins}'\nplugins_web_action " + " ".join(args), REPO_URL="https://github.com/o/r")
    act("token-auth", "close-pr", "3").ok()
    assert github.requests == [  # commented on, then closed, as gh pr close --comment does
        ("POST", "/repos/o/r/issues/3/comments", "tok", {"body": "Closed from the sandbox's web UI, with the session that worked on it."}),
        ("PATCH", "/repos/o/r/pulls/3", "tok", {"state": "closed"})]
    github.fail = 404
    act("token-auth", "close-pr", "9").dies("/repos/o/r/issues/9/comments: HTTP 404")
    act("token-auth", "merge-pr", "3").dies("no web action")
    act("token-auth", "close-pr", "'3; rm -rf /'").dies("not a pull request number")
    act("token-auth", "close-pr", "3", plugins="git-workspace").dies("not enabled")
    assert len(github.requests) == 3  # nothing asked GitHub for the refused ones


@pytest.mark.parametrize("rollup, status", [
    ([], None),
    ([{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"},
      {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SKIPPED"},
      {"__typename": "StatusContext", "state": "SUCCESS"}], ("ok", "CI: 3 checks passed")),
    ([{"__typename": "CheckRun", "status": "QUEUED", "conclusion": ""},
      {"__typename": "StatusContext", "state": "FAILURE"}], ("fail", "CI: 1 of 2 checks failed")),
    ([{"__typename": "StatusContext", "state": "PENDING"},
      {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "NEUTRAL"}], ("pending", "CI: 1 of 2 checks running")),
])
def test_a_pull_requests_ci_status(sb, described, github, rollup, status):
    sb.env["REPO_URL"] = "https://github.com/o/r"  # the project's
    github.open = [{"number": 1, "title": "t", "url": "u", "headRefName": "b", "headRefOid": "c", "isDraft": False, "statusCheckRollup": rollup}]
    [item] = described("token-auth")["run_items"]
    assert (item.get("status"), item.get("status_text")) == (status or (None, None))


def test_github_lists_with_the_projects_app_token_minted_once(sb, described, github):
    """The page asks as the App, with a token kept 40 minutes in a directory only this user can read."""
    sb.env["REPO_URL"] = "https://github.com/o/r"  # the project's
    mint, mints = github.mint, sb.tmp / "mints"
    mint.write_text(f'#!/bin/sh\necho "$GH_APP_ID $GH_PRIVATE_KEY_FILE $REPO_URL" >>"{mints}"\necho ghs-app\n')
    app = {"GH_USERNAME": "alice"}
    for _ in range(2):
        described("token-auth", **app)
    assert [r[2] for r in github.requests] == ["ghs-app", "ghs-app"]
    assert mints.read_text() == "7 /k.pem https://github.com/o/r\n"  # the second page used the kept one
    [kept] = (sb.home / ".cache/claude-sandbox/token-auth").iterdir()
    assert kept.stat().st_mode & 0o077 == 0 and kept.parent.stat().st_mode & 0o077 == 0

    mint.write_text('#!/bin/sh\necho "mint-gh-token: HTTP 401" >&2\nexit 1\n')
    said = described("token-auth", **{**app, "GH_APP_ID": 8})  # another App: not the kept token
    assert said["lists"] == [] and said["notes"] == ["mint-gh-token: HTTP 401"]


def test_github_auth_without_the_granted_permissions_briefs_the_roles_access(sb, relocated, creds):
    """A run whose minter wrote no github-permissions: what its access asks for (TOK-25, TOK-36)."""
    sb.stub("sleep", "exit 1")
    (creds / "github-permissions").unlink()
    run = relocated("token-auth/github-app", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git",
                    GH_ACCESS="review", PLUGIN_DIR=REPO / "plugins/token-auth").ok()
    assert "no others: contents: read, pull_requests: write, issues: read, actions: read, checks: read, statuses: read, metadata: read." in run.prompt
