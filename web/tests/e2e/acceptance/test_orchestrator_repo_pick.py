"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard, a project group's run started on one of the
group's projects (ORC-231): the start box's **Repo** pick (WEB-207, WEB-307), its branch pick
(WEB-30), what starting starts (ORC-74), and the orchestrators band (WEB-308, ORC-232); in a real
browser, on the dashboard of web/tests/e2e/conftest.py (`board`: project proj of group work beside
group home, served with the stand-in run.sh and the stand-in polling job, web.json).

The repo's default branch, as the github plugin names it in the project's view (GH-33), is the branch
of the view's `branches` marked `"default": true`."""
import json
import urllib.request

from support.poll import write_whole

# --- helpers, as test_web_sessions.py's ---------------------------------------------------------------

ORCHESTRATING = {
    "lead": {"label": "Lead", "groupSettings": {"work": {"orchestrates": True}}},  # orchestrates work
    "helper": {"label": "Helper", "groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}},
    "coder": {"label": "Coder"},
}


def home(board):
    return board.project.parent / ".config/claude-sandbox"


def project(board, name, group):
    """A project file of the settings directory: `name` in `group`."""
    (home(board) / f"projects/{name}.json").write_text(json.dumps({"group": group, "repo": f"https://github.com/o/{name}.git"}))


def said(board, **changes):
    """What the stand-in polling job says of the projects (web.json), changed; read again within a second."""
    view = json.loads(board.web_json.read_text())
    view.update(changes)
    write_whole(board.web_json, json.dumps(view))


def state(board):
    return json.load(urllib.request.urlopen(board.base + "/api/state"))["sessions"]


def session(**over):
    """A session as /api/state lists one: an ended one of proj unless `over` says otherwise."""
    return {"id": "s-" + (over.get("run_id") or over.get("title") or "x"), "project": "proj", "group": "", "parent": "",
            "kind": "run", "run_id": None, "role": "", "branch": "", "started": 1765000000.0, "exit": 0, "status": None,
            "workspace": None, "plugins": [], "items": [], "title": "", "activity": "", "said": "", "agent": "claude",
            "model": None, "cost": None, "context": None, "waiting": 0, "todos": None, **over}


def listed(board, *extra):
    """The page's /api/state answers list `extra` sessions after the server's own; the page reloaded."""
    def answer(route):
        got = route.fetch()
        body = got.json()
        body["sessions"] = body["sessions"] + [dict(s) for s in extra]
        route.fulfill(response=got, json=body)
    board.route("**/api/state", answer)
    board.reload()
    board.wait_for_selector("a .num")


def opens_tab(page, click):
    with page.context.expect_page() as new:
        click()
    tab = new.value
    tab.wait_for_url(lambda url: url != "about:blank")
    tab.wait_for_load_state()
    return tab


def pick(board, name):
    """What a start box pick shows (Role, Group, Repo, Branch); None where there is no such pick."""
    p = board.query_selector(f".starter .pick[aria-label='{name}']")
    return " ".join(p.inner_text().split()) if p else None


def choose(board, name, text):
    board.click(f".starter .pick[aria-label='{name}']")
    board.click(f".starter .choices [role=option]:has(.name:text-is('{text}'))")


def choices(board, name, part=".name"):
    board.click(f".starter .pick[aria-label='{name}']")
    texts = board.eval_on_selector_all(f".starter .choices [role=option] {part}", "ns => ns.map(n => n.textContent)")
    board.keyboard.press("Escape")
    return texts


def panel(board, name):
    return f".project:has(.head h3:text-matches('^{name}'))"


def roles(board, value=ORCHESTRATING):
    (home(board) / "roles.json").write_text(json.dumps(value))
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Role']")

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
    """WEB-30 (GH-33, GW-42): proj's view lists main, marked its default branch, and feat/a:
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


# --- ORC-74: what starting starts --------------------------------------------------------------------

def test_ORC_74_starting_with_a_project_and_a_branch_picked_starts_the_groups_run_on_them(board):
    """ORC-74, WEB-207, ORC-231: lead, work, Repo proj, branch fix/by-hand: the group's run as lead, on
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
    """ORC-74, ORC-231: lead, work, Repo other, New branch: the group's run as lead on project other,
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
    """ORC-74: lead, work, Repo All: the group's run as lead, of no project."""
    orchestrating(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    repo_pick(board)
    choose(board, "Repo", "All")
    started = start(board)
    assert (started["group"], started["project"], started["role"]) == ("work", "", "lead"), started


# --- WEB-308, ORC-232: the orchestrators band ----------------------------------------------------------

ON_REPO = "lead/20261219-fe0031"


def test_WEB_308_ORC_232_a_group_run_on_a_project_is_in_the_orchestrators_band_with_its_project_and_branch(board):
    """WEB-308, ORC-232: a running run of group work started on proj, on branch lead/20261219-fe0031:
    a window in the orchestrators band, under work, showing proj and that branch; not in running now."""
    (home(board) / "roles.json").write_text(json.dumps(ORCHESTRATING))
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
