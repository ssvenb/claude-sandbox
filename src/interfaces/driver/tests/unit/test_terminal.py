"""src/interfaces/driver/host/terminal.py: a terminal attached to a session that runs in one, the
session daemon in this process, its session a real process on a terminal of its own (its holder's),
and "this" terminal one the test holds the other end of."""
import base64
import fcntl
import os
import pty
import queue
import select
import struct
import sys
import termios
import threading
import time

import pytest

from acceptance.services import ADDRESSES, prepare, until
from interfaces.driver.host import sessions, terminal
from services.interface import wire
from services.sandbox.host import contained, daemon as session_daemon
from support import plans


@pytest.mark.parametrize("data, held_back, hands_on, holds_back, detach", [
    (b"ls\r", b"", b"ls\r", b"", False),
    (b"\x10", b"", b"", b"\x10", False),            # Ctrl-P: perhaps the first of the two
    (b"\x11", b"\x10", b"", b"", True),             # then Ctrl-Q: detach, and neither is typed
    (b"x", b"\x10", b"\x10x", b"", False),          # then anything else: both are typed, late
    (b"ab\x10\x11cd", b"", b"ab", b"", True),       # in the middle of what was pasted: up to it
    (b"\x11", b"", b"\x11", b"", False),            # Ctrl-Q alone is a key like any
    (b"a\x10", b"\x10", b"\x10a", b"\x10", False),
])
def test_the_detach_keys_are_ctrl_p_then_ctrl_q_and_are_never_typed(data, held_back, hands_on, holds_back, detach):
    assert terminal.typed(data, held_back) == (hands_on, holds_back, detach)


def test_a_size_is_rows_and_columns_and_none_without_a_terminal(tmp_path):
    ours, theirs = pty.openpty()
    fcntl.ioctl(ours, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    assert terminal.size_of(theirs) == [40, 120]
    with open(tmp_path / "file", "w") as f:
        assert terminal.size_of(f.fileno()) is None
    os.close(ours), os.close(theirs)


@pytest.fixture
def held(monkeypatch):
    """The sandbox service's daemon (the session daemon) in this process and its client, in a HOME
    of its own (a short path); sessions are real, under their holders, their containers a stand-in Docker's."""
    import shutil
    import tempfile
    from pathlib import Path
    monkeypatch.setattr(session_daemon, "SETTLE", 0.01)
    # What becomes of the containers is no matter here, and whoever followed that Docker's would say that it is gone, in the middle of another test.
    monkeypatch.setattr(contained.Contained, "follow", lambda self: self.reached.set())
    home = Path(tempfile.mkdtemp(prefix="tm-", dir="/tmp"))
    prepare(home, {"PATH": os.environ["PATH"]})
    with plans.docker() as docker:
        for name, value in docker.named.items():
            monkeypatch.setenv(name, value)
        served = session_daemon.Sandbox()
        env = {"HOME": str(home), "PATH": os.environ["PATH"], ADDRESSES: os.environ[ADDRESSES]}
        served.address = wire.address("sandbox", env)  # the test's own port, not its manifest's (SVC-71)
        served.start(env)
        threading.Thread(target=served.serve, daemon=True).start()
        held = sessions.Sessions(env={**os.environ, "HOME": str(home)})
        held.served = served
        yield held
        for s in held.served.sessions.live():
            s.stop()
        assert until(lambda: not held.served.sessions.live(), 20)
        held.served.stop()
    shutil.rmtree(home, ignore_errors=True)


class Mine:
    """A terminal: the end `attach` is given (`fd`), and the other, which shows and types."""

    def __init__(self, rows=30, cols=100):
        self.ours, self.fd = pty.openpty()
        fcntl.ioctl(self.ours, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.shown = ""

    def until(self, text, within=10):
        end = time.monotonic() + within
        while text not in self.shown:
            assert select.select([self.ours], [], [], max(0, end - time.monotonic()))[0], f"no {text!r} in {self.shown!r}"
            self.shown += os.read(self.ours, 65536).decode(errors="replace")
        return self.shown

    def attach(self, held, sid, **how):
        self.how = []
        self.thread = threading.Thread(target=lambda: self.how.append(terminal.attach(held, sid, self.fd, self.fd, **how)), daemon=True)
        self.thread.start()
        return self

    def ended(self):
        self.thread.join(10)
        assert not self.thread.is_alive(), self.shown
        return self.how[0]


AGENT = 'echo "up in $(stty size)"; while read -r line; do echo "said: $line"; [ "$line" != bye ] || exit 5; done'


def start(held, script=AGENT, **more):
    return held.start(argv=["sh", "-c", script], ui="terminal", size=[30, 100], **more)["session"]


def test_what_is_typed_reaches_the_session_what_it_prints_comes_back_and_its_end_is_this_ones(held):
    s = start(held)
    mine = Mine().attach(held, s["id"])
    mine.until("up in 30 100")
    assert termios.tcgetattr(mine.fd)[3] & termios.ECHO == 0  # raw: keys go as they are, and the session's terminal echoes
    os.write(mine.ours, b"hello\r")
    mine.until("said: hello")
    os.write(mine.ours, b"bye\r")
    assert mine.ended() == ("ended", 5)
    assert termios.tcgetattr(mine.fd)[3] & termios.ECHO  # and the terminal is as it was


def test_what_was_typed_before_the_terminal_is_attached_reaches_the_session(held):
    """Regression: going raw threw it away, a line typed as run.sh said that the run is running already."""
    s, mine = start(held), Mine()
    os.write(mine.ours, b"bye\r")
    assert select.select([mine.fd], [], [], 10)[0]  # there to read before it attaches
    assert mine.attach(held, s["id"]).ended() == ("ended", 5)


def test_detaching_leaves_the_session_running_and_attaching_again_shows_what_it_printed(held):
    s = start(held)
    mine = Mine().attach(held, s["id"])
    mine.until("up in")
    os.write(mine.ours, b"one\r")
    mine.until("said: one")
    os.write(mine.ours, b"\x10\x11")
    assert mine.ended() == ("detached", None) and held.get(s["id"])["exit"] is None
    back = Mine(rows=20, cols=60).attach(held, s["id"], redraw=True)
    back.until("said: one")  # what it printed before, first
    os.write(back.ours, b"stty size\r")
    back.until("said: stty size")
    os.write(back.ours, b"bye\r")
    assert back.ended() == ("ended", 5)


def test_a_terminal_that_goes_detaches(held):
    s = start(held)
    mine = Mine().attach(held, s["id"])
    mine.until("up in")
    os.close(mine.ours)  # the window is closed
    assert mine.ended() == ("detached", None) and held.get(s["id"])["exit"] is None


def test_the_sessions_terminal_takes_the_size_of_the_one_attached(held):
    s = start(held, 'while [ "$(stty size)" != "17 91" ]; do sleep 0.02; done; echo now it is; read -r line')
    mine = Mine(rows=17, cols=91).attach(held, s["id"])
    mine.until("now it is")  # the size is told as it attaches
    os.write(mine.ours, b"\x10\x11")
    mine.ended()


def test_attaching_to_one_that_ended_shows_how_and_all_it_printed(held):
    s = start(held, "echo all of it; exit 3")
    assert until(lambda: held.get(s["id"])["exit"] is not None, 30)
    mine = Mine().attach(held, s["id"])
    assert mine.ended() == ("ended", 3) and "all of it" in mine.until("all of it")


def test_a_daemon_that_went_meanwhile_is_attached_to_anew_without_a_word(sandbox_home):
    """An update of the daemon is nothing to someone at their terminal. (A daemon of a process of its own: its connections end
    with it.)"""
    held = sessions.Sessions(env=sandbox_home.env_of_runs)
    s = start(held)
    mine = Mine().attach(held, s["id"])
    mine.until("up in")
    sandbox_home.stop()  # it leaves (its container made anew); the session is its holder's
    sandbox_home.start()
    os.write(mine.ours, b"still here\r")
    mine.until("said: still here", 30)
    os.write(mine.ours, b"and now\r")
    mine.until("said: and now")
    # Nothing shown twice and nothing missing, whichever daemon it was printed under.
    assert mine.shown.count("up in") == 1 and mine.shown.count("said: still here") == 1
    os.write(mine.ours, b"bye\r")
    assert mine.ended() == ("ended", 5)


class Daemons:
    """The daemon's client, as attach() uses it, of daemons that go when the test says: each
    attachment is a new one (`next()`), and those numbered in `gone` (from 0) are to one that
    went as it was attached to; those in `ended` (number: exit status) to a session that has
    ended (the daemon's answer, then its end)."""
    Failed, Conflict = sessions.Failed, sessions.Conflict

    def __init__(self, gone=(), ended=None):
        self.attachments, self.gone, self.ended, self.made = queue.Queue(), gone, ended or {}, 0

    def attach(self, sid, **from_):
        attachment = Attachment(self.ended.get(self.made))
        attachment.gone, self.made = self.made in self.gone, self.made + 1
        self.attachments.put(attachment)
        return attachment

    def next(self):
        return self.attachments.get(timeout=10)


class Attachment:
    """One attachment's stream. Once its daemon is `gone`, what is sent on it goes nowhere (and
    send() says so), and what it prints ends only once it is closed: who reads it has not heard
    of its end yet."""

    def __init__(self, exit=None):
        self.gone, self.tried, self.exit = False, threading.Event(), exit
        self.typed, self.printed = b"", queue.Queue()
        if exit is not None:
            self.printed.put({"end": True})

    def send(self, message):
        if "in" in message:
            self.tried.set()
            if not self.gone:
                self.typed += base64.b64decode(message["in"])
        return not self.gone

    def until(self, typed):
        for _ in range(500):
            if len(self.typed) >= len(typed):
                break
            time.sleep(0.02)
        return self.typed

    def __iter__(self):
        yield {"ok": {"type": "terminal", "printed": "", "offset": 0, "session": {"exit": self.exit}}}
        while True:
            message = self.printed.get()
            if message is None:
                return
            yield message
            if "end" in message:
                return

    def close(self):
        self.printed.put(None)


def test_what_is_typed_as_the_daemon_goes_is_typed_once_attached_anew():
    """#311: the daemon went, and the stream had not ended yet: what was typed then was lost."""
    daemons = Daemons(gone={1})
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    first.gone = True
    os.write(mine.ours, b"and now\r")
    assert first.tried.wait(10)
    first.close()  # it ends: attached to anew (and to a daemon that went again as it was, once more)
    second = daemons.next()
    assert second.tried.wait(10)
    second.close()
    third = daemons.next()
    assert third.until(b"and now\r") == b"and now\r"
    os.write(mine.ours, b"x")
    assert third.until(b"and now\rx") == b"and now\rx"  # in order, and none of it twice
    assert first.typed == second.typed == b""
    os.write(mine.ours, b"\x10\x11")
    assert mine.ended() == ("detached", None)


@pytest.mark.parametrize("taken, again", [(1, b"ab"), (2, b"b"), (3, b""), (None, b"")])
def test_what_went_to_a_daemon_that_took_no_more_is_typed_once_attached_anew(taken, again):
    """Regression (#316): over TCP what is typed goes to a daemon that reads it no more. It says how many of the lines
    it took (here the terminal's size, `a` and `b`); one that ends without a word is taken to have had them all."""
    daemons = Daemons()
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    os.write(mine.ours, b"a")
    first.until(b"a")
    os.write(mine.ours, b"b")
    assert first.until(b"ab") == b"ab"
    if taken is not None:
        first.printed.put({"taken": taken})
    first.close()
    second = daemons.next()
    os.write(mine.ours, b"c")
    assert second.until(again + b"c") == again + b"c"
    os.write(mine.ours, b"\x10\x11")
    assert mine.ended() == ("detached", None) and second.typed == again + b"c"


def test_what_is_typed_as_the_session_ends_is_not_typed_and_it_ended():
    """What did not go because the session ended (not the daemon): its end, not attaching anew."""
    daemons = Daemons()
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    first.gone = True  # the session ended, and the daemon hung up
    os.write(mine.ours, b"x")
    assert first.tried.wait(10)
    first.printed.put({"event": {"type": "exit", "code": 5}})
    first.printed.put({"end": True})
    assert mine.ended() == ("ended", 5) and daemons.attachments.empty()


def test_what_did_not_go_as_the_daemon_went_is_not_typed_to_a_session_that_ended_meanwhile():
    daemons = Daemons(gone={1}, ended={1: 5})
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    first.gone = True
    os.write(mine.ours, b"x")
    assert first.tried.wait(10)
    first.close()  # the daemon went, and the session ended meanwhile
    second = daemons.next()
    assert mine.ended() == ("ended", 5) and not second.tried.is_set() and daemons.attachments.empty()


@pytest.mark.parametrize("after, typed, how", [
    (b"\x11", b"", ("detached", None)),     # the detach keys, the daemon going between them
    (b"x\x10\x11", b"\x10x", ("detached", None)),  # a Ctrl-P and anything else: both are typed
])
def test_a_ctrl_p_held_back_as_the_daemon_goes_is_held_back_still(after, typed, how):
    daemons = Daemons()
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    os.write(mine.ours, b"a\x10")
    assert first.until(b"a") == b"a"
    first.close()  # the daemon went, and it heard of it
    second = daemons.next()
    os.write(mine.ours, after)
    assert mine.ended() == how and second.typed == typed


def test_what_was_typed_before_the_detach_keys_as_the_daemon_goes_is_typed_before_it_detaches():
    daemons = Daemons()
    mine = Mine().attach(daemons, "s")
    first = daemons.next()
    first.gone = True
    os.write(mine.ours, b"ab\x10\x11")
    assert first.tried.wait(10)
    first.close()
    second = daemons.next()
    assert mine.ended() == ("detached", None) and second.typed == b"ab"


def test_a_chat_is_not_attached_to_from_a_terminal(held):
    s = held.start(argv=[sys.executable, "-c", "import time; time.sleep(30)"])["session"]
    mine = Mine()
    with pytest.raises(sessions.Conflict, match="is a chat, not a terminal"):
        terminal.attach(held, s["id"], mine.fd, mine.fd)
    assert termios.tcgetattr(mine.fd)[3] & termios.ECHO  # the terminal is left as it was
