"""REQUIREMENTS.md › Plugins › github (GH-26..GH-32) and › The plugin interface › The provider interface
(PLG-64, PLG-65): the github plugin's providers of the forge operations `forge.create-branch` and
`forge.merge` (PLG-55), as a driver asks for them (`views.provided`, PLG-56, PLG-58), the whole way
from the driver interface through the polling service to a stand-in GitHub (conftest.py: what it
answers, and the fixture `forge`).

Project app (group work, its repo o/app, the github plugin enabled for the group, the group's
hostTokens entry minting HOST_TOKEN); the base asked about: lead/20261210-abc123."""
import os
import re
import socket
from pathlib import Path

import pytest

PR = 5
CREATE, MERGE = "forge.create-branch", "forge.merge"


def refs_created(f):
    return f.github.asked("POST", r"/repos/o/app/git/refs")


def merges(f):
    return f.github.asked("PUT", r"/repos/o/app/pulls/\d+/merge")


# --- GH-26: the github plugin provides both, as the App's bot, through the polling service ----------

def test_GH_26_GH_27_create_branch_is_provided_by_the_github_plugin_with_the_host_token(forge):
    """GH-26: the github plugin enabled for the group provides `forge.create-branch`: run, it acts on
    the project's repo with the hostTokens github-token (TOK-56) and nothing else."""
    f = forge
    answer, error = f.provided(CREATE, {"name": f.integration})
    assert error is None, error
    assert answer.get("created") is True, answer
    assert f.github.rest(), "GitHub was asked nothing"
    assert {r[2] for r in f.github.rest()} == {f.host_token}, "every call with the hostTokens github-token"


def test_GH_26_merge_is_provided_by_the_github_plugin_with_the_host_token(forge):
    """GH-26: the github plugin provides `forge.merge`: run, it acts on o/app with the hostTokens
    github-token."""
    f = forge
    f.github.pull(PR)
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is None, error
    assert len(merges(f)) == 1
    assert {r[2] for r in f.github.rest()} == {f.host_token}


def test_GH_26_PLG_58_the_github_calls_are_made_by_a_job_of_the_polling_service(forge):
    """GH-26, PLG-58: every call GitHub gets for a forge operation comes from a job of the polling
    service (its daemon among the caller's ancestors), none from the driver's own process."""
    f = forge
    f.github.pull(PR)
    f.provided(CREATE, {"name": f.integration})
    f.provided(MERGE, {"number": PR, "base": f.integration})
    asked = f.github.rest()
    assert asked, "GitHub was asked nothing"
    for method, path, _, _, line in asked:
        assert line, f"{method} {path}: the caller could not be told"
        assert line[0][0] != os.getpid(), f"{method} {path}: asked by the driver's own process"
        assert any("services/poll/host/daemon.py" in cmd for _, cmd in line), \
            f"{method} {path}: not asked by a job of the polling service: {line}"


def test_GH_26_the_github_plugin_not_enabled_for_the_group_provides_nothing(forge):
    """GH-26, PLG-59: the github plugin switched off for the group: nothing provides the operation,
    and GitHub is asked nothing."""
    f = forge
    f.group["plugins"]["github"] = {"enabled": False}
    f.write()
    answer, error = f.provided(CREATE, {"name": f.integration})
    assert error is not None or not (isinstance(answer, dict) and answer.get("created")), answer
    assert "provide" in f.said(error or answer).lower(), (answer, error)
    assert f.github.rest() == []


# --- GH-27, PLG-65: forge.create-branch ---------------------------------------------------------------

def test_GH_27_PLG_65_a_missing_branch_is_created_at_the_default_branchs_head(forge):
    """GH-27, PLG-65: o/app has no lead/20261210-abc123: it is created at main's head commit, the
    answer `created` true with a string `message`; no other branch written."""
    f = forge
    answer, error = f.provided(CREATE, {"name": f.integration})
    assert error is None, error
    assert answer.get("created") is True and isinstance(answer.get("message"), str), answer
    [(_, _, _, body, _)] = refs_created(f)
    assert body == {"ref": f"refs/heads/{f.integration}", "sha": f.main_head}, body
    assert f.github.branches == {"main": f.main_head, f.integration: f.main_head}
    assert [(m, p) for m, p, *_ in f.github.writes()] == [("POST", "/repos/o/app/git/refs")]


def test_GH_27_PLG_65_a_branch_that_is_there_already_is_answered_created_false_and_left_alone(forge):
    """GH-27, PLG-65: the branch is there already (at another commit): `created` false, nothing
    written, the branch where it was."""
    f = forge
    f.github.branches[f.integration] = "b" * 40
    answer, error = f.provided(CREATE, {"name": f.integration})
    assert error is None, error
    assert answer.get("created") is False and isinstance(answer.get("message"), str), answer
    assert f.github.writes() == []
    assert f.github.branches[f.integration] == "b" * 40


def test_GH_27_a_second_create_creates_nothing_more(forge):
    """GH-27: created once, then found: `created` true, then false; one branch written."""
    f = forge
    first, error = f.provided(CREATE, {"name": f.integration})
    assert error is None and first.get("created") is True, (first, error)
    second, error = f.provided(CREATE, {"name": f.integration})
    assert error is None and second.get("created") is False, (second, error)
    assert len(refs_created(f)) == 1


# --- GH-28: forge.merge, a pull request that may be merged ----------------------------------------------

@pytest.mark.parametrize("pull", [
    {},
    {"reviews": (("bob", "CHANGES_REQUESTED"), ("bob", "APPROVED"))},                   # its latest approves
    {"reviews": (("ann", "APPROVED"), ("bob", "COMMENTED"))},
    {"checks": (("ci", "completed", "success"), ("lint", "completed", "skipped"))},
    {"checks": (), "statuses": (("ci/legacy", "success"),)},                            # a commit status alone
    {"checks": (("ci", "completed", "success"),), "statuses": (("ci/legacy", "success"),)},
], ids=["approved-green", "changes-then-approved", "approved-and-commented", "skipped-check", "status-only",
        "checks-and-statuses"])
def test_GH_28_a_pull_request_that_may_be_merged_is_merged_with_a_merge_commit_at_the_head_it_checked(forge, pull):
    """GH-28: open, no draft, into `base`, CI passing on its head (GH-14), an approving review and no
    reviewer whose latest review requests changes: merged with a merge commit, only at the head it
    checked (`sha`), and `merge_commit` is that merge commit, `message` a string."""
    f = forge
    pr = f.github.pull(PR, **pull)
    head = pr["head"]["sha"]
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is None, error
    [(_, _, token, body, _)] = merges(f)
    assert body.get("merge_method") == "merge" and body.get("sha") == head, body
    assert token == f.host_token
    assert answer.get("merge_commit") == pr["merge_commit_sha"], answer
    assert isinstance(answer.get("message"), str), answer


# --- GH-29: merged already ----------------------------------------------------------------------------

def test_GH_29_a_pull_request_merged_already_is_answered_with_its_merge_commit_and_left_alone(forge):
    """GH-29: into `base`, merged already: its merge commit, and that it was merged already; nothing
    written."""
    f = forge
    pr = f.github.pull(PR, merged=True)
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is None, error
    assert answer.get("merge_commit") == pr["merge_commit_sha"], answer
    assert "already" in f.said(answer.get("message")).lower(), answer
    assert f.github.writes() == []


# --- GH-30, PLG-64: what it refuses to merge ------------------------------------------------------------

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
    ({"base": "main"}, ["base"]),
    ({"base": "main", "draft": True}, ["base", "draft"]),
], ids=["closed", "draft", "failing-check", "timed-out-check", "pending-check", "failing-status", "pending-status",
        "no-ci", "no-review", "commented-only", "changes-requested", "latest-requests-changes", "draft-unapproved-red",
        "other-base", "other-base-and-draft"])
def test_GH_30_PLG_64_a_pull_request_that_may_not_be_merged_fails_the_operation_naming_each_reason(forge, pull, names):
    """GH-30, PLG-64: a base other than `base`, closed (not merged), a draft, CI not passing on its
    head commit, no approving review, a reviewer whose latest review requests changes: the operation
    fails, naming each that holds; nothing merged."""
    f = forge
    f.github.pull(PR, **pull)
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is not None, f"the operation did not fail: {answer}"
    for name in names:
        assert (name in error) if name == "CI" else (name in error.lower()), f"{name!r} not named: {error}"
    assert merges(f) == []


@pytest.mark.parametrize("base", ["main", "release/2", "lead/20261210-def456"])
def test_PLG_64_GH_30_a_merged_pull_request_of_another_base_is_not_answered_as_merged(forge, base):
    """PLG-64, GH-29, GH-30: merged already, but into another base than `base`: the operation fails
    naming the base, answering no merge commit; nothing written."""
    f = forge
    f.github.pull(PR, base=base, merged=True)
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is not None, f"the operation did not fail: {answer}"
    assert "base" in error.lower(), error
    assert f.github.writes() == []


# --- GH-31: no repo on GitHub, no host token --------------------------------------------------------------

@pytest.mark.parametrize("op, arg", [(CREATE, {"name": "lead/20261210-abc123"}), (MERGE, {"number": PR, "base": "lead/20261210-abc123"})],
                         ids=["create", "merge"])
@pytest.mark.parametrize("change, says", [
    (lambda f: f.project.pop("repo"), "repo"),
    (lambda f: f.group["plugins"].pop("token-auth"), "token"),
], ids=["no-repo", "no-host-token"])
def test_GH_31_a_project_without_a_repo_on_github_or_a_host_token_fails_saying_which_asking_github_nothing(
        forge, op, arg, change, says):
    """GH-31: no repo, or no github-app token in the configuration without a role: the operation
    fails, saying which, and GitHub is asked nothing."""
    f = forge
    f.github.pull(PR)
    change(f)
    f.write()
    answer, error = f.provided(op, arg)
    assert error is not None, f"the operation did not fail: {answer}"
    assert says in error.lower(), error
    assert f.github.rest() == []


# --- GH-32: GitHub refusing or not answering ----------------------------------------------------------------

def test_GH_32_a_merge_github_refuses_fails_with_githubs_answer_in_one_line(forge):
    """GH-32: the merge refused (a conflict): the operation fails with GitHub's message, one line."""
    f = forge
    pr = f.github.pull(PR)
    f.github.fail[("PUT", r"/repos/o/app/pulls/\d+/merge")] = (405, "Merge conflict between base and head")
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is not None, answer
    assert "Merge conflict between base and head" in error and "\n" not in error.strip(), error
    assert not pr["merged"]


def test_GH_28_GH_32_a_push_since_the_check_is_not_merged(forge):
    """GH-28, GH-32: its head moves after it was checked: GitHub refuses the merge at the head checked
    (409), and the operation fails with that; nothing merged."""
    f = forge
    pr = f.github.pull(PR)
    checked = pr["head"]["sha"]
    route = f.github.route

    def pushed_meanwhile(method, path, body):  # a push lands once its reviews were read
        answer = route(method, path, body)
        if method == "GET" and re.fullmatch(r"/repos/o/app/pulls/\d+/reviews", path):
            pr["head"]["sha"] = "f" * 40
        return answer
    f.github.route = pushed_meanwhile
    answer, error = f.provided(MERGE, {"number": PR, "base": f.integration})
    assert error is not None, answer
    assert "Head branch was modified" in error, error
    assert all(r[3].get("sha") == checked for r in merges(f)), merges(f)
    assert not pr["merged"]


def test_GH_32_a_branch_github_refuses_to_create_fails_with_githubs_answer(forge):
    """GH-32: the create refused (403): GitHub's message in one line; no branch."""
    f = forge
    f.github.fail[("POST", r"/repos/o/app/git/refs")] = (403, "Resource not accessible by integration")
    answer, error = f.provided(CREATE, {"name": f.integration})
    assert error is not None, answer
    assert "Resource not accessible by integration" in error and "\n" not in error.strip(), error
    assert f.integration not in f.github.branches


@pytest.mark.parametrize("op, arg", [(CREATE, {"name": "lead/20261210-abc123"}), (MERGE, {"number": PR, "base": "lead/20261210-abc123"})],
                         ids=["create", "merge"])
def test_GH_32_github_not_answering_fails_saying_so_in_one_line(forge, monkeypatch, request, op, arg):
    """GH-32: nothing listens at GitHub's address: the operation fails, in one line."""
    f = forge
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    monkeypatch.setenv("GITHUB_API_URL", f"http://127.0.0.1:{port}")
    daemon = request.getfixturevalue("credentials_service")
    if daemon is not None and daemon.poll is not None:  # HOME's polling service started again with it
        from acceptance.services import POLL, Daemon
        daemon.poll.stop()
        daemon.poll = Daemon(Path(os.environ["HOME"]), dict(os.environ), name=POLL[1], root=daemon.root,
                             folder=POLL[0]).start()
    answer, error = f.provided(op, arg)
    assert error is not None, answer
    assert error.strip() and "\n" not in error.strip(), error
