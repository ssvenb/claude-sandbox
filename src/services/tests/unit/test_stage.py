"""src/services/sandbox/host/stage.py: a host stage's bash process, its report and the Python it asks
for (callbacks), around a stand-in for the script the driver interface names, sourced with spec.sh."""
import fcntl
import os
import signal
import struct
import sys
import termios
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO

from services.sandbox.host import stage


@pytest.fixture
def script(tmp_path):
    """A stage script made of a bash snippet, sourced with spec.sh's helpers; it reports with
    `report_list <file> <item>…` and `stage_reported`. `script.run(*args, callbacks=…, env=…)` starts it as a
    Stage, with `env` beside PATH."""
    path = tmp_path / "stage.sh"

    def use(body):
        path.write_text(f'set -euo pipefail\n. "{REPO}/src/services/sandbox/host/spec.sh"\n'
                        'report_list() { f=$1; shift; printf "%s\\0" "$@" >"$SANDBOX_STAGE_REPORT/$f"; }\n' + body)
    use.run = lambda *args, callbacks=None, env=None: stage.Stage(path, *args, env={"PATH": os.environ["PATH"], **(env or {})},
                                                                  callbacks=callbacks)
    return use


def test_the_stages_python_is_this_one(tmp_path):
    assert stage.with_python({"PATH": "/bin", "X": "1"}) == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1"}
    assert stage.with_python({})["PATH"] == str(Path(sys.executable).parent)


def test_a_host_stage_reports_its_spec_and_build_args_and_its_environment(script):
    script('report_list spec "env:A=a b" mount:rw:/y:/x\n: >"$SANDBOX_STAGE_REPORT/build"\n'
           'printf "K=v=w\\0_=bash\\0SHLVL=1\\0PWD=/\\0OLDPWD=/\\0noequals\\0" >"$SANDBOX_STAGE_REPORT/env"\n'
           'stage_reported\nstage_serve\n')
    s = script.run("host")
    assert (s.report.spec, s.report.build, s.report.env) == (["env:A=a b", "mount:rw:/y:/x"], [], {"K": "v=w"})
    assert s.finish() == 0


def test_what_a_stage_says_goes_where_its_caller_wants_it(script, tmp_path):
    out, err = open(tmp_path / "out", "w+b"), open(tmp_path / "err", "w+b")
    script("echo said\necho '❌ no token' >&2\nexit 1\n")
    with pytest.raises(stage.StageFailed):
        stage.Stage(tmp_path / "stage.sh", "host", env={"PATH": os.environ["PATH"]}, stdout=out, stderr=err)
    assert (tmp_path / "out").read_text() == "said\n" and (tmp_path / "err").read_text() == "❌ no token\n"


def test_the_stage_gets_its_mode_and_arguments_and_lasts_until_finish(script, tmp_path):
    seen, gone = tmp_path / "seen", tmp_path / "gone"
    script(f'echo "$*" >"{seen}"\non_exit "echo bye >{gone}"\nstage_reported\nstage_serve\nexit 4\n')
    s = script.run("web-action", "p", "act", "x y")
    assert seen.read_text() == "web-action p act x y\n"
    time.sleep(0.2)
    assert not gone.exists()
    assert s.finish() == 4 and gone.exists()
    assert s.finish() == 4  # let go already


@pytest.mark.parametrize("body, code", [("echo nope >&2\nexit 3\n", 3), ("exit 0\n", 1),
                                        ('printf "2\\0ok" >&"$SANDBOX_STAGE_REPORT_FD"\n', 1)])
def test_a_stage_that_ends_without_reporting_fails_with_its_status(script, body, code):
    script(body)
    with pytest.raises(stage.StageFailed) as e:
        script.run("host")
    assert e.value.code == code and str(e.value) == ""


def test_what_the_stage_leaves_running_does_not_hold_it_up(script):
    """A proxy or the refresher keeps the pipes open: the report is a record, and a stage that dies
    without it is noticed all the same."""
    script('sleep 5 &\nstage_reported\n')
    started = time.monotonic()
    script.run("web-action").finish()
    script('sleep 5 &\nexit 2\n')
    with pytest.raises(stage.StageFailed) as e:
        script.run("host")
    assert e.value.code == 2 and time.monotonic() - started < 4


# --- what the stage asks of this side, and this side of it ----------------------------------------

def test_a_callback_runs_here_and_what_it_asks_runs_in_the_stages_shell(script, tmp_path):
    """The Python a stage asks for runs in this process, its arguments the stage's; what it asks of
    the stage (call, get, out) runs in the stage's one shell, values of any kind kept whole."""
    seen = []

    def host(s, *args):
        seen.append((os.getpid(), args))
        s.call("pass_value", "V", "a b\nc")
        s.call("pass_build_arg", "B", 1)
        seen.append((s.get("SANDBOX_SPEC"), s.get("ONE"), s.get("UNSET"), s.out("lines")))
        return ["answer", ""]
    script('ONE="x y"\nlines() { printf "a\\n\\nb\\n"; }\nstage_callback host one "two three"\n'
           'echo "${STAGE_RETURNED[*]}" >"$SANDBOX_STAGE_REPORT/answer"\nstage_report_spec\nstage_reported\n')
    s = script.run("host", callbacks={"host": host})
    assert seen == [(os.getpid(), ("one", "two three")), (["env:V=a b\nc"], ["x y"], [], ["a", "", "b"])]
    assert s.report.spec == ["env:V=a b\nc"] and s.report.build == ["--build-arg", "B=1"]
    assert s.report.files["answer"] == b"ok answer \n"
    s.finish()


def test_what_a_callback_raises_stops_the_stage_with_its_message(script, tmp_path, capfd):
    after = tmp_path / "after"

    def host(_s):
        raise ValueError("no key for x")
    script(f'stage_callback host\necho reached >{after}\nstage_reported\n')
    with pytest.raises(stage.StageFailed) as e:
        script.run("host", callbacks={"host": host})
    assert e.value.code == 1 and "❌ no key for x" in capfd.readouterr().err and not after.exists()


def test_a_helper_refusing_in_a_callback_stops_the_stage_which_said_why(script, capfd):
    """A refusal in the stage's shell (die) ends it there: the callback that asked is told so."""
    caught = []

    def host(s):
        try:
            s.call("pass_feature", "privileged")
        except stage.StageFailed as e:
            caught.append(e.code)
            raise
    script('stage_callback host\nstage_reported\n')
    with pytest.raises(stage.StageFailed) as e:
        script.run("host", callbacks={"host": host})
    assert caught == [1] and e.value.code == 1
    assert "wants the feature 'privileged'" in capfd.readouterr().err


def test_the_stage_asks_only_for_its_shells_functions_and_variables(script, capfd):
    script('stage_callback host\nstage_reported\n')
    for ask, message in ((lambda s: s.call("printf", "x"), "stage.py asked for 'printf', which is not a shell function."),
                         (lambda s: s.get("A-B"), "stage.py asked for the variable 'A-B'.")):
        with pytest.raises(stage.StageFailed):
            script.run("host", callbacks={"host": ask})
        assert message in capfd.readouterr().err
    with pytest.raises(stage.StageFailed):
        script.run("host", callbacks={})
    assert "callback 'host', which there is none of" in capfd.readouterr().err


def test_hooks_registered_here_run_in_order_with_the_shells_own(script, tmp_path):
    """after_host_stages and on_exit, whichever side registered what: one order, the registrations'."""
    log = tmp_path / "log"

    def note(text):
        return lambda: log.open("a").write(text + "\n")

    def host(s):
        s.call("stage_callback_hook", "after", s.callback(note("py-after")))
        s.call("stage_callback_hook", "exit", s.callback(note("py-exit"), exit=True))
    script(f'sh_after() {{ echo sh-after >>{log}; }}\nafter_host_stages sh_after\non_exit "echo sh-exit-1 >>{log}"\n'
           f'stage_callback host\nafter_host_stages sh_after\non_exit "echo sh-exit-2 >>{log}"\n'
           'stage_run_after_host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": host})
    assert log.read_text() == "sh-after\npy-after\nsh-after\n"
    assert s.finish() == 0
    assert log.read_text().splitlines()[3:] == ["sh-exit-1", "py-exit", "sh-exit-2"]


def test_a_failing_after_hook_stops_the_stage_and_the_exit_hooks_still_run(script, tmp_path, capfd):
    log = tmp_path / "log"

    def boom():
        raise RuntimeError("could not settle")

    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(lambda: log.write_text("py-exit\n"), exit=True))
        s.call("stage_callback_hook", "after", s.callback(boom))
    script('stage_callback host\nstage_run_after_host\nstage_reported\nstage_serve\n')
    with pytest.raises(stage.StageFailed):
        script.run("host", callbacks={"host": host})
    assert "❌ could not settle" in capfd.readouterr().err and log.read_text() == "py-exit\n"


def test_an_exit_hook_of_this_side_runs_even_where_the_stage_was_killed(script, tmp_path):
    log = tmp_path / "log"

    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(lambda: log.write_text("tidied\n"), exit=True))
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": host})
    os.kill(s.proc.pid, signal.SIGKILL)
    s.proc.wait()
    assert s.finish() == -9 and log.read_text() == "tidied\n"


def test_a_stage_ending_on_a_signal_runs_this_sides_exit_hooks_on_its_way(script, tmp_path, signals_heard):
    """A hang-up reaches the stage too (the web UI's to a session's process group): its exit hooks
    start by themselves, this side's among them, and finish() waits for them."""
    log = tmp_path / "log"

    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(lambda: log.write_text("py-exit\n"), exit=True))
        s.call("on_exit", f"echo sh-exit >>{log}")
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": host})
    os.kill(s.proc.pid, signal.SIGHUP)
    s.finish()
    assert log.read_text() == "py-exit\nsh-exit\n"


@pytest.fixture
def watchdog():
    """Fails a test that would hang, rather than hanging the suite."""
    def expire(*_):
        raise TimeoutError("the stage never ended")
    old = signal.signal(signal.SIGALRM, expire)
    signal.alarm(10)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, old)


ENDING = [signal.SIGHUP, signal.SIGINT, signal.SIGTERM]


@pytest.fixture
def signals_heard():
    """The signals that end a stage reach the stages started here even where this process ignores
    them by inheritance (`pytest &` from a script ignores SIGINT, `nohup` SIGHUP), which a stage would
    inherit and could not trap: a handler of this process's, unlike an ignored signal, is not."""
    ignored = [sig for sig in ENDING if signal.getsignal(sig) is signal.SIG_IGN]
    for sig in ignored:
        signal.signal(sig, lambda *_: None)
    yield
    for sig in ignored:
        signal.signal(sig, signal.SIG_IGN)


def _until(done, what):
    """Waits for `done()`, failing after a deadline: what the next step of a test depends on."""
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, f"never: {what}"
        time.sleep(0.01)


def _signal_mid_record(s, sig):
    """Has the stage `s` read part of a record of this side's (a field short), wait for the rest
    (blocked in its `read`), and be delivered `sig` meanwhile."""
    def unread():
        return struct.unpack("i", fcntl.ioctl(s._out, termios.FIONREAD, b"\0" * 4))[0]

    def waiting():  # asleep: in its `read`, all it does in the middle of a record (no command, no fork)
        return Path(f"/proc/{s.proc.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "S"

    def pending():
        status = Path(f"/proc/{s.proc.pid}/status").read_text().splitlines()
        return any(int(line.split()[1], 16) >> (sig - 1) & 1 for line in status if line.startswith(("SigPnd", "ShdPnd")))
    os.write(s._out, b"2\0get\0")
    _until(lambda: unread() == 0 and waiting(), "the stage read part of the record and waits for the rest")
    os.kill(s.proc.pid, sig)
    _until(lambda: not pending(), "the stage got the signal")


def _hooks(log, *more):
    """A host callback registering an exit hook on each side (this side's first), then `more`."""
    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(lambda: log.open("a").write("py-exit\n"), exit=True))
        for hook in (f"echo sh-exit >>{log}", *more):
            s.call("on_exit", hook)
    return host


@pytest.mark.parametrize("env", [{}, {"POSIXLY_CORRECT": "1"}], ids=["bash", "posix"])
@pytest.mark.parametrize("sig", ENDING)
def test_a_signal_in_the_middle_of_a_record_waits_for_its_end_and_the_exit_hooks_all_run(
        script, tmp_path, sig, env, signals_heard, watchdog):
    """Regression (#332): a signal that came while the stage had read part of a record of this
    side's (stage.py writing `finish` as the signal came) started the exit hooks there, which took
    what was left of the record for the next one ("stage.py sent a record of '' fields") and died
    of it: the shell's exit hooks never ran. Forced here: part of a record read, the signal
    delivered, only then the rest. In POSIX mode (the user's POSIXLY_CORRECT) too, where a trapped
    signal ends a `read`."""
    log = tmp_path / "log"
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log)}, env=env)
    _signal_mid_record(s, sig)
    os.write(s._out, b"STAGE_REQUESTS\0")
    with pytest.raises(stage.StageFailed):  # it ends on the signal rather than answer
        s._serve()
    assert s.finish() == -sig
    assert log.read_text() == "py-exit\nsh-exit\n"


def _stage_py_gone(s):
    """stage.py's end of the pipe it writes the stage on closed, as when it dies (finish() writes on
    /dev/null instead)."""
    os.close(s._out)
    s._out = os.open(os.devnull, os.O_WRONLY)


@pytest.mark.parametrize("sig", ENDING)
def test_a_signal_waiting_for_the_rest_of_a_record_acts_once_stage_py_is_gone(script, tmp_path, sig, signals_heard, watchdog):
    """stage.py gone in the middle of a record: the signal acts then, the stage's exit hooks run
    (this side's left to finish()) and it dies of it."""
    log = tmp_path / "log"
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log)})
    _signal_mid_record(s, sig)
    _stage_py_gone(s)
    assert s.proc.wait() == -sig and log.read_text() == "sh-exit\n"
    assert s.finish() == -sig and log.read_text() == "sh-exit\npy-exit\n"


def test_a_signal_once_stage_py_is_gone_in_the_middle_of_a_record_is_not_held_up(script, tmp_path, signals_heard, watchdog):
    """After that, a signal is not kept waiting for the end of a record that never comes: one in an
    exit hook that hangs ends the stage."""
    log = tmp_path / "log"
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log, f"echo stuck >>{log}; while :; do sleep 0.01; done")})
    _signal_mid_record(s, signal.SIGHUP)
    _stage_py_gone(s)
    _until(lambda: log.exists() and log.read_text() == "sh-exit\nstuck\n", "the stage's exit hooks hang")
    os.kill(s.proc.pid, signal.SIGTERM)
    assert s.proc.wait() == -signal.SIGTERM
    s.finish()


def test_the_rest_of_a_record_a_signal_waits_for_may_come_in_pieces(script, tmp_path, signals_heard, watchdog):
    """The stage reads the rest of a record in timed slices (#339): a field that comes in two parts,
    with a pause longer than a slice between them, is still taken whole, what came before the pause
    kept (its answer says so), and so before a signal acts."""
    log = tmp_path / "log"
    script('stage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log)})
    os.write(s._out, b"2\0get\0STAGE_")
    time.sleep(0.8)
    os.write(s._out, b"REQUESTS\0")
    assert s._serve() == ["1"]
    _signal_mid_record(s, signal.SIGHUP)
    os.write(s._out, b"STAGE_")
    time.sleep(0.8)
    os.write(s._out, b"REQUESTS\0")
    with pytest.raises(stage.StageFailed):
        s._serve()
    assert s.finish() == -signal.SIGHUP
    assert log.read_text() == "py-exit\nsh-exit\n"


@pytest.mark.parametrize("sig", ENDING)
def test_a_signal_waits_no_longer_than_its_bound_for_a_rest_that_never_comes(script, tmp_path, sig, signals_heard, watchdog):
    """Regression (#339): a signal waited for the rest of a record with no time limit. stage.py alive
    and not sending it (it stopped writing it, and waits for the stage), the stage waited too, and
    only SIGKILL ended it. Now the signal acts after STAGE_SIGNAL_WAIT, the stage takes stage.py
    for gone (this side's exit hooks left to finish()) and dies of it."""
    log = tmp_path / "log"
    script('STAGE_SIGNAL_WAIT=1\nstage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log)})
    try:
        _signal_mid_record(s, sig)
        signalled = time.monotonic()
        assert s.proc.wait() == -sig and log.read_text() == "sh-exit\n"
        assert time.monotonic() - signalled >= 0.9  # it did wait for the rest, as long as it may
    finally:
        s.proc.kill()
    assert s.finish() == -sig and log.read_text() == "sh-exit\npy-exit\n"


def test_stage_py_interrupted_in_the_middle_of_a_record_lets_a_signal_end_the_stage(script, tmp_path, signals_heard, watchdog):
    """Regression (#339): stage.py interrupted (Ctrl-C) while it wrote a record larger than the pipe
    holds left it half-written, then waited on the stage (finish()) while the stage, a signal of its
    own deferred, waited for the rest. Now stage.py lets the stage go (its end of the pipe closed):
    the signal acts at once, not after STAGE_SIGNAL_WAIT (out of reach here), and what is asked of
    the stage afterwards fails as for a stage gone. Forced: the stage stopped once it has read part of
    the record, its signal sent meanwhile, stage.py interrupted with the pipe full."""
    log = tmp_path / "log"
    script('STAGE_SIGNAL_WAIT=3600\nnoop() { :; }\nstage_callback host\nstage_reported\nstage_serve\n')
    s = script.run("host", callbacks={"host": _hooks(log)})
    pid = s.proc.pid

    def read_so_far():
        return int(next(line for line in Path(f"/proc/{pid}/io").read_text().splitlines() if line.startswith("rchar:")).split()[1])

    def unread():
        return struct.unpack("i", fcntl.ioctl(s._out, termios.FIONREAD, b"\0" * 4))[0]
    def state(proc):
        return Path(f"{proc}/stat").read_text().rsplit(")", 1)[1].split()[0]
    before = read_so_far()
    main, main_tid = threading.get_ident(), threading.get_native_id()

    def interrupt():
        _until(lambda: read_so_far() > before + 1000, "the stage read part of the record")
        os.kill(pid, signal.SIGSTOP)
        _until(lambda: state(f"/proc/{pid}") == "T", "the stage stopped")
        _until(lambda: unread() > 0 and state(f"/proc/self/task/{main_tid}") == "S", "stage.py waits for room in the pipe")
        os.kill(pid, signal.SIGHUP)
        signal.pthread_kill(main, signal.SIGUSR1)

    def ctrl_c(*_):
        raise KeyboardInterrupt
    old = signal.signal(signal.SIGUSR1, ctrl_c)
    interrupter = threading.Thread(target=interrupt)
    interrupter.start()
    try:
        with pytest.raises(KeyboardInterrupt):
            s.call("noop", "x" * (8 << 20), "1", "2", "3")
        interrupter.join()
        os.kill(pid, signal.SIGCONT)
        with pytest.raises(stage.StageFailed):
            s.get("STAGE_REQUESTS")
        assert s.finish() == -signal.SIGHUP
    finally:
        interrupter.join()  # not to signal this process once its handler is gone
        signal.signal(signal.SIGUSR1, old)
        s.proc.kill()
    assert log.read_text() == "sh-exit\npy-exit\n"


def test_stage_py_interrupted_before_a_record_went_out_goes_on_with_the_stage(script, monkeypatch, watchdog):
    """Nothing of the record went out: the stage is not cut off, and is asked what follows as before."""
    real = os.write

    def interrupted(fd, data):
        monkeypatch.setattr(stage.os, "write", real)
        raise KeyboardInterrupt
    script('X=1\nstage_reported\nstage_serve\n')
    s = script.run("host")
    monkeypatch.setattr(stage.os, "write", interrupted)
    with pytest.raises(KeyboardInterrupt):
        s.call("pass_value", "A", "1")
    assert s.get("X") == ["1"] and s.finish() == 0


def test_a_callback_interrupted_while_the_stage_runs_its_exit_hooks_is_answered_and_the_stage_ends(script, tmp_path, watchdog):
    """Regression: an exit hook of this side interrupted (Ctrl-C) went unanswered, and finish() then
    waited for a stage that was waiting for the answer."""
    log = tmp_path / "log"

    def interrupted():
        raise KeyboardInterrupt

    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(interrupted, exit=True))
        s.call("on_exit", f"echo sh-exit >>{log}")
    script('stage_callback host\ndie stop\n')
    with pytest.raises(KeyboardInterrupt):
        script.run("host", callbacks={"host": host})
    assert log.read_text() == "sh-exit\n"  # the others ran


def test_an_exit_hook_failing_here_is_said_and_the_others_run(script, tmp_path, capfd):
    log = tmp_path / "log"

    def broken():
        raise RuntimeError("cannot tidy")

    def host(s):
        s.call("stage_callback_hook", "exit", s.callback(broken, exit=True))
        s.call("on_exit", f"echo sh-exit >>{log}")
    script('stage_callback host\nstage_reported\nstage_serve\n')
    assert script.run("host", callbacks={"host": host}).finish() == 0
    assert log.read_text() == "sh-exit\n" and "⚠️  cannot tidy" in capfd.readouterr().err


def test_a_value_larger_than_a_pipe_holds_is_handed_whole(script):
    big = "x" * 300_000

    def host(s):
        s.call("pass_value", "BIG", big)
    script('stage_callback host\nstage_report_spec\nstage_reported\n')
    assert script.run("host", callbacks={"host": host}).report.spec == [f"env:BIG={big}"]


def test_a_record_of_more_fields_than_one_digit_counts_is_taken_whole(script):
    """The stage reads a record's count a byte, then the rest (#332): both make the count."""
    args = [str(i) for i in range(12)]

    def host(s):
        assert s.out("each", *args) == args
    script('each() { printf "%s\\n" "$@"; }\nstage_callback host\nstage_reported\n')
    script.run("host", callbacks={"host": host}).finish()


@pytest.mark.parametrize("function", ['refuses() { echo partial; die "no siblings here"; }',
                                      'refuses() { false; echo "after a failure"; }'])
def test_a_refusal_in_what_out_runs_stops_the_stage_as_calls_does(script, tmp_path, function):
    """`out` runs the function in a subshell: what it refuses, or a command of it that fails, is not
    answered as though it had printed its lines."""
    reached, said = tmp_path / "reached", []

    def host(s):
        said.append(s.out("refuses"))
    script(f'{function}\nstage_callback host\necho yes >{reached}\nstage_reported\n')
    with pytest.raises(stage.StageFailed) as e:
        script.run("host", callbacks={"host": host})
    assert e.value.code == 1 and said == [] and not reached.exists()


def test_a_failed_answer_while_the_exit_hooks_run_is_said_and_the_others_run(script, tmp_path, capfd):
    log = tmp_path / "log"

    def broken(_s):
        raise RuntimeError("cannot tidy")
    script(f'on_exit "stage_callback broken"\non_exit "echo sh-exit >>{log}"\nstage_reported\nstage_serve\n')
    assert script.run("host", callbacks={"broken": broken}).finish() == 0
    assert log.read_text() == "sh-exit\n" and "⚠️  cannot tidy" in capfd.readouterr().err


def test_a_finished_stage_is_asked_nothing_on_the_pipes_it_closed(script, tmp_path):
    """Their fd numbers may be a file's by then (an exit hook's): what is asked of a stage let go
    fails as a stage gone, and nothing is written there or read from it."""
    script('stage_reported\nstage_serve\n')
    s = script.run("host")
    s.finish()
    files = [open(tmp_path / f"f{i}", "w+b") for i in range(4)]  # noqa: SIM115  the lowest fds free
    try:
        for ask in (lambda: s.call("pass_value", "A", "1"), lambda: s.get("A"), lambda: s.out("spec_owner")):
            with pytest.raises(stage.StageFailed):
                ask()
        for f in files:
            f.seek(0)
            assert f.read() == b""
    finally:
        for f in files:
            f.close()
