"""The web UI in a real browser (side chats, the panels dragged and put away, and a message written while a resumed session boots), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import json
import subprocess

from support.browser import opens_tab


def test_side_chats_are_asked_beside_the_chat_and_the_panels_are_dragged_and_put_away(board):
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    ends = lambda sel: tab.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }")  # noqa: E731
    width = lambda sel: round(ends(sel)[1] - ends(sel)[0])  # noqa: E731
    # Three columns on a desk: the changed files, the chat, its side chats.
    tab.wait_for_selector("#sidechat .say:has-text('An earlier side answer.')")  # the one the resumed run kept
    assert ends("#changes")[1] <= ends("#scroll")[0] and ends("#scroll")[1] <= ends("#sidechat")[0]
    assert tab.inner_text("#sidechat .tab.on") == "What was asked beside it"
    # A question there is answered there: the conversation hears nothing of it.
    tab.fill("#sidechat textarea", "why main?")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert "why main?" not in tab.inner_text("#log") and tab.inner_text("header .state") == "Idle"
    # Another one, a tab of its own, lit while it is answered; Esc in its field stops its turn only.
    tab.click("#sidechat button[aria-label='New side chat']")
    assert tab.inner_text("#sidechat .tab.on") == "New question" and tab.locator("#sidechat .log > *").count() == 0
    tab.keyboard.type("wait long")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#sidechat .tab.on:has-text('wait long') .lamp.working")
    tab.wait_for_selector("#sidechat .think:has-text('Thinking')")  # nothing said yet: it says it is at it
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#sidechat .say:has-text('About “wait long”')")
    assert not tab.is_visible("#sidechat .think")
    assert {"type": "interrupt", "side": "2"} in [json.loads(line) for line in board.commands.read_text().splitlines()]
    tab.click("#sidechat [role=tab]:has-text('What was asked')")  # back to the first, with all that was said in it
    assert tab.locator("#sidechat .you").all_inner_texts() == ["What was asked beside it", "why main?"]
    tab.keyboard.press("ArrowRight")  # the arrows walk the tabs
    assert tab.inner_text("#sidechat .tab.on") == "wait long"
    tab.click("#sidechat .tab.on button[aria-label^='Close']")
    tab.wait_for_function("document.querySelectorAll('#sidechat .tab').length === 1")
    tab.reload()  # they are the session's, not the page's
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert tab.locator("#sidechat .tab").count() == 1
    tab.wait_for_selector("#changes .file")

    # A panel is as wide as its edge is dragged, or moved with the arrow keys; a double click undoes it.
    assert (width("#pane-right"), width("#pane-left")) == (380, 300)
    edge = tab.locator("#pane-right [role=separator]")
    x = ends("#pane-right")[0]
    tab.mouse.move(x, 400)
    tab.mouse.down()
    tab.mouse.move(x - 100, 400, steps=4)
    tab.mouse.up()
    assert width("#pane-right") == 480 and edge.get_attribute("aria-valuenow") == "480"
    edge.press("ArrowRight")
    assert width("#pane-right") == 464
    tab.locator("#pane-left [role=separator]").press("Home")
    assert width("#pane-left") == 200
    edge.dblclick()
    assert width("#pane-right") == 380
    # Put away from the tab on its edge, by the chat and over neither head, the chat takes its room; the
    # browser keeps both. The header's button, there only while a panel is away, brings it back; the
    # focus goes between the two.
    for side, edge in (("left", 1), ("right", 0)):
        hide = ends(f"#hide-{side}")
        assert hide[0] < ends(f"#pane-{side}")[edge] < hide[1]
    assert ends("#changes .head b")[1] < ends("#changes .head b + *")[0]  # its count where the head ends, room made for nothing
    assert ends("#pane-left")[1] - ends("#changes .head b + *")[1] < 20
    before = width("#scroll")
    assert tab.is_hidden("header .pane-toggle")
    tab.click("#pane-right button[aria-label='Hide side chats']")
    assert tab.is_hidden("#sidechat") and width("#scroll") == before + 380
    assert tab.evaluate("document.activeElement.getAttribute('aria-label')") == "Show side chats"
    tab.reload()
    tab.wait_for_selector("#changes .file")
    assert tab.is_hidden("#sidechat") and width("#pane-left") == 200
    tab.click("#pane-left button[aria-label='Hide changed files']")
    assert tab.is_hidden("#changes") and width("#scroll") == 1400
    tab.click("header button[aria-label='Show side chats']")
    tab.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert tab.evaluate("document.activeElement.getAttribute('aria-label')") == "Hide side chats"
    assert tab.is_hidden("header button[aria-label='Show side chats']") and tab.is_visible("header button[aria-label='Show changed files']")
    # Narrower: no panels, the side chats open in a tab of their own from their button in the header.
    tab.set_viewport_size({"width": 400, "height": 800})
    assert tab.is_hidden("#sidechat") and tab.is_hidden("header .pane-toggle")
    with tab.context.expect_page() as opened:
        tab.click("header button[aria-label='Side chats']")
    opened.value.wait_for_selector("#sidechat .say:has-text('About “why main?”')")
    assert tab.is_hidden("#sidechat")


def test_a_message_written_while_a_resumed_session_boots_is_shown(board):
    board.hold.write_text("")
    s = board.resume()
    tab = opens_tab(board, lambda: board.evaluate(f"window.open('/chat#{s['id']}')"))
    tab.wait_for_selector(".boot.starting .spin")
    tab.fill("#input", "go on please")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you.queued:has-text('go on please')")
    board.hold.unlink()
    tab.wait_for_selector(".say:has-text('Done with “go on please”.')")
    assert tab.locator("#log .you").all_inner_texts() == ["What was said before the resume", "go on please"]
