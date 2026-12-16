"""Acceptance: REQUIREMENTS.md › Web UI › Claude sign-in state, WEB-277: an agent's after-sign-in hook
that fails (AGT-81) after the user signed in on the dashboard leaves the sign-in signed in and shows
on the dashboard a warning naming the agent and the hook's failure message. In a real browser on the
dashboard (`board`, web/tests/e2e/conftest.py's, as it is), whose server runs from a copy of the
checkout (tmp_path/sandbox): its claude agent's agent.py is given an after-sign-in hook that raises,
and the server's `claude` is a stand-in that signs in on any code."""
import json
import urllib.request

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


def claude(tmp_path, page):
    """The server's `claude`: `auth status` exits 0 once signed in ($HOME/.signed-in), 1 before;
    `auth login` prints the page to sign in at, reads the code and signs in; `auth logout` signs out.
    Each call is recorded in $HOME/claude-calls."""
    path = tmp_path / "bin/claude"
    path.write_text(f"""#!/bin/sh
echo "$*" >>"$HOME/claude-calls"
case "$2" in
  status) [ -e "$HOME/.signed-in" ] && exit 0; exit 1 ;;
  logout) rm -f "$HOME/.signed-in"; exit 0 ;;
  login) echo 'visit: {page}'; read c; touch "$HOME/.signed-in"; exit 0 ;;
esac
exit 0
""")
    path.chmod(0o755)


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
    page = board.base + "/?claude-signin"  # where the stand-in claude sends you to sign in: a page that loads
    claude(tmp_path, page)
    said = []  # what the page says in its own dialogs (alert, confirm), besides what it shows
    board.on("dialog", lambda d: said.append(d.message))

    board.reload()
    ask = board.locator(ASK)
    ask.wait_for()
    with board.context.expect_page() as tab:
        ask.get_by_role("button", name="Sign in to Claude").click()
    tab.value.wait_for_url(page)
    tab.value.close()
    board.get_by_role("textbox", name="Code").fill("the-code")
    board.click(f"{CODE_DIALOG} button[type=submit]")

    shown = ""
    for _ in range(100):  # up to 10 s for the warning
        shown = warning_shown(board) or next((m for m in said if BROKE in m and "claude" in m.lower()), "")
        if shown:
            break
        board.wait_for_timeout(100)
    assert shown, (f"no warning naming claude and {BROKE!r} on the dashboard; the page said {said}, "
                   f"showing: {board.inner_text('body')[:1500]}")

    assert (tmp_path / ".signed-in").exists(), "the server's claude was signed out"
    calls = (tmp_path / "claude-calls").read_text().split("\n")
    assert not [c for c in calls if "logout" in c], calls
    with urllib.request.urlopen(board.base + "/api/agents/claude/sign-in-status", timeout=30) as r:
        assert json.load(r)["signedIn"] is True
