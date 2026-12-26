"""The web UI in a real browser (a run's pull requests and published ports, and stopping and deleting a session with its tabs), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import json

from support.browser import (
    HEADING,
    NOBODY,
    ROW,
    RUN,
    again_opens_nothing,
    choices,
    closes,
    delete,
    opens_tab,
)
from support.poll import until, write_whole


def test_a_runs_pull_request_is_on_its_session_or_with_none_listed_on_its_projects_panel(board):
    # No session of the run yet: its open pull request is on the project's panel, to resume it.
    assert board.query_selector("a.chip") is None
    board.wait_for_selector(".project h4:has-text('Pull requests')")
    assert board.text_content(".project h4:has-text('Pull requests') .count") == "2"  # and #4, of no run (WEB-162)
    listed = board.query_selector(".project li:has-text(\"Agent's work\")")
    assert "CI: 1 of 2 checks failed" in listed.query_selector("a").get_attribute("title")
    assert board.query_selector("text=Went in") is None  # its merged one: on a session's row only
    assert board.query_selector(".project li:has-text('By hand')")  # a pull request of no run: on its project's panel
    assert "#4" in choices(board, "Branch", ".label")  # and a branch to start a session on
    listed.query_selector("button:has-text('Resume')").click()  # its run's record keeps its branch (WEB-44)
    board.wait_for_selector(f"{HEADING} a.chip.fail")
    # Now on its branch's heading in running now (WEB-163), and no longer in the panel's section, where #4 stays.
    board.wait_for_function("document.querySelector('.project h4 .count')?.textContent === '1'")
    assert board.query_selector(".project li:has-text(\"Agent's work\")") is None
    assert [c.text_content() for c in board.query_selector_all(f"{HEADING} a.chip")] == ["✕#3", "⇥#2"]
    # On its session's window, its preview's badge only (WEB-321).
    assert [c.get_attribute("aria-label") for c in board.query_selector(ROW).query_selector_all("a.badge")] == ["preview The run's preview"]
    assert "Agent's work" in board.get_attribute(f"{HEADING} a.chip.fail", "title")
    assert "CI: 1 of 2 checks failed" in board.get_attribute(f"{HEADING} a.chip.fail", "title")
    assert board.query_selector("a.chip.done")  # the run's merged one, too
    assert board.query_selector(f"{ROW} >> text=By hand") is None  # a pull request of no run: on no session's row
    assert "#4" in choices(board, "Branch", ".label")  # a branch to start a session on
    pr = opens_tab(board, lambda: board.click(f"{HEADING} a.chip.fail"))
    assert pr.url.endswith("/pr/3")
    again_opens_nothing(board, lambda: board.click(f"{HEADING} a.chip.fail"))  # the same tab, clicked again
    preview = opens_tab(board, lambda: board.click(f"{ROW} a.badge[aria-label^='preview']"))
    assert preview.url.endswith("/preview")
    # Ended, the session is listed on its project's panel, its pull requests with it.
    board.click(".window button[aria-label='Stop session']")
    board.wait_for_selector("ul.ended a.chip.fail")
    assert [c.text_content() for c in board.query_selector_all("ul.ended a.chip")] == ["✕#3", "⇥#2", "preview"]
    assert board.query_selector(".project li:has-text(\"Agent's work\")") is None  # #4 alone in the panel's section


def test_a_port_the_session_publishes_is_a_button_on_its_window_and_its_demo_a_tag_on_its_branchs_heading(board):
    """WEB-32, WEB-229..WEB-231: what a plugin publishes for a running session stays on its window; its
    demo (marked `demo`, as dev-server writes it) goes on its branch's heading, and nowhere while its
    branch is not known."""
    board.resume()
    file = board.checkout.parents[1] / f".local/state/claude-sandbox/runs/{RUN}.json"
    board.wait_for_selector(".window.idle")  # its agent is there, and so
    until(lambda: "services" in json.loads(file.read_text()))  # its run has written what it does there
    board.unrecord(RUN)  # no record of its run: its branch not known yet
    board.reload()
    port = board.base.rsplit(":", 1)[1]
    # `{host}` is whatever name the page was opened by.
    board.publish([{"run_id": RUN, "ref": ":3000", "title": "Port 3000 of the sandbox",
                    "url": f"http://{{host}}:{port}/published"},
                   {"run_id": RUN, "ref": "demo", "demo": True, "title": "through the web UI's subdomain",
                    "port": 5173, "url": f"//{RUN}-5173.{{hostport}}/"}])
    # Its branch not known yet (a branch of its own, not pushed): the port on its window, which the same
    # answer of the server brings as the demo, and the demo nowhere (WEB-231).
    board.wait_for_selector(f"{ROW} a.badge[aria-label^=':3000']")
    assert board.query_selector("a.chip:has-text('demo')") is None and board.query_selector(HEADING) is None
    # Pushed: its branch is known, a heading of its own, the demo's tag on it (WEB-229), the port still on its window.
    board.record(RUN)  # its run's record, which keeps the branch it works on (SET-82)
    board.reload()
    board.wait_for_selector(f"{HEADING} a.chip:has-text('demo')")
    board.wait_for_selector(f"{ROW} a.badge[aria-label^='preview']")  # the row's chips all in: none moves under the click
    assert board.text_content(f"{HEADING} .name") == f"claude-code/20261112-{RUN}"
    assert board.query_selector(f"{ROW} a.badge[aria-label^='demo']") is None and board.query_selector(f"{HEADING} a.chip:has-text(':3000')") is None
    published = opens_tab(board, lambda: board.click(f"{ROW} a.badge[aria-label^=':3000']"))
    assert published.url == f"{board.base}/published"
    # A server it runs that says its port is a button, its lamp lit once it answers: nothing answers the demo.
    assert board.query_selector(f"{HEADING} a.chip.live:has-text('demo') .lamp:not(.up)")
    assert not board.query_selector("a.chip.live:has-text(':3000')")
    host = board.base.split("//", 1)[1]
    # Where the chat's demo button opens (WEB-230).
    assert board.get_attribute(f"{HEADING} a.chip:has-text('demo')", "href") == f"//{RUN}-5173.{host}/"
    board.publish([])  # its servers stopped
    board.wait_for_selector("a.badge[aria-label^=':3000']", state="detached")
    board.wait_for_selector("a.chip:has-text('demo')", state="detached")
    board.publish([{"run_id": RUN, "ref": ":3000", "title": "t", "url": f"http://{{host}}:{port}/published"}])
    board.wait_for_selector(f"{ROW} a.badge[aria-label^=':3000']")
    delete(board)
    closes(published, board)  # deleting the session closes its port's tab too


def test_deleting_a_session_closes_its_tabs_and_only_its_own(board):
    board.resume()
    board.wait_for_selector(".window.idle")  # its run is open, whose VS Code is asked for
    session = opens_tab(board, lambda: board.click(".window .open"))
    code = opens_tab(session, lambda: session.click("button[aria-label='VS Code']"))  # from the session's own page
    assert f"/plugins/vs-code/{RUN}/?folder=" in code.url  # its run's own VS Code
    its_pr = opens_tab(board, lambda: board.click(f"{HEADING} a.chip:has-text('#3')"))
    issue = opens_tab(board, lambda: board.click("text=A bug"))

    delete(board)
    for tab in (session, code, its_pr):
        closes(tab, board)
    assert not issue.is_closed() and not board.is_closed()


def test_deleting_a_session_closes_its_open_pull_request_only_when_its_option_is_picked(board):
    """GH-16, WEB-296: the run's open #3 is the delete dialog's option; Close Session leaves it open."""
    board.resume()
    board.wait_for_selector(f"{HEADING} a.chip.fail")
    delete(board)  # Close Session
    board.wait_for_selector(NOBODY)
    assert board.asked == []  # no question of its own: #3 is an option of the dialog, not a Yes/No
    board.wait_for_timeout(500)
    assert not board.actions.exists()

    board.resume()
    board.wait_for_selector(f"{HEADING} a.chip.fail")
    board.picks.append("Close session and PR")
    delete(board)
    board.wait_for_selector(NOBODY)
    for _ in range(50):
        if board.actions.exists():
            break
        board.wait_for_timeout(100)
    assert board.actions.read_text() == "github close-pr 3\n"


def test_deleting_asks_about_a_pull_request_opened_since_the_page_last_looked(board):
    board.resume()
    board.wait_for_selector(f"{HEADING} a.chip.fail")
    said = json.loads(board.web_json.read_text())
    said["run_items"].append({"ref": "#5", "title": "Just opened", "url": "u5", "branch": f"claude-code/20261112-{RUN}",
                              "on_delete": {"plugin": "github", "action": "close-pr", "arg": "5", "ask": "Close #5 too?"}})
    write_whole(board.web_json, json.dumps(said))  # the stand-in job reads it every second
    delete(board)  # the page has not read the project's view again: the server has it refreshed (WEB-234)
    board.wait_for_selector(NOBODY)
    assert board.asked == ["Close #5 too?"]  # an offer of no option: a Yes/No of its own (WEB-297)


def test_stopping_keeps_the_session_and_its_tab_and_deleting_closes_them(board):
    board.resume()
    session = opens_tab(board, lambda: board.click(".window .open"))
    its_pr = opens_tab(board, lambda: board.click(f"{HEADING} a.chip:has-text('#3')"))
    session.wait_for_selector(".chips a.chip.fail:has-text('#3')")  # its pull request, on its own page too
    session.click("button[aria-label='Stop session']")
    session.click("[role=alertdialog] button.yes")  # asked in the page, not in a browser popup
    session.wait_for_selector("text=Session ended")  # still open, to read how it ended
    board.wait_for_selector(".window", state="detached")  # no window: nothing runs
    board.wait_for_selector("button[aria-label='Stop session']", state="detached")
    board.wait_for_selector("ul.ended button.session")  # listed still, on its project's panel, to resume or delete
    assert board.inner_text("ul.ended button.session") == "Session " + RUN
    assert [c.text_content() for c in board.query_selector_all("ul.ended a.chip")] == ["✕#3", "⇥#2", "preview"]
    assert board.is_visible("ul.ended button[aria-label='Resume session']")
    assert not its_pr.is_closed()
    session.click("button[aria-label='Delete session']")  # its own page offers to close #3 too
    session.click("[role=alertdialog]:has-text('Delete this session?') button:text-is('Close session and PR')")
    closes(session, board)
    closes(its_pr, board)  # the dashboard heard it on the `sandbox-tabs` channel
    board.wait_for_selector(NOBODY)
