"""Acceptance: a sign-in that shows a code (REQUIREMENTS.md › Web UI: WEB-344, WEB-47, WEB-48, WEB-72; AGT-93, USR-23), as Copilot's is, in a real browser on the dashboard (`board`). Copilot's program runs in a container that the
sandbox service is asked for (AGS-16), which is played here (acceptance/sign_ins.py): it prints an address and a code, and ends once the code was typed in there (`typed`)."""
import json
import re
import time

import pytest

from acceptance.entered import Kept, keep_login, login_of
from acceptance.sign_ins import signing

SHOWN = "WDJB-MJHT"
LEFT = {"lastLoggedInUser": {"host": "https://github.com", "login": "me"}, "copilotTokens": {"https://github.com:me": "gho_of-the-new-login"}}
ASK = "dialog:has-text('Signed out')"
DIALOG = "dialog[open]"
BUTTON = re.compile("^Sign in to .*Copilot")


@pytest.fixture
def container(board, tmp_path):
    """The sign-in's container, played, on a dashboard whose project group `home` runs Copilot with no `auth` in its profile, no login of Copilot being kept, and Claude signed in."""
    with signing(tmp_path, board.base + "/?copilot-signin") as played:
        played.shown, played.login, played.signed = SHOWN, json.dumps(LEFT).encode(), lambda data: True
        keep_login(tmp_path, "copilot", None)
        kept = Kept(tmp_path)
        (kept / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"claude": {"profiles": [{"name": "p"}]}, "copilot": {"profiles": [{"name": "q"}]}}}))
        (kept / "groups/home.json").write_text(json.dumps({"agent": "copilot", "agentProfile": "q"}))
        yield played
        played.typed.set()


def starts(board):
    """The dashboard asks whether to sign in to Copilot (WEB-48), answered so: the sign-in's dialog, once it shows the code."""
    board.reload()
    ask = board.locator(ASK)
    try:
        ask.wait_for(timeout=30000)
    except Exception:
        raise AssertionError("WEB-47, WEB-48, AGT-93: a project group runs Copilot on its login, none is kept, and the dashboard does not ask whether to sign in to it") from None
    assert ask.get_by_role("button", name="Not now").is_visible()
    ask.get_by_role("button", name=BUTTON).click()
    dialog = board.locator(DIALOG)
    try:
        dialog.get_by_text(SHOWN).wait_for(timeout=30000)
    except Exception:
        raise AssertionError(f"WEB-344: the dialog does not show the code {SHOWN}: {dialog.inner_text()[:800]}") from None
    return dialog


def test_WEB_344_AGT_93_a_sign_in_that_shows_a_code_shows_it_with_the_pages_link_and_asks_for_none(board, container, tmp_path):
    """WEB-344, WEB-48, WEB-72: Copilot's program prints an address and a code: the sign-in's dialog shows that code and the address as a link, which opens in a new tab; there is no field for a code; no other tab was opened by the click.
    Within 2 s of the program's end, with status 0 and a login left, the dialog closes, and the agent service keeps that login."""
    dialog = starts(board)
    link = dialog.locator(f"a[href='{container.link}']")
    assert link.count() == 1, f"WEB-344: the dialog has no link to the sign-in's page: {dialog.inner_html()[:1500]}"
    assert dialog.get_by_role("textbox").count() == 0, "WEB-344: the dialog asks for a code"
    assert board.context.pages == [board], f"WEB-72: a tab was opened for a sign-in that shows a code: {[p.url for p in board.context.pages]}"
    with board.context.expect_page() as tab:
        link.click()
    tab.value.wait_for_url(container.link)
    tab.value.close()
    assert dialog.is_visible(), "WEB-344: the dialog went before the code was typed in"
    ended = time.monotonic()
    container.typed.set()
    try:
        dialog.wait_for(state="hidden", timeout=20000)
    except Exception:
        raise AssertionError(f"WEB-344: the program has ended with a login left, and the dialog did not close: {dialog.inner_text()[:800]}") from None
    took = time.monotonic() - ended
    assert took <= 2.5, f"WEB-344: the dialog closed {took:.1f} s after the program's end"
    assert json.loads(login_of(tmp_path, "copilot") or b"null") == LEFT, "USR-23: the login that the sign-in left is not kept"
    board.reload()
    board.wait_for_timeout(1500)
    assert not board.locator(ASK).is_visible(), "WEB-48: asked again though Copilot is signed in"


@pytest.mark.parametrize("how", ["status 1", "no login"])
def test_WEB_344_USR_23_a_sign_in_that_shows_a_code_and_fails_says_why_in_its_dialog(board, container, tmp_path, how):
    """WEB-344, USR-23: the program ends with status 1, or with 0 and leaves no login: within 2 s the dialog says that the sign-in failed, and stays; none is kept."""
    dialog = starts(board)
    container.status, container.login = (1, container.login) if how == "status 1" else (0, None)
    container.typed.set()
    alert = dialog.get_by_role("alert")
    for _ in range(25):
        if alert.count() and alert.first.inner_text().strip():
            break
        board.wait_for_timeout(100)
    assert alert.count() and alert.first.inner_text().strip(), f"WEB-344: the dialog does not say why the sign-in failed: {dialog.inner_text()[:800]}"
    assert dialog.is_visible() and login_of(tmp_path, "copilot") is None


def test_WEB_49_not_now_holds_for_each_agent_by_itself(board, container, tmp_path):
    """WEB-48, WEB-49: **Not now** for Copilot: it is not asked about again on a reload; Claude, signed out from then on, is."""
    board.reload()
    ask = board.locator(ASK)
    try:
        ask.wait_for(timeout=30000)
    except Exception:
        raise AssertionError("WEB-47, WEB-48: the dashboard does not ask whether to sign in to Copilot") from None
    ask.get_by_role("button", name="Not now").click()
    board.reload()
    board.wait_for_timeout(3000)
    assert not ask.is_visible(), "WEB-49: asked again after Not now"
    keep_login(tmp_path, "claude", None)
    (tmp_path / ".claude/.credentials.json").unlink(missing_ok=True)
    board.reload()
    try:
        ask.wait_for(timeout=30000)
    except Exception:
        raise AssertionError("WEB-48, WEB-49: Claude is signed out, and after Not now for Copilot it is not asked about") from None
    assert ask.get_by_role("button", name="Sign in to Claude").is_visible(), f"WEB-49: {ask.inner_text()}"
