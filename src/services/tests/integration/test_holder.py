"""src/services/sandbox/host/holder.py as the process it is: a session's process on pipes, or on a
terminal of its own, what it prints kept and replayed, what it is sent handed on, its end said."""
import base64
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support.harness import REPO

from orchestration.host.storage import Storage

HOLDER = REPO / "src/services/sandbox/host/holder.py"


@pytest.fixture
def holder(tmp_path):
    """`holder(*argv, pty=None)` starts one in a folder of its own and attaches to it: `.send(message)`,
    `.until(text)` (what it printed so far, decoded), `.exit()` (how its process ended). With
    `prelude`, that Python code runs in the holder's process before the holder does."""
    started = []

    def hold(*argv, pty=None, start=0, prelude=None, kept=True, attach=True):
        folder = tmp_path / ".local/state/claude-sandbox/sessions" / f"s{len(started)}"
        folder.mkdir(parents=True)
        if kept:  # as the daemon has put it by then
            hold.store.ask("record.put", {"collection": "sessions", "key": [folder.name], "value": {"id": folder.name}})
        then = "import runpy, sys\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
        python = [sys.executable, *(["-c", f"{prelude}\n{then}"] if prelude else [])]
        proc = subprocess.Popen([*python, HOLDER, tmp_path, folder.name, *(["--pty", pty] if pty else []), "--", *argv], cwd=tmp_path)
        started.append(proc)
        if not attach:
            return proc, folder
        conn = socket.socket(socket.AF_UNIX)
        here, end = os.getcwd(), time.monotonic() + 10
        os.chdir(folder)  # a socket's path is at most 108 bytes
        try:
            while True:  # there a moment before it listens on it, as sessions.py knows
                try:
                    conn.connect("sock")
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    assert time.monotonic() < end and proc.poll() is None, "the holder never listened"
                    time.sleep(0.02)
        finally:
            os.chdir(here)
        conn.sendall(json.dumps({"from": start}).encode() + b"\n")
        reader = conn.makefile("rb")
        got = {"out": b"", "exit": None, "from": None}

        def read():
            message = json.loads(reader.readline() or b'{"gone": 1}')
            if "o" in message:
                got["out"] += base64.b64decode(message["o"])
            got.update({k: v for k, v in message.items() if k in ("exit", "from")})
            return message

        def until(text, within=10):
            end = time.monotonic() + within
            conn.settimeout(within)
            while text not in got["out"].decode(errors="replace"):
                assert time.monotonic() < end and "gone" not in read(), got
            return got["out"].decode(errors="replace")

        def exit_():
            while got["exit"] is None:
                assert "gone" not in read(), got
            return got["exit"]
        hold.send = lambda message: conn.sendall(json.dumps(message).encode() + b"\n")
        hold.until, hold.exit, hold.folder, hold.got = until, exit_, folder, got
        return hold
    hold.store = Storage("sandbox", {"sessions": ("record", 1)}, {"HOME": str(tmp_path)})
    yield hold
    for proc in started:
        if proc.poll() is None:
            proc.kill()


def test_a_process_on_pipes_is_fed_and_heard_and_its_end_said(holder):
    h = holder("sh", "-c", "echo up; read line; echo got:$line; exit 7")
    h.until("up")
    h.send({"in": base64.b64encode(b"hello\n").decode()})
    assert "got:hello" in h.until("got:hello") and h.exit() == 7
    assert (h.folder / "exit").read_text() == "7" and (h.folder / "out").read_bytes() == b"up\ngot:hello\n"
    assert int((h.folder / "pid").read_text()) > 0


def test_a_process_on_a_terminal_has_one_of_the_size_asked_for_which_follows_what_it_is_told(holder):
    h = holder("sh", "-c", 'stty size; test -t 0 && test -t 1 && echo a-terminal; read line; stty size; echo "got:$line"; exit 4',
               pty="30x100")
    shown = h.until("a-terminal")
    assert "30 100" in shown
    h.send({"size": [10, 20]})
    h.send({"size": "wide"})  # not a size: nothing happens, and nothing ends
    h.send({"in": base64.b64encode(b"hello\n").decode()})
    shown = h.until("got:hello")
    assert "10 20" in shown and h.exit() == 4
    assert b"30 100" in (h.folder / "out").read_bytes()  # kept, as a chat's output is


# The holder's process, made to end before the holder has its handle on it back: each process
# started is waited for until it has ended, and left for whoever reaps it.
ENDED_AT_ONCE = """
import os, subprocess
class EndedAtOnce(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT)
subprocess.Popen = EndedAtOnce
"""


def test_a_process_on_a_terminal_that_ends_at_once_is_still_the_holders_to_say_how(holder):
    """#305: the handle on a terminal's process was let go of as it was started, and once its process
    had ended by then, letting go of it reaped it: the holder's own wait failed (ECHILD), and it went
    without a word, its socket left behind, which a daemon starting the session was refused on."""
    h = holder("sh", "-c", "echo all of it; exit 3", pty="24x80", prelude=ENDED_AT_ONCE)
    assert "all of it" in h.until("all of it") and h.exit() == 3
    assert (h.folder / "exit").read_text() == "3"


# The holder, slow to listen on its socket once it is there: bound (its file made), not listening yet.
SLOW_TO_LISTEN = """
import socket, time
listen = socket.socket.listen
socket.socket.listen = lambda self, *args: (time.sleep(0.5), listen(self, *args))[1]
"""


def test_a_holder_is_attached_to_once_it_listens_not_once_its_socket_is_there(holder):
    """#319: attached to as its socket appeared, a holder that had not listened yet refused it (as
    sessions.py knows, which tries again)."""
    h = holder("sh", "-c", "echo up", prelude=SLOW_TO_LISTEN)
    assert "up" in h.until("up") and h.exit() == 0


IMPATIENT = """
import subprocess
wait = subprocess.Popen.wait
subprocess.Popen.wait = lambda self, timeout=None: wait(self, timeout and 1)
"""


def test_a_holder_of_a_session_that_is_not_kept_any_more_starts_nothing(holder, tmp_path):
    """The daemon had given it up before it came up: no run nobody sees, and nothing of the session made anew."""
    proc, folder = holder("touch", str(tmp_path / "ran"), kept=False, attach=False)
    folder.rmdir()
    proc.wait(10)
    assert not (tmp_path / "ran").exists() and not folder.exists()


@pytest.mark.parametrize("what", ["exec sleep 60", "trap '' HUP; while :; do sleep 0.1; echo busy; done"])
def test_a_holder_nobody_attached_to_ends_with_its_process_once_its_session_is_given_up(holder, tmp_path, what):
    """The daemon gave it up as it came up (sessions.py waits 5 s for its socket): what it runs is hung up, and
    killed where that does not end it; nothing of the session is left."""
    proc, folder = holder("sh", "-c", f"echo $$ >'{tmp_path}/pid'; {what}", attach=False,
                          prelude=IMPATIENT)
    end = time.monotonic() + 10
    while not (folder / "sock").exists() or not (tmp_path / "pid").exists():
        assert time.monotonic() < end, "the holder never listened"
        time.sleep(0.02)
    holder.store.ask("record.remove", {"collection": "sessions", "key": [folder.name]})
    assert proc.wait(15) == 1 and not folder.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


def test_a_holder_nobody_is_attached_to_goes_on_while_its_session_is_kept(holder):
    """A daemon that restarts is away for a while."""
    proc, folder = holder("sleep", "60", attach=False)
    with pytest.raises(subprocess.TimeoutExpired):
        proc.wait(3)
    assert (folder / "sock").exists()
    os.kill(int((folder / "pid").read_text()), signal.SIGKILL)


def interruptible(first=""):
    """What runs on the terminal there: once it has done `first`, it says `waiting`, and on SIGINT
    `interrupted`, and ends with 9. It takes the signal from the queue, blocked before it says it waits,
    not with a handler, which went wrong twice under load (#319): run inside the program's own print(),
    it re-entered stdout's buffer, and come just before time.sleep() had started, it was not run
    until that had ended."""
    return ("import signal, sys\nsignal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})\n" + first +
            "print('waiting', flush=True)\nif signal.sigtimedwait({signal.SIGINT}, 30):\n"
            "    print('interrupted', flush=True)\n    sys.exit(9)\n")


def test_what_is_typed_on_a_terminal_reaches_what_runs_in_it_as_keys(holder):
    """Ctrl-C is a key there, and the terminal is the process's own: it controls it."""
    h = holder(sys.executable, "-c", interruptible(), pty="24x80")
    h.until("waiting")
    h.send({"in": base64.b64encode(b"\x03").decode()})
    assert "interrupted" in h.until("interrupted") and h.exit() == 9


WRITE = {"x86_64": 1, "aarch64": 64}.get(platform.machine())  # write(2)'s number, in /proc/PID/syscall


@pytest.mark.skipif(WRITE is None, reason=f"write(2)'s number on {platform.machine()} not known")
def test_a_key_typed_while_what_runs_on_a_terminal_writes_to_it_still_reaches_it(holder):
    """#319: the Ctrl-C landed while the program was still in its print('waiting'), where a handler's
    own print() re-entered stdout's buffer (a traceback, and 1). Here it lands there every time: ^S
    stops the terminal's output, so that print blocks in write(2), and ^C goes then. Its `ready` goes
    to stderr: a write to stdout is that print's alone (a ^C before input() has its line discards it)."""
    h = holder(sys.executable, "-c", interruptible("print('ready', file=sys.stderr, flush=True)\ninput()\n"),
               pty="24x80")
    h.until("ready\r\n")  # all of it: a ^S between `ready` and its newline would stop the latter
    pid = (h.folder / "pid").read_text()
    h.send({"in": base64.b64encode(b"\x13go\n").decode()})
    end = time.monotonic() + 10
    while Path("/proc", pid, "syscall").read_text().split()[:2] != [str(WRITE), "0x1"]:  # write(1, …)
        if time.monotonic() > end:
            pytest.skip("its print() was not seen blocked: the ^C would not land in it")
        time.sleep(0.01)
    h.send({"in": base64.b64encode(b"\x03").decode()})
    assert "interrupted" in h.until("interrupted") and h.exit() == 9


def test_a_terminal_is_hung_up_not_closed_when_its_input_ends(holder):
    """eof closes a chat's stdin; a terminal is read from the end it is written to, and stays."""
    h = holder("sh", "-c", "echo up; sleep 0.5; echo still here; exit 0", pty="24x80")
    h.until("up")
    h.send({"eof": True})
    assert "still here" in h.until("still here") and h.exit() == 0


def test_everyone_attached_hears_how_it_ended(holder, tmp_path):
    """Regression: only the first client was told, and the holder left: a daemon taking the place
    of one on its way out heard nothing, and took the session for killed (-1)."""
    h = holder("sh", "-c", "read line; exit 6")
    second = socket.socket(socket.AF_UNIX)
    here = os.getcwd()
    os.chdir(h.folder)
    try:
        second.connect("sock")
    finally:
        os.chdir(here)
    second.sendall(b'{"from": 0}\n')
    reader = second.makefile("rb")
    assert json.loads(reader.readline()) == {"from": 0}
    h.send({"in": base64.b64encode(b"go\n").decode()})
    assert h.exit() == 6
    assert json.loads(reader.readline()) == {"exit": 6}
