"""src/interfaces/driver/host/holds.py: a run held open on a service by the run's process (SVC-76, SVC-78), a service of the
test's own in its place."""
import queue
import threading

import pytest
from support.imposter import ODD, Imposter

from acceptance.services import until
from interfaces.driver.host import holds
from interfaces.service.host.client import Client, Error


@pytest.fixture
def service(services_home, stand_in, monkeypatch):
    """The agent service, stood in for: each hold_run answered by `.holding()`'s stream, which `.say(event)` puts an event on and
    `.end()` ends; or, where `.refusing` is set, by that Error. `.client`: the driver's client of it."""
    monkeypatch.setattr(holds, "AGAIN", 0.02)
    streams = []

    def answer(request):
        if standing.refusing is not None:
            return standing.refusing.answer()
        mine = queue.Queue()
        streams.append(mine)

        def stream():
            yield {"ok": {}}
            while (event := mine.get()) is not None:
                yield {"event": event}
            yield {"end": True}
        return stream()
    standing = stand_in("agent", answer)
    standing.refusing, standing.streams = None, streams
    standing.say = lambda event: streams[-1].put(event)
    standing.end = lambda: streams[-1].put(None)
    standing.client = Client("agent", None, services_home.env)
    yield standing
    for mine in streams:
        mine.put(None)


def held(service, times) -> bool:
    return until(lambda: len(service.asked("hold_run")) >= times, 20, 0.01)


def test_a_run_is_held_from_the_start_and_what_comes_on_the_hold_is_heard_in_its_order(service):
    heard = queue.Queue()
    hold = holds.Hold(service.client, "0a1b2c-0", heard.put)
    assert [r["args"] for r in service.asked("hold_run")] == [{"run": "0a1b2c-0"}]
    for n in range(3):
        service.say({"out": str(n)})
    assert [heard.get(timeout=20) for _ in range(3)] == [{"out": "0"}, {"out": "1"}, {"out": "2"}]
    service.end()
    hold.finish()


def test_a_run_that_cannot_be_held_at_the_start_is_the_opens_to_refuse(service):
    service.refusing = Error("not_found", "run 0a1b2c-0 is not open on the agent service")
    with pytest.raises(Error, match="is not open on the agent service"):
        holds.Hold(service.client, "0a1b2c-0")


def test_SVC_76_a_hold_that_ends_is_taken_again_and_is_heard_on_still(service):
    """The service restarted: its connection lost, nothing there for a while, then the next daemon."""
    heard = queue.Queue()
    hold = holds.Hold(service.client, "0a1b2c-0", heard.put)
    service.__exit__()
    service.refusing = None
    service.__enter__()
    assert held(service, 2)
    service.say({"out": "from the next one"})
    assert heard.get(timeout=20) == {"out": "from the next one"} and hold.thread.is_alive()
    service.end()
    hold.finish()


@pytest.mark.parametrize("answer", ODD.values(), ids=ODD.keys())
def test_SEC_98_what_answers_in_its_place_meanwhile_ends_no_hold(service, services_home, answer):
    """Regression: the hold's thread ended, and with it the run, about 9 s later."""
    hold = holds.Hold(service.client, "0a1b2c-0")
    service.__exit__()
    with Imposter(services_home.path, "agent", answer) as other:
        assert until(lambda: len(other.met) >= 3, 20, 0.01) and hold.thread.is_alive()
    service.__enter__()
    assert held(service, 2)
    service.end()
    hold.finish()


def test_SVC_78_a_run_the_service_has_lost_is_warned_of_once_and_not_asked_for_again(service, capsys):
    """The run goes on without the service: its user is told which."""
    hold = holds.Hold(service.client, "0a1b2c-0")
    service.refusing = Error("not_found", "run 0a1b2c-0 is not open on the agent service")
    service.end()
    hold.thread.join(20)
    assert not hold.thread.is_alive() and len(service.asked("hold_run")) == 2
    assert capsys.readouterr().err.count("the agent service lost the run") == 1
    hold.finish()


@pytest.mark.parametrize("kind", ["failed", "conflict", "refused"])
def test_a_service_that_does_not_take_the_hold_for_another_reason_is_asked_again(service, capsys, kind):
    hold = holds.Hold(service.client, "0a1b2c-0")
    service.refusing = Error(kind, "not now")
    service.end()
    assert held(service, 4)
    service.refusing = None
    asked = len(service.asked("hold_run"))
    assert held(service, asked + 1) and until(lambda: len(service.streams) == 2, 20, 0.01)
    assert capsys.readouterr().err == ""
    service.end()
    hold.finish()


def test_a_run_that_is_closed_has_what_the_service_still_says_heard_then_is_let_go(service, capsys):
    """finish(): the last the run's job printed reaches the run's output; the service then has it no more, which nobody is
    warned of."""
    heard = []
    hold = holds.Hold(service.client, "0a1b2c-0", heard.append)
    finishing = threading.Thread(target=hold.finish)
    finishing.start()
    assert until(hold.finishing.is_set, 20, 0.01)
    service.say({"out": "the last"})
    service.refusing = Error("not_found", "run 0a1b2c-0 is not open on the agent service")
    service.end()
    finishing.join(20)
    assert not finishing.is_alive() and not hold.thread.is_alive()
    assert heard == [{"out": "the last"}] and capsys.readouterr().err == "" and len(service.asked("hold_run")) == 1


def test_a_service_that_never_ends_the_hold_is_let_go_after_a_while(service, monkeypatch):
    """A hold the service does not end (its close_run failed) keeps the run's process LAST seconds."""
    monkeypatch.setattr(holds, "LAST", 0.1)
    hold = holds.Hold(service.client, "0a1b2c-0")
    hold.finish()
    hold.thread.join(20)
    assert not hold.thread.is_alive() and len(service.asked("hold_run")) == 1
