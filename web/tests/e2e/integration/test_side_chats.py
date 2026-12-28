"""The web UI in a real browser (a message written while a resumed session boots), on the dashboard of
tests/support/board.py (`board`)."""

from support.browser import opens_tab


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
