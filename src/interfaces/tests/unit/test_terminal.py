"""src/interfaces/driver/host/terminal.py: a terminal attached to a session that runs in one, the
session daemon in this process, its session a real process on a terminal of its own (its holder's),
and "this" terminal one the test holds the other end of."""
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import threading
import time

import pytest

from interfaces.driver.host import sessions, terminal
from services.sandbox.host import daemon as session_daemon
from services.sandbox.host import sessions as service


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
def held(tmp_path, monkeypatch):
    """The session daemon in this process and its client; sessions are real, under their holders."""
    monkeypatch.setattr(session_daemon, "SETTLE", 0.01)
    served = session_daemon.Daemon(service.Sessions(tmp_path / "state"))
    threading.Thread(target=served.serve, daemon=True).start()
    held = sessions.Sessions(tmp_path / "state", spawn=False)
    held.served = served
    yield held
    for s in served.sessions.live():
        s.stop()
    for _ in range(250):
        if not served.sessions.live():
            break
        time.sleep(0.02)
    served.close()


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
    return held.start(argv=["sh", "-c", script], cwd="/", ui="terminal", size=[30, 100], **more)["session"]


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
    s = start(held, 'read -r line; stty size; read -r line')
    mine = Mine(rows=17, cols=91).attach(held, s["id"])
    time.sleep(0.3)  # the size is told as it attaches
    os.write(mine.ours, b"now\r")
    mine.until("17 91")
    os.write(mine.ours, b"\x10\x11")
    mine.ended()


def test_attaching_to_one_that_ended_shows_how_and_all_it_printed(held):
    s = start(held, "echo all of it; exit 3")
    for _ in range(250):
        if held.get(s["id"])["exit"] is not None:
            break
        time.sleep(0.02)
    mine = Mine().attach(held, s["id"])
    assert mine.ended() == ("ended", 3) and "all of it" in mine.until("all of it")


def test_a_daemon_that_went_meanwhile_is_attached_to_anew_without_a_word(held, tmp_path):
    """An update of the daemon is nothing to someone at their terminal."""
    s = start(held)
    mine = Mine().attach(held, s["id"])
    mine.until("up in")
    held.served.close()  # it leaves; the session is its holder's
    after = session_daemon.Daemon(service.Sessions(tmp_path / "state"))
    after.sessions.restore()
    threading.Thread(target=after.serve, daemon=True).start()
    held.served = after
    os.write(mine.ours, b"still here\r")
    mine.until("said: still here")
    os.write(mine.ours, b"and now\r")
    mine.until("said: and now")
    # Nothing shown twice and nothing missing, whichever daemon it was printed under.
    assert mine.shown.count("up in") == 1 and mine.shown.count("said: still here") == 1
    os.write(mine.ours, b"bye\r")
    assert mine.ended() == ("ended", 5)


def test_a_chat_is_not_attached_to_from_a_terminal(held):
    s = held.start(argv=[sys.executable, "-c", "import time; time.sleep(30)"], cwd="/")["session"]
    mine = Mine()
    with pytest.raises(sessions.Conflict, match="is a chat, not a terminal"):
        terminal.attach(held, s["id"], mine.fd, mine.fd)
    assert termios.tcgetattr(mine.fd)[3] & termios.ECHO  # the terminal is left as it was
