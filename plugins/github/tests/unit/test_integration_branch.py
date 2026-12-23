"""plugins/github: the forge operations it provides (forge.create-branch, forge.merge: GH-26..GH-32,
PLG-64, PLG-65) and github.py's REST calls under them, run in-process against a stand-in GitHub REST
API (requests faked)."""
import json
import re

import pytest
import requests
from support.harness import load

API = "https://api.github.com"
REPO = "https://github.com/o/r"
MAIN, HEAD = "a" * 40, "c" * 40


class FakeGitHub:
    """requests.request, faked as GitHub's REST API on o/r: .branches {name: sha}, .pull, .reviews,
    .checks, .statuses, .fail {(method, path regex): (status, message) or an exception}; .calls
    (method, path, body, token)."""

    def __init__(self, monkeypatch):
        self.branches = {"main": MAIN}
        self.pull = {"number": 5, "state": "open", "draft": False, "merged": False, "merge_commit_sha": None,
                     "base": {"ref": "lead/20261210-abc123"}, "head": {"ref": "fix/5", "sha": HEAD}}
        self.reviews = [{"user": {"login": "ann"}, "state": "APPROVED"}]
        self.checks = [{"name": "ci", "status": "completed", "conclusion": "success"}]
        self.statuses = []
        self.fail, self.calls = {}, []
        monkeypatch.setattr(requests, "request", self)

    def __call__(self, method, url, headers, json=None, **kw):
        path = url[len(API):].split("?")[0]
        self.calls.append((method, path, json, headers["Authorization"]))
        status, body = self.route(method, path, json)
        if isinstance(status, Exception):
            raise status
        resp = requests.Response()
        resp.status_code = status
        resp._content = __import__("json").dumps(body).encode()
        return resp

    def route(self, method, path, body):
        for (m, pattern), answer in self.fail.items():
            if m == method and re.fullmatch(pattern, path):
                return answer if isinstance(answer[0], int) else (answer[0], None)
        if (method, path) == ("GET", "/repos/o/r"):
            return 200, {"default_branch": "main"}
        if method == "GET" and path.startswith("/repos/o/r/git/ref/heads/"):
            name = path.removeprefix("/repos/o/r/git/ref/heads/")
            return (200, {"object": {"sha": self.branches[name]}}) if name in self.branches else (404, {"message": "Not Found"})
        if (method, path) == ("POST", "/repos/o/r/git/refs"):
            self.branches[body["ref"].removeprefix("refs/heads/")] = body["sha"]
            return 201, {}
        if (method, path) == ("GET", "/repos/o/r/pulls/5"):
            return 200, self.pull
        if (method, path) == ("GET", "/repos/o/r/pulls/5/reviews"):
            return 200, self.reviews
        if (method, path) == ("GET", f"/repos/o/r/commits/{HEAD}/check-runs"):
            return 200, {"total_count": len(self.checks), "check_runs": self.checks}
        if (method, path) == ("GET", f"/repos/o/r/commits/{HEAD}/status"):
            return 200, {"statuses": self.statuses}
        if (method, path) == ("PUT", "/repos/o/r/pulls/5/merge"):
            return 200, {"sha": "d" * 40, "merged": True}
        return 404, {"message": "Not Found"}


class View:
    """The view's context, as a plugin's action is handed it: the project's repo, its token (None:
    none, a note says why)."""

    def __init__(self, repo=REPO, token="tok"):
        self.repo, self._token, self.env, self.notes = repo, token, {}, []

    def token(self, kind, which="repo", note=True):
        if self._token is None and note:
            self.notes.append("no plugin enabled for the project without a role provides github-app tokens")
        return self._token

    def note(self, text):
        self.notes.append(text)


@pytest.fixture
def gh(monkeypatch):
    return FakeGitHub(monkeypatch)


@pytest.fixture
def plugin():
    return load("plugins/github/plugin.py")


@pytest.fixture
def github():
    return load("plugins/github/github.py")


def merge_arg(number=5, base="lead/20261210-abc123"):
    return json.dumps({"number": number, "base": base})


def create_arg(name):
    return json.dumps({"name": name})


# --- github.py ---------------------------------------------------------------------------------------

def test_the_rest_calls_ask_github_for_the_branch_the_pull_request_and_its_ci_and_merge_at_the_head(gh, github):
    assert github.default_branch(API, "tok", "o", "r") == "main"
    assert github.head(API, "tok", "o", "r", "main") == MAIN
    assert github.head(API, "tok", "o", "r", "nope") is None  # 404: no such branch
    github.create_branch(API, "tok", "o", "r", "lead/x", MAIN)
    assert gh.calls[-1] == ("POST", "/repos/o/r/git/refs", {"ref": "refs/heads/lead/x", "sha": MAIN}, "Bearer tok")
    assert github.pull(API, "tok", "o", "r", 5)["head"]["sha"] == HEAD
    assert github.reviews(API, "tok", "o", "r", 5) == gh.reviews
    assert github.merge(API, "tok", "o", "r", 5, HEAD) == "d" * 40
    assert gh.calls[-1] == ("PUT", "/repos/o/r/pulls/5/merge", {"merge_method": "merge", "sha": HEAD}, "Bearer tok")


def test_a_branch_lookup_that_fails_otherwise_raises_in_one_line(gh, github):
    gh.fail[("GET", r"/repos/o/r/git/ref/heads/.*")] = (500, "Server\nError")
    with pytest.raises(github.GitHubError, match="HTTP 500 Server Error") as e:
        github.head(API, "tok", "o", "r", "main")
    assert e.value.status == 500
    gh.fail[("GET", r"/repos/o/r/git/ref/heads/.*")] = (requests.ConnectionError("refused\nhere"),)
    with pytest.raises(github.GitHubError, match="refused here") as e:
        github.head(API, "tok", "o", "r", "main")
    assert e.value.status is None


@pytest.mark.parametrize("checks, statuses, ci", [
    ([("completed", "success")], [], "passing"),
    ([("completed", "success"), ("completed", "skipped")], [("success",)], "passing"),
    ([], [("success",)], "passing"),
    ([], [], None),
    ([("completed", "failure")], [], "failing"),
    ([("completed", "timed_out"), ("in_progress", None)], [], "failing"),
    ([("in_progress", None)], [], "running"),
    ([("completed", "success")], [("pending",)], "running"),
    ([("completed", "success")], [("error",)], "failing"),
])
def test_a_commits_ci_is_failing_running_passing_or_none_as_gh_14_says(gh, github, checks, statuses, ci):
    gh.checks = [{"status": s, "conclusion": c} for s, c in checks]
    gh.statuses = [{"state": s} for s, in statuses]
    assert github.commit_ci(API, "tok", "o", "r", HEAD) == ci


def test_a_list_is_read_page_by_page(monkeypatch, github):
    pages = [[{"n": i} for i in range(100)], [{"n": 100}]]
    asked = []
    monkeypatch.setattr(github, "call", lambda method, url, token, body=None: asked.append(url) or pages[len(asked) - 1])
    assert len(github.reviews(API, "tok", "o", "r", 5)) == 101
    assert [u.rsplit("&", 1)[1] for u in asked] == ["page=1", "page=2"]


# --- forge.create-branch ----------------------------------------------------------------------------

def test_create_branch_creates_the_branch_at_the_default_branchs_head(gh, plugin):
    """GH-27, PLG-65: {created, message} alone; its argument as data or as JSON."""
    said = plugin.create_branch(View(), create_arg("lead/20261210-abc123"))
    assert set(said) == {"created", "message"} and said["created"] is True and MAIN in said["message"]
    assert gh.branches["lead/20261210-abc123"] == MAIN
    assert plugin.create_branch(View(), {"name": "lead/y"})["created"] is True


def test_create_branch_leaves_a_branch_that_is_there_already(gh, plugin):
    """GH-27: said, nothing written."""
    gh.branches["lead/x"] = "b" * 40
    said = plugin.create_branch(View(), create_arg("lead/x"))
    assert said["created"] is False and "already" in said["message"]
    assert [c for c in gh.calls if c[0] != "GET"] == [] and gh.branches["lead/x"] == "b" * 40


@pytest.mark.parametrize("view, arg, says", [
    (View(), create_arg("a..b"), "not a branch's name"),
    (View(), create_arg("-x"), "not a branch's name"),
    (View(), "lead/x", "not an operation's argument"),
    (View(repo=""), create_arg("lead/x"), "no repo"),
    (View(token=None), create_arg("lead/x"), "no github-app token"),
])
def test_create_branch_refuses_what_it_cannot_act_on_asking_github_nothing(gh, plugin, view, arg, says):
    """GH-31."""
    with pytest.raises(ValueError, match=says):
        plugin.create_branch(view, arg)
    assert gh.calls == []


def test_create_branch_says_what_github_refused_in_one_line(gh, plugin):
    """GH-32."""
    gh.fail[("POST", r"/repos/o/r/git/refs")] = (403, "Resource not accessible by integration")
    with pytest.raises(ValueError, match="GitHub: .*HTTP 403 Resource not accessible by integration"):
        plugin.create_branch(View(), create_arg("lead/x"))


# --- forge.merge ---------------------------------------------------------------------------------------

def test_merge_pr_merges_with_a_merge_commit_at_the_head_it_checked(gh, plugin):
    """GH-28: {merge_commit, message} alone."""
    said = plugin.merge_pr(View(), merge_arg())
    assert set(said) == {"merge_commit", "message"} and said["merge_commit"] == "d" * 40
    assert gh.calls[-1][:3] == ("PUT", "/repos/o/r/pulls/5/merge", {"merge_method": "merge", "sha": HEAD})


def test_merge_pr_answers_one_merged_already_with_its_merge_commit(gh, plugin):
    """GH-29."""
    gh.pull.update(state="closed", merged=True, merge_commit_sha="e" * 40)
    said = plugin.merge_pr(View(), merge_arg())
    assert said["merge_commit"] == "e" * 40 and "already" in said["message"]
    assert [c for c in gh.calls if c[0] != "GET"] == []


def test_merge_pr_refuses_a_pull_request_into_another_base(gh, plugin):
    """PLG-64, GH-30: whatever else it is, merged or not."""
    for merged in (False, True):
        gh.pull.update(base={"ref": "main"}, merged=merged)
        with pytest.raises(ValueError, match="base is main, not lead/20261210-abc123"):
            plugin.merge_pr(View(), merge_arg())
    assert [c for c in gh.calls if c[0] != "GET"] == []


@pytest.mark.parametrize("pull, reviews, checks, says", [
    ({"state": "closed"}, None, None, ["closed"]),
    ({"draft": True}, None, None, ["draft"]),
    ({}, None, [{"status": "completed", "conclusion": "failure"}], ["CI on its head commit"]),
    ({}, None, [], ["CI on its head commit", "not there"]),
    ({}, [], None, ["no approving review"]),
    ({}, [{"user": {"login": "ann"}, "state": "COMMENTED"}], None, ["no approving review"]),
    ({}, [{"user": {"login": "ann"}, "state": "APPROVED"}, {"user": {"login": "bob"}, "state": "CHANGES_REQUESTED"}], None,
     ["changes are requested by bob"]),
    ({}, [{"user": {"login": "ann"}, "state": "APPROVED"}, {"user": {"login": "ann"}, "state": "DISMISSED"}], None,
     ["no approving review"]),
    ({"draft": True}, [], [], ["draft", "CI", "no approving review"]),
    ({"draft": True, "base": {"ref": "main"}}, None, None, ["base is main", "draft"]),
])
def test_merge_pr_refuses_naming_each_reason(gh, plugin, pull, reviews, checks, says):
    """GH-30: nothing merged."""
    gh.pull.update(pull)
    gh.reviews = gh.reviews if reviews is None else reviews
    gh.checks = gh.checks if checks is None else checks
    with pytest.raises(ValueError) as e:
        plugin.merge_pr(View(), merge_arg())
    for word in says:
        assert word in str(e.value), str(e.value)
    assert not any(c[0] == "PUT" for c in gh.calls)


def test_merge_pr_takes_a_latest_approval_after_changes_requested(gh, plugin):
    """GH-28: a reviewer's latest review counts; a comment after an approval leaves it."""
    gh.reviews = [{"user": {"login": "bob"}, "state": "CHANGES_REQUESTED"}, {"user": {"login": "bob"}, "state": "APPROVED"},
                  {"user": {"login": "bob"}, "state": "COMMENTED"}]
    assert plugin.merge_pr(View(), merge_arg())["merge_commit"] == "d" * 40


@pytest.mark.parametrize("arg", ["{}", json.dumps({"number": "5", "base": "x"}), json.dumps({"number": True, "base": "x"}),
                                 json.dumps({"number": 0, "base": "x"}), json.dumps({"number": 5, "base": "a..b"})])
def test_merge_pr_refuses_an_argument_that_is_no_number_and_base(gh, plugin, arg):
    with pytest.raises(ValueError, match="not a pull request's number and base"):
        plugin.merge_pr(View(), arg)
    assert gh.calls == []


@pytest.mark.parametrize("arg", ["5", "[1]", "not json"])
def test_merge_pr_refuses_an_argument_that_is_no_object(gh, plugin, arg):
    with pytest.raises(ValueError, match="not an operation's argument"):
        plugin.merge_pr(View(), arg)
    assert gh.calls == []


def test_merge_pr_says_what_github_refused(gh, plugin):
    """GH-32: a conflict, a push since the check."""
    gh.fail[("PUT", r"/repos/o/r/pulls/5/merge")] = (409, "Head branch was modified")
    with pytest.raises(ValueError, match="HTTP 409 Head branch was modified"):
        plugin.merge_pr(View(), merge_arg())


def test_the_plugin_provides_both_forge_operations(plugin):
    """GH-26: forge.create-branch and forge.merge, through api.provide; close-pr its own action."""
    registered = {}

    class Api:
        def __getattr__(self, name):
            return lambda *a, **k: registered.setdefault(name, []).append(a[0])
    plugin.register(Api())
    assert registered["action"] == ["close-pr"]
    assert registered["provide"] == ["forge.create-branch", "forge.merge"]
