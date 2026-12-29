"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard, a project group's run started on one of the
group's projects: the start box's **Repo** pick (WEB-207, WEB-307), its branch pick
(WEB-30), what starting starts, the orchestrators band (WEB-308) and the chat's header (WEB-345); in a real
browser, on the dashboard of web/tests/e2e/conftest.py (`board`: project proj of group work beside
group home, served with the stand-in run.sh and the stand-in polling job, web.json).

The repo's default branch, as a forge's plugin names it in the project's view, is the branch
of the view's `branches` marked `"default": true`."""

import json
import re
import urllib.request

from support.browser import choices, choose, opens_tab, state
from support.harness import load

# The dashboard's helpers, test_web_sessions.py's.
sessions = load("web/tests/e2e/acceptance/test_web_sessions.py")
ORCHESTRATING, home, project, said, session, listed, pick, panel, roles = (
    sessions.ORCHESTRATING, sessions.home, sessions.project, sessions.said, sessions.session, sessions.listed, sessions.pick, sessions.panel, sessions.roles)


def orchestrating(board):
    """Roles lead (orchestrates work), helper and coder; group work of projects proj and other, group
    home of project away; the page reloaded with them."""
    project(board, "other", "work")
    project(board, "away", "home")
    roles(board, ORCHESTRATING)
    board.wait_for_selector(panel(board, "other"))


def repo_pick(board):
    """What the Repo pick shows; it must be there."""
    shown = pick(board, "Repo")
    assert shown is not None, "the start box offers no Repo pick for a role that orchestrates the picked group"
    return shown


def start(board, task="split it up"):
    board.fill(".starter textarea", task)
    opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 1)")
    [started] = state(board)
    return started


# --- WEB-207: the Repo pick, and the branch pick only while a project is picked in it -----------------

def test_WEB_207_a_role_that_orchestrates_the_group_has_a_repo_pick_of_all_and_the_groups_projects(board):
    """WEB-207: lead orchestrates work: with lead and work picked, the start box offers no project pick
    but a Repo pick of All and each of work's projects (proj, other), none of another group's (away)."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    assert pick(board, "Project") is None, "the start box still offers the project pick beside the Repo pick"
    offered = choices(board, "Repo")
    assert offered[:1] == ["All"], f"the Repo pick's first choice is not All: {offered}"
    assert sorted(offered[1:]) == ["other", "proj"], f"the Repo pick does not offer exactly work's projects: {offered}"


def test_WEB_207_the_branch_pick_is_offered_only_while_a_project_is_picked_in_the_repo_pick(board):
    """WEB-207: Repo All: no branch pick; Repo proj: WEB-30's branch pick for proj (New branch, and
    proj's branches such as fix/by-hand); Repo All again: no branch pick."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "All")
    assert pick(board, "Branch") is None, "a branch pick is offered with Repo All"
    choose(board, "Repo", "proj")
    assert pick(board, "Branch") is not None, "no branch pick is offered with a project picked in the Repo pick"
    offered = listing(board, "fix/by-hand")
    assert "New branch" in offered and "fix/by-hand" in offered, offered
    choose(board, "Repo", "All")
    assert pick(board, "Branch") is None, "the branch pick stays once All is picked again"


# --- WEB-307: the Repo pick takes the project picked before ----------------------------------------

def test_WEB_307_picking_an_orchestrating_role_takes_the_project_picked_before_into_the_repo_pick(board):
    """WEB-307: other's + (WEB-34) picks group work and project other; picking lead (it orchestrates
    work) then shows other in the Repo pick, not All."""
    orchestrating(board)
    board.click(f"{panel(board, 'other')} button[aria-label='New session']")
    board.wait_for_timeout(500)
    choose(board, "Role", "Lead")
    assert repo_pick(board) == "other", f"the Repo pick shows {pick(board, 'Repo')!r}, not the project picked before"


def test_WEB_307_with_no_project_picked_before_the_repo_pick_is_all(board):
    """WEB-307: group home picked, then lead, then group work (no project picked in work): the Repo
    pick shows All."""
    orchestrating(board)
    choose(board, "Group", "home")
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    assert repo_pick(board) == "All"


# --- WEB-30: the repo's default branch is never offered ----------------------------------------------

def listing(board, branch, within=15):
    """The branch pick's choices, once they list `branch` (the view read again), or as they are then."""
    for _ in range(within * 2):
        offered = choices(board, "Branch")
        if branch in offered:
            break
        board.wait_for_timeout(500)
    return offered


def test_WEB_30_GH_33_the_repos_default_branch_is_not_offered_in_the_branch_pick(board):
    """WEB-30: proj's view lists main, marked its default branch, and feat/a:
    the branch pick offers New branch and feat/a, never main."""
    said(board, branches=[{"branch": "main", "date": "2026-12-03T00:00:00Z", "default": True},
                          {"branch": "feat/a", "date": "2026-12-02T00:00:00Z"}])
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Branch']")
    offered = listing(board, "feat/a")
    assert "feat/a" in offered and "New branch" in offered, offered
    assert "main" not in offered, f"the repo's default branch main is offered: {offered}"


def test_WEB_30_WEB_207_the_repos_default_branch_is_not_offered_with_a_project_in_the_repo_pick(board):
    """WEB-30, WEB-207: lead and work picked, proj in the Repo pick: its branch pick offers feat/a but
    not proj's default branch main."""
    said(board, branches=[{"branch": "main", "date": "2026-12-03T00:00:00Z", "default": True},
                          {"branch": "feat/a", "date": "2026-12-02T00:00:00Z"}])
    board.wait_for_timeout(1500)
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "proj")
    offered = listing(board, "feat/a")
    assert "feat/a" in offered and "main" not in offered, offered


# --- what starting starts --------------------------------------------------------------------

def test_ORC_74_starting_with_a_project_and_a_branch_picked_starts_the_groups_run_on_them(board):
    """WEB-207: lead, work, Repo proj, branch fix/by-hand: the group's run as lead, on
    project proj and branch fix/by-hand."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "proj")
    choose(board, "Branch", "fix/by-hand")
    started = start(board)
    assert (started["group"], started["project"], started["role"], started["branch"]) == \
        ("work", "proj", "lead", "fix/by-hand"), started


def test_ORC_74_starting_with_a_project_and_new_branch_starts_the_groups_run_on_the_project(board):
    """lead, work, Repo other, New branch: the group's run as lead on project other,
    on a branch of its own (no existing branch named)."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "other")
    started = start(board)
    assert (started["group"], started["project"], started["role"]) == ("work", "other", "lead"), started
    assert not started["branch"] or started["branch"].endswith(started["run_id"]), started


def test_ORC_74_starting_with_all_picked_starts_the_groups_run_on_no_project(board):
    """lead, work, Repo All: the group's run as lead, of no project."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "All")
    started = start(board)
    assert (started["group"], started["project"], started["role"]) == ("work", "", "lead"), started


# --- WEB-308: the orchestrators band ----------------------------------------------------------

ON_REPO = "lead/20261219-fe0031"


def test_WEB_308_ORC_232_a_group_run_on_a_project_is_in_the_orchestrators_band_with_its_project_and_branch(board):
    """WEB-308: a running run of group work started on proj, on branch lead/20261219-fe0031:
    a window in the orchestrators band, under work, showing proj and that branch; not in running now."""
    roles(board, ORCHESTRATING)
    listed(board, session(run_id="fe0031", group="work", project="proj", role="lead", branch=ON_REPO,
                          title="Orchestrating on proj", exit=None, status="idle"))
    board.wait_for_selector(".window:has-text('Orchestrating on proj')")
    window = board.query_selector(".orchestrators .window:has-text('Orchestrating on proj')")
    assert window is not None, "the group's run on proj is not in the orchestrators band"
    shown = window.inner_text()
    assert "proj" in shown.replace("Orchestrating on proj", ""), f"its window does not name project proj: {shown!r}"
    assert ON_REPO in shown, f"its window does not show its branch {ON_REPO}: {shown!r}"
    assert board.query_selector(".running :text('Orchestrating on proj')") is None, \
        "the group's run on proj is listed in running now"


# --- WEB-345: the chat's header ---------------------------------------------------------------

def started_chat(board, repo, branch=None):
    """The group's run started as lead of work on `repo` (and `branch`): its session as /api/state lists it, and
    what its chat's header says of whose it is, but its title, once it names the run."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", repo)
    if branch:
        choose(board, "Branch", branch)
    started = start(board)
    tab = next(p for p in board.context.pages if p.url.endswith(f"/chat#{started['id']}"))
    tab.wait_for_selector(f"header .who:has-text('{started['run_id']}')")
    tab.wait_for_selector(f"header .who:has-text('{board.agent}')")  # the agent has spoken: the header is whole
    return started, tab.eval_on_selector("header .who", "w => [...w.children].filter(e => e.localName !== 'b').map(e => e.innerText).join(' ')")


def test_WEB_345_the_chats_header_of_a_group_run_on_a_project_names_the_group_the_project_and_the_branch(board):
    """WEB-345: the run of group work started on proj, on its branch fix/by-hand: its chat's header shows the
    group's name, and beside it the project's and the branch."""
    started, said_there = started_chat(board, "proj", "fix/by-hand")
    assert (started["group"], started["project"], started["branch"]) == ("work", "proj", "fix/by-hand"), started
    assert re.search(r"\bwork\b", said_there), f"the header does not name the project group: {said_there!r}"
    assert re.search(r"\bproj\b", said_there), f"the header does not name project proj: {said_there!r}"
    assert "fix/by-hand" in said_there, f"the header does not name the run's branch: {said_there!r}"


def test_WEB_345_the_chats_header_names_the_branch_of_its_own_that_a_group_run_works_on(board, recorded):
    """WEB-345: the run of group work on proj, on a branch of its own (New branch; RUN_BRANCH, as its record
    keeps it), resumed: its chat's header shows group, project and that branch."""
    kept = recorded("e00345", "--group", "work", "--project", "proj", "--role", "lead")
    asked = urllib.request.Request(board.base + "/api/sessions", json.dumps(
        {"group": "work", "project": "proj", "role": "lead", "kind": "resume", "run_id": "e00345"}).encode(), {"Content-Type": "application/json"})
    resumed = json.load(urllib.request.urlopen(asked))
    tab = sessions.chat(board, resumed)
    tab.wait_for_selector("header .who:has-text('e00345')")
    said_there = tab.inner_text("header .who")
    own = kept["works_on"]
    assert own.endswith("-e00345"), f"the run works on no branch of its own: {kept}"
    assert re.search(r"\bwork\b", said_there) and re.search(r"\bproj\b", said_there), said_there
    assert own in said_there, f"the header does not name the run's branch {own}: {said_there!r}"


def test_WEB_345_the_chats_header_names_a_new_runs_branch_once_its_record_says_it(board):
    """WEB-345: the run of group work just started on proj with New branch: the branch it works on is known once
    the run has kept its record (SET-82), with its chat open already, whose header then shows it, not
    reloaded."""
    started, _ = started_chat(board, "proj")
    own = f"an-agent/20261229-{started['run_id']}"
    board.record(started["run_id"], branch=own, works_on=own, group="work", role="lead", on={"project": "proj", "branch": ""})
    tab = next(p for p in board.context.pages if p.url.endswith(f"/chat#{started['id']}"))
    for _ in range(150):
        said_there = tab.inner_text("header .who")
        if own in said_there:
            break
        tab.wait_for_timeout(100)
    assert own in said_there, f"15 s after its record was kept, the header does not name the run's branch {own}: {said_there!r}"
    assert re.search(r"\bwork\b", said_there) and re.search(r"\bproj\b", said_there), said_there


def test_WEB_345_the_chats_header_of_a_group_run_on_no_project_names_the_group_alone(board):
    """WEB-345: the run of group work started on All: its chat's header shows the group's name, no project's
    (neither proj nor other) and no branch."""
    started, said_there = started_chat(board, "All")
    assert (started["group"], started["project"]) == ("work", ""), started
    assert re.search(r"\bwork\b", said_there), f"the header does not name the project group: {said_there!r}"
    assert not re.search(r"\b(proj|other)\b", said_there), f"the header names a project: {said_there!r}"
    assert not re.search(r"\S/\S", said_there), f"the header names a branch: {said_there!r}"
