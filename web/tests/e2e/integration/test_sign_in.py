"""The web UI in a real browser (signing in to Claude from the pages), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
from support.browser import tool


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
    board.click(f"{ask} button[type=submit]")
    board.wait_for_selector(ask, state="hidden")
    board.wait_for_selector(".notices [role=status]:has-text('Signed in on the server.')")  # said in the page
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
