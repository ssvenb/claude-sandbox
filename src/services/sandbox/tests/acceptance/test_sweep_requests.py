"""Acceptance tests of a sweep asked for through the sandbox service (REQUIREMENTS.md › Services › The sandbox service: SBX-55; › Service daemons: SVC-61, SVC-63, SVC-27): what a driver that asks (`sweep_now`), the sweep's container (`sweep_requests`, `sweep_said`) and the service between them say to each other, the
container's place taken by the test. What a sweep does: test_sweep_runs.py, of the driver that run.sh is. On the wire (ARCHITECTURE.md, the sandbox service's ops), each op the driver's identity's alone:

    sweep_requests {}                         a stream, the container's, as long as it lives: {"event": {"sweep": <id>}} for each sweep somebody asks for
    sweep_said {"id", "line" | "exit"}        nothing: what the sweep prints, a line at a time, and last how it ended
    sweep_now {}                              a stream: {"event": {"line": …}} each as it is said, last {"event": {"exit": …}}"""
import os
import queue
import threading
import time

import pytest

from acceptance.services import SANDBOX, address_of, ask, greeted, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN = "0a1b2c-1a2b3c4d"
WHERE = "sudo journalctl -t claude-sandbox-sweep"


class Stream:
    """A stream op asked as the driver: `.next()` its next event, {"error": …} where it failed, None at its end."""

    def __init__(self, home, op: str):
        self.wire = greeted(address_of(home, SANDBOX[1]), token(home, "driver"))
        self.wire.sock.settimeout(None)
        self.came: queue.Queue = queue.Queue()
        self.wire.send(self.wire.request(op))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while (said := self.wire.recv()) is not None and "end" not in said:
                if "event" in said:
                    self.came.put(said["event"])
                elif "error" in said:
                    self.came.put(said)
        except (OSError, ValueError, AssertionError):
            pass
        self.came.put(None)

    def next(self, within: float = 30):
        try:
            return self.came.get(timeout=within)
        except queue.Empty:
            raise AssertionError(f"SBX-55: nothing came within {within:g} s") from None

    def asked(self) -> str:
        """The sweep that the container is told of next: its id."""
        told = self.next()
        assert isinstance(told, dict) and set(told) == {"sweep"}, f"SBX-55: the sweep's container was told {told}"
        return told["sweep"]

    def close(self):
        self.wire.close()


@pytest.fixture
def stream(sandbox):
    """`stream(op)`; each closed after the test."""
    made = []

    def asked(op: str) -> Stream:
        made.append(Stream(sandbox.home, op))
        return made[-1]
    yield asked
    for s in made:
        s.close()


def said(sandbox, **args) -> dict:
    return ask(sandbox.home, "sweep_said", args, None, SANDBOX[1])


def test_SBX_55_a_request_reaches_the_sweeps_container_and_its_lines_and_end_come_back_as_they_are_said(sandbox, stream):
    """SBX-55: the sweep's container is connected; a driver asks: the container is told of one sweep; each line it says reaches the driver before the next is said, and last its exit status, with which the stream ends; the container goes on being connected, and takes the next."""
    container = stream("sweep_requests")
    ids = []
    for status in (0, 1):
        driver = stream("sweep_now")
        ids.append(container.asked())
        assert len(set(ids)) == len(ids), f"SBX-55: two sweeps of one id: {ids}"
        for line in ("Deleted run a1a1a1 for good.", "Skipped project p: its source “lister” failed"):
            assert said(sandbox, id=ids[-1], line=line) == {"ok": None}
            assert driver.next() == {"line": line}
        assert said(sandbox, id=ids[-1], exit=status) == {"ok": None}
        assert driver.next() == {"exit": status} and driver.next() is None


def test_SBX_55_two_drivers_that_ask_at_once_each_hear_their_own_sweep(sandbox, stream):
    """SBX-55, SVC-62: two drivers ask: the container is told of two, which it tells apart; each driver hears what is said of its own alone."""
    container = stream("sweep_requests")
    first = stream("sweep_now")
    one = container.asked()
    second = stream("sweep_now")
    two = container.asked()
    said(sandbox, id=two, line="Another sweep runs."), said(sandbox, id=two, exit=0)
    said(sandbox, id=one, line="Deleted run a1a1a1 for good."), said(sandbox, id=one, exit=0)
    assert [second.next(), second.next()] == [{"line": "Another sweep runs."}, {"exit": 0}] and [first.next(), first.next()] == [{"line": "Deleted run a1a1a1 for good."}, {"exit": 0}]


def test_SBX_55_without_a_container_the_driver_is_told_after_10_s_where_to_look(sandbox, stream):
    """SBX-55: no sweep's container is connected: after 10 s the kind `failed`, naming the command that shows its lines."""
    began = time.monotonic()
    answer = stream("sweep_now").next(60)
    took = time.monotonic() - began
    assert (answer or {}).get("error", {}).get("kind") == "failed" and WHERE in answer["error"]["message"], f"SBX-55: {answer}"
    assert took >= 9, f"SBX-55: after {took:.1f} s"


def test_SBX_55_a_container_that_connects_within_the_10_s_is_handed_the_request(sandbox, stream):
    """SBX-55: asked for while the container is away (made anew, say), which connects then: it is handed the request."""
    driver = stream("sweep_now")
    assert until(lambda: True, 1) and driver.came.empty(), "SBX-55: given up at once"
    container = stream("sweep_requests")
    asked = container.asked()
    said(sandbox, id=asked, exit=0)
    assert driver.next() == {"exit": 0}


def test_SBX_55_a_container_that_goes_while_it_sweeps_fails_the_request(sandbox, stream):
    """SBX-55, SVC-61: the container's connection ends in the middle of a sweep: the driver, which waits for its end, is told that it failed, and does not wait for ever."""
    container = stream("sweep_requests")
    driver = stream("sweep_now")
    said(sandbox, id=container.asked(), line="Deleted run a1a1a1 for good.")
    assert driver.next() == {"line": "Deleted run a1a1a1 for good."}
    container.close()
    answer = driver.next(60)
    assert (answer or {}).get("error", {}).get("kind") == "failed", f"SBX-55: {answer}"


@pytest.mark.parametrize("op", ["sweep_now", "sweep_requests", "sweep_said"])
@pytest.mark.parametrize("who", ["plugin:p", "agent:mine", "executor", "holder@0a1b2c3d"])
def test_SBX_55_SVC_27_nobody_but_a_driver_asks_for_a_sweep_or_answers_for_one(sandbox, op, who):
    """SVC-27, SVC-65: a plugin's or an agent's code without a run, the user's executor and a session's holder: refused, naming the caller and the op."""
    answer = ask(sandbox.home, op, {"id": "x", "exit": 0} if op == "sweep_said" else {}, who, SANDBOX[1])
    assert answer.get("error", {}).get("kind") == "refused" and who in answer["error"]["message"] and op in answer["error"]["message"], f"SVC-27: {answer}"
