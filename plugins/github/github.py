"""The GitHub API calls the github plugin's sources and its action make, on the project's repo, with the
token the view was given (the token interface's: GitHub's API is asked through `requests`, so this
machine needs no gh CLI):

    pulls(api, token, owner, name)        {"open": [...], "merged": [...]}: each pull request in the shape
                                          `gh pr list --json` gives (statusCheckRollup a list, reviews
                                          [{id, login, state}], oldest first)
    changed(api, token, owner, name, etags)  whether the lists that tell of a change of the pull requests
                                          changed since they had `etags`, and their ETags now
    runs(api, token, owner, name, etag)   the repo's latest GitHub Actions workflow runs, newest first,
                                          in one request, None where they still have `etag`; and their ETag
    issues(api, token, owner, name)       the open issues: [{number, title, url}]
    branches(api, token, owner, name)     every branch, newest commit first, page by page:
                                          {"branches": [{name, date}], "more": whether there were more
                                          than MAX_PAGES pages of them, left out}
    close(api, token, owner, name, n, text)  comment `text` on pull request n, then close it

and the REST calls of an orchestrator's integration branch (GH-26):

    default_branch(api, token, owner, name)      the repo's default branch's name
    head(api, token, owner, name, branch)        a branch's head commit, None where there is no such branch
    create_branch(api, token, owner, name, branch, sha)   the branch, made at commit `sha`
    pull(api, token, owner, name, n)             pull request n, as the REST API gives it
    reviews(api, token, owner, name, n)          its reviews, oldest first
    commit_ci(api, token, owner, name, sha)      a commit's CI (GH-14): "passing", "failing", "running", or
                                                 None without checks or commit statuses
    merge(api, token, owner, name, n, sha)       pull request n merged with a merge commit, only while its
                                                 head is `sha`: the merge commit

One GraphQL query a list (branches: a hundred a page); `changed` and `runs` are conditional REST
requests, whose 304 costs nothing of the rate limit. A failure raises GitHubError, one line.
"""
from __future__ import annotations

import re
import time

import requests

TIMEOUT = 20  # seconds a request may take

PULLS = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  open: pullRequests(states: OPEN, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
    number title url headRefName headRefOid isDraft isCrossRepository
    reviews(last: 100) { nodes { databaseId author { login } state } }
    commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
      __typename ... on CheckRun { status conclusion checkSuite { workflowRun { event } } }
      ... on StatusContext { state } } } } } } } } }
  merged: pullRequests(states: MERGED, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
    number title url headRefName headRefOid isCrossRepository } }
} }"""
ISSUES = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  issues(states: OPEN, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes { number title url } }
} }"""
# The repo's branches, newest commit first, a hundred at a time, each page after the one before's cursor.
BRANCHES = """query($owner: String!, $name: String!, $after: String) { repository(owner: $owner, name: $name) {
  defaultBranchRef { name }
  branches: refs(refPrefix: "refs/heads/", first: 100, after: $after, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) {
    nodes { name target { ... on Commit { committedDate } } } pageInfo { hasNextPage endCursor } }
} }"""
MAX_PAGES = 50  # 5000 branches: enough for any start box, and a bound on a source's time


class GitHubError(Exception):
    """What GitHub's API answered instead, in one line; `status` its HTTP status (None: no answer);
    `until`, where it says that a rate limit is exceeded, when to ask again (seconds since the epoch)."""

    def __init__(self, message, status=None, until=None):
        super().__init__(message)
        self.status = status
        self.until = until


def slug(url: str) -> tuple[str, str] | None:
    """(owner, name) of a GitHub repository's URL (https, ssh or scp-like), None if it is none."""
    m = re.search(r"[/:]([^/:]+)/([^/]+?)(?:\.git)?/?$", url or "")
    return (m[1], m[2]) if m else None


def host_of(url: str) -> str:
    """The host a repository URL names (github.com, a GitHub Enterprise Server's); github.com when
    it names none (a local path)."""
    m = re.match(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([^/:]+)[/:]", url or "")
    host = m[1] if m and "." in m[1] else ""
    return host.lower() or "github.com"


def api_url(host: str, override: str = "") -> str:
    """The REST API's root: GITHUB_API_URL's where it is set (as in GitHub Actions), api.github.com
    for github.com, a GitHub Enterprise Server's /api/v3."""
    return override or ("https://api.github.com" if host == "github.com" else f"https://{host}/api/v3")


def graphql_url(api: str) -> str:
    return api.removesuffix("/v3") + "/graphql"


def _limited_until(r, answer) -> float | None:
    """When to ask again, where `r`, an answer that is an error, says that a rate limit is exceeded (GH-45);
    None where it says something else."""
    def number(header):
        try:
            return int(r.headers.get(header, ""))
        except ValueError:
            return None
    said = answer if isinstance(answer, dict) else {}
    errors = said.get("errors") if isinstance(said.get("errors"), list) else []
    errors = [e for e in errors if isinstance(e, dict)]
    message = " ".join(str(e.get("message") or "") for e in (said, *errors)) if said else r.text
    after, left, reset = number("retry-after"), number("x-ratelimit-remaining"), number("x-ratelimit-reset")
    if not (r.status_code == 429 or any(e.get("type") in ("RATE_LIMIT", "RATE_LIMITED") for e in errors)
            or ((r.status_code == 403 or errors)
                and (after is not None or left == 0 or "rate limit" in message.lower()))):
        return None
    if after is not None:
        return time.time() + after
    if reset is not None and not (left and left > 0):
        return reset
    return time.time() + 60


def _send(method: str, url: str, token: str, body=None, etag: str | None = None) -> tuple:
    """(GitHub's answer, its ETag); with `etag`, a conditional request: (None, etag) where it is unchanged."""
    try:
        r = requests.request(method, url, timeout=TIMEOUT, json=body, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            **({"If-None-Match": etag} if etag else {})})
    except requests.RequestException as e:
        raise GitHubError(" ".join(f"{method} {url}: {e}".split())) from None
    if r.status_code == 304:
        return None, etag
    try:
        answer = r.json() if r.content else {}
    except ValueError:  # not the API answering: a proxy's error page
        raise GitHubError(f"{method} {url}: HTTP {r.status_code} {' '.join(r.text.split())[:200]}", r.status_code,
                          _limited_until(r, None)) from None
    if not r.ok or (isinstance(answer, dict) and answer.get("errors")):
        why = (answer.get("message") or answer.get("errors")) if isinstance(answer, dict) else answer
        raise GitHubError(" ".join(f"{method} {url}: HTTP {r.status_code} {why}".split()), r.status_code,
                          _limited_until(r, answer))
    return answer, r.headers.get("ETag")


def call(method: str, url: str, token: str, body=None) -> dict:
    return _send(method, url, token, body)[0]


def query(api: str, token: str, text: str, **variables) -> dict:
    answer = call("POST", graphql_url(api), token, {"query": text, "variables": variables})
    repository = (answer.get("data") or {}).get("repository")
    if repository is None:
        raise GitHubError(f"POST {graphql_url(api)}: no repository {variables.get('owner')}/{variables.get('name')}", 200)
    return repository


def pulls(api: str, token: str, owner: str, name: str) -> dict:
    data = query(api, token, PULLS, owner=owner, name=name)
    open_ = (data.get("open") or {}).get("nodes") or []
    for pr in open_:
        commits = (pr.pop("commits", None) or {}).get("nodes") or []
        rollup = commits and (commits[0].get("commit") or {}).get("statusCheckRollup")
        pr["statusCheckRollup"] = ((rollup.get("contexts") or {}).get("nodes") or []) if rollup else []
        pr["reviews"] = [{"id": r.get("databaseId"), "login": str((r.get("author") or {}).get("login") or ""),
                          "state": str(r.get("state") or "")} for r in (pr.get("reviews") or {}).get("nodes") or []]
    return {"open": open_, "merged": (data.get("merged") or {}).get("nodes") or []}


def _runs_url(api: str, owner: str, name: str) -> str:
    return f"{api}/repos/{owner}/{name}/actions/runs?per_page=100"


def changed(api: str, token: str, owner: str, name: str, etags=(None, None)) -> tuple[bool, tuple]:
    """Whether the repo's 50 pull requests updated last or its 100 latest workflow runs changed since they
    had `etags`, and the ETags they have now (GH-42)."""
    urls = (f"{api}/repos/{owner}/{name}/pulls?state=all&sort=updated&direction=desc&per_page=50", _runs_url(api, owner, name))
    now = [_send("GET", url, token, etag=etag) for url, etag in zip(urls, etags)]
    return any(answer is not None for answer, _ in now), tuple(etag for _, etag in now)


def runs(api: str, token: str, owner: str, name: str, etag: str | None = None) -> tuple[list | None, str | None]:
    """The repo's latest workflow runs, newest first, None where they still have `etag`, and their ETag:
    one request (GH-41, GH-44)."""
    answer, etag = _send("GET", _runs_url(api, owner, name), token, etag=etag)
    return None if answer is None else answer.get("workflow_runs") or [], etag


def issues(api: str, token: str, owner: str, name: str) -> list:
    return (query(api, token, ISSUES, owner=owner, name=name).get("issues") or {}).get("nodes") or []


def branches(api: str, token: str, owner: str, name: str) -> dict:
    """The repo's branches, newest commit first, whether it has more, and its default branch as GitHub
    answers it (None where it answers none: an empty repo)."""
    nodes, after, more, default = [], None, False, None
    for _ in range(MAX_PAGES):
        repository = query(api, token, BRANCHES, owner=owner, name=name, after=after)
        default = default or ((repository.get("defaultBranchRef") or {}).get("name"))
        page = repository.get("branches") or {}
        nodes += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        more = bool(info.get("hasNextPage"))
        if not more:
            break
        after = info.get("endCursor")
    return {"branches": [{"name": b["name"], "date": (b.get("target") or {}).get("committedDate")} for b in nodes],
            "more": more, "default": default}


def close(api: str, token: str, owner: str, name: str, number: int, text: str) -> None:
    call("POST", f"{api}/repos/{owner}/{name}/issues/{number}/comments", token, {"body": text})
    call("PATCH", f"{api}/repos/{owner}/{name}/pulls/{number}", token, {"state": "closed"})


# --- an orchestrator's integration branch (REST) ------------------------------------------------------

FAILED_CI = ("failure", "error", "cancelled", "timed_out", "action_required", "startup_failure")  # GH-14's
PAGE, PAGES = 100, 10  # a list's entries a page, and its pages at most


def _listed(api: str, token: str, path: str, key: str | None = None) -> list:
    """Every entry of a REST list (`key`: the list's field in each page's answer), page by page."""
    found = []
    for page in range(1, PAGES + 1):
        answer = call("GET", f"{api}{path}?per_page={PAGE}&page={page}", token)
        entries = (answer.get(key) if key else answer) or []
        found += entries
        if len(entries) < PAGE:
            break
    return found


def default_branch(api: str, token: str, owner: str, name: str) -> str:
    return call("GET", f"{api}/repos/{owner}/{name}", token)["default_branch"]


def head(api: str, token: str, owner: str, name: str, branch: str) -> str | None:
    try:
        return call("GET", f"{api}/repos/{owner}/{name}/git/ref/heads/{branch}", token)["object"]["sha"]
    except GitHubError as e:
        if e.status == 404:
            return None
        raise


def create_branch(api: str, token: str, owner: str, name: str, branch: str, sha: str) -> None:
    call("POST", f"{api}/repos/{owner}/{name}/git/refs", token, {"ref": f"refs/heads/{branch}", "sha": sha})


def pull(api: str, token: str, owner: str, name: str, number: int) -> dict:
    return call("GET", f"{api}/repos/{owner}/{name}/pulls/{number}", token)


def reviews(api: str, token: str, owner: str, name: str, number: int) -> list:
    return _listed(api, token, f"/repos/{owner}/{name}/pulls/{number}/reviews")


def commit_ci(api: str, token: str, owner: str, name: str, sha: str) -> str | None:
    """A commit's CI from its check runs and commit statuses, as GH-14 gives a pull request's."""
    runs = _listed(api, token, f"/repos/{owner}/{name}/commits/{sha}/check-runs", "check_runs")
    statuses = _listed(api, token, f"/repos/{owner}/{name}/commits/{sha}/status", "statuses")
    states = ["pending" if r.get("status") != "completed" else str(r.get("conclusion") or "").lower() for r in runs]
    states += [str(s.get("state") or "").lower() for s in statuses]
    if not states:
        return None
    if any(s in FAILED_CI for s in states):
        return "failing"
    if any(s in ("pending", "expected") for s in states):
        return "running"
    return "passing"


def merge(api: str, token: str, owner: str, name: str, number: int, sha: str) -> str:
    answer = call("PUT", f"{api}/repos/{owner}/{name}/pulls/{number}/merge", token, {"merge_method": "merge", "sha": sha})
    return answer["sha"]
