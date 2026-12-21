"""Acceptance: REQUIREMENTS.md › the dashboard's session windows, in the orchestrators band (WEB-167)
and in running now (WEB-31): one fixed height (WEB-317), each text on one line cut off with an
ellipsis and shown whole in the hover card (WEB-318), a click anywhere but on buttons and badges with
an action opening its conversation (WEB-319), the compact window (WEB-320), icon badges (WEB-321),
the hover card (WEB-322) and how it closes (WEB-323), and the VM badge (VM-72, VM-102); in a real browser, on the dashboard of web/tests/e2e/conftest.py (`board`).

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


BADGED = ("Review the token rotation of every driver and its tests, then the secrets of each plugin "
          "handling, and report what is left to fix")
CONSOLE = "https://console.cloud.google.com/compute/instancesDetail/zones/europe-west1-b/instances/sbx-fe0099?project=p"
VM = {"url": CONSOLE, "title": "VM sbx-fe0099", "ref": "VM", "icon": "vm", "run_id": "fe0099"}
PR = {"url": "https://github.com/o/r/pull/12", "title": "Rotate the tokens", "ref": "#12", "status": "ok", "run_id": "fe0099"}
BAND_PR = {"url": "https://github.com/o/r/pull/13", "title": "One schema", "ref": "#13", "status": "ok", "run_id": "fe0092"}
GROUP = dict(project="", group="work")
SESSIONS = [
    # the orchestrators band: running and ended, bare and with a project and branch (WEB-308)
    session(run_id="fe0091", title="Short", **GROUP),
    session(run_id="fe0092", title=LONG, said=SAID, items=[BAND_PR], **GROUP),  # a pull request (WEB-321)
    session(run_id="fe0093", title="On proj", group="work", branch=BRANCH, said=SAID),
    session(run_id="fe0094", title=LONG, said=SAID, exit=0, status=None, started=1765000100.0, **GROUP),
    session(run_id="fe0095", title="Ended short", exit=0, status=None, started=1765000050.0, **GROUP),
    # running now
    session(run_id="fe0096", title="Tiny"),
    session(run_id="fe0097", title=LONG, said=SAID),
    session(run_id="fe0098", title="Working", status="working", activity="Bash: " + SAID),
    session(run_id="fe009a", title="Asking", status="question"),  # WEB-320: the question colour
    # running now, with a role, an orchestrator that started it, a pull request and a VM (WEB-321, VM-72)
    session(run_id="fe0099", title=BADGED, said=SAID, role="reviewer", parent="fe0091", items=[PR, VM]),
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
        board.wait_for_selector(f"{RUNNING} >> nth=3", timeout=10_000)
    except Exception:
        raise AssertionError("the listed sessions' windows are not shown in the band and in running now: "
                             f"{board.locator('.window').all_inner_texts()}") from None


def window(board, where, title):
    return board.locator(f"{where}:has(button.open[title='{title}']), {where}[aria-label^='{title}:']").first


# --- WEB-317: one fixed height -------------------------------------------------------------------

@pytest.mark.parametrize("width", [1400, 1100, 800, 500])
def test_WEB_317_every_session_window_in_the_band_and_running_now_has_one_and_the_same_height(board, width):
    """WEB-317: at every width, all session windows, in the orchestrators band and in running now,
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


def test_WEB_317_a_windows_height_does_not_change_with_what_it_shows(board):
    """WEB-317: a window keeps its height when what it does grows from nothing to many lines."""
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


# --- the hover card (WEB-322, WEB-323) -----------------------------------------------------------

# The visible elements outside window `w` whose text holds `text` (squeezed): the hover card, if shown.
_CARD = """([w, text]) => {
    const sq = t => (t || '').replace(/\\s+/g, ' ').trim();
    return [...document.querySelectorAll('body *')]
        .filter(e => !w.contains(e) && !e.contains(w) && e.getClientRects().length)
        .filter(e => { const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.opacity !== '0'; })
        .filter(e => sq(e.innerText).includes(sq(text)))
        .filter(e => ![...e.children].some(c => sq(c.innerText).includes(sq(text))))
        .map(e => { const p = e.closest('[role=tooltip], [role=dialog], .hovercard, .card') || e.parentElement.parentElement || e;
                    return sq(p.innerText); });
}"""


def card(board, w, text):
    """The texts of the hover card(s) beside window `w` that show `text` whole; [] for none."""
    return board.evaluate(_CARD, [w.element_handle(), text])


def hovered(board, w, text, wait=3000):
    """Rest the pointer on window `w` (its middle) until a card with `text` shows: that card's texts."""
    w.scroll_into_view_if_needed()
    b = w.bounding_box()
    board.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    for _ in range(wait // 100):
        got = card(board, w, text)
        if got:
            return got
        board.wait_for_timeout(100)
    return []


# --- WEB-318: one line, cut off with an ellipsis, whole in the hover card -------------------------

# Per element: its lines, whether its text is cut (it overflows its box), it is marked with an
# ellipsis on its one line, and it stays inside its window.
_CUT = """e => {
    const s = getComputedStyle(e);
    const line = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.3;
    return {lines: Math.round(e.getBoundingClientRect().height / line), cut: e.scrollWidth > e.clientWidth + 1,
            ellipsis: s.textOverflow === 'ellipsis' && s.whiteSpace === 'nowrap',
            inside: (() => { const w = e.closest('.window').getBoundingClientRect(), b = e.getBoundingClientRect();
                             return b.bottom <= w.bottom + 0.5 && b.right <= w.right + 0.5; })()};
}"""


@pytest.mark.parametrize("where,title,part,whole", [
    (BAND, LONG, "button.open", LONG),
    (RUNNING, LONG, "button.open", LONG),
    (BAND, LONG, ".doing", SAID),
    (RUNNING, LONG, ".doing", SAID),
    (BAND, "On proj", ".branch", BRANCH),
], ids=["band-title", "running-title", "band-doing", "running-doing", "band-branch"])
def test_WEB_318_text_that_does_not_fit_its_one_line_is_cut_with_an_ellipsis_and_whole_in_the_hover_card(board, where, title, part, whole):
    """WEB-318: a window's title, what it is doing and its project and branch, too long for their one
    line, are cut off at the line's end inside the window, marked by an ellipsis, and the window's
    hover card (WEB-322) shows the whole text."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    e = w.locator(part).first
    assert e.count(), f"the window {title[:20]!r} shows no {part}"
    got = e.evaluate(_CUT)
    assert got["lines"] <= 1, f"{part} of {title[:20]!r} takes {got['lines']} lines, not one ({got})"
    assert got["cut"], f"{part} of {title[:20]!r} is not cut off at its line's end ({got})"
    assert got["ellipsis"], f"{part} of {title[:20]!r} is cut off without an ellipsis at its line's end ({got})"
    assert got["inside"], f"{part} of {title[:20]!r} runs out of its window ({got})"
    assert hovered(board, w, whole), \
        f"resting the pointer on the window {title[:20]!r} shows no hover card with the whole text of its {part}"


@pytest.mark.parametrize("where", [BAND, RUNNING], ids=["band", "running"])
def test_WEB_318_nothing_a_window_shows_runs_past_its_fixed_height(board, where):
    """WEB-318, WEB-317: every element a window shows ends inside the window: what does not fit is cut."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    out = []
    for k in range(board.locator(where).count()):
        out += board.locator(where).nth(k).evaluate("""w => {
            const b = w.getBoundingClientRect();
            return [...w.querySelectorAll('*')].filter(e => e.getClientRects().length)
                .filter(e => getComputedStyle(e).position !== 'fixed')
                .filter(e => e.getBoundingClientRect().bottom > b.bottom + 0.5)
                .map(e => (w.getAttribute('aria-label') || '').slice(0, 20) + ' ' + e.className);
        }""")
    assert not out, f"these run past their window's bottom: {out}"


# --- WEB-319: a click anywhere opens the conversation ---------------------------------------------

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
    """Points of window `w`: by its corners, its middle."""
    b = w.bounding_box()
    return {"top-left corner": (b["x"] + 12, b["y"] + 12),
            "bottom-left corner": (b["x"] + 12, b["y"] + b["height"] - 12),
            "bottom-right corner": (b["x"] + b["width"] - 12, b["y"] + b["height"] - 12),
            "middle": (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)}


@pytest.mark.parametrize("where,title,sid", [
    (BAND, LONG, "s-fe0092"),
    (BAND, "Short", "s-fe0091"),
    (BAND, "Ended short", "s-fe0095"),
    (BAND, "On proj", "s-fe0093"),
    (RUNNING, LONG, "s-fe0097"),
    (RUNNING, "Tiny", "s-fe0096"),
    (RUNNING, BADGED, "s-fe0099"),
], ids=["band-running", "band-running-bare", "band-ended", "band-on-a-project", "running-now", "running-now-bare",
        "running-now-badged"])
def test_WEB_319_a_click_anywhere_on_a_window_but_its_buttons_and_action_badges_opens_its_conversation(board, where, title, sid):
    """WEB-319: a click on any part of a session's window but its buttons and its badges with an
    action of their own (its corners, its middle, what it is doing, its project and branch and its
    badges without an action), in the band (ended runs too) and in running now, opens /chat#<id>."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    w.scroll_into_view_if_needed()
    points = spots(w)
    for part in (".doing", ".branch"):
        e = w.locator(part).first
        if e.count() and e.bounding_box() and e.bounding_box()["height"]:
            d = e.bounding_box()
            points[part] = (d["x"] + 8, d["y"] + d["height"] / 2)
    missed = []
    for name, (x, y) in points.items():
        under = board.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); "
                               "return e && !!e.closest('.acts, button:not(.open), a[href]'); }", [x, y])
        if under:
            continue  # a button or a badge with an action of its own there: not this test's
        if not opened(board, sid, lambda: board.mouse.click(x, y)):
            missed.append(name)
        board.keyboard.press("Escape")
    assert not missed, f"clicking the window {title[:20]!r} at {missed} does not open its conversation /chat#{sid}"


@pytest.mark.parametrize("where,title,sid", [(BAND, "Short", "s-fe0091"), (RUNNING, "Tiny", "s-fe0096")],
                         ids=["band", "running-now"])
def test_WEB_319_a_windows_buttons_keep_their_own_action(board, where, title, sid):
    """WEB-319, WEB-102, WEB-294: the window's Stop and Delete buttons do their own thing: no click on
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


# --- WEB-320: the compact window -----------------------------------------------------------------

# The window's layout: its visible leaf texts with their boxes, its title, buttons and whether it
# shows a status dot before its title (WEB-320 has a bar along its top edge instead).
_LAYOUT = """w => {
    const box = e => { const b = e.getBoundingClientRect(); return {top: b.top, bottom: b.bottom, left: b.left, right: b.right, h: b.height}; };
    const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
    const texts = [];
    const walk = n => { for (const c of n.childNodes) {
        if (c.nodeType === 3 && c.textContent.trim()) { const r = document.createRange(); r.selectNodeContents(c);
            const e = c.parentElement; if (!vis(e)) continue;
            const s = getComputedStyle(e);
            texts.push({text: c.textContent.trim(), lines: r.getClientRects().length > 0 ? Math.round(r.getBoundingClientRect().height / (parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.3)) : 0,
                        top: r.getBoundingClientRect().top, mono: /mono/i.test(s.fontFamily) || /mono|courier/i.test(s.fontFamily),
                        muted: s.color !== getComputedStyle(w).color});
        } else if (c.nodeType === 1 && vis(c)) walk(c); } };
    walk(w);
    const title = w.querySelector('button.open');
    const acts = [...w.querySelectorAll('button')].filter(b => b !== title && vis(b));
    const wb = w.getBoundingClientRect();
    const dot = [...w.querySelectorAll('*')].filter(vis).find(e => { const b = e.getBoundingClientRect(), s = getComputedStyle(e);
        return b.width >= 4 && b.width <= 16 && Math.abs(b.width - b.height) < 1.5 && parseFloat(s.borderRadius) >= b.width / 2 - 0.5
               && !e.textContent.trim() && b.top < wb.top + 40 && title && b.right <= title.getBoundingClientRect().left + 1; });
    return {texts, title: title && box(title), acts: acts.map(box), dot: !!dot};
}"""


@pytest.mark.parametrize("where,title,whole", [
    (BAND, LONG, LONG), (BAND, "On proj", "On proj"), (BAND, "Ended short", "Ended short"),
    (RUNNING, LONG, LONG), (RUNNING, BADGED, BADGED), (RUNNING, "Working", "Working"),
], ids=["band-long", "band-on-a-project", "band-ended", "running-long", "running-badged", "running-working"])
def test_WEB_320_a_window_shows_no_dot_but_a_title_and_buttons_one_line_doing_badges_and_project_branch(board, where, title, whole):
    """WEB-320: a session's window shows no more than: a status bar along its top edge
    (test_WEB_320_a_window_shows_a_4px_bar_along_its_top_edge_in_its_status_colour; no status dot), its title on one line and its
    buttons on the first line; what it is doing on one muted line; one row of icon badges; and, for
    a run started on a project, `project · branch` on one muted monospaced line."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    got = w.evaluate(_LAYOUT)
    assert got["title"], f"the window {title[:20]!r} shows no title"
    assert not got["dot"], f"the window {title[:20]!r} shows a status dot before its title, not only the bar along its top edge"
    t = got["title"]
    assert t["h"] < 30, f"the title of {title[:20]!r} takes more than one line ({t})"
    for a in got["acts"]:
        assert a["top"] < t["bottom"] and a["bottom"] > t["top"], f"a button of {title[:20]!r} is not on the title's line ({a}, {t})"
    def sq(x):
        return " ".join(x.split())
    doing = sq(SAID) if title in (LONG, BADGED, "On proj") else ("Bash: " + sq(SAID) if title == "Working" else "")
    branch = f"proj · {BRANCH}" if title == "On proj" else ""
    stray, lines = [], {}
    for x in got["texts"]:
        text = sq(x["text"]).rstrip("…")
        if whole.startswith(text):
            kind = "title"
        elif doing and doing.startswith(text):
            kind = "doing"
            assert x["muted"], f"what {title[:20]!r} is doing is not muted ({x})"
        elif branch and branch.startswith(text):
            kind = "branch"
            assert x["mono"] and x["muted"], f"the project and branch of {title[:20]!r} is not muted and monospaced ({x})"
        elif text.isdigit():
            kind = "count"
        else:
            stray.append(x["text"])
            continue
        lines.setdefault(kind, set()).add(round(x["top"]))
        assert x["lines"] <= 1, f"the {kind} of {title[:20]!r} takes {x['lines']} lines, not one"
    assert not stray, f"the window {title[:20]!r} shows more than WEB-320 lets it: {stray}"
    if branch:
        assert "branch" in lines, f"the window {title[:20]!r} shows no `proj · branch` line: {got['texts']}"
    rows = w.evaluate("""w => { const t = w.querySelector('button.open');
        return [...new Set([...w.querySelectorAll('[aria-label]')].filter(e => e.getClientRects().length && !e.closest('button') && e !== w && e.parentElement.closest('[aria-label]') === w)
            .map(e => Math.round(e.getBoundingClientRect().top)))]; }""")
    assert len(rows) <= 1, f"the badges of {title[:20]!r} take {len(rows)} rows, not one: {rows}"


# --- WEB-321: icon badges -------------------------------------------------------------------------

def test_WEB_321_in_running_now_role_vm_and_orchestrator_are_icon_badges_and_no_pull_request_badge(board):
    """WEB-321: a window in running now shows its role, VM and orchestrator as icon badges with no
    text, each with an aria-label that names it, and no pull-request badge (WEB-163)."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    labels = w.evaluate("""w => [...w.querySelectorAll('[aria-label]')]
        .filter(e => e !== w && e.getClientRects().length && !e.closest('button') && e.parentElement.closest('[aria-label]') === w)
        .map(e => ({label: e.getAttribute('aria-label'), text: e.innerText.trim()}))""")
    def named(*words):
        return [x for x in labels if any(word.lower() in x["label"].lower() for word in words)]
    for what, words in {"role": ("reviewer",), "VM": ("VM",),
                        "orchestrator": ("orchestrator",)}.items():
        assert named(*words), f"the window shows no badge with an aria-label naming its {what}: {labels}"
    for x in labels:
        assert not x["text"] or x["text"].isdigit(), f"the badge {x['label']!r} shows text other than a count: {x['text']!r}"
    assert not named("pull request"), f"a window in running now shows a pull-request badge (its pull request is on its branch's heading, WEB-163): {labels}"
    text = " ".join(w.inner_text().split())
    for word in ("reviewer", "by orchestrator", "#12", "pull request", "VM"):
        assert word not in text, f"the window still shows {word!r} as text: {text!r}"


def badges(w):
    return w.evaluate("""w => [...w.querySelectorAll('[aria-label]')]
        .filter(e => e !== w && e.getClientRects().length && !e.closest('button') && e.parentElement.closest('[aria-label]') === w)
        .map(e => ({label: e.getAttribute('aria-label'), text: e.innerText.trim()}))""")


def test_WEB_321_in_the_band_the_pull_requests_are_an_icon_badge_with_their_count(board):
    """WEB-321: a window in the orchestrators band shows its pull requests as an icon badge with an
    aria-label naming them and no text but their count (1), not "#13"."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, BAND, LONG)
    prs = [x for x in badges(w) if "pull request" in x["label"].lower()]
    assert prs, f"the band's window shows no badge with an aria-label naming its pull requests: {badges(w)}"
    assert any(x["text"] == "1" for x in prs), f"the pull requests' badge shows no count 1: {prs}"
    assert "#13" not in w.inner_text(), f"the band's window shows its pull request as text: {w.inner_text()!r}"


# --- WEB-320: the status bar along the window's top edge -------------------------------------------

# The window's top rows as pixels: a screenshot of it, decoded in the page; and the status colour
# the page resolves for `var`, as [r, g, b].
_PIXELS = """async ([png, v]) => {
    const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const x = c.getContext('2d'); x.drawImage(img, 0, 0);
    const row = y => { const d = x.getImageData(0, y, img.width, 1).data, out = [];
        for (let i = 0; i < d.length; i += 4) out.push([d[i], d[i + 1], d[i + 2]]); return out; };
    const probe = document.createElement('i'); probe.style.color = `var(${v})`; document.body.append(probe);
    const want = getComputedStyle(probe).color.match(/[\\d.]+/g).slice(0, 3).map(Number); probe.remove();
    return {rows: [0, 1, 2, 3, 4, 5, 6, 7, 8].map(row), want, width: img.width};
}"""


@pytest.mark.parametrize("where,title,var", [
    (BAND, "Short", "--ok"), (RUNNING, "Tiny", "--ok"), (RUNNING, "Working", "--lamp-fill"),
    (RUNNING, "Asking", "--ask"),
], ids=["band-idle", "running-idle", "running-working", "running-question"])
def test_WEB_320_a_window_shows_a_4px_bar_along_its_top_edge_in_its_status_colour(board, where, title, var):
    """WEB-320: a session's window shows a bar 4 px deep along its whole top edge in its status
    colour: green (--ok) while idle, amber (--lamp-fill) while working, the question colour (--ask)
    while it asks a question; below it, the window is not that colour."""
    import base64
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    w.scroll_into_view_if_needed()
    board.mouse.move(0, 0)
    got = board.evaluate(_PIXELS, [base64.b64encode(w.screenshot(animations="disabled")).decode(), var])
    def near(p):
        return all(abs(a - b) <= 24 for a, b in zip(p, got["want"]))
    width = got["width"]
    xs = [round(width * f) for f in (0.15, 0.5, 0.85)]
    bar = [y for y, row in enumerate(got["rows"]) if all(near(row[x]) for x in xs)]
    assert bar, (f"the window {title!r} shows no bar along its top edge in {var} {got['want']}: "
                 f"its top rows are {[row[xs[1]] for row in got['rows']]}")
    assert 3 <= len(bar) <= 5 and bar[0] <= 1, (f"the {var} bar along the top of {title!r} is not 4 px deep at its top "
                                                f"edge: rows {bar} of {[row[xs[1]] for row in got['rows']]}")
    assert not near(got["rows"][8][xs[1]]), f"the window {title!r} is {var} below its bar, not only along its top edge"


# --- WEB-322: the hover card ----------------------------------------------------------------------

def test_WEB_322_resting_the_pointer_shows_a_hover_card_with_role_orchestrator_title_doing_and_badges(board):
    """WEB-322: with the pointer on a window, a hover card beside it shows its role, "by
    orchestrator N", its whole title, all it is doing and the name of each of its badges."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    got = hovered(board, w, BADGED)
    assert got, "resting the pointer on the window shows no hover card with its whole title"
    text = " ".join(got)
    for want in ("reviewer", "by orchestrator fe0091", " ".join(SAID.split())):
        assert want in text, f"the hover card does not show {want[:40]!r}: {text[:300]!r}"
    names = w.evaluate("""w => [...w.querySelectorAll('[aria-label]')]
        .filter(e => e !== w && e.getClientRects().length && !e.closest('button') && e.parentElement.closest('[aria-label]') === w).map(e => e.getAttribute('aria-label'))""")
    assert names, "the window shows no badges (WEB-321)"
    for n in names:
        assert " ".join(n.split()) in text, f"the hover card does not name the badge {n!r}: {text[:300]!r}"


def focus(board, w):
    """Give window `w` keyboard focus: tab to it (or to its title button within it)."""
    board.locator("body").focus()
    for _ in range(200):
        board.keyboard.press("Tab")
        if w.evaluate("w => w.contains(document.activeElement)"):
            return
    raise AssertionError("tabbing through the page never focuses the window")


def test_WEB_322_keyboard_focus_on_a_window_shows_its_hover_card(board):
    """WEB-322: a window that takes keyboard focus shows its hover card."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    board.mouse.move(1, 1)
    w = window(board, RUNNING, BADGED)
    focus(board, w)
    board.wait_for_timeout(600)
    assert card(board, w, BADGED), "the focused window shows no hover card with its whole title"


# --- WEB-323: closing the hover card --------------------------------------------------------------

def test_WEB_323_the_card_stays_while_the_pointer_is_on_it_and_closes_once_it_leaves_both(board):
    """WEB-323: the hover card stays while the pointer moves from the window onto it, and closes once
    the pointer leaves the window and the card."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    assert hovered(board, w, BADGED), "resting the pointer on the window shows no hover card"
    c = board.evaluate("""([w, text]) => { const sq = t => (t || '').replace(/\\s+/g, ' ').trim();
        const e = [...document.querySelectorAll('body *')].filter(e => !w.contains(e) && e.getClientRects().length
            && sq(e.innerText).includes(sq(text))).pop();
        const b = e.getBoundingClientRect(); return {x: b.left + b.width / 2, y: b.top + b.height / 2}; }""",
                       [w.element_handle(), BADGED])
    board.mouse.move(c["x"], c["y"], steps=8)
    board.wait_for_timeout(500)
    assert card(board, w, BADGED), "the hover card closed when the pointer moved onto it"
    board.mouse.move(2, 2, steps=8)
    board.wait_for_timeout(800)
    assert not card(board, w, BADGED), "the hover card stays open once the pointer left the window and the card"


def test_WEB_323_escape_closes_the_hover_card(board):
    """WEB-323: pressing Escape closes the hover card."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    assert hovered(board, w, BADGED), "resting the pointer on the window shows no hover card"
    board.keyboard.press("Escape")
    board.wait_for_timeout(500)
    assert not card(board, w, BADGED), "Escape does not close the hover card"


def test_WEB_323_losing_keyboard_focus_closes_the_hover_card(board):
    """WEB-323: the hover card a focused window shows closes once the window loses keyboard focus."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    board.mouse.move(1, 1)
    w = window(board, RUNNING, BADGED)
    focus(board, w)
    board.wait_for_timeout(600)
    assert card(board, w, BADGED), "the focused window shows no hover card"
    while w.evaluate("w => w.contains(document.activeElement)"):
        board.keyboard.press("Tab")
    board.wait_for_timeout(600)
    assert not card(board, w, BADGED), "the hover card stays open once the window lost keyboard focus"


# --- VM-72, VM-102: the VM badge on a session's window --------------------------------------------

def vm_badge(w):
    return w.locator("[aria-label*='VM']:not(button)").first


def test_VM_72_the_vm_is_an_icon_badge_on_the_window_named_in_its_hover_card_and_goes_with_the_vm(board):
    """VM-72: while the run has its VM, its window shows a VM icon badge (no text "VM"), its label in the
    window's hover card; the badge goes once the VM is no longer listed."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    b = vm_badge(w)
    assert b.count() and b.is_visible(), "the window shows no badge with an aria-label naming its VM"
    assert not b.inner_text().strip(), f"the VM badge shows text, not an icon: {b.inner_text()!r}"
    assert b.locator("svg").count(), "the VM badge shows no icon"
    label = b.get_attribute("aria-label")
    got = hovered(board, w, BADGED)
    assert got and " ".join(label.split()) in " ".join(got), f"the hover card does not name the VM badge {label!r}: {got}"
    board.mouse.move(2, 2)
    board.evaluate("""() => {
        const s = dashboard.state.sessions.find(s => s.id === 's-fe0099');
        s.items = s.items.filter(i => i.ref !== 'VM');
        dashboard.render();
    }""")
    board.wait_for_timeout(300)
    assert not vm_badge(w).count(), "the VM badge stays on the window once the VM is gone"


def test_VM_102_WEB_319_a_click_on_the_vm_badge_opens_the_cloud_console_not_the_conversation(board):
    """VM-102, WEB-319: a click on the window's VM badge opens the VM in the Google Cloud console,
    not the session's conversation."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    board.context.route("https://console.cloud.google.com/**", lambda r: r.fulfill(body="console", content_type="text/html"))
    b = vm_badge(window(board, RUNNING, BADGED))
    assert b.count(), "the window shows no VM badge"
    pages = []
    board.context.on("page", lambda p: pages.append(p))
    b.click()
    for _ in range(50):
        if any(p.url.startswith("https://console.cloud.google.com/") for p in pages) or board.url.startswith(CONSOLE):
            break
        board.wait_for_timeout(100)
    urls = [p.url for p in pages] + [board.url]
    assert not any("/chat#s-fe0099" in u for u in urls), f"clicking the VM badge opened the conversation: {urls}"
    assert any(u.startswith(CONSOLE.split("?")[0]) for u in urls), f"clicking the VM badge did not open the Cloud console: {urls}"
