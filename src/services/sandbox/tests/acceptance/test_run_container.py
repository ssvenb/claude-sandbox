"""Acceptance tests of a run's image and its agent's container (REQUIREMENTS.md › Services › The sandbox service: SBX-03, SBX-10, SBX-31), for part
4.2 of stage 4: the sandbox service builds the one and starts the other, and the run's process has the container's terminal or pipes from it, also across
a restart of the service. In runs end to end on a real Docker, Engine 28.0 or later (contained.py), since how a container's two outputs are kept and
joined again is an engine's to show (RTM-16).

What goes over the wire, the stream `run_container` (ARCHITECTURE.md, Asking for the run's container), is seen in one test, which takes the place of the run's process; the
others see the run's process alone."""
import base64
import os
import pty
import signal
import statistics
import threading
import time

import pytest

from support.harness import load

from acceptance import real_docker
from acceptance.services import SANDBOX, STATE, Hold, StandIn, address_of, greeted, needs_services, token, until

contained = load("src/services/sandbox/tests/acceptance/contained.py")
flooded, START, SECRET = contained.flooded, contained.START, contained.SECRET
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


@pytest.fixture
def runs(cred):
    real_docker.needed()
    needs_services(cred.copy.root)
    made = contained.Contained(cred)
    yield made
    made.close()


# --- SBX-03 --------------------------------------------------------------------------------------------------------------

def test_SBX_03_the_sandbox_service_builds_the_image_and_hands_on_what_the_build_prints_as_it_prints_it(runs):
    """SBX-03: the build's `docker` is started by the sandbox service's daemon, not by the run's process, which writes what the build prints as it comes: a
    step's first line well before the one it prints 4 s later; then the container runs, started by the service too, with what the hooks passed."""
    word = f"step-{os.urandom(4).hex()}"
    runs.recipe(f"RUN echo first-$((40 + 2))-{word}; sleep 4; echo second-$((40 + 2))-{word}")
    run = runs.start().up()
    chain = [int(p) for p in (runs.tmp / "built-by").read_text().split()]
    assert runs.service.proc.pid in chain and run.proc.pid not in chain, \
        f"SBX-03: the image is built under {chain}: the service is {runs.service.proc.pid}, the run's process {run.proc.pid}"
    said = {}
    for which in ("first", "second"):
        came = [t for s in run.streams.values() for t, part in s.parts if f"{which}-42-{word}".encode() in part]
        assert came, f"SBX-03: what the build printed ({which}) is not on the run's output:\n{run.said()}"
        said[which] = min(came)
    assert said["second"] - said["first"] > 2, f"SBX-03: the build's output came {said['second'] - said['first']:.1f} s apart, not as it was printed"
    assert run.heard()["token"] == SECRET, "SBX-03: the container has not what the hooks passed"
    run.through_the_service()
    run.does(exit=0)
    assert run.ends() == 0, run.said()


# --- SBX-10 --------------------------------------------------------------------------------------------------------------

def test_SBX_10_on_pipes_each_output_the_input_and_the_exit_status_go_through_as_they_are(runs):
    """SBX-10: what the container prints on its standard output and error comes on the run's process's own, each on its own, byte for byte (bytes that are
    no text, 300 KiB at once, a piece without a newline within its 5 s); what comes on the process's standard input reaches the container; its exit
    status is the run's."""
    run = runs.start().up()
    run.through_the_service()
    odd = bytes(range(256)) * 1200
    run.does(out=odd)
    run.does(err=b"an error\n")
    run.does(out=b"a prompt> ")
    run.does(err=b"and a piece")
    run.prints(odd + b"a prompt> ", b"an error\nand a piece", within=10)
    typed = b"typed \xff\x00 and more\n" * 500
    run.proc.stdin.write(typed)
    run.proc.stdin.flush()
    assert until(lambda: run.heard()["in"] == typed, 20, 0.05), f"SBX-10: the container got {len(run.heard()['in'])} of {len(typed)} bytes typed"
    run.does(exit=7)
    assert run.ends() == 7, f"SBX-10: the container ended with 7:\n{run.said()}"
    run.prints(odd + b"a prompt> ", b"an error\nand a piece", within=1)


def test_SBX_10_a_terminal_and_its_size_are_the_containers(runs):
    """SBX-10: started on a terminal, the container has one too, of that size, and hears of each new size; what is typed goes to it as it is (Ctrl-C among it),
    and what it prints comes to the terminal."""
    ours, theirs = pty.openpty()
    contained.sized(ours, 33, 101)
    shown = contained.Reading(ours)
    try:
        run = runs.start(terminal=theirs).up()
        assert real_docker.container(run.name)["Config"]["Tty"] is True
        run.through_the_service()
        assert until(lambda: [33, 101] in run.heard()["sizes"], 20, 0.05), f"SBX-10: the container's terminal is {run.heard()['sizes']}, not 33 by 101"
        contained.sized(ours, 40, 120)
        os.killpg(run.proc.pid, signal.SIGWINCH)
        assert until(lambda: run.heard()["sizes"][-1:] == [[40, 120]], 20, 0.05), f"SBX-10: a new size does not reach it: {run.heard()['sizes']}"
        os.write(ours, b"ab\x03\x1b[A")
        assert until(lambda: run.heard()["in"] == b"ab\x03\x1b[A", 20, 0.05), f"SBX-10: typed, the container got {run.heard()['in']!r}"
        run.does(out=b"\x1b[1mbold\x1b[0m> ")
        assert until(lambda: b"\x1b[1mbold\x1b[0m> " in shown.data, 10, 0.05), f"SBX-10: not on the terminal: {shown.data[-200:]!r}"
        run.does(exit=3)
        assert until(lambda: run.proc.poll() is not None, 60) and run.proc.returncode == 3, run.proc.returncode
    finally:
        shown.over.set()
        shown.join(5)
        os.close(ours)
        os.close(theirs)


class Asking:
    """The test in the place of the run's process: the stream `run_container` of the run `run` (its id on the services), `start` the bytes it has of each output: `.events` what
    came, `.bytes(which)` an output's, `.over` once the stream has ended; `.say(…)` a line."""

    def __init__(self, home, run: str, start: dict):
        self.wire = greeted(address_of(home, SANDBOX[1]), token(home, "driver"))
        self.first = self.wire.call("run_container", {"run": run, "tty": False, "start": start})
        self.wire.sock.settimeout(None)
        self.events, self.over = [], threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while (said := self.wire.recv()) is not None and "end" not in said:
                self.events.append(said["event"])
        except (OSError, ValueError, KeyError, AssertionError):
            pass
        self.over.set()

    def bytes(self, which: str) -> bytes:
        return b"".join(base64.b64decode(e[which]) for e in list(self.events) if which in e)

    def say(self, **line) -> None:
        self.wire.send(line)


def test_SBX_10_SBX_31_what_goes_over_the_stream_run_container(runs):
    """SBX-03, SBX-10, SBX-31: the run's process stopped (SIGSTOP) and the sandbox service started again, the test holds the run and asks for its container in its place: `{"ok": {"name"}}`,
    then `started`, no build and no second container, and each output from the byte on that `start` names; `{"in"}` reaches the container, `{"signal"}` too; asked again from
    another byte, it goes on from there; the container ended, `{"exit": <status>}` comes last, and the stream ends."""
    run = runs.start().up()
    run.does(out=b"one two\n")
    run.does(err=b"uno\n")
    run.prints(b"one two\n", b"uno\n", within=15)
    home = runs.cred.sb.home
    [of] = {p.name for p in (home / STATE / "sessions/runs").glob(f"{run.id}-*")}
    os.kill(run.proc.pid, signal.SIGSTOP)
    runs.killed()
    runs.service.start()
    hold, asked = Hold(home, of, SANDBOX[1]).ok(), []
    try:
        for start in ({"out": 0, "err": 0}, {"out": len(START) + 4, "err": len(START)}):
            asked.append(Asking(home, of, start))
            one = asked[-1]
            assert one.first == {"ok": {"name": run.name}}, f"SBX-03: run_container answers {one.first}"
            out, err = (START + b"one two\n")[start["out"]:], (START + b"uno\n")[start["err"]:]
            assert until(lambda: len(one.bytes("out")) >= len(out) and len(one.bytes("err")) >= len(err), 15, 0.05), f"SBX-10: {one.events}"
            assert (one.bytes("out"), one.bytes("err")) == (out, err), "SBX-10: not each output from the byte asked for on"
            assert one.events[0] == {"started": True} and not [e for e in one.events if "build" in e], f"SBX-31: {one.events[:3]}"
            if start["out"] == 0:
                one.wire.close()
        assert len(real_docker.docker("ps", "--all", "--quiet", "--filter", f"name={run.name}").split()) == 1, "SBX-31: a second container"
        one.say(**{"in": base64.b64encode(b"typed \xff\n").decode()})
        assert until(lambda: run.heard()["in"] == b"typed \xff\n", 15, 0.05), f"SBX-10: the container got {run.heard()['in']!r}"
        one.say(signal=int(signal.SIGQUIT))
        assert until(lambda: run.heard()["signals"] == ["SIGQUIT"], 15, 0.05), f"SBX-10: the container got {run.heard()['signals']}"
        run.does(exit=6)
        assert one.over.wait(30), f"SBX-10: the container ended, the stream goes on: {one.events[-2:]}"
        assert one.events[-1] == {"exit": 6}, f"SBX-10: {one.events[-2:]}"
    finally:
        for one in asked:
            one.wire.close()
        hold.let_go()


@pytest.mark.parametrize("sig", ["SIGHUP", "SIGINT", "SIGTERM", "SIGQUIT"])
def test_SBX_10_a_signal_to_the_runs_process_alone_reaches_the_container(runs, sig):
    """SBX-10: the run's process alone (not its process group) is sent the signal: the container's program gets the same one."""
    run = runs.start().up()
    # Only what the run's process shows says that it knows of the container, whose own word (up()) may come before the service's to it.
    assert until(lambda: all(START in run.streams[which].data for which in ("out", "err")), 20, 0.02), f"SBX-10: the container's first output is not shown:\n{run.said()}"
    run.through_the_service()
    os.kill(run.proc.pid, getattr(signal, sig))
    assert until(lambda: run.heard()["signals"], 10, 0.02), f"SBX-10: {sig} did not reach the container"
    assert run.heard()["signals"][0] == sig, f"SBX-10: {sig} reached it as {run.heard()['signals']}"


@pytest.mark.parametrize("how", ["killed", "stopped"])
def test_SBX_10_nothing_the_container_prints_is_lost_or_doubled_where_the_service_goes(runs, how):
    """SBX-10, RTM-16: the sandbox service is killed (or stopped, as an update does) while a piece without a newline is pending on each output, shown already;
    the container prints on meanwhile, on both, more of those pieces and whole lines; the service started again, the run's process goes on from the byte
    it had reached in each: every byte of each output is there once, in its order. Then the service goes twice more while the container prints on both without a
    pause. It is one container throughout, and the run ends with its status, warning of nothing."""
    run = runs.start().up()
    run.does(out=b"one\npending-out")
    run.does(err=b"uno\npending-err")
    out, err = b"one\npending-out", b"uno\npending-err"
    run.prints(out, err, within=15)

    def gone():
        runs.killed() if how == "killed" else runs.service.stop()
    gone()
    more = [("out", b"-more"), ("err", b"-mas"), ("err", b"\n" + b"E" * 70_000 + b"\n"), ("out", b"-and\n" + b"O" * 90_000 + b"\nnext-out"), ("err", b"next-err")]
    for which, data in more:
        run.does(**{which: data})
    time.sleep(1)
    assert run.out == out and run.err == err, "SBX-10: what the container prints comes with the sandbox service away: it does not come from the service"
    assert run.proc.poll() is None, f"SBX-10: the run ended with the service:\n{run.said()}"
    runs.service.start()
    run.does(out=b"!\n")
    run.does(err=b"?\n")
    out += b"".join(d for w, d in more if w == "out") + b"!\n"
    err += b"".join(d for w, d in more if w == "err") + b"?\n"
    run.prints(out, err)
    run.does(flood=2500)  # some 5 s and more
    for _ in range(2):
        time.sleep(1)
        gone()
        runs.service.start()
    run.does(exit=5)
    assert run.ends(120) == 5, f"SBX-10: the container ended with 5:\n{run.said()}"
    run.prints(out + flooded("out", 2500), err + flooded("err", 2500), within=1)
    before = {w: s.data[:s.data.index(START)] for w, s in run.streams.items()}
    assert "⚠️".encode() not in run.out + run.err and all(b"Traceback" not in b for b in before.values()), run.said()


def test_SBX_10_a_container_that_ends_while_the_service_is_away_is_heard_to_its_end(runs):
    """SBX-10: the container prints its last, on both outputs and without a newline, and ends, with the sandbox service away: the service back, all of it comes, and
    the run ends with the container's status."""
    run = runs.start().up()
    run.through_the_service()
    run.does(out=b"before\n")
    run.prints(b"before\n", b"", within=15)
    runs.killed()
    run.does(out=b"the last\nwords")
    run.does(err=b"the last of the other")
    run.does(exit=9)
    assert until(lambda: not (c := real_docker.container(run.name)) or not c["State"]["Running"], 20), "the container goes on"
    time.sleep(1)
    assert run.proc.poll() is None, f"SBX-10: the run ended though the service could not say how the container did:\n{run.said()}"
    runs.service.start()
    assert run.ends() == 9, f"SBX-10: the container ended with 9:\n{run.said()}"
    run.prints(b"before\nthe last\nwords", b"the last of the other", within=1)


def test_SBX_10_the_runs_process_asks_again_at_least_once_a_second(runs):
    """SBX-10: in the sandbox service's place, one that hangs up on whatever is asked of it but hello: the run's process, which holds the run too (SVC-76), asks for its
    container again at least once every second, and goes on once the service is back."""
    run = runs.start().up()
    with runs.service.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    runs.killed()
    asked = []

    def answer(request):
        if request["op"] != "hold_run" and ops.get(request["op"], {}).get("callers") == ["driver"]:  # not the run's job's, nor its executor's
            asked.append((time.monotonic(), request["op"]))
        return None
    with StandIn(runs.cred.sb.home, SANDBOX[1], ops, answer=answer):
        assert until(lambda: len(asked) >= 8, 30, 0.05), f"SBX-10: the run's process asks for its container only {len(asked)} times in 30 s: {asked}"
    gaps = [b[0] - a[0] for a, b in zip(asked, asked[1:])]
    assert statistics.median(gaps) <= 1.2, f"SBX-10: asked again after {[f'{g:.1f}' for g in gaps]} s"  # the median: a slow machine's stalls aside
    assert run.proc.poll() is None, run.said()
    runs.service.start()
    run.does(out=b"still here\n")
    run.prints(b"still here\n", b"", within=30)
    run.does(exit=0)
    assert run.ends() == 0, run.said()


# --- SBX-31 --------------------------------------------------------------------------------------------------------------

def one_container(run) -> None:
    """SBX-31: of the run's name there is one container, and nothing warned of."""
    found = real_docker.docker("ps", "--all", "--quiet", "--filter", f"name={run.name}").split()
    assert len(found) == 1, f"SBX-31: {len(found)} agent containers"
    said = b"".join(s.data[:s.data.index(START)] if START in s.data else s.data for s in run.streams.values()).decode(errors="replace")
    assert "⚠️" not in said and "❌" not in said, f"SBX-31: the run's user is warned:\n{said}"


def test_SBX_31_a_build_cut_short_as_the_service_goes_is_asked_for_again(runs):
    """SBX-31: the sandbox service is killed, its build with it, while it builds the run's image, and started again: the run's process asks for the container again: the
    image is built, and the run goes on with one agent container, warning of nothing."""
    word = f"cut-{os.urandom(4).hex()}"
    runs.recipe(f"RUN echo begins-$((40 + 2))-{word}; sleep 5")
    run = runs.start()
    assert until(lambda: any(f"begins-42-{word}".encode() in s.data for s in run.streams.values()) or run.proc.poll() is not None, 90, 0.05), run.said()
    run.through_the_service()
    runs.killed()
    time.sleep(1)
    assert run.proc.poll() is None, f"SBX-31: the run ended with the service:\n{run.said()}"
    runs.service.start()
    run.up()
    one_container(run)
    run.does(out=b"on it goes\n")
    run.prints(b"on it goes\n", b"", within=15)
    run.does(exit=0)
    assert run.ends() == 0, run.said()


@pytest.mark.parametrize("when", ["before", "after"])
def test_SBX_31_a_service_that_goes_as_it_starts_the_container_leaves_the_run_with_one(runs, when):
    """SBX-31: the sandbox service is killed as it starts the agent's container, which is made and not started yet (`before`), or runs already without the service
    having heard so (`after`): started again, the run goes on with one container, nothing of its output lost, warning of nothing."""
    (runs.tmp / "start-waits").write_text(when)
    run = runs.start()
    came = runs.tmp / "start-came"
    assert until(lambda: came.exists() or run.proc.poll() is not None or when == "after" and run._heard(), 90, 0.05) and run.proc.poll() is None, run.said()
    if when == "after":
        assert until(came.exists, 20, 0.05), "SBX-10, SBX-31: the container runs, and what started it is attached to it: it was not started detached, by the service"
        assert until(lambda: run._heard(), 20, 0.05), "the container did not start"
    runs.killed()
    assert not [c for c in run.children() if "docker" in c], f"SBX-31: the run's process starts the container itself: {run.children()}"
    (runs.tmp / "start-waits").unlink()
    (runs.tmp / "start-goes-on").touch()
    time.sleep(0.5)
    assert run.proc.poll() is None, f"SBX-31: the run ended with the service:\n{run.said()}"
    runs.service.start()
    # Which of two containers there may have been the run goes on with is the service's to say: the one that is there answers.
    assert until(lambda: START in run.streams["out"].data and START in run.streams["err"].data or run.proc.poll() is not None, 60, 0.05), run.said()
    run.up()
    one_container(run)
    run.does(out=b"on it goes\n")
    run.prints(b"on it goes\n", b"", within=15)
    run.does(exit=4)
    assert run.ends() == 4, run.said()
