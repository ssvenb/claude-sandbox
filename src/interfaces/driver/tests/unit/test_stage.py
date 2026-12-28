"""src/services/sandbox/host/stage.py: a run's host stage in the run's own process: what its hooks
left for after every host stage, its exit hooks once the run is over, and the signals that end a run
(PLG-41, PLG-42), which no step of the stage holds up."""
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from support.harness import REPO

from interfaces.driver.host import stage
from interfaces.service.host.helpers import Helpers, Refused


def test_the_stages_python_is_this_one():
    assert stage.with_python({"PATH": "/bin", "X": "1"}) == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1"}
    assert stage.with_python({})["PATH"] == str(Path(sys.executable).parent)


def test_a_stage_holds_its_environment_and_one_spec():
    env = {"A": "1"}
    s = stage.Stage(env)
    env["A"] = "2"
    assert s.env == {"A": "1"} and s.spec.entries == [] and s.spec.build == []


def test_what_was_left_for_after_runs_in_order_with_what_is_added_meanwhile():
    """PLG-19: in the order registered, whoever registered it; one that registers another has it run too."""
    s, said = stage.Stage({}), []
    one, two = Helpers(s.spec, "Plugin 'one'", {}), Helpers(s.spec, "Agent 'two'", {})
    one.after_host_stages(lambda: said.append("one"))
    two.after_host_stages(lambda: (said.append("two"), one.after_host_stages(lambda: said.append("later"))))
    one.after_host_stages(lambda: said.append("three"))
    s.after_host_stages()
    assert said == ["one", "two", "three", "later"]


def test_a_failing_after_hook_stops_the_stage_and_the_exit_hooks_still_run():
    s, said = stage.Stage({}), []
    h = Helpers(s.spec, "Plugin 'p'", {})
    h.after_host_stages(lambda: 1 / 0)
    h.after_host_stages(lambda: said.append("never"))
    h.on_exit(lambda: said.append("exit"))
    with pytest.raises(Refused, match="Plugin 'p': division by zero"):
        try:
            s.after_host_stages()
        finally:
            s.finish()
    assert said == ["exit"]


def test_the_exit_hooks_run_once_each_in_order_with_what_is_added_meanwhile():
    s, said = stage.Stage({}), []
    h = Helpers(s.spec, "Plugin 'p'", {})
    h.on_exit(lambda: said.append("first"))
    h.on_exit(lambda: (said.append("second"), h.on_exit(lambda: said.append("added"))))
    h.on_exit(lambda: said.append("third"))
    s.finish()
    s.finish()
    assert said == ["first", "second", "third", "added"]


def test_an_exit_hook_that_fails_is_said_and_the_others_run(capsys):
    s, said = stage.Stage({}), []
    h = Helpers(s.spec, "Plugin 'p'", {})
    h.on_exit(lambda: [][1])
    h.on_exit(lambda: said.append("ran"))
    s.finish()
    assert said == ["ran"] and "⚠️  p: its exit hook failed: list index out of range" in capsys.readouterr().err


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_a_signal_while_the_exit_hooks_run_waits_for_them_then_acts(sig):
    """PLG-42: the hooks are not cut short; once the last has returned the signal reaches the
    handler there was before, and the handlers are as they were."""
    heard, said = [], []
    previous = signal.signal(sig, lambda n, _f: heard.append(("handler", n)))
    try:
        s = stage.Stage({})
        h = Helpers(s.spec, "Plugin 'p'", {})
        h.on_exit(lambda: (os.kill(os.getpid(), sig), time.sleep(0.05), said.append(("first", list(heard)))))
        h.on_exit(lambda: said.append(("second", list(heard))))
        s.finish()
        assert said == [("first", []), ("second", [])] and heard == [("handler", sig)]
        assert signal.getsignal(sig) is not None and signal.getsignal(sig).__name__ == "<lambda>"
    finally:
        signal.signal(sig, previous)


def test_no_signal_no_raise_and_the_handlers_are_as_they_were():
    before = {sig: signal.getsignal(sig) for sig in stage.ENDING}
    with stage.signals_deferred():
        pass
    assert {sig: signal.getsignal(sig) for sig in stage.ENDING} == before


# --- PLG-41, PLG-42: a signal ends the run at once, whatever the stage was doing ----------------------

# A run's process as runs.main makes it, with its own signal handling (runs.take_signals) and exit
# status (runs.guarded: HUP and TERM 128 + n, INT 130). It builds a Stage whose exit hook writes
# `exited`, says `ready`, then blocks in what argv[3] says, its stage finished on the way out.
RUN = """
import os, select, signal, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import runs
from interfaces.driver.host.stage import Stage
from interfaces.service.host.helpers import Helpers
out, how = sys.argv[2], sys.argv[3]
runs.take_signals()
def mark(name):
    with open(os.path.join(out, name), "a") as f:
        f.write(f"{time.time()}\\n")
def block():
    mark("ready")
    if how == "sleep":
        while True:  # in short pieces: Python acts on a signal that comes just before the sleep's system call only once that has ended
            time.sleep(0.01)
    elif how == "subprocess":
        subprocess.run(["sleep", "600"])
    elif how == "select":
        r, w = os.pipe()
        select.select([r], [], [])
    elif how == "loop":
        while True:
            pass
def run():
    stage = Stage(dict(os.environ))
    h = Helpers(stage.spec, "Plugin 'p'", stage.env)
    if how == "exit-hook":
        def slow():
            mark("ready")
            time.sleep(1)  # the signal comes meanwhile: it waits
            mark("first")
        h.on_exit(slow)
        h.on_exit(lambda: mark("exited"))
        stage.finish()
        mark("after")  # never: the signal acts once the hooks are done
        return 0
    h.on_exit(lambda: mark("exited"))
    try:
        block()
    finally:
        stage.finish()
sys.exit(runs.guarded(run))
"""
CODE = {signal.SIGHUP: 128 + signal.SIGHUP, signal.SIGTERM: 128 + signal.SIGTERM, signal.SIGINT: 130}


def ignoring():
    """As a background job of a non-interactive shell starts: SIGINT (and here HUP and TERM too) ignored."""
    for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, signal.SIG_IGN)


def start(tmp_path, how, inherited="default"):
    script = tmp_path / "run.py"
    script.write_text(RUN)
    proc = subprocess.Popen([sys.executable, str(script), str(REPO / "src"), str(tmp_path), how],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                            preexec_fn=ignoring if inherited == "ignored" else None)
    for _ in range(300):
        if (tmp_path / "ready").exists():
            return proc
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    proc.kill()
    raise AssertionError(proc.communicate()[1].decode())


def stamp(path: Path) -> float:
    return float(path.read_text().split()[0])


@pytest.mark.parametrize("inherited", ["default", "ignored"])
@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=["HUP", "INT", "TERM"])
@pytest.mark.parametrize("how", ["sleep", "subprocess", "select", "loop"])
def test_a_signal_starts_the_exit_hooks_within_5_s_whatever_the_stage_does(tmp_path, sig, how, inherited):
    """PLG-41: no step holds the signal up (a hook asleep, one waiting for a command or a pipe, one
    busy), whatever the run inherited (a background job of a shell has SIGINT ignored: runs.py's
    take_signals acts on it all the same); PLG-42: the process ends once the last exit hook has
    returned, with the signal's status."""
    proc = start(tmp_path, how, inherited)
    try:
        sent = time.time()
        os.kill(proc.pid, sig)
        code = proc.wait(timeout=10)
        ended = time.time()
        assert code == CODE[sig], proc.stderr.read().decode()
        exited = stamp(tmp_path / "exited")
        assert exited - sent < 5 and ended - exited < 5
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=["HUP", "INT", "TERM"])
def test_a_signal_while_the_exit_hooks_run_lets_every_one_of_them_run_then_ends_the_process(tmp_path, sig):
    proc = start(tmp_path, "exit-hook")
    try:
        os.kill(proc.pid, sig)
        code = proc.wait(timeout=10)
        ended = time.time()
        assert code == CODE[sig], proc.stderr.read().decode()
        assert (tmp_path / "first").exists() and (tmp_path / "exited").exists()
        assert not (tmp_path / "after").exists()
        assert ended - stamp(tmp_path / "exited") < 5
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def test_the_process_ends_once_its_run_is_done_whatever_its_hooks_left_behind(tmp_path):
    """PLG-42: what a hook leaves running (a refresher thread, a child process) does not keep the
    run's process alive."""
    script = tmp_path / "run.py"
    script.write_text(textwrap.dedent(f"""
        import subprocess, sys, threading, time
        sys.path.insert(0, {str(REPO / "src")!r})
        from interfaces.driver.host.stage import Stage
        stage = Stage({{}})
        threading.Thread(target=time.sleep, args=(600,), daemon=True).start()
        subprocess.Popen(["sleep", "600"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        stage.finish()
    """))
    began = time.time()
    done = subprocess.run([sys.executable, str(script)], timeout=30)
    assert done.returncode == 0 and time.time() - began < 5


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM], ids=["HUP", "INT", "TERM"])
def test_a_signal_as_finish_begins_still_runs_every_exit_hook_then_acts(monkeypatch, sig):
    """PLG-41, review of #344: a signal that comes as finish() begins, before it holds signals,
    neither leaves it before any exit hook ran nor keeps a later finish() from running them: they
    all run, then the signal goes on, once."""
    from interfaces.driver.host import runs
    previous = {s: signal.getsignal(s) for s in stage.ENDING}
    runs.take_signals()
    real, entered = stage.signals_deferred, []

    def early():  # the signal lands just before the deferral is in place, the first time
        entered.append(1)
        if len(entered) == 1:
            signal.raise_signal(sig)
        return real()
    monkeypatch.setattr(stage, "signals_deferred", early)
    ran = []
    s = stage.Stage({})
    h = Helpers(s.spec, "Plugin 'p'", {})
    h.on_exit(lambda: ran.append("first"))
    h.on_exit(lambda: ran.append("second"))
    try:
        with pytest.raises(KeyboardInterrupt if sig == signal.SIGINT else SystemExit) as raised:
            s.finish()
        assert ran == ["first", "second"] and len(entered) == 2
        assert sig == signal.SIGINT or raised.value.code == 128 + sig
        s.finish()  # done: nothing runs twice
        assert ran == ["first", "second"]
    finally:
        for each, handler in previous.items():
            signal.signal(each, handler)
