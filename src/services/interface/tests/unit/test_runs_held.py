"""src/services/interface/server: a run is open for as long as a connection holds it (SVC-34, SVC-76..SVC-78), over a
restart too (SVC-37), and a connection that brings no valid token is ended (SEC-102): a service of the test's own, in
this process, its times cut down to a moment."""
import socket
import threading
import time

import pytest
from support.poll import until

from acceptance.services import Hold, Wire, address_of, ask, greeted, token
from orchestration.host.storage import Storage
from services.interface import server
from services.sandbox.host import daemon as sandbox_daemon
from services.interface.server import RUNS, Error, Service

NAME = "credentials"
RUN, OTHER = "0a1b2c-1", "0b1b2c-1"


class Kept(Service):
    """A service that keeps its runs, and says which closed; the opening of a run waits for `ready`, its closing for `go`."""

    def __init__(self):
        super().__init__(NAME, has_jobs=True)
        self.gone, self.taken_back = [], []
        self.ready, self.go = threading.Event(), threading.Event()
        self.ready.set()
        self.go.set()

    def namespace(self, env):
        return Storage(NAME, RUNS, env)

    def opened(self, run, restored):
        self.ready.wait(10)
        if run.args["env"].get("BAD"):
            raise Error("bad_request", "not this one")
        if restored:
            self.taken_back.append(run.id)

    def closing(self, run):
        self.go.wait(10)
        self.gone.append(run.id)


@pytest.fixture
def quick(serve, monkeypatch):
    """The runs are looked at all the time; when one that nobody holds lapses, a test says (lapses(), or UNHELD)."""
    monkeypatch.setattr(server, "WATCH", 0.05)
    monkeypatch.setattr(server, "LOOK", 0.05)


@pytest.fixture
def kept(serve, quick):
    return serve(Kept())


def opened(home, run=RUN, **env):
    return ask(home, "open_run", {"run": run, "env": env}, name=NAME)


def lapses(service, run=RUN):
    """The last connection that held the run has gone, and its time since is over."""
    until(lambda: not service.runs[run].holders)
    service.runs[run].lapse = 0


def test_SVC_34_the_times_are_the_requirements():
    assert 8 <= server.UNHELD - server.WATCH and server.UNHELD + server.WATCH + server.LOOK <= 10
    assert server.RESTARTED == 90 and sandbox_daemon.RESTARTED == 30 and server.KNOWN == 10 and server.IN_USE == 5


def test_SVC_34_a_run_nothing_ever_held_is_closed_after_its_time_and_not_before(home, kept, monkeypatch):
    monkeypatch.setattr(server, "UNHELD", 0.5)
    began = time.monotonic()
    opened(home)
    until(lambda: kept.gone == [RUN])
    assert time.monotonic() - began >= 0.5 and kept.runs == {}
    assert kept.store.ask("record.list", {"collection": "runs"}) == []


def test_SVC_76_a_run_is_open_while_one_connection_holds_it_and_for_a_while_after_the_last(home, kept):
    """The time counts from the last one's going, and one that takes hold again in time keeps the run."""
    opened(home)
    first, second = Hold(home, RUN, NAME).ok(), Hold(home, RUN, NAME).ok()
    assert first.first == {"ok": {}} and kept.runs[RUN].holders == 2
    kept.runs[RUN].lapse = 0  # its time is long over: only who holds it counts
    first.let_go()
    until(lambda: kept.runs[RUN].holders == 1)
    kept.runs[RUN].lapse = 0
    second.let_go()
    until(lambda: kept.runs[RUN].holders == 0)
    assert kept.runs[RUN].lapse > time.monotonic()
    third = Hold(home, RUN, NAME).ok()
    kept.runs[RUN].lapse = 0
    time.sleep(4 * server.WATCH)  # it is looked at meanwhile
    assert RUN in kept.runs and kept.gone == []
    third.let_go()
    lapses(kept)
    until(lambda: kept.gone == [RUN])


def test_SVC_78_a_run_that_is_not_open_or_is_closing_cannot_be_held(home, kept):
    said = Hold(home, RUN, NAME).first
    assert said["error"]["kind"] == "not_found" and f"run {RUN} is not open on the {NAME} service" in said["error"]["message"]
    kept.go.clear()  # its closing takes a while
    opened(home)
    lapses(kept)
    until(lambda: RUN not in kept.runs)
    assert Hold(home, RUN, NAME).first["error"]["kind"] == "not_found"
    kept.go.set()
    until(lambda: kept.gone == [RUN] and kept.leaving == {})


def test_a_hold_ends_as_the_run_closes_and_as_the_service_stops_without_saying_that_it_ended(home, kept):
    """SVC-17: an end says that the run closed; a connection that just ends, that the service went."""
    for run in (RUN, OTHER):
        opened(home, run)
    closed, stopped = Hold(home, RUN, NAME).ok(), Hold(home, OTHER, NAME).ok()
    ask(home, "close_run", {"run": RUN}, name=NAME)
    until(lambda: closed.got)
    assert closed.got == [{"end": True}] and stopped.got == []
    run = kept.runs[OTHER]
    kept.stop()
    until(lambda: not run.holders)  # the stream is over on the service's side
    assert stopped.got == []


def test_SVC_76_a_run_is_held_by_the_driver_alone(home, kept):
    opened(home)
    with greeted(address_of(home, NAME), token(home, f"plugin:p@{RUN}")) as w:
        assert w.call("hold_run", {"run": RUN})["error"]["kind"] == "refused"


def test_SVC_77_a_run_a_connection_holds_is_opened_by_nobody_else_and_one_nothing_holds_is_opened_anew(home, kept):
    opened(home, A="1")
    hold = Hold(home, RUN, NAME).ok()
    said = opened(home, A="2")
    assert said["error"]["kind"] == "conflict" and kept.runs[RUN].args["env"] == {"A": "1"} and kept.gone == []
    hold.let_go()
    until(lambda: not kept.runs[RUN].holders)
    assert "ok" in opened(home, A="3")
    assert kept.gone == [RUN] and kept.runs[RUN].args["env"] == {"A": "3"}
    assert kept.store.ask("record.get", {"collection": "runs", "key": [RUN]})["value"]["args"]["env"] == {"A": "3"}


def test_a_run_opened_again_as_the_one_before_closes_waits_for_it_and_keeps_its_own_record(home, kept):
    """A resumed run right after the one before it was lost: the closing of that one removes nothing of the new one's."""
    kept.go.clear()
    opened(home, A="1")
    lapses(kept)
    until(lambda: RUN not in kept.runs)
    said = []
    opening = threading.Thread(target=lambda: said.append(opened(home, A="2")))
    opening.start()
    opening.join(0.2)
    assert opening.is_alive() and kept.gone == []
    kept.go.set()
    opening.join(10)
    assert "ok" in said[0] and kept.gone == [RUN]
    assert kept.runs[RUN].args["env"] == {"A": "2"}
    assert kept.store.ask("record.get", {"collection": "runs", "key": [RUN]})["value"]["args"]["env"] == {"A": "2"}


def test_a_run_whose_opening_takes_long_does_not_lapse_meanwhile(home, kept, monkeypatch):
    monkeypatch.setattr(server, "UNHELD", 0.2)
    kept.ready.clear()
    opening = threading.Thread(target=opened, args=(home,))
    opening.start()
    until(lambda: RUN in kept.runs)
    time.sleep(3 * server.UNHELD)  # past the time one that is open has
    assert RUN in kept.runs and kept.gone == []
    monkeypatch.setattr(server, "UNHELD", 600.0)
    kept.ready.set()
    opening.join(10)
    assert Hold(home, RUN, NAME).ok()


def test_a_run_that_could_not_be_opened_is_left_open_nowhere(home, kept):
    assert opened(home, BAD="1")["error"] == {"kind": "bad_request", "message": "not this one"}
    assert kept.runs == {} and not (kept.dir / "runs" / RUN).exists()
    assert kept.store.ask("record.list", {"collection": "runs"}) == [] and "ok" in opened(home)


# --- a daemon that starts again (SVC-37) --------------------------------------------------------------------

def test_SVC_37_a_daemon_that_starts_again_takes_its_runs_back_and_closes_those_nothing_holds_in_time(home, kept, serve):
    for run in (RUN, OTHER):
        opened(home, run, A=run)
        Hold(home, run, NAME).ok()
    kept.stop()
    began = time.monotonic()
    again = serve(Kept())
    assert sorted(again.taken_back) == [RUN, OTHER] and again.runs[RUN].args["env"] == {"A": RUN}
    assert all(began + server.RESTARTED <= run.lapse <= time.monotonic() + server.RESTARTED for run in again.runs.values())
    held = Hold(home, RUN, NAME).ok()
    again.runs[RUN].lapse = 0  # as the 30 s are over
    lapses(again, OTHER)
    until(lambda: again.gone == [OTHER])
    assert list(again.runs) == [RUN]
    held.let_go()
    lapses(again)
    until(lambda: again.gone == [OTHER, RUN])


def test_a_daemon_answers_nobody_before_its_runs_are_taken_back(home, kept, env, serve):
    """JOB-13: a run's process or executor that connects as the daemon starts finds the run there, never `not_found`."""
    opened(home)
    Hold(home, RUN, NAME).ok()
    kept.stop()
    again = Kept()
    again.ready.clear()
    starting = threading.Thread(target=serve, args=(again,))
    starting.start()
    try:
        until(lambda: RUN in again.runs)
        with pytest.raises(OSError):
            Wire(address_of(home, NAME), token(home, "driver"))
    finally:
        again.ready.set()
        starting.join(10)
    assert "ok" in Hold(home, RUN, NAME).first


# --- a connection that does no handshake (SEC-102) ---------------------------------------------------------------

def test_SEC_102_a_connection_without_a_handshake_is_ended_in_time_busy_or_idle(home, kept, monkeypatch):
    monkeypatch.setattr(server, "KNOWN", 0.5)
    began = time.monotonic()  # before they connect: the daemon counts from there
    idle, busy = (socket.create_connection(address_of(home, NAME), timeout=20) for _ in range(2))
    with idle, busy:
        busy.sendall(b"\x16\x03\x01\x02\x00")  # a hello's beginning, a byte at a time from there on
        with pytest.raises(OSError):
            while time.monotonic() - began < 20:
                busy.sendall(b"\1")
                time.sleep(0.05)
        assert 0.5 <= time.monotonic() - began < 15
        try:
            assert idle.recv(1) == b""
        except ConnectionResetError:
            pass  # ended too


def test_SEC_102_one_that_did_it_is_never_ended_for_being_idle(home, kept, monkeypatch):
    """Whether it asked anything since or not, and whether that was answered or refused."""
    monkeypatch.setattr(server, "KNOWN", 1.0)
    with greeted(address_of(home, NAME), token(home, "driver")) as answered, greeted(address_of(home, NAME), token(home, "plugin:p")) as refused, \
            Wire(address_of(home, NAME), token(home, "driver")) as silent:
        assert "ok" in answered.call("close_run", {"run": RUN}) and refused.call("close_run", {"run": RUN})["error"]["kind"] == "refused"
        time.sleep(1.3 * server.KNOWN)
        assert answered.call("ping") == refused.call("ping") == {"ok": "pong"} and "ok" in silent.call("hello")
