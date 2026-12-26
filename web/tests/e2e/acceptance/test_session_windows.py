"""Acceptance: REQUIREMENTS.md › the dashboard's session windows, in the orchestrators band (WEB-167)
and in running now (WEB-31): one fixed height (WEB-317), each text on one line cut off with an
ellipsis and shown whole in the extended view (WEB-318), a click anywhere but on buttons and badges with
an action opening its conversation (WEB-319), the compact window (WEB-320), icon badges (WEB-321),
the info button and its extended view (WEB-322) and how it closes (WEB-323), the role badge's
monogram (WEB-324), the extended view's layout (WEB-325), and the VM badge (VM-72, VM-102); in a real browser, on the dashboard of web/tests/e2e/conftest.py (`board`).

The sessions are listed by the page's /api/state answers (as test_web_sessions.py's `listed` does):
running and ended runs of group work in the band, running sessions of proj in running now, with
short and long titles, long things they are doing, and a long project branch. CI deals these tests out one by one, not the file to one worker (.github/ci.py's PARTS["pages"]): each has a
dashboard of its own (`board`), and none may take a fixed port or leave another something to find."""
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
    # running now, with roles of a two-word, a one-word and a one-letter label (WEB-324)
    session(run_id="fe009b", title="Coder", role="coding-agent"),
    session(run_id="fe009c", title="Second reviewer", role="reviewer"),
    session(run_id="fe009d", title="Lettered", role="q"),
]
REVIEWER_DESCRIPTION = "Reads every change against the specification and reports what breaks"
ROLES = [{"name": "reviewer", "label": "Reviewer", "description": REVIEWER_DESCRIPTION},
         {"name": "coding-agent", "label": "Coding agent", "description": "Writes the code"},
         {"name": "q", "label": "q", "description": "A role of one letter"}]
BAND, RUNNING = ".orchestrators .window", ".running .window"


def until(board, test, within=10):
    """What `test` gives once it is true, or as it is after `within` seconds; the page goes on meanwhile."""
    for _ in range(within * 20):
        if found := test():
            return found
        board.wait_for_timeout(50)
    return test()


def listed(board):
    """The page's /api/state answers list SESSIONS after the server's own; the page reloaded. What a test changes of them, or of
    the roles, it changes in `board.sessions` and `board.roles`, and waits for the page to show it: the page reads them again
    every 3 s, and what a test put into the page itself would be gone with the next answer."""
    board.sessions, board.roles = [dict(s) for s in SESSIONS], [dict(r) for r in ROLES]

    def answer(route):
        got = route.fetch()
        body = got.json()
        body["groups"] = sorted(set(body.get("groups") or []) | {"work"})
        body["sessions"] = body["sessions"] + board.sessions
        mine = {r["name"] for r in board.roles}
        body["roles"] = [r for r in body.get("roles") or [] if r.get("name") not in mine] + board.roles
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


def of(board, run_id):
    """The session of the run `run_id`, as the page's next answer lists it."""
    return next(s for s in board.sessions if s["run_id"] == run_id)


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
    of(board, "fe0096")["said"] = f"{SAID} {SAID}"
    assert until(board, lambda: SAID[:60] in w.inner_text()), f"the window does not show what it is doing now: {w.inner_text()!r}"
    assert round(w.bounding_box()["height"]) == round(before), \
        f"the window grew from {before} to {w.bounding_box()['height']} px with what it is doing"


# --- the extended view (WEB-322, WEB-323) --------------------------------------------------------

# The visible elements that show `text` (squeezed) outside window `w`'s own face (outside it, or in a
# popover or dialog within it): of each, the extended view that holds it, as an element.
_VIEWS = """([w, text]) => {
    const sq = t => (t || '').replace(/\\s+/g, ' ').trim();
    const pop = e => e.closest('[popover], [role=dialog], [role=tooltip]');
    const off = e => !w.contains(e) || (pop(e) && w.contains(pop(e)) && pop(e) !== w);
    const leaves = [...document.querySelectorAll('body *')]
        .filter(e => off(e) && !e.contains(w) && e.getClientRects().length)
        .filter(e => { const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.opacity !== '0'; })
        .filter(e => sq(e.innerText).includes(sq(text)))
        .filter(e => ![...e.children].some(c => sq(c.innerText).includes(sq(text))));
    return leaves.map(e => { let p = pop(e);
        if (!p) { p = e; while (p.parentElement && p.parentElement !== document.body && !p.parentElement.contains(w)) p = p.parentElement; }
        return p; });
}"""


def views(board, w, text):
    """The extended views beside window `w` that show `text` whole, as element handles; [] for none."""
    got = board.evaluate_handle(_VIEWS, [w.element_handle(), text])
    out = [v.as_element() for v in got.get_properties().values()]
    return [v for v in out if v]


def card(board, w, text):
    """The texts of the extended view(s) beside window `w` that show `text` whole; [] for none."""
    return [" ".join(v.inner_text().split()) for v in views(board, w, text)]


def info(w):
    """Window `w`'s info button (WEB-322)."""
    return w.locator("button[aria-label='Session details']")


def extended(board, w, text, wait=3000):
    """Click window `w`'s info button and wait for its extended view to show `text`: its texts."""
    w.scroll_into_view_if_needed()
    b = info(w)
    assert b.count(), (f"the window shows no info button with the aria-label 'Session details' (WEB-322): its buttons "
                       f"are {w.locator('button').evaluate_all('bs => bs.map(b => b.getAttribute(`aria-label`) || b.innerText)')}")
    b.first.click()
    for _ in range(wait // 100):
        got = card(board, w, text)
        if got:
            return got
        board.wait_for_timeout(100)
    return []


# --- WEB-318: one line, cut off with an ellipsis, whole in the extended view -------------------------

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
def test_WEB_318_text_that_does_not_fit_its_one_line_is_cut_with_an_ellipsis_and_whole_in_the_extended_view(board, where, title, part, whole):
    """WEB-318: a window's title, what it is doing and its project and branch, too long for their one
    line, are cut off at the line's end inside the window, marked by an ellipsis, and the window's
    extended view (WEB-322, opened by its info button) shows the whole text."""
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
    assert extended(board, w, whole), \
        f"the info button of the window {title[:20]!r} opens no extended view with the whole text of its {part}"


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
        elif len(text) <= 2 and text.isalpha():
            kind = "count"  # the role badge's monogram (WEB-324)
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
        .map(e => ({label: e.getAttribute('aria-label'), text: (e.innerText ?? e.textContent ?? '').trim()}))""")
    def named(*words):
        return [x for x in labels if any(word.lower() in x["label"].lower() for word in words)]
    for what, words in {"role": ("reviewer",), "VM": ("VM",),
                        "orchestrator": ("orchestrator",)}.items():
        assert named(*words), f"the window shows no badge with an aria-label naming its {what}: {labels}"
    for x in labels:
        if "role" in x["label"].lower():
            continue  # its monogram (WEB-324)
        assert not x["text"] or x["text"].isdigit(), f"the badge {x['label']!r} shows text other than a count: {x['text']!r}"
    assert not named("pull request"), f"a window in running now shows a pull-request badge (its pull request is on its branch's heading, WEB-163): {labels}"
    text = " ".join(w.inner_text().split())
    for word in ("reviewer", "by orchestrator", "#12", "pull request", "VM"):
        assert word not in text, f"the window still shows {word!r} as text: {text!r}"


def badges(w):
    return w.evaluate("""w => [...w.querySelectorAll('[aria-label]')]
        .filter(e => e !== w && e.getClientRects().length && !e.closest('button') && e.parentElement.closest('[aria-label]') === w)
        .map(e => ({label: e.getAttribute('aria-label'), text: (e.innerText ?? e.textContent ?? '').trim()}))""")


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


# --- WEB-322: the info button and the extended view ----------------------------------------------

def sq(x):
    return " ".join(x.split())


@pytest.mark.parametrize("where,title", [(BAND, "Short"), (RUNNING, BADGED)], ids=["band", "running-now"])
def test_WEB_322_a_window_has_an_info_button_beside_its_buttons_that_toggles_aria_expanded(board, where, title):
    """WEB-322: a window shows an (i) icon button with the aria-label "Session details" in its button
    row, on its first line beside Stop and Delete; its aria-expanded is false, and true once clicked (the
    extended view open)."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    b = info(w)
    assert b.count() == 1, f"the window {title[:20]!r} shows no info button with the aria-label 'Session details'"
    b = b.first
    assert b.is_visible() and b.locator("svg").count(), "the info button is not shown as an icon"
    assert not sq(b.inner_text()), f"the info button shows text, not an (i) icon: {b.inner_text()!r}"
    stop = w.locator("button[aria-label='Stop session']").first.bounding_box()
    mine = b.bounding_box()
    assert mine["y"] < stop["y"] + stop["height"] and mine["y"] + mine["height"] > stop["y"], \
        f"the info button {mine} is not in the button row beside Stop {stop}"
    assert b.get_attribute("aria-expanded") == "false", f"the closed info button's aria-expanded is {b.get_attribute('aria-expanded')!r}"
    b.click()
    assert until(board, lambda: b.get_attribute("aria-expanded") == "true"), f"with the extended view open, aria-expanded is {b.get_attribute('aria-expanded')!r}"
    assert card(board, w, title), "a click on the info button opens no extended view with the window's whole title"


def test_WEB_322_the_extended_view_shows_title_doing_role_name_orchestrator_line_and_badges(board):
    """WEB-322: the extended view shows the whole title, all the session is doing, the name of its
    role (not its description), "Started by orchestrator <id>" with no title in parentheses after it,
    and the name of each of its badges."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    got = extended(board, w, BADGED)
    assert got, "the info button opens no extended view with the window's whole title"
    text = " ".join(got)
    for want in ("Reviewer", "Started by orchestrator fe0091", sq(SAID)):
        assert want in text, f"the extended view does not show {want[:40]!r}: {text[:400]!r}"
    assert REVIEWER_DESCRIPTION not in text, f"the extended view shows the role's description: {text[:400]!r}"
    import re
    after = re.search(r"Started by orchestrator fe0091\s*(\S?)", text)
    assert after and after.group(1) != "(", f"the line 'Started by orchestrator fe0091' is followed by a title in parentheses: {text[:400]!r}"
    names = [x["label"] for x in badges(w)]
    assert names, "the window shows no badges (WEB-321)"
    for n in names:
        assert sq(n) in text, f"the extended view does not name the badge {n!r}: {text[:400]!r}"


@pytest.mark.parametrize("where,title,status", [(RUNNING, BADGED, "idle"), (RUNNING, "Working", "working"),
                                                (RUNNING, "Asking", "question")], ids=["idle", "working", "question"])
def test_WEB_322_the_extended_view_shows_no_status(board, where, title, status):
    """WEB-322: the extended view does not show the session's status (idle, working, asking)."""
    import re
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, where, title)
    got = extended(board, w, title)
    assert got, f"the info button of {title!r} opens no extended view with its title"
    text = " ".join(got)
    words = r"\b(idle|working|starting|asks? a question|asking|waiting for (an )?answer|status)\b"
    rest = text.replace(title, "").replace(sq(SAID), "")
    for n in badges(w):
        rest = rest.replace(sq(n["label"]), "")
    hit = re.search(words, rest, re.I)
    assert not hit, f"the extended view of the {status} session {title!r} shows its status ({hit.group(0)!r}): {text[:300]!r}"


def test_WEB_322_the_extended_view_shows_the_project_and_branch(board):
    """WEB-322, WEB-308: the extended view of a run on a project shows its project and its whole branch."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, BAND, "On proj")
    got = extended(board, w, BRANCH)
    assert got, "the extended view of a run on a project does not show its whole branch"
    assert "proj" in " ".join(got).replace(BRANCH, ""), f"the extended view does not show the project: {got}"


def test_WEB_322_resting_the_pointer_or_keyboard_focus_opens_no_extended_view(board):
    """WEB-322: the extended view does not open when the pointer rests on the window or the window
    takes keyboard focus."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    assert info(w).count(), "the window shows no info button with the aria-label 'Session details'"
    w.scroll_into_view_if_needed()
    bb = w.bounding_box()
    board.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    board.wait_for_timeout(1500)
    assert not card(board, w, SAID), "resting the pointer on the window opens its extended view"
    board.mouse.move(1, 1)
    focus(board, w)
    board.wait_for_timeout(1000)
    assert not card(board, w, SAID), "keyboard focus on the window opens its extended view"


def test_WEB_319_a_click_on_the_info_button_does_not_open_the_conversation(board):
    """WEB-319, WEB-322: a click on the window's info button opens its extended view, not /chat#<id>."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, "Tiny")
    assert info(w).count(), "the window shows no info button with the aria-label 'Session details'"
    assert not opened(board, "s-fe0096", lambda: info(w).first.click()), "a click on the info button opened the conversation"


def focus(board, w):
    """Give window `w` keyboard focus: tab to it (or to its title button within it)."""
    board.locator("body").focus()
    for _ in range(200):
        board.keyboard.press("Tab")
        if w.evaluate("w => w.contains(document.activeElement)"):
            return
    raise AssertionError("tabbing through the page never focuses the window")


# --- WEB-323: closing the extended view -----------------------------------------------------------

def _opened(board):
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    assert extended(board, w, BADGED), "the info button opens no extended view"
    return w


def test_WEB_323_escape_closes_the_extended_view(board):
    """WEB-323: pressing Escape closes the extended view."""
    w = _opened(board)
    board.keyboard.press("Escape")
    assert until(board, lambda: not card(board, w, BADGED)), "Escape does not close the extended view"
    assert until(board, lambda: info(w).first.get_attribute("aria-expanded") == "false"), "aria-expanded stays true once Escape closed the view"


def test_WEB_323_a_click_outside_closes_the_extended_view(board):
    """WEB-323: a click outside the extended view (on the page's empty corner) closes it."""
    w = _opened(board)
    board.mouse.click(3, board.viewport_size["height"] - 3)
    assert until(board, lambda: not card(board, w, BADGED)), "a click outside the extended view does not close it"


def test_WEB_323_a_click_inside_the_extended_view_keeps_it_open(board):
    """WEB-323: only a click outside closes the view: one on the view's own text keeps it open."""
    w = _opened(board)
    v = views(board, w, BADGED)[0]
    bb = v.bounding_box()
    board.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + 6)
    board.wait_for_timeout(500)
    assert card(board, w, BADGED), "a click inside the extended view closed it"


def test_WEB_323_a_second_click_on_the_info_button_closes_the_extended_view(board):
    """WEB-323: clicking the info button again closes the extended view; aria-expanded is false."""
    w = _opened(board)
    info(w).first.click()
    assert until(board, lambda: not card(board, w, BADGED)), "a second click on the info button does not close the extended view"
    assert until(board, lambda: info(w).first.get_attribute("aria-expanded") == "false"), "aria-expanded stays true once the view closed"


def test_WEB_323_the_extended_view_stays_open_when_the_pointer_leaves_the_window(board):
    """WEB-323: the view closes only on Escape, a click outside or the info button: moving the pointer
    away (the old hover card's close) keeps it open."""
    w = _opened(board)
    board.mouse.move(2, 2, steps=8)
    board.wait_for_timeout(800)
    assert card(board, w, BADGED), "the extended view closed when the pointer left the window"


# --- WEB-324: the role badge's monogram ---------------------------------------------------------

def role_badge(w):
    return w.evaluate_handle("""w => [...w.querySelectorAll('[aria-label]')]
        .find(e => e !== w && e.getClientRects().length && !e.closest('button') && /role/i.test(e.getAttribute('aria-label')))""").as_element()


@pytest.mark.parametrize("title,label,mono", [(BADGED, "Reviewer", "Re"), ("Coder", "Coding agent", "CA"), ("Lettered", "q", "Q")],
                         ids=["one-word", "two-words", "one-letter"])
def test_WEB_324_the_role_badge_is_round_holding_the_monogram_of_the_roles_label(board, title, label, mono):
    """WEB-324: the role badge is round, holds the monogram of the role's label (`CA` for "Coding
    agent", `Re` for "Reviewer", `Q` for "q"), with an aria-label and a title naming the role."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, title)
    b = role_badge(w)
    assert b, f"the window {title[:20]!r} shows no badge whose aria-label names its role: {badges(w)}"
    assert sq(b.inner_text()) == mono, f"the role badge of {label!r} shows {b.inner_text()!r}, not the monogram {mono!r}"
    for attr in ("aria-label", "title"):
        v = b.get_attribute(attr) or ""
        assert label.lower() in v.lower(), f"the role badge's {attr} {v!r} does not name the role {label!r}"
    shape = b.evaluate("e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); "
                       "return {w: r.width, h: r.height, radius: parseFloat(s.borderTopLeftRadius)}; }")
    assert abs(shape["w"] - shape["h"]) < 1.5 and shape["radius"] >= shape["w"] / 2 - 0.5, f"the role badge is not round: {shape}"


# The badge's fill and its text's colour as [r, g, b] (the fill of the nearest ancestor with one).
_FILL = """e => { const rgb = c => (c.match(/[\\d.]+/g) || []).map(Number);
    let f = e; while (f && rgb(getComputedStyle(f).backgroundColor)[3] === 0) f = f.parentElement;
    const bg = f ? rgb(getComputedStyle(f).backgroundColor) : [255, 255, 255];
    const t = [...e.querySelectorAll('*')].find(c => c.childNodes.length && [...c.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) || e;
    return {bg: bg.slice(0, 3), fg: rgb(getComputedStyle(t).color).slice(0, 3), own: f === e}; }"""


def contrast(a, b):
    def lum(c):
        c = [x / 255 for x in c]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted([lum(a), lum(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_WEB_324_the_role_badges_colour_is_taken_by_the_roles_name_alone(board):
    """WEB-324: the role badge is filled with a colour of its own (not the window's), the same for a
    role of the same name on every window, unchanged when the role's label and description change,
    and different roles are not all one colour (a palette)."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    fills = {}
    for title in (BADGED, "Second reviewer", "Coder", "Lettered"):
        b = role_badge(window(board, RUNNING, title))
        assert b, f"the window {title!r} shows no role badge"
        fills[title] = b.evaluate(_FILL)
    assert all(f["own"] for f in fills.values()), f"a role badge has no fill of its own: {fills}"
    assert fills[BADGED]["bg"] == fills["Second reviewer"]["bg"], f"two windows of the role reviewer have different colours: {fills}"
    assert len({tuple(f["bg"]) for f in fills.values()}) >= 2, f"every role gets one and the same colour, not one from a palette by name: {fills}"
    next(r for r in board.roles if r["name"] == "reviewer").update(label="Zeta checker", description="other")
    renamed = lambda: (b := role_badge(window(board, RUNNING, BADGED))) and "Zeta checker" in (b.get_attribute("aria-label") or "")  # noqa: E731
    assert until(board, renamed), "the role badge does not name the role by its new label"
    b = role_badge(window(board, RUNNING, BADGED))
    assert b and b.evaluate(_FILL)["bg"] == fills[BADGED]["bg"], \
        f"the reviewer badge's colour changed with the role's label: {b and b.evaluate(_FILL)} vs {fills[BADGED]}"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_WEB_324_every_role_badges_monogram_has_a_contrast_of_at_least_4_5(board, theme):
    """WEB-324: in the light and the dark theme, each role badge's monogram has a contrast ratio of at
    least 4.5:1 against its fill, for many role names (so for every palette colour in use)."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    board.evaluate("t => { document.documentElement.dataset.theme = t; document.dispatchEvent(new Event('themechange')); }", theme)
    board.sessions += [session(run_id=f"ro{i}", title=f"Role {c}", role=f"role-{c}{i}") for i, c in enumerate("abcdefghijklmnopqrstuvwx")]
    window(board, RUNNING, "Role x").wait_for(timeout=15_000)
    low = []
    for k in range(24):
        w = window(board, RUNNING, f"Role {'abcdefghijklmnopqrstuvwx'[k]}")
        b = role_badge(w)
        assert b, f"the window of role-{k} shows no role badge"
        f = b.evaluate(_FILL)
        assert f["own"] and sq(b.inner_text()), f"the role badge of role-{k} is no filled monogram: {f}, {b.inner_text()!r}"
        if contrast(f["bg"], f["fg"]) < 4.5:
            low.append((k, f, round(contrast(f["bg"], f["fg"]), 2)))
    assert not low, f"in the {theme} theme these role badges' monograms have a contrast below 4.5:1: {low}"


# --- WEB-325: nothing in the extended view is cut off ---------------------------------------------

def test_WEB_325_nothing_in_the_extended_view_is_cut_off_and_its_text_wraps(board):
    """WEB-325: no element of the extended view is cut off with an ellipsis (or clamped); its long
    title and what it is doing wrap over several lines."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, BAND, LONG)
    assert extended(board, w, LONG), "the info button opens no extended view with the whole title"
    v = views(board, w, LONG)[0]
    cut = v.evaluate("""v => [v, ...v.querySelectorAll('*')].filter(e => e.getClientRects().length).filter(e => {
        const s = getComputedStyle(e);
        return (s.textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth + 1) || (s.webkitLineClamp && s.webkitLineClamp !== 'none')
            || /…$/.test((e.innerText ?? e.textContent ?? '').trim()); }).map(e => (e.getAttribute('class') || e.tagName) + ': ' + (e.innerText ?? e.textContent ?? '').slice(0, 40))""")
    assert not cut, f"these are cut off in the extended view: {cut}"
    wraps = v.evaluate("""v => { const r = document.createRange(); r.selectNodeContents(v);
        return {lines: new Set([...r.getClientRects()].map(x => Math.round(x.top))).size}; }""")
    assert wraps["lines"] >= 4, f"the extended view's long title and doing do not wrap: {wraps}"


def test_WEB_325_project_and_branch_stand_in_a_monospaced_chip_of_their_own(board):
    """WEB-325: in the extended view the project and branch stand in a monospaced chip (an element with
    a fill or border of its own) that holds nothing of what the session is doing."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, BAND, "On proj")
    assert extended(board, w, BRANCH), "the extended view does not show the whole branch"
    v = views(board, w, BRANCH)[0]
    got = v.evaluate("""(v, [branch, said]) => { const sq = t => (t || '').replace(/\\s+/g, ' ').trim();
        const all = [v, ...v.querySelectorAll('*')].filter(e => sq(e.innerText).includes(branch));
        const chips = all.filter(e => { const s = getComputedStyle(e);
            const fill = !/rgba\\(0, 0, 0, 0\\)|transparent/.test(s.backgroundColor) && e !== v;
            const border = parseFloat(s.borderTopWidth) > 0 && s.borderTopStyle !== 'none' && e !== v;
            return (fill || border) && /mono|courier|consol/i.test(s.fontFamily) && !sq(e.innerText).includes(sq(said).slice(0, 30)); });
        return chips.map(e => sq(e.innerText)); }""", [BRANCH, SAID])
    assert got, "the project and branch do not stand in a monospaced chip of their own, apart from what the session is doing"
    assert any("proj" in c for c in got), f"the chip does not hold the project: {got}"


def test_WEB_325_an_extended_view_taller_than_the_room_scrolls(board):
    """WEB-325: where the extended view is taller than the room beside the window, it stays within the
    page and scrolls."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    of(board, "fe0097")["said"] = " ".join([SAID] * 8)
    board.set_viewport_size({"width": 1400, "height": 320})
    w = window(board, RUNNING, LONG)
    assert extended(board, w, f"{SAID} {SAID}", 10_000), "the info button opens no extended view with all that the session is doing now"
    v = views(board, w, LONG)[0]
    got = v.evaluate("""v => { const b = v.getBoundingClientRect();
        const scrolls = [v, ...v.querySelectorAll('*')].some(e => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1);
        return {top: b.top, bottom: b.bottom, h: innerHeight, scrolls}; }""")
    assert got["top"] >= -1 and got["bottom"] <= got["h"] + 1, f"the tall extended view runs off the page: {got}"
    assert got["scrolls"], f"the extended view taller than the room does not scroll: {got}"


# --- VM-72, VM-102: the VM badge on a session's window --------------------------------------------

def vm_badge(w):
    return w.locator("[aria-label*='VM']:not(button)").first


def test_VM_72_the_vm_is_an_icon_badge_on_the_window_named_in_its_extended_view_and_goes_with_the_vm(board):
    """VM-72: while the run has its VM, its window shows a VM icon badge (no text "VM"), its label in the
    window's extended view (WEB-322); the badge goes once the VM is no longer listed."""
    board.set_viewport_size({"width": 1400, "height": 900})
    listed(board)
    w = window(board, RUNNING, BADGED)
    b = vm_badge(w)
    assert b.count() and b.is_visible(), "the window shows no badge with an aria-label naming its VM"
    assert not b.inner_text().strip(), f"the VM badge shows text, not an icon: {b.inner_text()!r}"
    assert b.locator("svg").count(), "the VM badge shows no icon"
    label = b.get_attribute("aria-label")
    got = extended(board, w, BADGED)
    assert got and " ".join(label.split()) in " ".join(got), f"the extended view does not name the VM badge {label!r}: {got}"
    board.keyboard.press("Escape")
    of(board, "fe0099")["items"] = [PR]
    assert until(board, lambda: not vm_badge(w).count()), "the VM badge stays on the window once the VM is gone"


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
