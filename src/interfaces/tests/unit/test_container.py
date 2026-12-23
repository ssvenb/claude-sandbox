"""src/interfaces/driver/host/container.py: the run's process and the container program it runs (SBX-10)."""
import os
import signal
import sys
import threading
import time

import pytest

from interfaces.driver.host import container

PROGRAM = """
import json, os, signal, sys, time
asked = json.load(os.fdopen(int(sys.argv[1])))
def heard(signum, _):
    open(asked["log"], "a").write(f"{signum}\\n")
    if asked["ends"]:
        sys.exit(5)
for sig in (1, 2, 3, 15):
    signal.signal(sig, heard)
open(asked["log"], "a").write("up\\n")
time.sleep(asked["lasts"])
sys.exit(asked["status"])
"""


def start(tmp_path, lasts=0.0, status=0, ends=True):
    log = tmp_path / "log"
    made = container.Container([sys.executable, "-c", PROGRAM], {"log": str(log), "lasts": lasts, "status": status, "ends": ends,
                                                                 "secret": "hunter2"})
    while not log.exists():
        time.sleep(0.02)
    return made, lambda: log.read_text().split()


def test_its_status_is_the_programs_and_what_it_runs_is_on_no_command_line(tmp_path):
    made, _ = start(tmp_path, lasts=0.5, status=7)
    pid = made.program.pid
    held = [open(f"/proc/{pid}/{f}").read() for f in ("cmdline", "environ")]
    assert not any("hunter2" in text for text in held)  # SEC-91
    assert made.wait() == 7
    made.end(lambda: pytest.fail("it ended already"))


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGQUIT])
def test_a_signal_is_passed_on_and_the_programs_status_still_the_runs(tmp_path, sig):
    before = {s: signal.getsignal(s) for s in (*container.PASSED, signal.SIGALRM)}
    made, log = start(tmp_path, lasts=20)
    threading.Timer(0.1, os.kill, (os.getpid(), sig)).start()
    assert made.wait() == 5 and log() == ["up", str(int(sig))]
    assert {s: signal.getsignal(s) for s in before} == before


def test_PLG_41_a_program_that_outlives_the_signal_is_waited_for_no_longer_then_ended_with_its_container(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "WAIT", 0.5)
    made, log = start(tmp_path, lasts=60, ends=False)
    threading.Timer(0.1, os.kill, (os.getpid(), signal.SIGTERM)).start()
    began = time.monotonic()
    with pytest.raises(SystemExit) as ended:
        made.wait()
    assert ended.value.code == 128 + signal.SIGTERM and time.monotonic() - began < 5
    assert made.program.poll() is None and log() == ["up", "15"]
    removed = []
    made.end(lambda: removed.append("container") or made.program.kill())
    assert removed == ["container"] and made.program.poll() is not None


def test_a_container_that_cannot_be_removed_does_not_keep_the_program(tmp_path):
    made, _ = start(tmp_path, lasts=60, ends=False)
    made._restore()

    def failing():
        raise OSError("no daemon")
    made.end(failing)
    assert made.program.poll() is not None


def test_a_program_that_cannot_be_started_leaves_the_signals_as_they_were(tmp_path):
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(OSError):
        container.Container([str(tmp_path / "none")], {})
    assert signal.getsignal(signal.SIGTERM) is before
