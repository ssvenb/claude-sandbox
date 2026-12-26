"""Acceptance tests of REQUIREMENTS.md's Plugins › github: a run end to end (its image's plugins, the
tokens mounted in its container), the container's gh and git (the plugin's container stage and its gh,
as the container runs them), and the project's view as the polling service composes it."""
import socket

import pytest
from support.harness import git

TOKENS = {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}
REPO_URL = "https://github.com/o/r.git"


def config(*, github=True, repo="https://github.com/o/r", **plugins):
    """The project's settings: its repo the project file's own `repo` (CFG-04), the github plugin
    switched on where `github`."""
    found = {"github": {"enabled": True}} if github else {}
    return {**({"repo": repo} if repo else {}), "plugins": {**found, **plugins}}


# --- the run ------------------------------------------------------------------------------------------

def test_GH_02_where_the_github_plugin_is_enabled_for_a_run_its_image_installs_gh(run):
    done = run(config(**TOKENS))
    assert done.returncode == 0, done.stderr
    assert "github" in done.build_args["ENABLED_PLUGINS"].split()
    done = run(config(github=False, **TOKENS))
    assert done.returncode == 0, done.stderr
    assert "github" not in done.build_args["ENABLED_PLUGINS"].split()


def test_GH_03_CRED_01_CRED_06_the_runs_github_tokens_are_minted_as_the_credentials_services_and_mounted_read_only(run, sb):
    """GH-03: the run's github tokens are minted as its credentials and mounted read-only at
    /run/credentials; on the credentials service (CRED-06): they are timed credentials the service
    mints, in the run's directory of the credentials service's own
    ($HOME/.local/state/claude-sandbox/credentials, CRED-01)."""
    from pathlib import Path
    done = run(config(**TOKENS))
    assert done.returncode == 0, done.stderr
    assert any(b.endswith(":/run/credentials:ro") for b in done.binds)
    assert done.seen == {"github-token": "tok", "github-token-all": "tok", "github-permissions": "tok"}
    assert "🔑 Credentials: github-token github-token-all github-permissions" in done.stdout  # refreshed as the run's (TOK-14)
    [source] = [Path(b.split(":")[0]) for b in done.binds if b.split(":")[1] == "/run/credentials"]
    service = Path(sb.env["HOME"]) / ".local/state/claude-sandbox/credentials"
    assert service in source.parents, f"CRED-01: /run/credentials is {source}, not a run's directory in {service}"


def test_GH_03_TOK_69_a_project_groups_run_gets_its_github_tokens_mounted_too(run):
    done = run(config(repo="", **TOKENS), "--group", "test")
    assert done.returncode == 0, done.stderr
    assert set(done.seen or {}) == {"github-token", "github-token-all", "github-permissions"}


@pytest.mark.parametrize("plugins", [
    {},  # no provider of github-app tokens enabled
    {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}},  # the view's, never a run's
], ids=["no-provider", "host-tokens-only"])
def test_GH_11_without_a_github_app_token_for_the_run_no_github_token_is_mounted(run, plugins):
    """GH-11; GH-22: a group's `hostTokens` (the configuration without a role's) never reach a run's container."""
    done = run(config(**plugins))
    assert done.returncode == 0, done.stderr
    assert not {"github-token", "github-token-all", "github-permissions"} & set(done.seen or {})
    assert "GITHUB_HOST" not in done.env


# --- the container: gh and git -----------------------------------------------------------------------

def test_GH_04_gh_is_logged_in_with_github_token_on_the_runs_repos_host(container):
    container(REPO_URL=REPO_URL).ok()
    assert container.calls()[:2] == ["auth login --hostname github.com --with-token", "ghs-repo"]


def test_GH_04_on_an_enterprise_servers_repo_gh_is_logged_in_on_its_host(container):
    container(REPO_URL="https://GHE.example.com/o/r.git").ok()
    assert container.calls()[0] == "auth login --hostname ghe.example.com --with-token"


def test_GH_04_without_a_repo_gh_is_logged_in_on_the_host_its_tokens_are_for(container):
    container(REPO_URL="", GITHUB_HOST="ghe.example.com").ok()
    assert container.calls()[0] == "auth login --hostname ghe.example.com --with-token"


def test_GH_06_git_authenticates_to_the_runs_https_repo_with_github_token(container):
    container(REPO_URL=REPO_URL).ok()
    for url in ("https://github.com/o/r", "https://github.com/o/r.git"):
        assert container.helpers(url)[-1] == "!/usr/bin/gh auth git-credential"  # gh's login: github-token


def test_GH_06_a_repo_that_is_no_https_url_gets_no_helper_of_its_own(container):
    container(REPO_URL="git@github.com:o/r.git").ok()
    assert container.helpers("https://github.com/o/r") == [] and container.helpers("https://github.com/o/r.git") == []


def test_GH_07_git_uses_github_token_all_for_every_other_repo_on_that_host(container):
    container(REPO_URL=REPO_URL).ok()
    assert container.helpers("https://github.com")[-1] == \
        f"!GH_TOKEN=$(cat {container.creds}/github-token-all) /usr/bin/gh auth git-credential"


@pytest.mark.parametrize("args, token", [
    (["-R", "other/thing", "issue", "list"], "ghs-all"),
    (["--repo=other/thing", "pr", "view", "1"], "ghs-all"),
    (["api", "repos/other/thing/issues"], "ghs-all"),
    (["repo", "view", "other/thing"], "ghs-all"),
    (["-R", "o/r", "pr", "list"], "login"),
    (["api", "/repos/O/R/pulls"], "login"),
])
def test_GH_07_gh_uses_github_token_all_for_every_repo_but_the_runs(wrapper, args, token):
    assert wrapper(*args, REPO_URL=REPO_URL).startswith(f"token={token} ")


@pytest.mark.parametrize("args, target, base", [
    (["pr", "create", "--title", "t"], "dev", "--base dev"),
    (["pr", "create", "--title", "t", "--base", "main"], "dev", None),       # its own base
    (["pr", "create", "-Bmain", "--title", "t"], "dev", None),
    (["pr", "create", "--title", "t"], "", None),                            # no target branch
    (["-R", "other/thing", "pr", "create", "--title", "t"], "dev", None),    # not the run's repo
])
def test_GH_08_a_pull_request_on_the_runs_repo_without_a_base_targets_the_runs_target_branch(sb, wrapper, args, target, base):
    checkout = sb.tmp / "workspace"  # the container's /workspace: the run's repo, its origin
    checkout.mkdir()
    git("init", "-q", checkout, cwd=sb.tmp)
    git("remote", "add", "origin", REPO_URL, cwd=checkout)
    said = wrapper(*args, cwd=checkout, REPO_URL=REPO_URL, TARGET_BRANCH=target)
    assert said.endswith(" " + base) if base else "--base dev" not in said


def test_GH_09_GH_10_the_agent_is_briefed_on_what_its_tokens_may_do_and_on_seeing_ci_to_green(container):
    """GH-09; GH-10: seeing its pull request's CI through to green is in the briefing, which tells the
    session it learns of its CI's results from the messages its role's triggers send it (ORC-272), and
    not to wait for, watch or poll its checks (no `gh pr checks --watch`)."""
    run = container(REPO_URL=REPO_URL).ok()
    assert "which it may use with these permissions and no others: contents: write, metadata: read, pull_requests: write" in run.prompt
    assert "CI is green" in run.prompt
    assert "--watch" not in run.prompt and "gh run watch" not in run.prompt, \
        f"GH-10: the briefing still tells the session to watch its checks: {run.prompt}"
    assert "trigger" in run.prompt.lower() and "message" in run.prompt.lower(), \
        f"GH-10: the briefing does not say the CI's results come as messages of its role's triggers: {run.prompt}"


@pytest.mark.parametrize("granted, briefed", [
    ('{"contents": "write", "metadata": "read"}', True),
    ('{"issues": "write"}', True),
    ('{"contents": "read", "pull_requests": "read", "metadata": "read"}', False),
    ("{}", False),
])
def test_GH_23_where_github_token_writes_anything_the_agent_is_told_to_file_sandbox_issues(container, granted, briefed):
    (container.creds / "github-permissions").write_text(granted)
    run = container(REPO_URL=REPO_URL).ok()
    assert ("gh issue create --repo ssvenb/claude-sandbox" in run.prompt) == briefed
    assert "## GitHub" in run.prompt


def test_GH_11_without_github_token_gh_and_git_get_nothing_and_the_agent_is_told_nothing(container):
    for name in ("github-token", "github-token-all", "github-permissions"):
        (container.creds / name).unlink()
    run = container(REPO_URL=REPO_URL).ok()
    assert container.calls() == [] and container.helpers("https://github.com") == [] and run.prompt == ""


# --- the project's view ---------------------------------------------------------------------------------

POLL = {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}
OPEN = [{"number": 3, "title": "t", "url": "u3", "headRefName": "feature/x", "headRefOid": "c3", "isDraft": False,
         "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "FAILURE"}]}]


def test_GH_12_the_projects_view_lists_its_open_pull_requests_with_their_ci_and_its_issues(sb, github, viewed):
    sb.config(config(**POLL))
    github.open, github.issues = OPEN, [{"number": 7, "title": "i", "url": "u7"}]
    said = viewed()
    assert said["notes"] == []
    assert len(said["run_items"]) == 1, f"the open pull request #3 is not listed (the project's repo, CFG-04): {said}"
    [pr] = said["run_items"]
    assert (pr["ref"], pr["status"], pr["status_text"]) == ("#3", "fail", "CI: 1 of 1 checks failed")
    assert [i["ref"] for i in said["lists"][0]["items"]] == ["#7"]
    assert {r[2] for r in github.requests} == {"tok"}  # with the view's token


@pytest.mark.parametrize("plugins", [{}, {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}],
                         ids=["no-provider", "role-tokens-only"])
def test_GH_21_PLG_35_without_a_token_for_the_view_each_sources_call_fails_saying_so_and_why(sb, github, viewed, plugins):
    """GH-21, PLG-35, POLL-12: no github-app token is configured for the project: each source's first
    call fails with one line saying so and why, and asks GitHub nothing: nothing is listed, and the start
    box says that the branches could not be. With a last result: test_polling_service.py."""
    sb.config(config(**plugins))
    github.open, github.issues = OPEN, [{"number": 7, "title": "i", "url": "u7"}]
    tokenless(viewed(), "no plugin enabled for the project without a role provides github-app tokens")
    assert github.requests == []


def test_GH_21_PLG_36_a_view_token_that_fails_fails_each_sources_call_with_the_minters_first_line(sb, github, viewed):
    """GH-21, PLG-36, POLL-12: as above, the token's mint failing: why is the minter's first line alone."""
    sb.config(config(**POLL))
    github.mint.write_text('#!/bin/sh\necho "mint-gh-token: HTTP 401 Bad credentials" >&2\necho "more" >&2\nexit 1\n')
    said = viewed()
    tokenless(said, "mint-gh-token: HTTP 401 Bad credentials")
    assert not any("more" in n for n in said["notes"])
    assert github.requests == []


def test_GH_24_a_project_without_a_repo_lists_nothing_and_adds_no_note(sb, github, viewed):
    sb.config(config(repo="", **POLL))
    said = viewed()
    assert said["run_items"] == [] and said["lists"] == [] and "branches_error" not in said
    assert not [n for n in said["notes"] if "github" in n.lower()]
    assert github.requests == []


def unlisted(said):
    """Nothing is listed, and the start box says that the branches could not be: it does where the view
    says why (`branches_error`) and where it has no `branches` (web/src/pages/Dashboard.tsx)."""
    assert said["run_items"] == [] and said["lists"] == [], said
    assert said.get("branches_error") or "branches" not in said, said


def source_notes(said):
    """The note of each of the plugin's sources whose call failed (POLL-12): {source: note}."""
    notes = {s: [n for n in said["notes"] if n.startswith(f"Plugin 'github': source '{s}': ")]
             for s in ("branches", "issues", "pulls", "branch-ci")}
    assert all(len(n) == 1 and "\n" not in n[0] for n in notes.values()), f"not one note in one line a source: {said['notes']}"
    return [n for [n] in notes.values()]


def tokenless(said, why):
    """Each source's call failed, saying that the project has no github-app token and why (GH-21)."""
    unlisted(said)
    assert all("no github-app token" in n and why in n for n in source_notes(said)), said["notes"]


@pytest.mark.parametrize("fail", [401, 502])
def test_GH_25_github_answering_with_an_error_is_a_note_in_one_line_and_the_branches_could_not_be_listed(
        sb, github, viewed, fail):
    """GH-25, POLL-12: each source's first call fails with GitHub's answer: no last result, so nothing
    is listed, and the start box says that the branches could not be. With one: test_polling_service.py."""
    sb.config(config(**POLL))
    github.fail = fail
    said = viewed()
    unlisted(said)
    assert all(f"HTTP {fail}" in n and "Bad credentials" in n for n in source_notes(said)), said["notes"]


def test_GH_25_github_not_answering_at_all_is_a_note_in_one_line(sb, github, viewed):
    """GH-25, POLL-12: nothing listens at GitHub's address: a note a source, saying so."""
    sb.config(config(**POLL))
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]  # bound, not listening: kept, so that nobody else is given it meanwhile
    with closed:
        said = viewed(GITHUB_API_URL=f"http://127.0.0.1:{port}")
    unlisted(said)
    source_notes(said)


def test_GH_16_PLG_66_a_runs_open_pull_request_offers_close_session_and_pr_as_the_delete_dialogs_option(sb, github, viewed):
    """GH-16, PLG-66: the open pull request's `on_delete` names the delete dialog's option label
    **Close session and PR** (ARCHITECTURE: `{action, arg, option?, ask?}`), its action closing it."""
    sb.config(config(**POLL))
    github.open = OPEN
    said = viewed()
    [pr] = said["run_items"]
    act = pr.get("on_delete") or {}
    assert act.get("option") == "Close session and PR", f"the pull request's on_delete: {act}"
    assert (act.get("action"), str(act.get("arg"))) == ("close-pr", "3")
