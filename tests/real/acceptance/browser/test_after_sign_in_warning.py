"""Acceptance: REQUIREMENTS.md › Web UI › Claude sign-in state, WEB-277: an agent's after-sign-in hook
that fails (AGT-81) after the user signed in on the dashboard leaves the sign-in signed in and shows
on the dashboard a warning naming the agent and the hook's failure message. In a real browser on the
dashboard (`board`, web/tests/e2e/conftest.py's, as it is), whose server runs from a copy of the
checkout (tmp_path/sandbox): its claude agent's agent.py is given an after-sign-in hook that raises,
and claude's sign-in runs in a container that is played (acceptance/sign_ins.py)."""
import json
import urllib.request

from acceptance.entered import keep_login, login_of
from acceptance.sign_ins import CODE, signing

ASK = "dialog:has-text('Signed out')"
CODE_DIALOG = "dialog[aria-labelledby]:has(input[name=code])"
BROKE = "the after-sign-in hook broke: token store unreachable"

# Appended to the copy's agents/claude/agent.py: its register() as it is, and an after-sign-in hook
# that raises (AGT-78, AGT-81).
FAILING_HOOK = f'''

_register_as_shipped = register


def register(api):
    _register_as_shipped(api)
    api.after_sign_in(_after_sign_in_that_fails)


def _after_sign_in_that_fails():
    raise RuntimeError({BROKE!r})
'''


def warning_shown(board) -> str:
    """The text of a warning on the dashboard that holds the hook's message and names the agent
    (claude): the innermost visible element holding the message, or an ancestor of it of under 600
    characters; "" for none."""
    return board.evaluate("""([message]) => {
        const holders = [...document.querySelectorAll('body *')].filter(e =>
            e.offsetParent !== null || getComputedStyle(e).position === 'fixed')
          .filter(e => (e.innerText || '').includes(message));
        const innermost = holders.filter(e => ![...e.children].some(c => holders.includes(c)));
        for (let e of innermost) {
            for (; e && e !== document.body; e = e.parentElement) {
                const text = e.innerText || '';
                if (text.length >= 600) break;
                if (/claude/i.test(text)) return text;
            }
        }
        return '';
    }""", [BROKE])


def test_WEB_277_a_failing_after_sign_in_hook_is_warned_of_on_the_dashboard_and_the_sign_in_stays(board, tmp_path):
    """WEB-277: signed in on the dashboard (the "Signed out" dialog's Sign in to Claude, the code
    given), the claude agent's after-sign-in hook raising: the dashboard shows a warning naming the
    agent (claude) and the hook's failure message, and the sign-in stays signed in (the server's
    claude is not signed out, and the server says it is signed in)."""
    agent_py = tmp_path / "sandbox/agents/claude/agent.py"
    assert "def register(api):" in agent_py.read_text()
    agent_py.write_text(agent_py.read_text() + FAILING_HOOK)
    page = board.base + "/?claude-signin"  # where the container's claude sends you to sign in: a page that loads
    keep_login(tmp_path, "claude", None)  # signed out (AGS-17)
    (tmp_path / ".claude/.credentials.json").unlink(missing_ok=True)  # where the version before had it
    with signing(tmp_path, page) as container:
        board.reload()
        ask = board.locator(ASK)
        ask.wait_for()
        with board.context.expect_page() as tab:
            ask.get_by_role("button", name="Sign in to Claude").click()
        tab.value.wait_for_url(page)
        tab.value.close()
        board.get_by_role("textbox", name="Code").fill(CODE)
        board.click(f"{CODE_DIALOG} button[type=submit]")

        shown = ""
        for _ in range(100):  # up to 10 s for the warning
            shown = warning_shown(board)  # in the page itself (its notices), not in a browser popup
            if shown:
                break
            board.wait_for_timeout(100)
        assert shown, f"no warning naming claude and {BROKE!r} on the dashboard, showing: {board.inner_text('body')[:1500]}"

        assert b"of-the-new-login" in (login_of(tmp_path, "claude") or b""), "AGS-08, WEB-277: the login that the sign-in left is not kept"
        assert not [a for a in container.asked if "logout" in a["args"]["command"]], container.asked
        with urllib.request.urlopen(board.base + "/api/agents/claude/sign-in-status", timeout=30) as r:
            assert json.load(r)["signedIn"] is True
