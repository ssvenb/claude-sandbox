"""Acceptance: the Agents sheet's Sign in to Claude (REQUIREMENTS.md: WEB-72, AGS-16), in a real browser on the dashboard (`board`)."""
from acceptance.sign_ins import signing


def test_WEB_72_sign_in_to_claude_runs_claude_auth_login_and_a_new_tab_goes_to_the_address_it_prints(board, tmp_path):
    """WEB-72, AGS-16: Claude's Sign in to Claude (the Agents sheet) runs `claude auth login`, in the container that the sandbox service is asked for
    (played: acceptance/sign_ins.py), and a new tab goes to the address it printed."""
    address = board.base + "/?signed-in-here"
    with signing(tmp_path, address) as container:
        board.click("button[aria-label='Agents']")
        board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
        with board.context.expect_page() as tab:
            board.click("[data-card='agents-claude-code'] button[aria-label='Sign in to Claude']")
        tab.value.wait_for_url(address)
        tab.value.close()
        assert [a["args"]["command"] for a in container.of("login")] == [["claude", "auth", "login"]], container.asked
