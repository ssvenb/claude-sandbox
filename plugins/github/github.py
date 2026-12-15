"""The GitHub API calls the github plugin's sources and its action make, on the project's repo, with the
token the view was given (the token interface's: GitHub's API is asked through `requests`, so this
machine needs no gh CLI):

    pulls(api, token, owner, name)        {"open": [...], "merged": [...]}: each pull request in the shape
                                          `gh pr list --json` gives (statusCheckRollup a list)
    issues(api, token, owner, name)       the open issues: [{number, title, url}]
    branches(api, token, owner, name)     every branch, newest commit first, page by page:
                                          {"branches": [{name, date}], "more": whether there were more
                                          than MAX_PAGES pages of them, left out}
    close(api, token, owner, name, n, text)  comment `text` on pull request n, then close it

One GraphQL query a list (branches: a hundred a page). A failure raises GitHubError, one line.
"""
from __future__ import annotations

import re

import requests

TIMEOUT = 20  # seconds a request may take

PULLS = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  open: pullRequests(states: OPEN, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
    number title url headRefName headRefOid isDraft isCrossRepository
    commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
      __typename ... on CheckRun { status conclusion } ... on StatusContext { state } } } } } } } } }
  merged: pullRequests(states: MERGED, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes {
    number title url headRefName } }
} }"""
ISSUES = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  issues(states: OPEN, first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes { number title url } }
} }"""
# The repo's branches, newest commit first, a hundred at a time, each page after the one before's cursor.
BRANCHES = """query($owner: String!, $name: String!, $after: String) { repository(owner: $owner, name: $name) {
  branches: refs(refPrefix: "refs/heads/", first: 100, after: $after, orderBy: {field: TAG_COMMIT_DATE, direction: DESC}) {
    nodes { name target { ... on Commit { committedDate } } } pageInfo { hasNextPage endCursor } }
} }"""
MAX_PAGES = 50  # 5000 branches: enough for any start box, and a bound on a source's time


class GitHubError(Exception):
    """What GitHub's API answered instead, in one line."""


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


def call(method: str, url: str, token: str, body=None) -> dict:
    try:
        r = requests.request(method, url, timeout=TIMEOUT, json=body, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    except requests.RequestException as e:
        raise GitHubError(f"{method} {url}: {e}") from None
    try:
        answer = r.json() if r.content else {}
    except ValueError:  # not the API answering: a proxy's error page
        raise GitHubError(f"{method} {url}: HTTP {r.status_code} {' '.join(r.text.split())[:200]}") from None
    if not r.ok or (isinstance(answer, dict) and answer.get("errors")):
        why = (answer.get("message") or answer.get("errors")) if isinstance(answer, dict) else answer
        raise GitHubError(f"{method} {url}: HTTP {r.status_code} {why}")
    return answer


def query(api: str, token: str, text: str, **variables) -> dict:
    answer = call("POST", graphql_url(api), token, {"query": text, "variables": variables})
    repository = (answer.get("data") or {}).get("repository")
    if repository is None:
        raise GitHubError(f"POST {graphql_url(api)}: no repository {variables.get('owner')}/{variables.get('name')}")
    return repository


def pulls(api: str, token: str, owner: str, name: str) -> dict:
    data = query(api, token, PULLS, owner=owner, name=name)
    open_ = (data.get("open") or {}).get("nodes") or []
    for pr in open_:
        commits = (pr.pop("commits", None) or {}).get("nodes") or []
        rollup = commits and (commits[0].get("commit") or {}).get("statusCheckRollup")
        pr["statusCheckRollup"] = ((rollup.get("contexts") or {}).get("nodes") or []) if rollup else []
    return {"open": open_, "merged": (data.get("merged") or {}).get("nodes") or []}


def issues(api: str, token: str, owner: str, name: str) -> list:
    return (query(api, token, ISSUES, owner=owner, name=name).get("issues") or {}).get("nodes") or []


def branches(api: str, token: str, owner: str, name: str) -> dict:
    nodes, after, more = [], None, False
    for _ in range(MAX_PAGES):
        page = query(api, token, BRANCHES, owner=owner, name=name, after=after).get("branches") or {}
        nodes += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        more = bool(info.get("hasNextPage"))
        if not more:
            break
        after = info.get("endCursor")
    return {"branches": [{"name": b["name"], "date": (b.get("target") or {}).get("committedDate")} for b in nodes],
            "more": more}


def close(api: str, token: str, owner: str, name: str, number: int, text: str) -> None:
    call("POST", f"{api}/repos/{owner}/{name}/issues/{number}/comments", token, {"body": text})
    call("PATCH", f"{api}/repos/{owner}/{name}/pulls/{number}", token, {"state": "closed"})
