"""The web UI (web: the dashboard and a session's chat) in a real browser: the
dashboard, a session's chat from its first moment, tabs, closing, favicons, CI marks, day and night.

The server runs from a copy of drivers/web with the built pages (web/dist, built first when
it is missing or older than its sources: see tests/support/web.py's build_ui), next to a stand-in run.sh
(tests/stubs/chat_run.py): a session is a sandbox that boots and then an agent behind a chat bridge,
whose turn depends on what it is asked ("ask", "long", …). The project's view is the polling
service's, which the server starts as it would, with a stand-in for the driver interface's jobs
(tests/stubs/poll_job.py): its one source answers the JSON below (what the plugins would describe,
tested on their own in plugins/github/tests/unit/test_github.py) every second, and an action is
logged to `actions`.
`docker` is DOCKER below. Skipped without Playwright (pip install playwright, then
`python -m playwright install chromium`, or a chromium on the PATH).
"""
import base64
import json
import shutil
import subprocess
import sys
import time
import urllib.request

import pytest

from support.harness import REPO, host_environment
from support.poll import leave, write_whole
from support.web import FAKE_DOCKER, STUB, vscode_engine

sync_api = pytest.importorskip("playwright.sync_api")

RUN = "abc123"  # the run the fixture's first pull request and checkout belong to

# `docker exec … python3 - ARG…` (git-workspace's changes, run in the run's container) runs here, in
# the checkout the server runs it in, without the server's environment as in a container; asked
# first for the agent's uid:gid (`docker exec -u 0 …`), it answers with ours.
# VS Code's container (its inspect and attached start; its create, through Docker's API, is
# vscode_engine's) and `info` are FAKE_DOCKER's; every other docker call does nothing.
DOCKER = ('#!/bin/sh\ncase $1 in inspect|start|info) exec fake-docker "$@" ;; esac\n[ "$1" = exec ] || exit 0\n'
          '[ "$3" = 0 ] && { echo "$(id -u):$(id -g)"; exit 0; }\n'
          'while [ "$1" != python3 ]; do shift; done\nexec env -u WEB_RUN_ID "$@"\n')


def tool(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except sync_api.Error:
            exe = shutil.which("chromium") or shutil.which("chromium-browser")
            if not exe:
                pytest.skip("no browser: run `python -m playwright install chromium`")
            b = p.chromium.launch(executable_path=exe)
        yield b
        b.close()


@pytest.fixture
def board(tmp_path, browser, ui_dist):
    sandbox = tmp_path / "sandbox"
    (sandbox / "web").mkdir(parents=True)  # the server and the built pages: not the app's sources or node_modules
    shutil.copytree(REPO / "drivers/web", sandbox / "drivers/web", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(ui_dist, sandbox / "web/dist")
    shutil.copytree(REPO / "plugins", sandbox / "plugins")
    shutil.copytree(REPO / "agents", sandbox / "agents")
    # All the server uses of the core is the driver interface, which brings the layers below it.
    shutil.copytree(REPO / "src", sandbox / "src", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copy(REPO / ".claude-sandbox.example.json", sandbox)
    # A run as a process of its own (runs.command()) is the stand-in, which keeps its files in the checkout.
    tool(sandbox / "src/interfaces/driver/host/__main__.py", STUB.read_text())
    # The polling service's jobs (views.JOB) are the stand-in's, which answers from web.json beside it.
    tool(sandbox / "poll_job.py", (REPO / "tests/stubs/poll_job.py").read_text())
    views_py = sandbox / "src/interfaces/driver/host/views.py"
    job = 'JOB = [sys.executable, "-I", str(Path(__file__).resolve()), "job"]'
    assert job in views_py.read_text()
    views_py.write_text(views_py.read_text().replace(job, f'JOB = [sys.executable, "-I", {str(sandbox / "poll_job.py")!r}]'))
    tool(tmp_path / "bin/docker", DOCKER)
    tool(tmp_path / "bin/fake-docker", FAKE_DOCKER)
    project = tmp_path / "proj"
    project.mkdir()
    checkout = tmp_path / f"mirrors/proj-20261112-{RUN}"
    checkout.mkdir(parents=True)
    (tmp_path / ".config/claude-sandbox/projects").mkdir(parents=True)  # the settings directory, HOME's default (SET-31)
    (tmp_path / ".config/claude-sandbox/projects/proj.json").write_text(json.dumps({"group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/o/proj.git"}}}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "HOME": str(tmp_path),
           "SHELL": "/bin/sh", "XDG_DATA_HOME": str(tmp_path / "data"), "STUB_BOOT": "0.02", "STUB_DIR": str(sandbox),
           "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker
           "DOCKER_HOST": vscode_engine(tmp_path / "bin/fake-docker")}
    host_environment(tmp_path, env)
    proc = subprocess.Popen([sys.executable, sandbox / "drivers/web/main.py", "--port", "0", "--projects", tmp_path / ".config/claude-sandbox/projects"],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    # Items on another origin, as GitHub's are: localhost is the same server, another origin.
    elsewhere = base.replace("127.0.0.1", "localhost")
    (sandbox / "web.json").write_text(json.dumps({"notes": [], "agent": "claude", "checkout": f"{tmp_path}/mirrors/*-{{run_id}}",
        "plugins": ["vs-code", "github", "git-workspace", "token-auth"],
        "commands": {"git-workspace": {"changes": [str(sandbox / "plugins/git-workspace/host/changes.py")],
                                       "diff": [str(sandbox / "plugins/git-workspace/host/changes.py"), "--diff", "", "{arg}"]}},
        "servers": {"vs-code": [str(sandbox / "plugins/vs-code/host/vscode.py"), str(tmp_path / "mirrors")]},
        "live": [],
        "session_items": [{"run_id": RUN, "ref": "preview", "title": "The run's preview", "url": f"{elsewhere}/preview"}],
        "run_items": [
            {"ref": "#3", "title": "Agent's work", "url": f"{elsewhere}/pr/3", "run_id": RUN, "section": "Pull requests",
             "status": "fail", "status_text": "CI: 1 of 2 checks failed",
             "on_delete": {"plugin": "github", "action": "close-pr", "arg": "3", "ask": "Close #3 too?"}},
            {"ref": "#2", "title": "Went in", "url": f"{elsewhere}/pr/2", "run_id": RUN,
             "note": "Merged", "status": "done", "status_text": "Merged"},
            {"ref": "#4", "title": "By hand", "url": f"{elsewhere}/pr/4", "branch": "fix/by-hand", "section": "Pull requests", "status": "ok", "status_text": "CI: 2 checks passed",
             "on_delete": {"plugin": "github", "action": "close-pr", "arg": "4", "ask": "Close #4 too?"}}],
        "lists": [
        {"title": "Issues", "items": [{"ref": "#7", "title": "A bug", "url": f"{elsewhere}/issues/7",
                                       "start": {"label": "Resolve", "task": "Fix issue #7 now"}}]}]}))

    context = browser.new_context()
    page = context.new_page()
    answers = page.answers = []  # what to say to the "Close #3 too?" questions, in turn: yes if none left
    asked = page.asked = []

    def dialog(d):
        if d.message.startswith("Close "):
            asked.append(d.message)
            return d.accept() if not answers or answers.pop(0) else d.dismiss()
        d.accept()  # the "Stop …?" confirmations
    page.on("dialog", dialog)
    page.goto(base)
    page.wait_for_selector("a .num")
    page.evaluate("document.fonts.ready")  # the web fonts are in: nothing changes its width under a test that measures
    page.actions = sandbox / "actions"
    page.web_json = sandbox / "web.json"

    def resume():
        """A session of RUN, the way the PR's Resume button starts one."""
        req = urllib.request.Request(base + "/api/sessions", json.dumps(
            {"project": "proj", "kind": "resume", "run_id": RUN}).encode(), {"Content-Type": "application/json"})
        s = json.load(urllib.request.urlopen(req))
        page.wait_for_selector(".window")
        return s
    page.resume = resume
    page.base, page.checkout = base, checkout

    def publish(items):
        """A plugin's source publishing `items` as `live` (dev-server's demo), written in one step."""
        said = json.loads(page.web_json.read_text())
        said["live"] = items
        write_whole(page.web_json, json.dumps(said))
    page.publish = publish
    page.project, page.hold, page.commands = project, sandbox / "hold", sandbox / "commands"
    yield page
    context.close()
    for s in json.load(urllib.request.urlopen(base + "/api/state"))["sessions"]:  # they would outlive the server
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/sessions/{s['id']}", method="DELETE"))
    for _ in range(100):  # each one's folder goes once it has ended
        if not any(tmp_path.glob(".local/state/claude-sandbox/sessions/*/meta.json")):
            break
        time.sleep(0.05)
    proc.terminate()
    proc.wait(10)
    # The session daemon the server started outlives it, as it should: this test's goes with the test.
    sys.path.insert(0, str(REPO / "src"))
    from services.sandbox.host import client as session_client
    session_client.Client(tmp_path / ".local/state/claude-sandbox/sessions", spawn=False).shutdown()
    leave(env)  # and the polling service


def opens_tab(page, click):
    """The page a click opens, after it has loaded."""
    with page.context.expect_page() as new:
        click()
    tab = new.value
    tab.wait_for_url(lambda url: url != "about:blank")  # the page fills the new tab after a fetch
    tab.wait_for_load_state()
    return tab


def new_session(board):
    """A session on the project, from its + (which opens the start box on it, WEB-34) and the start box's button."""
    board.click(".project button[aria-label='New session']")
    board.click(".starter button[type=submit]")


def again_opens_nothing(page, click):
    before = len(page.context.pages)
    click()
    page.wait_for_timeout(500)
    assert len(page.context.pages) == before


def closes(tab, board, within=10):
    """Waits for tab to close. Not wait_for_event("close"): that misses a tab already closed. The
    wait runs on the dashboard, which stays open: Playwright notices a close only while it waits."""
    for _ in range(within * 10):
        if tab.is_closed():
            return
        board.wait_for_timeout(100)
    raise AssertionError(f"{tab.url} still open")


def delete(board):
    """Deletes the one session, as the dashboard lets you: stop its window, then delete it where its project lists the ended ones."""
    board.click(".window button[aria-label='Stop session']")
    board.click("ul.ended button[aria-label='Delete session']")


def icon(tab):
    return tab.eval_on_selector("link[rel=icon]", "e => decodeURIComponent(e.href)")


ROW = ".window"  # a running session, under its project on the left
HEADING = ".running .branch h4"  # the heading of a branch sessions run on, in running now
NOBODY = ".board:not(:has(.running)):not(:has(ul.ended))"  # no session left, running or ended


def choices(board, name, part=".name"):
    """The choices a start box pick (Project, Role, Branch) offers: the text of each one's part."""
    board.click(f".starter .pick[aria-label='{name}']")
    texts = board.eval_on_selector_all(f".starter .choices [role=option] {part}", "ns => ns.map(n => n.textContent)")
    board.keyboard.press("Escape")
    return texts


def choose(board, name, text):
    """Picks the choice named `text` in a start box pick."""
    board.click(f".starter .pick[aria-label='{name}']")
    board.click(f".starter .choices [role=option]:has(.name:text-is('{text}'))")


def state(board):
    return json.load(urllib.request.urlopen(board.base + "/api/state"))["sessions"]


def test_the_dashboard_is_a_chat_bar_over_running_sessions_and_projects(board):
    assert board.title() == "Dashboard" and "<rect" in icon(board)
    assert board.query_selector("h1") is None and board.query_selector(".totals") is None
    assert board.locator("h2.band").all_inner_texts() == ["Projects"]  # nothing runs: no side for it, and no word about it
    assert "Nothing running" not in board.inner_text("#board")
    for name in ("New session", "Settings"):  # the project's buttons, on its panel on the right
        button = board.query_selector(f".project button[aria-label='{name}']")
        assert button.inner_text() == "" and button.query_selector("svg") and button.get_attribute("title")
    assert board.inner_text(".project .head h3 small") == "claude"  # the project's agent, as run.sh --web says
    assert " ".join(board.inner_text(".project h4").split()) == "Issues 1"  # what its plugins list, under it
    assert board.query_selector(".project button.session") is None  # and no sessions there
    board.resume()
    assert board.locator("h2.band").all_inner_texts() == ["Running now", "Projects"]
    assert board.inner_text(".running .group > h3") == "proj"  # a running session, under its project
    assert board.query_selector("button[aria-label='VS Code']") is None  # that is the session's own page's
    # The left is beside the right, both under the chat bar.
    bar, left, right = (board.locator(sel).bounding_box() for sel in (".starter", ".running", ".projects"))
    assert bar["y"] + bar["height"] <= left["y"] and left["x"] + left["width"] <= right["x"]


def test_with_nothing_running_each_project_sits_right_under_the_one_before(board):
    board.set_viewport_size({"width": 1280, "height": 800})
    board.evaluate("""() => {
        const {state, plugins} = dashboard, p = state.projects[0];
        plugins[p].lists[0].items = Array.from({length: 12}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        state.projects = [p, ...['/b', '/c', '/d'].map(q => p + q)];
        state.project_groups = Object.fromEntries(state.projects.map(q => [q, state.project_groups[p]]));  // one group's columns
        dashboard.render();
    }""")
    boxes = [board.locator(".project").nth(k).bounding_box() for k in range(4)]
    stacked = [(a, b) for a, b in zip(boxes, boxes[1:]) if a["x"] == b["x"]]
    assert stacked and all(abs(b["y"] - (a["y"] + a["height"]) - 12) < 1 for a, b in stacked)  # no row's gap under a short one


def test_with_nothing_running_no_project_is_cut_across_columns_and_the_projects_only_scroll_down(board):
    # WEB-33: the columns sit under each group's heading, not on the side that scrolls; a panel taller than
    # what is left of the window once cut into strips, one to a column, and the side scrolled sideways.
    board.set_viewport_size({"width": 1280, "height": 600})
    board.evaluate("""() => {
        const {state, plugins} = dashboard, p = state.projects[0];
        plugins[p].lists[0].items = Array.from({length: 30}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        const groups = {[p]: 'work', [p + '/b']: 'work', [p + '/c']: 'home', [p + '/d']: 'home', [p + '/e']: 'play', [p + '/f']: 'play'};
        state.groups = ['work', 'home', 'play'];
        state.projects = Object.keys(groups);
        state.project_groups = groups;
        dashboard.render();
    }""")
    assert board.locator(".board.quiet h3.cluster").all_text_contents() == ["work", "home", "play"]
    side = ".board.quiet .projects"
    assert board.eval_on_selector(side, "e => e.scrollWidth <= e.clientWidth")  # never sideways
    assert board.eval_on_selector(side, "e => e.scrollHeight > e.clientHeight")  # taller than the window: it scrolls down
    rects = board.eval_on_selector_all(".project", "ps => ps.map(p => p.getClientRects().length)")
    assert rects == [1] * 6  # each panel whole, in one column
    boxes = [board.locator(".project").nth(k).bounding_box() for k in range(6)]
    assert boxes[0]["height"] > 600 and all(b["height"] > 40 for b in boxes)  # the tall one whole, none a strip


def test_each_side_of_the_dashboard_scrolls_on_its_own_under_a_chat_bar_that_stays(board):
    board.set_viewport_size({"width": 1280, "height": 500})
    board.resume()
    # More on each side than fits: sessions on the left, a long list on the right.
    board.evaluate("""() => {
        const {state, plugins} = dashboard, s = state.sessions[0];
        state.sessions = Array.from({length: 30}, (_, i) => ({...s, id: 'x' + i, run_id: null}));
        const said = plugins[state.projects[0]];
        said.lists[0].items = Array.from({length: 40}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        dashboard.render();
    }""")
    box = lambda sel: board.locator(sel).bounding_box()  # noqa: E731
    bar = box(".starter")
    for side, other in ((".running", ".projects"), (".projects", ".running")):
        assert board.eval_on_selector(side, "e => e.scrollHeight > e.clientHeight + 200")
        board.eval_on_selector(side, "e => e.scrollTo(0, 300)")
        assert board.eval_on_selector(side, "e => e.scrollTop") == 300
        assert board.eval_on_selector(other, "e => e.scrollTop") == 0  # the other side stays where it was
        board.eval_on_selector(side, "e => e.scrollTo(0, 0)")
    board.eval_on_selector(".running", "e => e.scrollTo(0, e.scrollHeight)")
    board.mouse.move(400, 300)
    board.mouse.wheel(0, 2000)  # the page itself has nowhere to go
    assert board.evaluate("[scrollY, document.documentElement.scrollHeight - innerHeight]") == [0, 0]
    assert box(".starter") == bar
    for side in (".running", ".projects"):  # both end at the window's bottom edge
        assert abs(box(side)["y"] + box(side)["height"] - 500) < 1

    board.set_viewport_size({"width": 600, "height": 500})  # one column: the page scrolls, the bar stays at its top
    board.mouse.wheel(0, 900)
    board.wait_for_function("scrollY > 300")
    assert box(".starter")["y"] < 20



def test_the_orchestrators_band_is_one_row_across_the_page_that_scrolls_sideways(board):
    board.set_viewport_size({"width": 1280, "height": 800})
    board.resume()
    board.evaluate("""() => {
        const {state} = dashboard, s = state.sessions[0];
        state.groups = ['work'];
        state.sessions = [...state.sessions, ...Array.from({length: 8}, (_, i) =>
            ({...s, id: 'o' + i, project: '', group: 'work', run_id: 'o' + i, title: 'Run ' + i, exit: i % 2 ? 0 : null}))];
        dashboard.render();
    }""")
    box = lambda sel: board.locator(sel).bounding_box()  # noqa: E731
    assert board.locator("h2.band").all_inner_texts() == ["Orchestrators", "Running now", "Projects"]
    windows = [board.locator(".orchestrators .window").nth(k).bounding_box() for k in range(8)]
    assert len({w["y"] for w in windows}) == 1  # one row
    band = box(".orchestrators")
    assert box(".starter")["y"] + box(".starter")["height"] <= band["y"] and band["y"] + band["height"] <= box(".running")["y"]
    assert board.eval_on_selector(".orchestrators .row", "e => e.scrollWidth > e.clientWidth")  # wider than the page: it scrolls
    assert board.evaluate("document.documentElement.scrollWidth <= innerWidth")  # not the page
    assert board.eval_on_selector(".orchestrators .window.ended", "e => getComputedStyle(e).opacity") == "0.6"


def test_on_a_phone_the_chat_bar_keeps_its_picks_and_button_apart_and_inside_it(board):
    board.set_viewport_size({"width": 375, "height": 700})
    board.evaluate("""() => {  // every pick there is, with names as long as real ones
        const {state} = dashboard, p = state.projects[0], q = p + '-claude-sandbox-with-a-long-name';
        state.projects = [p, q];
        state.project_groups = {...state.project_groups, [q]: state.project_groups[p]};
        state.roles = [{name: 'coder', description: null}, {name: 'reviewer', description: null}];
        dashboard.render();
    }""")
    assert board.locator(".starter .pick").count() == 4
    choose(board, "Project", board.evaluate("dashboard.state.projects[1]").split("/")[-1])
    card = board.locator(".starter").bounding_box()
    parts = [board.locator(sel).nth(k).bounding_box()
             for sel in (".starter .pick", ".starter .picks > span", ".starter button[type=submit]")
             for k in range(board.locator(sel).count())]
    assert len(parts) == 5
    for b in parts:  # each one whole, inside the card
        assert card["x"] <= b["x"] and b["x"] + b["width"] <= card["x"] + card["width"] + 0.5, (b, card)
    for i, a in enumerate(parts):  # and none over another
        for b in parts[i + 1:]:
            apart = (a["x"] + a["width"] <= b["x"] + 0.5 or b["x"] + b["width"] <= a["x"] + 0.5
                     or a["y"] + a["height"] <= b["y"] + 0.5 or b["y"] + b["height"] <= a["y"] + 0.5)
            assert apart, (a, b)

    board.set_viewport_size({"width": 1280, "height": 700})  # on a desk they fit: one line, a long one cut, side by side
    pills = [board.locator(".starter .pick").nth(k).bounding_box() for k in range(4)]
    assert len({b["y"] for b in pills}) == 1 and pills[1]["width"] <= 260
    assert all(abs(b["x"] - (a["x"] + a["width"]) - 6) < 1 for a, b in zip(pills, pills[1:]))


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel
PASTE = """(el, data) => {
    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0)), files = new DataTransfer();
    files.items.add(new File([bytes], 'shot.png', {type: 'image/png'}));
    el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: files, bubbles: true, cancelable: true}));
}"""


def test_images_are_pasted_into_either_chat_bar_and_sent_with_the_message(board):
    board.focus(".starter textarea")
    board.eval_on_selector(".starter textarea", PASTE, PNG)
    board.eval_on_selector(".starter textarea", PASTE, PNG)
    board.wait_for_selector(".starter .shot >> nth=1")
    board.click(".starter .shot button[aria-label='Remove image']")  # one too many
    assert board.locator(".starter .shot img").count() == 1
    board.fill(".starter textarea", "what is this?")
    tab = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    assert board.locator(".starter .shot").count() == 0  # sent: the tray is empty again
    tab.wait_for_selector(".you:has-text('what is this?') .shots img")
    assert tab.get_attribute(".you img", "src") == "data:image/png;base64," + PNG
    tab.wait_for_selector(".say:has-text('Done with “what is this?”.')")

    tab.eval_on_selector("#input", PASTE, PNG)  # and one alone, in the session's own bar
    tab.wait_for_selector("#shots .shot img")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you >> nth=1")
    assert tab.locator("#shots .shot").count() == 0 and tab.locator(".you >> nth=1").locator("img").count() == 1
    tab.wait_for_function("document.querySelectorAll('.turn').length === 2")
    picture = {"type": "image/png", "data": PNG}
    assert [json.loads(line) for line in board.commands.read_text().splitlines()] == [
        {"type": "prompt", "text": "what is this?", "images": [picture]}, {"type": "prompt", "text": "", "images": [picture]}]
    tab.reload()  # a page opened later shows them too
    tab.wait_for_selector(".you >> nth=1")
    assert tab.locator(".you img").count() == 2


def test_files_are_attached_in_the_chat_bar_and_sent_with_the_message(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector("#input")
    with tab.expect_file_chooser() as chooser:
        tab.click("#attach")
    chooser.value.set_files([{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hi"},
                             {"name": "shot.png", "mimeType": "image/png", "buffer": base64.b64decode(PNG)}])
    tab.wait_for_selector("#shots .shot .file:text-is('notes.txt')")
    tab.wait_for_selector("#shots .shot img")
    tab.fill("#input", "read these")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you:has-text('read these') .file:text-is('notes.txt')")
    assert tab.locator("#shots .shot").count() == 0 and tab.locator(".you img").count() == 1
    tab.wait_for_function("document.querySelectorAll('.turn').length === 1")
    assert json.loads(board.commands.read_text().splitlines()[-1]) == {
        "type": "prompt", "text": "read these", "images": [{"type": "image/png", "data": PNG}],
        "files": [{"name": "notes.txt", "data": "aGk="}]}


def test_what_runs_in_the_background_has_a_panel_of_its_own_where_each_task_can_be_stopped(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.ok")
    assert tab.is_hidden("#tasks")  # nothing in the background: no panel
    tab.fill("#input", "run it in the background")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#tasks summary:has-text('2 running')")
    tab.wait_for_selector("header .state.idle")  # the turn is over; they run on, apart from the conversation
    assert " ".join(tab.inner_text("#tasks summary").split()) == "Background npm run dev · Check the callers 2 running"
    assert tab.locator("#log #tasks").count() == 0 and tab.locator("#dock #tasks").count() == 1
    tab.click("#tasks summary")
    assert [" ".join(t.split()) for t in tab.locator("#tasks li").all_inner_texts()] == [
        "shell npm run dev", "agent Check the callers Reading src/app.py"]
    tab.reload()  # a page opened later has them too
    tab.wait_for_selector("#tasks summary:has-text('2 running')")
    tab.click("#tasks summary")
    tab.click("#tasks li:has-text('npm run dev') button[aria-label='Stop task']")
    tab.wait_for_selector("#tasks summary:has-text('1 running')")
    assert tab.locator("#tasks li").count() == 1 and tab.is_visible("#tasks li")  # still unfolded
    tab.click("#tasks li button[aria-label='Stop task']")
    tab.wait_for_selector("#tasks", state="hidden")
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent[1:] == [{"type": "task", "id": "bg1a"}, {"type": "task", "id": "bg1b"}]


def test_the_first_message_is_a_card_with_its_project_and_start_button_under_the_text(board):
    card, field = (board.locator(sel).bounding_box() for sel in (".starter", ".starter textarea"))
    button = lambda: board.locator(".starter .bar button[type=submit]").bounding_box()  # noqa: E731
    # The project's group, then its project (the group's one, as it is: no "All projects"), then its branch (WEB-155, WEB-206).
    assert board.text_content(".starter .bar .pick[aria-label=Group]") == "work"
    assert choices(board, "Group") == ["work", "home"]
    assert board.text_content(".starter .bar .project") == "proj"
    assert board.eval_on_selector_all(".starter .picks .pick, .starter .picks > span",
                                      "es => es.map(e => e.getAttribute('aria-label') || e.className)") == ["Group", "project", "Branch"]
    before = button()
    assert before["y"] >= field["y"] + field["height"] and before["y"] + before["height"] <= card["y"] + card["height"]
    board.fill(".starter textarea", "one\ntwo\nthree\nfour")
    assert board.locator(".starter").bounding_box()["height"] > card["height"] + 40
    assert button()["y"] > before["y"] + 40  # it stays on the card's bottom line
    # The rest is in a sidebar on the left on a desk, with no menu button.
    menu = board.locator("#board-menu").bounding_box()
    assert board.is_visible("#board-menu button[aria-label='General settings']") and not board.is_visible("button[aria-label='Menu']")
    entries = board.eval_on_selector_all("#board-menu button.term", "bs => bs.map(b => b.textContent)")
    assert entries == ["General", "Agents", "Projects", "Roles"]  # signing in and updating are in their sheets
    assert menu["x"] == 0 and menu["x"] + menu["width"] <= card["x"]
    # The colours are at the top right, not in the sidebar.
    theme = board.locator(".top .theme").bounding_box()
    assert not board.is_visible("#board-menu .theme") and theme["x"] > card["x"] + card["width"]
    # On a phone it is behind the menu button beside the card: closed until asked, and Esc closes it again.
    board.set_viewport_size({"width": 400, "height": 800})
    assert not board.is_visible("#board-menu")
    board.click("button[aria-label='Menu']")
    assert board.is_visible("#board-menu .theme") and board.is_visible("#board-menu button[aria-label='Roles']") and not board.is_visible(".top .theme")
    board.keyboard.press("Escape")
    assert not board.is_visible("#board-menu")


def test_a_running_session_is_a_window_with_its_stop_button_top_right(board):
    board.resume()
    # How it is doing is the colour along its top, and nothing else: no lamp, no word for it.
    assert board.query_selector(".window .lamp, .window .spin, .window .state") is None and "Idle" not in board.inner_text(".window")
    # A strip cut to the card's own rounded shape: a layer as large as the card, painted 4px deep.
    strip = board.eval_on_selector(".window.idle", "e => { const c = getComputedStyle(e, '::before'), r = e.getBoundingClientRect();"
                                   " return [c.backgroundImage, c.borderTopLeftRadius, Math.abs(parseFloat(c.width) - r.width) < 0.5]; }")
    assert strip[1:] == [board.eval_on_selector(".window", "e => getComputedStyle(e).borderTopLeftRadius"), True]
    assert "4px" in strip[0] and strip[0].startswith("linear-gradient(" +
        board.evaluate("(() => { const p = document.createElement('p'); p.style.color = 'var(--ok)'; document.body.append(p);"
                       " const c = getComputedStyle(p).color; p.remove(); return c; })()"))
    # Stop, then delete, in the window's top right corner.
    stop, delete, card = (board.locator(q).bounding_box() for q in
                          (".window button[aria-label='Stop session']", ".window button[aria-label='Delete session']", ".window"))
    assert stop["y"] - card["y"] < 20 and stop["x"] < delete["x"] and card["x"] + card["width"] - delete["x"] - delete["width"] < 20
    # Its pills (its preview, its pull request) on top, beside those buttons, and its name under them.
    pill, name = (board.locator(q).bounding_box() for q in (".window .chips a.chip >> nth=0", ".window .open"))
    assert pill["y"] - card["y"] < 20 and pill["x"] - card["x"] < 30 and pill["y"] + pill["height"] <= name["y"]
    board.click(".window button[aria-label='Stop session']")
    board.wait_for_selector(".window", state="detached")  # stopped, not opened


def test_the_dashboard_shows_the_sessions_waiting_on_you_first(board):
    board.fill(".starter textarea", "please ask me")  # starting a session is writing its first message
    asking = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    asking.wait_for_selector(".ask")
    board.resume()  # a second one, idle after its boot
    board.wait_for_selector(".window.idle")
    board.wait_for_selector(".window.question")
    first, second = board.query_selector_all(".window")
    assert "question" in first.get_attribute("class") and first.query_selector(".open").inner_text() == "please ask me"
    assert "An earlier answer." in second.query_selector(".doing").inner_text()  # idle: what it last said
    assert [c.text_content() for c in second.query_selector_all("a.chip")] == ["✕#3", "⇥#2", "preview"]
    again_opens_nothing(board, lambda: board.click(".window.question .open"))  # its tab is open already
    assert board.input_value(".starter textarea") == ""

    asking.click(".ask .options button:has-text('Postgres')")
    board.wait_for_selector(".window.question", state="detached")
    assert board.locator(".window.idle").count() == 2


def test_a_session_has_one_tab_with_a_lamp_in_the_colour_of_what_its_agent_does(board):
    board.resume()
    board.wait_for_selector(".window.idle")  # booted and waiting: green
    tab = opens_tab(board, lambda: board.click(".window .open"))
    assert tab.url.endswith("/chat#" + state(board)[0]["id"])
    tab.wait_for_selector(".say:has-text('An earlier answer.')")  # a resumed run: its conversation so far
    assert tab.inner_text(".you") == "What was said before the resume"
    tab.wait_for_selector("header .state.idle")
    assert "#6fd3a2" in icon(tab) and "<circle" in icon(tab)
    again_opens_nothing(board, lambda: board.click(".window .open"))

    tab.fill("#input", "ask me something")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ask")  # the stand-in asks: violet, here and on the dashboard
    tab.wait_for_function("decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('#c69cff')")
    board.wait_for_selector(".window.question")
    assert tab.inner_text("header .state") == "Needs you"

    tab.on("dialog", lambda d: d.accept())
    tab.click("button[aria-label='Stop session']")
    tab.wait_for_selector("text=Session ended")
    tab.wait_for_function("decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('stroke')")
    assert tab.is_disabled("#input")
    board.wait_for_selector("ul.ended button[aria-label='Resume session']")  # listed on its project's panel
    assert " ".join(board.inner_text(".project h4:has-text('Sessions')").split()) == "Sessions 1"  # under its own header
    assert board.query_selector("details") is None and board.query_selector("text=1 ended") is None  # with nothing to unfold
    with tab.expect_navigation():  # resuming takes this tab to the run's new session
        tab.click(".over button:has-text('Resume')")
    tab.wait_for_selector("header .state.question")  # stopped mid-question, it carries on: asks again
    assert "carries on where it left off" in tab.inner_text("body")
    assert tab.url.endswith("#" + [s for s in state(board) if s["exit"] is None][0]["id"])
    assert len(state(board)) == 1  # the ended one is replaced: a run stays one session
    board.wait_for_selector("ul.ended", state="detached")


def test_the_first_message_is_written_while_the_sandbox_starts_and_sent_when_it_is_ready(board):
    board.hold.write_text("")  # the sandbox boots for as long as this is there
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.starting .spin")  # whatever loads, turns
    tab.wait_for_selector(".boot .line:has-text('Cloning into /workspace')")
    assert tab.locator("#log > *").count() == 1 and tab.get_attribute("#input", "placeholder") == "Message"  # no explanations
    assert tab.inner_text("header .state") == "Starting" and "stroke-dasharray" in icon(tab)
    assert tab.evaluate("document.activeElement.id") == "input"  # ready to type from the first moment
    tab.fill("#input", "change main")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued:has-text('change main')")
    assert tab.inner_text(".you.queued") == "change main"
    tab.fill("#input", "and a second one")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued >> nth=1")
    board.wait_for_selector(".window.starting .doing:text-is('2 messages waiting')")
    assert board.query_selector(".window .spin") is None  # its colour says it starts
    assert board.inner_text(".window .open") == "change main"  # a session is called what it was first asked
    assert not board.commands.exists()  # nothing reached the agent yet

    board.hold.unlink()
    tab.wait_for_selector(".boot.ok:has-text('Sandbox ready')")
    tab.wait_for_selector(".you.queued", state="detached")
    tab.wait_for_selector(".say:has-text('Done with “and a second one”.')")
    sent = [json.loads(line)["text"] for line in board.commands.read_text().splitlines()]
    assert sent == ["change main", "and a second one"]  # in the order they were written
    assert tab.title() == "change main · proj"
    tab.click(".boot summary")  # the boot's output is kept, folded away
    assert "🔐 gh auth login" in tab.inner_text(".boot pre")


def test_a_chat_draws_what_the_agent_says_and_does(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "change main")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".turn")
    # Its prose is markdown, built as elements.
    said = tab.locator(".say").last
    assert said.locator("h2").inner_text() == "What changed" and said.locator(".code .lang").inner_text() == "python"
    assert tab.inner_text(".think") == "Thought" and tab.query_selector("details.think, .think summary") is None  # a line: nothing to open

    # What it did: a line per tool call, runs of them in one box; open one for what went in and came back.
    lines = [" ".join(t.inner_text().split()) for t in tab.query_selector_all("#log > .tools > .tool > summary")]
    assert lines == ["✓ Read /workspace/src/app.py", "✓ Edit /workspace/src/app.py", "✓ Subagent Check the callers",
                     "✓ Run python -m pytest -q"]
    tab.click(".tool:has-text('Edit') > summary")
    diff = tab.locator(".tool:has-text('Edit') .diff")
    assert [(r.get_attribute("class"), r.inner_text()) for r in diff.locator("span").element_handles()] == [
        ("same", "def main():"), ("del", "    return 1"), ("add", "    return 2")]
    tab.click(".tool:has-text('Subagent') > summary")  # a subagent's own calls, inside the call that started it
    assert "Search main\\( in src" in " ".join(tab.inner_text(".tool:has-text('Subagent') .kids .tool summary").split())
    tab.click(".tool:has-text('Run') > summary")
    assert tab.inner_text(".tool:has-text('Run') .body pre >> nth=1") == "3 passed in 0.12s"

    assert tab.inner_text(".turn") == "4 s · $0.10 · 3% context"
    assert " ".join(tab.inner_text("#plan summary").split()) == "Plan All done 3 of 3"
    assert tab.inner_text("header .who span") == f"proj / {state(board)[0]['run_id']} / claude, fable"

    assert tab.query_selector("#suggest") is None  # no next prompt is offered
    tab.fill("#input", "now fail")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".note.error:has-text('The API did not answer.')")
    assert tab.locator(".tool.failed pre.err").text_content().startswith("1 failing")  # folded, and marked

    tab.reload()  # a page opened later starts from the whole conversation
    tab.wait_for_selector(".note.error")
    assert tab.locator("#log .you").all_inner_texts() == ["change main", "now fail"]
    assert tab.locator("#log > .tools > .tool").count() == 6 and tab.locator(".turn").count() == 2


def test_a_chat_offers_the_agents_commands_models_and_efforts_and_can_interrupt_it(board):
    """WEB-213, WEB-214, WEB-216: the model and the effort it runs on, each a dropdown, a pick told its agent."""
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector("header .who span:has-text('claude, fable')")
    assert (tab.input_value("#model"), tab.input_value("#effort")) == ("fable", "medium")
    assert tab.locator("#model option").all_inner_texts() == ["Fable (Fable 5.2)", "Opus (Opus 5.5)"]
    assert tab.locator("#effort option").all_inner_texts() == ["low", "medium", "high"]
    tab.select_option("#model", "opus")
    tab.wait_for_selector("header .who span:has-text('claude, opus')")  # the agent took it
    tab.select_option("#effort", "high")

    tab.type("#input", "/")  # its commands and skills, as in the terminal
    assert tab.locator("#menu button b").all_inner_texts() == ["/compact", "/review", "/context"]

    tab.fill("#input", "a long task\nover two lines")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".tool.running:has-text('sleep 600') .spin")  # the step it is on turns
    # and nothing else: not a line at the bottom, nor the thinking before it, though it only streamed
    assert tab.locator(".spin").count() == 1 and tab.query_selector("#tail") is None
    assert tab.inner_text(".think") == "Thought"
    assert tab.inner_text(".you") == "a long task\nover two lines"
    assert tab.is_visible("#halt")
    board.wait_for_selector(".window.working .doing.tool:has-text('Bash: Wait a long time')")
    tab.keyboard.press("Escape")  # as in the terminal
    tab.wait_for_selector(".tool.failed:has-text('sleep 600')")
    tab.wait_for_selector("#halt", state="hidden")
    tab.wait_for_selector(".spin", state="detached")  # nothing works: nothing turns
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent == [{"type": "model", "id": "opus"}, {"type": "effort", "level": "high"},
                    {"type": "prompt", "text": "a long task\nover two lines"}, {"type": "interrupt"}]


def test_a_call_the_agent_waits_on_can_be_sent_to_the_background_or_stopped_where_it_runs(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "a long one")
    tab.keyboard.press("Enter")
    running = ".tool.running:has-text('sleep 600')"
    tab.wait_for_selector(f"{running} button[aria-label='Run in the background']")
    assert tab.is_visible(f"{running} button[aria-label='Stop it']")
    tab.click(f"{running} button[aria-label='Run in the background']")  # not the line's own click: it stays folded
    tab.wait_for_selector(".tool.done:has-text('sleep 600')")
    assert tab.locator(".tool details[open], .tool[open]").count() == 0
    tab.wait_for_selector("#tasks summary:has-text('1 running')")  # it runs on, down there
    assert tab.locator(".tool button[aria-label='Run in the background']").count() == 0  # nothing left to hold
    tab.wait_for_selector("header .state.idle")

    tab.fill("#input", "another long one")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(f"{running} button[aria-label='Stop it']")
    tab.click(f"{running} button[aria-label='Stop it']")
    tab.wait_for_selector(".tool.failed:has-text('sleep 600')")
    tab.wait_for_selector(".say:has-text('The command was stopped.')")
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent == [{"type": "prompt", "text": "a long one"}, {"type": "background", "id": "b1"},
                    {"type": "prompt", "text": "another long one"}, {"type": "task", "id": "fg2"}]


def test_a_message_shows_at_once_turns_while_it_goes_and_can_be_sent_again_when_it_could_not(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.ok")
    held = []
    tab.route("**/messages", lambda r: held.append(r))  # the server does not answer, for now
    tab.fill("#input", "hello there")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.sending:has-text('hello there') + .sent-state.sending .spin")  # in the column at once, turning
    assert tab.input_value("#input") == ""
    held[0].fulfill(status=503, content_type="application/json", body='{"error": "the server is away"}')
    tab.wait_for_selector(".you.failed:has-text('hello there')")
    assert "Not sent" in tab.inner_text(".sent-state.failed") and "the server is away" in tab.inner_text(".sent-state.failed")
    assert tab.locator(".you.sending").count() == 0 and not (board.commands.exists() and board.commands.read_text())
    tab.unroute("**/messages")
    tab.click(".sent-state.failed button:has-text('Retry')")
    tab.wait_for_selector(".turn")
    assert tab.locator(".you").count() == 1 and tab.locator(".you.failed, .you.sending, .sent-state").count() == 0
    assert [json.loads(line) for line in board.commands.read_text().splitlines()] == [{"type": "prompt", "text": "hello there"}]

    tab.route("**/messages", lambda r: r.fulfill(status=503, content_type="application/json", body='{"error": "away"}'))
    tab.fill("#input", "take it back")
    tab.keyboard.press("Enter")
    tab.click(".sent-state.failed button:has-text('Edit')")  # back in the field, to change it
    assert tab.input_value("#input") == "take it back" and tab.locator(".you").count() == 1


def test_a_question_is_answered_with_a_click_or_dismissed(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "ask me")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ask .options button >> nth=1")
    assert tab.inner_text(".ask .q > b") == "Which database?" and tab.inner_text(".ask .q > small") == "Storage"
    tab.click(".ask .options button:has-text('SQLite')")
    tab.wait_for_selector(".say:has-text('Going with SQLite.')")
    assert " ".join(tab.inner_text(".ask.settled").split()) == "Which database? SQLite"

    tab.fill("#input", "ask once more")
    tab.keyboard.press("Enter")
    tab.click(".ask:not(.settled) button:has-text('Dismiss')")
    tab.wait_for_selector(".say:has-text('Dismissed, so I chose myself.')")
    assert " ".join(tab.locator(".ask.settled").last.inner_text().split()) == "Which database? Dismissed"


def test_no_page_load_waits_on_googles_font_stylesheet(board, browser):
    """#409: every browser context the tests open (conftest.py) serves it from a stand-in, an empty one."""
    for context in (board.context, browser.new_context()):
        tab = context.new_page()
        with tab.expect_response("https://fonts.googleapis.com/**") as got:
            tab.goto(board.base)
        assert got.value.text() == ""
        tab.close()


def test_the_pages_follow_the_browsers_day_or_night_unless_one_is_pinned(board):
    paper = lambda page: page.evaluate("getComputedStyle(document.body).backgroundColor")  # noqa: E731
    board.emulate_media(color_scheme="light")
    day = paper(board)
    board.emulate_media(color_scheme="dark")
    night = paper(board)
    assert day == "rgb(233, 234, 244)" and night == "rgb(27, 29, 54)"
    board.click(".top .theme button[aria-label='Day']")  # pinned: the browser's setting no longer decides
    assert paper(board) == day and board.get_attribute(".top .theme button[aria-label='Day']", "aria-pressed") == "true"
    tab = opens_tab(board, lambda: new_session(board))
    tab.emulate_media(color_scheme="dark")
    assert tab.evaluate("document.documentElement.dataset.theme") == "light"  # the chat wears it too
    tab.click(".theme button[aria-label='Follow the browser']")
    assert tab.evaluate("document.documentElement.dataset.theme") is None
    assert paper(tab) == "rgb(15, 17, 35)"
    # On a phone too, the chat's header holds the switch, under its More button (WEB-137).
    tab.set_viewport_size({"width": 375, "height": 700})
    assert tab.is_hidden("header .theme")
    tab.click("header button[aria-label='More']")
    tab.click("header .theme button[aria-label='Night']")
    assert tab.evaluate("document.documentElement.dataset.theme") == "dark"


def test_a_runs_pull_request_is_on_its_session_or_with_none_listed_on_its_projects_panel(board):
    # No session of the run yet: its open pull request is on the project's panel, to resume it.
    assert board.query_selector("a.chip") is None
    board.wait_for_selector(".project h4:has-text('Pull requests')")
    assert board.text_content(".project h4:has-text('Pull requests') .count") == "2"  # and #4, of no run (WEB-162)
    listed = board.query_selector(".project li:has-text(\"Agent's work\")")
    assert "CI: 1 of 2 checks failed" in listed.query_selector("a").get_attribute("title")
    assert board.query_selector("text=Went in") is None  # its merged one: on a session's row only
    assert board.query_selector(".project li:has-text('By hand')")  # a pull request of no run: on its project's panel
    assert "#4" in choices(board, "Branch", ".label")  # and a branch to start a session on
    listed.query_selector("button:has-text('Resume')").click()
    board.wait_for_selector(f"{ROW} a.chip.fail")
    # Now on its session's window, and no longer in the panel's section, where #4 stays.
    board.wait_for_function("document.querySelector('.project h4 .count')?.textContent === '1'")
    assert board.query_selector(".project li:has-text(\"Agent's work\")") is None
    row = board.query_selector(ROW)
    assert [c.text_content() for c in row.query_selector_all("a.chip")] == ["✕#3", "⇥#2", "preview"]
    assert "Agent's work" in board.get_attribute(f"{ROW} a.chip.fail", "title")
    assert "CI: 1 of 2 checks failed" in board.get_attribute(f"{ROW} a.chip.fail", "title")
    assert board.query_selector("a.chip.done")  # the run's merged one, too
    assert board.query_selector(f"{ROW} >> text=By hand") is None  # a pull request of no run: on no session's row
    assert "#4" in choices(board, "Branch", ".label")  # a branch to start a session on
    pr = opens_tab(board, lambda: board.click(f"{ROW} a.chip.fail"))
    assert pr.url.endswith("/pr/3")
    again_opens_nothing(board, lambda: board.click(".window a.chip.fail"))  # the same tab, from its window
    preview = opens_tab(board, lambda: board.click(f"{ROW} a.chip:has-text('preview')"))
    assert preview.url.endswith("/preview")
    # Ended, the session is listed on its project's panel, its pull requests with it.
    board.click(".window button[aria-label='Stop session']")
    board.wait_for_selector("ul.ended a.chip.fail")
    assert [c.text_content() for c in board.query_selector_all("ul.ended a.chip")] == ["✕#3", "⇥#2", "preview"]
    assert board.query_selector(".project li:has-text(\"Agent's work\")") is None  # #4 alone in the panel's section


def test_a_port_the_session_publishes_is_a_button_on_its_window_and_its_demo_a_tag_on_its_branchs_heading(board):
    """WEB-32, WEB-229..WEB-231: what a plugin publishes for a running session stays on its window; its
    demo (marked `demo`, as dev-server writes it) goes on its branch's heading, and nowhere while its
    branch is not known."""
    board.resume()
    port = board.base.rsplit(":", 1)[1]
    # `{host}` is whatever name the page was opened by.
    board.publish([{"run_id": RUN, "ref": ":3000", "title": "Port 3000 of the sandbox",
                    "url": f"http://{{host}}:{port}/published"},
                   {"run_id": RUN, "ref": "demo", "demo": True, "title": "through the web UI's subdomain",
                    "port": 5173, "url": f"//{RUN}-5173.{{hostport}}/"}])
    # Its branch not known yet (a branch of its own, not pushed): the port on its window, which the same
    # answer of the server brings as the demo, and the demo nowhere (WEB-231).
    board.wait_for_selector(f"{ROW} a.chip:has-text(':3000')")
    assert board.query_selector("a.chip:has-text('demo')") is None and board.query_selector(HEADING) is None
    # Pushed: its branch is known, a heading of its own, the demo's tag on it (WEB-229), the port still on its window.
    said = json.loads(board.web_json.read_text())
    said["branches"] = [{"branch": f"claude-code/20261112-{RUN}", "run_id": RUN}]
    write_whole(board.web_json, json.dumps(said))  # the stand-in job reads it every second
    board.reload()
    board.wait_for_selector(f"{HEADING} a.chip:has-text('demo')")
    assert board.text_content(f"{HEADING} .name") == f"claude-code/20261112-{RUN}"
    assert board.query_selector(f"{ROW} a.chip:has-text('demo')") is None and board.query_selector(f"{HEADING} a.chip:has-text(':3000')") is None
    published = opens_tab(board, lambda: board.click(f"{ROW} a.chip:has-text(':3000')"))
    assert published.url == f"{board.base}/published"
    # A server it runs that says its port is a button, its lamp lit once it answers: nothing answers the demo.
    assert board.query_selector(f"{HEADING} a.chip.live:has-text('demo') .lamp:not(.up)")
    assert not board.query_selector("a.chip.live:has-text(':3000')")
    host = board.base.split("//", 1)[1]
    # Where the chat's demo button opens (WEB-230).
    assert board.get_attribute(f"{HEADING} a.chip:has-text('demo')", "href") == f"//{RUN}-5173.{host}/"
    board.publish([])  # its servers stopped
    board.wait_for_selector("a.chip:has-text(':3000')", state="detached")
    board.wait_for_selector("a.chip:has-text('demo')", state="detached")
    board.publish([{"run_id": RUN, "ref": ":3000", "title": "t", "url": f"http://{{host}}:{port}/published"}])
    board.wait_for_selector(f"{ROW} a.chip:has-text(':3000')")
    delete(board)
    closes(published, board)  # deleting the session closes its port's tab too


def test_deleting_a_session_closes_its_tabs_and_only_its_own(board):
    board.resume()
    session = opens_tab(board, lambda: board.click(".window .open"))
    session.on("dialog", lambda d: d.accept())
    code = opens_tab(session, lambda: session.click("button[aria-label='VS Code']"))  # from the session's own page
    assert f"/plugins/vs-code/{RUN}/?folder=" in code.url  # its run's own VS Code
    its_pr = opens_tab(board, lambda: board.click(f"{ROW} a.chip:has-text('#3')"))
    issue = opens_tab(board, lambda: board.click("text=A bug"))

    delete(board)
    for tab in (session, code, its_pr):
        closes(tab, board)
    assert not issue.is_closed() and not board.is_closed()


def test_deleting_a_session_asks_before_closing_its_open_pull_request(board):
    board.resume()
    board.wait_for_selector(f"{ROW} a.chip.fail")
    board.answers.append(False)  # no: the pull request stays open
    delete(board)
    board.wait_for_selector(NOBODY)
    assert board.asked == ["Close #3 too?"]  # only the open one of this run: not the merged one, nor #4
    board.wait_for_timeout(500)
    assert not board.actions.exists()

    board.resume()
    board.wait_for_selector(f"{ROW} a.chip.fail")
    delete(board)  # yes, this time
    board.wait_for_selector(NOBODY)
    for _ in range(50):
        if board.actions.exists():
            break
        board.wait_for_timeout(100)
    assert board.actions.read_text() == "github close-pr 3\n"


def test_deleting_asks_about_a_pull_request_opened_since_the_page_last_looked(board):
    board.resume()
    board.wait_for_selector(f"{ROW} a.chip.fail")
    said = json.loads(board.web_json.read_text())
    said["run_items"].append({"ref": "#5", "title": "Just opened", "url": "u5", "run_id": RUN,
                              "on_delete": {"plugin": "github", "action": "close-pr", "arg": "5", "ask": "Close #5 too?"}})
    write_whole(board.web_json, json.dumps(said))  # the stand-in job reads it every second
    delete(board)  # the page has not read the project's view again: the server has it refreshed (WEB-234)
    board.wait_for_selector(NOBODY)
    assert board.asked == ["Close #3 too?", "Close #5 too?"]


def test_stopping_keeps_the_session_and_its_tab_and_deleting_closes_them(board):
    board.resume()
    session = opens_tab(board, lambda: board.click(".window .open"))
    session.on("dialog", lambda d: d.accept())
    its_pr = opens_tab(board, lambda: board.click(f"{ROW} a.chip:has-text('#3')"))
    session.wait_for_selector(".chips a.chip.fail:has-text('#3')")  # its pull request, on its own page too
    session.click("button[aria-label='Stop session']")
    session.wait_for_selector("text=Session ended")  # still open, to read how it ended
    board.wait_for_selector(".window", state="detached")  # no window: nothing runs
    board.wait_for_selector("button[aria-label='Stop session']", state="detached")
    board.wait_for_selector("ul.ended button.session")  # listed still, on its project's panel, to resume or delete
    assert board.inner_text("ul.ended button.session") == "Session " + RUN
    assert [c.text_content() for c in board.query_selector_all("ul.ended a.chip")] == ["✕#3", "⇥#2", "preview"]
    assert board.is_visible("ul.ended button[aria-label='Resume session']")
    assert not its_pr.is_closed()
    session.click("button[aria-label='Delete session']")  # its own page asks about #3 too
    closes(session, board)
    closes(its_pr, board)  # the dashboard heard it on the `sandbox-tabs` channel
    board.wait_for_selector(NOBODY)


def test_the_gear_configures_the_projects_plugins_in_its_file(board):
    """Every setting made in a project's file gets a control of its type; what the form has none
    for is kept; a role's authentication methods and this machine's are not there. Its group is
    picked from those there are."""
    file = board.project.parent / ".config/claude-sandbox/projects/proj.json"
    file.write_text(json.dumps({"group": "work",
                                "plugins": {"git-workspace": {"repo": "https://github.com/o/proj.git", "baseBranch": "dev", "extra": 1},
                                            "retired": {"x": 1}}}))
    board.click("button[aria-label='Settings']")
    board.wait_for_selector("dialog[open] [data-nav='plugin-virtualization']:has-text('Docker and VMs')")  # its readable name
    assert board.eval_on_selector_all("dialog[open] .path .crumb, dialog[open] .path h2", "es => es.map(e => e.textContent)") == [
        "Projects", "work", "proj"]  # where the sheet is: the layers above it, then its name
    assert board.is_visible("select[name='group']") and not board.is_visible("input[name='plugins.git-workspace.baseBranch']")  # one section at a time
    assert not board.query_selector("dialog .nav .lamp")  # the nav: names alone
    assert board.input_value("input[name='plugins.git-workspace.baseBranch']") == "dev"
    assert board.input_value("input[name='plugins.git-workspace.repo']") == "https://github.com/o/proj.git"  # the repo it works on: git-workspace's
    assert board.input_value("select[name='group']") == "work"
    assert board.eval_on_selector_all("select[name='group'] option", "os => os.map(o => o.value)") == ["", "work", "home"]
    assert "extra" in board.text_content("[data-card='plugin-git-workspace'] .kept")
    assert not board.query_selector("[data-card='plugin-ca-certs']")  # this machine's
    assert not board.query_selector("[data-card='plugin-token-auth']")  # a role's, per group: nothing of it here
    # Run by their settings: no switch of their own.
    for name in ("git-workspace", "permissions", "virtualization", "project-setup", "upstream-proxy"):
        assert not board.query_selector(f"button[name='enabled-{name}']"), name
    assert board.get_attribute("button[name='enabled-dev-server']", "aria-checked") == "false"  # every switch off until switched on
    assert board.query_selector("[data-card='plugin-permissions']")  # what the agent may do: the project's now
    assert not board.query_selector("select[name='agent']")  # which agent runs: the group's (SET-48)

    # A plugin of toggles: switching one on is what runs it.
    board.select_option("select[name='group']", "home")
    board.click("[data-nav='plugin-virtualization']")  # the section picked in the nav shows, the others stay in the form
    assert not board.is_visible("select[name='group']")
    board.click("button[name='plugins.virtualization.kvm']")

    # Lists: + Add a row each; one left empty is not saved.
    deps = "[data-card='plugin-project-setup'] .field:has(label:text-is('apt packages'))"
    board.click("[data-nav='plugin-project-setup']")
    board.click(deps + " button.add")
    board.fill("input[name='plugins.project-setup.apt.0']", "ripgrep")
    board.click(deps + " button.add")

    # A route: an object in a list, with what it may be called with (its credential) in it.
    routes = "[data-card='plugin-upstream-proxy']"
    board.click("[data-nav='plugin-upstream-proxy']")
    board.click(routes + " .field:has(label:text-is('Routes')) > .control > .entries > button.add")
    board.fill("input[name='plugins.upstream-proxy.routes.0.name']", "api")
    board.fill("input[name='plugins.upstream-proxy.routes.0.upstream']", "https://api.example.com")
    assert board.query_selector("[name^='plugins.upstream-proxy.routes.0.auth']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('routes[0].port is required')")  # the server's check
    assert json.loads(file.read_text())["group"] == "work"  # nothing saved
    board.fill("input[name='plugins.upstream-proxy.routes.0.port']", "8081")

    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {
        "group": "home",
        "plugins": {"git-workspace": {"repo": "https://github.com/o/proj.git", "baseBranch": "dev", "extra": 1}, "retired": {"x": 1},
                    "virtualization": {"kvm": True}, "project-setup": {"apt": ["ripgrep"]},
                    "upstream-proxy": {"routes": [{"name": "api", "upstream": "https://api.example.com", "port": 8081}]}}}

    board.click("button[aria-label='Settings']")  # opens on what the file holds now
    board.wait_for_selector("dialog[open] input[type=search]")  # read: the form, not the spinner
    assert board.get_attribute("button[name='plugins.virtualization.kvm']", "aria-checked") == "true"
    board.fill("input[type=search]", "base branch")  # the filter keeps the matching settings
    board.wait_for_selector("input[name='plugins.git-workspace.baseBranch']", state="visible")  # its section shown
    assert not board.is_visible("button[name='plugins.virtualization.kvm']")

    # The JSON view edits the whole file; a typo there is reported, not saved.
    board.click(".modes button:has-text('JSON')")
    text = board.input_value("textarea[name='json']")
    assert json.loads(text)["plugins"]["git-workspace"] == {"repo": "https://github.com/o/proj.git", "baseBranch": "dev", "extra": 1}  # "extra": what no form control holds stays
    edited = json.loads(text)
    edited["plugins"]["git-workspace"]["baseBranch"] = "main"
    text = json.dumps(edited)
    board.fill("textarea[name='json']", text)
    board.click(".modes button:has-text('Form')")
    assert board.input_value("input[name='plugins.git-workspace.baseBranch']") == "main"
    board.click(".modes button:has-text('JSON')")
    board.fill("textarea[name='json']", "{oops")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('Not valid JSON')")
    board.fill("textarea[name='json']", text)
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text())["plugins"]["git-workspace"] == {"repo": "https://github.com/o/proj.git", "baseBranch": "main", "extra": 1}


def test_a_roles_form_offers_the_effort_and_the_listed_models_where_the_groups_agent_takes_them(board):
    """WEB-186..WEB-189, SET-64: work runs claude (both), home copilot (neither); this HOME has no
    Claude login, so its models cannot be listed: the form says why and keeps the saved one."""
    home = board.project.parent / ".config/claude-sandbox"
    (home / "groups").mkdir(exist_ok=True)
    (home / "groups/home.json").write_text(json.dumps({"agent": "copilot"}))
    roles = home / "roles.json"
    roles.write_text(json.dumps({"coder": {"groupSettings": {"work": {"model": "claude-fable-5-2"}}}}))
    board.click("button[aria-label='Roles']")
    board.click("button[aria-label='Edit role coder']")
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    board.click("[data-nav='group-work']")
    effort = "select[name='groupSettings.work.effort']"
    assert board.eval_on_selector_all(effort + " option", "os => os.map(o => o.value)") == ["low", "medium", "high", "xhigh", "max"]
    board.wait_for_selector("[data-card='group-work'] .models .note.error")
    assert "The models cannot be listed" in board.inner_text("[data-card='group-work'] .models .note")
    assert board.is_disabled("select[name='groupSettings.work.model']")
    assert board.input_value("select[name='groupSettings.work.model']") == "claude-fable-5-2"
    assert not board.query_selector("[name='groupSettings.home.effort']") and not board.query_selector("[name='groupSettings.home.model']")
    board.select_option(effort, "high")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(roles.read_text())["coder"] == {"groupSettings": {"work": {"model": "claude-fable-5-2", "effort": "high"}}}


def test_saving_a_role_whose_model_is_no_longer_listed_removes_it_from_roles_json(board):
    """WEB-190, WEB-191: group home runs deepseek, whose API (its profile's apiUrl, a local stand-in)
    no longer lists the role's model; the form shows none picked, and saving it removes the model."""
    import http.server
    import threading

    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps({"object": "list", "data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        home = board.project.parent / ".config/claude-sandbox"
        (home / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds-secret"}}))
        (home / "auth.json").chmod(0o600)
        (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"deepseek": {"profiles": [
            {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}"}]}}}))
        (home / "groups").mkdir(exist_ok=True)
        (home / "groups/home.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
        roles = home / "roles.json"
        roles.write_text(json.dumps({"coder": {"groupSettings": {"home": {"model": "deepseek-v3-retired"}, "work": {"effort": "high"}}}}))
        board.click("button[aria-label='Roles']")
        board.click("button[aria-label='Edit role coder']")
        board.wait_for_selector("dialog[open] form h2:text-is('coder')")
        board.click("[data-nav='group-home']")
        model = "select[name='groupSettings.home.model']"
        board.wait_for_selector(model + ":not([disabled]) option[value='deepseek-v4-flash']", state="attached")  # listed
        assert board.input_value(model) == ""  # the saved one is not among them: none picked
        board.click("dialog button[type=submit]")
        board.wait_for_selector("dialog[open]", state="detached")
    finally:
        server.shutdown()
    coder = json.loads(roles.read_text())["coder"]
    assert "model" not in coder["groupSettings"].get("home", {})  # its runs start on the agent's default
    assert coder["groupSettings"]["work"] == {"effort": "high"}  # the rest of the role as it was


def test_the_menus_roles_are_made_and_edited_and_a_session_picks_one(board):
    """A role is a briefing and, for each project group, its settings there: its authentication
    methods, picked from those of their type by name; every project can be started as every role."""
    home = board.project.parent / ".config/claude-sandbox"
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app"}, "reviewer": {"type": "github-app"},
                                                "openai": {"type": "api-key", "key": "never-shown"}, "gcs": {"type": "gcp-service-account"}}))
    (home / "auth.json").chmod(0o600)
    roles = home / "roles.json"
    tokens = lambda name: {"token-auth": {"tokens": [{"kind": "github-app", "auth": name}]}}  # noqa: E731
    roles.write_text(json.dumps({"coder": {"label": "Coder", "description": "Writes code.", "groupSettings": {"work": {"plugins": tokens("coder")}}}}))
    board.click("button[aria-label='Roles']")
    board.wait_for_selector("dialog[open] form h2:text-is('Roles')")
    # What a role is for is behind its ⓘ, not in the row.
    assert "Writes code." not in board.inner_text("button[aria-label='Edit role coder']")
    board.click("button[aria-label='About Coder']")
    assert board.inner_text(".tip:popover-open") == "Coder\n\nWrites code."
    board.keyboard.press("Escape")  # closes the tip, not the dialog
    board.wait_for_selector(".tip:popover-open", state="detached")

    # Added at once, then opened.
    board.fill("input[name='new-role']", "reviewer")
    board.click("dialog button.add")
    board.wait_for_selector("dialog[open] form h2:text-is('reviewer')")
    assert json.loads(roles.read_text())["reviewer"] == {}
    board.click("dialog[open] button:text-is('Cancel')")
    board.click("button[aria-label='Roles']")
    assert board.inner_text("button[aria-label='Edit role coder']") == "Coder"  # its label alone
    board.click(".row:has(> [aria-label='Edit role coder'])", position={"x": 400, "y": 20})  # anywhere on the row opens it
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    cards = board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)")
    assert cards == ["general", "group-work", "group-home"]  # a section per group: nothing else is a role's
    assert board.input_value("input[name='label']") == "Coder"
    assert board.eval_on_selector("textarea[name='briefing']", "e => e.getBoundingClientRect().height") >= 300  # a page of text
    board.fill("textarea[name='briefing']", "You write code.")
    heads = board.eval_on_selector_all("[data-card=group-home] h4.group", "hs => hs.map(h => h.textContent)")
    # each owner's under its name (Claude Code's MCP servers, the orchestrator's switch and limits, token-auth's
    # methods); who works on the repo is the group's
    assert heads == ["Claude Code", "Orchestrator", "Authentication methods"]
    assert board.query_selector("[data-card=group-home] input[name='groupSettings.home.targetBranch']")  # the sandbox's own, a role's
    options = lambda sel: board.eval_on_selector_all(sel + " option", "os => os.map(o => o.value)")  # noqa: E731
    assert board.input_value("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']") == "coder"
    assert options("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']") == ["", "coder", "gcs", "reviewer"]  # either kind
    assert "never-shown" not in board.content()  # names, never what they hold
    board.click("[data-nav='group-work']")
    board.click("[data-card='group-work'] .item .head .toggle")
    board.select_option("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']", "reviewer")
    board.click("dialog .path .crumb:text-is('Roles')")  # the path leads back to the list, dropping what was typed
    board.wait_for_selector("dialog[open] form h2:text-is('Roles')")
    board.click("button[aria-label='Edit role coder']")
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    assert board.input_value("textarea[name='briefing']") == ""
    board.fill("textarea[name='briefing']", "You write code.")
    board.click("[data-nav='group-work']")
    board.click("[data-card='group-work'] .item .head .toggle")
    board.select_option("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']", "reviewer")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(roles.read_text())["coder"] == {
        "label": "Coder", "description": "Writes code.", "briefing": "You write code.",
        "groupSettings": {"work": {"plugins": tokens("reviewer")}}}

    # A new session of any project is started as the role picked.
    board.wait_for_selector(".starter .pick[aria-label=Role]")
    choose(board, "Role", "reviewer")
    with board.context.expect_page() as tab:
        board.click("button[aria-label='Start session']")
    # …which its chat's header names, and so does its window on the board.
    tab.value.wait_for_selector("#bar .who span:has-text('/ reviewer')")
    tab.value.close()
    board.wait_for_selector(".window .chips .role:text-is('reviewer')")
    started = json.loads(board.evaluate("fetch('/api/sessions').then(r => r.text())"))["sessions"]
    assert [s["role"] for s in started if s["kind"] == "run"] == ["reviewer"]

    # …and on the branch of the open pull request picked, which the run is given again (--branch).
    assert choices(board, "Branch") == ["New branch", "fix/by-hand"]  # #3 says no branch; #2 is merged
    choose(board, "Branch", "fix/by-hand")
    with board.context.expect_page() as tab:
        board.click("button[aria-label='Start session']")
    tab.value.close()
    started = json.loads(board.evaluate("fetch('/api/sessions').then(r => r.text())"))["sessions"]
    assert sorted(s["branch"] for s in started if s["kind"] == "run") == ["", "fix/by-hand"]

    # Deleted at once.
    board.click("button[aria-label='Roles']")
    board.once("dialog", lambda d: d.accept())
    board.click("button[aria-label='Delete role coder']")
    board.wait_for_selector("button[aria-label='Delete role coder']", state="detached")
    assert list(json.loads(roles.read_text())) == ["reviewer"]


def test_the_menus_settings_and_agents_hold_this_machines_own(board):
    file = board.project.parent / ".config/claude-sandbox/settings.json"
    board.click("button[aria-label='General settings']")
    board.wait_for_selector("dialog[open] form h2:text-is('General')")
    assert board.eval_on_selector_all("dialog[open] .nav button .name", "bs => bs.map(b => b.textContent)") == [
        "Authentications", "CA certificates", "GitHub", "Server"]
    # GH-19: the role an issue's Resolve runs as, this machine's (github's): unset, asked each time.
    board.click("[data-nav='plugin-github']")
    assert board.eval_on_selector("[data-card='plugin-github'] select", "s => s.options[s.selectedIndex].textContent") == "Ask each time"
    board.click("[data-nav='server']")  # updating the server: an action of its section
    assert board.is_visible("[data-card='server'] button[aria-label='Update and restart']")
    board.click("[data-nav='plugin-ca-certs']")
    assert board.query_selector("[data-card='plugin-ca-certs']") and not board.query_selector("[data-card='plugin-permissions']")
    assert not board.query_selector("[data-card='plugin-agent-status']")  # a project's
    assert not board.query_selector("[data-card='agents']") and not board.query_selector("[data-card='projects']")  # the menu's own
    board.click("button[name='enabled-ca-certs']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {"groups": ["work", "home"], "plugins": {"ca-certs": {"enabled": True}}}

    # The agents: one block, each one's directory, mount and token; the rest of the file kept.
    board.click("button[aria-label='Agents']")
    board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
    assert board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)") == [
        "agents-claude-code", "agents-github-copilot", "agents-deepseek"]  # a section per agent
    assert board.eval_on_selector_all("dialog[open] .nav .name", "hs => hs.map(h => h.textContent)") == ["Claude Code", "GitHub Copilot", "DeepSeek"]
    assert board.is_visible("[data-card='agents-claude-code'] button[aria-label='Sign in to Claude']")  # its own row
    for agent in ("claude", "copilot"):
        for name in ("homeDir", "homeMount"):
            assert board.query_selector(f"[name='agents.{agent}.{name}']"), (agent, name)
        assert not board.query_selector(f"[name='agents.{agent}.auth']")  # a profile's (SET-46)
    # Its profiles: added, named, given a version (WEB-159); no model or effort, a role's now (SET-46).
    board.click("[data-card='agents-claude-code'] .field:has(label:text-is('Profiles')) button.add")
    board.fill("input[name='agents.claude.profiles.0.name']", "team")
    assert not board.query_selector("[name='agents.claude.profiles.0.model']") and not board.query_selector("[name='agents.claude.profiles.0.effort']")
    board.fill("input[name='agents.claude.profiles.0.agentVersion']", "2.1.0")
    board.fill("input[name='agents.claude.homeDir']", "/h")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {"groups": ["work", "home"], "plugins": {"ca-certs": {"enabled": True}},
                                            "agents": {"claude": {"homeDir": "/h", "profiles": [{"name": "team", "agentVersion": "2.1.0"}]}}}


def test_the_menus_projects_add_and_delete_groups_and_their_projects_and_set_a_groups_settings(board):
    board.click("button[aria-label='Projects']")
    board.wait_for_selector("dialog[open] form h2:text-is('Projects')")

    # Groups, each listing its projects; a project is added under its group. All at once.
    settings = board.project.parent / ".config/claude-sandbox/settings.json"
    groups = lambda: board.eval_on_selector_all("dialog[open] section .head b", "bs => bs.map(b => b.textContent)")  # noqa: E731
    assert groups() == ["work", "home"] and board.text_content("[aria-label='Group work'] .project-row .mono") == "proj"
    board.fill("input[name='new-group']", "play")
    board.click("dialog[open] button:text-is('Add group')")
    board.wait_for_selector("[aria-label='Group play']")
    assert json.loads(settings.read_text())["groups"] == ["work", "home", "play"]
    board.fill("input[name='new-project.play.name']", "other")
    board.fill("input[name='new-project.play.repo']", "https://github.com/o/other.git")
    board.click("[aria-label='Group play'] button.add")
    board.wait_for_selector("[aria-label='Group play'] button[aria-label='Delete project other']")
    assert json.loads((board.project.parent / ".config/claude-sandbox/projects/other.json").read_text()) == {"group": "play", "plugins": {"git-workspace": {"repo": "https://github.com/o/other.git"}}}
    board.on("dialog", lambda d: d.accept())
    board.click("button[aria-label='Delete group play']")
    board.wait_for_selector("dialog .error:has-text('still used by project other')")  # a group with a project stays
    board.click("button[aria-label='Delete project other']")
    board.wait_for_selector("button[aria-label='Delete project other']", state="detached")
    assert not (board.project.parent / ".config/claude-sandbox/projects/other.json").exists()
    board.click("button[aria-label='Delete group play']")
    board.wait_for_selector("[aria-label='Group play']", state="detached")
    assert json.loads(settings.read_text())["groups"] == ["work", "home"]

    # A group's settings, behind its gear: who works on the repo, for every project of it.
    board.click("button[aria-label='Settings of group work']")
    board.wait_for_selector("dialog[open] form h2:text-is('work')")
    # github's switch and token-auth's tokens without a role are the group's too (GH-01, TOK-54).
    assert board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)") == [
        "agent", "plugin-gcp-vm", "plugin-git-workspace", "plugin-github", "plugin-token-auth"]
    assert board.is_visible("select[name='agent']") and board.query_selector("select[name='agentProfile']")  # which agent, which profile (WEB-158)
    board.click("dialog[open] [data-nav='plugin-git-workspace']")  # its sections: one at a time
    assert not board.query_selector("[name='plugins.git-workspace.baseBranch']")  # the project's
    board.fill("input[name='plugins.git-workspace.branchPrefix']", "bot")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    group = board.project.parent / ".config/claude-sandbox/groups/work.json"
    assert json.loads(group.read_text()) == {"plugins": {"git-workspace": {"branchPrefix": "bot"}}}

    # A project's settings, behind its gear.
    board.click("button[aria-label='Projects']")
    board.click("button[aria-label='Settings of project proj']")
    board.wait_for_selector("dialog[open] form h2:text-is('proj')")
    board.click("dialog .path .crumb:text-is('work')")  # its path leads to its group's sheet, and on to the projects
    board.wait_for_selector("dialog[open] form h2:text-is('work')")
    assert board.input_value("input[name='plugins.git-workspace.branchPrefix']") == "bot"
    board.click("dialog .path .crumb:text-is('Projects')")
    board.click("button[aria-label='Settings of project proj']")
    board.wait_for_selector("dialog[open] form h2:text-is('proj')")
    assert not board.query_selector("[name='plugins.git-workspace.branchPrefix']")  # the group's
    board.click("dialog[open] button:text-is('Cancel')")


def test_the_menus_settings_edit_your_authentications(board):
    auth = board.project.parent / ".config/claude-sandbox/auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"coder": {"type": "github-app", "appId": "1", "privateKeyFile": "~/k.pem", "extra": 1}}))
    auth.chmod(0o600)  # AUTH-05: a file its group or others may read is refused
    board.click("button[aria-label='General settings']")
    board.wait_for_selector("dialog[open] form h2:text-is('General')")

    # Authentications: an entry each, its fields those of its type; what the form has none for is kept.
    assert board.input_value("input[name='auth.0.appId']") == "1"
    assert board.text_content("[data-card=auth] .kind h5") == "github-app"  # grouped by type

    # A file is no path to type: it has its place under the entry's name, uploaded there at once.
    key = auth.parent / "auth-files/coder/privateKey"
    board.click("[data-card=auth] .item .toggle:has-text('coder')")
    field = ".field:has(label:text-is('privateKeyFile'))"
    assert "auth-files" not in board.text_content(field)  # its place is not shown
    board.wait_for_selector(f"{field} button.dropzone")
    assert board.text_content(f"{field} .file").strip() == ""  # icons only
    with board.expect_file_chooser() as chooser:
        board.click(f"{field} button.dropzone")
    chooser.value.set_files([{"name": "coder.pem", "mimeType": "application/x-pem-file", "buffer": b"PEM"}])
    board.wait_for_selector(f"{field} .filecard .tile[aria-label^='Not a PEM key · 3 B']")  # what it is, on hover
    assert key.read_bytes() == b"PEM" and key.stat().st_mode & 0o777 == 0o600
    board.click(".field:has(label:text-is('Entries')) > .control > .entries > button.add")
    board.fill("input[name='auth.1.name']", "openai")
    board.select_option("select[name='auth.1.type']", "api-key")
    assert not board.is_visible("input[name='auth.1.appId']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('lacks key')")  # the server's check
    board.fill("input[name='auth.1.key']", "sk")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(auth.read_text()) == {"coder": {"type": "github-app", "appId": "1", "extra": 1},  # no path any more
                                            "openai": {"type": "api-key", "key": "sk"}}
    assert auth.stat().st_mode & 0o777 == 0o600

    # The JSON view edits both files, each under its key.
    board.click("button[aria-label='General settings']")
    board.click(".modes button:has-text('JSON')")
    board.fill("textarea[name='json']", json.dumps({"auth": {"openai": {"type": "api-key", "key": "sk2"}},
                                                    "machine": {"groups": ["work"], "plugins": {"ca-certs": {"enabled": True}}}}))
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(auth.read_text()) == {"openai": {"type": "api-key", "key": "sk2"}}
    assert json.loads((auth.parent / "settings.json").read_text()) == {"groups": ["work"], "plugins": {"ca-certs": {"enabled": True}}}


def test_the_files_a_runs_checkout_changed_are_beside_its_chat_or_behind_a_header_button(board):
    git = lambda *a: subprocess.run(["git", "-C", board.checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git("add", ".")
    git("commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    (board.checkout / "web/src").mkdir(parents=True)
    (board.checkout / "web/src/New.tsx").write_text("x\n")
    (board.checkout / "web/lib").mkdir(parents=True)
    (board.checkout / "web/lib/util.ts").write_text("1\n2\n")
    (board.checkout / "docs/guide").mkdir(parents=True)
    (board.checkout / "docs/guide/intro.md").write_text("hi\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    # On a desk: a column of its own left of the chat, the button not needed.
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    # A tree of folders, each with the lines changed below it; a folder holding only a folder is one line with it.
    rows = lambda: [" ".join(t.split()) for t in tab.locator("#changes .file:visible, #changes summary:visible").all_inner_texts()]  # noqa: E731
    assert rows() == ["docs/guide +1", "web +3", "M app.py +2 −1"]  # folders start closed
    assert " ".join(tab.inner_text("#changes .head").split()) == "Changed files +6 −1"
    for name in ["docs/guide", "web", "lib", "src"]:  # a click opens one
        tab.click(f"#changes summary:has-text('{name}')")
    assert rows() == ["docs/guide +1", "A intro.md +1", "web +3", "lib +2", "A util.ts +2", "src +1", "A New.tsx +1", "M app.py +2 −1"]
    tab.click("#changes summary:has-text('web')")  # closed again: its folders and files go, its own line stays
    assert tab.is_hidden("#changes .file:has-text('util.ts')") and tab.is_visible("#changes summary:has-text('web')")
    assert tab.eval_on_selector("#changes", "e => e.getBoundingClientRect().right") < tab.eval_on_selector("#scroll", "e => e.getBoundingClientRect().left") + 1
    assert tab.is_hidden("header .files")
    # Narrower: a button in the header, its count on it, that opens the list over the chat.
    tab.set_viewport_size({"width": 400, "height": 800})
    assert tab.is_hidden("#changes")
    assert tab.inner_text("header .files") == "4"
    tab.click("header .files")
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#changes", state="hidden")
    # The list follows the checkout.
    (board.checkout / "web/src/New.tsx").unlink()
    tab.wait_for_function("document.querySelector('header .files')?.innerText === '3'")


def test_a_changed_files_diff_shows_over_the_chat_side_by_side_or_in_one_column(board):
    git = lambda *a: subprocess.run(["git", "-C", board.checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git("add", ".")
    git("commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.click("#changes .file:has-text('app.py')")
    # On a desk: over the chat, old and new lines side by side.
    tab.wait_for_selector("#diff table.split")
    cells = lambda: [[c.strip() for c in r.split("\t")] for r in tab.locator("#diff tr").all_inner_texts()]  # noqa: E731
    assert cells() == [["@@ -1,2 +1,3 @@"], ["1", "a", "1", "a"], ["2", "b", "2", "c"], ["", "", "3", "d"]]
    assert tab.is_hidden("#scroll") and tab.is_visible("#changes")
    (board.checkout / "app.py").write_text("changed again\n")  # the diff stays the file as it was when clicked
    tab.wait_for_timeout(3500)
    assert cells()[1] == ["1", "a", "1", "a"]
    tab.click("button[aria-label='Close the diff']")
    tab.wait_for_selector("#diff", state="detached")
    assert tab.is_visible("#scroll")
    # Narrower: from the header's list, one column, the removed line above the added ones.
    tab.set_viewport_size({"width": 400, "height": 800})
    tab.click("header .files")
    tab.click("#changes .file:has-text('app.py')")
    tab.wait_for_selector("#diff table.unified")
    assert tab.is_hidden("#changes")  # the list made way for it
    assert [c[-1] for c in cells()] == ["@@ -1,2 +1 @@", "a", "b", "changed again"]  # asked afresh: the file as it is now


def test_the_menus_sign_in_to_claude_opens_its_page_and_takes_the_code_in_a_dialog(board, tmp_path):
    page = board.base + "/?claude-signin"  # where the stand-in claude sends you to sign in: a page that loads
    tool(tmp_path / "bin/claude", f"#!/bin/sh\necho 'visit: {page}'\nread c\n[ \"$c\" = good ] || {{ echo 'Bad code'; exit 1; }}\n")

    def sign_in():
        with board.context.expect_page() as tab:
            board.click("[data-card='agents-claude-code'] button[aria-label='Sign in to Claude']")
        tab.value.wait_for_url(page)  # the page sent the tab on to the link claude printed
        tab.value.close()

    board.click("button[aria-label='Agents']")  # signing an agent in: a row of its section in the Agents settings
    board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
    assert not board.query_selector("#board-menu button[aria-label='Sign in to Claude']")
    sign_in()
    ask = "dialog[aria-labelledby]:has(input[name=code])"  # over the Agents sheet
    code = board.get_by_role("textbox", name="Code")
    code.fill("bad")
    board.click(f"{ask} button[type=submit]")
    board.wait_for_selector(f"{ask} .error:text('Bad code')")
    # A failed code ends that sign-in: cancel, sign in anew, and the right code.
    board.click(f"{ask} button:text('Cancel')")
    sign_in()
    assert board.inner_text(f"{ask} .error") == ""
    code.fill("good")
    board.once("dialog", lambda d: d.accept())  # "Signed in on the server."
    board.click(f"{ask} button[type=submit]")
    board.wait_for_selector(ask, state="hidden")
    assert board.is_visible("dialog[open] form h2:text-is('Agents')")  # back on the sheet it was asked from


def test_a_signed_out_claude_asks_to_sign_in_again_and_a_no_holds(board, tmp_path):
    page = board.base + "/?claude-signin"
    tool(tmp_path / "bin/claude", f"#!/bin/sh\n[ \"$2\" = status ] && exit 1\necho 'visit: {page}'\nread c\n")
    ask = board.locator("dialog:has-text('Signed out')")
    board.reload()
    ask.wait_for()
    with board.context.expect_page() as tab:
        ask.get_by_role("button", name="Sign in to Claude").click()
    tab.value.wait_for_url(page)
    tab.value.close()
    assert ask.is_hidden() and board.get_by_role("textbox", name="Code").is_visible()
    board.click("dialog button:text('Cancel')")
    board.reload()
    ask.get_by_role("button", name="Not now").click()
    board.reload()
    board.wait_for_timeout(1000)
    assert ask.is_hidden()  # asked no more until it is seen signed in again


def test_side_chats_are_asked_beside_the_chat_and_the_panels_are_dragged_and_put_away(board):
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    ends = lambda sel: tab.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }")  # noqa: E731
    width = lambda sel: round(ends(sel)[1] - ends(sel)[0])  # noqa: E731
    # Three columns on a desk: the changed files, the chat, its side chats.
    tab.wait_for_selector("#sidechat .say:has-text('An earlier side answer.')")  # the one the resumed run kept
    assert ends("#changes")[1] <= ends("#scroll")[0] and ends("#scroll")[1] <= ends("#sidechat")[0]
    assert tab.inner_text("#sidechat .tab.on") == "What was asked beside it"
    # A question there is answered there: the conversation hears nothing of it.
    tab.fill("#sidechat textarea", "why main?")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert "why main?" not in tab.inner_text("#log") and tab.inner_text("header .state") == "Idle"
    # Another one, a tab of its own, lit while it is answered; Esc in its field stops its turn only.
    tab.click("#sidechat button[aria-label='New side chat']")
    assert tab.inner_text("#sidechat .tab.on") == "New question" and tab.locator("#sidechat .log > *").count() == 0
    tab.keyboard.type("wait long")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#sidechat .tab.on:has-text('wait long') .lamp.working")
    tab.wait_for_selector("#sidechat .think:has-text('Thinking')")  # nothing said yet: it says it is at it
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#sidechat .say:has-text('About “wait long”')")
    assert not tab.is_visible("#sidechat .think")
    assert {"type": "interrupt", "side": "2"} in [json.loads(line) for line in board.commands.read_text().splitlines()]
    tab.click("#sidechat [role=tab]:has-text('What was asked')")  # back to the first, with all that was said in it
    assert tab.locator("#sidechat .you").all_inner_texts() == ["What was asked beside it", "why main?"]
    tab.keyboard.press("ArrowRight")  # the arrows walk the tabs
    assert tab.inner_text("#sidechat .tab.on") == "wait long"
    tab.click("#sidechat .tab.on button[aria-label^='Close']")
    tab.wait_for_function("document.querySelectorAll('#sidechat .tab').length === 1")
    tab.reload()  # they are the session's, not the page's
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert tab.locator("#sidechat .tab").count() == 1
    tab.wait_for_selector("#changes .file")

    # A panel is as wide as its edge is dragged, or moved with the arrow keys; a double click undoes it.
    assert (width("#pane-right"), width("#pane-left")) == (380, 300)
    edge = tab.locator("#pane-right [role=separator]")
    x = ends("#pane-right")[0]
    tab.mouse.move(x, 400)
    tab.mouse.down()
    tab.mouse.move(x - 100, 400, steps=4)
    tab.mouse.up()
    assert width("#pane-right") == 480 and edge.get_attribute("aria-valuenow") == "480"
    edge.press("ArrowRight")
    assert width("#pane-right") == 464
    tab.locator("#pane-left [role=separator]").press("Home")
    assert width("#pane-left") == 200
    edge.dblclick()
    assert width("#pane-right") == 380
    # Put away from the tab on its edge, by the chat and over neither head, the chat takes its room; the
    # browser keeps both. The header's button, there only while a panel is away, brings it back; the
    # focus goes between the two.
    for side, edge in (("left", 1), ("right", 0)):
        hide = ends(f"#hide-{side}")
        assert hide[0] < ends(f"#pane-{side}")[edge] < hide[1]
    assert ends("#changes .head b")[1] < ends("#changes .head b + *")[0]  # its count where the head ends, room made for nothing
    assert ends("#pane-left")[1] - ends("#changes .head b + *")[1] < 20
    before = width("#scroll")
    assert tab.is_hidden("header .pane-toggle")
    tab.click("#pane-right button[aria-label='Hide side chats']")
    assert tab.is_hidden("#sidechat") and width("#scroll") == before + 380
    assert tab.evaluate("document.activeElement.getAttribute('aria-label')") == "Show side chats"
    tab.reload()
    tab.wait_for_selector("#changes .file")
    assert tab.is_hidden("#sidechat") and width("#pane-left") == 200
    tab.click("#pane-left button[aria-label='Hide changed files']")
    assert tab.is_hidden("#changes") and width("#scroll") == 1400
    tab.click("header button[aria-label='Show side chats']")
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert tab.evaluate("document.activeElement.getAttribute('aria-label')") == "Hide side chats"
    assert tab.is_hidden("header button[aria-label='Show side chats']") and tab.is_visible("header button[aria-label='Show changed files']")
    # Narrower: no panels, the side chats open over the chat from their button in the header.
    tab.set_viewport_size({"width": 400, "height": 800})
    assert tab.is_hidden("#sidechat") and tab.is_hidden("header .pane-toggle")
    tab.click("header button[aria-label='Side chats']")
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#sidechat", state="hidden")


def test_a_message_written_while_a_resumed_session_boots_is_shown(board):
    board.hold.write_text("")
    s = board.resume()
    tab = opens_tab(board, lambda: board.evaluate(f"window.open('/chat#{s['id']}')"))
    tab.wait_for_selector(".boot.starting .spin")
    tab.fill("#input", "go on please")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued:has-text('go on please')")
    board.hold.unlink()
    tab.wait_for_selector(".say:has-text('Done with “go on please”.')")
    assert tab.locator("#log .you").all_inner_texts() == ["What was said before the resume", "go on please"]
