"""src/interfaces/driver/host/sweeper.py: the program of the sweep's container (SVC-63), and records.py's sweep_now, run.sh's half (SVC-61, SBX-55); the sandbox service stood in for."""
import contextlib
import threading
import types

import pytest

from common.host import Die
from interfaces.driver.host import records, sweeper
from interfaces.service.host.client import Error


def test_SBX_55_a_request_is_swept_and_each_line_and_the_end_told_to_who_asked(monkeypatch):
    told, sent, ready = [], threading.Event(), []
    monkeypatch.setattr(sweeper, "AGAIN", 0.01)
    monkeypatch.setattr(sweeper.environment, "ready", ready.append)
    monkeypatch.setattr(sweeper.records, "sweep_deleted_runs", lambda env, say: say("Deleted run a.") or 1)
    monkeypatch.setattr(sweeper, "sweep_said", lambda id, **what: told.append((id, what)) or ("exit" in what and sent.set()))
    streams = [Error("failed", "away"), iter([{"ok": {}}, {"event": {"sweep": "s1"}}])]

    def requests():
        if not streams:
            ending.set()
            raise Error("failed", "away")
        found = streams.pop(0)
        if isinstance(found, Error):
            raise found
        return contextlib.nullcontext(found)
    monkeypatch.setattr(sweeper, "sweep_requests", requests)
    ending = threading.Event()
    sweeper.requests(ending)
    assert sent.wait(10) and told == [("s1", {"line": "Deleted run a."}), ("s1", {"exit": 1})]
    assert ready == [False, True, False, False], "STK-06: ready while it is connected"


@pytest.mark.parametrize("fails, said", [(Die("no service"), "no service"), (RuntimeError("x"), "The sweep failed: see sudo journalctl -t claude-sandbox-sweep")])
def test_a_sweep_that_fails_ends_with_1_and_says_why(monkeypatch, fails, said):
    def sweep(env, say):
        raise fails
    monkeypatch.setattr(sweeper.records, "sweep_deleted_runs", sweep)
    lines = []
    assert sweeper.sweep(lines.append) == 1 and lines == [said]


def test_who_asked_and_went_stops_no_sweep(monkeypatch):
    swept = []
    monkeypatch.setattr(sweeper.records, "sweep_deleted_runs", lambda env, say: [say("a"), swept.append(1), 0][-1])

    def gone(id, **what):
        raise Error("not_found", "nobody waits")
    monkeypatch.setattr(sweeper, "sweep_said", gone)
    sweeper.asked("s1")
    assert swept == [1]


def test_SVC_63_it_sweeps_of_its_own_accord_within_an_hour_of_its_start_and_then_every_hour(monkeypatch):
    waits = []

    class Event:
        def wait(self, seconds):
            waits.append(seconds)
            return len(waits) > 3

        def set(self):
            pass
    swept = []
    monkeypatch.setattr(sweeper, "threading", types.SimpleNamespace(Event=Event, Thread=threading.Thread))
    monkeypatch.setattr(sweeper, "requests", lambda ending: None)
    monkeypatch.setattr(sweeper.environment, "start", lambda log: None)
    monkeypatch.setattr(sweeper.signal, "signal", lambda *a: None)
    monkeypatch.setattr(sweeper.records, "sweep_deleted_runs", lambda env, say: swept.append(1) or 0)
    assert sweeper.main() == 0 and len(swept) == 3
    assert waits[0] <= 3600 and waits[1:] == [3600.0] * 3


@pytest.mark.parametrize("said, status, lines", [
    ([{"ok": {}}, {"event": {"line": "a"}}, {"event": {"line": "b"}}, {"event": {"exit": 1}}, {"end": True}], 1, ["a", "b"]),
    ([{"ok": {}}, {"error": {"kind": "failed", "message": "the sweep's container is not connected"}}], "the sweep's container is not connected", []),
    ([{"ok": {}}], "the sandbox service went", [])])
def test_SVC_61_run_shs_sweep_prints_what_the_container_says_and_ends_as_it_did(monkeypatch, said, status, lines):
    monkeypatch.setattr(records, "asks_for_a_sweep", lambda env: contextlib.nullcontext(iter(said)))
    printed = []
    if isinstance(status, str):
        with pytest.raises(Die, match=status):
            records.sweep_now({}, printed.append)
    else:
        assert records.sweep_now({}, printed.append) == status
    assert printed == lines
