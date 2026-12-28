"""The web UI in a real browser (a session's chat: what the agent says and does, its commands, calls, messages and questions; fonts and day or night), on the dashboard of
tests/support/board.py (`board`)."""
import json

from support.browser import new_session, opens_tab, state
from support.poll import until


def test_a_chat_draws_what_the_agent_says_and_does(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "change main")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".turn")
    # Its prose is markdown, built as elements.
    said = tab.locator(".say").last
    assert said.locator("h2").inner_text() == "What changed" and said.locator(".code .lang").inner_text() == "python"
    assert tab.inner_text(".think") == "Thought" and tab.query_selector("details.think, .think summary") is None  # a line: nothing to open

    # What it did: a line per tool call, runs of them in one box; open one for what went in and came back.
    lines = [" ".join(t.inner_text().split()) for t in tab.query_selector_all("#log > .tools > .tool > summary")]
    assert lines == ["✓ Read /workspace/src/app.py", "✓ Edit /workspace/src/app.py", "✓ Subagent Check the callers",
                     "✓ Run python -m pytest -q"]
    tab.click(".tool:has-text('Edit') > summary")
    diff = tab.locator(".tool:has-text('Edit') .diff")
    assert [(r.get_attribute("class"), r.inner_text()) for r in diff.locator("span").element_handles()] == [
        ("same", "def main():"), ("del", "    return 1"), ("add", "    return 2")]
    tab.click(".tool:has-text('Subagent') > summary")  # a subagent's own calls, inside the call that started it
    assert "Search main\\( in src" in " ".join(tab.inner_text(".tool:has-text('Subagent') .kids .tool summary").split())
    tab.click(".tool:has-text('Run') > summary")
    assert tab.inner_text(".tool:has-text('Run') .body pre >> nth=1") == "3 passed in 0.12s"

    assert tab.inner_text(".turn") == "4 s · $0.10 · 3% context"
    assert " ".join(tab.inner_text("#plan summary").split()) == "Plan All done 3 of 3"
    assert tab.inner_text("header .who span") == f"proj / {state(board)[0]['run_id']} / {board.agent}, fable"

    assert tab.query_selector("#suggest") is None  # no next prompt is offered
    tab.fill("#input", "now fail")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".note.error:has-text('The API did not answer.')")
    assert tab.locator(".tool.failed pre.err").text_content().startswith("1 failing")  # folded, and marked

    tab.reload()  # a page opened later starts from the whole conversation
    tab.wait_for_selector(".note.error")
    assert tab.locator("#log .you").all_inner_texts() == ["change main", "now fail"]
    assert tab.locator("#log > .tools > .tool").count() == 6 and tab.locator(".turn").count() == 2


def test_a_chat_offers_the_agents_commands_models_and_efforts_and_can_interrupt_it(board):
    """WEB-213, WEB-214, WEB-216: the model and the effort it runs on, each a dropdown, a pick told its agent."""
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(f"header .who span:has-text('{board.agent}, fable')")
    assert (tab.input_value("#model"), tab.input_value("#effort")) == ("fable", "medium")
    assert tab.locator("#model option").all_inner_texts() == ["Fable (Fable 5.2)", "Opus (Opus 5.5)"]
    assert tab.locator("#effort option").all_inner_texts() == ["low", "medium", "high"]
    # The page heard its models as the agent said them; the server, which checks a pick against them, gathers changes for a moment first.
    assert until(lambda: state(board)[0]["model"] == "fable"), "the server never had what the agent offers"
    tab.select_option("#model", "opus")
    tab.wait_for_selector(f"header .who span:has-text('{board.agent}, opus')")  # the agent took it
    tab.select_option("#effort", "high")

    tab.type("#input", "/")  # its commands and skills, as in the terminal
    assert tab.locator("#menu button b").all_inner_texts() == ["/compact", "/review", "/context"]

    tab.fill("#input", "a long task\nover two lines")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".tool.running:has-text('sleep 600') .spin")  # the step it is on turns
    # and nothing else: not a line at the bottom, nor the thinking before it, though it only streamed
    assert tab.locator(".spin").count() == 1 and tab.query_selector("#tail") is None
    assert tab.inner_text(".think") == "Thought"
    assert tab.inner_text(".you") == "a long task\nover two lines"
    assert tab.is_visible("#halt")
    board.wait_for_selector(".window.working .doing.tool:has-text('Bash: Wait a long time')")
    tab.keyboard.press("Escape")  # as in the terminal
    tab.wait_for_selector(".tool.failed:has-text('sleep 600')")
    tab.wait_for_selector("#halt", state="hidden")
    tab.wait_for_selector(".spin", state="detached")  # nothing works: nothing turns
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent == [{"type": "model", "id": "opus"}, {"type": "effort", "level": "high"},
                    {"type": "prompt", "text": "a long task\nover two lines"}, {"type": "interrupt"}]


def test_a_call_the_agent_waits_on_can_be_sent_to_the_background_or_stopped_where_it_runs(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "a long one")
    tab.keyboard.press("Enter")
    running = ".tool.running:has-text('sleep 600')"
    tab.wait_for_selector(f"{running} button[aria-label='Run in the background']")
    assert tab.is_visible(f"{running} button[aria-label='Stop it']")
    tab.click(f"{running} button[aria-label='Run in the background']")  # not the line's own click: it stays folded
    tab.wait_for_selector(".tool.done:has-text('sleep 600')")
    assert tab.locator(".tool details[open], .tool[open]").count() == 0
    tab.wait_for_selector("#tasks summary:has-text('1 running')")  # it runs on, down there
    assert tab.locator(".tool button[aria-label='Run in the background']").count() == 0  # nothing left to hold
    tab.wait_for_selector("header .state.idle")

    tab.fill("#input", "another long one")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(f"{running} button[aria-label='Stop it']")
    tab.click(f"{running} button[aria-label='Stop it']")
    tab.wait_for_selector(".tool.failed:has-text('sleep 600')")
    tab.wait_for_selector(".say:has-text('The command was stopped.')")
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent == [{"type": "prompt", "text": "a long one"}, {"type": "background", "id": "b1"},
                    {"type": "prompt", "text": "another long one"}, {"type": "task", "id": "fg2"}]


def test_a_message_shows_at_once_turns_while_it_goes_and_can_be_sent_again_when_it_could_not(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.ok")
    held = []
    tab.route("**/messages", lambda r: held.append(r))  # the server does not answer, for now
    tab.fill("#input", "hello there")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.sending:has-text('hello there') + .sent-state.sending .spin")  # in the column at once, turning
    assert tab.input_value("#input") == ""
    held[0].fulfill(status=503, content_type="application/json", body='{"error": "the server is away"}')
    tab.wait_for_selector(".you.failed:has-text('hello there')")
    assert "Not sent" in tab.inner_text(".sent-state.failed") and "the server is away" in tab.inner_text(".sent-state.failed")
    assert tab.locator(".you.sending").count() == 0 and not (board.commands.exists() and board.commands.read_text())
    tab.unroute("**/messages")
    tab.click(".sent-state.failed button:has-text('Retry')")
    tab.wait_for_selector(".turn")
    assert tab.locator(".you").count() == 1 and tab.locator(".you.failed, .you.sending, .sent-state").count() == 0
    assert [json.loads(line) for line in board.commands.read_text().splitlines()] == [{"type": "prompt", "text": "hello there"}]

    tab.route("**/messages", lambda r: r.fulfill(status=503, content_type="application/json", body='{"error": "away"}'))
    tab.fill("#input", "take it back")
    tab.keyboard.press("Enter")
    tab.click(".sent-state.failed button:has-text('Edit')")  # back in the field, to change it
    assert tab.input_value("#input") == "take it back" and tab.locator(".you").count() == 1


def test_a_question_is_answered_with_a_click_or_dismissed(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.fill("#input", "ask me")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ask .options button >> nth=1")
    assert tab.inner_text(".ask .q > b") == "Which database?" and tab.inner_text(".ask .q > small") == "Storage"
    tab.click(".ask .options button:has-text('SQLite')")
    tab.wait_for_selector(".say:has-text('Going with SQLite.')")
    assert " ".join(tab.inner_text(".ask.settled").split()) == "Which database? SQLite"

    tab.fill("#input", "ask once more")
    tab.keyboard.press("Enter")
    tab.click(".ask:not(.settled) button:has-text('Dismiss')")
    tab.wait_for_selector(".say:has-text('Dismissed, so I chose myself.')")
    assert " ".join(tab.locator(".ask.settled").last.inner_text().split()) == "Which database? Dismissed"


def test_no_page_load_waits_on_googles_font_stylesheet(board, browser):
    """#409: every browser context the tests open (conftest.py) serves it from a stand-in, an empty one."""
    for context in (board.context, browser.new_context()):
        tab = context.new_page()
        with tab.expect_response("https://fonts.googleapis.com/**") as got:
            tab.goto(board.base)
        assert got.value.text() == ""
        tab.close()


def test_the_pages_follow_the_browsers_day_or_night_unless_one_is_pinned(board):
    paper = lambda page: page.evaluate("getComputedStyle(document.body).backgroundColor")  # noqa: E731
    board.emulate_media(color_scheme="light")
    day = paper(board)
    board.emulate_media(color_scheme="dark")
    night = paper(board)
    assert day == "rgb(233, 234, 244)" and night == "rgb(27, 29, 54)"
    board.click(".top .theme button[aria-label='Day']")  # pinned: the browser's setting no longer decides
    assert paper(board) == day and board.get_attribute(".top .theme button[aria-label='Day']", "aria-pressed") == "true"
    tab = opens_tab(board, lambda: new_session(board))
    tab.emulate_media(color_scheme="dark")
    assert tab.evaluate("document.documentElement.dataset.theme") == "light"  # the chat wears it too
    tab.click(".theme button[aria-label='Follow the browser']")
    assert tab.evaluate("document.documentElement.dataset.theme") is None
    assert paper(tab) == "rgb(15, 17, 35)"
    # On a phone too, the chat's header holds the switch, under its More button (WEB-137).
    tab.set_viewport_size({"width": 375, "height": 700})
    assert tab.is_hidden("header .theme")
    tab.click("header button[aria-label='More']")
    tab.click("header .theme button[aria-label='Night']")
    assert tab.evaluate("document.documentElement.dataset.theme") == "dark"
