"""Acceptance: REQUIREMENTS.md › Web UI › Session chat, WEB-333 (with SBX-44, SBX-45, and SBX-52 from step 1 of part 4.3b2 on): a message that has not reached the session's agent 2 s after it was accepted is shown as waiting, and, once the session has ended without it, as not delivered; in a real
browser, on the dashboard of web/tests/e2e/conftest.py (`board`), the run's process the stand-in bridge that confirms what it takes (tests/acceptance/bridge.py) and takes nothing while the test holds it.

Pinned here, beside what the chat has for a message on its way and one that could not be sent: the element after the message's own, `.sent-state`, with `role="status"`, says "Waiting" or "Not delivered"."""
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from support.harness import REPO
from acceptance.services import started_in

from acceptance import bridge

WAITING, UNDELIVERED = re.compile(r"\bwaiting\b", re.I), re.compile(r"\bnot delivered\b", re.I)


@pytest.fixture
def chat(board):
    """The chat of a session whose bridge confirms, ready: the page, `.says(what)` and `.goes_on(what)` what its bridge finds beside its notes, `.took()` what it has, `.write(text)` a message typed and sent."""
    sandbox = board.hold.parent
    notes = sandbox / "bridge.notes"
    # What a session's process is there (runs.command()): the bridge, whatever its arguments.
    main = sandbox / "src/interfaces/driver/host/__main__.py"
    main.write_text(f"#!{sys.executable}\nimport os\nos.execv({sys.executable!r}, [{sys.executable!r}, '-I', {str(REPO / 'tests/acceptance/bridge.py')!r}, {str(notes)!r}, '{{}}'])\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.goto(f"{board.base.rstrip('/')}/chat#{s['id']}")
    tab.wait_for_selector("#input:not([disabled])")
    tab.wait_for_selector("header .state:has-text('Idle'), header .state:has-text('Ready')", timeout=30_000)

    def write(text):
        tab.fill("#input", text)
        tab.keyboard.press("Enter")
        tab.wait_for_selector(f".you:has-text('{text}')")
    tab.says = lambda what, text="": Path(f"{notes}.{what}").write_text(text)
    tab.goes_on = lambda what: Path(f"{notes}.{what}").unlink()
    tab.took, tab.write = lambda: bridge.took(notes), write
    return tab


def state_of(tab, text: str) -> str:
    """What the chat says of the state of the message `text`: the text of the `.sent-state` right after it; "" for none."""
    return tab.evaluate("""text => {
        const you = [...document.querySelectorAll('.you')].find(e => e.textContent.trim() === text);
        const next = you && you.nextElementSibling;
        return next && next.matches('.sent-state[role=status]') && next.getClientRects().length ? next.textContent.trim() : '';
    }""", text)


def until(test, within: float):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if found := test():
            return found
        time.sleep(0.05)
    return test()


def test_WEB_333_a_message_the_agent_has_at_once_is_never_shown_as_waiting(chat):
    """WEB-333: a message that reaches the agent well within 2 s: nothing says that it waits, at any moment of 4 s."""
    chat.evaluate("""() => {
        window.__said = [];
        const look = () => document.querySelectorAll('.sent-state').forEach(e => window.__said.push(e.textContent));
        new MutationObserver(look).observe(document.body, {childList: true, subtree: true, characterData: true});
    }""")
    chat.write("take this")
    assert until(lambda: chat.took() == ["take this"], 20), f"SBX-44: {chat.took()}"
    chat.wait_for_timeout(4000)
    said = [text for text in chat.evaluate("window.__said") if WAITING.search(text) or UNDELIVERED.search(text)]
    assert not said and state_of(chat, "take this") == "", f"WEB-333: {said}"


def test_WEB_333_a_message_that_does_not_reach_the_agent_is_shown_as_waiting_until_it_does(chat):
    """WEB-333, SBX-44: the agent takes nothing: 2 s after the message was accepted, and not at once, the chat shows it as waiting, also in a page that is loaded anew; the agent goes on, and the message is shown as any other."""
    chat.says("hold")
    began = time.monotonic()
    chat.write("are you there")
    assert until(lambda: WAITING.search(state_of(chat, "are you there")), 15), f"WEB-333: not shown as waiting: {chat.inner_text('#log')[-300:]!r}"
    assert time.monotonic() - began >= 1.9, f"WEB-333: shown as waiting after {time.monotonic() - began:.1f} s"
    chat.reload()
    chat.wait_for_selector(".you:has-text('are you there')")
    assert until(lambda: WAITING.search(state_of(chat, "are you there")), 15), "WEB-333: not shown as waiting once the page was loaded anew"
    chat.goes_on("hold")
    assert until(lambda: chat.took() == ["are you there"], 30), f"SBX-44: {chat.took()}"
    assert until(lambda: state_of(chat, "are you there") == "", 15), f"WEB-333: it still says {state_of(chat, 'are you there')!r}"


def test_WEB_333_SBX_45_a_message_the_session_ended_without_is_shown_as_not_delivered(chat):
    """WEB-333, SBX-45: the agent has the first message, takes no more, and the session ends: the second is shown as not delivered, no longer as waiting, and the first is not; in a page that is loaded anew too."""
    chat.write("the first")
    assert until(lambda: chat.took() == ["the first"], 20)
    chat.says("hold")
    chat.write("the second")
    assert until(lambda: WAITING.search(state_of(chat, "the second")), 15), "WEB-333: not shown as waiting"
    chat.says("end", "0")
    chat.wait_for_selector("text=Session ended", timeout=30_000)
    for when in ("as it ended", "loaded anew"):
        assert until(lambda: UNDELIVERED.search(state_of(chat, "the second")), 15), f"WEB-333: {when}, not shown as not delivered: {state_of(chat, 'the second')!r}"
        assert not WAITING.search(state_of(chat, "the second")) and state_of(chat, "the first") == "", when
        chat.reload()
        chat.wait_for_selector(".you:has-text('the second')")


def test_SBX_52_WEB_333_a_message_not_delivered_is_shown_so_in_the_chat_after_a_terminal(chat, board, tmp_path):
    """SBX-52, WEB-333: a session ends without a message; its run is resumed in a terminal (run.sh --resume), which has no conversation, and that session ends and is forgotten, as run.sh does; resumed on the dashboard, the run's chat has the message, shown as not delivered and not as waiting, and its agent is not given it."""
    from acceptance.services import SANDBOX, ask
    home = tmp_path  # the board's machine

    def asked(op, **args):
        said = ask(home, op, args, name=SANDBOX[1])
        assert "ok" in said, f"the check itself: {op}: {said}"
        return said["ok"]
    chat.says("hold")
    chat.write("please do this")
    assert until(lambda: WAITING.search(state_of(chat, "please do this")), 15), "WEB-333: not shown as waiting"
    chat.says("end", "0")
    chat.wait_for_selector("text=Session ended", timeout=30_000)
    [before] = [s for s in asked("list") if s["ui"] == "chat"]
    terminal = asked("start", argv=[sys.executable, "-c", "print('up')"], **started_in(home, home), ui="terminal", run_id=before["run_id"], key=before["key"], meta=before["meta"], size=[24, 80])["session"]
    assert until(lambda: asked("get", id=terminal["id"])["exit"] is not None, 20), "the check itself: the terminal session goes on"


    def here():
        """The run's sessions as the web UI's server has them: it hears of what is done at the sandbox service a moment later."""
        with urllib.request.urlopen(f"{board.base.rstrip('/')}/api/state") as answer:
            return [s["id"] for s in json.load(answer)["sessions"] if s["run_id"] == before["run_id"]]
    # The terminal's first, and only then removed: gone from the server's list means heard of the removal, not that it never had it
    assert until(lambda: here() == [terminal["id"]], 20), f"the check itself: the server has {here()}, not the terminal {terminal['id']}"
    asked("remove", id=terminal["id"])
    assert until(lambda: here() == [], 20), f"the check itself: the server still has {here()}, removed at the sandbox service"
    chat.goes_on("hold")
    chat.goes_on("end")
    s = board.resume()
    tab = board.context.new_page()
    tab.goto(f"{board.base.rstrip('/')}/chat#{s['id']}")
    tab.wait_for_selector("#input:not([disabled])")
    assert until(lambda: UNDELIVERED.search(state_of(tab, "please do this")), 20), f"SBX-52: not shown as not delivered: {tab.inner_text('#log')[-300:]!r}"
    assert not WAITING.search(state_of(tab, "please do this")) and chat.took() == [], f"SBX-52: {state_of(tab, 'please do this')!r}, its agent has {chat.took()}"
