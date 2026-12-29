"""Acceptance: web/spec/REQUIREMENTS.md › Session chat, WEB-350 to WEB-352: many sessions' tabs at once, and what a session's tab does when the WebSocket its events come over
(/api/sessions/<id>/events, WEB-346) is lost, cannot be opened, or is closed because there is no such session. In a real browser, on the dashboard of tests/support/board.py (`board`).

Between the browser and the server there is a relay of the test's own (`Line`): a real connection, which a test cuts, closes with a code, or refuses. Tabs of the session's chat, of its side chats
(/panel#<id>/right) and of a plugin's page (/page#<id>/<plugin>/<page>: the stand-in plugin has none, and the tab lives on the session's events all the same). How the session is doing, which
only its events tell a tab, is in each one's icon."""
import json
import re
import select
import socket
import threading
import time
import urllib.request

import pytest
from support.browser import icon, opens_tab, state

AGAIN = 5  # seconds within which a lost WebSocket is tried anew (WEB-351), and within which a tab says that there is no such session (WEB-352)
CLOCK = 1.5  # seconds that a loaded machine, the browser on it, may be late in telling
WORKING, IDLE = "#f2b84b", "#6fd3a2"  # the lamp in a tab's icon
GONE = "#gone"  # what a tab shows where there is no such session


# --- the line between the browser and the server ------------------------------------------------------------

class Line:
    """A TCP relay to the server, at `base`. `opened`: when each WebSocket for a session's events was asked for, and its session; `live`: those that are open. `refusing`: None, "drop" (a new
    one's connection is closed at once) or "502" (its handshake is answered so)."""

    def __init__(self, base):
        host, port = base.removeprefix("http://").split(":")
        self.server, self.refusing, self.opened, self.live, self.lock = (host, int(port)), None, [], [], threading.Lock()
        self.listener = socket.create_server(("127.0.0.1", 0), backlog=128)
        self.base = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                browser, _ = self.listener.accept()
            except OSError:  # closed with the test
                return
            threading.Thread(target=self._relay, args=(browser,), daemon=True).start()

    def _relay(self, browser):
        server, one = None, None
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                if not (data := browser.recv(1 << 16)):
                    return
                head += data
            asks = re.match(rb"GET /api/sessions/([^/ ]+)/events[ ?]", head)
            if asks and re.search(rb"\r\nupgrade: *websocket\r\n", head, re.I):
                with self.lock:
                    self.opened.append((time.monotonic(), asks[1].decode()))
                    refusing = self.refusing
                if refusing == "502":
                    browser.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                if refusing:
                    return
                one = {"browser": browser, "lock": threading.Lock(), "ended": False, "last": time.monotonic()}
            server = socket.create_connection(self.server)
            server.sendall(head)
            if one:
                with self.lock:
                    self.live.append(one)
            self._pump(browser, server, one)
        except OSError:
            pass
        finally:
            with self.lock:
                if one in self.live:
                    self.live.remove(one)
            for s in filter(None, (browser, server)):
                s.close()

    def _pump(self, browser, server, one):
        while True:
            for s in select.select([browser, server], [], [], 30)[0]:
                data = s.recv(1 << 16)
                if not data:
                    return
                if s is browser:
                    server.sendall(data)
                elif one is None:
                    browser.sendall(data)
                else:
                    with one["lock"]:
                        if not one["ended"]:
                            browser.sendall(data)
                            one["last"] = time.monotonic()
                if one and one["ended"] and s is browser:  # its answer to the closing frame: closed now
                    return

    def end(self, code=None):
        """Ends each open WebSocket: cut, or closed with `code` as the server would. When."""
        with self.lock:
            ending = list(self.live)
        assert ending, "the check itself: no WebSocket for a session's events is open"
        for one in ending:
            while code and time.monotonic() - one["last"] < 0.3:  # between two messages
                time.sleep(0.05)
            with one["lock"]:
                one["ended"] = True
                if code:
                    one["browser"].sendall(b"\x88\x02" + code.to_bytes(2))
                else:
                    one["browser"].shutdown(socket.SHUT_RDWR)
        return time.monotonic()

    def close(self):
        self.listener.close()
        with self.lock:
            left = list(self.live)
        for one in left:
            try:
                one["browser"].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@pytest.fixture
def line(board):
    its = Line(board.base)
    yield its
    its.close()


# --- helpers ---------------------------------------------------------------------------------------------------

def asked(board, method, path, body=None):
    """The server's answer to a request of another page's."""
    req = urllib.request.Request(board.base + path, json.dumps(body or {}).encode(), {"Content-Type": "application/json", "Origin": board.base}, method=method)
    with urllib.request.urlopen(req, timeout=30) as said:
        return json.load(said)


def until(tab, test, within, why=""):
    """Waits, the browser going on meanwhile, until `test()` holds."""
    end = time.monotonic() + within
    while not (found := test()):
        assert time.monotonic() < end, why() if callable(why) else why
        tab.wait_for_timeout(50)
    return found


def status(board, sid):
    return next((s["status"] for s in state(board) if s["id"] == sid), None)


def started(board, n=1) -> list:
    """`n` new sessions on the project, their agents ready: their ids."""
    ids = [asked(board, "POST", "/api/sessions", {"project": "proj", "kind": "run"})["id"] for _ in range(n)]
    until(board, lambda: all(status(board, sid) == "idle" for sid in ids), 60, lambda: f"not ready: {[status(board, sid) for sid in ids]}")
    return ids


def tell(board, sid, text):
    """A message from another page, its turn over."""
    asked(board, "POST", f"/api/sessions/{sid}/messages", {"text": text})
    until(board, lambda: next(s for s in state(board) if s["id"] == sid)["said"].startswith(f"Done with “{text}”") and status(board, sid) == "idle", 20, f"the turn “{text}” is not over")


CHAT, SIDES, PAGE = "chat#{}", "panel#{}/right", "page#{}/a-plugin/none"


def opened(context, base, sid, kind=CHAT):
    """A tab of the session's, wide, loaded."""
    tab = context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{base}/{kind.format(sid)}", timeout=15_000)
    return tab


def lamp(tab, colour, within=15, why=""):
    """Waits until the tab's icon has the lamp of that colour."""
    until(tab, lambda: colour in icon(tab), within, lambda: f"{why}: {tab.url} does not show how its session is doing: {icon(tab)}")


def say(tab, text):
    tab.fill("#input", text)
    tab.keyboard.press("Enter")


def log(tab) -> str:
    """All that the chat's tab shows of the conversation."""
    return tab.inner_text("#log")


def yours(tab) -> list:
    return tab.locator("#log .you").all_inner_texts()


def same_as_a_new_tab(board, tab, sid):
    """The tab shows the conversation that a tab opened just now shows, nothing missing and nothing twice."""
    fresh = opened(board.context, board.base, sid)
    lamp(fresh, IDLE)
    try:
        until(tab, lambda: log(tab) == log(fresh), 5, lambda: f"WEB-351: the tab shows\n{log(tab)}\n\nwhere one opened now shows\n{log(fresh)}")
    finally:
        fresh.close()


def not_reloaded(tab):
    assert tab.evaluate("window.sameTab === true"), "WEB-351: the tab was reloaded"


# --- WEB-350: twenty tabs at once --------------------------------------------------------------------------------

def test_WEB_350_with_20_tabs_of_running_sessions_each_goes_on_and_so_does_the_dashboard(board):
    """WEB-350: 20 tabs of seven running sessions, chats, side chats' tabs and a plugin's pages, are open in one browser: each loads; what is said in a chat and that its agent works comes to every tab of
    its session; a message, an interrupt and a side chat's question given in the tabs are carried out; the dashboard starts a further session, whose chat opens, and stops one, whose tabs say so."""
    ids = started(board, 7)
    kinds = [(sid, kind) for sid in ids for kind in (CHAT, SIDES, PAGE)][:20]
    tabs = {}
    for sid, kind in kinds:
        try:
            tabs[sid, kind] = opened(board.context, board.base, sid, kind)
            lamp(tabs[sid, kind], IDLE, why="WEB-350")
        except Exception as e:
            raise AssertionError(f"WEB-350: with {len(tabs)} tabs open the next one does not come up: {e}") from None
    assert len(tabs) == 20

    for sid in ids:
        say(tabs[sid, CHAT], f"a long one for {sid}")
    for (sid, kind), tab in tabs.items():
        lamp(tab, WORKING, why="WEB-350")
        if kind == CHAT:
            tab.wait_for_selector(".tool:has-text('sleep 600')", timeout=15_000)
            assert yours(tab) == [f"a long one for {sid}"]
    for sid in ids:
        tabs[sid, CHAT].click("#halt")
    for (sid, kind), tab in tabs.items():
        lamp(tab, IDLE, why="WEB-350")
    for sid in ids[:6]:
        side = tabs[sid, SIDES]
        side.fill("#sidechat textarea", "what changed?")
        side.keyboard.press("Enter")
    for sid in ids[:6]:
        tabs[sid, SIDES].wait_for_selector("#side-thread .say:has-text('it changed')", timeout=15_000)

    board.fill(".starter textarea", "one more")
    more = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    more.wait_for_selector(".turn", timeout=15_000)
    assert yours(more) == ["one more"], "WEB-350: a further session's chat does not show its conversation"
    last = ids[5]
    run = next(s["run_id"] for s in state(board) if s["id"] == last)
    board.locator(f".running .window:has-text('a long one for {last}')").locator("button[aria-label='Stop session']").click()
    tabs[last, CHAT].wait_for_selector(".over:has-text('Session ended')", timeout=15_000)
    for kind in (SIDES, PAGE):
        until(board, lambda: IDLE not in icon(tabs[last, kind]) and WORKING not in icon(tabs[last, kind]), 15, f"WEB-350: a tab of run {run} does not show that it was stopped")


# --- WEB-351: a lost WebSocket ---------------------------------------------------------------------------------------

def test_WEB_351_however_the_websocket_ends_the_tab_opens_a_new_one_and_shows_each_event_once(board, line):
    """WEB-351: the chat's WebSocket is cut, then closed with the codes 1000, 1001, 1011, 1012 and 4000, one after the other: within 5 s of each loss the tab opens a new one, unreloaded, and shows the
    conversation as a tab opened just then does; what is said after it comes."""
    [sid] = started(board)
    tab = opened(board.context, line.base, sid)
    tab.evaluate("window.sameTab = true")
    tell(board, sid, "before")
    tab.wait_for_selector(".turn")
    assert len(line.opened) == 1, f"WEB-351: the check itself: {len(line.opened)} WebSockets for the session's events in the tab, not one"
    said = ["before"]
    for n, code in enumerate((None, 1000, 1001, 1011, 1012, 4000), 2):
        how = f"closed with {code}" if code else "cut"
        lost = line.end(code)
        until(tab, lambda: len(line.opened) >= n, AGAIN + CLOCK, f"WEB-351: {AGAIN} s after its WebSocket was {how} the tab has opened no new one")
        assert line.opened[-1][0] - lost <= AGAIN + CLOCK
        until(tab, lambda: len(line.live) == 1, 5, "the check itself: the new WebSocket is not open")
        tell(board, sid, f"after {code}")
        said.append(f"after {code}")
        until(tab, lambda: yours(tab) == said and tab.locator("#log .turn").count() == len(said), 10, lambda: f"WEB-351: {how}, then opened anew: the tab shows {yours(tab)}, not {said}")
        assert len(line.opened) == n, f"WEB-351: {how}: {len(line.opened) - n + 1} new WebSockets, not one"
    line.end()
    until(tab, lambda: len(line.live) == 1, AGAIN + CLOCK, "WEB-351: no new one after the last loss")
    same_as_a_new_tab(board, tab, sid)
    not_reloaded(tab)


@pytest.mark.parametrize("refusal", ["drop", "502"])
def test_WEB_351_while_none_can_be_opened_the_tab_tries_every_5_s_and_then_shows_what_it_missed(board, line, refusal):
    """WEB-351: for 17 s after the loss each new WebSocket fails (its connection is closed, or its handshake answered 502): the tab tries again within 5 s of each failure. A turn that another page began
    meanwhile, and a message written in the tab itself, are there once each when one can be opened again, without a reload."""
    [sid] = started(board)
    tab = opened(board.context, line.base, sid)
    tab.evaluate("window.sameTab = true")
    tell(board, sid, "before")
    tab.wait_for_selector(".turn")
    line.refusing = refusal
    first = len(line.opened)
    lost = line.end()
    tell(board, sid, "from elsewhere")
    say(tab, "from here")
    until(board, lambda: status(board, sid) == "idle" and next(s for s in state(board) if s["id"] == sid)["said"].startswith("Done with “from here”"), 15, "the message written in the tab is not carried out")
    tab.wait_for_timeout(max(0, lost + 17 - time.monotonic()) * 1000)
    line.refusing, freed = None, time.monotonic()
    tries = [lost, *(at for at, _ in line.opened[first:]), freed]
    gaps = [round(b - a, 1) for a, b in zip(tries, tries[1:])]
    assert len(tries) > 3 and max(gaps) <= AGAIN + CLOCK, f"WEB-351: the seconds between the tries: {gaps}"
    until(tab, lambda: len(line.live) == 1, AGAIN + CLOCK, "WEB-351: no WebSocket is opened now that one can be")
    until(tab, lambda: yours(tab) == ["before", "from elsewhere", "from here"], 10, lambda: f"WEB-351: the tab shows {yours(tab)}")
    same_as_a_new_tab(board, tab, sid)
    not_reloaded(tab)


def test_WEB_351_a_session_lost_in_the_middle_of_a_turn_goes_on_in_its_tabs(board, line):
    """WEB-351, WEB-97, WEB-283: the chat's, the side chats' and a plugin's page's tabs lose their WebSockets while the agent works: each opens a new one within 5 s and shows from then on how the session is
    doing: the turn, drawn once, that the user interrupts in the chat, and a side chat's answer."""
    [sid] = started(board)
    tabs = {kind: opened(board.context, line.base, sid, kind) for kind in (CHAT, SIDES, PAGE)}
    for tab in tabs.values():
        lamp(tab, IDLE)
        tab.evaluate("window.sameTab = true")
    say(tabs[CHAT], "a long one")
    tabs[CHAT].wait_for_selector(".tool:has-text('sleep 600')")
    for tab in tabs.values():
        lamp(tab, WORKING)
    assert len(line.opened) == 3, f"the check itself: {len(line.opened)} WebSockets for three tabs"
    line.end()
    until(board, lambda: len(line.opened) == 6 and len(line.live) == 3, AGAIN + CLOCK, lambda: f"WEB-351: {len(line.opened) - 3} of the three tabs have opened a new WebSocket")
    chat = tabs[CHAT]
    chat.click("#halt")
    for tab in tabs.values():
        lamp(tab, IDLE, why="WEB-351")
    chat.wait_for_selector(".turn")
    shown = (yours(chat), chat.locator(".tool:has-text('sleep 600')").count(), chat.locator("#log .think").count(), chat.locator("#log .turn").count())
    assert shown == (["a long one"], 1, 1, 1), f"WEB-351: not each thing once: {shown}\n{log(chat)}"
    tabs[SIDES].fill("#sidechat textarea", "what changed?")
    tabs[SIDES].keyboard.press("Enter")
    tabs[SIDES].wait_for_selector("#side-thread .say:has-text('it changed')")
    assert tabs[SIDES].locator("#side-thread .you").all_inner_texts() == ["what changed?"]
    for tab in tabs.values():
        not_reloaded(tab)


def test_WEB_351_a_tab_in_the_background_opens_a_new_one_too(board, line):
    """WEB-351: a tab that the browser tells it is hidden opens a new WebSocket within 2 min of the loss and shows what it missed. (A browser without a window slows no hidden tab's timers down: that it takes
    no longer where one does is not shown here.)"""
    [sid] = started(board)
    context = board.context
    tab = context.new_page()
    tab.add_init_script("Object.defineProperty(document, 'hidden', {get: () => true}); Object.defineProperty(document, 'visibilityState', {get: () => 'hidden'}); document.hasFocus = () => false")
    tab.goto(f"{line.base}/{CHAT.format(sid)}")
    lamp(tab, IDLE)
    line.end()
    until(tab, lambda: len(line.opened) == 2 and line.live, 120, "WEB-351: 2 min after the loss the hidden tab has opened no new WebSocket")
    tell(board, sid, "after")
    until(tab, lambda: yours(tab) == ["after"], 10, lambda: f"WEB-351: the tab shows {yours(tab)}")


def test_WEB_351_WEB_139_a_tab_that_says_its_session_has_ended_opens_no_new_one(board, line):
    """WEB-351, WEB-139: once the tab says Session ended it opens no further WebSocket, also when the one it had is ended by the server, and goes on saying so; nor does a tab opened after the end once it says so."""
    [sid] = started(board)
    tab = opened(board.context, line.base, sid)
    lamp(tab, IDLE)
    say(tab, "exit now")
    tab.wait_for_selector(".over:has-text('Session ended')")
    assert len(line.opened) == 1, f"the check itself: {len(line.opened)} WebSockets in the tab"
    later = opened(board.context, line.base, sid)
    later.wait_for_selector(".over:has-text('Session ended')")
    if line.live:
        line.end()
    tab.wait_for_timeout((AGAIN + CLOCK) * 1000)
    assert len(line.opened) == 2, f"WEB-351: {len(line.opened) - 2} further WebSockets were opened for a session whose tabs say that it has ended"
    for one in (tab, later):
        assert one.locator(".over:has-text('Session ended')").count() == 1 and not one.is_visible(GONE), log(one)


# --- WEB-352: no such session --------------------------------------------------------------------------------------------

def says_gone(board, tab, within, why):
    """Waits until the tab says that there is no such session, or has closed."""
    def said():
        try:
            return tab.is_closed() or tab.is_visible(GONE)
        except Exception:  # it closed as it was asked
            return tab.is_closed()
    until(board, said, within, lambda: f"{why}: {tab.url} neither says that there is no such session nor closes")


@pytest.mark.parametrize("kind", [CHAT, "panel#{}/left", SIDES, PAGE], ids=["chat", "changed-files", "side-chats", "page"])
def test_WEB_352_a_tab_of_no_such_session_says_so_and_opens_no_further_websocket(board, line, kind):
    """WEB-352, WEB-349, WEB-285: a tab opened for a session that the server does not have says within 5 s that there is no such session, or closes, and asks for its events once."""
    tab = opened(board.context, line.base, "nosuchsession", kind)
    until(board, lambda: line.opened, 10, "WEB-352: the tab opens no WebSocket for the session's events")
    says_gone(board, tab, AGAIN + CLOCK, "WEB-352")
    board.wait_for_timeout((AGAIN + CLOCK) * 1000)
    assert len(line.opened) == 1, f"WEB-352: {len(line.opened) - 1} further WebSockets were opened for a session that is not there"


def test_WEB_352_the_code_4404_alone_tells_the_tabs_of_a_session_that_it_is_gone(board, line):
    """WEB-352: the WebSockets of a session's chat, side chats' tab and plugin's page, its conversation drawn, are closed with 4404, while the tabs' other questions about the sessions fail: each says within
    5 s that there is no such session, or closes, and opens no further one."""
    [sid] = started(board)
    tell(board, sid, "before")
    tabs = [opened(board.context, line.base, sid, kind) for kind in (CHAT, SIDES, PAGE)]
    for tab in tabs:
        lamp(tab, IDLE)
        tab.route("**/api/state", lambda route: route.abort())
    until(board, lambda: len(line.live) == 3, 5, lambda: f"the check itself: {len(line.live)} WebSockets for three tabs")
    line.end(4404)
    end = time.monotonic() + AGAIN + CLOCK
    for tab in tabs:
        says_gone(board, tab, max(0.1, end - time.monotonic()), "WEB-352")
    board.wait_for_timeout((AGAIN + CLOCK) * 1000)
    assert len(line.opened) == 3, f"WEB-352: {len(line.opened) - 3} further WebSockets were opened after the code 4404"


def test_WEB_352_the_tab_of_a_session_deleted_elsewhere_says_so_or_closes(board, line):
    """WEB-352, WEB-349: the session is deleted by another program than a page of the web UI while its chat is open: the tab says that there is no such session, or closes, and asks for its events no more."""
    [sid] = started(board)
    tab = opened(board.context, line.base, sid)
    lamp(tab, IDLE)
    assert len(line.opened) == 1, f"the check itself: {len(line.opened)} WebSockets in the tab"
    asked(board, "DELETE", f"/api/sessions/{sid}")
    says_gone(board, tab, 2 * AGAIN + CLOCK, "WEB-352")  # its WebSocket may end first and only a new one tell
    tries = len(line.opened)
    board.wait_for_timeout((AGAIN + CLOCK) * 1000)
    assert len(line.opened) == tries, "WEB-352: the tab still asks for the events of a session that it says is gone"


def test_WEB_352_WEB_103_a_tab_that_resumes_its_session_goes_on_to_it_and_never_says_it_is_gone(board, line):
    """WEB-352, WEB-103: the ended session is resumed in its tab, the server's answer to that late, so that the tab hears meanwhile that the server has the old session no more: it does not say that there is no
    such session, nor close, and then shows the resumed one, its events over a WebSocket of its own."""
    s = board.resume()
    tab = opened(board.context, line.base, s["id"])
    lamp(tab, IDLE)
    tab.add_init_script("""new MutationObserver(() => { const gone = document.querySelector('#gone');
        if (gone && !gone.hidden) sessionStorage.saidGone = 'yes'; }).observe(document, {subtree: true, childList: true, attributes: true});
        const asks = window.fetch;  // the answer to a new session comes 5 s late: the tab asks how its own is every 3 s
        window.fetch = async (where, how) => {
            const answer = await asks(where, how);
            if (how?.method === 'POST' && new URL(where, location.href).pathname === '/api/sessions') await new Promise(go => setTimeout(go, 5000));
            return answer;
        };""")
    tab.reload()
    lamp(tab, IDLE)
    asked(board, "POST", f"/api/sessions/{s['id']}/stop")
    tab.wait_for_selector(".over button:has-text('Resume')")
    tab.click(".over button:has-text('Resume')")
    until(board, lambda: not tab.is_closed() and s["id"] not in tab.url, 30, lambda: "WEB-352: the tab closed" if tab.is_closed() else f"WEB-103: the tab did not go on: {tab.url}")
    lamp(tab, IDLE, 30)
    now = tab.url.partition("#")[2]
    assert [one["id"] for one in state(board) if one["exit"] is None] == [now], state(board)
    assert now in [sid for _, sid in line.opened], "the resumed session's events did not come over a WebSocket"
    say(tab, "go on please")
    tab.wait_for_selector(".say:has-text('Done with “go on please”.')")
    assert tab.evaluate("sessionStorage.saidGone") is None, "WEB-352: the tab said that there is no such session while it went on to the one it resumed"
