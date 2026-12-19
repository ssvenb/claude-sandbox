"""Acceptance: REQUIREMENTS.md › Web UI: nothing over the chat (WEB-288). A changed file's diff, a
narrow window's changed files and side chats, open in browser tabs of their own (WEB-11, WEB-89,
WEB-97, WEB-195, WEB-283, WEB-284, WEB-287), which say so where the session is not there (WEB-285),
keep the file as it was clicked (WEB-201), refresh the list (WEB-194) and close with the session
(WEB-104). In a real browser: the dashboard of web/tests/e2e/conftest.py (`board`), its project proj
with git-workspace (the changed files, the diffs) and the stand-in's claude bridge (side chats)."""
import subprocess
import urllib.parse

from support.browser import closes, delete


NOSUCH = "s-nosuch"


def opens_tab(page, click, what="a tab"):
    """The tab a click opens, loaded; a failed assertion naming `what` where none opens within 10 s."""
    from playwright.sync_api import TimeoutError as Late
    try:
        with page.context.expect_page(timeout=10_000) as new:
            click()
        tab = new.value
        tab.wait_for_url(lambda url: url != "about:blank", timeout=10_000)
        tab.wait_for_load_state()
    except Late:
        raise AssertionError(f"no tab of its own opened for {what}") from None
    return tab


def shows(page, selector, what, timeout=10_000):
    """`selector` shown on `page` within `timeout` ms, else a failed assertion naming `what`."""
    from playwright.sync_api import TimeoutError as Late
    try:
        page.locator(selector).first.wait_for(timeout=timeout)
    except Late:
        raise AssertionError(f"{page.url} does not show {what}: {page.inner_text('body')[:300]!r}") from None


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def changed(board):
    """The run's checkout: app.py committed as a, b; then changed to a, c; gone.py committed, then deleted."""
    git(board.checkout, "init", "-q", "-b", "main")
    git(board.checkout, "config", "user.email", "t@example.com")
    git(board.checkout, "config", "user.name", "t")
    (board.checkout / "app.py").write_text("a\nb\n")
    (board.checkout / "gone.py").write_text("x\n")
    git(board.checkout, "add", ".")
    git(board.checkout, "commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\n")
    (board.checkout / "gone.py").unlink()


def chat(board, s, width=1400):
    """Session `s`'s chat in a tab of its own, `width` px wide."""
    tab = board.context.new_page()
    tab.set_viewport_size({"width": width, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("#input")
    tab.wait_for_selector(".say:has-text('An earlier answer.')")
    return tab


def sized(tab, width=1400):
    tab.set_viewport_size({"width": width, "height": 800})
    return tab


def title_of(tab):
    """The session's title as the chat's header shows it."""
    return tab.inner_text("header .who b").strip()


def text(tab):
    return tab.inner_text("body")


def nothing_over_the_chat(tab):
    """WEB-288: what lies at the middle of the conversation and of the composer is theirs: nothing
    drawn over them; no popover or dialog open."""
    over = tab.evaluate("""() => {
      const hit = sel => { const e = document.querySelector(sel); if (!e) return sel + ' missing';
        const r = e.getBoundingClientRect(); if (!r.width || !r.height) return sel + ' not shown';
        const at = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 40));
        return at && (e.contains(at) || at.contains(e)) ? '' : sel + ' covered by ' + (at ? at.outerHTML.slice(0, 160) : 'nothing'); };
      const open = [...document.querySelectorAll(':popover-open, dialog[open]')].map(e => e.outerHTML.slice(0, 160));
      return [hit('#scroll'), hit('#input'), ...open].filter(Boolean);
    }""")
    assert over == [], f"something is shown over the chat: {over}"


def file_in_list(tab, name):
    return tab.locator(f".file:has-text('{name}')").first


def header_names_session(tab, title):
    """WEB-283, WEB-287: the tab's header names the session's title and its project (proj)."""
    shows(tab, "header", "a header")
    head = " ".join(tab.locator("header").all_inner_texts())
    assert title in head and "proj" in head, f"the header names not the session ({title!r}) and its project (proj): {head!r}"


def whole_width(tab, locator):
    """How much of the tab's width the panel holding `locator` takes: its outermost box below the
    page that does not hold the header."""
    return locator.evaluate("""el => { let best = el; const head = document.querySelector('header');
      for (let e = el; e && e !== document.body && !(head && e.contains(head)); e = e.parentElement) best = e;
      return best.getBoundingClientRect().width / document.documentElement.clientWidth; }""")


# --- WEB-97, WEB-11, WEB-89, WEB-287 ---------------------------------------------------------------

def test_WEB_97_WEB_11_WEB_89_below_1200_px_the_side_chats_open_in_a_tab_of_their_own(board):
    """WEB-97, WEB-89: at 1199 px the side chats' button in the chat's header opens /panel#<id>/right
    (WEB-11) in a tab of its own, with the side chats, the chat's tab left as it was (nothing over it,
    WEB-288); clicked again, no second tab."""
    s = board.resume()
    tab = chat(board, s, width=1199)
    before = tab.url
    side = opens_tab(tab, lambda: tab.click("header button[aria-label='Side chats']"), "the side chats")
    assert side.url == f"{board.base}/panel#{s['id']}/right", side.url
    shows(side, "text=An earlier side answer.", "the side chats")
    assert tab.url == before
    tab.wait_for_timeout(300)
    nothing_over_the_chat(tab)
    count = len(board.context.pages)
    tab.click("header button[aria-label='Side chats']")
    tab.wait_for_timeout(1000)
    assert len(board.context.pages) == count, "a second tab of the side chats was opened"
    assert not side.is_closed() and side.url == f"{board.base}/panel#{s['id']}/right"


def test_WEB_97_WEB_11_below_1200_px_the_changed_files_open_in_a_tab_of_their_own(board):
    """WEB-97: at 1199 px the changed files' button in the chat's header opens /panel#<id>/left (WEB-11)
    in a tab of its own, with the changed files, the chat's tab left as it was; again, no second tab."""
    changed(board)
    s = board.resume()
    tab = chat(board, s, width=1199)
    left = opens_tab(tab, lambda: tab.click("header .files"), "the changed files")
    assert left.url == f"{board.base}/panel#{s['id']}/left", left.url
    shows(left, ".file:has-text('app.py')", "the changed files")
    nothing_over_the_chat(tab)
    count = len(board.context.pages)
    tab.click("header .files")
    tab.wait_for_timeout(1000)
    assert len(board.context.pages) == count, "a second tab of the changed files was opened"


def test_WEB_287_a_panels_tab_spans_its_whole_width_under_a_header_naming_session_and_project(board):
    """WEB-287: /panel#<id>/left and /panel#<id>/right, opened straight at 1400 px (where the chat shows
    them as narrow panels beside it) and at 800 px: each panel spans the tab's whole width, under a
    header naming the session's title and project."""
    changed(board)
    s = board.resume()
    title = title_of(chat(board, s))
    for side, shown in (("left", ".file:has-text('app.py')"), ("right", "text=An earlier side answer.")):
        for width in (1400, 800):
            panel = sized(board.context.new_page(), width)
            panel.goto(f"{board.base}/panel#{s['id']}/{side}")
            shows(panel, shown, f"its {side} panel")
            item = panel.locator(shown).first
            header_names_session(panel, title)
            assert whole_width(panel, item) >= 0.95, f"/panel#…/{side} at {width} px: the panel is not the tab's whole width"
            panel.close()


# --- WEB-194 ---------------------------------------------------------------------------------------

def test_WEB_194_the_left_panels_own_tab_refreshes_the_changed_files_every_3_s(board):
    """WEB-194: the changed files in a tab of their own (the chat's tab closed): a file the run adds
    is listed within the next refresh (3 s, and a second for the server)."""
    changed(board)
    s = board.resume()
    chat(board, s).close()
    left = sized(board.context.new_page())
    left.goto(f"{board.base}/panel#{s['id']}/left")
    shows(left, ".file:has-text('app.py')", "the changed files")
    (board.checkout / "fresh.py").write_text("new\n")
    shows(left, ".file:has-text('fresh.py')", "the file added 4.5 s ago", timeout=4500)


# --- WEB-195, WEB-283, WEB-288, WEB-201, WEB-284 ---------------------------------------------------

def open_diff(tab, name):
    return sized(opens_tab(tab, lambda: file_in_list(tab, name).click(), f"{name}'s diff"))


def test_WEB_195_WEB_283_a_files_diff_opens_in_a_tab_of_its_own_leaving_the_chat_as_it_was(board):
    """WEB-195, WEB-283: a click on a changed file opens its diff in a tab of its own, a plugin's page
    for the session and the file (/page#<id>/git-workspace/<page>/<the file>), under a header naming
    the session's title and project; the chat's tab stays as it was (WEB-288: nothing over it)."""
    changed(board)
    s = board.resume()
    tab = chat(board, s)
    title = title_of(tab)
    before = tab.url
    file_in_list(tab, "app.py").wait_for()
    diff = open_diff(tab, "app.py")
    prefix = f"{board.base}/page#{s['id']}/git-workspace/"
    assert diff.url.startswith(prefix), diff.url
    assert "app.py" in urllib.parse.unquote(diff.url[len(prefix):]), diff.url
    shows(diff, "table", "the file's diff")
    assert "c" in [c.strip() for c in diff.locator("td").all_inner_texts()]
    header_names_session(diff, title)
    assert tab.url == before
    nothing_over_the_chat(tab)
    assert tab.locator("table.split, table.unified").count() == 0, "the diff is shown in the chat's tab too"


def test_WEB_201_WEB_284_the_diff_keeps_the_file_as_at_the_last_click_which_draws_it_anew(board):
    """WEB-201: the diff's tab keeps the file as it was when clicked, though it changes since;
    WEB-284: a click on it again brings that tab to the front, no second one, and draws it anew, as
    the file is now; another file opens a tab of its own."""
    changed(board)
    s = board.resume()
    tab = chat(board, s)
    file_in_list(tab, "app.py").wait_for()
    diff = open_diff(tab, "app.py")
    shows(diff, "td:text-is('c')", "the file's diff")
    (board.checkout / "app.py").write_text("a\nzzz\n")
    diff.wait_for_timeout(4000)  # past a refresh of the list (WEB-194)
    assert "zzz" not in text(diff), "the diff follows the file: not as it was when clicked"
    count = len(board.context.pages)
    file_in_list(tab, "app.py").click()
    shows(diff, "td:text-is('zzz')", "the file as it is at the second click (drawn anew)")
    assert len(board.context.pages) == count, "a second tab of the same file's diff was opened"
    other = open_diff(tab, "gone.py")
    assert other is not diff and len(board.context.pages) == count + 1


# --- WEB-285 ---------------------------------------------------------------------------------------

def test_WEB_285_a_panel_or_page_of_no_such_session_says_so_as_the_chat_does(board):
    """WEB-285: /panel#<id>/left, /panel#<id>/right and a plugin's page (the diff's, its address taken
    from a real one) for a session the server does not have say there is no such session, as the
    chat's tab for it does."""
    changed(board)
    s = board.resume()
    tab = chat(board, s)
    file_in_list(tab, "app.py").wait_for()
    page_url = open_diff(tab, "app.py").url.replace(f"#{s['id']}/", f"#{NOSUCH}/")
    gone = sized(board.context.new_page())
    gone.goto(f"{board.base}/chat#{NOSUCH}")
    gone.wait_for_selector("#gone", state="visible")
    said = gone.inner_text("#gone").split("\n")[0].strip()
    assert said
    for url in (f"{board.base}/panel#{NOSUCH}/left", f"{board.base}/panel#{NOSUCH}/right", page_url):
        other = sized(board.context.new_page())
        other.goto(url)
        try:
            other.get_by_text(said).first.wait_for(timeout=10_000)
        except Exception:
            raise AssertionError(f"{url} does not say {said!r} as the chat does: {text(other)[:300]!r}") from None
        other.close()


# --- WEB-288 ---------------------------------------------------------------------------------------

def test_WEB_288_nothing_is_shown_over_the_chat_after_a_diff_or_a_narrow_panel_opens(board):
    """WEB-288: after a changed file's diff opened (at 1400 px), and each narrow panel's button (at
    1199 px), the chat's conversation and composer have nothing over them."""
    changed(board)
    s = board.resume()
    tab = chat(board, s)
    file_in_list(tab, "app.py").wait_for()
    file_in_list(tab, "app.py").click()
    tab.wait_for_timeout(800)
    nothing_over_the_chat(tab)
    tab.set_viewport_size({"width": 1199, "height": 800})
    for button in ("header .files", "header button[aria-label='Side chats']"):
        tab.click(button)
        tab.wait_for_timeout(800)
        nothing_over_the_chat(tab)


# --- WEB-104 ---------------------------------------------------------------------------------------

def test_WEB_104_delete_closes_the_sessions_panel_and_plugin_page_tabs(board):
    """WEB-104: Delete closes the session's tabs: its chat, its panels' tabs (WEB-97) and its plugins'
    pages' tabs (WEB-283: a diff's), opened from its chat."""
    changed(board)
    board.resume()
    session = opens_tab(board, lambda: board.click(".window .open"), "the session's chat")
    session.on("dialog", lambda d: d.accept())
    sized(session, 1199)
    side = opens_tab(session, lambda: session.click("header button[aria-label='Side chats']"), "the side chats")
    sized(session, 1400)
    file_in_list(session, "app.py").wait_for()
    diff = open_diff(session, "app.py")
    delete(board)
    for tab in (session, side, diff):
        closes(tab, board)
    assert not board.is_closed()
