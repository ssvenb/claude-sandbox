"""The github plugin's host side: what is GitHub's of a project, with the GitHub tokens it asks the
token interface for (naming no plugin: an enabled one that provides github-app tokens answers,
token-auth's role `tokens` in a run, its group `hostTokens` in the view).

    on_start      the host the run's tokens are for (GITHUB_HOST), where an enabled plugin provides them
    credentials   the run's github-token (its repo), github-token-all (every repo of the App) and
                  github-permissions (what the first is granted): timed credentials the credentials
                  service mints once every host stage is done and every 40 minutes after, mounted
                  read-only at /run/credentials (GH-03, CRED-06), for agent-init.sh's gh, git and
                  briefing. No such token for the run: none of them (GH-11)
    pulls         the project's open pull requests with their CI (GH-12, GH-14), each offering to be
                  closed with its run's last session (GH-16), and the merged ones (GH-15); each with its
                  number, head branch and commit, draft, CI and reviews (GH-35), for its events function
    branch-ci     the repo's latest GitHub Actions workflow runs, in one conditional request (GH-41, GH-44)
    events        on pulls: github.pr.* (GH-36..GH-40); on branch-ci: github.branch.* (GH-41), what
                  changed from the source's previous result to its new one (PLG-69)
    issues        its open issues, each with a Resolve as resolveRole where that is set (GH-19)
    branches      the repo's branches, up to 5,000, newest first, for the start box; a note
                  where it has more (GH-13); the default branch among them marked `default` (GH-33)
    close-pr      an open pull request commented on and closed, as the App's bot (GH-17)
    forge.create-branch   the forge operation (PLG-55, api.provide): a branch made at the head of the
                  repo's default branch where it is not there (GH-26, GH-27, PLG-65)
    forge.merge   the forge operation: a pull request merged into `base` with a merge commit, at the
                  head commit it checked, where it may be (GH-26, GH-28..GH-30, PLG-64)

pulls and branch-ci run every 10 s, issues and branches every minute (GH-18), with the
project's token without a role; none, each source's call fails saying why, so its last result stays
(GH-21). pulls asks in full only where a list that tells of a change did change, or after 5 minutes
(GH-42, GH-43). GitHub answering with an error fails the source's call, so its last result stays (GH-25); a
rate limit pauses the source (GH-45). Only the run's tokens enter its container, never the view's (GH-22).
"""
import importlib.util
import json
import re
import time
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN = "github-app"  # the authentication type its tokens are of
EVERY = 60  # seconds between two looks at the project's issues and branches (GH-18)
OFTEN = 10  # seconds between two looks at its pull requests and its branches' CI (GH-18)
FULL = 300  # seconds after which pulls asks in full though no list changed (GH-43)
# What the source of this process remembers between its calls: a source has a job worker of its own (POLL-10).
# `until`: when a rate limit lets it ask again; `result`: its last one; `etags`, `etag`: of the lists it
# was made from; `asked`: when pulls last asked in full.
MEMORY = {}
REVIEWED = {"APPROVED": "github.pr.approved", "CHANGES_REQUESTED": "github.pr.changes-requested",
            "COMMENTED": "github.pr.commented"}  # a review's state, and its event (GH-39)
COUNTED = ("push", "pull_request")  # the events whose GitHub Actions runs the CI events count (GH-35, GH-41)
RUN_FAILED = ("failure", "cancelled", "timed_out", "action_required", "startup_failure")  # a run's failing conclusions (GH-41)
REFRESH = 2400  # seconds: installation tokens live an hour; 40 minutes leaves room for failed attempts
CREDENTIALS = (("github-token", "repo"), ("github-token-all", "all"), ("github-permissions", "granted"))
FAILED = ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE")
RUNNING = ("PENDING", "EXPECTED")
CLOSED_FROM = "Closed from the sandbox's web UI, with the session that worked on it."
NUMBER = re.compile(r"[1-9][0-9]{0,9}")
# A branch's name, as the delegation contract takes one (ORC-82).
BRANCH = re.compile(r"(?![-./])(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])")


def _github():
    """github.py beside this file (a plugin's own module: not on the import path)."""
    spec = importlib.util.spec_from_file_location("sandbox_plugin_github_api", HERE / "github.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def register(api):
    api.on_start(start)
    for name, which in CREDENTIALS:
        api.credential(name, REFRESH, partial(_token, which))
    api.source("pulls", OFTEN, pulls, timeout=100)  # up to three requests of github.TIMEOUT each, after the mint
    api.source("branch-ci", OFTEN, branch_ci)
    api.source("issues", EVERY, issues)
    api.source("branches", EVERY, branches)
    api.events("pulls", pull_events)
    api.events("branch-ci", branch_events)
    api.action("close-pr", close_pr)
    api.provide("forge.create-branch", create_branch)
    api.provide("forge.merge", merge_pr)


# --- the run -------------------------------------------------------------------------------------

def start(run):
    """The host the run's GitHub tokens are for (a GitHub Enterprise Server's), for gh where the run
    has no repo to tell it (a project group's run); no token for the run, nothing (GH-11)."""
    if not run.has_token(TOKEN):  # GH-11: no gh login, no git credentials, no briefing
        return
    run.pass_value("GITHUB_HOST", run.token(TOKEN, "host") or "github.com")


def _token(which, run):
    """A timed credential's mint (a job of the credentials service's): the run's token as the token
    interface gives it (GH-03), asked at the first mint and at every refresh, so a failed one stops the
    run or is retried as any credential; None, the run has none (GH-11)."""
    token = run.token(TOKEN, which)
    if token is None and run.has_token(TOKEN):
        raise RuntimeError(f"no {TOKEN} token for the run any more")
    return token


# --- the project's view ----------------------------------------------------------------------------

class Project:
    """The view's repo on GitHub, and the token to ask with: None where there is none, a note of the
    view's saying why."""

    def __init__(self, view):
        self.view = view
        self.github = _github()
        self.slug = self.github.slug(view.repo) if view.repo else None
        self.token = view.token(TOKEN) if view.repo else None
        self.api = self.github.api_url(self.github.host_of(view.repo), view.env.get("GITHUB_API_URL") or "")

    def ask(self, what: str, *args):
        """github.py's `what` on the project's repo, for a source: a failure fails its call in one line
        (GH-25), a rate limit pauses the source too (GH-45)."""
        try:
            return getattr(self.github, what)(self.api, self.token, *self.slug, *args)
        except self.github.GitHubError as e:
            if e.until is not None:
                MEMORY["until"] = e.until
                raise _paused() from None
            raise RuntimeError(str(e) if e.status else f"GitHub did not answer: {e}") from None


def _paused() -> RuntimeError:
    """What a source's call fails with while it is paused (GH-46), the time rounded up to its minute."""
    until = time.strftime("%H:%M UTC", time.gmtime(MEMORY["until"] + 59))
    return RuntimeError(f"GitHub's rate limit is reached, until {until}")


def _project(view) -> Project | None:
    """The project, for a source to ask GitHub about, None where it has no repo there (GH-24); its call
    fails while it is paused (GH-45, GH-46), and where the project has a repo but no token (GH-21)."""
    if time.time() < MEMORY.get("until", 0):
        raise _paused()
    project = Project(view)
    if project.token is None and view.repo:  # why is the note view.token left; the failure names the plugin itself
        raise RuntimeError(view.notes[-1].removeprefix(f"Plugin '{view.name}': "))
    return project if project.slug else None


def ci(rollup: list) -> dict:
    """A pull request's CI from its checks (status, conclusion) and commit statuses (state): failing
    where any failed, else running where any has not finished, else passing; nothing without any (GH-14)."""
    states = [c.get("state") if c.get("__typename") == "StatusContext"
              else "PENDING" if c.get("status") != "COMPLETED" else c.get("conclusion") for c in rollup or []]
    if not states:
        return {}
    failed = sum(s in FAILED for s in states)
    running = sum(s in RUNNING for s in states)
    if failed:
        return {"status": "fail", "status_text": f"CI: {failed} of {len(states)} checks failed"}
    if running:
        return {"status": "pending", "status_text": f"CI: {running} of {len(states)} checks running"}
    return {"status": "ok", "status_text": f"CI: {len(states)} checks passed"}


def event_ci(rollup: list) -> dict:
    """The CI its events tell of (GH-35): `ci` without the checks of GitHub Actions runs that another event
    than COUNTED started. A check without a workflow run is another app's, which counts."""
    def counts(check):
        run = (check.get("checkSuite") or {}).get("workflowRun")
        return not run or run.get("event") in COUNTED
    return {f"event_{k}": v for k, v in ci([c for c in rollup or [] if counts(c)]).items()}


def pulls(view):
    """Open pull requests, with their CI, each offering to be closed with its run's session; merged
    ones, so a session shows its work went in. Shown for the run a later plugin ties them to (by
    `branch`), an open one with no run listed under "Pull requests" to resume. The last result again
    where nothing changed since (GH-42)."""
    project = _project(view)
    if project is None:
        return {}
    # Asked before the full query, and remembered only once that answered: no change is missed.
    changed, etags = project.ask("changed", MEMORY.get("etags", (None, None)))
    now = time.time()
    if "result" in MEMORY and not changed and 0 <= now - MEMORY["asked"] < FULL:
        return MEMORY["result"]
    found = project.ask("pulls")
    items = []
    for pr in found["open"]:
        number = pr["number"]
        # A fork's branch is not origin's: it offers no Start from this branch (WEB-274, GW-40), nor ties to a run.
        branch = {} if pr.get("isCrossRepository") else {"branch": pr["headRefName"]}
        item = {"ref": f"#{number}", "title": pr["title"], "url": pr["url"], **branch,
                "sha": pr.get("headRefOid"), "section": "Pull requests",
                "on_delete": {"action": "close-pr", "arg": str(number), "option": "Close session and PR"},  # GH-16
                # What its events function compares (GH-35).
                "number": number, "head_branch": pr["headRefName"], "fork": bool(pr.get("isCrossRepository")),
                "draft": bool(pr.get("isDraft")), "reviews": list(pr.get("reviews") or [])}
        if pr.get("isDraft"):
            item["note"] = "Draft"
        items.append({**item, **ci(pr.get("statusCheckRollup")), **event_ci(pr.get("statusCheckRollup"))})
    for pr in found["merged"]:
        items.append({"ref": f"#{pr['number']}", "title": pr["title"], "url": pr["url"], "branch": pr["headRefName"],
                      "note": "Merged", "status": "done", "status_text": "Merged",
                      "number": pr["number"], "head_branch": pr["headRefName"],
                      **({"sha": pr["headRefOid"]} if pr.get("headRefOid") else {}),
                      "fork": bool(pr.get("isCrossRepository")), "merged": True})
    MEMORY.update(result={"run_items": items}, etags=etags, asked=now)
    return MEMORY["result"]


def _prs(result) -> tuple[dict, dict]:
    """A `pulls` result's pull requests from a branch of the repo (no fork's): ({number: open one},
    {number: merged one})."""
    opened, merged = {}, {}
    for item in (result or {}).get("run_items") or []:
        if not isinstance(item, dict) or not isinstance(item.get("number"), int) or item.get("fork") \
                or not isinstance(item.get("head_branch"), str) or not item["head_branch"]:
            continue
        (merged if item.get("merged") else opened)[item["number"]] = item
    return opened, merged


def pull_events(previous, current):
    """The github.pr.* events of what changed from `pulls`' previous result to its new one (GH-36..GH-40),
    each on the pull request's head branch, a fork's left out. A result without `run_items` (no
    repo) is no previous result: no events (POLL-41)."""
    if "run_items" not in (previous or {}) or "run_items" not in (current or {}):
        return []
    was, was_merged = _prs(previous)
    now, merged = _prs(current)
    events = []

    def emit(name, pr, **more):
        events.append({"name": name, "branch": pr["head_branch"],
                       "fields": {"number": pr["number"], "url": pr.get("url"), "head": pr.get("sha") or "", **more}})
    for number, pr in sorted(now.items()):
        before = was.get(number)
        if pr.get("event_status") in ("ok", "fail") and (before is None or before.get("sha") != pr.get("sha")
                                                         or before.get("event_status") != pr.get("event_status")):
            emit("github.pr.ci-passed" if pr["event_status"] == "ok" else "github.pr.ci-failed", pr,
                 status=pr.get("event_status_text") or "")
        if before is None or before.get("sha") != pr.get("sha"):
            emit("github.pr.pushed", pr)
        if not pr.get("draft") and (before is None or before.get("draft")):
            emit("github.pr.ready", pr)
        if pr.get("draft") and (before is None or not before.get("draft")):
            emit("github.pr.draft", pr)
        seen = {r.get("id") for r in (before or {}).get("reviews") or [] if isinstance(r, dict)}
        for review in pr.get("reviews") or []:
            if isinstance(review, dict) and review.get("id") not in seen and review.get("state") in REVIEWED:
                emit(REVIEWED[review["state"]], pr, reviewer=review.get("login") or "")
    for number, pr in sorted(merged.items()):
        if number not in was_merged:
            emit("github.pr.merged", pr)
    return [e for e in events if e["fields"]["head"]]


def branch_ci(view):
    """The repo's latest workflow runs, newest first, in one request (GH-41), the last result again where
    they did not change (GH-44): what its events function compares; nothing to show."""
    project = _project(view)
    if project is None:
        return {}
    found, etag = project.ask("runs", MEMORY.get("etag"))
    if found is None:
        return MEMORY["result"]
    keep = ("id", "head_branch", "head_sha", "status", "conclusion", "html_url", "event")
    MEMORY.update(etag=etag, result={"workflow_runs": [
        {k: r.get(k) for k in keep} for r in found if isinstance(r, dict)
        and (r.get("head_repository") is None or (r["head_repository"] or {}).get("full_name") == "/".join(project.slug))]})
    return MEMORY["result"]


def _latest(result) -> dict:
    """Each branch's latest head commit with counted runs (COUNTED) in a `branch-ci` result, and those
    runs: {branch: (sha, [run, …])}, newest first."""
    out = {}
    for run in (result or {}).get("workflow_runs") or []:
        if not isinstance(run, dict) or run.get("event") not in COUNTED \
                or not isinstance(run.get("head_branch"), str) or not run["head_branch"] \
                or not isinstance(run.get("head_sha"), str) or not run["head_sha"]:
            continue
        sha, runs = out.setdefault(run["head_branch"], (run["head_sha"], []))
        if run["head_sha"] == sha:
            runs.append(run)
    return out


def branch_events(previous, current):
    """github.branch.ci-passed or -failed for each branch whose latest head commit's counted runs have all
    finished in `branch-ci`'s new result, where its previous one had one of them unfinished or not
    that commit (GH-41). A result without `workflow_runs` (no repo) is no previous result: no
    events (POLL-41)."""
    if "workflow_runs" not in (previous or {}) or "workflow_runs" not in (current or {}):
        return []
    was = _latest(previous)
    events = []
    for branch, (sha, runs) in sorted(_latest(current).items()):
        if not all(r.get("status") == "completed" for r in runs):
            continue
        before = was.get(branch)
        if before is not None and before[0] == sha and all(r.get("status") == "completed" for r in before[1]):
            continue
        failed = [r for r in runs if r.get("conclusion") in RUN_FAILED]
        events.append({"name": "github.branch.ci-failed" if failed else "github.branch.ci-passed", "branch": branch,
                       "fields": {"branch": branch, "head": sha, "url": (failed or runs)[0].get("html_url") or ""}})
    return events


def resolve_task(issue: dict) -> str:
    """What an issue's Resolve tells its session: the title alone (it reads the issue itself), to
    ask what the issue leaves open first. Seeing its pull request's CI through to green is in every
    session's briefing (agent-init.sh, GH-10), not here."""
    n = issue["number"]
    return (f"Resolve GitHub issue #{n}: {issue['title']} ({issue['url']}). Read it in full first, with its comments: "
            f"`gh issue view {n} --comments`. If it lists any open questions or decisions, ask the user about each before "
            "you change anything. Then fix it: make the change, add or update tests and run them, commit, push your branch "
            f"and open a pull request whose description says \"Closes #{n}\".")


def issues(view):
    """The open issues, each with a Resolve: as this machine's resolveRole where it names one
    (GH-19, WEB-176), else as the role the page asks for."""
    project = _project(view)
    if project is None:
        return {}
    found = project.ask("issues")
    role = view.config(".resolveRole", "")
    items = []
    for issue in found:
        start = {"label": "Resolve", "task": resolve_task(issue)}
        if isinstance(role, str) and role:
            start["role"] = role
        items.append({"ref": f"#{issue['number']}", "title": issue["title"], "url": issue["url"], "start": start})
    return {"lists": [{"title": "Issues", "items": items}]}


def branches(view):
    """Every branch of the repo, newest commit first, for the start box to put a session on (GH-13)."""
    project = _project(view)
    if project is None:
        return {}
    found = project.ask("branches")
    if found["more"]:  # bounded, so a source keeps to its time: said, never silently short
        view.note(f"github branches: the repo has more than {len(found['branches'])} branches; "
                  "the start box lists those with the newest commits")
    # The repo's default branch, marked, for the start box to leave out (GH-33, WEB-30): listed even
    # where it is not among the newest.
    listed = [{"branch": b["name"], "date": b["date"], **({"default": True} if b["name"] == found.get("default") else {})}
              for b in found["branches"]]
    if found.get("default") and not any(b.get("default") for b in listed):
        listed.append({"branch": found["default"], "date": None, "default": True})
    return {"branches": listed}


def close_pr(view, arg):
    """Pull request `arg` (a number, data) commented on and closed, as the App's bot (GH-17)."""
    if not isinstance(arg, str) or not NUMBER.fullmatch(arg):
        raise ValueError(f"not a pull request number: {arg}")
    project = Project(view)
    if project.slug is None:
        raise ValueError(f"not a GitHub repository: {view.repo!r}")
    if project.token is None:  # why is the note view.token left
        raise ValueError(view.notes[-1] if view.notes else f"no {TOKEN} token for the project")
    try:
        project.github.close(project.api, project.token, *project.slug, int(arg), CLOSED_FROM)
    except project.github.GitHubError as e:
        raise ValueError(str(e)) from None


# --- the forge operations it provides (GH-26..GH-32) -----------------------------------------------------

def _acting(view):
    """The project, to act on its repo as the App's bot: ValueError saying why it cannot (GH-31)."""
    project = Project(view)
    if project.slug is None:
        raise ValueError(f"the project has no repo on GitHub (its repo: {view.repo or 'none'})")
    if project.token is None:
        why = view.notes[-1] if view.notes else ""
        raise ValueError(f"the project's configuration without a role has no {TOKEN} token (token-auth's hostTokens)"
                         + (f": {why}" if why else ""))
    return project


def _ask(project, what: str, *args):
    try:
        return getattr(project.github, what)(project.api, project.token, *project.slug, *args)
    except project.github.GitHubError as e:
        raise ValueError(f"GitHub: {e}") from None


def _arg(arg) -> dict:
    """An operation's argument: an object, or its JSON (as an action is handed it)."""
    if isinstance(arg, str):
        try:
            arg = json.loads(arg)
        except ValueError:
            arg = None
    if not isinstance(arg, dict):
        raise ValueError(f"not an operation's argument (an object): {arg!r}")
    return arg


def create_branch(view, arg):
    """forge.create-branch {name}: the branch `name`, made at the head commit of the repo's default
    branch where the repo does not have it; left as it is where it does (GH-27, PLG-65):
    {created, message}."""
    name = _arg(arg).get("name")
    if not isinstance(name, str) or not BRANCH.fullmatch(name):
        raise ValueError(f"not a branch's name: {name!r}")
    project = _acting(view)
    if _ask(project, "head", name) is not None:
        return {"created": False, "message": f"the branch {name} existed already: nothing changed"}
    default = _ask(project, "default_branch")
    sha = _ask(project, "head", default)
    if sha is None:
        raise ValueError(f"GitHub: the repo's default branch {default} has no head commit")
    _ask(project, "create_branch", name, sha)
    return {"created": True, "message": f"created the branch {name} at {sha}, the head commit of {default}"}


def _latest_reviews(reviews: list) -> dict:
    """Each reviewer's latest review that counts (approves, requests changes, or was dismissed): {login: state}."""
    latest = {}
    for r in reviews:
        state = str(r.get("state") or "").upper()
        if state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[str((r.get("user") or {}).get("login") or "")] = state
    return latest


def merge_pr(view, arg):
    """forge.merge {number, base}: pull request `number` merged into `base` with a merge commit, where it
    may be: its base is `base` (PLG-64), open, no draft, CI passing on its head commit, an approving
    review and no reviewer whose latest review requests changes (GH-28, GH-30); merged only while its
    head is the commit checked. Merged already into `base`: said, with its merge commit (GH-29).
    {merge_commit, message}."""
    asked = _arg(arg)
    number, base = asked.get("number"), asked.get("base")
    if isinstance(number, bool) or not isinstance(number, int) or not NUMBER.fullmatch(str(number)) \
            or not isinstance(base, str) or not BRANCH.fullmatch(base):
        raise ValueError(f"not a pull request's number and base: {asked!r}")
    project = _acting(view)
    pr = _ask(project, "pull", number)
    into = str((pr.get("base") or {}).get("ref") or "")
    why = []
    if into != base:
        why.append(f"its base is {into}, not {base}: only a pull request into {base} is merged")
    if pr.get("merged"):
        if why:
            raise ValueError(f"pull request #{number} was merged already, but {why[0]}")
        return {"merge_commit": str(pr.get("merge_commit_sha") or ""),
                "message": f"pull request #{number} was merged already: nothing changed"}
    if pr.get("state") != "open":
        why.append("it is closed")
    if pr.get("draft"):
        why.append("it is a draft")
    head = str((pr.get("head") or {}).get("sha") or "")
    ci = _ask(project, "commit_ci", head) if head else None
    if ci != "passing":
        why.append(f"its CI on its head commit {head[:12]} is " + (ci or "not there (no checks or commit statuses)")
                   + ", not passing")
    latest = _latest_reviews(_ask(project, "reviews", number))
    if "APPROVED" not in latest.values():
        why.append("it has no approving review")
    changes = sorted(who for who, state in latest.items() if state == "CHANGES_REQUESTED")
    if changes:
        why.append(f"changes are requested by {', '.join(changes)} (their latest review)")
    if why:
        raise ValueError(f"pull request #{number} is not merged: " + "; ".join(why))
    sha = _ask(project, "merge", number, head)
    return {"merge_commit": str(sha), "message": f"merged pull request #{number} into {base} at its head commit {head}: merge commit {sha}"}
