"""Acceptance: REQUIREMENTS.md › Web UI › VS Code (WEB-108, WEB-251, WEB-254, WEB-328, WEB-334), in a real browser: the
VS Code button among a session's buttons, on the dashboard of web/tests/e2e/conftest.py (`board`, as it
is: the vs-code plugin enabled, the run's mirror there, and a stand-in VS Code server that answers
each request with its head)."""
import support.browser as ui

BUTTON = "button[aria-label='VS Code']"


def session_page(board):
    board.resume()
    page = ui.opens_tab(board, lambda: board.click(".window .open"))
    page.said = []  # what it says in a browser popup (alert, confirm): nothing, it says it in the page
    page.on("dialog", lambda d: (page.said.append(d.message), d.accept()))
    page.wait_for_selector(BUTTON)
    # Booted: the run is opened on the services as it boots, and VS Code is one of an open run
    page.wait_for_selector("header .state:has-text('Idle'), header .state:has-text('Ready')", timeout=30_000)
    return page


def test_WEB_108_the_vs_code_button_opens_the_runs_own_tab_showing_vs_code_on_its_mirror(board):
    """WEB-108: while the session runs, a click on the VS Code button opens a browser tab of the run's own, which, once the
    run's VS Code server has answered, shows VS Code on the run's mirror; a second click brings that
    same tab back rather than opening another."""
    page = session_page(board)
    code = ui.opens_tab(page, lambda: page.click(BUTTON))
    assert f"/plugins/vs-code/{ui.RUN}/" in code.url and "folder=" in code.url, code.url
    code.wait_for_function("document.body && document.body.innerText.includes('/plugins/vs-code/')")
    assert f"GET /plugins/vs-code/{ui.RUN}/" in code.inner_text("body") or "/?folder=" in code.inner_text("body")
    tabs = len(board.context.pages)
    page.click(BUTTON)
    page.wait_for_timeout(1500)
    assert len(board.context.pages) == tabs, "a second click opened another tab"
    assert not code.is_closed() and f"/plugins/vs-code/{ui.RUN}/" in code.url


def test_WEB_334_no_vs_code_button_is_shown_until_the_sessions_agent_is_ready(board):
    """WEB-334: while the session's run still boots, its page shows the session's other buttons and no VS Code button, nor does the page opened anew meanwhile, nor the dashboard; once the agent is ready, the
    button is there on each of the session's pages, without a reload."""
    board.hold.touch()
    try:
        board.resume()
        first = ui.opens_tab(board, lambda: board.click(".window .open"))
        again = board.context.new_page()
        again.goto(first.url)
        for page in (first, again):
            page.wait_for_selector(".boot .step:has-text('Starting the sandbox')")
            page.wait_for_selector("button[aria-label='Stop session']")
            page.wait_for_function("window.__asked = (window.__asked || 0) + 1, window.__asked > 60")  # some frames on: what comes with the session is drawn
            assert page.locator(BUTTON).count() == 0, "WEB-334: the VS Code button is shown while the run still boots"
        assert board.locator(BUTTON).count() == 0, "WEB-334: the dashboard shows the VS Code button while the run still boots"
    finally:
        board.hold.unlink()
    for page in (first, again):
        page.wait_for_selector(BUTTON, timeout=60_000)
        assert page.locator(".boot .step:has-text('Starting')").count() == 0, "WEB-334: the button came before the agent was ready"


def test_WEB_251_an_error_answer_closes_the_tab_and_shows_the_error(board, tmp_path):
    """WEB-251: the run's VS Code server exits before it listens, so the web UI server answers the
    first request with an error (WEB-252: 502 and the reason): the web UI closes the tab it opened
    for it and shows the error."""
    docker = tmp_path / "bin/docker"
    docker.write_text(docker.read_text().replace("#!/bin/sh\n", "#!/bin/sh\n"  # its image does not build
                                                 "[ \"$1\" != build ] || { echo cannot build >&2; exit 1; }\n", 1))
    assert "cannot build" in docker.read_text()
    page = session_page(board)
    with page.context.expect_page() as opened:
        page.click(BUTTON)
    tab = opened.value
    ui.closes(tab, board, within=30)
    said = []
    for _ in range(100):
        # In the page itself (its notices, an error: role=alert), not in a browser popup.
        said = page.locator(".notices [role=alert]").all_inner_texts()
        if said or page.said:
            break
        page.wait_for_timeout(100)
    assert not page.said, f"the error was shown in a browser popup, not in the page: {page.said}"
    assert said and said[0].strip(), "no error shown in the page"
    assert "exited" in said[0], said  # the reason the server gave (WEB-252)


def test_WEB_328_an_ended_session_shows_no_vs_code_button(board):
    """WEB-328: the session's page shows the VS Code button while the session runs (WEB-108); once the
    session is stopped it shows none, though the run's mirror is still there; nor does it on the
    ended session's page opened anew."""
    page = session_page(board)
    assert page.is_visible(BUTTON)
    board.click(".window button[aria-label='Stop session']")
    page.wait_for_selector(".over:has-text('Session ended')")
    assert board.checkout.is_dir()
    for _ in range(100):
        if not page.locator(BUTTON).count():
            break
        page.wait_for_timeout(100)
    assert page.locator(BUTTON).count() == 0, "WEB-328: the ended session's page still shows the VS Code button"
    again = board.context.new_page()
    again.goto(page.url)
    again.wait_for_selector(".over:has-text('Session ended')")
    again.wait_for_timeout(500)
    assert again.locator(BUTTON).count() == 0, "WEB-328: the ended session's page opened anew shows the VS Code button"


def test_WEB_254_the_vs_code_tab_closes_when_the_sessions_page_goes_away_with_its_session(board):
    """WEB-254: the session is stopped and deleted: its page goes away, and the VS Code tab it
    opened is closed with it."""
    page = session_page(board)
    code = ui.opens_tab(page, lambda: page.click(BUTTON))
    assert f"/plugins/vs-code/{ui.RUN}/" in code.url
    ui.delete(board)
    ui.closes(page, board)
    ui.closes(code, board)
