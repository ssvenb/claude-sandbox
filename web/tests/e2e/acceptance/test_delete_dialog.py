"""Acceptance: REQUIREMENTS.md › Session lifecycle, the delete dialog of a session (WEB-294..WEB-299,
WEB-104, WEB-234) and the plugins' offers to tidy up with it (PLG-27, PLG-66, GH-17), in a real
browser: the dashboard of web/tests/e2e/conftest.py (`board`), whose stand-in polling job answers
web.json and logs each action it is asked to run to `actions` ("<plugin> <action> <arg>").

The pages here are pages of their own in the board's browser, with no answering script: the test
clicks the dialog's options itself. The delete dialog is found by its text, **Delete this session?**,
in a dialog of the page ([role=alertdialog], [role=dialog] or an open <dialog>); its options are its
buttons, by their text."""
import json
import urllib.request

import pytest
from support.browser import RUN
from support.poll import write_whole

DIALOG = ":is([role=alertdialog], [role=dialog], dialog[open])"
DELETE_DIALOG = f"{DIALOG}:has(:text-is('Delete this session?'))"
OPTION = "Close session and PR"  # the option label of the plugin that lists it (GH-16)


# --- helpers --------------------------------------------------------------------------------------

def offer(board, *items):
    """The project's view: its run's items are `items` (and its merged #2, which offers nothing)."""
    said = json.loads(board.web_json.read_text())
    merged = [i for i in said["run_items"] if i["ref"] == "#2"]
    said["run_items"] = merged + list(items)
    write_whole(board.web_json, json.dumps(said))


BRANCH = "feat/dialog"  # the branch the board's run RUN works on, as its record keeps it (SET-82)


@pytest.fixture(autouse=True)
def recorded_run(board, recorded):
    """The board's run RUN has a record on its machine, kept by run.sh, that keeps BRANCH in proj as the
    branch it works on: its pull requests are those on BRANCH (GH-16), not those a plugin tied to it."""
    recorded(RUN, "--project", "proj", "--role", "coder", "--branch", BRANCH)


def pr(n, **on_delete):
    """An open pull request #n of the run (on the branch its record keeps, GH-16; naming no run), with
    its on_delete (PLG-66: `option` and/or `ask`)."""
    return {"ref": f"#{n}", "title": f"PR {n}", "url": f"https://example.test/pr/{n}", "branch": BRANCH,
            "section": "Pull requests", "status": "ok", "status_text": "CI: passing",
            "on_delete": {"plugin": "a-plugin", "action": "close-pr", "arg": str(n), **on_delete}}


def page(board, url=None, width=1400):
    p = board.context.new_page()
    p.set_viewport_size({"width": width, "height": 800})
    p.goto(url or board.base)
    return p


def stop(board, s):
    urllib.request.urlopen(urllib.request.Request(f"{board.base}/api/sessions/{s['id']}/stop", b"", method="POST"))


def listed_ids(board):
    return [s["id"] for s in json.load(urllib.request.urlopen(board.base + "/api/state"))["sessions"]]


def dialog(p, timeout=10_000):
    """The delete dialog, once shown."""
    d = p.locator(DELETE_DIALOG).last
    try:
        d.wait_for(state="visible", timeout=timeout)
    except Exception:
        asked = p.eval_on_selector_all(DIALOG, "ds => ds.map(d => d.innerText)")
        raise AssertionError(f"no dialog 'Delete this session?' was shown; the page's dialogs: {asked}") from None
    return d


def options(d):
    """The texts of the dialog's visible buttons, in order."""
    return [" ".join(t.split()) for t in d.locator("button:visible").all_inner_texts()]


def choose(d, text):
    d.get_by_role("button", name=text, exact=True).click()


def actions(board, expected=0, wait=1500):
    """What the polling service was asked to run: once there are `expected` of them, and after a while more, in which one too many would arrive."""
    def ran():
        return board.actions.read_text().splitlines() if board.actions.exists() else []
    for _ in range(200):
        if len(ran()) >= expected:
            break
        board.wait_for_timeout(100)
    board.wait_for_timeout(wait)
    return ran()


def gone(board, s, within=10):
    for _ in range(within * 10):
        if s["id"] not in listed_ids(board):
            return True
        board.wait_for_timeout(100)
    return False


def press_delete(p, where):
    """Clicks the trash can of the one session: on its window, in the ended list, or in its tab's header."""
    sel = {"window": ".window button[aria-label='Delete session']",
           "ended": "ul.ended button[aria-label='Delete session']",
           "tab": "button[aria-label='Delete session']"}[where]
    button = p.locator(sel).first
    button.wait_for(state="attached")
    if not button.is_visible() and p.locator("header button[aria-label='More']").is_visible():
        p.click("header button[aria-label='More']")  # a narrow tab's header folds its buttons away
    button.click()


# --- WEB-294: every press of the trash can shows the dialog ------------------------------------------

@pytest.mark.parametrize("where", ["window", "ended", "tab"])
def test_WEB_294_PLG_66_GH_16_the_trash_can_shows_delete_this_session_with_cancel_close_session_and_each_option(board, where):
    """WEB-294, PLG-66, GH-16: on the session's window (running), in the ended sessions list (ended) and
    in its tab's header, the dialog **Delete this session?** with Cancel, Close Session and one option
    per offer naming an `option` label, and nothing else: the ask-only offer is no option of it."""
    offer(board, pr(3, option=OPTION, ask="Close #3 too?"), pr(5, ask="Close #5 too?"))
    s = board.resume()
    if where == "ended":
        stop(board, s)
    p = page(board, f"{board.base}/chat#{s['id']}" if where == "tab" else None)
    press_delete(p, where)
    d = dialog(p)
    assert sorted(options(d)) == sorted(["Cancel", "Close Session", OPTION]), options(d)


def test_WEB_294_an_ended_session_is_not_deleted_before_its_dialog_is_answered(board):
    """WEB-294: an ended session too waits on its dialog: nothing deleted on the press alone."""
    s = board.resume()
    stop(board, s)
    p = page(board)
    press_delete(p, "ended")
    dialog(p)
    p.wait_for_timeout(1000)
    assert s["id"] in listed_ids(board), "the ended session was deleted before its dialog was answered"


# --- WEB-295: Cancel ---------------------------------------------------------------------------------

def test_WEB_295_cancel_closes_the_dialog_and_leaves_the_session_its_tabs_and_its_items(board):
    offer(board, pr(3, option=OPTION), pr(5, ask="Close #5 too?"))
    s = board.resume()
    p = page(board)
    chat = page(board, f"{board.base}/chat#{s['id']}")
    press_delete(p, "window")
    choose(dialog(p), "Cancel")
    p.locator(DELETE_DIALOG).wait_for(state="detached", timeout=5000)
    assert not p.locator(DIALOG).count(), "a further question after Cancel"
    assert s["id"] in listed_ids(board), "Cancel deleted the session"
    assert not chat.is_closed(), "Cancel closed the session's tab"
    assert actions(board) == [], "Cancel tidied up an item"
    assert p.locator(".window").count() == 1, "the session is no longer listed as running"


# --- WEB-296, PLG-27, GH-17: an offer's option ----------------------------------------------------------

def test_WEB_296_PLG_27_GH_17_picking_an_offers_option_deletes_the_session_and_tidies_it_up_without_asking_again(board):
    offer(board, pr(3, option=OPTION, ask="Close #3 too?"))
    s = board.resume()
    p = page(board)
    press_delete(p, "window")
    choose(dialog(p), OPTION)
    p.wait_for_timeout(1000)
    assert not p.locator(DIALOG).count(), \
        f"asked again after its option was picked: {p.locator(DIALOG).all_inner_texts()}"
    assert gone(board, s), "the session was not deleted"
    assert actions(board, 1) == ["github close-pr 3"]


# --- WEB-297: ask-only offers get a Yes/No notice of their own -------------------------------------------

def notice(p, text):
    n = p.locator(f"{DIALOG}:has-text('{text}')").last
    try:
        n.wait_for(state="visible", timeout=10_000)
    except Exception:
        raise AssertionError(f"no notice {text!r}; the page's dialogs: {p.locator(DIALOG).all_inner_texts()}") from None
    return n


@pytest.mark.parametrize("pick, answers, done", [
    ("Close Session", {"5": "Yes", "6": "No"}, ["github close-pr 5"]),
    ("Close Session", {"5": "No", "6": "No"}, []),
    (OPTION, {"5": "No", "6": "Yes"}, ["github close-pr 3", "github close-pr 6"]),
], ids=["close-yes-no", "close-no-no", "option-no-yes"])
def test_WEB_297_PLG_27_each_ask_only_offer_is_a_yes_no_notice_and_only_yes_and_the_picked_option_are_tidied(board, pick, answers, done):
    offer(board, pr(3, option=OPTION), pr(5, ask="Close #5 too?"), pr(6, ask="Close #6 too?"))
    s = board.resume()
    p = page(board)
    press_delete(p, "window")
    choose(dialog(p), pick)
    for n in ("5", "6"):
        q = notice(p, f"Close #{n} too?")
        assert sorted(options(q)) == ["No", "Yes"], f"the notice of #{n}: {options(q)}"
        choose(q, answers[n])
        q.wait_for(state="detached", timeout=5000)
    assert gone(board, s), "the session was not deleted"
    assert sorted(actions(board, len(done))) == sorted(done)


# --- WEB-298: offers that cannot be fetched ----------------------------------------------------------------

def test_WEB_298_offers_that_cannot_be_fetched_leave_cancel_and_close_session_alone(board):
    offer(board, pr(3, option=OPTION))
    s = board.resume()
    p = page(board)
    p.route("**/cleanup-offers*", lambda r: r.fulfill(status=500, json={"error": "down"}))
    press_delete(p, "window")
    d = dialog(p)
    assert sorted(options(d)) == ["Cancel", "Close Session"], options(d)
    choose(d, "Close Session")
    assert gone(board, s)
    assert actions(board) == []


# --- WEB-234: the offers fetched, refreshed, before the dialog ----------------------------------------

def test_WEB_234_the_dialog_waits_for_the_offers_and_offers_a_pull_request_opened_a_moment_before(board):
    offer(board)
    board.resume()
    p = page(board)
    p.wait_for_selector(".window")
    held = []
    p.route("**/cleanup-offers*", lambda r: r.continue_() if held else held.append(r))  # the first one held
    offer(board, pr(5, option=OPTION))  # opened since the page last looked
    press_delete(p, "window")
    for _ in range(50):
        if held:
            break
        p.wait_for_timeout(100)
    assert held, "the offers to tidy up were not fetched on the press of Delete"
    p.wait_for_timeout(500)
    assert not p.locator(DELETE_DIALOG).count(), "the dialog was shown before its offers were fetched"
    held[0].continue_()
    assert OPTION in options(dialog(p))


# --- WEB-104: Close Session deletes the session and closes its tabs ----------------------------------------

def test_WEB_104_close_session_stops_and_deletes_a_running_session_and_closes_its_tab(board):
    s = board.resume()
    p = page(board)
    p.wait_for_selector(".window .open")
    with p.context.expect_page() as new:  # opened from the dashboard, as a user does: its page may close it
        p.click(".window .open")
    chat = new.value
    chat.wait_for_selector("#input")
    press_delete(chat, "tab")
    choose(dialog(chat), "Close Session")
    assert gone(board, s), "Close Session did not delete the session"
    for _ in range(100):
        if chat.is_closed():
            break
        p.wait_for_timeout(100)
    assert chat.is_closed(), "the session's tab stayed open"


# --- WEB-299: notices opaque and in front, from 320 px --------------------------------------------------------

# For a notice: its own opacity and its ancestors' all 1, a background with no transparency (its own,
# or its card's within it), and at points over its box (its text, its buttons, its corners) the
# element the browser hits is within it: nothing of the page in front of it or showing through.
COVERED = """n => {
  for (let e = n; e; e = e.parentElement) if (parseFloat(getComputedStyle(e).opacity) < 1) return 'opacity < 1 on ' + e.className;
  const alpha = c => { const m = c.match(/rgba?\\(([^)]*)\\)/); if (!m) return c === 'transparent' ? 0 : 1;
    const p = m[1].split(/[ ,/]+/).filter(Boolean); return p.length > 3 ? parseFloat(p[3]) : 1; };
  const solid = e => { const s = getComputedStyle(e);
    return alpha(s.backgroundColor) >= 1; };
  if (!solid(n)) return 'background not opaque: ' + getComputedStyle(n).backgroundColor;
  const r = n.getBoundingClientRect();
  const pts = [[r.left + 3, r.top + 3], [r.right - 3, r.top + 3], [r.left + 3, r.bottom - 3], [r.right - 3, r.bottom - 3],
               [(r.left + r.right) / 2, (r.top + r.bottom) / 2]];
  n.querySelectorAll('p, button').forEach(e => { const b = e.getBoundingClientRect();
    pts.push([(b.left + b.right) / 2, (b.top + b.bottom) / 2], [b.left + 2, b.top + 2], [b.right - 2, b.bottom - 2]); });
  for (const [x, y] of pts) {
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return 'off screen at ' + x + ',' + y;
    const hit = document.elementFromPoint(x, y);
    if (!hit || !(n.contains(hit))) return 'covered at ' + Math.round(x) + ',' + Math.round(y) + ' by ' + (hit && (hit.outerHTML || '').slice(0, 120));
  }
  return '';
}"""


def card(d):
    """The notice's opaque box: the dialog itself, else its card (.notice) inside it."""
    inner = d.locator(".notice")
    return inner.first if inner.count() else d


def covered(p, e):
    """What COVERED says of the notice `e`, "" once its transitions are done; what is still wrong after 5 s."""
    for _ in range(50):
        if not (said := e.evaluate(COVERED)):
            return ""
        p.wait_for_timeout(100)
    return said


@pytest.mark.parametrize("width", [320, 360, 412])
def test_WEB_299_the_delete_dialog_is_opaque_and_in_front_of_a_chats_header_from_320_px(board, width):
    """WEB-299: on a phone-wide chat, the delete dialog over the chat's header (its title, status pill,
    buttons and the Delete button's spinner) is opaque and nothing of the page is over it."""
    s = board.resume()
    chat = page(board, f"{board.base}/chat#{s['id']}", width=width)
    chat.set_viewport_size({"width": width, "height": 740})
    chat.wait_for_selector("#input")
    press_delete(chat, "tab")
    d = dialog(chat)
    assert covered(chat, card(d)) == ""


@pytest.mark.parametrize("width", [320, 412])
def test_WEB_299_a_message_and_a_yes_no_notice_are_opaque_and_in_front_from_320_px(board, width):
    """WEB-299: the other notices too: an ask-only offer's Yes/No notice, and an error message."""
    offer(board, pr(5, ask="Close #5 too?"))
    s = board.resume()
    chat = page(board, f"{board.base}/chat#{s['id']}", width=width)
    chat.set_viewport_size({"width": width, "height": 740})
    chat.wait_for_selector("#input")
    chat.route(f"**/api/sessions/{s['id']}", lambda r: r.fulfill(status=500, json={"error": "held by the test"})
               if r.request.method == "DELETE" else r.continue_())
    press_delete(chat, "tab")
    choose(dialog(chat), "Close Session")
    q = notice(chat, "Close #5 too?")
    assert covered(chat, card(q)) == "", "the Yes/No notice"
    choose(q, "Yes")
    err = chat.locator("[role=alert]").last
    err.wait_for(state="visible", timeout=10_000)
    assert covered(chat, err) == "", "the error message"
