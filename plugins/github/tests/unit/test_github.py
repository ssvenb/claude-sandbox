"""The github plugin: its container stage (gh and git logged in with the run's tokens, the briefing),
its run's tokens asked of the token interface (plugin.py's on_start, with token-auth providing them),
and the project's view (its sources and close-pr, through run.sh --web against a fake GitHub API,
with token-auth's group hostTokens)."""
import json
import subprocess
import time

import pytest
from support.harness import load
from support.plugins import credentials_of

# --- agent-init.sh: gh and git logged in with the run's tokens, in /run/credentials (here the test's) ---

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
    path = sb.home / "gh-calls"
    return path.read_text().splitlines() if path.exists() else []


def helpers(sb, url):
    done = subprocess.run(["git", "config", "--global", "--get-all", f"credential.{url}.helper"],
                          env=sb._env({}), capture_output=True, text=True)
    return done.stdout.splitlines()


def test_gh_and_git_are_logged_in_with_the_runs_token_and_the_agent_briefed(sb, relocated, creds):
    """GH-04, GH-06, GH-07, GH-09, GH-10."""
    sb.stub("sleep", "exit 1")  # no token watcher here
    run = relocated("github", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git", after='echo "GH_HOST=$GH_HOST"').ok()
    assert run.out.splitlines()[-1] == "GH_HOST=github.com"
    assert gh_calls(sb) == ["auth login --hostname github.com --with-token", "tok-1", "auth setup-git --hostname github.com"]
    # every repo with the read-only token, the run's own (either spelling) with gh's login
    assert helpers(sb, "https://github.com") == ["", f"!GH_TOKEN=$(cat {creds}/github-token-all) /usr/bin/gh auth git-credential"]
    for url in ("https://github.com/o/r", "https://github.com/o/r.git"):
        assert helpers(sb, url) == ["", "!/usr/bin/gh auth git-credential"]
    # What the tokens may do, never what to do with them: that is the role's briefing.
    assert "## GitHub" in run.prompt
    assert "which it may use with these permissions and no others: contents: write, metadata: read, pull_requests: write" in run.prompt
    assert "gh pr create" not in run.prompt
    assert "except that it may create issues" in run.prompt and "gh issue create --repo ssvenb/claude-sandbox" in run.prompt
    # GH-10: a pull request's CI seen through to green, every session's.
    assert "not done until its CI is green" in run.prompt and "--watch" not in run.prompt
    assert "messages your role's triggers send you" in run.prompt


@pytest.mark.parametrize("granted, may, issues", [
    ('{"contents": "read", "pull_requests": "write"}', "contents: read, pull_requests: write", True),
    ('{"contents": "read", "metadata": "read"}', "contents: read, metadata: read", False),
])
def test_the_agent_is_briefed_on_the_permissions_granted(sb, relocated, creds, granted, may, issues):
    """GH-09: by what the token is granted (github-permissions, TOK-60), not by the role's access."""
    sb.stub("sleep", "exit 1")
    (creds / "github-permissions").write_text(granted)
    run = relocated("github", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git").ok()
    assert "no others: " + may + "." in run.prompt
    assert ("gh issue create" in run.prompt) == issues and ("may create issues" in run.prompt) == issues


def test_a_repo_on_an_enterprise_server_is_its_host_and_another_checkout_gets_no_own_helper(sb, relocated, creds):
    sb.stub("sleep", "exit 1")
    run = relocated("github", {"/run/credentials": creds}, REPO_URL="git@GHE.example.com:o/r.git", AGENT_PROMPT_FILE="").ok()
    assert gh_calls(sb)[0] == "auth login --hostname ghe.example.com --with-token"
    assert helpers(sb, "https://ghe.example.com")[1].endswith("/usr/bin/gh auth git-credential")
    assert subprocess.run(["git", "config", "--global", "--get-regexp", r"credential\..*/o/r"], env=sb._env({}),
                          capture_output=True, text=True).stdout == ""
    assert run.prompt == ""  # no agent to brief (dev-server's demo)


def test_gh_is_handed_each_new_token_as_it_arrives(sb, relocated, creds):
    """GH-05: the host re-mints every 40 minutes and replaces the file; a minute later gh is logged in with it."""
    sb.stub("sleep", f'''n=$(cat "$HOME/sleeps" 2>/dev/null || echo 0); echo $((n + 1)) >"$HOME/sleeps"
case $n in 0) exit 0 ;; 1) echo tok-2 >"{creds}/github-token"; exit 0 ;; *) exit 1 ;; esac
''')
    relocated("github", {"/run/credentials": creds}).ok()
    for _ in range(100):
        if (sb.home / "sleeps").exists() and (sb.home / "sleeps").read_text() == "3\n":
            break
        time.sleep(0.05)
    calls = gh_calls(sb)
    assert calls.count("auth login --hostname github.com --with-token") == 2  # once: the same token is no news
    assert calls[-2:] == ["auth login --hostname github.com --with-token", "tok-2"]


def test_without_a_github_token_gh_and_git_get_nothing_and_the_agent_is_told_nothing(sb, relocated, creds):
    """GH-11."""
    (creds / "github-token").unlink()
    run = relocated("github", {"/run/credentials": creds}, REPO_URL="https://github.com/o/r.git").ok()
    assert gh_calls(sb) == [] and helpers(sb, "https://github.com") == [] and run.prompt == ""


# --- the run: its tokens, asked of the token interface (plugin.py) -------------------------------------

def test_a_run_gets_its_roles_three_tokens_mounted_from_whichever_plugin_provides_them(run_executor, sb, hosted, github):
    """GH-03, TOK-21, TOK-33, TOK-60: registered by github, minted by token-auth (the role's entry),
    each the token alone."""
    github.mint.write_text('#!/bin/sh\necho "ghs${*:+ $*}-$GH_ACCESS"\n')
    sb.config({"plugins": {"github": {"enabled": True},
                           "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": "review"}],
                                          "hostTokens": [{"kind": "github-app", "auth": "coder", "access": "read"}]}}})
    s = hosted("token-auth github", GH_APP_ID="7", GH_PRIVATE_KEY_FILE=github.key, REPO_URL="https://github.com/o/r")
    assert credentials_of(s) == {"github-token": "ghs-review", "github-token-all": "ghs --all-review",
                                 "github-permissions": "ghs --granted-review"}
    assert not any("secret" in e.partition(":")[2] or str(github.key) in e for e in s.spec.entries)  # TOK-59
    assert "env:GITHUB_HOST=github.com" in s.spec.entries


def test_a_groups_run_on_an_enterprise_server_logs_gh_in_to_the_host_its_tokens_are_for(run_executor, sb, hosted, github, relocated, creds):
    """#274 review: a project group's run has no repo to tell the host; its tokens' host is the one."""
    sb.config({"plugins": {"github": {"enabled": True}, "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    s = hosted("token-auth github", GH_APP_ID="7", GH_PRIVATE_KEY_FILE=github.key, GH_HOST="ghe.example.com")
    assert "env:GITHUB_HOST=ghe.example.com" in s.spec.entries
    sb.stub("sleep", "exit 1")
    relocated("github", {"/run/credentials": creds}, REPO_URL="", GITHUB_HOST="ghe.example.com").ok()
    assert gh_calls(sb)[0] == "auth login --hostname ghe.example.com --with-token"
    assert helpers(sb, "https://ghe.example.com")[1].endswith("/usr/bin/gh auth git-credential")


@pytest.mark.parametrize("plugins_, config", [
    ("github", {"github": {"enabled": True}}),  # no provider enabled
    ("token-auth github", {"github": {"enabled": True}, "token-auth": {"tokens": [{"kind": "gcp-service-account", "auth": "data"}]}}),
    # GH-22, TOK-55: a group's tokens without a role are never a run's
    ("token-auth github", {"github": {"enabled": True}, "token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}),
])
def test_a_run_without_a_github_token_registers_none_and_goes_on(run_executor, sb, hosted, github, plugins_, config):
    """GH-11, PLG-35."""
    sb.config({"plugins": config})
    s = hosted(plugins_, GCP_SERVICE_ACCOUNT="sa@p.iam.gserviceaccount.com", REPO_URL="https://github.com/o/r")
    assert not {"github-token", "github-token-all", "github-permissions"} & set(credentials_of(s))


def test_a_runs_token_that_cannot_be_minted_stops_it_naming_github_and_what_the_minter_said(run_executor, sb, hosted, github, capfd):
    """TOK-11, PLG-36: all the provider's minter wrote to its standard error, its first line first."""
    from common.host import Die
    github.mint.write_text('#!/bin/sh\necho "mint-gh-token: HTTP 401" >&2\necho "check the App ID" >&2\nexit 1\n')
    sb.config({"plugins": {"github": {"enabled": True}, "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    with pytest.raises(Die):
        hosted("token-auth github", GH_APP_ID="7", GH_PRIVATE_KEY_FILE=github.key)
    assert "Plugin 'github': Could not mint credential 'github-token':\nmint-gh-token: HTTP 401\ncheck the App ID" in capfd.readouterr().err


# --- the project's view: sources and close-pr (the polling service's jobs) -----------------------------

GH_OPEN = [{"number": 3, "title": "t", "url": "u3", "headRefName": "claude-code/20261112-09fc4c", "headRefOid": "c3", "isDraft": True,
            "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"},
                                  {"__typename": "CheckRun", "status": "IN_PROGRESS", "conclusion": None}]},
           {"number": 4, "title": "by hand", "url": "u4", "headRefName": "feature/login", "headRefOid": "c4", "isDraft": False,
            "statusCheckRollup": []},
           {"number": 5, "title": "fork", "url": "u5", "headRefName": "main", "headRefOid": "c5", "isDraft": False,
            "isCrossRepository": True, "statusCheckRollup": []}]
GH_MERGED = [{"number": 2, "title": "m", "url": "u2", "headRefName": "claude-code/20261111-0a0a0a"}]
GH_ISSUES = [{"number": 7, "title": "i", "url": "u7"}]
POLL = {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}


def project(sb, repo="https://github.com/o/r", github_=True, token_auth=POLL, **more):
    """A project of a group that switches github on (GH-01) and gives the view token-auth's hostTokens."""
    plugins_ = {"git-workspace": {"enabled": True}, **({"github": {"enabled": True}} if github_ else {}),
                **({"token-auth": token_auth} if token_auth else {}), **more}
    sb.config({"repo": repo, "plugins": plugins_})


def test_the_view_lists_pull_requests_issues_and_branches_handed_to_no_run(sb, github, viewed):
    """GH-12, GH-13 (newest first, each with its last commit's time), GH-15, GH-16, GH-18: with the
    group's token without a role, as the App. No item or branch is handed to a run (no tie, PLG-67)."""
    project(sb)
    assert '"enabled": true' in (sb.tmp / "settings/groups/test.json").read_text()  # the group's switch
    github.open, github.merged, github.issues = GH_OPEN, GH_MERGED, GH_ISSUES
    github.branches = [{"name": "claude-code/20261112-09fc4c", "target": {"committedDate": "2026-12-02T00:00:00Z"}},
                       {"name": "main", "target": {"committedDate": "2026-12-01T00:00:00Z"}}]
    said = viewed()
    assert "github" in said["plugins"] and said["notes"] == []
    assert said["branches"] == [{"branch": "claude-code/20261112-09fc4c", "date": "2026-12-02T00:00:00Z"},
                                {"branch": "main", "date": "2026-12-01T00:00:00Z"}]
    assert {(m, p, t) for m, p, t, _ in github.requests} == {
        ("POST", "/graphql", "tok"), ("GET", "/repos/o/r/actions/runs?per_page=100", "tok"),
        ("GET", "/repos/o/r/pulls?state=all&sort=updated&direction=desc&per_page=50", "tok")}  # GH-42
    assert {json.dumps(b["variables"]) for *_, b in github.requests if b} <= {'{"owner": "o", "name": "r"}', '{"owner": "o", "name": "r", "after": null}'}
    close = lambda n, t: {"action": "close-pr", "arg": n, "plugin": "github", "option": "Close session and PR"}  # noqa: E731 GH-16
    shown = [{k: v for k, v in i.items() if k not in (
        "number", "head_branch", "fork", "draft", "reviews", "merged", "event_status", "event_status_text")}
             for i in said["run_items"]]
    # GH-35: what its events function compares, beside what the page shows.
    assert [(i["number"], i["fork"], i.get("draft"), i.get("reviews"), i.get("merged")) for i in said["run_items"]] == [
        (3, False, True, [], None), (4, False, False, [], None), (5, True, False, [], None), (2, False, None, None, True)]
    assert [i["head_branch"] for i in said["run_items"]][:2] == ["claude-code/20261112-09fc4c", "feature/login"]
    assert shown == [
        {"ref": "#3", "title": "t", "url": "u3", "branch": "claude-code/20261112-09fc4c", "sha": "c3", "section": "Pull requests",
         "on_delete": close("3", "t"), "note": "Draft", "status": "pending", "status_text": "CI: 1 of 2 checks running"},
        {"ref": "#4", "title": "by hand", "url": "u4", "branch": "feature/login", "sha": "c4", "section": "Pull requests",
         "on_delete": close("4", "by hand")},
        {"ref": "#5", "title": "fork", "url": "u5", "sha": "c5", "section": "Pull requests",  # a fork's: no branch (#407)
         "on_delete": close("5", "fork")},
        {"ref": "#2", "title": "m", "url": "u2", "branch": "claude-code/20261111-0a0a0a",
         "note": "Merged", "status": "done", "status_text": "Merged"}]
    assert {s["name"]: s["seconds"] for s in said["catalog"]["sources"] if s["plugin"] == "github"} == {
        "pulls": 10, "branch-ci": 10, "issues": 60, "branches": 60}  # GH-18
    [issues] = said["lists"]
    [issue] = issues["items"]
    assert issues["title"] == "Issues" and {k: issue[k] for k in ("ref", "title", "url")} == {"ref": "#7", "title": "i", "url": "u7"}
    task = issue["start"]["task"]
    assert issue["start"]["label"] == "Resolve" and "role" not in issue["start"]  # unset: the page asks (WEB-177)
    assert task.startswith("Resolve GitHub issue #7: i (u7).") and "gh issue view 7 --comments" in task and "Closes #7" in task
    assert "open questions or decisions" in task and "ask the user" in task
    assert "gh pr checks" not in task  # GH-10: the briefing's, not the task's


def test_resolve_runs_as_githubs_resolve_role(sb, github, viewed):
    """GH-19, WEB-176."""
    project(sb)
    github.issues = GH_ISSUES
    system = json.loads((sb.tmp / "settings/settings.json").read_text())
    [issue] = viewed()["lists"][0]["items"]
    assert "role" not in issue["start"]
    (sb.tmp / "settings/settings.json").write_text(json.dumps({**system, "plugins": {"github": {"resolveRole": "reviewer"}}}))
    [issue] = viewed()["lists"][0]["items"]
    assert issue["start"]["role"] == "reviewer"


@pytest.mark.parametrize("rollup, status", [
    ([], None),
    ([{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"},
      {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SKIPPED"},
      {"__typename": "StatusContext", "state": "SUCCESS"}], ("ok", "CI: 3 checks passed")),
    ([{"__typename": "CheckRun", "status": "QUEUED", "conclusion": ""},
      {"__typename": "StatusContext", "state": "FAILURE"}], ("fail", "CI: 1 of 2 checks failed")),
] + [
    ([{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": c}], ("fail", "CI: 1 of 1 checks failed"))
    for c in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE")
] + [
    ([{"__typename": "StatusContext", "state": "PENDING"},
      {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "NEUTRAL"}], ("pending", "CI: 1 of 2 checks running")),
    ([{"__typename": "StatusContext", "state": "EXPECTED"}], ("pending", "CI: 1 of 1 checks running")),
])
def test_a_pull_requests_ci_status(rollup, status):
    """GH-14."""
    got = load("plugins/github/plugin.py").ci(rollup)
    assert (got.get("status"), got.get("status_text")) == (status or (None, None))


def test_more_branches_than_it_lists_is_a_note(sb, github, viewed):
    """GH-13: up to 5,000 branches, newest first, and a note where the repo has more (here the cap
    is 50 pages of one: the fake API's)."""
    project(sb)
    github.branch_pages = [[{"name": f"b{k}", "target": {"committedDate": None}}] for k in range(51)]
    said = viewed()
    assert len(said["branches"]) == 50
    assert said["notes"] == ["github branches: the repo has more than 50 branches; the start box lists those with the newest commits"]


def test_a_failing_github_api_fails_each_sources_call_with_its_answer(sb, github, viewed):
    """GH-25, POLL-12: with no last result, nothing is listed; no `branches`, which the start box says."""
    project(sb)
    github.fail = 401
    said = viewed()
    assert said["lists"] == said["run_items"] == []
    assert "branches" not in said
    notes = [n for n in said["notes"] if n.startswith("Plugin 'github': ")]
    assert sorted(n.split(": ")[1] for n in notes) == [f"source '{s}'" for s in ("branch-ci", "branches", "issues", "pulls")]
    assert all(n.endswith(": HTTP 401 Bad credentials") for n in notes)


def tokenless(why):
    return [f"Plugin 'github': source '{s}': no github-app token for the project: {why}"
            for s in ("branch-ci", "branches", "issues", "pulls")]


@pytest.mark.parametrize("repo", ["https://github.com/o/r", "https://gitlab.com/o/r"])
@pytest.mark.parametrize("token_auth", [None, {"tokens": []}])
def test_without_a_token_for_the_view_each_sources_call_fails_saying_why(sb, github, viewed, token_auth, repo):
    """GH-21, PLG-35: no plugin enabled without a role provides github-app tokens (token-auth off, or
    set up for runs alone): wherever the project's repo is, each call fails, asking GitHub nothing."""
    project(sb, repo=repo, token_auth=token_auth)
    said = viewed()
    assert sorted(n for n in said["notes"] if n.startswith("Plugin 'github'")) == tokenless(
        "no plugin enabled for the project without a role provides github-app tokens")
    assert "branches_error" not in said and "branches" not in said
    assert github.requests == []


def test_a_view_token_that_cannot_be_minted_fails_each_sources_call_with_the_minters_first_line(sb, github, viewed):
    """PLG-36, GH-21."""
    project(sb)
    github.mint.write_text('#!/bin/sh\necho "mint-gh-token: HTTP 401" >&2\necho "more" >&2\nexit 1\n')
    said = viewed()
    assert sorted(n for n in said["notes"] if n.startswith("Plugin 'github'")) == tokenless("mint-gh-token: HTTP 401")
    assert "branches" not in said and github.requests == []


def test_the_views_token_is_minted_once_for_its_three_sources_and_kept(sb, github, viewed):
    """TOK-58, through the view: the second look uses the kept token."""
    project(sb)
    mints = sb.tmp / "mints"
    github.mint.write_text(f'#!/bin/sh\necho "$GH_APP_ID $REPO_URL" >>"{mints}"\necho ghs-app\n')
    viewed()
    viewed()
    assert {r[2] for r in github.requests} == {"ghs-app"}
    assert set(mints.read_text().splitlines()) == {"7 https://github.com/o/r"} and len(mints.read_text().splitlines()) <= 3


def test_nothing_is_asked_without_the_switch_or_a_github_repo(sb, github, viewed):
    """GH-01: off by default; GH-12: the project's origin on GitHub."""
    project(sb, github_=False)
    assert "github" not in viewed()["plugins"]
    project(sb, repo="")
    said = viewed()
    assert said["lists"] == said["run_items"] == [] and "branches_error" not in said
    assert github.requests == []


def test_close_pr_comments_then_closes_as_the_app_and_refuses_what_is_no_number(sb, github, viewed):
    """GH-16, GH-17: the item's argument, data; what failed is its message."""
    project(sb)
    assert viewed.act("github", "close-pr", "3") == {"ok": {}}
    assert github.requests == [
        ("POST", "/repos/o/r/issues/3/comments", "tok", {"body": "Closed from the sandbox's web UI, with the session that worked on it."}),
        ("PATCH", "/repos/o/r/pulls/3", "tok", {"state": "closed"})]
    github.fail = 404
    assert viewed.act("github", "close-pr", "9")["error"].endswith("/repos/o/r/issues/9/comments: HTTP 404 Bad credentials")
    for arg in ("3; rm -rf /", "-1", "03", ""):
        assert viewed.act("github", "close-pr", arg) == {"error": f"not a pull request number: {arg}"}
    assert viewed.act("github", "reopen-pr", "3") == {"error": "Plugin 'github' registered no action 'reopen-pr'."}
    assert len(github.requests) == 3  # nothing asked GitHub for the refused ones
    project(sb, token_auth=None)
    github.fail = None
    assert "no plugin enabled for the project without a role provides github-app tokens" in viewed.act("github", "close-pr", "3")["error"]


def test_the_view_marks_the_repos_default_branch(monkeypatch):
    """GH-33: the default branch is marked `default` among the branches, and added where it is not
    among those listed."""
    plugin = load("plugins/github/plugin.py")

    class Project:
        slug, token = ("o", "r"), "t"

        def __init__(self, *a, **k):
            pass

        def ask(self, what):
            return Project.found
    monkeypatch.setattr(plugin, "Project", Project)
    Project.found = {"branches": [{"name": "main", "date": "d1"}, {"name": "feat", "date": "d2"}], "more": False, "default": "main"}
    assert plugin.branches(None) == {"branches": [{"branch": "main", "date": "d1", "default": True}, {"branch": "feat", "date": "d2"}]}
    Project.found = {"branches": [{"name": "feat", "date": "d2"}], "more": False, "default": "trunk"}
    assert plugin.branches(None)["branches"][-1] == {"branch": "trunk", "date": None, "default": True}
    Project.found = {"branches": [{"name": "feat", "date": "d2"}], "more": False, "default": None}
    assert plugin.branches(None) == {"branches": [{"branch": "feat", "date": "d2"}]}
