"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard (starting a session, running sessions and projects,
plugin-provided project content), › Session chat, › Session start-up, › Side chats, › Layout and
appearance and › Session lifecycle, in a real browser: the dashboard of web/tests/e2e/conftest.py
(`board`, conftest.py), its project proj of group work beside group home, served with the stand-in
run.sh and the stand-in polling job (web.json).

Sessions the dashboard lists that the fixture cannot start (ended ones of a given start time, an
orchestrator's runs) are added to the server's answer of /api/state as the page reads it (`listed`)."""
import json
import subprocess
import urllib.request

from support.browser import RUN
from support.poll import write_whole

OWN = f"claude-code/20261112-{RUN}"  # that run's own branch


# --- helpers --------------------------------------------------------------------------------------

def home(board):
    return board.project.parent / ".config/claude-sandbox"


def project(board, name, group):
    """A project file of the settings directory: `name` in `group` (None: no group named)."""
    (home(board) / f"projects/{name}.json").write_text(json.dumps({**({"group": group} if group else {}),
                                                                    "repo": f"https://github.com/o/{name}.git"}))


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


def chat(board, s, width=1400, context=None):
    """Session `s`'s page in a tab of its own, `width` px wide."""
    tab = (context or board.context).new_page()
    tab.set_viewport_size({"width": width, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("#input")
    return tab


def pick(board, name):
    """What a start box pick shows (Role, Group, Project, Branch); None where there is no such pick."""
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


def git(checkout, *a):
    subprocess.run(["git", "-C", checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


def no_sideways_scroll(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth")


# --- Dashboard: starting a session -----------------------------------------------------------------

def test_WEB_34_a_projects_plus_opens_the_start_box_with_its_group_and_project_picked(board):
    """WEB-34 (WEB-123): a project's + starts nothing: it opens the start box with the project's group
    and the project picked, whatever the start box showed before."""
    project(board, "other", "work")
    project(board, "away", "home")
    board.reload()
    board.wait_for_selector(panel(board, "other"))
    choose(board, "Group", "home")  # the start box elsewhere first
    assert board.text_content(".starter .project") == "away"
    pages = len(board.context.pages)
    board.click(f"{panel(board, 'other')} button[aria-label='New session']")
    board.wait_for_timeout(1000)
    assert len(board.context.pages) == pages and state(board) == [], "the + started a session instead of opening the start box"
    assert pick(board, "Group") == "work"
    assert pick(board, "Project") == "other"


def test_WEB_34_WEB_123_a_project_of_no_defined_group_has_no_plus(board):
    """WEB-34, WEB-123: a project whose group settings.json does not define (WEB-173) has no + button;
    a project of a defined group has one."""
    project(board, "stray", "nowhere")
    board.reload()
    board.wait_for_selector(f"{panel(board, 'stray')} .problem")
    assert board.query_selector(f"{panel(board, 'proj')} button[aria-label='New session']")
    assert board.query_selector(f"{panel(board, 'stray')} button[aria-label='New session']") is None
    assert "stray" not in choices(board, "Project") if pick(board, "Project") else True


def test_WEB_154_WEB_29_one_group_and_one_role_are_named_in_place_of_a_pick(board):
    """WEB-154, WEB-29: one project group, one role: the start box names them where a pick would be;
    several roles: a Role pick, the first of roles.json picked."""
    (home(board) / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (home(board) / "roles.json").write_text(json.dumps({"coder": {"label": "The coder"}}))
    board.reload()
    board.wait_for_selector(".starter .role")
    assert pick(board, "Group") is None and board.text_content(".starter .group") == "work"
    assert pick(board, "Role") is None and board.text_content(".starter .role") == "The coder"
    (home(board) / "roles.json").write_text(json.dumps({"reviewer": {"label": "The reviewer"}, "coder": {"label": "The coder"}}))
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Role']")
    assert pick(board, "Role") == "The reviewer"


def test_WEB_154_several_groups_are_a_pick(board):
    """WEB-154: two project groups (the fixture's work and home): a Group pick offering both."""
    assert choices(board, "Group") == ["work", "home"]


def test_WEB_150_a_branch_is_labelled_with_the_latest_session_started_on_it_or_tied_to_it(board):
    """WEB-150: a branch is labelled with the role and the title of the latest started session of the
    project on it, ended or running, started on it or tied to it by a plugin."""
    (home(board) / "roles.json").write_text(json.dumps({"coder": {"label": "Coder"}, "reviewer": {"label": "Reviewer"}}))
    said(board, branches=[{"branch": "feat/a", "date": "2026-12-01T00:00:00Z"},
                          {"branch": OWN, "date": "2026-12-02T00:00:00Z", "run_id": "fe0001"}])
    listed(board,
           session(run_id="fe0002", branch="feat/a", role="coder", title="Older one", started=1765000000.0),
           session(run_id="fe0003", branch="feat/a", role="reviewer", title="Newer one", started=1765000500.0),
           session(run_id="fe0001", role="coder", title="Tied one", started=1765000100.0))
    board.wait_for_selector(".starter .pick[aria-label='Branch']")
    board.click(".starter .pick[aria-label='Branch']")
    texts = {b: " ".join(board.text_content(f".starter .choices [role=option]:has(.name:text-is('{b}'))").split())
             for b in ("feat/a", OWN)}
    board.keyboard.press("Escape")
    assert "Reviewer" in texts["feat/a"] and "Newer one" in texts["feat/a"] and "Older one" not in texts["feat/a"]
    assert "Coder" in texts[OWN] and "Tied one" in texts[OWN]


# --- WEB-153, WEB-208 removed ---------------------------------------------------------------------

def test_WEB_153_WEB_208_removed_an_ended_session_has_no_continue_on_this_branch(board):
    """WEB-153 and WEB-208 are removed: an ended session whose branch is known offers no "Continue on
    this branch", neither on the dashboard nor in its own tab."""
    said(board, branches=[{"branch": OWN, "run_id": RUN}])
    s = board.resume()
    tab = chat(board, s)
    tab.click("button[aria-label='Stop session']")
    tab.click("[role=alertdialog] button.yes")  # its question, in the page: Stop
    tab.wait_for_selector("text=Session ended")
    board.wait_for_selector("ul.ended button[aria-label='Resume session']")
    board.wait_for_timeout(1500)  # the branch known to the page (the view, every second)
    tab.reload()
    tab.wait_for_selector("text=Session ended")
    tab.wait_for_timeout(1000)
    for page in (board, tab):
        found = page.evaluate("""() => [...document.querySelectorAll('*')].filter(e =>
            /continue on this branch/i.test([e.getAttribute('aria-label'), e.getAttribute('title'),
                                             e.children.length ? '' : e.textContent].join(' '))).length""")
        assert found == 0, f"{page.url} still offers Continue on this branch"


# --- Dashboard: pull requests ---------------------------------------------------------------------

def test_WEB_162_WEB_274_a_pull_request_of_no_run_is_listed_with_start_from_this_branch(board):
    """WEB-162: the open pull request #4 (fix/by-hand, opened by hand: no listed run works on it) is
    listed under its project's pull requests. WEB-274: not on a per-run branch, it has a "Start from
    this branch" button, which starts nothing but opens the start box with group work, project proj
    and, as the branch, a new branch cut from fix/by-hand; started so, the run works on a branch of
    its own, not on fix/by-hand."""
    board.wait_for_selector(f"{panel(board, 'proj')} h4:has-text('Pull requests')")
    board.wait_for_timeout(1500)
    shown = board.inner_text(panel(board, "proj"))
    assert "By hand" in shown, f"#4 (fix/by-hand, no run) is not listed on its project's panel: {shown!r}"
    item = board.locator(f"{panel(board, 'proj')} li:has-text('By hand')")
    start = item.get_by_role("button", name="Start from this branch")
    assert start.count() == 1, "#4 has no Start from this branch button"
    assert board.locator(f"{panel(board, 'proj')} li:has-text(\"Agent's work\")").get_by_role(
        "button", name="Start from this branch").count() == 0  # #3 is on a per-run branch (run abc123's)
    choose(board, "Group", "home")
    pages = len(board.context.pages)
    start.click()
    board.wait_for_timeout(1000)
    assert len(board.context.pages) == pages and state(board) == []
    assert pick(board, "Group") == "work" and board.text_content(".starter .project") == "proj"
    branch = pick(board, "Branch")
    assert "fix/by-hand" in branch and branch != "fix/by-hand", f"the Branch pick shows {branch!r}: not a new branch from fix/by-hand"
    board.fill(".starter textarea", "go")
    opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 1)")
    assert state(board)[0]["branch"] != "fix/by-hand"


def test_WEB_162_a_pull_request_leaves_the_list_once_a_listed_run_works_on_its_branch(board):
    """WEB-162: once a session runs on fix/by-hand (picked as its branch), #4 is no longer listed under
    the project's pull requests (it is on the branch's heading in running now, WEB-163)."""
    choose(board, "Branch", "fix/by-hand")
    board.fill(".starter textarea", "go")
    opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    board.wait_for_selector(".running .branch h4:has-text('fix/by-hand')")
    board.wait_for_selector(".running .branch a.chip:has-text('#4')")
    assert "By hand" not in board.inner_text(".projects")


def test_WEB_161_WEB_163_open_and_merged_pull_requests_on_a_runs_branch_merged_marked(board):
    """WEB-163: while the run runs, an open and a merged pull request on its branch are on the branch's
    heading in running now, the merged one marked Merged, the open one with its CI status. WEB-161:
    once it ended, both are on its row, the merged one marked Merged."""
    view = json.loads(board.web_json.read_text())
    view["branches"] = [{"branch": OWN, "run_id": RUN}]
    view["run_items"] = [
        {"ref": "#8", "title": "Open on it", "url": board.base + "/pr/8", "branch": OWN, "status": "ok", "status_text": "CI: 2 checks passed"},
        {"ref": "#9", "title": "Merged from it", "url": board.base + "/pr/9", "branch": OWN, "status": "done", "note": "Merged",
         "status_text": "Merged"}]
    write_whole(board.web_json, json.dumps(view))
    board.resume()
    heading = ".running .branch"
    board.wait_for_selector(f"{heading} a.chip:has-text('#9')")
    tip = lambda sel: board.get_attribute(sel, "title") + " " + board.inner_text(sel)  # noqa: E731
    assert "Merged" in tip(f"{heading} a.chip:has-text('#9')")
    assert "CI: 2 checks passed" in tip(f"{heading} a.chip:has-text('#8')")
    board.click(".window button[aria-label='Stop session']")
    board.wait_for_selector("ul.ended a.chip:has-text('#9')")
    assert "Merged" in tip("ul.ended a.chip:has-text('#9')")
    assert board.query_selector("ul.ended a.chip:has-text('#8')")


def test_WEB_127_resume_only_while_no_session_of_its_run_runs_and_where_it_has_a_run_id(board):
    """WEB-127: an ended session gets a Resume button where it has a RUN_ID and no session of its run
    is running; none without a RUN_ID, none while its run runs."""
    listed(board, session(run_id="fe0010", title="Ended, its run idle", started=1765000300.0),
           session(run_id=None, title="Ended, no run id", started=1765000200.0))
    row = lambda title: f"ul.ended li:has-text('{title}')"  # noqa: E731
    board.wait_for_selector(row("Ended, no run id"))
    assert board.query_selector(f"{row('Ended, its run idle')} button[aria-label='Resume session']")
    assert board.query_selector(f"{row('Ended, no run id')} button[aria-label='Resume session']") is None
    board.unroute("**/api/state")
    board.resume()  # run abc123 runs: an ended session of it gets no Resume
    listed(board, session(run_id=RUN, id="s-old", title="Ended, its run runs", started=1765000100.0))
    board.wait_for_selector(row("Ended, its run runs"))
    assert board.query_selector(f"{row('Ended, its run runs')} button[aria-label='Resume session']") is None


def test_WEB_169_an_orchestrators_ended_runs_are_listed_by_start_time_latest_first(board):
    """WEB-169: the orchestrators band lists a group's running runs first, then its ended runs, the
    latest started first, whatever order the server lists them in."""
    group = dict(project="", group="work")
    listed(board,
           session(run_id="fe0021", title="Started first", started=1765000100.0, **group),
           session(run_id="fe0023", title="Started last", started=1765000300.0, **group),
           session(run_id="fe0024", title="Running", started=1765000000.0, exit=None, status="idle", **group),
           session(run_id="fe0022", title="Started second", started=1765000200.0, **group))
    board.wait_for_selector(".orchestrators .window >> nth=3")
    titles = [t for w in board.locator(".orchestrators .window").all_inner_texts()
              for t in ("Running", "Started last", "Started second", "Started first") if t in w]
    assert titles == ["Running", "Started last", "Started second", "Started first"]


# --- Session chat --------------------------------------------------------------------------------

def test_WEB_84_WEB_76_a_started_session_is_a_chat_showing_thought_not_what_was_thought(board):
    """WEB-84: the session the web UI starts is a chat. WEB-76: its messages, the answer as markdown,
    a Thought line without what was thought, a line per tool call opening to an edit's diff, a
    command's output, a subagent's own calls."""
    board.fill(".starter textarea", "change main")
    tab = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    tab.wait_for_selector(".turn")
    assert tab.inner_text(".you") == "change main" and tab.locator(".say h2").inner_text() == "What changed"
    assert tab.inner_text(".think") == "Thought"
    assert "look at the code first" not in tab.inner_text("#log")  # what it thought (the stand-in's) is not shown
    tab.click(".tool:has-text('Edit') > summary")
    assert tab.locator(".tool:has-text('Edit') .diff .del").inner_text().strip() == "return 1"
    tab.click(".tool:has-text('Run') > summary")
    assert "3 passed" in tab.inner_text(".tool:has-text('Run') .body")
    tab.click(".tool:has-text('Subagent') > summary")
    assert tab.locator(".tool:has-text('Subagent') .kids .tool").count() == 1


def test_WEB_272_a_session_started_in_a_terminal_shows_how_to_attach_and_its_stop_button(board, tmp_path):
    """WEB-272: a session started in a terminal (as run.sh without --chat starts it: the session
    daemon's terminal session) shows in its tab a notice naming `run.sh --attach <id>`, no
    conversation, and its stop button."""
    import sys
    from support.harness import REPO
    sys.path.insert(0, str(REPO / "src"))
    from services.sandbox.host import client as session_client
    held = session_client.Client(tmp_path / ".local/state/claude-sandbox/sessions", spawn=False)
    started = held.start(argv=["sleep", "600"], cwd=tmp_path, ui="terminal", run_id="fe0030", key=f"{board.project}:fe0030",
                         meta={"project": "proj", "kind": "run", "role": "", "branch": "", "cwd": str(tmp_path)}, size=[24, 80])
    sid = (started.get("session") or started)["id"]
    board.wait_for_selector(".window")
    tab = board.context.new_page()
    tab.goto(f"{board.base}/chat#{sid}")
    tab.wait_for_selector(f"text=run.sh --attach {sid}")
    assert tab.is_visible("button[aria-label='Stop session']")
    assert tab.locator("#log .you, #log .say").count() == 0


def test_WEB_139_an_ended_session_says_session_ended_with_its_exit_status(board):
    """WEB-139: a session that ended with status 3 says Session ended, with its exit status."""
    board.fill(".starter textarea", "exit now")
    tab = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    tab.wait_for_selector(".over:has-text('Session ended')")
    assert "3" in tab.inner_text(".over")


def test_WEB_138_a_running_session_opened_again_has_the_whole_conversation(board):
    """WEB-138: clicking a running session opens it again with the whole conversation."""
    board.fill(".starter textarea", "change main")
    tab = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    tab.wait_for_selector(".turn")
    tab.fill("#input", "and again")
    tab.keyboard.press("Enter")
    tab.wait_for_function("document.querySelectorAll('.turn').length === 2")
    tab.close()
    again = opens_tab(board, lambda: board.click(".window .open"))
    again.wait_for_function("document.querySelectorAll('.turn').length === 2")
    assert again.locator("#log .you").all_inner_texts() == ["change main", "and again"]


def test_WEB_100_on_a_touch_screen_enter_is_a_new_line_and_only_the_button_sends(board):
    """WEB-100: while the main pointer is coarse, Enter in the composer starts a new line; the send
    button sends."""
    s = board.resume()
    touch = board.context.browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 400, "height": 800})
    try:
        tab = chat(board, s, width=400, context=touch)
        assert tab.evaluate("matchMedia('(pointer: coarse)').matches"), "the emulated touch screen is not a coarse pointer"
        tab.wait_for_selector(".say:has-text('An earlier answer.')")
        tab.click("#input")
        tab.keyboard.type("one")
        tab.keyboard.press("Enter")
        tab.keyboard.type("two")
        assert tab.input_value("#input") == "one\ntwo"
        tab.wait_for_timeout(500)
        assert tab.locator("#log .you").count() == 1  # only the resumed run's
        tab.click("#send")
        tab.wait_for_selector(".you:has-text('two')")
        assert tab.locator("#log .you").last.inner_text() == "one\ntwo"
    finally:
        touch.close()


# --- Changed files ---------------------------------------------------------------------------------

def test_WEB_126_WEB_192_the_changed_files_are_a_tree_with_status_counts_and_path_on_hover(board):
    """WEB-126: while the run's container runs, the files it changed since its base, committed or not,
    untracked ones too. WEB-192: a tree of folders, each file by its name with its full path on hover,
    its status A/M/D and +n/−n where above 0."""
    git(board.checkout, "init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    (board.checkout / "gone.py").write_text("x\n")
    git(board.checkout, "add", ".")
    git(board.checkout, "commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    (board.checkout / "gone.py").unlink()
    (board.checkout / "web/src").mkdir(parents=True)
    (board.checkout / "web/src/New.tsx").write_text("x\n")  # untracked
    s = board.resume()
    tab = chat(board, s)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.click("#changes summary:has-text('web')")
    if tab.is_hidden("#changes .file:has-text('New.tsx')"):
        tab.click("#changes summary:has-text('src')")
    rows = {" ".join(t.split()) for t in tab.locator("#changes .file:visible").all_inner_texts()}
    assert rows == {"M app.py +2 −1", "D gone.py −1", "A New.tsx +1"}, rows
    assert tab.get_attribute("#changes .file:has-text('New.tsx')", "title") == "web/src/New.tsx" or \
        tab.locator("#changes .file:has-text('New.tsx') [title='web/src/New.tsx']").count() == 1


def test_WEB_199_WEB_200_the_diff_is_side_by_side_from_1200_px_and_one_column_below(board):
    """WEB-199: at 1200 px wide the diff shows old and new side by side. WEB-200: at 1199 px one
    column, the removed lines above the added ones. The diff is in a tab of its own (WEB-195), whose
    window is resized (WEB-197, the diff's close button over the chat, is gone)."""
    git(board.checkout, "init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git(board.checkout, "add", ".")
    git(board.checkout, "commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\n")
    s = board.resume()
    tab = chat(board, s, width=1200)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    diff = opens_tab(tab, lambda: tab.click("#changes .file:has-text('app.py')"))
    diff.set_viewport_size({"width": 1200, "height": 800})
    diff.wait_for_selector("table.split")
    diff.set_viewport_size({"width": 1199, "height": 800})
    diff.wait_for_selector("table.unified")
    lines = [r.split("\t")[-1].strip() for r in diff.locator("table.unified tr").all_inner_texts()]
    assert lines.index("b") < lines.index("c")


# --- Layout and appearance -------------------------------------------------------------------------

def test_WEB_93_WEB_97_WEB_89_panels_beside_the_chat_from_1200_px_in_tabs_of_their_own_below(board):
    """WEB-93: at 1200 px wide, the changed files and the side chats (WEB-89: the stand-in's bridge,
    claude's, takes them) are panels either side of the chat. WEB-97, WEB-89: at 1199 px, each opens
    in a browser tab of its own from its button in the header (/panel#<id>/left, /panel#<id>/right),
    not over the chat."""
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = chat(board, s, width=1200)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.wait_for_selector("#sidechat .say:has-text('An earlier side answer.')")
    ends = lambda sel: tab.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }")  # noqa: E731
    assert ends("#changes")[1] <= ends("#scroll")[0] and ends("#scroll")[1] <= ends("#sidechat")[0]
    tab.set_viewport_size({"width": 1199, "height": 800})
    tab.wait_for_selector("#sidechat", state="hidden")
    assert tab.is_hidden("#changes")
    with tab.context.expect_page(timeout=10_000) as opened:
        tab.click("header button[aria-label='Side chats']")
    side = opened.value
    side.wait_for_selector("text=An earlier side answer.")
    assert side.url == f"{board.base}/panel#{s['id']}/right", side.url
    assert tab.is_hidden("#sidechat")
    with tab.context.expect_page(timeout=10_000) as opened:
        tab.click("header .files")
    files = opened.value
    files.wait_for_selector(".file:has-text('app.py')")
    assert files.url == f"{board.base}/panel#{s['id']}/left", files.url
    assert tab.is_hidden("#changes")


def test_WEB_95_WEB_273_a_panel_is_put_away_from_its_edge_and_brought_back_from_the_header(board):
    """WEB-95: the tab on a panel's edge puts it away, and so does Enter on its focused edge. WEB-273:
    while away, the chat's header has a button that brings it back."""
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = chat(board, s, width=1400)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    assert tab.is_hidden("header button[aria-label='Show side chats']")
    tab.click("#pane-right button[aria-label='Hide side chats']")
    tab.wait_for_selector("#sidechat", state="hidden")
    tab.click("header button[aria-label='Show side chats']")
    tab.wait_for_selector("#sidechat", state="visible")
    tab.locator("#pane-left [role=separator]").press("Enter")
    tab.wait_for_selector("#changes", state="hidden")
    tab.click("header button[aria-label='Show changed files']")
    tab.wait_for_selector("#changes .file:has-text('app.py')")


def test_WEB_98_WEB_137_the_switch_is_auto_until_set_then_day_or_night_until_auto_again(board):
    """WEB-98: until the user sets it, the switch is on auto and the pages follow the browser.
    WEB-137: day or night holds whatever the browser says, until set back to auto."""
    paper = lambda: board.evaluate("getComputedStyle(document.body).backgroundColor")  # noqa: E731
    assert board.get_attribute(".top .theme button[aria-label='Follow the browser']", "aria-pressed") == "true"
    board.emulate_media(color_scheme="light")
    day = paper()
    board.emulate_media(color_scheme="dark")
    night = paper()
    assert day != night
    board.click(".top .theme button[aria-label='Day']")
    assert paper() == day
    board.click(".top .theme button[aria-label='Night']")
    board.emulate_media(color_scheme="light")
    assert paper() == night
    board.reload()
    board.wait_for_selector(".top .theme")
    assert paper() == night  # kept
    board.click(".top .theme button[aria-label='Follow the browser']")
    assert paper() == day


def test_WEB_99_no_page_scrolls_sideways_at_360_px(board):
    """WEB-99: at 360 px wide (and wider), neither the dashboard nor a session's page scrolls sideways
    as a whole."""
    s = board.resume()
    for width in (360, 600, 1280):
        board.set_viewport_size({"width": width, "height": 800})
        board.wait_for_timeout(200)
        assert no_sideways_scroll(board), f"the dashboard scrolls sideways at {width} px"
        tab = chat(board, s, width=width)
        tab.wait_for_selector(".say:has-text('An earlier answer.')")
        assert no_sideways_scroll(tab), f"the session's page scrolls sideways at {width} px"
        tab.close()


# --- Session lifecycle: a spinner while Stop or Delete runs (WEB-278) ------------------------------

def page_of(board, url, answers, answering):
    """A page of `url` in the board's browser whose questions (in the page, `answering`) are answered
    `answers` in turn (yes once none are left)."""
    page = board.context.new_page()
    answering(page, answers)
    page.goto(url)
    return page


def held(page, s, action):
    """The page's `action` request ("stop": POST …/stop, "delete": DELETE …) of session `s` is held:
    the returned list gets each one, and `.fail()` answers them all with an error."""
    class Hits(list):
        def fail(self):
            for r in self:
                r.fulfill(status=500, json={"error": "held by the test"})
    hits = Hits()
    path = f"**/api/sessions/{s['id']}" + ("/stop" if action == "stop" else "")
    method = "POST" if action == "stop" else "DELETE"

    def hold(route):
        if route.request.method != method:
            return route.continue_()
        hits.append(route)
    page.route(path, hold)
    return hits


SPINNING = """b => { const after = getComputedStyle(b, '::after'), icon = b.querySelector('svg, span, i');
  return after.content !== 'none' && after.content !== 'normal' && after.animationName !== 'none'
    && (!icon || getComputedStyle(icon).visibility === 'hidden'); }"""


def spins(button):
    return button.evaluate(SPINNING)


def the_click_is_ignored(page, button, hits):
    """A second click (in code, past any pointer-events) sends nothing more."""
    button.evaluate("b => b.click()")
    page.wait_for_timeout(500)
    return len(hits) == 1


def check_spinner(page, button, hits, declinable=True):
    """WEB-278 at one button: declined, no spinner; agreed, a spinner and further clicks ignored until
    the request failed; then the icon is back."""
    button.wait_for()
    if declinable:  # the first confirmation is answered no (page_of's answers)
        button.click()
        page.wait_for_timeout(300)
        assert not hits and not spins(button), "declined at its confirmation: no request, no spinner"
    button.click()
    for _ in range(50):
        if hits:
            break
        page.wait_for_timeout(100)
    assert len(hits) == 1
    assert spins(button), "a spinner in place of the button's icon while the request runs"
    assert the_click_is_ignored(page, button, hits), "a further click while it runs sent another request"
    hits.fail()
    for _ in range(50):
        if not spins(button):
            break
        page.wait_for_timeout(100)
    assert not spins(button), "the spinner stays after the request failed"


def test_WEB_278_stop_on_a_sessions_window_spins_and_ignores_clicks_until_done(board, answering):
    """WEB-278: Stop on the session's window on the dashboard."""
    s = board.resume()
    page = page_of(board, board.base, [False], answering)
    hits = held(page, s, "stop")
    check_spinner(page, page.locator(".window button[aria-label='Stop session']"), hits)


DELETE_DIALOG = ":is([role=alertdialog], [role=dialog], dialog[open]):has(:text-is('Delete this session?'))"


def check_delete_spinner(page, button, hits):
    """WEB-278 (WEB-294) at a Delete button: a spinner from the click on, while the offers are fetched
    and the dialog is open, further clicks ignored; Cancel in the dialog takes it away; Close Session
    keeps it until the delete failed."""
    button.wait_for()
    offers = []
    page.route("**/cleanup-offers*", lambda r: r.continue_() if offers else offers.append(r))  # the first one held
    button.click()
    for _ in range(50):
        if offers:
            break
        page.wait_for_timeout(100)
    assert offers, "the offers to tidy up were not fetched (WEB-234)"
    assert spins(button), "no spinner while the offers to tidy up are fetched"
    button.evaluate("b => b.click()")
    page.wait_for_timeout(300)
    assert len(offers) == 1, "a further click while the offers are fetched fetched them again"
    offers[0].continue_()
    dialog = page.locator(DELETE_DIALOG).last
    try:
        dialog.wait_for(state="visible", timeout=10_000)
    except Exception:
        raise AssertionError("no dialog 'Delete this session?' (WEB-294) after the offers were fetched") from None
    assert spins(button), "no spinner while the delete dialog is open"
    button.evaluate("b => b.click()")
    page.wait_for_timeout(300)
    assert page.locator(DELETE_DIALOG).count() == 1 and not hits, "a further click while the dialog is open did something"
    dialog.get_by_role("button", name="Cancel", exact=True).click()
    for _ in range(50):
        if not spins(button):
            break
        page.wait_for_timeout(100)
    assert not spins(button) and not hits, "cancelled in its dialog: no request, the spinner gone"
    button.click()
    page.locator(DELETE_DIALOG).last.get_by_role("button", name="Close Session", exact=True).click()
    for _ in range(50):
        if hits:
            break
        page.wait_for_timeout(100)
    assert len(hits) == 1
    assert spins(button), "a spinner in place of the button's icon while the request runs"
    assert the_click_is_ignored(page, button, hits), "a further click while it runs sent another request"
    hits.fail()
    for _ in range(50):
        if not spins(button):
            break
        page.wait_for_timeout(100)
    assert not spins(button), "the spinner stays after the request failed"


def test_WEB_278_WEB_294_delete_on_a_sessions_window_spins_while_offers_dialog_and_delete_run(board):
    """WEB-278: Delete on the session's window on the dashboard."""
    s = board.resume()
    page = page_of(board, board.base, [], lambda *a: None)
    hits = held(page, s, "delete")
    check_delete_spinner(page, page.locator(".window button[aria-label='Delete session']"), hits)


def test_WEB_278_WEB_294_delete_in_the_ended_sessions_list_spins_while_offers_dialog_and_delete_run(board):
    """WEB-278: Delete on an ended session in the ended sessions list (its dialog too, WEB-294)."""
    s = board.resume()
    urllib.request.urlopen(urllib.request.Request(f"{board.base}/api/sessions/{s['id']}/stop", b"", method="POST"))
    page = page_of(board, board.base, [], lambda *a: None)
    hits = held(page, s, "delete")
    check_delete_spinner(page, page.locator("ul.ended button[aria-label='Delete session']").first, hits)


def test_WEB_278_stop_in_a_sessions_tab_header_spins_and_ignores_clicks_until_done(board, answering):
    """WEB-278: Stop in the header of the session's tab."""
    s = board.resume()
    page = page_of(board, f"{board.base}/chat#{s['id']}", [False], answering)
    page.set_viewport_size({"width": 1400, "height": 800})
    hits = held(page, s, "stop")
    check_spinner(page, page.locator("button[aria-label='Stop session']"), hits)


def test_WEB_278_WEB_294_delete_in_a_sessions_tab_header_spins_while_offers_dialog_and_delete_run(board):
    """WEB-278: Delete in the header of the session's tab."""
    s = board.resume()
    page = page_of(board, f"{board.base}/chat#{s['id']}", [], lambda *a: None)
    page.set_viewport_size({"width": 1400, "height": 800})
    hits = held(page, s, "delete")
    check_delete_spinner(page, page.locator("button[aria-label='Delete session']"), hits)


# --- WEB-123, WEB-207, ORC-74, WEB-181, WEB-183, WEB-292: a role that orchestrates a group --------------

ORCHESTRATING = {
    "lead": {"label": "Lead", "groupSettings": {"work": {"orchestrates": True}}},  # orchestrates work, no plugin switched on
    # the orchestrator plugin switched on for work, but orchestrating no group
    "helper": {"label": "Helper", "groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}},
    "coder": {"label": "Coder"},
}


def roles(board, value=ORCHESTRATING):
    (home(board) / "roles.json").write_text(json.dumps(value))
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Role']")


def test_WEB_207_WEB_292_a_role_that_orchestrates_the_group_has_no_project_pick(board):
    """WEB-207, WEB-292, ORC-222: lead orchestrates work (its `orchestrates`, no orchestrator plugin
    switched on): with lead and work picked, the start box offers no project pick (its Repo pick in its
    place: test_orchestrator_repo_pick.py, with the branch pick it offers only while a project is
    picked there)."""
    roles(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    assert pick(board, "Project") is None and board.query_selector(".starter .project") is None, \
        "the start box offers a project for a role that orchestrates the group"


def test_WEB_123_WEB_292_a_role_with_only_the_orchestrator_plugin_switched_on_starts_the_groups_projects(board):
    """WEB-123, WEB-292, ORC-222: helper has the orchestrator plugin switched on for work but does not
    orchestrate it: the start box offers work's project proj and a branch, as for any other role."""
    roles(board)
    choose(board, "Role", "Helper")
    choose(board, "Group", "work")
    shown = pick(board, "Project") or (board.text_content(".starter .project") if board.query_selector(".starter .project") else None)
    assert shown == "proj", \
        "the start box offers no project to a role that does not orchestrate the group"
    assert pick(board, "Branch") is not None


def test_ORC_74_starting_as_a_role_that_orchestrates_the_group_starts_the_groups_run(board):
    """ORC-74, WEB-207, ORC-222: starting with lead (it orchestrates work) and work picked starts the
    group's run as lead: a session of group work, of no project."""
    roles(board)
    choose(board, "Role", "Lead")
    choose(board, "Group", "work")
    board.fill(".starter textarea", "split it up")
    opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 1)")
    [started] = state(board)
    assert (started["group"], started["project"], started["role"]) == ("work", "", "lead"), started


def resolve(board, role):
    """Resolve on proj's issue #7, as `role` (the item's own role, as github's resolveRole gives it:
    no question asked)."""
    lists = json.loads(board.web_json.read_text())["lists"]
    lists[0]["items"][0]["start"]["role"] = role
    said(board, lists=lists)
    board.wait_for_timeout(1500)
    roles(board)
    board.wait_for_selector(f"{panel(board, 'proj')} :text('A bug')")
    opens_tab(board, lambda: board.click(f"{panel(board, 'proj')} button:text-is('Resolve')"))
    board.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.sessions.length === 1)")
    [started] = state(board)
    return started


def test_WEB_181_WEB_292_resolve_as_a_role_that_orchestrates_the_group_starts_the_groups_run(board):
    """WEB-181, WEB-292, ORC-222, ORC-231: Resolve runs as lead, which orchestrates work (its
    `orchestrates`): it starts a new run of group work as lead on the issue's project proj, with a
    branch of its own (New branch: no existing branch named), not a session on proj."""
    started = resolve(board, "lead")
    assert (started["group"], started["project"], started["role"]) == ("work", "proj", "lead"), started
    assert not started["branch"] or started["branch"].endswith(started["run_id"]), started


def test_WEB_183_WEB_292_resolve_as_a_role_with_only_the_orchestrator_plugin_switched_on_starts_a_session_on_the_project(board):
    """WEB-183, WEB-292, ORC-222: Resolve runs as helper, which has the orchestrator plugin switched on
    for work but does not orchestrate it: it starts a session on proj as helper."""
    started = resolve(board, "helper")
    assert (started["project"], started["role"]) == ("proj", "helper"), started
    assert not started["group"], started
