"""plugins/token-auth/github-app/github.py, the API calls its web stage makes, run in-process with requests faked."""
import json

import pytest
import requests
from support.harness import load


class FakeRequests:
    """requests.request, faked: records (method, url, json, token); answers each with the next of .replies,
    a (status, body: JSON, or bytes as they are) or an exception to raise."""
    def __init__(self, monkeypatch):
        self.calls, self.replies = [], []
        monkeypatch.setattr(requests, "request", self)

    def __call__(self, method, url, headers, **kw):
        self.calls.append((method, url, kw.get("json"), headers["Authorization"]))
        reply = self.replies.pop(0) if self.replies else (200, {})
        if isinstance(reply, Exception):
            raise reply
        status, body = reply
        resp = requests.Response()
        resp.status_code = status
        resp._content = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        return resp


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ghs-tok")
    monkeypatch.setenv("REPO_URL", "https://github.com/o/r.git")
    for name in ("GH_HOST", "GITHUB_API_URL"):
        monkeypatch.delenv(name, raising=False)
    return FakeRequests(monkeypatch)


def github(*argv):
    """github.py's main(argv), loaded afresh so it reads its environment as a new process would."""
    return load("plugins/token-auth/github-app/github.py").main(list(argv))


@pytest.mark.parametrize("env, api_url, graphql", [
    ({}, "https://api.github.com", "https://api.github.com/graphql"),
    ({"GH_HOST": "ghe.example.com"}, "https://ghe.example.com/api/v3", "https://ghe.example.com/api/graphql"),
    ({"GITHUB_API_URL": "http://127.0.0.1:9"}, "http://127.0.0.1:9", "http://127.0.0.1:9/graphql"),
])
def test_the_api_is_github_coms_or_its_enterprise_servers(monkeypatch, env, api_url, graphql):
    for k in ("GH_HOST", "GITHUB_API_URL"):  # GitHub Actions sets GITHUB_API_URL itself
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = load("plugins/token-auth/github-app/github.py")
    assert (mod.API, mod.GRAPHQL) == (api_url, graphql)


@pytest.mark.parametrize("url", ["https://github.com/o/r", "https://github.com/o/r.git", "git@github.com:o/r.git",
                                 "ssh://git@ghe.example.com/o/r/"])
def test_list_asks_one_query_for_the_repo_of_its_url(api, capsys, monkeypatch, url):
    monkeypatch.setenv("REPO_URL", url)
    api.replies = [(200, {"data": {"repository": {"open": {"nodes": []}, "merged": {"nodes": []}, "issues": {"nodes": []}}}})]
    github("list")
    [(method, at, body, token)] = api.calls
    assert (method, at, body["variables"], token) == ("POST", "https://api.github.com/graphql",
                                                     {"owner": "o", "name": "r"}, "Bearer ghs-tok")
    assert json.loads(capsys.readouterr().out) == {"open": [], "merged": [], "issues": [], "branches": []}


def test_list_gives_each_open_pull_request_its_last_commits_checks(api, capsys):
    checks = [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}]
    commit = lambda rollup: {"nodes": [{"commit": {"statusCheckRollup": rollup}}]}  # noqa: E731
    api.replies = [(200, {"data": {"repository": {
        "open": {"nodes": [{"number": 1, "commits": commit({"contexts": {"nodes": checks}})},
                           {"number": 2, "commits": commit(None)},  # no checks at all
                           {"number": 3, "commits": {"nodes": []}}]},  # no commits
        "merged": {"nodes": [{"number": 9}]}, "issues": {"nodes": [{"number": 7}]},
        "branches": {"nodes": [{"name": "main", "target": {"committedDate": "2026-12-01T10:00:00Z"}}, {"name": "tag-like", "target": {}}]}}}})]
    github("list")
    assert json.loads(capsys.readouterr().out) == {
        "open": [{"number": 1, "statusCheckRollup": checks}, {"number": 2, "statusCheckRollup": []},
                 {"number": 3, "statusCheckRollup": []}],
        "merged": [{"number": 9}], "issues": [{"number": 7}],
        "branches": [{"name": "main", "date": "2026-12-01T10:00:00Z"}, {"name": "tag-like", "date": None}]}


def test_list_pages_through_every_branch(api, capsys):
    """WEB-30, TOK-39: any branch, not the first hundred alone; each page after the cursor of the one before."""
    node = lambda n: {"name": n, "target": {"committedDate": "2026-12-01T10:00:00Z"}}  # noqa: E731
    api.replies = [
        (200, {"data": {"repository": {"open": {"nodes": []}, "merged": {"nodes": []}, "issues": {"nodes": []},
               "branches": {"nodes": [node("a")], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}}}}),
        (200, {"data": {"repository": {"branches": {"nodes": [node("b")], "pageInfo": {"hasNextPage": True, "endCursor": "c2"}}}}}),
        (200, {"data": {"repository": {"branches": {"nodes": [node("c")], "pageInfo": {"hasNextPage": False, "endCursor": "c3"}}}}})]
    github("list")
    assert [b["name"] for b in json.loads(capsys.readouterr().out)["branches"]] == ["a", "b", "c"]
    assert [c[2]["variables"].get("after") for c in api.calls] == [None, "c1", "c2"]


def test_close_comments_then_closes_the_pull_request(api):
    github("close", "3", "Bye")
    assert [c[:3] for c in api.calls] == [
        ("POST", "https://api.github.com/repos/o/r/issues/3/comments", {"body": "Bye"}),
        ("PATCH", "https://api.github.com/repos/o/r/pulls/3", {"state": "closed"})]


def test_a_failed_comment_closes_nothing(api):
    api.replies = [(404, {"message": "Not Found"})]
    with pytest.raises(SystemExit, match=r"^POST https://api.github.com/repos/o/r/issues/3/comments: HTTP 404 Not Found$"):
        github("close", "3", "Bye")
    assert len(api.calls) == 1


@pytest.mark.parametrize("reply, said", [
    ((401, {"message": "Bad credentials"}), "HTTP 401 Bad credentials"),
    ((200, {"errors": [{"message": "Could not resolve to a Repository"}]}), "HTTP 200 [{'message': 'Could not resolve"),
    ((502, None), "HTTP 502 None"),
    ((502, b"<html>\n<p>Bad Gateway</p>\n</html>\n"), "HTTP 502 <html> <p>Bad Gateway</p> </html>"),  # a proxy's page
    (requests.ConnectionError("refused"), "graphql: refused"),
])
def test_a_failure_is_one_line_and_exit_status_1(api, reply, said):
    api.replies = [reply]
    with pytest.raises(SystemExit) as exc:
        github("list")
    assert said in exc.value.code and "\n" not in exc.value.code


@pytest.mark.parametrize("argv", [[], ["merge", "3"], ["close", "3"], ["close", "x", "text"]])
def test_anything_else_is_answered_with_the_usage(api, argv):
    with pytest.raises(SystemExit, match="github.py list"):
        github(*argv)
    assert api.calls == []


def test_a_url_that_is_not_a_repository_is_refused(api, monkeypatch):
    monkeypatch.setenv("REPO_URL", "https://github.com")
    with pytest.raises(SystemExit, match="not a GitHub repository URL: 'https://github.com'"):
        github("list")
