"""A session's VS Code in a tab of its own, on the dashboard of tests/support/board.py (`board`)."""
from support.browser import RUN, closes, delete, opens_tab


def test_deleting_a_session_closes_its_vs_code(board):
    board.resume()
    board.wait_for_selector(".window.idle")  # its run is open, whose VS Code is asked for
    assert board.query_selector("button[aria-label='VS Code']") is None  # that is the session's own page's
    session = opens_tab(board, lambda: board.click(".window .open"))
    code = opens_tab(session, lambda: session.click("button[aria-label='VS Code']"))  # from the session's own page
    assert f"/plugins/vs-code/{RUN}/?folder=" in code.url  # its run's own VS Code
    delete(board)
    for tab in (session, code):
        closes(tab, board)
