"""Acceptance: REQUIREMENTS.md › Web UI › Claude sign-in state (WEB-47, WEB-48, WEB-49, WEB-250), in a
real browser on the dashboard (`board`, web/tests/e2e/conftest.py's, as it is). The server's Claude is
a stand-in `claude` on the server's PATH: `claude auth status` exits 0 (signed in) or 1 (signed out)."""
import os

STATUS = "/api/agents/claude/sign-in-status"
ASK = "dialog:has-text('Signed out')"


def claude(tmp_path, status):
    """The server's `claude`: `auth status` exits `status`; None: a file that cannot be run."""
    path = tmp_path / "bin/claude"
    path.write_text(f"#!/bin/sh\n[ \"$2\" = status ] && exit {status or 0}\necho 'visit: http://127.0.0.1:1/'\nread c\n")
    path.chmod(0o644 if status is None else 0o755)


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


def test_WEB_47_the_dashboard_checks_on_load_and_each_time_it_comes_back_into_view(board, tmp_path):
    """WEB-47: the dashboard asks the server whether its Claude is signed in when it loads, and again
    each time it comes back into view."""
    claude(tmp_path, 0)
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


def test_WEB_47_no_check_while_a_sign_in_dialog_is_open(board, tmp_path):
    """WEB-47: while the dashboard's "Signed out" dialog is open, coming back into view checks nothing."""
    claude(tmp_path, 1)
    board.reload()
    board.locator(ASK).wait_for()
    seen = checks(board)
    back_into_view(board)
    board.wait_for_timeout(1000)
    assert seen == [], f"checked while the sign-in dialog was open: {seen}"


def test_WEB_48_a_signed_out_claude_is_asked_about_with_sign_in_and_not_now(board, tmp_path):
    """WEB-48: the check finds Claude signed out: the dashboard asks whether to sign in to Claude
    again, with the answers "Sign in to Claude" and "Not now"."""
    claude(tmp_path, 1)
    board.reload()
    ask = board.locator(ASK)
    ask.wait_for()
    assert ask.get_by_role("button", name="Sign in to Claude").is_visible()
    assert ask.get_by_role("button", name="Not now").is_visible()
    assert "sign in to claude" in ask.inner_text().lower()


def test_WEB_48_a_signed_in_claude_is_not_asked_about(board, tmp_path):
    """WEB-48: the check finds Claude signed in: the dashboard does not ask."""
    claude(tmp_path, 0)
    reloaded(board)
    assert not asked(board)


def test_WEB_49_not_now_holds_across_reloads_until_claude_is_seen_signed_in(board, tmp_path):
    """WEB-49: after **Not now**, the dashboard does not ask again in that browser, reloads included,
    until a check has found Claude signed in; signed out again after that, it asks."""
    claude(tmp_path, 1)
    board.reload()
    board.locator(ASK).get_by_role("button", name="Not now").click()
    reloaded(board)
    assert not asked(board), "asked again after Not now, on a reload"
    back_into_view(board)
    assert not asked(board, 1000), "asked again after Not now, on coming back into view"
    claude(tmp_path, 0)
    reloaded(board)  # a check finds Claude signed in
    assert not asked(board)
    claude(tmp_path, 1)
    board.reload()
    board.locator(ASK).wait_for(timeout=10000)  # signed out once more: asked again


def test_WEB_48_WEB_49_not_now_holds_in_that_browser_only(board, browser, tmp_path):
    """WEB-48, WEB-49: **Not now** answered in one browser: another browser is asked all the same."""
    claude(tmp_path, 1)
    board.reload()
    board.locator(ASK).get_by_role("button", name="Not now").click()
    other = browser.new_context()
    try:
        page = other.new_page()
        page.goto(board.base)
        page.locator(ASK).wait_for(timeout=10000)
    finally:
        other.close()


def test_WEB_250_a_check_that_cannot_tell_does_not_ask(board, tmp_path):
    """WEB-250: `claude auth status` cannot be run (the server's `claude` is not executable): the
    check cannot tell, and the dashboard does not ask."""
    claude(tmp_path, None)
    assert not os.access(tmp_path / "bin/claude", os.X_OK)
    seen = checks(board)
    reloaded(board)
    board.wait_for_selector("a .num")
    assert not asked(board, 2000)
    assert seen, "the page made no check at all"
