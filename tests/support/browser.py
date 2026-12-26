"""What the pages' tests in a real browser share besides their fixtures (web/tests/e2e/conftest.py):
the run the dashboard's fixture (`board`) belongs to, its stand-in docker, and the steps the tests take
on it (a tab a click opens, a new session, deleting one, a start box's picks, …)."""
import json
import urllib.request

RUN = "abc123"  # the run the fixture's first pull request and checkout belong to

# A run's container (sandbox-<run>) is there and runs. What runs in it with python3 (git-workspace's
# changes, fed on its input) runs here, in the run's mirror under HOME; asked for the agent's uid:gid
# (`docker exec --user 0 …`), it answers with ours. The rest (VS Code's container and image) is
# fake-docker's (support.web's FAKE_DOCKER).
DOCKER = """#!/bin/sh
for a in "$@"; do case $a in sandbox-*) run=${a#sandbox-} ;; esac; done
case $1 in
  inspect) [ -z "$run" ] || { echo '[{"Id": "sandbox-'"$run"'", "Name": "/sandbox-'"$run"'", "Image": "i", "Config": {"Tty": false, "Labels":' \
             '{"claude-sandbox.owner": "'"$(id -u)"'"}}, "State": {"Status": "running", "Running": true}}]'; exit 0; } ;;
  exec) [ "$3" != 0 ] || { echo "$(id -u):$(id -g)"; exit 0; }
        cd "$HOME"/.agent-workspaces/*-"$run" || exit 1
        while [ "$1" != python3 ]; do shift; done
        exec "$@" ;;
esac
[ -n "$run" ] || exec fake-docker "$@"
"""


def tool(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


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


def drawn(board, change):
    """The dashboard drawn from what the JavaScript function `change` makes of its data (window.dashboard), and told nothing by the server from here on:
    it asks anew every few seconds, and an answer would sweep that away."""
    unanswered = set()
    board.route("**/api/**", lambda route: unanswered.add(route.request))
    before = set(board.asking)
    for _ in range(600):
        if not (before - unanswered) & board.asking:
            break
        board.wait_for_timeout(50)
    board.wait_for_timeout(100)  # what was answered last is drawn too
    board.evaluate(change)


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
