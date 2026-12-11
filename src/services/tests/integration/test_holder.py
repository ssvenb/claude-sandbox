"""src/services/sandbox/host/holder.py as the process it is: a session's process on pipes, or on a
terminal of its own, what it prints kept and replayed, what it is sent handed on, its end said."""
import base64
import json
import os
import socket
import subprocess
import sys
import time

import pytest
from support.harness import REPO

HOLDER = REPO / "src/services/sandbox/host/holder.py"


@pytest.fixture
def holder(tmp_path):
    """`holder(*argv, pty=None)` starts one in a folder of its own and attaches to it: `.send(message)`,
    `.until(text)` (what it printed so far, decoded), `.exit()` (how its process ended). With
    `prelude`, that Python code runs in the holder's process before the holder does."""
    started = []

    def hold(*argv, pty=None, start=0, prelude=None):
        folder = tmp_path / f"s{len(started)}"
        folder.mkdir()
        then = "import runpy, sys\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
        python = [sys.executable, *(["-c", f"{prelude}\n{then}"] if prelude else [])]
        proc = subprocess.Popen([*python, HOLDER, folder, *(["--pty", pty] if pty else []), "--", *argv], cwd=tmp_path)
        started.append(proc)
        for _ in range(200):
            if (folder / "sock").exists() and (folder / "pid").exists():
                break
            time.sleep(0.02)
        conn = socket.socket(socket.AF_UNIX)
        here = os.getcwd()
        os.chdir(folder)  # a socket's path is at most 108 bytes
        try:
            conn.connect("sock")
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


def test_what_is_typed_on_a_terminal_reaches_what_runs_in_it_as_keys(holder):
    """Ctrl-C is a key there, and the terminal is the process's own: it controls it."""
    h = holder(sys.executable, "-c",
               "import signal, sys, time\n"
               "signal.signal(signal.SIGINT, lambda *_: (print('interrupted', flush=True), sys.exit(9)))\n"
               "print('waiting', flush=True)\ntime.sleep(30)", pty="24x80")
    h.until("waiting")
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
