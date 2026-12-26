"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard, a pull request's run found from the runs' records
(WEB-44, WEB-127, WEB-150, WEB-161..WEB-163, WEB-168, GH-16), a pull request's Resume going to the top
orchestrator run (WEB-312..WEB-315) and "Continue on this branch" (WEB-316), in a real browser: the
dashboard of web/tests/e2e/conftest.py (`board`), served with the stand-in run.sh and the stand-in
polling job (web.json).

The runs' records are those run.sh itself keeps (SET-82, SET-83, SET-87): `recorded` (conftest.py)
runs the real driver interface on a machine of its own with the board's settings and puts the record
it kept on the board's machine, as a run started there (and since ended, or kept after its last
session was deleted, SVC-54) leaves it. A pull request, as the github plugin lists it, names its head
branch and no run (the plugins' tie filter is gone, PLG-67)."""
import json
import urllib.request

from support.browser import opens_tab
from support.poll import write_whole

PRS = "Pull requests"


# --- helpers --------------------------------------------------------------------------------------

def panel(name):
    return f".project:has(.head h3:text-matches('^{name}'))"


def pull(n, branch, title, status="ok", **more):
    """Pull request #n, open (CI passing) unless `status` says "done" (merged), on head `branch`."""
    done = status == "done"
    return {"ref": f"#{n}", "title": title, "url": f"https://example.test/pr/{n}", "branch": branch,
            **({} if done else {"section": PRS}), "status": status,
            "status_text": "Merged" if done else "CI: 2 checks passed", **({"note": "Merged"} if done else {}), **more}


def view(board, *pulls, branches=()):
    """The project's view (every project's, as the stand-in polling job answers): these pull requests
    alone, and these branches of the remote."""
    said = json.loads(board.web_json.read_text())
    said["run_items"] = list(pulls)
    said["branches"] = [{"branch": b, "date": "2026-12-01T00:00:00Z"} for b in branches]
    write_whole(board.web_json, json.dumps(said))
    refs = sorted(p["ref"] for p in pulls)
    for _ in range(150):  # the server has it from the polling service
        got = json.load(urllib.request.urlopen(board.base + "/api/projects/proj"))
        if sorted(i.get("ref") for i in got.get("run_items") or []) == refs:
            return
        board.wait_for_timeout(100)
    raise AssertionError(f"the project's view never listed {refs}")


def shown(board):
    """The page, reloaded, once the view with the latest pull requests is in."""
    board.reload()
    # Every project's view, each asked for on its own once the state is in; then drawn
    board.wait_for_function("() => { const d = window.dashboard; return d && d.state.projects.length && d.state.projects.every(p => d.plugins[p]); }")
    board.evaluate("() => new Promise(done => requestAnimationFrame(() => setTimeout(done, 100)))")


def item(board, title, project="proj"):
    return board.locator(f"{panel(project)} li:has-text('{title}')")


def button(board, title, name, project="proj"):
    return item(board, title, project).get_by_role("button", name=name, exact=True)


def state(board):
    return json.load(urllib.request.urlopen(board.base + "/api/state"))["sessions"]


def start(board, **body):
    """A session started through the server's API, as the page's buttons start one."""
    req = urllib.request.Request(board.base + "/api/sessions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))


def stop(board, s):
    urllib.request.urlopen(urllib.request.Request(f"{board.base}/api/sessions/{s['id']}/stop", b"", method="POST"))
    for _ in range(100):
        if next(x for x in state(board) if x["id"] == s["id"])["exit"] is not None:
            return
        board.wait_for_timeout(100)
    raise AssertionError(f"session {s['id']} did not end")


def started(board, within=10):
    """The sessions listed, once there is one."""
    for _ in range(within * 10):
        if found := state(board):
            return found
        board.wait_for_timeout(100)
    return []


def click_resume(board, title):
    found = button(board, title, "Resume")
    assert found.count() == 1, f"WEB-44: the pull request {title!r} has no Resume button: {item(board, title).inner_text()!r}"
    found.click()


# --- WEB-44, WEB-162: a pull request of a recorded run gets Resume --------------------------------------

def test_WEB_44_WEB_162_an_open_pull_request_on_the_branch_a_recorded_run_works_on_gets_resume(board, recorded):
    """WEB-44, WEB-162: run c00001 of proj worked on feat/rec (its record keeps it, SET-82), and no
    session of it is listed (it ended and was deleted, kept as SVC-54 says): its open pull request #21
    on feat/rec is listed under proj's pull requests, with a Resume button and no "Continue on this
    branch"; #22 on feat/away, the branch a run works on in project other, gets no Resume in proj."""
    recorded("c00001", "--project", "proj", "--role", "coder", "--branch", "feat/rec")
    recorded("c00002", "--project", "other", "--role", "coder", "--branch", "feat/away")
    view(board, pull(21, "feat/rec", "Recorded work"), pull(22, "feat/away", "Away branch"))
    shown(board)
    assert item(board, "Recorded work").count() == 1, f"WEB-162: #21 is not under proj's pull requests: {board.inner_text(panel('proj'))!r}"
    assert button(board, "Recorded work", "Resume").count() == 1, \
        f"WEB-44: #21 (feat/rec, run c00001's record) has no Resume: {item(board, 'Recorded work').inner_text()!r}"
    assert button(board, "Recorded work", "Continue on this branch").count() == 0
    assert button(board, "Away branch", "Resume").count() == 0, \
        "WEB-44: #22's branch is worked on by a run of project other, not of proj: no Resume in proj"


# --- WEB-312, WEB-313: Resume resumes the top orchestrator run ------------------------------------------

def test_WEB_312_resume_of_a_pull_request_of_a_run_with_no_parent_resumes_that_run(board, recorded):
    """WEB-312: run c00011 (no parent) works on feat/solo; #23's Resume resumes run c00011
    (`run.sh --resume c00011`, a session of kind resume of that run)."""
    recorded("c00011", "--project", "proj", "--role", "coder", "--branch", "feat/solo")
    view(board, pull(23, "feat/solo", "Solo work"))
    shown(board)
    click_resume(board, "Solo work")
    found = started(board)
    assert [(s["run_id"], s["kind"]) for s in found] == [("c00011", "resume")], found


def test_WEB_312_resume_of_a_child_runs_pull_request_resumes_its_top_orchestrator_run(board, recorded):
    """WEB-312: orchestrator run e00001 (group work, role lead) started run e00002 (proj, coder, its
    parent e00001, SET-83) on feat/child; #31 on feat/child: its Resume resumes the top orchestrator
    run e00001, the group's run, not e00002."""
    recorded("e00001", "--group", "work", "--role", "lead")
    recorded("e00002", "--project", "proj", "--role", "coder", "--branch", "feat/child", "--parent", "e00001")
    view(board, pull(31, "feat/child", "Child work"))
    shown(board)
    click_resume(board, "Child work")
    found = started(board)
    assert [(s["run_id"], s["kind"]) for s in found] == [("e00001", "resume")], \
        f"WEB-312: Resume of e00002's pull request resumed {[(s['run_id'], s['kind']) for s in found]}, not its top run e00001"
    assert found[0].get("group") == "work", found[0]


def test_WEB_313_a_parent_with_no_record_any_more_resumes_the_last_run_on_the_way_up_that_has_one(board, recorded):
    """WEB-313: e10001 (lead) started e10002 (reviewer), which started e10003 (coder, feat/leaf);
    e10001's record is no longer on this machine: #32's Resume resumes e10002. e10004 (coder,
    feat/orphan), whose own parent e10001 has no record: #33's Resume resumes e10004 itself."""
    recorded("e10001", "--group", "work", "--role", "lead", keep=False)
    recorded("e10002", "--project", "proj", "--role", "reviewer", "--branch", "feat/mid", "--parent", "e10001")
    recorded("e10003", "--project", "proj", "--role", "coder", "--branch", "feat/leaf", "--parent", "e10002")
    recorded("e10004", "--project", "proj", "--role", "coder", "--branch", "feat/orphan", "--parent", "e10001")
    view(board, pull(32, "feat/leaf", "Leaf work"), pull(33, "feat/orphan", "Orphan work"))
    shown(board)
    click_resume(board, "Leaf work")
    found = started(board)
    assert [s["run_id"] for s in found] == ["e10002"], f"WEB-313: #32's Resume resumed {[s['run_id'] for s in found]}, not e10002"
    shown(board)
    click_resume(board, "Orphan work")
    for _ in range(100):
        if len(state(board)) > 1:
            break
        board.wait_for_timeout(100)
    assert sorted(s["run_id"] for s in state(board)) == ["e10002", "e10004"], state(board)


# --- WEB-314: several records match: the run last started or resumed --------------------------------

def test_WEB_314_of_several_runs_on_the_branch_resume_is_for_the_one_last_started_or_resumed(board, recorded):
    """WEB-314 (SET-87): runs f00001, then f00002, both on feat/twice in proj; then f00001 resumed
    (run.sh --resume): #41's Resume resumes f00001, the run last started or resumed."""
    recorded("f00001", "--project", "proj", "--role", "coder", "--branch", "feat/twice")
    recorded("f00002", "--project", "proj", "--role", "coder", "--branch", "feat/twice")
    recorded("f00001", "--project", "proj", "--resume", "f00001", "--branch", "feat/twice")
    view(board, pull(41, "feat/twice", "Twice worked"))
    shown(board)
    click_resume(board, "Twice worked")
    found = started(board)
    assert [s["run_id"] for s in found] == ["f00001"], f"WEB-314: Resume resumed {[s['run_id'] for s in found]}, not f00001"


# --- WEB-315: the run to resume already runs: its chat --------------------------------------------------

def test_WEB_315_resume_of_a_run_that_has_a_running_session_opens_its_chat(board, recorded):
    """WEB-315: run 0a0002 (no session listed) works on feat/live2; its top orchestrator run 0a0003
    has a running session: #42's Resume opens that session's chat and starts no other session."""
    recorded("0a0003", "--group", "work", "--role", "lead")
    recorded("0a0002", "--project", "proj", "--role", "coder", "--branch", "feat/live2", "--parent", "0a0003")
    s = start(board, group="work", kind="resume", run_id="0a0003", role="lead")
    board.wait_for_selector(".orchestrators .window")
    view(board, pull(42, "feat/live2", "Live work"))
    shown(board)
    tab = opens_tab(board, lambda: click_resume(board, "Live work"))
    assert tab.url.endswith(f"#{s['id']}"), f"WEB-315: Resume opened {tab.url}, not session {s['id']}'s chat"
    board.wait_for_timeout(1000)
    assert [x["id"] for x in state(board)] == [s["id"]], f"WEB-315: another session was started: {state(board)}"


# --- WEB-316: no record of the branch's run: Continue on this branch ------------------------------------

def test_WEB_316_a_pull_request_of_no_recorded_run_gets_continue_on_this_branch_working_on_that_branch(board, recorded):
    """WEB-316: #51 on feat/none, which no run whose record this machine keeps works on (it ran on
    another machine): a "Continue on this branch" button and no Resume; it starts nothing but opens
    the start box with group work, project proj and, as the branch, feat/none itself (not a new
    branch cut from it); the session started from it works on feat/none."""
    view(board, pull(51, "feat/none", "Elsewhere work"), branches=["feat/none"])
    shown(board)
    assert button(board, "Elsewhere work", "Resume").count() == 0
    go = button(board, "Elsewhere work", "Continue on this branch")
    assert go.count() == 1, f"WEB-316: #51 has no Continue on this branch: {item(board, 'Elsewhere work').inner_text()!r}"
    board.click(".starter .pick[aria-label='Group']")
    board.click(".starter .choices [role=option]:has(.name:text-is('home'))")  # the start box elsewhere first
    pages = len(board.context.pages)
    go.click()
    board.wait_for_timeout(1000)
    assert len(board.context.pages) == pages and state(board) == [], "Continue on this branch started a session"
    group = board.query_selector(".starter .pick[aria-label='Group']")
    assert (" ".join(group.inner_text().split()) if group else board.text_content(".starter .group")) == "work"
    assert board.text_content(".starter .project") == "proj"
    branch = " ".join(board.inner_text(".starter .pick[aria-label='Branch']").split())
    assert branch.startswith("feat/none") and "new" not in branch.lower(), \
        f"WEB-316: the Branch pick shows {branch!r}, not the pull request's branch feat/none itself"
    board.fill(".starter textarea", "go on")
    opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    assert [s["branch"] for s in started(board)] == ["feat/none"], state(board)


def test_WEB_316_a_record_of_another_project_or_of_no_own_branch_name_gives_continue_not_resume(board, recorded):
    """WEB-316: #52 on feat/side, which only a run of project other works on (its record), and #53 on
    feat/legacy, which only run d00001 works on, created before runs kept their own branch name (its
    record keeps the project and branch a project group's run was started on, ORC-235, SET-86, and no
    own branch name, SET-81): each gets Continue on this branch, and no Resume (WEB-44)."""
    recorded("d00002", "--project", "other", "--role", "coder", "--branch", "feat/side")
    legacy = board.project.parent / ".local/state/claude-sandbox/runs/d00001.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    # As run.sh kept a project group's run on a project before runs kept their own branch name.
    legacy.write_text(json.dumps({"agent": "claude", "profile": "p", "model": "", "effort": "", "created": "20261101",
                                  "on": {"project": "proj", "branch": "feat/legacy"}}))
    view(board, pull(52, "feat/side", "Side work"), pull(53, "feat/legacy", "Legacy work"))
    shown(board)
    for title in ("Side work", "Legacy work"):
        assert button(board, title, "Resume").count() == 0, f"WEB-44: {title} has a Resume"
        assert button(board, title, "Continue on this branch").count() == 1, \
            f"WEB-316: {title} has no Continue on this branch: {item(board, title).inner_text()!r}"


# --- WEB-161, WEB-162, WEB-163: a pull request on the row or heading of its run ------------------------

def test_WEB_161_WEB_162_pull_requests_on_an_ended_runs_branch_are_on_its_row_not_under_the_project(board, recorded):
    """WEB-161: run 0b0001's record keeps feat/ended (SET-82); its session ended: the open #61 and the
    merged #62 on feat/ended are on its row, #62 marked Merged. WEB-162: #61 is not under proj's pull
    requests while the run is listed."""
    recorded("0b0001", "--project", "proj", "--role", "coder", "--branch", "feat/ended")
    view(board, pull(61, "feat/ended", "Open on ended"), pull(62, "feat/ended", "Merged on ended", status="done"))
    s = start(board, project="proj", kind="resume", run_id="0b0001")
    board.wait_for_selector(".window")
    stop(board, s)
    shown(board)
    row = "ul.ended li"
    board.wait_for_selector(row)
    try:
        board.wait_for_selector(f"{row} a.chip:has-text('#62')", timeout=5000)
    except Exception:
        raise AssertionError(f"WEB-161: the merged #62 (feat/ended) is not on run 0b0001's row: {board.inner_text(row)!r}") from None
    assert board.query_selector(f"{row} a.chip:has-text('#61')"), f"WEB-161: #61 is not on the row: {board.inner_text(row)!r}"
    chip = f"{row} a.chip:has-text('#62')"
    assert "Merged" in (board.get_attribute(chip, "title") or "") + board.inner_text(chip)
    assert button(board, "Open on ended", "Resume").count() == 0 and item(board, "Open on ended").count() == 0, \
        "WEB-162: #61 is still under proj's pull requests while run 0b0001 is listed"


def test_WEB_163_WEB_162_pull_requests_on_a_running_sessions_recorded_branch_are_on_its_heading(board, recorded):
    """WEB-163: run 0c0001's record keeps feat/running; resumed (given no branch), it runs: the open
    #71 with its CI status and the merged #72, marked Merged, are on feat/running's heading in running
    now. WEB-162: #71 is not under proj's pull requests."""
    recorded("0c0001", "--project", "proj", "--role", "coder", "--branch", "feat/running")
    view(board, pull(71, "feat/running", "Open on running"), pull(72, "feat/running", "Merged on running", status="done"))
    start(board, project="proj", kind="resume", run_id="0c0001")
    board.wait_for_selector(".window")
    shown(board)
    heading = ".running .branch:has(h4:has-text('feat/running'))"
    try:
        board.wait_for_selector(f"{heading} a.chip:has-text('#72')", timeout=5000)
    except Exception:
        raise AssertionError("WEB-163: feat/running's heading in running now has no #72: "
                             f"{board.inner_text('.running') if board.query_selector('.running') else 'no running now'!r}") from None
    tip = lambda sel: (board.get_attribute(sel, "title") or "") + " " + board.inner_text(sel)  # noqa: E731
    assert "Merged" in tip(f"{heading} a.chip:has-text('#72')")
    assert "CI: 2 checks passed" in tip(f"{heading} a.chip:has-text('#71')")
    # proj's panel alone: the stand-in polling job gives every project the same view.
    assert "Open on running" not in board.inner_text(panel("proj")),"WEB-162: #71 is still under proj's pull requests"


# --- WEB-150: a branch labelled with the session working on it ---------------------------------------

def test_WEB_150_a_branch_is_labelled_with_the_role_of_the_latest_session_whose_record_works_on_it(board, recorded):
    """WEB-150: run 0d0011 (role reviewer) works on feat/label, as its record keeps it; its session,
    resumed and ended: the start box's Branch pick labels feat/label with Reviewer."""
    recorded("0d0011", "--project", "proj", "--role", "reviewer", "--branch", "feat/label")
    view(board, branches=["feat/label"])
    s = start(board, project="proj", kind="resume", run_id="0d0011", role="reviewer")
    board.wait_for_selector(".window")
    stop(board, s)
    shown(board)
    board.click(".starter .pick[aria-label='Branch']")
    option = ".starter .choices [role=option]:has(.name:text-is('feat/label'))"
    board.wait_for_selector(option)
    text = " ".join(board.text_content(option).split())
    board.keyboard.press("Escape")
    assert "Reviewer" in text, f"WEB-150: feat/label is labelled {text!r}, not with run 0d0011's session's role"


# --- WEB-127, WEB-168: Resume only of a run whose record keeps its own branch name ----------------------

def test_WEB_127_an_ended_session_gets_resume_only_where_its_runs_record_keeps_its_own_branch_name(board, recorded):
    """WEB-127: a session of a run whose record this machine does not keep (the stand-in run.sh keeps
    none) ended: no Resume, though it has a RUN_ID; a session of run 0e0001, whose record keeps its own
    branch name, ended: Resume."""
    fresh = start(board, project="proj", kind="run")
    board.wait_for_selector(".window")
    stop(board, fresh)
    shown(board)
    board.wait_for_selector("ul.ended li")
    assert fresh.get("run_id") or next(x for x in state(board) if x["id"] == fresh["id"]).get("run_id")
    assert board.locator("ul.ended button[aria-label='Resume session']").count() == 0, \
        "WEB-127: an ended session of a run with no record has a Resume"
    recorded("0e0001", "--project", "proj", "--role", "coder")
    kept = start(board, project="proj", kind="resume", run_id="0e0001")
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 2)")
    stop(board, kept)
    shown(board)
    board.wait_for_selector("ul.ended li >> nth=1")
    assert board.locator("ul.ended button[aria-label='Resume session']").count() == 1


def test_WEB_168_an_ended_orchestrator_run_gets_resume_only_where_its_record_keeps_its_own_branch_name(board, recorded):
    """WEB-168: in the orchestrators band, an ended run of group work whose record this machine does
    not keep: greyed out, no Resume; ended run 0f0001 of the group, whose record keeps its own branch
    name: Resume in place of the stop button."""
    fresh = start(board, group="work", kind="run", role="lead")
    board.wait_for_selector(".orchestrators .window")
    stop(board, fresh)
    shown(board)
    board.wait_for_selector(".orchestrators .window.ended")
    assert board.locator(".orchestrators .window.ended button[aria-label='Resume session']").count() == 0, \
        "WEB-168: an ended orchestrator run with no record has a Resume"
    recorded("0f0001", "--group", "work", "--role", "lead")
    kept = start(board, group="work", kind="resume", run_id="0f0001", role="lead")
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 2)")
    stop(board, kept)
    shown(board)
    board.wait_for_selector(".orchestrators .window.ended >> nth=1")
    assert board.locator(".orchestrators .window.ended button[aria-label='Resume session']").count() == 1


# --- GH-16: the delete dialog offers to close the pull request of the run's branch -----------------------

def test_GH_16_deleting_the_last_session_of_a_run_offers_to_close_the_open_pull_request_on_its_recorded_branch(board, recorded):
    """GH-16: run 0a0101's record keeps feat/close in proj; the github plugin lists open #81 on
    feat/close (naming no run) with its offer: deleting the run's last session offers **Close session
    and PR**."""
    recorded("0a0101", "--project", "proj", "--role", "coder", "--branch", "feat/close")
    view(board, pull(81, "feat/close", "To close", on_delete={"plugin": "github", "action": "close-pr", "arg": "81",
                                                              "option": "Close session and PR"}))
    start(board, project="proj", kind="resume", run_id="0a0101")
    board.wait_for_selector(".window")
    p = board.context.new_page()  # a page of its own: the board's answers the delete dialog itself
    p.goto(board.base)
    p.wait_for_selector(".window")
    p.wait_for_timeout(1500)
    p.click(".window button[aria-label='Delete session']")
    dialog = p.locator(":is([role=alertdialog], [role=dialog], dialog[open]):has(:text-is('Delete this session?'))").last
    dialog.wait_for(state="visible", timeout=10_000)
    options = [" ".join(t.split()) for t in dialog.locator("button:visible").all_inner_texts()]
    assert "Close session and PR" in options, f"GH-16: the delete dialog offers {options}"
    dialog.get_by_role("button", name="Cancel", exact=True).click()
