"""Acceptance tests of a session's holder and the sandbox service (REQUIREMENTS.md › Services › The sandbox service, SBX-27 to
SBX-29; SVC-32, SVC-38, SVC-82, WEB-37): a session started by the driver's `start` on the service's daemon in HOME, its
process one of the test's own that writes what it hears to a file; the holder is the process above it.

The limits (10 s, 30 s) are measured from before the event to after what was seen, which can only be longer than the service's
own; an upper bound leaves a slow machine 20 s."""
import base64
import json
import os
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

import pytest

from acceptance.services import SANDBOX, STATE, address_of, alive, ask, greeted, token, until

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
    n += 1
    time.sleep(0.1)
'''


class Session:
    """A session of the sandbox service `d`: `.id`, `.pid` its process's, `.holder` its holder's."""

    def __init__(self, d, tmp: Path, name="s", *args, ui="terminal"):
        self.d, self.file = d, tmp / f"{name}.txt"
        said = ask(d.home, "start", {"argv": [sys.executable, "-c", PROCESS, str(self.file), *args], "cwd": str(tmp), "ui": ui,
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
        for pid in (self.holder, self.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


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
    ID in the session's directory (SVC-82); SVC-32: it was started with the token of holder@<session> in its environment, not on
    its command line; the process it holds finds none in its own."""
    from support.harness import load
    addresses = load("src/services/tests/acceptance/test_addresses.py")
    s = session()
    mine = token(sandbox.home, f"holder@{s.id}")
    environ = Path(f"/proc/{s.holder}/environ").read_bytes().decode().split("\0")
    assert f"SANDBOX_SERVICE_TOKEN={mine}" in environ, "SBX-27: the holder was not handed the token of holder@<session>"
    assert mine.rpartition(".")[2] not in Path(f"/proc/{s.holder}/cmdline").read_bytes().decode(), "SVC-32"
    assert s.notes("token") == [["token", "none"]], "SVC-32: the session's process has the holder's token"
    tcp, unix = addresses.listening(s.holder)
    assert not tcp and not unix, f"SBX-27: the holder listens on {tcp or unix}"
    port = "%04X" % address_of(sandbox.home, SANDBOX[1])[1]
    held = addresses.inodes(s.holder)
    peers = [w[2] for w in map(str.split, Path("/proc/net/tcp").read_text().splitlines()[1:]) if w[3] == "01" and w[9] in held]
    assert [p for p in peers if p.endswith(f":{port}")], f"SBX-27: the holder has no connection to the service: {peers}"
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
            os.kill(s.holder, signal.SIGCONT)
        assert until(lambda: not alive(s.pid), 30), "SBX-27: the session's process was not hung up"
        assert s.notes("SIGHUP"), "SBX-27: it ended without a SIGHUP"
        assert until(lambda: s.summary()["exit"] is not None, 20), s.summary()
        assert until(lambda: not alive(s.holder), 20), "SBX-27: the holder outlives its session"


def test_SVC_31_a_holder_may_ask_nothing_of_another_session(sandbox, session):
    """SVC-31: holder@<one> naming another session is refused, naming the caller and the op, and gets nothing of it."""
    one, other = session("one"), session("other")
    with sandbox.wire(None) as w:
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

def test_SBX_28_WEB_37_a_session_whose_holder_is_gone_is_ended_and_lost_10_s_later(sandbox, session):
    """SBX-28: the holder and the session's process killed at once, without a word (the machine rebooted): 10 s later, not
    sooner, the session is ended, and `lost`, for its starter to resume (WEB-37); one whose process ended by itself, its
    holder saying how, is ended at once and not lost."""
    s, sound = session("gone"), session("sound")
    os.kill(sound.pid, signal.SIGTERM)
    assert until(lambda: sound.summary()["exit"] is not None, 8, 0.05), f"SBX-27: how it ended is not told: {sound.summary()}"
    assert not sound.summary()["lost"], sound.summary()
    before = time.monotonic()
    os.kill(s.holder, signal.SIGKILL)
    os.kill(s.pid, signal.SIGKILL)
    after = time.monotonic()
    assert until(lambda: s.summary()["exit"] is not None, 10 + SLOW, 0.1), "SBX-28: the session still counts as running"
    took = time.monotonic() - before
    assert took >= 9.9, f"SBX-28: taken as ended after {took:.1f} s"
    assert time.monotonic() - after <= 10 + SLOW
    assert s.summary()["lost"] is True, f"WEB-37: {s.summary()}"


def test_SBX_28_a_service_that_starts_again_waits_30_s_for_the_holders_and_shows_the_sessions_as_running(sandbox, session):
    """SBX-28: a holder goes while the service is down: started again, the service shows the session as running for 30 s, not
    less, then as ended and lost; the session whose holder connected again runs on."""
    s, living = session("gone"), session("living")
    sandbox.kill()
    os.kill(s.holder, signal.SIGKILL)
    os.kill(s.pid, signal.SIGKILL)
    before = time.monotonic()
    sandbox.start()
    assert s.summary()["exit"] is None, f"SBX-28: not shown as running: {s.summary()}"
    assert until(lambda: s.summary()["exit"] is not None, 30 + SLOW, 0.2), "SBX-28: the session still counts as running"
    took = time.monotonic() - before
    assert took >= 29.9, f"SBX-28: taken as ended {took:.1f} s after the start"
    assert s.summary()["lost"] is True, s.summary()
    assert living.summary()["exit"] is None and alive(living.pid), f"SBX-28: {living.summary()}"


# --- SBX-29 ----------------------------------------------------------------------------------------------------------

def test_SBX_29_a_holder_of_a_session_the_service_does_not_keep_ends_it_and_itself(sandbox, session):
    """SBX-29: two sessions' records gone while the service is down (its state lost): their holders are refused, and end them:
    each process gets a SIGHUP; the one that ignores it is killed 75 s later, not sooner; and both holders are gone."""
    willing, stubborn = session("willing"), session("stubborn", "stubborn")
    sandbox.kill()
    for s in (willing, stubborn):
        shutil.rmtree(sandbox.home / STATE / "sessions" / s.id)
    sandbox.start()
    listed = ask(sandbox.home, "list", name=SANDBOX[1])["ok"]
    assert listed == [], f"SBX-29: {json.dumps(listed)[:500]}"
    assert until(lambda: willing.notes("SIGHUP") and stubborn.notes("SIGHUP"), 30), "SBX-29: the processes got no SIGHUP"
    assert until(lambda: not alive(willing.pid) and not alive(willing.holder), 20), "SBX-29: the willing one, or its holder, lives on"
    hup = float(stubborn.notes("SIGHUP")[0][1])
    assert until(lambda: not alive(stubborn.pid), 75 + SLOW, 0.2), "SBX-29: the one that ignores SIGHUP lives on"
    assert time.time() - hup >= 74.5, f"SBX-29: killed {time.time() - hup:.1f} s after its SIGHUP"
    assert until(lambda: not alive(stubborn.holder), 20), "SBX-29: its holder lives on"


def test_SBX_29_a_holder_of_no_session_is_refused(sandbox):
    """SBX-29: a valid token of holder@<session> for a session the service never kept: refused."""
    with sandbox.wire(None) as w:
        ops = w.call("hello")["ok"]["ops"]
    named = [n for n, o in ops.items() if o["callers"] == ["holder"]]
    assert len(named) == 1, f"SBX-27: the op a holder connects with: {named}"
    sample = {"string": "ffffffff", "integer": 0, "number": 0, "boolean": False, "object": {}, "array": []}
    args = {n: sample[a["type"]] for n, a in ops[named[0]]["args"].items() if a["required"] or n == "session"}
    said = ask(sandbox.home, named[0], args, "holder@ffffffff", SANDBOX[1])
    assert said.get("error", {}).get("kind") == "refused", f"SBX-29: {said}"
