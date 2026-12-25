"""src/interfaces/driver/host/container.py: a run's container as the run's process has it, around a stand-in for the sandbox service (SBX-10, SBX-31)."""
import base64
import os
import pty
import queue
import signal
import threading
import time

import pytest

from common.host import Die
from interfaces.driver.host import container
from interfaces.service.host.client import Error, Unreachable


def base(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Stream:
    """One asking's answer: what the test puts, until it ends it (over())."""

    def __init__(self, asked):
        self.asked, self.said, self.sent = asked, queue.Queue(), []
        self.said.put({"ok": {"name": "sandbox-0a1b2c"}})

    def say(self, **event):
        self.said.put({"event": event})

    def over(self):
        self.said.put(None)

    def __iter__(self):
        return iter(self.said.get, None)

    def send(self, message):
        self.sent.append(message)

    def close(self):
        self.over()


class Service:
    """run_container answered by a Stream each time, or by raising what .fails has next."""

    def __init__(self):
        self.streams, self.fails = [], []

    def run_container(self, run, tty, size, start, known):
        if self.fails:
            raise self.fails.pop(0)
        self.streams.append(Stream({"run": run, "tty": tty, "size": size, "start": start, "known": known}))
        return self.streams[-1]


def until(test, within=20):
    end = time.monotonic() + within
    while not test():
        assert time.monotonic() < end
        time.sleep(0.005)


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(container, "AGAIN", 0.01)
    return Service()


@pytest.fixture
def typed():
    """This process's standard input, a pipe the test types into."""
    kept, (r, w) = os.dup(0), os.pipe()
    os.dup2(r, 0)
    os.close(r)
    yield lambda data: os.write(w, data)
    os.close(w)  # what reads it ends
    os.dup2(kept, 0)
    os.close(kept)


@pytest.fixture
def running(service, typed):
    """running(tty=False, …): the container asked for: its Container, its first asking (`.stream`)."""
    made = []

    def start(tty=False, **more):
        made.append(container.Container(service, "0a1b2c-0f", tty, **more))
        until(lambda: service.streams)
        made[-1].first = service.streams[0]
        return made[-1]
    yield start
    for one in made:
        one._restore()
        one.end()


def test_what_it_prints_is_this_process_s_own_output_and_its_status_the_runs(running, capfd):
    """SBX-10, LOG-26: each output by itself, as it came; the image's build, and how long the start took, said on the first."""
    c = running(known={"projects": ["app"]}, began=time.monotonic() - 3)
    assert c.first.asked == {"run": "0a1b2c-0f", "tty": False, "size": None, "start": {"out": 0, "err": 0}, "known": {"projects": ["app"]}}
    c.first.say(build=base(b"step 1\n"))
    c.first.say(started=True)
    c.first.say(out=base(b"\xff\x00out\n"))
    c.first.say(err=base(b"err\n"))
    c.first.say(exit=7)
    assert c.wait() == 7
    out = capfd.readouterr()
    assert out.out.startswith("step 1\n📦 Starting the container sandbox-0a1b2c (the run's start took 3 s)\n") and out.err == "err\n"
    assert c.start == {"out": 6, "err": 4}


@pytest.mark.parametrize("why", [{"event": {"failed": {"kind": "failed", "message": "no daemon"}}}, {"error": {"kind": "not_found", "message": "no daemon"}}])
def test_why_there_is_no_container_ends_the_run_with_it(running, why):
    c = running()
    c.first.said.put(why)
    with pytest.raises(Die, match="no daemon"):
        c.wait()


def test_a_service_that_refuses_is_asked_no_more(service, typed):
    service.fails = [Error("refused", "the run is over")]
    c = container.Container(service, "r", False)
    try:
        with pytest.raises(Die, match="the run is over"):
            c.wait()
    finally:
        c.end()


def test_SBX_10_a_service_that_goes_is_asked_again_from_the_byte_each_output_had_reached(service, running, capfd):
    c = running(began=time.monotonic())
    c.first.say(started=True)
    c.first.say(out=base(b"abc"))
    until(lambda: c.start["out"] == 3)
    service.fails = [Unreachable("unreachable", "away")] * 2
    c.first.over()
    until(lambda: len(service.streams) == 2)
    second = service.streams[1]
    assert second.asked["start"] == {"out": 3, "err": 0} and service.fails == []
    second.say(started=True)
    second.say(out=base(b"def"))
    second.say(exit=0)
    assert c.wait() == 0
    out = capfd.readouterr().out
    assert out.endswith("abcdef") and out.count("Starting the container") == 1  # said once


def test_SBX_10_input_the_service_had_not_taken_is_sent_the_next(service, running, typed):
    c = running()
    typed(b"early")  # nothing is read before the container is there
    time.sleep(0.05)
    assert c.first.sent == []
    c.first.say(started=True)
    until(lambda: c.first.sent == [{"in": base(b"early")}])
    typed(b"two")
    until(lambda: len(c.first.sent) == 2)
    c.first.say(took=1)
    until(lambda: c.taken == 1)
    c.first.over()
    until(lambda: len(service.streams) == 2)
    second = service.streams[1]
    second.say(started=True)
    typed(b"three")
    until(lambda: len(second.sent) == 2)
    assert second.sent == [{"in": base(b"two")}, {"in": base(b"three")}]
    second.say(took=2)
    until(lambda: not c.typed)


@pytest.mark.parametrize("sig", container.PASSED)
def test_a_signal_is_passed_on_and_the_containers_status_still_the_runs(running, sig):
    before = {s: signal.getsignal(s) for s in (*container.PASSED, signal.SIGALRM)}
    c = running()
    c.first.say(started=True)
    until(lambda: c.up)
    threading.Timer(0.05, os.kill, (os.getpid(), sig)).start()
    threading.Thread(target=lambda: (until(lambda: c.first.sent), c.first.say(exit=5)), daemon=True).start()
    assert c.wait() == 5 and c.first.sent == [{"signal": int(sig)}]
    assert {s: signal.getsignal(s) for s in before} == before


@pytest.mark.parametrize("up", [True, False], ids=["it-goes-on", "there-is-none-yet"])
def test_PLG_41_a_container_that_outlives_the_signal_is_waited_for_no_longer(running, monkeypatch, up):
    monkeypatch.setattr(container, "WAIT", 0.5)
    c = running()
    if up:
        c.first.say(started=True)
        until(lambda: c.up)
    threading.Timer(0.05, os.kill, (os.getpid(), signal.SIGTERM)).start()
    began = time.monotonic()
    with pytest.raises(SystemExit) as ended:
        c.wait()
    assert ended.value.code == 128 + signal.SIGTERM and time.monotonic() - began < 5


def test_on_a_terminal_its_keys_go_as_they_are_and_its_size_with_them(service, monkeypatch):
    """The terminal raw while the container runs, and as it was before once it is over."""
    main, theirs = pty.openpty()
    kept = os.dup(0)
    os.dup2(theirs, 0)
    sizes = [[24, 80]]
    monkeypatch.setattr(container, "size_of", lambda fd: sizes[-1])
    before = container.termios.tcgetattr(0)
    c = container.Container(service, "r", True)
    try:
        until(lambda: service.streams)
        stream = service.streams[0]
        assert stream.asked["size"] == [24, 80] and container.termios.tcgetattr(0) == before
        stream.say(started=True)
        until(lambda: c.up)
        until(lambda: not container.termios.tcgetattr(0)[3] & container.termios.ICANON)
        os.write(main, b"\x03")
        until(lambda: stream.sent == [{"in": base(b"\x03")}])
        sizes.append([40, 120])
        os.kill(os.getpid(), signal.SIGWINCH)
        until(lambda: stream.sent[1:] == [{"size": [40, 120]}])
        stream.say(exit=0)
        assert c.wait() == 0 and container.termios.tcgetattr(0) == before
    finally:
        c.end()
        os.write(main, b"\n")  # what still reads it returns
        time.sleep(0.05)
        os.dup2(kept, 0)
        for fd in (kept, theirs, main):
            os.close(fd)


def test_end_asks_no_more(service, running):
    c = running()
    c._restore()
    c.end()
    until(lambda: not [t for t in threading.enumerate() if t.name.startswith("container _")])
    assert len(service.streams) == 1
