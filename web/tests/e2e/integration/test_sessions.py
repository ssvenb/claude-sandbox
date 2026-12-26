"""The web UI in a real browser (a session from its first message: its card, its window, its tab and lamp, and what waits on you), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import json

from support.browser import (
    again_opens_nothing,
    choices,
    icon,
    new_session,
    opens_tab,
    state,
)


def test_the_first_message_is_a_card_with_its_project_and_start_button_under_the_text(board):
    card, field = (board.locator(sel).bounding_box() for sel in (".starter", ".starter textarea"))
    button = lambda: board.locator(".starter .bar button[type=submit]").bounding_box()  # noqa: E731
    # The project's group, then its project (the group's one, as it is: no "All projects"), then its branch (WEB-155, WEB-206).
    assert board.text_content(".starter .bar .pick[aria-label=Group]") == "work"
    assert choices(board, "Group") == ["work", "home"]
    assert board.text_content(".starter .bar .project") == "proj"
    assert board.eval_on_selector_all(".starter .picks .pick, .starter .picks > span",
                                      "es => es.map(e => e.getAttribute('aria-label') || e.className)") == ["Group", "project", "Branch"]
    before = button()
    assert before["y"] >= field["y"] + field["height"] and before["y"] + before["height"] <= card["y"] + card["height"]
    board.fill(".starter textarea", "one\ntwo\nthree\nfour")
    assert board.locator(".starter").bounding_box()["height"] > card["height"] + 40
    assert button()["y"] > before["y"] + 40  # it stays on the card's bottom line
    # The rest is in a sidebar on the left on a desk, with no menu button.
    menu = board.locator("#board-menu").bounding_box()
    assert board.is_visible("#board-menu button[aria-label='General settings']") and not board.is_visible("button[aria-label='Menu']")
    entries = board.eval_on_selector_all("#board-menu button.term", "bs => bs.map(b => b.textContent)")
    assert entries == ["General", "Agents", "Projects", "Roles"]  # signing in and updating are in their sheets
    assert menu["x"] == 0 and menu["x"] + menu["width"] <= card["x"]
    # The colours are at the top right, not in the sidebar.
    theme = board.locator(".top .theme").bounding_box()
    assert not board.is_visible("#board-menu .theme") and theme["x"] > card["x"] + card["width"]
    # On a phone it is behind the menu button beside the card: closed until asked, and Esc closes it again.
    board.set_viewport_size({"width": 400, "height": 800})
    assert not board.is_visible("#board-menu")
    board.click("button[aria-label='Menu']")
    assert board.is_visible("#board-menu .theme") and board.is_visible("#board-menu button[aria-label='Roles']") and not board.is_visible(".top .theme")
    board.keyboard.press("Escape")
    assert not board.is_visible("#board-menu")


def test_a_running_session_is_a_window_with_its_stop_button_top_right(board):
    board.resume()
    board.wait_for_selector(".window.idle")  # its window is there before its agent has said how it is doing
    # How it is doing is the colour along its top, and nothing else: no dot, no word for it (WEB-320).
    assert board.query_selector(".window > .dot, .window > .lamp, .window .spin, .window .state") is None and "Idle" not in board.inner_text(".window")
    # A strip cut to the card's own rounded shape: a layer as large as the card, painted 4px deep.
    strip = board.eval_on_selector(".window.idle", "e => { const c = getComputedStyle(e, '::before'), r = e.getBoundingClientRect();"
                                   " return [c.backgroundImage, c.borderTopLeftRadius, Math.abs(parseFloat(c.width) - r.width) < 0.5]; }")
    assert strip[1:] == [board.eval_on_selector(".window", "e => getComputedStyle(e).borderTopLeftRadius"), True]
    assert "4px" in strip[0] and strip[0].startswith("linear-gradient(" +
        board.evaluate("(() => { const p = document.createElement('p'); p.style.color = 'var(--ok)'; document.body.append(p);"
                       " const c = getComputedStyle(p).color; p.remove(); return c; })()"))
    # Stop, then delete, in the window's top right corner.
    stop, delete, card = (board.locator(q).bounding_box() for q in
                          (".window button[aria-label='Stop session']", ".window button[aria-label='Delete session']", ".window"))
    assert stop["y"] - card["y"] < 20 and stop["x"] < delete["x"] and card["x"] + card["width"] - delete["x"] - delete["width"] < 20
    # Its badges (its preview; its pull request is on its branch's heading) in a row at its foot, under its name (WEB-320, WEB-321).
    badge, name = (board.locator(q).bounding_box() for q in (".window .badges a.badge >> nth=0", ".window .open"))
    assert card["y"] + card["height"] - badge["y"] - badge["height"] < 20 and badge["x"] - card["x"] < 30 and name["y"] + name["height"] <= badge["y"]
    board.click(".window button[aria-label='Stop session']")
    board.wait_for_selector(".window", state="detached")  # stopped, not opened


def test_the_dashboard_shows_the_sessions_waiting_on_you_first(board):
    board.fill(".starter textarea", "please ask me")  # starting a session is writing its first message
    asking = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    asking.wait_for_selector(".ask")
    board.resume()  # a second one, idle after its boot
    board.wait_for_selector(".window.idle")
    board.wait_for_selector(".window.question")
    # By branch: RUN's (its record's) first, the new one's not known yet last (WEB-164, WEB-166).
    first, second = board.query_selector(".window.question"), board.query_selector(".window.idle")
    assert "question" in first.get_attribute("class") and first.query_selector(".open").inner_text() == "please ask me"
    assert "An earlier answer." in second.query_selector(".doing").inner_text()  # idle: what it last said
    assert [c.get_attribute("aria-label")[:17] for c in second.query_selector_all("a.badge")] == ["preview The run's"]  # its pull requests: on its branch's heading (WEB-163)
    again_opens_nothing(board, lambda: board.click(".window.question .open"))  # its tab is open already
    assert board.input_value(".starter textarea") == ""

    asking.click(".ask .options button:has-text('Postgres')")
    board.wait_for_selector(".window.question", state="detached")
    assert board.locator(".window.idle").count() == 2


def test_a_session_has_one_tab_with_a_lamp_in_the_colour_of_what_its_agent_does(board):
    board.resume()
    board.wait_for_selector(".window.idle")  # booted and waiting: green
    tab = opens_tab(board, lambda: board.click(".window .open"))
    assert tab.url.endswith("/chat#" + state(board)[0]["id"])
    tab.wait_for_selector(".say:has-text('An earlier answer.')")  # a resumed run: its conversation so far
    assert tab.inner_text(".you") == "What was said before the resume"
    tab.wait_for_selector("header .state.idle")
    assert "#6fd3a2" in icon(tab) and "<circle" in icon(tab)
    again_opens_nothing(board, lambda: board.click(".window .open"))

    tab.fill("#input", "ask me something")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ask")  # the stand-in asks: violet, here and on the dashboard
    tab.wait_for_function("decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('#c69cff')")
    board.wait_for_selector(".window.question")
    assert tab.inner_text("header .state") == "Needs you"

    tab.click("button[aria-label='Stop session']")
    tab.click("[role=alertdialog] button.yes")  # asked in the page, not in a browser popup
    tab.wait_for_selector("text=Session ended")
    tab.wait_for_function("decodeURIComponent(document.querySelector('link[rel=icon]').href).includes('stroke')")
    assert tab.is_disabled("#input")
    board.wait_for_selector("ul.ended button[aria-label='Resume session']")  # listed on its project's panel
    assert " ".join(board.inner_text(".project h4:has-text('Sessions')").split()) == "Sessions 1"  # under its own header
    assert board.query_selector("details") is None and board.query_selector("text=1 ended") is None  # with nothing to unfold
    with tab.expect_navigation():  # resuming takes this tab to the run's new session
        tab.click(".over button:has-text('Resume')")
    tab.wait_for_selector("header .state.question")  # stopped mid-question, it carries on: asks again
    assert "carries on where it left off" in tab.inner_text("body")
    assert tab.url.endswith("#" + [s for s in state(board) if s["exit"] is None][0]["id"])
    assert len(state(board)) == 1  # the ended one is replaced: a run stays one session
    board.wait_for_selector("ul.ended", state="detached")


def test_the_first_message_is_written_while_the_sandbox_starts_and_sent_when_it_is_ready(board):
    board.hold.write_text("")  # the sandbox boots for as long as this is there
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.starting .spin")  # whatever loads, turns
    tab.wait_for_selector(".boot .line:has-text('Cloning into /workspace')")
    assert tab.locator("#log > *").count() == 1 and tab.get_attribute("#input", "placeholder") == "Message"  # no explanations
    assert tab.inner_text("header .state") == "Starting" and "stroke-dasharray" in icon(tab)
    assert tab.evaluate("document.activeElement.id") == "input"  # ready to type from the first moment
    tab.fill("#input", "change main")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued:has-text('change main')")
    assert tab.inner_text(".you.queued") == "change main"
    tab.fill("#input", "and a second one")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued >> nth=1")
    board.wait_for_selector(".window.starting .doing:text-is('2 messages waiting')")
    assert board.query_selector(".window .spin") is None  # its colour says it starts
    assert board.inner_text(".window .open") == "change main"  # a session is called what it was first asked
    assert not board.commands.exists()  # nothing reached the agent yet

    board.hold.unlink()
    tab.wait_for_selector(".boot.ok:has-text('Sandbox ready')")
    tab.wait_for_selector(".you.queued", state="detached")
    tab.wait_for_selector(".say:has-text('Done with “and a second one”.')")
    sent = [json.loads(line)["text"] for line in board.commands.read_text().splitlines()]
    assert sent == ["change main", "and a second one"]  # in the order they were written
    assert tab.title() == "change main · proj"
    tab.click(".boot summary")  # the boot's output is kept, folded away
    assert "🔐 gh auth login" in tab.inner_text(".boot pre")
