"""Acceptance: REQUIREMENTS.md › Web UI › Claude sign-in state (WEB-47, WEB-48, WEB-49, WEB-250) and a sign-in that waits for its image (WEB-339), in a
real browser on the dashboard (`board`, web/tests/e2e/conftest.py's, as it is). Claude's program runs in a container that the
sandbox service is asked for (AGS-16), which is played here (acceptance/sign_ins.py): its `claude auth status` exits 0 (signed in) or 1 (signed out)."""
import json

import pytest

from acceptance.sign_ins import CODE, LOGIN, signing

STATUS = "/api/agents/claude/sign-in-status"
ASK = "dialog:has-text('Signed out')"


DIALOG = "dialog[open]"


@pytest.fixture
def container(board, tmp_path):
    """The sign-in's container, played, beside the board's sandbox service."""
    with signing(tmp_path, board.base + "/?claude-signin") as played:
        yield played


def claude(container, tmp_path, status):
    """Whether the server's Claude is signed in: a login file whose check exits `status`; None: a check that cannot tell, for there is no image to run it in (SBX-59)."""
    file = tmp_path / ".claude/.credentials.json"
    file.write_text('{"claudeAiOauth": {"accessToken": "t"}}')
    file.chmod(0o600)
    container.signed = lambda data: status == 0
    container.build = ["no image"] if status is None else None


def checks(board):
    """The sign-in checks the page asks the server for from now on, as a list that fills."""
    seen = []
    board.on("request", lambda r: seen.append(r.url) if r.url.endswith(STATUS) else None)
    return seen


def back_into_view(board):
    """The page goes out of view and comes back into it, as a browser tab switched away from and back."""
    for hidden in ("true", "false"):
        board.evaluate(f"Object.defineProperty(document, 'hidden', {{value: {hidden}, configurable: true}});"
                       f"Object.defineProperty(document, 'visibilityState', {{value: {hidden} ? 'hidden' : 'visible', configurable: true}});"
                       "document.dispatchEvent(new Event('visibilitychange'))")


def reloaded(board):
    """The page loaded anew, and its check answered: how long the server's claude takes is no matter."""
    with board.expect_response(lambda r: r.url.endswith(STATUS)):
        board.reload()


def more(board, seen, than, within=10):
    """Whether the page asked more than `than` checks within `within` seconds."""
    for _ in range(within * 20):
        if len(seen) > than:
            break
        board.wait_for_timeout(50)
    return len(seen) > than


def asked(board, wait=1500):
    board.wait_for_timeout(wait)
    return board.locator(ASK).is_visible()


def test_WEB_47_the_dashboard_checks_on_load_and_each_time_it_comes_back_into_view(board, container, tmp_path):
    """WEB-47: the dashboard asks the server whether its Claude is signed in when it loads, and again
    each time it comes back into view."""
    claude(container, tmp_path, 0)
    seen = checks(board)
    board.reload()
    board.wait_for_selector("a .num")
    assert more(board, seen, 0), "no check on load"
    loaded = len(seen)
    back_into_view(board)
    assert more(board, seen, loaded), "no check on coming back into view"
    again = len(seen)
    back_into_view(board)
    assert more(board, seen, again), "no check the second time it came back into view"


def test_WEB_47_no_check_while_a_sign_in_dialog_is_open(board, container, tmp_path):
    """WEB-47: while the dashboard's "Signed out" dialog is open, coming back into view checks nothing."""
    claude(container, tmp_path, 1)
    board.reload()
    board.locator(ASK).wait_for()
    seen = checks(board)
    back_into_view(board)
    board.wait_for_timeout(1000)
    assert seen == [], f"checked while the sign-in dialog was open: {seen}"


def test_WEB_48_a_signed_out_claude_is_asked_about_with_sign_in_and_not_now(board, container, tmp_path):
    """WEB-48: the check finds Claude signed out: the dashboard asks whether to sign in to Claude
    again, with the answers "Sign in to Claude" and "Not now"."""
    claude(container, tmp_path, 1)
    board.reload()
    ask = board.locator(ASK)
    ask.wait_for()
    assert ask.get_by_role("button", name="Sign in to Claude").is_visible()
    assert ask.get_by_role("button", name="Not now").is_visible()
    assert "sign in to claude" in ask.inner_text().lower()


def test_WEB_48_a_signed_in_claude_is_not_asked_about(board, container, tmp_path):
    """WEB-48: the check finds Claude signed in: the dashboard does not ask."""
    claude(container, tmp_path, 0)
    reloaded(board)
    assert not asked(board)


def test_WEB_49_not_now_holds_across_reloads_until_claude_is_seen_signed_in(board, container, tmp_path):
    """WEB-49: after **Not now**, the dashboard does not ask again in that browser, reloads included,
    until a check has found Claude signed in; signed out again after that, it asks."""
    claude(container, tmp_path, 1)
    board.reload()
    board.locator(ASK).get_by_role("button", name="Not now").click()
    reloaded(board)
    assert not asked(board), "asked again after Not now, on a reload"
    back_into_view(board)
    assert not asked(board, 1000), "asked again after Not now, on coming back into view"
    claude(container, tmp_path, 0)
    reloaded(board)  # a check finds Claude signed in
    assert not asked(board)
    claude(container, tmp_path, 1)
    board.reload()
    board.locator(ASK).wait_for(timeout=10000)  # signed out once more: asked again


def test_WEB_48_WEB_49_not_now_holds_in_that_browser_only(board, browser, container, tmp_path):
    """WEB-48, WEB-49: **Not now** answered in one browser: another browser is asked all the same."""
    claude(container, tmp_path, 1)
    board.reload()
    board.locator(ASK).get_by_role("button", name="Not now").click()
    other = browser.new_context()
    try:
        page = other.new_page()
        page.goto(board.base)
        page.locator(ASK).wait_for(timeout=10000)
    finally:
        other.close()


def test_WEB_250_a_check_that_cannot_tell_does_not_ask(board, container, tmp_path):
    """WEB-250, SBX-59: `claude auth status` cannot be run (there is a login, and no image of the agent's to check it in): the
    check cannot tell, and the dashboard does not ask."""
    claude(container, tmp_path, None)
    seen = checks(board)
    reloaded(board)
    board.wait_for_selector("a .num")
    assert not asked(board, 2000)
    assert seen, "the page made no check at all"
    assert container.of("status"), "WEB-47: the check asked for no container of the agent's image"


# --- WEB-339 ------------------------------------------------------------------------------------------

def sign_in(board, tmp_path):
    """The dashboard, on a machine without a login, asks whether to sign in; answered with Sign in to Claude."""
    (tmp_path / ".claude/.credentials.json").unlink()
    board.reload()
    board.locator(ASK).get_by_role("button", name="Sign in to Claude").click()


def only_the_board(board) -> bool:
    """Whether every other tab the click opened is closed again."""
    for _ in range(200):
        if board.context.pages == [board]:
            return True
        board.wait_for_timeout(50)
    return False


def test_WEB_339_a_first_sign_in_shows_the_build_in_its_dialog_and_offers_the_link_there(board, container, tmp_path):
    """WEB-339, SBX-58: no image of the agent's: while it is built no empty tab is left open; the sign-in's dialog says that the agent's image is being built first and shows what the build prints as it prints it; no link yet. Once the address is there the dialog has it as a link, which opens in a new tab, the dashboard staying; the code
    given in the dialog signs in."""
    container.build = ["Step 1/2 : FROM debian\n", "Step 2/2 : RUN install the agent\n"]
    container.go.clear()
    sign_in(board, tmp_path)
    dialog = board.locator(DIALOG)
    dialog.get_by_text("RUN install the agent").wait_for(timeout=30000)
    said = dialog.inner_text()
    assert "FROM debian" in said and "image" in said.lower() and "buil" in said.lower().replace("step", ""), f"WEB-339: {said}"
    assert only_the_board(board), f"WEB-339: a tab stays empty: {[p.url for p in board.context.pages]}"
    link = dialog.locator(f"a[href='{container.link}']")
    assert link.count() == 0, "WEB-339: a link before there is one"
    container.go.set()
    link.wait_for(timeout=30000)
    before = board.url
    with board.context.expect_page() as tab:
        link.click()
    tab.value.wait_for_url(container.link)
    tab.value.close()
    assert board.url == before, "WEB-339: the link took the dashboard's place"
    dialog.get_by_role("textbox", name="Code").fill(CODE)
    dialog.locator("button[type=submit]").click()
    dialog.wait_for(state="hidden", timeout=30000)
    left = json.loads((tmp_path / ".claude/.credentials.json").read_text())
    assert left.get("claudeAiOauth") == json.loads(LOGIN)["claudeAiOauth"], f"USR-23: {left}"


def test_WEB_339_a_build_that_fails_is_said_in_the_dialog_with_its_last_lines(board, container, tmp_path):
    """WEB-339, SBX-58: the build fails: the dialog says so and shows the build's last lines; no tab is left open and no link offered; the dashboard goes on."""
    container.build = ["Step 1/2 : FROM debian\n", "npm error network timeout\nexit code: 1\n"]
    container.fails = "the image was not built:\nnpm error network timeout\nexit code: 1"
    sign_in(board, tmp_path)
    dialog = board.locator(DIALOG)
    dialog.get_by_text("npm error network timeout").first.wait_for(timeout=30000)
    dialog.get_by_text("exit code: 1").first.wait_for(timeout=30000)
    alert = dialog.get_by_role("alert")
    for _ in range(200):
        if alert.inner_text().strip():
            break
        board.wait_for_timeout(50)
    assert alert.inner_text().strip(), f"WEB-339: the dialog does not say that the build failed: {dialog.inner_text()}"
    assert only_the_board(board) and dialog.locator(f"a[href='{container.link}']").count() == 0
