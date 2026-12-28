"""Acceptance: the Agents sheet (REQUIREMENTS.md: WEB-71, WEB-72, AGS-16): each agent's section with whether it is signed in and the button that signs in, in a real browser on the dashboard (`board`)."""
import re

import pytest

from acceptance.entered import keep_login
from acceptance.sign_ins import signing

AGENTS = {"claude": "Claude", "copilot": "Copilot"}  # the agents that have a sign-in, by a word of what each is called


def section(board, agent):
    """The agent's section of the Agents sheet, opened from the board: its card."""
    if not board.query_selector("dialog[open] form h2:text-is('Agents')"):
        board.click("button[aria-label='Agents']")
        board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
    entry = board.locator("dialog[open] [data-nav^='agents-']", has_text=re.compile(AGENTS[agent]))
    assert entry.count() == 1, f"WEB-71: the Agents sheet has no section of {agent}: {board.inner_text('dialog[open]')[:800]}"
    entry.click()
    return board.locator(f"dialog[open] [data-card='{entry.get_attribute('data-nav')}']")


def button(card, agent):
    found = card.get_by_role("button", name=re.compile(f"^Sign in to .*{AGENTS[agent]}"))
    assert found.count() == 1, f"WEB-71: the section of {agent} has no button that signs in to it: {card.inner_text()[:800]}"
    return found


def test_WEB_72_sign_in_to_claude_runs_claude_auth_login_and_a_new_tab_goes_to_the_address_it_prints(board, tmp_path):
    """WEB-72, AGS-16: Claude's Sign in to Claude (the Agents sheet) runs `claude auth login`, in the container that the sandbox service is asked for
    (played: acceptance/sign_ins.py), and a new tab goes to the address it printed."""
    address = board.base + "/?signed-in-here"
    with signing(tmp_path, address) as container:
        card = section(board, "claude")
        with board.context.expect_page() as tab:
            button(card, "claude").click()
        tab.value.wait_for_url(address)
        tab.value.close()
        assert [a["args"]["command"] for a in container.of("login")] == [["claude", "auth", "login"]], container.asked


@pytest.mark.parametrize("agent", AGENTS)
def test_WEB_71_AGS_17_an_agents_section_says_whether_it_is_signed_in_and_has_the_button_that_signs_in(board, tmp_path, agent):
    """WEB-71, AGS-17: each agent with a sign-in has in its section of the Agents sheet whether it is signed in, and the button: signed in while the login that is kept is taken, signed out once none is kept."""
    with signing(tmp_path, board.base) as container:
        container.signed = lambda data: True
        card = section(board, agent)
        button(card, agent)
        try:
            card.get_by_text("Signed in", exact=True).wait_for(timeout=30000)
        except Exception:
            raise AssertionError(f"WEB-71: the login of {agent} that is kept is taken, and its section does not say that it is signed in: {card.inner_text()[:800]}") from None
        board.click("dialog[open] button:text-is('Cancel')")
        keep_login(tmp_path, agent, None)
        card = section(board, agent)
        try:
            card.get_by_text("Signed out", exact=True).wait_for(timeout=30000)
        except Exception:
            raise AssertionError(f"AGS-17: no login of {agent} is kept, and its section does not say that it is signed out: {card.inner_text()[:800]}") from None


def test_WEB_71_no_agents_section_has_a_setting_of_a_directory_of_the_users(board):
    """WEB-71 (SET-07, SET-08, SET-11, SET-12 are gone): nothing of the user's home is mounted any more: no agent's section offers a config directory of the user's to copy, nor a switch for it."""
    for agent in AGENTS:
        card = section(board, agent)
        names = card.evaluate("c => [...c.querySelectorAll('[name]')].map(e => e.getAttribute('name'))")
        assert not [n for n in names if n.endswith((".homeMount", ".homeDir"))], f"SET-07, SET-11: {agent}: {names}"
