"""Acceptance: REQUIREMENTS.md › the dashboard's session windows, in the orchestrators band (WEB-167)
and in running now (WEB-31): one fixed height (WEB-309), text that does not fit cut off with an
ellipsis and shown whole on hover (WEB-310), and a click anywhere on a window opening its
conversation (WEB-311); in a real browser, on the dashboard of web/tests/e2e/conftest.py (`board`).

The sessions are listed by the page's /api/state answers (as test_web_sessions.py's `listed` does):
running and ended runs of group work in the band, running sessions of proj in running now, with
short and long titles, long things they are doing, and a long project branch."""
import pytest

LONG = ("Rework the whole settings form so that every section reads from one schema and the "
        "dialogs stop drifting apart from what the server accepts, then migrate every plugin to it")
SAID = ("I have read the settings form and the server's schema; next I will move the token section "
        "over, then the roles, then each plugin's own, checking each against the server as I go, "
        "and write the migration notes for every plugin that keeps a section of its own")
BRANCH = "lead/20261220-fe0099-a-branch-name-far-too-long-for-any-one-window-to-show"


def session(**over):
    """A session as /api/state lists one: a running one of proj unless `over` says otherwise."""
    return {"id": "s-" + over["run_id"], "project": "proj", "group": "", "parent": "", "kind": "run",
            "role": "", "branch": "", "started": 1765000000.0, "exit": None, "status": "idle",
            "workspace": None, "plugins": [], "items": [], "title": "", "activity": "", "said": "",
            "agent": "claude", "model": None, "cost": None, "context": None, "waiting": 0, "todos": None, **over}


GROUP = dict(project="", group="work")
SESSIONS = [
    # the orchestrators band: running and ended, bare and with a project and branch (WEB-308)
    session(run_id="fe0091", title="Short", **GROUP),
    session(run_id="fe0092", title=LONG, said=SAID, **GROUP),
    session(run_id="fe0093", title="On proj", group="work", branch=BRANCH, said=SAID),
    session(run_id="fe0094", title=LONG, said=SAID, exit=0, status=None, started=1765000100.0, **GROUP),
    session(run_id="fe0095", title="Ended short", exit=0, status=None, started=1765000050.0, **GROUP),
    # running now
    session(run_id="fe0096", title="Tiny"),
    session(run_id="fe0097", title=LONG, said=SAID),
    session(run_id="fe0098", title="Working", status="working", activity="Bash: " + SAID),
]
BAND, RUNNING = ".orchestrators .window", ".running .window"


def listed(board):
    """The page's /api/state answers list SESSIONS after the server's own; the page reloaded."""
    def answer(route):
        got = route.fetch()
        body = got.json()
        body["groups"] = sorted(set(body.get("groups") or []) | {"work"})
        body["sessions"] = body["sessions"] + [dict(s) for s in SESSIONS]
        route.fulfill(response=got, json=body)
    board.route("**/api/state", answer)
    board.reload()
    board.wait_for_selector("a .num")
    board.evaluate("document.fonts.ready")
    try:
        board.wait_for_selector(f"{BAND} >> nth=4", timeout=10_000)
        board.wait_for_selector(f"{RUNNING} >> nth=2", timeout=10_000)
    except Exception:
        raise AssertionError("the listed sessions' windows are not shown in the band and in running now: "
                             f"{board.locator('.window').all_inner_texts()}") from None


def window(board, where, title):
    return board.locator(f"{where}:has(button.open[title='{title}']), {where}[aria-label^='{title}:']").first


# --- WEB-309: one fixed height -------------------------------------------------------------------

@pytest.mark.parametrize("width", [1400, 1100, 800, 500])
def test_WEB_309_every_session_window_in_the_band_and_running_now_has_one_and_the_same_height(board, width):
    """WEB-309: at every width, all session windows, in the orchestrators band and in running now,
    short or long, bare or with chips, running or ended, have one and the same height."""
    board.set_viewport_size({"width": width, "height": 900})
    listed(board)
    heights = {}
    for where in (BAND, RUNNING):
        for k in range(board.locator(where).count()):
            w = board.locator(where).nth(k)
            label = w.get_attribute("aria-label") or ""
            heights[f"{where.split()[0]} {label.split(':')[0][:30]}"] = round(w.bounding_box()["height"])
    assert len(set(heights.values())) == 1, f"at {width} px the windows' heights differ: {heights}"


def test_WEB_309_a_windows_height_does_not_change_with_what_it_shows(board):
    """WEB-309: a window keeps its height when what it does grows from nothing to many lines."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, "Tiny")
    before = w.bounding_box()["height"]
    board.evaluate(f"""() => {{
        const s = dashboard.state.sessions.find(s => s.id === 's-fe0096');
        s.said = {SAID!r} + ' ' + {SAID!r};
        dashboard.render();
    }}""")
    board.wait_for_timeout(300)
    assert round(w.bounding_box()["height"]) == round(before), \
        f"the window grew from {before} to {w.bounding_box()['height']} px with what it is doing"


# --- WEB-310: cut off with an ellipsis, whole on hover -----------------------------------------------

# Per element: whether its text is cut (it overflows its box), it is marked with an ellipsis
# (text-overflow: ellipsis on one line, or a line clamp, which ends its last line with one), and the
# whole text it would show on hover (its own title attribute or its nearest ancestor's).
_CUT = """e => {
    const s = getComputedStyle(e);
    const clamp = s.webkitLineClamp && s.webkitLineClamp !== 'none';
    const hover = e.closest('[title]');
    const line = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.3;
    return {lines: Math.round(e.getBoundingClientRect().height / line), cut: e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1,
            ellipsis: s.textOverflow === 'ellipsis' || !!clamp,
            inside: (() => { const w = e.closest('.window').getBoundingClientRect(), b = e.getBoundingClientRect();
                             return b.bottom <= w.bottom + 0.5 && b.right <= w.right + 0.5; })(),
            hover: hover ? hover.getAttribute('title') : null};
}"""


@pytest.mark.parametrize("where,title,part,whole", [
    (BAND, LONG, "button.open", LONG),
    (RUNNING, LONG, "button.open", LONG),
    (BAND, LONG, ".doing", SAID),
    (RUNNING, LONG, ".doing", SAID),
    (BAND, "On proj", ".branch", BRANCH),
], ids=["band-title", "running-title", "band-doing", "running-doing", "band-branch"])
def test_WEB_310_text_that_does_not_fit_is_cut_off_with_an_ellipsis_and_shown_whole_on_hover(board, where, title, part, whole):
    """WEB-310: a window's title, what it is doing and its branch, too long for its fixed height
    (WEB-309), are cut off inside the window, marked by an ellipsis, the whole text shown on hover."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    e = w.locator(part).first
    assert e.count(), f"the window {title[:20]!r} shows no {part}"
    got = e.evaluate(_CUT)
    if part == ".branch":  # a one-line item: cut at its line's end
        assert got["lines"] <= 1, f"{part} of {title[:20]!r} wraps onto {got['lines']} lines, not cut at its line's end ({got})"
    assert got["cut"], f"{part} of {title[:20]!r} is not cut off: it shows all of it ({got})"
    assert got["ellipsis"], f"{part} of {title[:20]!r} is cut off without an ellipsis ({got})"
    assert got["inside"], f"{part} of {title[:20]!r} runs out of its window ({got})"
    assert got["hover"] and " ".join(got["hover"].split()) == " ".join(whole.split()), \
        f"hovering {part} of {title[:20]!r} does not show its whole text: its title is {got['hover']!r}"


@pytest.mark.parametrize("where", [BAND, RUNNING], ids=["band", "running"])
def test_WEB_310_nothing_a_window_shows_runs_past_its_fixed_height(board, where):
    """WEB-310, WEB-309: every element a window shows ends inside the window: what does not fit is cut."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    out = []
    for k in range(board.locator(where).count()):
        out += board.locator(where).nth(k).evaluate("""w => {
            const b = w.getBoundingClientRect();
            return [...w.querySelectorAll('*')].filter(e => e.getClientRects().length)
                .filter(e => e.getBoundingClientRect().bottom > b.bottom + 0.5)
                .map(e => (w.getAttribute('aria-label') || '').slice(0, 20) + ' ' + e.className);
        }""")
    assert not out, f"these run past their window's bottom: {out}"


# --- WEB-311: a click anywhere opens the conversation ---------------------------------------------

def opened(board, s_id, click, wait=6000):
    """Whether `click` opened /chat#<s_id>: in a tab of its own or on this page."""
    pages = []
    board.context.on("page", lambda p: pages.append(p))
    click()
    want = f"/chat#{s_id}"
    for _ in range(wait // 100):
        if want in board.url or any(want in p.url for p in pages):
            break
        board.wait_for_timeout(100)
    hit = want in board.url or any(want in p.url for p in pages)
    for p in pages:
        p.close()
    board.wait_for_timeout(500)  # the closed tab's name freed before the next click opens one of that name
    if want in board.url:
        board.go_back()
    return hit


def spots(w):
    """Points of window `w` on none of its buttons and chips: by its corners, its middle, its foot."""
    b = w.bounding_box()
    return {"top-left corner": (b["x"] + 12, b["y"] + 12),
            "bottom-left corner": (b["x"] + 12, b["y"] + b["height"] - 12),
            "bottom-right corner": (b["x"] + b["width"] - 12, b["y"] + b["height"] - 12),
            "middle": (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)}


@pytest.mark.parametrize("where,title,sid", [
    (BAND, LONG, "s-fe0092"),
    (BAND, "Short", "s-fe0091"),
    (BAND, "Ended short", "s-fe0095"),
    (RUNNING, LONG, "s-fe0097"),
    (RUNNING, "Tiny", "s-fe0096"),
], ids=["band-running", "band-running-bare", "band-ended", "running-now", "running-now-bare"])
def test_WEB_311_a_click_anywhere_on_a_window_opens_its_conversation(board, where, title, sid):
    """WEB-311: a click on any part of a session's window but its buttons and chips (its corners, its
    middle, what it is doing), in the band (ended runs too) and in running now, opens /chat#<id>."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    w.scroll_into_view_if_needed()
    points = spots(w)
    doing = w.locator(".doing").first
    if doing.count() and doing.bounding_box() and doing.bounding_box()["height"]:
        d = doing.bounding_box()
        points["what it is doing"] = (d["x"] + 8, d["y"] + d["height"] / 2)
    missed = []
    for name, (x, y) in points.items():
        under = board.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); "
                               "return e && !!e.closest('.acts, .chips > *, button:not(.open), a'); }", [x, y])
        if under:
            continue  # a button or chip there: not this test's
        if not opened(board, sid, lambda: board.mouse.click(x, y)):
            missed.append(name)
    assert not missed, f"clicking the window {title[:20]!r} at {missed} does not open its conversation /chat#{sid}"


@pytest.mark.parametrize("where,title,sid", [(BAND, "Short", "s-fe0091"), (RUNNING, "Tiny", "s-fe0096")],
                         ids=["band", "running-now"])
def test_WEB_311_a_windows_buttons_keep_their_own_action(board, where, title, sid):
    """WEB-311, WEB-102, WEB-294: the window's Stop and Delete buttons do their own thing: no click on
    them opens the conversation."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    for label in ("Stop session", "Delete session"):
        button = window(board, where, title).locator(f"button[aria-label='{label}']")
        assert not opened(board, sid, lambda: button.click()), f"{label} on {title!r} opened its conversation"
        board.keyboard.press("Escape")
        for q in board.locator("[role=alertdialog] button.no, [role=dialog] button:text-is('Cancel')").all():
            if q.is_visible():
                q.click()


def test_WEB_311_a_windows_chip_keeps_its_own_action(board):
    """WEB-311: the branch and project chips of a run on a project are chips: a click on one does
    not open the conversation (it keeps whatever action it has)."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    chip = window(board, BAND, "On proj").locator(".chips > *").first
    assert chip.count(), "the run on proj shows no chip"
    assert not opened(board, "s-fe0093", lambda: chip.click()), "clicking its chip opened its conversation"
