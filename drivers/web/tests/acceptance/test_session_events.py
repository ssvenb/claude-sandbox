"""Acceptance: drivers/web/spec/REQUIREMENTS.md › Session chat, WEB-346 to WEB-349: a session's events come to a page over a WebSocket at /api/sessions/<id>/events.

The server is this process's (tests/support's `chat`), its chats on the stand-in run.sh. A page is a WebSocket client that sees each frame as it comes (`Page`), the pings among them, which a
browser keeps to itself. What a session's events are is asked of the sandbox service, which has them, by a second reader beside the page."""
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
from acceptance import entered
from acceptance.services import SANDBOX, ask, until
from support.web import configured
from websockets.client import ClientProtocol
from websockets.frames import Opcode
from websockets.uri import parse_uri

import main
from domain import sessions, state

EVERY = 15  # seconds: WEB-347's, and WEB-348's
CLOCK = 1  # second that a loaded machine may be late in telling


@pytest.fixture
def base(chat, tmp_path, monkeypatch, executing):
    configured(tmp_path, monkeypatch)
    entered.lay(chat.daemon.home, tmp_path)
    monkeypatch.setenv("HOME", str(chat.daemon.home))
    executing()
    server = main.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    state.sessions.clear()


def asked(base, path, body=None, method="POST"):
    """(the answer's status, its body)."""
    req = urllib.request.Request(base + path, json.dumps(body or {}).encode(), method=method, headers={"Origin": base, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as said:
            return said.status, json.load(said)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


class Page:
    """A page's WebSocket for a session's events: `status`, what the handshake was answered with; `messages`, each message as JSON; `heard`, when each frame came, a ping's too; `code`, what the
    server closed it with. It answers pings, as a browser does."""

    def __init__(self, base, sid, origin=None):
        at = base.removeprefix("http://")
        host, port = at.split(":")
        self.protocol = ClientProtocol(parse_uri(f"ws://{at}/api/sessions/{sid}/events"), origin=origin or base, max_size=None)
        self.socket = socket.create_connection((host, int(port)), 10)
        self.messages, self.heard, self.status, self.code, self.whole = [], [], None, None, b""
        self.protocol.send_request(self.protocol.connect())
        self._send()
        self.read(lambda: self.status is not None, 10)

    def _send(self):
        for data in self.protocol.data_to_send():
            if data:
                self.socket.sendall(data)

    def read(self, enough, within):
        """Reads until `enough()`, the server's close or `within` seconds have gone: whether it was enough."""
        end = time.monotonic() + within
        while not enough() and self.code is None and (left := end - time.monotonic()) > 0:
            self.socket.settimeout(left)
            try:
                data = self.socket.recv(1 << 16)
            except TimeoutError:
                break
            except ConnectionError:
                data = b""
            if data:
                self.protocol.receive_data(data)
            else:
                self.protocol.receive_eof()
            for event in self.protocol.events_received():
                self._take(event)
            self._send()
            if not data:
                self.code = self.code or 1006
        return enough()

    def _take(self, event):
        if hasattr(event, "status_code"):
            self.status = event.status_code
            return
        self.heard.append(time.monotonic())
        if event.opcode is Opcode.CLOSE:
            self.code = int.from_bytes(event.data[:2]) or 1005  # 1005: closed without a code
        elif event.opcode in (Opcode.TEXT, Opcode.BINARY, Opcode.CONT):
            self.whole += event.data
            if event.fin:
                self.messages.append(json.loads(self.whole))
                self.whole = b""

    def until(self, test, within=20):
        """The first message `test` holds for, once it has come."""
        def found():
            return next((m for m in self.messages if test(m)), None)
        assert self.read(lambda: found() is not None, within), f"it never came: the handshake was answered {self.status}, closed with {self.code}, last came {self.messages[-3:]}"
        return found()

    def close(self):
        """As a tab that is closed does: the closing handshake, begun by the page."""
        self.protocol.send_close(1001)
        self._send()
        self.read(lambda: False, 5)
        self.socket.close()

    def drop(self):
        """As a browser that is gone does: no closing handshake."""
        self.socket.close()


@pytest.fixture
def page(base):
    """`page(sid)`: a page's WebSocket (Page); each is let go with the test."""
    opened = []

    def open_(sid, **more):
        opened.append(Page(base, sid, **more))
        return opened[-1]
    yield open_
    for one in opened:
        one.socket.close()


def events_of(page, sid) -> Page:
    """A page's WebSocket for a session that is there, open."""
    one = page(sid)
    assert one.status == 101, f"WEB-346: the WebSocket's handshake is answered {one.status}, not accepted"
    return one


def ready(chat, base) -> str:
    """A chat whose agent is ready and idle: its id."""
    status, s = asked(base, "/api/sessions", {"project": "proj", "kind": "run"})
    assert status < 300, f"no chat is started: {status} {s}"
    assert until(lambda: of(chat, s["id"])["status"] == "idle", 20, 0.02), f"its agent never was ready: {of(chat, s['id'])}"
    return s["id"]


def of(chat, sid) -> dict:
    """The session, as the sandbox service has it now."""
    said = ask(chat.daemon.home, "get", {"id": sid}, name=SANDBOX[1])
    return said.get("ok") or {"status": None}


def tell(base, sid, text):
    status, said = asked(base, f"/api/sessions/{sid}/messages", {"text": text})
    assert status == 200, f"the message is refused: {status} {said}"


def followed(chat, sid) -> int:
    """How many read the session's events at the sandbox service."""
    with chat.daemon.all.lock:
        return len(chat.daemon.all.get(sid).listeners)


class Beside:
    """The session's events as the sandbox service gives them to whoever asks: `first`, the conversation when it began to read, and `events`, those that came after."""

    def __init__(self, sid):
        self.stream = sessions.daemon.ask("attach", sid)
        messages = iter(self.stream)
        self.first, self.events = next(messages)["ok"], []

        threading.Thread(target=self._each, args=(messages,), daemon=True).start()

    def _each(self, messages):
        try:
            for m in messages:
                if "event" in m:
                    self.events.append(m["event"])
        except (OSError, ValueError):  # closed as the test ends
            pass


@pytest.fixture
def beside():
    """`beside(sid)`: a second reader of the session's events (Beside)."""
    read = []

    def start(sid):
        read.append(Beside(sid))
        return read[-1]
    yield start
    for one in read:
        one.stream.close()


def told(events) -> list:
    """What makes each event the one it is. (A tool call's result is noted on the call's own event later on: not that.)"""
    return [tuple(e.get(k) for k in ("type", "id", "side", "kind", "name", "state", "text", "code")) for e in events]


def idle_after_turn(page):
    """Whether a turn has ended on it, and the idle state after it has come."""
    kinds = [(m["type"], m.get("state")) for m in page.messages if "side" not in m]
    return ("turn", None) in kinds and ("status", "idle") in kinds[kinds.index(("turn", None)):]


# --- WEB-346: a snapshot, then each event once and in order ---------------------------------------------

def test_WEB_346_the_first_message_is_the_conversation_so_far_and_each_later_event_one_message_in_order(chat, base, page, beside):
    """WEB-346: a WebSocket opened after a turn has as its first message a snapshot of the conversation, that turn in it; then come the events of the next turn and of a side chat, a message each, those that
    the sandbox service tells a second reader, in its order, none missing and none twice."""
    sid = ready(chat, base)
    tell(base, sid, "the first")
    assert until(lambda: any(e["type"] == "turn" for e in chat.real(state.sessions[sid]).events) and of(chat, sid)["status"] == "idle", 20)
    reader = beside(sid)
    its = events_of(page, sid)
    first = its.until(lambda m: True)
    assert first["type"] == "snapshot" and first["session"]["id"] == sid, f"WEB-346: the first message is no snapshot of the session: {str(first)[:300]}"
    of_conversation = ("events", "info", "todos", "tasks", "sides", "ready", "status")
    assert {k: first.get(k) for k in of_conversation} == {k: reader.first.get(k) for k in of_conversation}, "WEB-346: the snapshot is not the conversation so far"
    assert "the first" in [e.get("text") for e in first["events"] if e["type"] == "user"], "WEB-346: the turn before is not in the snapshot"

    tell(base, sid, "the second")
    assert its.read(lambda: idle_after_turn(its), 20), f"WEB-346: the turn never came whole: {told(its.messages)[-5:]}"
    status, side = asked(base, f"/api/sessions/{sid}/sides", {"text": "and beside it?"})
    assert status == 201, side
    its.until(lambda m: m["type"] == "turn" and m.get("side") == side["id"])
    its.until(lambda m: m["type"] == "status" and m.get("side") == side["id"] and m["state"] == "idle")
    assert until(lambda: len(reader.events) >= len(its.messages) - 1, 10)
    assert told(its.messages[1:]) == told(reader.events), "WEB-346: not each event of the session once and in order"


def test_WEB_346_a_page_opened_while_the_agent_speaks_misses_nothing_and_gets_nothing_twice(chat, base, page, monkeypatch):
    """WEB-346: of WebSockets opened in the middle of an answer that streams in, each gets, after its snapshot, just the events that came since: what the snapshot has of the answer and what streams in after it
    are together the whole answer, once."""
    monkeypatch.setenv("STUB_PACE", "0.03")
    sid = ready(chat, base)
    from_the_start = events_of(page, sid)
    from_the_start.until(lambda m: m["type"] == "snapshot")
    tell(base, sid, "slowly")

    def of_the_answer(messages):
        return [m for m in messages if m["type"] == "delta" and m.get("id") == "a1"]
    late = []
    for words in (3, 10, 20):
        assert from_the_start.read(lambda: len(of_the_answer(from_the_start.messages)) >= words, 20), "the check itself: the answer does not stream in"
        late.append(events_of(page, sid))
    each = [from_the_start, *late]
    for one in each:
        assert one.read(lambda: idle_after_turn(one), 30), f"WEB-346: the turn's end never came: {told(one.messages)[-5:]}"
    whole = next(m["text"] for m in from_the_start.messages if m["type"] == "text" and m["id"] == "a1")
    everything = told(from_the_start.messages[1:])
    for one in late:
        first, after = one.messages[0], one.messages[1:]
        assert first["type"] == "snapshot", f"WEB-346: the first message is a {first['type']}"
        before = "".join(e["text"] for e in first["events"] if e["type"] == "text" and e.get("id") == "a1")
        assert before and of_the_answer(after), "the check itself: not opened in the middle of the answer"
        assert (before + "".join(m["text"] for m in of_the_answer(after))).strip() == whole, "WEB-346: a piece of the answer is missing or came twice"
        assert told(after) == everything[-len(after):], "WEB-346: not each later event once and in order"


def test_WEB_346_a_long_conversations_last_20000_events_are_in_the_snapshot(chat, base, page):
    """WEB-346, WEB-138: of a conversation of 20,050 notices the snapshot, one message whatever its size, has the last 20,000 events, in order."""
    program = chat.tmp / "run.sh"
    idle = 'emit(type="status", state="idle")\n\nstop = '
    assert idle in program.read_text(), "the check itself: the stand-in's agent says no more that it is idle there"
    program.write_text(program.read_text().replace(idle, 'for i in range(20_050):\n    emit(type="notice", level="info", text=f"n{i}")\n' + idle))
    sid = ready(chat, base)
    live = chat.real(state.sessions[sid])
    assert until(lambda: live.events[-1].get("text") == "n20049", 60), f"the check itself: not said yet: {live.events[-1]}"
    first = events_of(page, sid).until(lambda m: True)
    assert first["type"] == "snapshot"
    assert [e.get("text") for e in first["events"]] == [f"n{i}" for i in range(50, 20_050)], f"WEB-346: {len(first['events'])} events"


def test_WEB_346_the_end_of_a_session_is_its_last_event_and_an_ended_session_has_its_snapshot(chat, base, page):
    """WEB-346: a session that ends says so as its last event; one that has ended, which the server still has, gives a page its conversation, with its exit status, and is not told of as no session (WEB-349)."""
    sid = ready(chat, base)
    its = events_of(page, sid)
    its.until(lambda m: m["type"] == "snapshot")
    tell(base, sid, "exit now")
    assert its.until(lambda m: m["type"] == "exit")["code"] == 3
    its.read(lambda: False, 2)
    assert its.messages[-1]["type"] == "exit" and [m["type"] for m in its.messages].count("exit") == 1, f"WEB-346: {told(its.messages)[-3:]}"
    assert its.code != 4404, "WEB-349: a session that the server has is told of as none"
    later = events_of(page, sid)
    first = later.until(lambda m: True)
    assert first["type"] == "snapshot" and first["events"][-1]["type"] == "exit", f"WEB-346: {str(first)[:300]}"
    later.read(lambda: False, 2)
    assert len(later.messages) == 1 and later.code != 4404, f"WEB-346, WEB-349: {later.code}: {told(later.messages[1:])}"


# --- WEB-347: never idle ----------------------------------------------------------------------------------

def test_WEB_347_a_message_or_a_ping_comes_at_least_every_15_s_while_nothing_happens(chat, base, page):
    """WEB-347: on the WebSocket of a session in which nothing happens, a message or a ping comes at least every 15 s, two times in a row; it stays open."""
    sid = ready(chat, base)
    its = events_of(page, sid)
    its.until(lambda m: m["type"] == "snapshot")
    since = time.monotonic()
    its.read(lambda: False, 2 * EVERY + 2 * CLOCK)
    until_ = time.monotonic()
    assert its.code is None, f"WEB-347: closed with {its.code}"
    came = [since, *(t for t in its.heard if t > since), until_]
    gaps = [round(b - a, 1) for a, b in zip(came, came[1:])]
    assert max(gaps) <= EVERY + CLOCK, f"WEB-347: nothing came for {max(gaps)} s (the gaps: {gaps})"


# --- WEB-348: a closed one is let go -----------------------------------------------------------------------

@pytest.mark.parametrize("how", ["close", "drop"])
def test_WEB_348_a_closed_websockets_events_are_followed_no_longer_and_the_session_runs_on(chat, base, page, how):
    """WEB-348, WEB-101: within 15 s of a WebSocket's end, with a closing handshake or without one, the server no longer reads the session's events for it, with nothing happening in the session; another page's
    WebSocket goes on, and so does the session, which takes a message."""
    sid = ready(chat, base)
    before = followed(chat, sid)
    stays, goes = events_of(page, sid), events_of(page, sid)
    for one in (stays, goes):
        one.until(lambda m: m["type"] == "snapshot")
    assert followed(chat, sid) == before + 2, "the check itself: the server does not read the session's events once for each page"
    getattr(goes, how)()
    assert until(lambda: followed(chat, sid) == before + 1, EVERY + CLOCK), f"WEB-348: {EVERY} s later {followed(chat, sid) - before} still read the session's events, for one page"
    assert of(chat, sid)["status"] == "idle", f"WEB-101: the session did not stay as it was: {of(chat, sid)}"
    tell(base, sid, "still there")
    assert stays.read(lambda: idle_after_turn(stays), 20), f"WEB-348: the other page's events stopped: {stays.code}"


# --- WEB-349: no such session --------------------------------------------------------------------------------

def said_to_be_none(one):
    one.read(lambda: False, 10)  # until it is closed
    assert one.status == 101, f"WEB-349: the handshake is answered {one.status}, not accepted: a page is not told why"
    assert (one.messages, one.code) == ([], 4404), f"WEB-349: closed with {one.code} after {len(one.messages)} messages"


def test_WEB_349_of_a_session_the_server_does_not_have_the_handshake_is_accepted_and_closed_with_4404(chat, base, page):
    """WEB-349: of an id that no session ever had, and of a session that was deleted: the handshake is accepted, no message comes, and the WebSocket is closed with the code 4404."""
    said_to_be_none(page("nosuchsession"))
    sid = ready(chat, base)
    events_of(page, sid).until(lambda m: m["type"] == "snapshot")
    status, said = asked(base, f"/api/sessions/{sid}", method="DELETE")
    assert status == 200, said
    said_to_be_none(page(sid))


def test_WEB_346_WEB_349_SEC_75_another_sites_page_gets_no_websocket_whether_the_session_is_there_or_not(chat, base, page):
    """SEC-75, WEB-346, WEB-349: with another site's Origin the handshake is refused with 403, the same for a session that is there and for none; with the page's own it is accepted."""
    sid = ready(chat, base)
    for one in (sid, "nosuchsession"):
        refused = page(one, origin="http://evil.example")
        assert (refused.status, refused.messages) == (403, []), f"SEC-75: another site's page is answered {refused.status} of {one}"
    events_of(page, sid).until(lambda m: m["type"] == "snapshot")
