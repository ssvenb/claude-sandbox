"""Acceptance tests of a session's holder and the sandbox service (REQUIREMENTS.md › Services › The sandbox service, SBX-27 to
SBX-29; SVC-32, SVC-38, SVC-82, WEB-37): a session started by the driver's `start` on the service's daemon in HOME, its
process one of the test's own that writes what it hears to a file; the holder is the process above it.

What goes over the holder's connection (SBX-27) is ARCHITECTURE.md's (A session's holder): `hold_session {session, end}`, answered
`{"from": <byte>}`; then the holder's lines `{"o": <base64>}` and `{"exit": <status>}`, and the service's events `{"have": <byte>}`, up to which
it has the output in the session's log. It is tried from both ends: the test in the holder's place (Played), and in the service's (Keeping).

The limits (10 s, 30 s) are measured from before the event to after what was seen, which can only be longer than the service's
own; an upper bound leaves a slow machine 20 s."""
import base64
import os
import signal
import sys
import threading
import time
from pathlib import Path

import pytest

from acceptance.services import SANDBOX, STATE, StandIn, address_of, alive, ask, greeted, kill_each, started_in, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

SLOW = 20
# Prints a numbered line every 0.1 s, and each line it reads as `heard …`; says in its file what it was sent.
PROCESS = r'''
import os, signal, sys, threading, time
where, stubborn = sys.argv[1], sys.argv[2:] == ["stubborn"]
def note(*words):
    with open(where, "a") as f:
        f.write(" ".join(map(str, words)) + "\n")
def told(signum, _):
    note(signal.Signals(signum).name, time.time())
    if not stubborn:
        os._exit(0)
signal.signal(signal.SIGHUP, told)
note("pid", os.getpid(), os.getppid())
note("token", os.environ.get("SANDBOX_SERVICE_TOKEN", "none"))
def hear():
    for line in sys.stdin:
        print("heard", line.strip(), flush=True)
threading.Thread(target=hear, daemon=True).start()
n = 0
while True:
    print("line", n, flush=True)
    with open(where + ".printed", "a") as f:  # a byte for each line that is printed
        f.write(".")
    n += 1
    time.sleep(0.1)
'''


class Session:
    """A session of the sandbox service `d`: `.id`, `.pid` its process's, `.holder` its holder's."""

    def __init__(self, d, tmp: Path, name="s", *args, ui="terminal"):
        self.d, self.file = d, tmp / f"{name}.txt"
        said = ask(d.home, "start", {"argv": [sys.executable, "-c", PROCESS, str(self.file), *args], **started_in(d.home, tmp), "ui": ui,
                                     "run_id": "0a1b2c", "key": f"p/{name}", "size": [24, 80]}, name=SANDBOX[1])
        assert "ok" in said, said
        self.id = said["ok"]["session"]["id"]
        assert until(lambda: len(self.notes("pid")) == 1, 20), "the session's process never started"
        self.pid, self.holder = (int(n) for n in self.notes("pid")[0][1:])

    def notes(self, what) -> list[list[str]]:
        found = [line.split() for line in self.file.read_text().splitlines()] if self.file.exists() else []
        return [n for n in found if n and n[0] == what]

    def summary(self) -> dict | None:
        said = ask(self.d.home, "get", {"id": self.id}, name=SANDBOX[1])
        return said.get("ok")

    def close(self) -> None:
        kill_each(self.holder, self.pid)


@pytest.fixture
def session(sandbox, tmp_path):
    made = []

    def start(*args, **more):
        made.append(Session(sandbox, tmp_path, *args, **more))
        return made[-1]
    yield start
    for s in made:
        s.close()


class Attached(threading.Thread):
    """A driver attached to a terminal session from its first byte: `.text`, what it printed (what it had
    printed by then, `printed`, among the first answer); `.type(text)`."""

    def __init__(self, s: Session):
        super().__init__(daemon=True)
        self.wire = greeted(address_of(s.d.home, SANDBOX[1]), token(s.d.home, "driver"))
        self.first = self.wire.call("attach", {"id": s.id, "since": 0})
        self.wire.sock.settimeout(None)
        self.data, self.end = base64.b64decode((self.first.get("ok") or {}).get("printed") or ""), False
        self.start()

    def run(self):
        try:
            while (said := self.wire.recv()) is not None:
                if "o" in (said.get("event") or {}):
                    self.data += base64.b64decode(said["event"]["o"])
                self.end = self.end or "end" in said
        except (OSError, ValueError, AssertionError):
            pass

    @property
    def text(self) -> str:
        return self.data.decode(errors="replace").replace("\r\n", "\n")

    def type(self, text: str) -> None:
        self.wire.send({"in": base64.b64encode(text.encode()).decode()})


def whole(text: str) -> bool:
    """Whether the numbered lines in `text` are every one from the first on, none doubled, none missing."""
    numbers = [int(line.split()[1]) for line in text.splitlines()[:-1] if line.startswith("line ")]
    return numbers == list(range(len(numbers)))


# --- SBX-27 ----------------------------------------------------------------------------------------------------------

def test_SBX_27_SVC_32_a_holder_connects_to_the_service_as_itself_and_its_process_has_no_token(sandbox, session):
    """SBX-27: the holder has a connection to the sandbox service's address, and listens nowhere: no socket and no process
    ID in the session's directory (SVC-82); SVC-32: the token of holder@<session> it connects with is not on
    its command line (where it has it from: SBX-32, SEC-116, tests/acceptance/test_stack_runs.py); the process it holds finds none in its own."""
    from support.harness import load
    addresses = load("src/services/tests/acceptance/test_addresses.py")
    s = session()
    mine = token(sandbox.home, f"holder@{s.id}")
    assert mine.rpartition(".")[2] not in Path(f"/proc/{s.holder}/cmdline").read_bytes().decode(), "SVC-32"
    assert until(lambda: s.notes("token"), 20) == [["token", "none"]], "SVC-32: the session's process has the holder's token"
    tcp, unix = addresses.listening(s.holder)
    assert not tcp and not unix, f"SBX-27: the holder listens on {tcp or unix}"
    port = "%04X" % address_of(sandbox.home, SANDBOX[1])[1]

    def peers() -> list:
        held = addresses.inodes(s.holder)
        return [w[2] for w in map(str.split, Path("/proc/net/tcp").read_text().splitlines()[1:]) if w[3] == "01" and w[9] in held]
    # The holder starts its process first, and connects then.
    assert until(lambda: [p for p in peers() if p.endswith(f":{port}")], 20), f"SBX-27: the holder has no connection to the service: {peers()}"
    folder = sandbox.home / STATE / "sessions" / s.id
    assert not [p for p in folder.rglob("*") if p.is_socket() or p.name == "pid"], sorted(folder.rglob("*"))


def test_SBX_27_SVC_38_nothing_a_session_prints_while_the_service_is_away_is_lost_and_it_takes_input_again(sandbox, session):
    """SBX-27, SVC-38: the service killed for 3 s while the session's process prints: the process goes on; the service back, the
    holder is connected again within seconds, all the process printed is there, in its order and none of it twice, and
    what is typed reaches it."""
    s = session()
    time.sleep(1)
    sandbox.kill()
    away = time.time()
    time.sleep(3)
    assert alive(s.pid) and alive(s.holder), "SVC-38: the session ended with the service"
    sandbox.start()
    a = Attached(s)
    assert "ok" in a.first, a.first
    last = int((time.time() - away) * 10)
    assert until(lambda: f"line {last}\n" in a.text, 30, 0.2), f"SBX-27: what was printed meanwhile did not come: {a.text[-200:]!r}"
    assert whole(a.text), "SBX-27: a line is lost or doubled"
    a.type("a word\n")
    assert until(lambda: "heard a word\n" in a.text, 20), "SBX-27: what is typed does not reach the process"
    assert s.summary()["exit"] is None
    a.wire.close()


def output(s) -> bytes:
    """The session's output as the service has it (STO-07; its place: ARCHITECTURE.md, What each service keeps)."""
    file = s.d.home / STATE / "sessions" / s.id / "out"
    return file.read_bytes() if file.exists() else b""


def test_SBX_27_the_holder_writes_nothing_of_the_sessions_itself_while_the_service_is_away(sandbox, session):
    """SBX-27, SVC-50: with the service killed, the session's process prints on, and nothing of the sandbox service's files changes: what it prints is the
    holder's to keep, and the service's alone to put into the session's output, where all of it is once the service is back. The process
    ends meanwhile: how is told too."""
    s = session()
    folder = sandbox.home / STATE / "sessions" / s.id
    assert until(lambda: output(s).count(b"line ") > 5, 20), "SBX-27: what the process prints does not come to the session's output"
    sandbox.kill()

    def files():
        return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.name != "log"}  # its own words, until part 4.3b2 has them in the journal (STK-11)
    before, printed = files(), output(s)
    time.sleep(2)
    os.kill(s.pid, signal.SIGTERM)
    assert until(lambda: not alive(s.pid), 10), "the process did not end"
    time.sleep(0.5)
    changed = {n for n, data in files().items() if data != before.get(n)}
    assert not changed, f"SBX-27: written while the service is away: {sorted(changed)}"
    assert alive(s.holder), "SBX-27: the holder went before the service had the output and the exit"
    sandbox.start()
    assert until(lambda: s.summary()["exit"] is not None, 20), f"SBX-27: how it ended is not told: {s.summary()}"
    assert not s.summary()["lost"], s.summary()
    after, lines = output(s), Path(f"{s.file}.printed").stat().st_size
    assert lines > printed.count(b"line "), "the check itself: the process printed nothing while the service was away"
    assert after.startswith(printed) and after.count(b"line ") >= lines, "SBX-27: what was printed meanwhile is lost"
    assert whole(after.decode().replace("\r\n", "\n") + "line 0"), f"SBX-27: a line is lost or doubled: {after[-300:]!r}"
    assert until(lambda: not alive(s.holder), 20), "SBX-27: the holder outlives its session"


class Played:
    """The test in the place of the holder of the session `id`: connected as it, `.start` the byte it is asked for; `.say(…)` a line;
    `.have(n, within)` until the service says it has the output up to byte n."""

    def __init__(self, d, session: str, end: int):
        self.wire = greeted(address_of(d.home, SANDBOX[1]), token(d.home, f"holder@{session}"))
        said = self.wire.call("hold_session", {"session": session, "end": end})
        assert "ok" in said, f"SBX-27: hold_session answered {said}"
        self.start, self.events, self.over = said["ok"]["from"], [], False
        self.gone = threading.Event()  # the connection has ended, and all that came on it is in `events`
        self.wire.sock.settimeout(None)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while (said := self.wire.recv()) is not None:
                self.events.append(said.get("event", said))
                self.over = self.over or "end" in said
        except (OSError, ValueError, AssertionError):
            pass
        self.gone.set()

    def say(self, **line) -> None:
        self.wire.send(line)

    def prints(self, data: bytes) -> None:
        self.say(o=base64.b64encode(data).decode())

    @property
    def had(self) -> list[int]:
        return [e["have"] for e in list(self.events) if "have" in e]

    def have(self, byte: int, within: float = 20) -> None:
        assert until(lambda: byte in self.had, within, 0.02), f"SBX-27: the service does not say that it has byte {byte}: {self.events[-5:]}"


@pytest.fixture
def played(sandbox, session):
    """A session whose holder and process are stopped and whose holder has no connection any more, the test in the holder's place: `(the session, connect(end))`. Neither is killed: that would end their container, and with it the session (SBX-34)."""
    s = session()
    assert until(lambda: b"line 0" in output(s), 20)
    for pid in (s.holder, s.pid):
        os.kill(pid, signal.SIGSTOP)
    sandbox.kill()  # the kernel answers for the holder on the connection it had; a new one it does not make
    sandbox.start()
    made = []

    def connect(end: int) -> Played:
        made.append(Played(sandbox, s.id, end))
        return made[-1]
    yield s, connect
    for p in made:
        p.wire.close()


def test_SBX_27_the_service_says_up_to_which_byte_it_has_the_output_once_it_is_in_the_sessions_log(sandbox, played):
    """SBX-27: a holder that connects is told from which byte on to send; for what it sends (bytes that are no text, 600 KiB in several lines) the service
    says up to which byte it has it, never more than it was sent, and only once those bytes are in the session's output, in their order; killed and
    started again it asks on from there, neither from before nor beyond; a holder sends the rest and the exit, and is told that both are taken."""
    s, connect = played
    first = connect(len(output(s)))
    kept = output(s)  # only now: what the holder before had sent as it was killed, the service may have taken in until this one connected
    assert first.start == len(kept), f"SBX-27: asked to send from byte {first.start} on, though the service has {len(kept)}"
    data = bytes(range(256)) * 2400  # 600 KiB
    for at in range(0, len(data), 100_000):
        first.prints(data[at:at + 100_000])
    sent = len(kept) + len(data)

    def told():
        for n in first.had:
            assert n <= sent and len(output(s)) >= n, f"SBX-27: the service says it has {n} bytes, and its log holds {len(output(s))}"
        return sent in first.had
    assert until(told, 30, 0.02), f"SBX-27: not told that all {sent} bytes are had: {first.had[-5:]}"
    assert first.had == sorted(first.had) and output(s) == kept + data, "SBX-27: the output is not what was sent, in its order"
    sandbox.kill()
    sandbox.start()
    again = connect(sent + 5)
    assert again.start == sent, f"SBX-27: after a restart it asks from byte {again.start} on; it had said {sent}"
    again.prints(b"later")
    again.have(sent + 5)
    assert output(s) == kept + data + b"later", "SBX-27: the output is not whole after a restart"
    again.say(exit=3)
    assert until(lambda: again.over, 20), f"SBX-27: the holder is not told that its exit is taken: {again.events[-5:]}"
    assert s.summary()["exit"] == 3 and not s.summary()["lost"], s.summary()


class Keeping(StandIn):
    """The test in the sandbox service's place, for a holder: `.kept` the bytes it takes, `.told` how many it says it has:
    `says(n)`, asked with each piece, None for nothing; the exit is taken (the stream ended) once `.taking`."""

    def __init__(self, home, ops, start: int):
        super().__init__(home, SANDBOX[1], ops, answer=self.answered)
        self.start, self.sessions, self.lines, self.exits, self.says = start, [], [], [], lambda n: None
        self.at, self.taking = start, False

    def answered(self, request):
        if request.get("op") == "hold_session":
            self.sessions.append((time.monotonic(), request["args"]))
            self.lines.append([])
            self.at = self.start
            return {"ok": {"from": self.start}}
        if "exit" in request:
            self.exits.append(request["exit"])
            return {"end": True} if self.taking else []
        if "o" in request:
            data = base64.b64decode(request["o"])
            self.lines[-1].append((self.at, data))
            self.at += len(data)
            had = self.says(self.at)
            return [] if had is None else {"event": {"have": had}}
        return {"error": {"kind": "failed", "message": "not here"}}

    def got(self) -> bytes:
        """What the holder sent on the connection it has now, from `start` on."""
        return b"".join(data for _, data in self.lines[-1]) if self.lines else b""


def test_SBX_27_a_holder_keeps_what_the_service_has_not_said_it_has_and_tries_again_every_second(sandbox, session):
    """SBX-27: in the service's place, one that takes output and never says it has it: the connection ended, the holder is back within about a second,
    each time, and sends every byte anew from the one it is asked for; told that so many are had, it is asked for the rest and sends those; the exit, not
    taken, is said again too, and the holder stays until it is. The session's output, which is the service's, is away meanwhile: the holder keeps the
    bytes itself."""
    s = session()
    assert until(lambda: b"line 3" in output(s), 20)
    with sandbox.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    sandbox.kill()
    start = len(output(s))
    (sandbox.home / STATE / "sessions" / s.id / "out").rename(sandbox.home / "out-of-the-way")
    with Keeping(sandbox.home, ops, start) as service:
        assert until(lambda: b"line " in service.got(), 20), f"SBX-27: the holder does not connect again: {service.sessions}"
        gaps = []
        for _ in range(4):
            before, seen = len(service.sessions), service.got()
            ended = time.monotonic()
            service.hang_up()
            assert until(lambda: len(service.sessions) > before, 20, 0.02), "SBX-27: the holder does not connect again"
            gaps.append(service.sessions[before][0] - ended)
            assert until(lambda: len(service.got()) >= len(seen), 20, 0.02), "SBX-27: not all of it is sent again"
            assert service.got().startswith(seen), "SBX-27: what the service has not said it has is not sent again"
        assert min(gaps) <= 1.2, f"SBX-27: connected again only after {[f'{g:.1f}' for g in gaps]} s"  # the quickest: a slow machine's stalls aside
        os.kill(s.pid, signal.SIGTERM)
        assert until(lambda: service.exits, 20), "SBX-27: the exit is not said"
        everything = service.got()
        had = start + len(everything) // 2
        service.says, service.start = lambda n: n, had
        before = len(service.sessions)
        service.hang_up()
        assert until(lambda: len(service.sessions) > before and len(service.exits) > 1, 20), "SBX-27: the exit, not taken, is not said again"
        assert service.got() == everything[had - start:], "SBX-27: asked from a byte on, the holder sends something else"
        assert alive(s.holder), "SBX-27: the holder went before its exit was taken"
        service.taking, service.start = True, start + len(everything)  # it has said that it has all of them
        service.hang_up()
        assert until(lambda: not alive(s.holder), 20), "SBX-27: its exit taken, the holder lives on"


def test_SBX_27_stopped_while_its_holder_is_away_the_session_is_hung_up_once_it_is_back(sandbox, session):
    """SBX-27: the driver stops a session: its holder hangs its process up (SIGHUP), and the session is ended; so too where the
    holder is stopped (SIGSTOP) as the driver asks, and goes on 3 s later."""
    for away in (False, True):
        s = session(f"stop-{away}")
        if away:
            os.kill(s.holder, signal.SIGSTOP)
        try:
            asked = threading.Thread(target=ask, args=(sandbox.home, "stop", {"id": s.id}, None, SANDBOX[1]), daemon=True)
            asked.start()
            if away:
                time.sleep(3)
                assert alive(s.pid) and not s.notes("SIGHUP")
        finally:
            if away:  # one that was not stopped may have ended with its session by now
                os.kill(s.holder, signal.SIGCONT)
        assert until(lambda: not alive(s.pid), 30), "SBX-27: the session's process was not hung up"
        assert s.notes("SIGHUP"), "SBX-27: it ended without a SIGHUP"
        assert until(lambda: s.summary()["exit"] is not None, 20), s.summary()
        assert until(lambda: not alive(s.holder), 20), "SBX-27: the holder outlives its session"


def test_SVC_31_a_holder_may_ask_nothing_of_another_session(sandbox, session):
    """SVC-31: holder@<one> naming another session is refused, naming the caller and the op, and gets nothing of it."""
    one, other = session("one"), session("other")
    with sandbox.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    [op] = [n for n, o in ops.items() if o["callers"] == ["holder"]]
    sample = {"string": other.id, "integer": 0, "number": 0, "boolean": False, "object": {}, "array": []}
    args = {n: sample[a["type"]] for n, a in ops[op]["args"].items() if a["required"] or n == "session"}
    assert other.id in args.values(), f"SVC-31: {op} names no session: {ops[op]}"
    with greeted(sandbox.address, token(sandbox.home, f"holder@{one.id}")) as w:
        said = w.call(op, args)
    assert said.get("error", {}).get("kind") == "refused", f"SVC-31: {said}"
    assert f"holder@{one.id}" in said["error"]["message"] and op in said["error"]["message"], said
    assert alive(other.pid) and other.summary()["exit"] is None


# --- SBX-28 ----------------------------------------------------------------------------------------------------------

def test_SBX_34_WEB_37_a_session_whose_holder_is_killed_is_ended_and_lost(sandbox, session):
    """SBX-34, SBX-28, WEB-37: the holder and the session's process killed at once, without a word (their container killed): the session is ended, and `lost`, for its starter to resume; one whose process ended by itself, its
    holder saying how, is ended and not lost."""
    s, sound = session("gone"), session("sound")
    os.kill(sound.pid, signal.SIGTERM)
    assert until(lambda: sound.summary()["exit"] is not None, 8 + SLOW, 0.05), f"SBX-27: how it ended is not told: {sound.summary()}"
    assert not sound.summary()["lost"], sound.summary()
    kill_each(s.holder, s.pid)
    assert until(lambda: s.summary()["exit"] is not None, 10 + SLOW, 0.1), "SBX-34: the session still counts as running"
    assert s.summary()["lost"] is True, f"WEB-37: {s.summary()}"


def test_SBX_28_a_session_whose_holder_holds_no_connection_for_10_s_is_ended_and_lost(sandbox, played):
    """SBX-28: a holder that has been connected holds no connection any more, while its container runs on: 10 s later, not sooner, the session is ended, and `lost`."""
    s, connect = played
    holder = connect(len(output(s)))
    before = time.monotonic()
    holder.wire.close()
    after = time.monotonic()
    assert until(lambda: s.summary()["exit"] is not None, 10 + SLOW, 0.1), "SBX-28: the session still counts as running"
    assert time.monotonic() - before >= 9.9, f"SBX-28: taken as ended after {time.monotonic() - after:.1f} s"
    assert s.summary()["lost"] is True, f"WEB-37: {s.summary()}"


def test_SBX_28_a_service_that_starts_again_waits_30_s_for_the_holders_and_shows_the_sessions_as_running(sandbox, session):
    """SBX-28: a holder is stopped while the service is down, its container running on: started again, the service shows the session as running for 30 s, not
    less, then as ended and lost; the session whose holder connected again runs on."""
    s, living = session("gone"), session("living")
    sandbox.kill()
    for pid in (s.holder, s.pid):
        os.kill(pid, signal.SIGSTOP)
    before = time.monotonic()
    sandbox.start()
    assert s.summary()["exit"] is None, f"SBX-28: not shown as running: {s.summary()}"
    assert until(lambda: s.summary()["exit"] is not None, 30 + SLOW, 0.2), "SBX-28: the session still counts as running"
    took = time.monotonic() - before
    assert took >= 29.9, f"SBX-28: taken as ended {took:.1f} s after the start"
    assert s.summary()["lost"] is True, s.summary()
    assert living.summary()["exit"] is None and alive(living.pid), f"SBX-28: {living.summary()}"


# --- SBX-29 ----------------------------------------------------------------------------------------------------------

class Refusing(Keeping):
    """The test in the sandbox service's place, one that keeps no session."""

    def answered(self, request):
        if request.get("op") == "hold_session":
            self.sessions.append((time.monotonic(), request["args"]))
            return {"error": {"kind": "refused", "message": "no such session"}}
        return super().answered(request)


def test_SBX_29_a_holder_of_a_session_the_service_does_not_keep_ends_it_and_itself(sandbox, session):
    """SBX-29: two sessions' holders are refused by a service that keeps neither (the test's, in its place: the real one, as it starts, removes the containers of a session it does not keep, SBX-33, and may be there first): each ends its
    session: the process gets a SIGHUP; the one that ignores it is killed 75 s later, not sooner; and both holders are gone."""
    willing, stubborn = session("willing"), session("stubborn", "stubborn")
    with sandbox.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    sandbox.kill()
    with Refusing(sandbox.home, ops, 0):
        assert until(lambda: willing.notes("SIGHUP") and stubborn.notes("SIGHUP"), 30), "SBX-29: the processes got no SIGHUP"
        assert until(lambda: not alive(willing.pid) and not alive(willing.holder), 20), "SBX-29: the willing one, or its holder, lives on"
        hup = float(stubborn.notes("SIGHUP")[0][1])
        assert until(lambda: not alive(stubborn.pid), 75 + SLOW, 0.2), "SBX-29: the one that ignores SIGHUP lives on"
        assert time.time() - hup >= 74.5, f"SBX-29: killed {time.time() - hup:.1f} s after its SIGHUP"
        assert until(lambda: not alive(stubborn.holder), 20), "SBX-29: its holder lives on"


def test_SBX_29_a_holder_of_no_session_is_refused(sandbox):
    """SBX-29: a valid token of holder@<session> for a session the service never kept: refused."""
    with sandbox.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    named = [n for n, o in ops.items() if o["callers"] == ["holder"]]
    assert len(named) == 1, f"SBX-27: the op a holder connects with: {named}"
    sample = {"string": "ffffffff", "integer": 0, "number": 0, "boolean": False, "object": {}, "array": []}
    args = {n: sample[a["type"]] for n, a in ops[named[0]]["args"].items() if a["required"] or n == "session"}
    said = ask(sandbox.home, named[0], args, "holder@ffffffff", SANDBOX[1])
    assert said.get("error", {}).get("kind") == "refused", f"SBX-29: {said}"
