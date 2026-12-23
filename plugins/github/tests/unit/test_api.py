"""plugins/github/github.py, the GitHub API calls its sources and its action make, run in-process with
requests faked."""
import json

import pytest
import requests
from support.harness import load

API = "https://api.github.com"


class FakeRequests:
    """requests.request, faked: records (method, url, json, token), and in .etags each If-None-Match; answers
    each with the next of .replies, a (status, body: JSON, or bytes as they are[, headers]) or an exception
    to raise."""
    def __init__(self, monkeypatch):
        self.calls, self.replies, self.etags = [], [], []
        monkeypatch.setattr(requests, "request", self)

    def __call__(self, method, url, headers, **kw):
        self.calls.append((method, url, kw.get("json"), headers["Authorization"]))
        self.etags.append(headers.get("If-None-Match"))
        reply = self.replies.pop(0) if self.replies else (200, {})
        if isinstance(reply, Exception):
            raise reply
        status, body, *more = reply
        resp = requests.Response()
        resp.status_code = status
        resp.headers.update(more[0] if more else {})
        resp._content = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        return resp


@pytest.fixture
def api(monkeypatch):
    return FakeRequests(monkeypatch)


@pytest.fixture
def github():
    return load("plugins/github/github.py")


@pytest.mark.parametrize("url, host, api_url, graphql", [
    ("https://github.com/o/r", "github.com", "https://api.github.com", "https://api.github.com/graphql"),
    ("git@github.com:o/r.git", "github.com", "https://api.github.com", "https://api.github.com/graphql"),
    ("ssh://git@GHE.example.com:22/o/r/", "ghe.example.com", "https://ghe.example.com/api/v3", "https://ghe.example.com/api/graphql"),
    ("https://ghe.example.com/o/r.git", "ghe.example.com", "https://ghe.example.com/api/v3", "https://ghe.example.com/api/graphql"),
    ("/local/checkout", "github.com", "https://api.github.com", "https://api.github.com/graphql"),
])
def test_the_api_is_github_coms_or_its_enterprise_servers_by_the_repos_host(github, url, host, api_url, graphql):
    assert github.host_of(url) == host
    assert (github.api_url(host), github.graphql_url(github.api_url(host))) == (api_url, graphql)
    assert github.api_url(host, "http://127.0.0.1:9") == "http://127.0.0.1:9"  # GITHUB_API_URL, as in GitHub Actions


@pytest.mark.parametrize("url, slug", [
    ("https://github.com/o/r", ("o", "r")), ("https://github.com/o/r.git", ("o", "r")), ("git@github.com:o/r.git", ("o", "r")),
    ("ssh://git@ghe.example.com/o/r/", ("o", "r")), ("https://github.com", None), ("", None)])
def test_the_repo_of_a_url(github, url, slug):
    assert github.slug(url) == slug


def test_pulls_gives_each_open_pull_request_its_last_commits_checks(api, github):
    checks = [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}]
    commit = lambda rollup: {"nodes": [{"commit": {"statusCheckRollup": rollup}}]}  # noqa: E731
    api.replies = [(200, {"data": {"repository": {
        "open": {"nodes": [{"number": 1, "commits": commit({"contexts": {"nodes": checks}})},
                           {"number": 2, "commits": commit(None)},  # no checks at all
                           {"number": 3, "commits": {"nodes": []}}]},  # no commits
        "merged": {"nodes": [{"number": 9}]}}}})]
    assert github.pulls(API, "ghs-tok", "o", "r") == {
        "open": [{"number": 1, "statusCheckRollup": checks, "reviews": []}, {"number": 2, "statusCheckRollup": [], "reviews": []},
                 {"number": 3, "statusCheckRollup": [], "reviews": []}],
        "merged": [{"number": 9}]}
    [(method, at, body, token)] = api.calls  # one query, as the token given
    assert (method, at, body["variables"], token) == ("POST", f"{API}/graphql", {"owner": "o", "name": "r"}, "Bearer ghs-tok")


def test_pulls_gives_each_open_pull_request_its_reviews(api, github):
    """GH-35: each review's id, its reviewer's login and its state."""
    reviews = {"nodes": [{"databaseId": 5, "author": {"login": "rita"}, "state": "APPROVED"},
                         {"databaseId": 6, "author": None, "state": "COMMENTED"}]}
    api.replies = [(200, {"data": {"repository": {"open": {"nodes": [{"number": 1, "reviews": reviews}]}, "merged": {}}}})]
    assert github.pulls(API, "t", "o", "r")["open"][0]["reviews"] == [
        {"id": 5, "login": "rita", "state": "APPROVED"}, {"id": 6, "login": "", "state": "COMMENTED"}]
    assert "reviews(" in api.calls[0][2]["query"]


def test_pulls_asks_which_event_started_each_checks_run(api, github):
    """GH-35."""
    api.replies = [(200, {"data": {"repository": {"open": {}, "merged": {}}}})]
    github.pulls(API, "t", "o", "r")
    assert "checkSuite { workflowRun { event } }" in api.calls[0][2]["query"]


def test_runs_are_the_repos_latest_workflow_runs_in_one_request(api, github):
    """GH-41, GH-44: with the ETag of the answer before, None where GitHub says they did not change."""
    api.replies = [(200, {"total_count": 1, "workflow_runs": [{"id": 1}]}, {"ETag": 'W/"a"'}), (304, None)]
    assert github.runs(API, "t", "o", "r") == ([{"id": 1}], 'W/"a"')
    [(method, at, _, _)] = api.calls
    assert (method, at) == ("GET", f"{API}/repos/o/r/actions/runs?per_page=100")
    assert github.runs(API, "t", "o", "r", 'W/"a"') == (None, 'W/"a"')
    assert api.etags == [None, 'W/"a"']


def test_changed_asks_for_both_lists_and_says_whether_either_did(api, github):
    """GH-42: the pull requests updated last, in any state, and the latest runs, each by its ETag."""
    api.replies = [(200, [], {"ETag": "p1"}), (200, {}, {"ETag": "r1"}), (304, None), (304, None),
                   (304, None), (200, {}, {"ETag": "r2"}), (200, []), (304, None)]
    assert github.changed(API, "t", "o", "r") == (True, ("p1", "r1"))
    assert github.changed(API, "t", "o", "r", ("p1", "r1")) == (False, ("p1", "r1"))
    assert github.changed(API, "t", "o", "r", ("p1", "r1")) == (True, ("p1", "r2"))
    assert github.changed(API, "t", "o", "r", ("p1", "r2")) == (True, (None, "r2"))  # no ETag: asked unconditionally next
    assert api.etags == [None, None, "p1", "r1", "p1", "r1", "p1", "r2"]
    assert [c[1] for c in api.calls[:2]] == [
        f"{API}/repos/o/r/pulls?state=all&sort=updated&direction=desc&per_page=50", f"{API}/repos/o/r/actions/runs?per_page=100"]


NOW, RESET = 1_000_000, 1_001_800
SPENT = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(RESET)}
SOME = {"x-ratelimit-remaining": "9", "x-ratelimit-reset": str(RESET)}


@pytest.mark.parametrize("reply, until", [
    ((429, {"message": "Slow down"}, {"retry-after": "120", **SPENT}), NOW + 120),
    ((429, {"message": "Slow down"}, {"x-ratelimit-reset": str(RESET)}), RESET),
    ((429, {"message": "Slow down"}, SOME), NOW + 60),
    ((429, b"<html>Slow down</html>"), NOW + 60),
    ((403, {"message": "No"}, SPENT), RESET),
    ((403, {"message": "No"}, {"retry-after": "90"}), NOW + 90),
    ((403, {"message": "You have exceeded a secondary rate limit."}, SOME), NOW + 60),
    ((403, b"<p>API Rate Limit exceeded</p>"), NOW + 60),
    ((200, {"errors": [{"type": "RATE_LIMITED", "message": "No"}]}, SPENT), RESET),
    ((400, {"errors": [{"type": "RATE_LIMIT", "message": "No"}]}), NOW + 60),
    ((200, {"errors": [{"message": "API rate limit exceeded"}]}, SOME), NOW + 60),
    ((200, {"errors": [{"message": "No"}]}, SPENT), RESET),
    # Not a rate limit's:
    ((403, {"message": "Resource not accessible by integration"}, SOME), None),
    ((502, {"message": "Server Error"}, SPENT), None),
    ((200, {"errors": [{"type": "NOT_FOUND", "message": "No"}]}, SOME), None),
    ((200, {"errors": ["odd"]}), None),
    ((200, {"data": {"repository": None}}, SPENT), None),
    (requests.ConnectionError("refused"), None),
])
def test_a_rate_limits_error_says_until_when(api, github, monkeypatch, reply, until):
    """GH-45: each form of it, `retry-after` first, then the reset unless some remain, else 60 s."""
    monkeypatch.setattr(github.time, "time", lambda: NOW)
    api.replies = [reply]
    with pytest.raises(github.GitHubError) as exc:
        github.issues(API, "t", "o", "r")
    assert exc.value.until == until
    assert (exc.value.status is None) == isinstance(reply, Exception)  # None: GitHub did not answer


def test_issues_are_the_open_ones(api, github):
    api.replies = [(200, {"data": {"repository": {"issues": {"nodes": [{"number": 7, "title": "i", "url": "u7"}]}}}})]
    assert github.issues(API, "t", "o", "r") == [{"number": 7, "title": "i", "url": "u7"}]
    assert "issues(states: OPEN" in api.calls[0][2]["query"]


def test_branches_pages_through_every_branch(api, github):
    """GH-13, WEB-30: any branch, not the first hundred alone; each page after the cursor of the one before."""
    node = lambda n: {"name": n, "target": {"committedDate": "2026-12-01T10:00:00Z"}}  # noqa: E731
    api.replies = [
        (200, {"data": {"repository": {"branches": {"nodes": [node("a")], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}}}}),
        (200, {"data": {"repository": {"branches": {"nodes": [node("b"), {"name": "tag-like", "target": {}}],
                                                    "pageInfo": {"hasNextPage": True, "endCursor": "c2"}}}}}),
        (200, {"data": {"repository": {"branches": {"nodes": [node("c")], "pageInfo": {"hasNextPage": False, "endCursor": "c3"}}}}})]
    assert github.branches(API, "t", "o", "r") == {"more": False, "default": None, "branches": [
        {"name": "a", "date": "2026-12-01T10:00:00Z"}, {"name": "b", "date": "2026-12-01T10:00:00Z"},
        {"name": "tag-like", "date": None}, {"name": "c", "date": "2026-12-01T10:00:00Z"}]}
    assert [c[2]["variables"].get("after") for c in api.calls] == [None, "c1", "c2"]
    # GH-13: newest first, as GitHub sorts them for the query (by their last commit's date, descending).
    assert all("orderBy: {field: TAG_COMMIT_DATE, direction: DESC}" in c[2]["query"] for c in api.calls)


def test_branches_says_when_it_stopped_short(api, github, monkeypatch):
    """GH-13: bounded (5,000: MAX_PAGES of a hundred), and it says so where the repo has more."""
    assert github.MAX_PAGES * 100 == 5000 and "first: 100" in github.BRANCHES  # up to 5,000, a hundred a page
    monkeypatch.setattr(github, "MAX_PAGES", 2)
    page = lambda n, more: (200, {"data": {"repository": {"branches": {  # noqa: E731
        "nodes": [{"name": n, "target": {}}], "pageInfo": {"hasNextPage": more, "endCursor": n}}}}})
    api.replies = [page("a", True), page("b", True), page("c", False)]
    assert github.branches(API, "t", "o", "r") == {"more": True, "default": None,
                                                   "branches": [{"name": "a", "date": None}, {"name": "b", "date": None}]}
    assert len(api.calls) == 2


def test_close_comments_then_closes_the_pull_request(api, github):
    github.close(API, "t", "o", "r", 3, "Bye")
    assert [c[:3] for c in api.calls] == [
        ("POST", f"{API}/repos/o/r/issues/3/comments", {"body": "Bye"}),
        ("PATCH", f"{API}/repos/o/r/pulls/3", {"state": "closed"})]


def test_a_failed_comment_closes_nothing(api, github):
    api.replies = [(404, {"message": "Not Found"})]
    with pytest.raises(github.GitHubError, match=rf"^POST {API}/repos/o/r/issues/3/comments: HTTP 404 Not Found$"):
        github.close(API, "t", "o", "r", 3, "Bye")
    assert len(api.calls) == 1


@pytest.mark.parametrize("reply, said", [
    ((401, {"message": "Bad credentials"}), "HTTP 401 Bad credentials"),
    ((200, {"errors": [{"message": "Could not resolve to a Repository"}]}), "HTTP 200 [{'message': 'Could not resolve"),
    ((200, {"data": {"repository": None}}), "no repository o/r"),
    ((502, None), "HTTP 502 None"),
    ((502, b"<html>\n<p>Bad Gateway</p>\n</html>\n"), "HTTP 502 <html> <p>Bad Gateway</p> </html>"),  # a proxy's page
    (requests.ConnectionError("refused"), "graphql: refused"),
])
def test_a_failure_is_one_line(api, github, reply, said):
    api.replies = [reply]
    with pytest.raises(github.GitHubError) as exc:
        github.issues(API, "t", "o", "r")
    assert said in str(exc.value) and "\n" not in str(exc.value)


def test_branches_names_the_repos_default_branch_as_github_answers_it(api, github):
    """GH-33: the branches query asks GitHub for the repo's default branch and hands it back."""
    page = {"defaultBranchRef": {"name": "trunk"},
            "branches": {"nodes": [{"name": "feat/a", "target": {"committedDate": "2026-12-02T00:00:00Z"}}],
                         "pageInfo": {"hasNextPage": False}}}
    api.replies = [(200, {"data": {"repository": page}})]
    found = github.branches(API, "t", "o", "r")
    assert found == {"branches": [{"name": "feat/a", "date": "2026-12-02T00:00:00Z"}], "more": False, "default": "trunk"}
    assert "defaultBranchRef" in api.calls[0][2]["query"]
    api.replies = [(200, {"data": {"repository": {**page, "defaultBranchRef": None}}})]
    assert github.branches(API, "t", "o", "r")["default"] is None
