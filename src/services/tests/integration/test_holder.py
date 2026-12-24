"""src/services/sandbox/host/holder.py as the process it is, and a stand-in of the sandbox service's (acceptance/
services.py's StandIn) that it connects to: a session's process on pipes, or on a terminal of its own, what it prints
kept and told from where the service asks, what it is sent handed on, its end said (SBX-27, SBX-29)."""
import base64
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support.harness import REPO
from support.imposter import ODD, Imposter
from support.poll import until

from acceptance.services import ADDRESSES, StandIn, prepare, token
from orchestration.host.storage import Storage
from services.interface import wire

HOLDER = REPO / "src/services/sandbox/host/holder.py"


class There(StandIn):
    """What stands in for the service, with `.line` the sealed connection the holder asked on last."""

    def _answered(self, line, conn, request):
        self.line = line
        return super()._answered(line, conn, request)


class Service:
    """The sandbox service, stood in for: `.start` the byte it asks a holder's output from; `.refuse`, a reason it refuses it
    for; `.asked` each hold_session's args; `.out`, `.exit` what it was told; `.send(message)` told the holder."""

    def __init__(self, home):
        self.start, self.refuse, self.asked, self.out, self.exit = 0, None, [], b"", None
        self.there = There(home, "sandbox", answer=self._answer)

    def _answer(self, request):
        if request.get("op") == "hold_session":
            self.asked.append(request["args"])
            if self.refuse:
                return {"error": {"kind": "refused", "message": self.refuse}}
            return {"ok": {"from": self.start}}
        if "o" in request:
            self.out += base64.b64decode(request["o"])
        elif "exit" in request:
            self.exit = request["exit"]
            return {"end": True}
        return []

    def send(self, message) -> None:
        self.there.line.sendall(wire.encode({"event": message}))

    def until(self, text: str) -> str:
        until(lambda: text in self.out.decode(errors="replace"))
        return self.out.decode(errors="replace")

    def ended(self) -> int:
        until(lambda: self.exit is not None)
        return self.exit


@pytest.fixture
def holder(tmp_path):
    """`holder(*argv, pty=None)` starts one, its service there and its session kept: the Service, with `.proc` and `.folder`
    (the session's). `there=False`: no service answers until `.there` is entered; `kept=False`: the session is not kept.
    With `prelude`, that Python code runs in the holder's process before the holder does."""
    prepare(tmp_path, {"PATH": os.environ["PATH"]})
    started = []

    def hold(*argv, pty=None, prelude=None, kept=True, there=True):
        service = Service(tmp_path)
        service.folder = folder = tmp_path / ".local/state/claude-sandbox/sessions/s0"
        folder.mkdir(parents=True)
        if kept:  # as the daemon has put it by then
            hold.store.ask("record.put", {"collection": "sessions", "key": [folder.name], "value": {"id": folder.name}})
        if there:
            service.there.__enter__()
        then = "import runpy, sys\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
        python = [sys.executable, *(["-c", f"{prelude}\n{then}"] if prelude else [])]
        env = {**os.environ, "SANDBOX_SERVICE_TOKEN": token(tmp_path, f"holder@{folder.name}")}
        service.proc = subprocess.Popen([*python, HOLDER, tmp_path, os.environ[ADDRESSES], folder.name, *(["--pty", pty] if pty else []),
                                         "--", *argv], cwd=tmp_path, env=env)
        started.append(service)
        return service
    hold.store = Storage("sandbox", {"sessions": ("record", 1)}, {"HOME": str(tmp_path)})
    yield hold
    for service in started:
        service.there.__exit__()
        if service.proc.poll() is None:
            service.proc.kill()
        service.proc.wait()


def typed(data: bytes) -> dict:
    return {"in": base64.b64encode(data).decode()}


def test_a_process_on_pipes_is_fed_and_heard_and_its_end_said(holder):
    h = holder("sh", "-c", "echo up; read line; echo got:$line; exit 7")
    h.until("up")
    h.send(typed(b"hello\n"))
    assert "got:hello" in h.until("got:hello") and h.ended() == 7
    assert (h.folder / "exit").read_text() == "7" and (h.folder / "out").read_bytes() == h.out == b"up\ngot:hello\n"
    assert h.proc.wait(10) == 0  # the service has heard how it ended: it leaves
    assert h.asked == [{"session": "s0", "end": 0}] or h.asked == [{"session": "s0", "end": 3}]
    assert sorted(p.name for p in h.folder.iterdir()) == ["exit", "meta.json", "out"]  # no process ID, no socket (SVC-82)


def test_SVC_32_the_process_it_holds_has_none_of_its_token(holder):
    h = holder("sh", "-c", 'echo "[${SANDBOX_SERVICE_TOKEN-none}]"')
    assert "[none]" in h.until("]") and h.ended() == 0


def test_a_process_on_a_terminal_has_one_of_the_size_asked_for_which_follows_what_it_is_told(holder):
    h = holder("sh", "-c", 'stty size; test -t 0 && test -t 1 && echo a-terminal; read line; stty size; echo "got:$line"; exit 4',
               pty="30x100")
    shown = h.until("a-terminal")
    assert "30 100" in shown
    h.send({"size": [10, 20]})
    h.send({"size": "wide"})  # not a size: nothing happens, and nothing ends
    h.send(typed(b"hello\n"))
    shown = h.until("got:hello")
    assert "10 20" in shown and h.ended() == 4
    assert b"30 100" in (h.folder / "out").read_bytes()  # kept, as a chat's output is


@pytest.mark.parametrize("answer", ODD.values(), ids=ODD.keys())
def test_SEC_98_what_answers_in_its_place_meanwhile_ends_no_session(holder, tmp_path, answer):
    """Regression: the holder's process ended, and with it its session."""
    h = holder("sh", "-c", "echo up; read line; echo got:$line")
    h.until("up")
    h.there.__exit__()
    with Imposter(tmp_path, "sandbox", answer) as other:
        until(lambda: len(other.met) >= 3)
    h.there.__enter__()
    until(lambda: len(h.asked) == 2)
    h.send(typed(b"hello\n"))
    assert "got:hello" in h.until("got:hello") and h.ended() == 0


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
    without a word."""
    h = holder("sh", "-c", "echo all of it; exit 3", pty="24x80", prelude=ENDED_AT_ONCE)
    assert "all of it" in h.until("all of it") and h.ended() == 3
    assert (h.folder / "exit").read_text() == "3"


def test_SBX_27_a_holder_looks_for_the_service_until_it_is_there_with_nothing_printed_meanwhile_lost(holder):
    """A daemon that restarts is away for a while."""
    h = holder("sh", "-c", "echo one; echo two; read line; echo got:$line", there=False)
    until(lambda: (h.folder / "out").exists() and (h.folder / "out").read_bytes() == b"one\ntwo\n")
    assert h.proc.poll() is None
    h.there.__enter__()
    assert h.until("two") == "one\ntwo\n" and h.asked == [{"session": "s0", "end": 8}]
    h.send(typed(b"it\n"))
    assert "got:it" in h.until("got:it") and h.ended() == 0


def test_SBX_27_a_holder_whose_connection_ends_connects_again_and_goes_on_from_where_it_is_asked(holder):
    h = holder("sh", "-c", "echo 12345; read line; echo 678; read line; exit 6")
    h.until("12345\n")
    h.start = 4
    h.there.hang_up()
    until(lambda: len(h.asked) == 2)
    assert h.until("12345\n5\n") == "12345\n5\n"  # from the byte the service has heard up to
    h.send(typed(b"go\n"))
    h.until("678")
    h.start = 10
    h.there.hang_up()
    until(lambda: len(h.asked) == 3)
    h.send(typed(b"go\n"))
    assert h.ended() == 6 and h.out == b"12345\n5\n678\n" and h.proc.wait(10) == 0


def test_a_holder_whose_service_went_before_it_heard_the_end_says_it_to_the_next(holder):
    """Regression: only the first client was told, and the holder left: a daemon taking the place
    of one on its way out heard nothing, and took the session for killed (-1)."""
    h = holder("sh", "-c", "read line; exit 6")
    until(lambda: h.asked)
    real, h.there.reply = h.there.reply, lambda request: None if "exit" in request else []  # it hangs up instead
    h.send(typed(b"go\n"))
    until(lambda: any("exit" in r for r in h.there.heard))
    assert h.proc.poll() is None and (h.folder / "exit").read_text() == "6"
    h.there.reply = real
    assert h.ended() == 6 and h.proc.wait(10) == 0


def test_a_holder_of_a_session_that_is_not_kept_any_more_starts_nothing(holder, tmp_path):
    """The daemon had given it up before it came up: no run nobody sees, and nothing of the session made anew."""
    h = holder("touch", str(tmp_path / "ran"), kept=False)
    h.folder.rmdir()
    assert h.proc.wait(10) == 1
    assert not (tmp_path / "ran").exists() and not h.folder.exists() and h.asked == []


# The holder, but that a process hung up has 1 s to end, not 75.
IMPATIENT = """
import threading
wait_for = threading.Condition.wait_for
threading.Condition.wait_for = lambda self, test, timeout=None: wait_for(self, test, timeout and 1)
"""


@pytest.mark.parametrize("what", ["exec sleep 60", "trap '' HUP; while :; do sleep 0.1; echo busy; done"], ids=["ends of it", "does not"])
@pytest.mark.parametrize("kept", [False, True], ids=["given up", "taken as ended"])
def test_SBX_29_a_holder_the_service_refuses_ends_its_process_and_leaves(holder, tmp_path, what, kept):
    """What it runs is hung up, and killed where that does not end it; nothing is left of a session that is not kept, and
    the record of one that has ended says how it was."""
    h = holder("sh", "-c", f"echo $$ >'{tmp_path}/pid'; echo up; {what}", prelude=IMPATIENT)
    h.until("up")
    h.refuse = "no such session"
    if not kept:
        holder.store.ask("record.remove", {"collection": "sessions", "key": ["s0"]})
    h.there.hang_up()
    assert h.proc.wait(15) == 0 and h.folder.exists() is kept
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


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
    h.send(typed(b"\x03"))
    assert "interrupted" in h.until("interrupted") and h.ended() == 9


WRITE = {"x86_64": 1, "aarch64": 64}.get(platform.machine())  # write(2)'s number, in /proc/PID/syscall


@pytest.mark.skipif(WRITE is None, reason=f"write(2)'s number on {platform.machine()} not known")
def test_a_key_typed_while_what_runs_on_a_terminal_writes_to_it_still_reaches_it(holder):
    """#319: the Ctrl-C landed while the program was still in its print('waiting'), where a handler's
    own print() re-entered stdout's buffer (a traceback, and 1). Here it lands there every time: ^S
    stops the terminal's output, so that print blocks in write(2), and ^C goes then. Its `ready` goes
    to stderr: a write to stdout is that print's alone (a ^C before input() has its line discards it)."""
    h = holder(sys.executable, "-c", interruptible("import os\nprint(os.getpid(), 'ready', file=sys.stderr, flush=True)\ninput()\n"),
               pty="24x80")
    shown = h.until("ready\r\n")  # all of it: a ^S between `ready` and its newline would stop the latter
    pid = shown.split()[0]
    h.send(typed(b"\x13go\n"))
    end = time.monotonic() + 10
    while Path("/proc", pid, "syscall").read_text().split()[:2] != [str(WRITE), "0x1"]:  # write(1, …)
        if time.monotonic() > end:
            pytest.skip("its print() was not seen blocked: the ^C would not land in it")
        time.sleep(0.01)
    h.send(typed(b"\x03"))
    assert "interrupted" in h.until("interrupted") and h.ended() == 9


def test_a_terminal_is_hung_up_not_closed_when_its_input_ends(holder):
    """eof closes a chat's stdin; a terminal is read from the end it is written to, and stays."""
    h = holder("sh", "-c", "echo up; sleep 0.5; echo still here; exit 0", pty="24x80")
    h.until("up")
    h.send({"eof": True})
    assert "still here" in h.until("still here") and h.ended() == 0


def test_a_session_that_is_stopped_is_hung_up_with_its_group(holder, tmp_path):
    """SVC-82: the service signals no process: the holder, which started it, does."""
    h = holder("sh", "-c", "sleep 60 & echo $! up; wait")
    child = int(h.until("up").split()[0])
    h.send({"eof": True})
    h.send({"hangup": True})
    assert h.ended() == -1  # by SIGHUP

    def gone():
        try:
            return Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except (FileNotFoundError, ProcessLookupError):
            return True
    until(gone)
