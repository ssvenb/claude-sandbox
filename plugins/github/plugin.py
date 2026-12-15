"""The github plugin's host side: what is GitHub's of a project, with the GitHub tokens it asks the
token interface for (naming no plugin: an enabled one that provides github-app tokens answers,
token-auth's role `tokens` in a run, its group `pollTokens` in the view).

    on_start      the run's github-token (its repo), github-token-all (every repo of the App) and
                  github-permissions (what the first is granted), minted once every host stage is
                  done and every 40 minutes after, mounted read-only at /run/credentials (GH-03), for
                  agent-init.sh's gh, git and briefing. No such token for the run: nothing (GH-11)
    pulls         the project's open pull requests with their CI (GH-12, GH-14), each offering to be
                  closed with its run's last session (GH-16), and the merged ones (GH-15)
    issues        its open issues, each with a Resolve as resolveRole where that is set (GH-19)
    branches      the repo's branches, up to 5,000, newest first, for the start box; a note
                  where it has more (GH-13)
    close-pr      an open pull request commented on and closed, as the App's bot (GH-17)

The sources run every minute (GH-18), with the project's token without a role; none, the view says
why (GH-21). Only the run's tokens enter its container, never the view's (GH-22).
"""
import importlib.util
import re
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN = "github-app"  # the authentication type its tokens are of
EVERY = 60  # seconds between two looks at the project's pull requests, issues and branches (GH-18)
REFRESH = 2400  # seconds: installation tokens live an hour; 40 minutes leaves room for failed attempts
CREDENTIALS = (("github-token", "repo"), ("github-token-all", "all"), ("github-permissions", "granted"))
FAILED = ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE")
RUNNING = ("PENDING", "EXPECTED")
CLOSED_FROM = "Closed from the sandbox's web UI, with the session that worked on it."
NUMBER = re.compile(r"[1-9][0-9]{0,9}")


def _github():
    """github.py beside this file (a plugin's own module: not on the import path)."""
    spec = importlib.util.spec_from_file_location("sandbox_plugin_github_api", HERE / "github.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def register(api):
    api.on_start(start)
    api.source("pulls", EVERY, pulls)
    api.source("issues", EVERY, issues)
    api.source("branches", EVERY, branches)
    api.action("close-pr", close_pr)


# --- the run -------------------------------------------------------------------------------------

def start(run):
    """The run's GitHub tokens, as the token interface gives them (GH-03): asked again at the first
    mint and at every refresh, so a failed one stops the run or is retried as any credential."""
    if not run.has_token(TOKEN):  # GH-11: no gh login, no git credentials, no briefing
        return
    # The host its tokens are for (a GitHub Enterprise Server's), for gh where the run has no repo
    # to tell it (a project group's run).
    run.pass_value("GITHUB_HOST", run.token(TOKEN, "host") or "github.com")
    for name, which in CREDENTIALS:
        run.register_credential(name, REFRESH, partial(_token, run, which))


def _token(run, which):
    token = run.token(TOKEN, which)
    if token is None:
        raise RuntimeError(f"no {TOKEN} token for the run any more")
    return token


# --- the project's view ----------------------------------------------------------------------------

class Project:
    """The view's repo on GitHub, and the token to ask with: None where there is none to ask."""

    def __init__(self, view, note: bool):
        self.view = view
        self.github = _github()
        self.slug = self.github.slug(view.repo) if view.repo else None
        self.token = view.token(TOKEN, note=note) if self.slug else None
        self.api = self.github.api_url(self.github.host_of(view.repo), view.env.get("GITHUB_API_URL") or "")

    def ask(self, what: str, *args):
        """github.py's `what` on the project's repo; failing, its one line is a note and None."""
        try:
            return getattr(self.github, what)(self.api, self.token, *self.slug, *args)
        except self.github.GitHubError as e:
            self.view.note(f"github {what}: {e}")
            return None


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


def pulls(view):
    """Open pull requests, with their CI, each offering to be closed with its run's session; merged
    ones, so a session shows its work went in. Shown for the run a later plugin ties them to (by
    `branch`), an open one with no run listed under "Pull requests" to resume."""
    project = Project(view, note=True)
    if project.token is None:
        return {}
    found = project.ask("pulls")
    if found is None:
        return {}
    items = []
    for pr in found["open"]:
        number = pr["number"]
        # A fork's branch is not origin's: it offers no Start from this branch (WEB-274, GW-40), nor ties to a run.
        branch = {} if pr.get("isCrossRepository") else {"branch": pr["headRefName"]}
        item = {"ref": f"#{number}", "title": pr["title"], "url": pr["url"], **branch,
                "sha": pr.get("headRefOid"), "section": "Pull requests",
                "on_delete": {"action": "close-pr", "arg": str(number),
                              "ask": f"Pull request #{number}, \"{pr['title']}\", is still open. "
                                     "Close it on GitHub too? (Cancel leaves it open.)"}}
        if pr.get("isDraft"):
            item["note"] = "Draft"
        items.append({**item, **ci(pr.get("statusCheckRollup"))})
    for pr in found["merged"]:
        items.append({"ref": f"#{pr['number']}", "title": pr["title"], "url": pr["url"], "branch": pr["headRefName"],
                      "note": "Merged", "status": "done", "status_text": "Merged"})
    return {"run_items": items}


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
    project = Project(view, note=False)  # pulls says why there is no token
    if project.token is None:
        return {}
    found = project.ask("issues")
    if found is None:
        return {}
    role = view.config(".resolveRole", "")
    items = []
    for issue in found:
        start = {"label": "Resolve", "task": resolve_task(issue)}
        if isinstance(role, str) and role:
            start["role"] = role
        items.append({"ref": f"#{issue['number']}", "title": issue["title"], "url": issue["url"], "start": start})
    return {"lists": [{"title": "Issues", "items": items}]}


def branches(view):
    """Every branch of the repo, newest commit first, for the start box to put a session on; why
    not, where they cannot be listed (GH-13, GH-21)."""
    project = Project(view, note=False)
    if project.slug is None:
        return {}
    if project.token is None:
        return {"branches_error": f"there is no {TOKEN} token for the project to list them with"}
    found = project.ask("branches")
    if found is None:
        return {"branches_error": "GitHub did not list them (see the project's notes)"}
    if found["more"]:  # bounded, so a source keeps to its time: said, never silently short
        view.note(f"github branches: the repo has more than {len(found['branches'])} branches; "
                  "the start box lists those with the newest commits")
    return {"branches": [{"branch": b["name"], "date": b["date"]} for b in found["branches"]]}


def close_pr(view, arg):
    """Pull request `arg` (a number, data) commented on and closed, as the App's bot (GH-17)."""
    if not isinstance(arg, str) or not NUMBER.fullmatch(arg):
        raise ValueError(f"not a pull request number: {arg}")
    project = Project(view, note=True)
    if project.slug is None:
        raise ValueError(f"not a GitHub repository: {view.repo!r}")
    if project.token is None:  # why is the note view.token left
        raise ValueError(view.notes[-1] if view.notes else f"no {TOKEN} token for the project")
    try:
        project.github.close(project.api, project.token, *project.slug, int(arg), CLOSED_FROM)
    except project.github.GitHubError as e:
        raise ValueError(str(e)) from None
