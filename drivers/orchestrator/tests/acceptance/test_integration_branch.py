"""REQUIREMENTS.md › Plugins › orchestrator (ORC-180..ORC-189) and › github (GH-26), SECURITY.md ›
Plugins › orchestrator (ORC-190..ORC-192) and token-auth's TOK-72: an orchestrator's integration
branch, which its `create_branch` creates and into which its `merge_pull_request` merges, the whole
way from its agent's MCP server to a stand-in GitHub (conftest.py: what that answers, and the
fixture `orchestrator`).

The orchestrator's run abc123 was created on 2026-12-10, its group work's branchPrefix lead: its
integration branch on project app (repo o/app) is lead/20261210-abc123 (ORC-180, GW-04)."""
import datetime
import json

import pytest

from interfaces.driver.host import delegation

PR = 5


def refs_created(o):
    return [r for r in o.github.asked("POST", r"/repos/o/app/git/refs")]


def merges(o):
    return o.github.asked("PUT", r"/repos/o/app/pulls/\d+/merge")


# --- ORC-180, ORC-181, ORC-182, GH-26: create_branch ------------------------------------------------

def test_ORC_180_ORC_181_GH_26_create_branch_creates_the_integration_branch_at_the_default_branchs_head(orchestrator):
    """ORC-180, ORC-181: o/app has no lead/20261210-abc123: it is created at main's head commit, and
    the answer names it. GH-26: as the App's bot, with the hostTokens github-token."""
    o = orchestrator
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    assert o.integration in o.said(answer), answer
    [(_, _, token, body, _)] = refs_created(o)
    assert body == {"ref": f"refs/heads/{o.integration}", "sha": o.main_head}, body
    assert o.github.branches[o.integration] == o.main_head
    assert {r[2] for r in o.github.requests} == {o.host_token}, "every call with the hostTokens github-token"


def test_ORC_182_create_branch_on_a_repo_that_has_the_branch_says_it_existed_and_changes_nothing(orchestrator):
    """ORC-182: the branch is there already (at another commit): the answer names it and says it
    existed already; nothing written, the branch where it was."""
    o = orchestrator
    o.github.branches[o.integration] = "b" * 40
    answer, failed = o.agent.tool("create_branch", project="app")
    assert not failed, answer
    assert o.integration in o.said(answer) and "already" in o.said(answer).lower(), answer
    assert o.github.writes() == []
    assert o.github.branches[o.integration] == "b" * 40


def test_ORC_180_ORC_182_a_second_create_branch_creates_nothing_more(orchestrator):
    """ORC-180: at most one integration branch per project: the second call finds it."""
    o = orchestrator
    first, failed = o.agent.tool("create_branch", project="app")
    assert not failed, first
    second, failed = o.agent.tool("create_branch", project="app")
    assert not failed, second
    assert "already" in o.said(second).lower(), second
    assert len(refs_created(o)) == 1
    assert set(o.github.branches) == {"main", o.integration}


# --- ORC-183: through the polling service, no plugin code of its own ---------------------------------

def test_ORC_183_the_github_calls_are_made_by_the_polling_services_job_not_the_delegation_service(orchestrator):
    """ORC-183: create_branch and merge_pull_request: every call GitHub gets comes from a job of the
    polling service (its daemon among the caller's ancestors), none from the delegation service's
    own process (here the test's)."""
    import os
    o = orchestrator
    o.github.pull(PR)
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    asked = [r for r in o.github.requests if r[1] != "/graphql"]
    assert asked, "GitHub was asked nothing"
    for method, path, _, _, lineage in asked:
        assert lineage, f"{method} {path}: the caller could not be told"
        assert lineage[0][0] != os.getpid(), f"{method} {path}: asked by the delegation service's own process"
        assert any("services/poll/host/daemon.py" in cmd for _, cmd in lineage), \
            f"{method} {path}: not asked by a job of the polling service: {lineage}"


# --- ORC-184, TOK-72: what makes a project refused -----------------------------------------------------

def no_repo(o):
    o.project["plugins"] = {}


def github_disabled(o):
    o.group["plugins"]["github"] = {"enabled": False}


def no_host_tokens(o):
    del o.group["plugins"]["token-auth"]


def poll_tokens_only(o):
    """TOK-72: the former name, no longer read."""
    o.group["plugins"]["token-auth"] = {"pollTokens": [{"kind": "github-app", "auth": "coder"}]}


@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
@pytest.mark.parametrize("change, says", [
    (no_repo, ("repo",)),
    (github_disabled, ("github", "enabled")),
    (no_host_tokens, ("token",)),
    (poll_tokens_only, ("token",)),
], ids=["no-repo", "github-not-enabled", "no-hostTokens", "TOK-72-pollTokens-only"])
def test_ORC_184_TOK_72_a_project_without_a_repo_the_github_plugin_or_a_host_token_is_refused_saying_which(
        orchestrator, tool, args, change, says):
    """ORC-184 (TOK-72: a group whose token entry is under `pollTokens` alone has no github-app
    token): refused, saying which; nothing written on GitHub."""
    o = orchestrator
    o.github.pull(PR)
    change(o)
    o.write()
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    for word in says:
        assert word in o.said(refusal).lower(), refusal
    assert o.github.writes() == []
    assert o.integration not in o.github.branches


@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_181_ORC_186_a_project_outside_the_orchestrators_group_is_refused(orchestrator, tool, args):
    """ORC-181, ORC-186: a project of its group only."""
    o = orchestrator
    o.project["group"] = "home"
    o.write()
    refusal, failed = o.agent.tool(tool, project="app", **args)
    assert failed, refusal
    assert o.github.writes() == []


# --- ORC-185: the pull request's number ----------------------------------------------------------

@pytest.mark.parametrize("number", [0, -1, 2_147_483_648, 1.5, "5", True, None], ids=repr)
def test_ORC_185_a_number_that_is_no_whole_number_from_1_to_2147483647_is_refused(orchestrator, number):
    """ORC-185: refused; GitHub is asked nothing of a pull request."""
    o = orchestrator
    o.github.pull(PR)
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=number)
    assert failed, refusal
    assert o.github.asked(pattern=r"/repos/o/app/pulls/.*") == []
    assert merges(o) == []


def test_ORC_185_the_largest_number_is_taken(orchestrator):
    """ORC-185: 2,147,483,647 is a pull request's number: merged where it may be."""
    o = orchestrator
    o.github.pull(2_147_483_647)
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=2_147_483_647)
    assert not failed, answer
    assert len(merges(o)) == 1


# --- ORC-186, ORC-187: merge_pull_request ------------------------------------------------------------

@pytest.mark.parametrize("pull", [
    {},
    {"reviews": (("bob", "CHANGES_REQUESTED"), ("bob", "APPROVED"))},                   # its latest approves
    {"reviews": (("ann", "APPROVED"), ("bob", "COMMENTED"))},
    {"checks": (("ci", "completed", "success"), ("lint", "completed", "skipped"))},
    {"checks": (), "statuses": (("ci/legacy", "success"),)},                            # a commit status alone
    {"checks": (("ci", "completed", "success"),), "statuses": (("ci/legacy", "success"),)},
], ids=["approved-green", "changes-then-approved", "approved-and-commented", "skipped-check", "status-only",
        "checks-and-statuses"])
def test_ORC_186_a_pull_request_that_may_be_merged_is_merged_with_a_merge_commit_at_the_head_it_checked(orchestrator, pull):
    """ORC-186: open, no draft, into the integration branch, CI passing on its head (GH-14), an
    approving review and no reviewer whose latest review requests changes: merged with a merge
    commit, only at the head it checked (`sha`), and the answer gives the merge commit."""
    o = orchestrator
    pr = o.github.pull(PR, **pull)
    head = pr["head"]["sha"]
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert not failed, answer
    [(_, _, token, body, _)] = merges(o)
    assert body.get("merge_method") == "merge" and body.get("sha") == head, body
    assert token == o.host_token
    assert pr["merge_commit_sha"] in o.said(answer), answer


def test_ORC_187_a_pull_request_merged_already_is_answered_with_its_merge_commit_and_left_alone(orchestrator):
    """ORC-187: into the integration branch, merged already: the answer says so, with its merge
    commit; nothing written."""
    o = orchestrator
    pr = o.github.pull(PR, merged=True)
    answer, _ = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert pr["merge_commit_sha"] in o.said(answer), answer
    assert "already" in o.said(answer).lower(), answer
    assert o.github.writes() == []


# --- ORC-188: what it refuses to merge -----------------------------------------------------------------

@pytest.mark.parametrize("pull, names", [
    ({"state": "closed"}, ["closed"]),
    ({"draft": True}, ["draft"]),
    ({"checks": (("ci", "completed", "failure"),)}, ["CI"]),
    ({"checks": (("ci", "completed", "success"), ("e2e", "completed", "timed_out"))}, ["CI"]),
    ({"checks": (("ci", "in_progress", None),)}, ["CI"]),
    ({"checks": (), "statuses": (("ci/legacy", "failure"),)}, ["CI"]),
    ({"checks": (), "statuses": (("ci/legacy", "pending"),)}, ["CI"]),
    ({"checks": ()}, ["CI"]),                                                              # no CI at all
    ({"reviews": ()}, ["approv"]),
    ({"reviews": (("ann", "COMMENTED"),)}, ["approv"]),
    ({"reviews": (("ann", "APPROVED"), ("bob", "CHANGES_REQUESTED"))}, ["changes"]),
    ({"reviews": (("ann", "APPROVED"), ("ann", "CHANGES_REQUESTED"))}, ["changes"]),      # its latest requests changes
    ({"draft": True, "reviews": (), "checks": (("ci", "completed", "failure"),)}, ["draft", "approv", "CI"]),
], ids=["closed", "draft", "failing-check", "timed-out-check", "pending-check", "failing-status", "pending-status",
        "no-ci", "no-review", "commented-only", "changes-requested", "latest-requests-changes", "draft-unapproved-red"])
def test_ORC_188_a_pull_request_that_may_not_be_merged_is_refused_naming_each_reason(orchestrator, pull, names):
    """ORC-188: refused, naming each of closed (not merged), draft, CI not passing on its head
    commit, no approving review, a reviewer whose latest review requests changes; nothing merged."""
    o = orchestrator
    o.github.pull(PR, **pull)
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, refusal
    text = o.said(refusal)
    for name in names:
        assert (name in text) if name == "CI" else (name in text.lower()), f"{name!r} not named: {refusal}"
    assert merges(o) == []


# --- ORC-189: GitHub refusing or not answering ---------------------------------------------------------

def test_ORC_189_a_merge_github_refuses_is_answered_with_githubs_answer_in_one_line(orchestrator):
    """ORC-189: the merge refused (a conflict): GitHub's message, one line; no merge reported."""
    o = orchestrator
    pr = o.github.pull(PR)
    o.github.fail[("PUT", r"/repos/o/app/pulls/\d+/merge")] = (405, "Merge conflict between base and head")
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, answer
    assert "Merge conflict between base and head" in o.said(answer) and "\n" not in o.said(answer), answer
    assert not pr["merged"]


def test_ORC_186_ORC_189_a_push_since_the_check_is_not_merged(orchestrator):
    """ORC-186, ORC-189: its head moves after it was checked: GitHub refuses the merge at the head
    checked (409), and that is the answer; nothing merged."""
    o = orchestrator
    pr = o.github.pull(PR)
    checked = pr["head"]["sha"]
    reviews_url = r"/repos/o/app/pulls/\d+/reviews"
    route = o.github.route

    def pushed_meanwhile(method, path, body):  # a push lands once its reviews were read
        answer = route(method, path, body)
        import re
        if method == "GET" and re.fullmatch(reviews_url, path):
            pr["head"]["sha"] = "f" * 40
        return answer
    o.github.route = pushed_meanwhile
    answer, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, answer
    assert "Head branch was modified" in o.said(answer), answer
    assert all(r[3].get("sha") == checked for r in merges(o)), merges(o)
    assert not pr["merged"]


def test_ORC_189_a_branch_github_refuses_to_create_is_answered_with_githubs_answer(orchestrator):
    """ORC-189: the create refused (403): GitHub's message in one line; no branch reported."""
    o = orchestrator
    o.github.fail[("POST", r"/repos/o/app/git/refs")] = (403, "Resource not accessible by integration")
    answer, failed = o.agent.tool("create_branch", project="app")
    assert failed, answer
    assert "Resource not accessible by integration" in o.said(answer) and "\n" not in o.said(answer), answer
    assert o.integration not in o.github.branches


@pytest.mark.parametrize("tool, args", [("create_branch", {}), ("merge_pull_request", {"number": PR})],
                         ids=["create_branch", "merge_pull_request"])
def test_ORC_189_github_not_answering_is_said_in_one_line(orchestrator, monkeypatch, tool, args):
    """ORC-189: nothing listens at GitHub's address: an error in one line, nothing done."""
    import socket
    o = orchestrator
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    monkeypatch.setenv("GITHUB_API_URL", f"http://127.0.0.1:{port}")  # the polling service starts with it
    answer, failed = o.agent.tool(tool, project="app", **args)
    assert failed, answer
    assert "\n" not in o.said(answer).strip(), answer


# --- ORC-190 (SECURITY.md): only into the integration branch --------------------------------------------

@pytest.mark.parametrize("base", ["main", "release/2", "lead/{today}-abc123", "lead/20261210-def456"],
                         ids=["default-branch", "another-branch", "named-for-today", "another-runs"])
def test_ORC_190_a_pull_request_into_any_other_base_is_refused_and_not_merged(orchestrator, base):
    """ORC-190: approved, green, open: but its base is not the orchestrator's integration branch on
    app (the default branch among them, a branch named for today rather than the run's creation
    day, another run's): refused, nothing merged."""
    o = orchestrator
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    o.github.pull(PR, base=base.format(today=today))
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, refusal
    assert merges(o) == []


def test_ORC_190_the_integration_branch_is_the_runs_own_record_not_what_the_socket_says(orchestrator):
    """ORC-190: a request straight on the run's socket naming a base of its own (anything in the
    container may send one) merges nothing into it: whatever it is answered, nothing is merged."""
    import socket
    import os
    o = orchestrator
    o.github.pull(PR, base="main")
    refusal, failed = o.agent.tool("merge_pull_request", project="app", number=PR)
    assert failed, refusal
    for op in ("merge_pull_request", "merge"):
        for extra in ({"base": "main"}, {"integration": "main"}, {"branch": "main"}):
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(60)
            s.connect(os.path.join(o.dir, delegation.SOCKET))
            s.sendall(json.dumps({"v": 1, "op": op, "args": {"project": "app", "number": PR, **extra}}).encode() + b"\n")
            s.makefile("rb").readline()
            s.close()
    assert merges(o) == []


# --- ORC-191 (SECURITY.md): no branch but the integration branch, none moved ------------------------

def test_ORC_191_create_and_merge_write_nothing_but_the_integration_branch_and_the_merge(orchestrator):
    """ORC-191: a create, a second create, a merge, a refused merge: GitHub is asked to write the
    integration branch at main's head once, and the one merge; no ref moved, reset or deleted."""
    o = orchestrator
    o.github.pull(PR)
    o.github.pull(PR + 1, base="main")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    o.agent.tool("merge_pull_request", project="app", number=PR + 1)
    writes = [(m, p, b) for m, p, _, b, _ in o.github.writes()]
    assert writes, "nothing written"
    assert writes[0] == ("POST", "/repos/o/app/git/refs", {"ref": f"refs/heads/{o.integration}", "sha": o.main_head}), writes
    assert [(m, p) for m, p, _ in writes[1:]] == [("PUT", f"/repos/o/app/pulls/{PR}/merge")], writes
    assert o.github.branches["main"] == o.main_head


# --- ORC-192 (SECURITY.md): nothing of the token in an answer ------------------------------------------

def test_ORC_192_no_answer_holds_anything_of_the_host_token(orchestrator):
    """ORC-192: created, existed already, merged, merged already, refused, GitHub refusing: the
    hostTokens github-token is in none of the answers the orchestrator gets."""
    o = orchestrator
    o.github.pull(PR)
    o.github.pull(PR + 1, merged=True)
    o.github.pull(PR + 2, draft=True)
    o.github.pull(PR + 3)
    o.agent.tool("create_branch", project="app")
    o.agent.tool("create_branch", project="app")
    o.agent.tool("merge_pull_request", project="app", number=PR)
    o.agent.tool("merge_pull_request", project="app", number=PR + 1)
    o.agent.tool("merge_pull_request", project="app", number=PR + 2)
    o.github.fail[("PUT", r"/repos/o/app/pulls/\d+/merge")] = (401, "Bad credentials")
    o.agent.tool("merge_pull_request", project="app", number=PR + 3)
    assert len(o.answers) == 6
    assert o.github.requests, "GitHub was asked nothing"
    for answer in o.answers:
        assert o.host_token not in answer and o.host_token[4:20] not in answer, answer
