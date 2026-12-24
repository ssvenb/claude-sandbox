"""src/interfaces/service/host/poll.py: the polling service's client: each connection greeted with the client's settings and
projects directories (POLL-22), its refusals as a driver catches them, and what is held open: wants on one connection,
subscriptions each a stream of its own (POLL-06, POLL-07, POLL-16). The service stood in for (acceptance/services.py's StandIn)."""
import queue
import threading
import time

import pytest

from interfaces.service.host import poll
from services.interface.wire import Error

HELLO = {"settings_dir": "/s", "projects_dir": "/s/projects"}


@pytest.fixture
def service(services_home, stand_in):
    """The polling service: a subscription's stream is `.streams[project]`'s events (None: its end), a want is answered by
    `.wants` ({project: an Error}, else its args), anything else by `.said` (an Error, or its result)."""
    def answer(request):
        op, args = request["op"], request["args"]
        if op == "want":
            refused = standing.wants.get(args["project"])
            return refused.answer() if refused else {"ok": args}
        if op == "subscribe":
            mine = standing.streams[args["project"]] = queue.Queue()

            def stream():
                yield {"ok": {"view of": args["project"]}}
                while (event := mine.get()) is not None:
                    yield event if "end" in event else {"event": event}
            return stream()
        return standing.said.answer() if isinstance(standing.said, Error) else {"ok": standing.said}
    standing = stand_in("poll", answer)
    standing.wants, standing.streams, standing.said = {}, {}, None
    standing.client = poll.Client(HELLO, services_home.env)
    standing.client.wait = 0
    yield standing
    for mine in standing.streams.values():
        mine.put(None)


def reads(held) -> queue.Queue:
    """What iterating the held gives, read in a thread of its own; None once it ended."""
    got = queue.Queue()

    def read():
        for push in held:
            got.put(push)
        got.put(None)
    threading.Thread(target=read, daemon=True).start()
    return got


def test_POLL_22_a_connection_proves_the_service_first_then_says_whose_directories_it_means(service):
    service.said = {"plugins": []}
    assert service.client.get("p") == {"plugins": []}
    [proving, greeting] = service.asked("hello")
    assert set(proving["args"]) == {"identity", "nonce"} and greeting["args"] == HELLO
    assert [r["op"] for r in service.heard] == ["hello", "hello", "get"]


def test_what_it_is_asked_is_its_ops_with_the_args_that_are_given(service):
    client = service.client
    client.refresh("p", plugin="a")
    client.action("p", "a", "close", "7")
    client.status("p", "0a1b2c", "s1", "http://x", "idle", None)
    client.suggest("a", "work", {"kind": "x"})
    asked = [(r["op"], r["args"]) for r in service.heard if r["op"] != "hello"]
    assert asked == [("refresh", {"project": "p", "plugin": "a"}), ("action", {"project": "p", "plugin": "a", "name": "close", "arg": "7"}),
                     ("status", {"project": "p", "run_id": "0a1b2c", "session": "s1", "url": "http://x", "status": "idle"}),
                     ("suggest", {"plugin": "a", "group": "work", "value": '{"kind": "x"}'})]


@pytest.mark.parametrize("kind, raised", [("refused", poll.Refused), ("failed", poll.Failed), ("timeout", poll.Failed),
                                          ("bad_request", ValueError), ("not_found", ValueError), ("conflict", ValueError)])
def test_a_refusal_is_raised_as_a_driver_catches_it(service, kind, raised):
    service.said = Error(kind, "why")
    with pytest.raises(raised, match="^why$"):
        service.client.get("p")


def test_a_service_that_is_not_there_is_failed_and_one_that_goes_before_it_answers_hung(services_home, stand_in):
    client = poll.Client(HELLO, services_home.env)
    client.wait = 0
    with pytest.raises(poll.Failed, match="systemctl --user status claude-sandbox-poll.service") as e:
        client.get("p")
    assert not isinstance(e.value, poll.Hung)
    stand_in("poll", lambda request: None)
    with pytest.raises(poll.Hung, match="went before it answered get"):
        client.get("p")


def test_SVC_85_what_is_held_connects_with_its_first_want_and_its_wants_share_one_connection(service):
    held = service.client.hold()
    assert service.heard == []
    assert held.want("p") == {"project": "p"} and held.want("p", plugin="a", source="s", seconds=5) == {
        "project": "p", "plugin": "a", "source": "s", "seconds": 5}
    service.wants["gone"] = Error("bad_request", "No project 'gone'")
    with pytest.raises(ValueError, match="No project 'gone'"):
        held.want("gone")
    assert held.want("q") == {"project": "q"}  # a want refused leaves the others, and the connection
    assert len(service.conns) == 1
    held.close()


def test_SVC_81_what_is_held_outlives_the_time_an_answer_has(service):
    """Regression: the wants' connection, on which nothing comes for as long as nothing more is wanted, dropped itself and
    every subscription after the 600 s an answer has: the wants made anew, the events meanwhile lost (POLL-40)."""
    service.client.timeout = 0.3
    held = service.client.hold()
    got = reads(held)
    held.want("p")
    held.subscribe("p")
    time.sleep(1)
    assert not held.closed and got.empty()
    assert held.want("q") == {"project": "q"} and len(service.conns) == 2
    time.sleep(0.6)
    service.streams["p"].put({"project": "p", "events": [1]})
    assert got.get(timeout=20) == {"project": "p", "events": [1]} and not held.closed
    held.close()


def test_SVC_81_a_want_that_is_not_answered_in_time_fails_and_ends_what_is_held(service, monkeypatch):
    """Its answer, come later, would be taken for the next want's."""
    held = service.client.hold()
    held.want("p")
    service.client.timeout = 0.3
    monkeypatch.setattr(service, "reply", lambda request: [])
    with pytest.raises(poll.Failed, match="did not answer want within 0.3 s"):
        held.want("q")
    assert held.closed


def test_a_subscriptions_view_is_its_answer_and_its_changes_are_pushed(service):
    held = service.client.hold()
    got = reads(held)
    assert held.subscribe("p") == {"view of": "p"} and held.subscribe("q") == {"view of": "q"}
    service.streams["q"].put({"project": "q", "view": {}})
    assert got.get(timeout=20) == {"project": "q", "view": {}}
    # One the service ends (its project is gone) leaves the others.
    service.streams["q"].put({"project": "q", "gone": True})
    service.streams["q"].put({"end": True})
    assert got.get(timeout=20) == {"project": "q", "gone": True}
    service.streams["p"].put({"project": "p", "events": []})
    assert got.get(timeout=20) == {"project": "p", "events": []} and not held.closed
    held.close()
    assert got.get(timeout=20) is None


def test_a_service_that_goes_ends_what_is_held_whichever_connection_hears_of_it(service):
    """POLL-20: iterating it ends, for its driver to hold anew; a want asked then says that the service went."""
    held = service.client.hold()
    held.want("p")
    held.subscribe("p")
    got = reads(held)
    service.hang_up()
    assert got.get(timeout=20) is None and held.closed
    with pytest.raises(poll.Failed, match="closed"):
        held.subscribe("p")
    alone = service.client.hold()  # a subscription without a want
    alone.subscribe("p")
    got = reads(alone)
    service.hang_up()
    assert got.get(timeout=20) is None and alone.closed


def test_POLL_07_what_is_closed_ends_its_connections_and_its_reader(service):
    held = service.client.hold()
    held.want("p")
    held.subscribe("p")
    got = reads(held)
    held.close()
    held.close()  # once
    assert got.get(timeout=20) is None and held.conns == []
    with pytest.raises(poll.Failed, match="closed"):
        held.subscribe("q")


def test_a_want_of_what_is_held_no_more_is_failed_as_its_driver_catches_it(service):
    """Whether its driver closed it or the service went: a Failed, never the socket's own error."""
    held = service.client.hold()
    held.want("p")
    held.close()
    with pytest.raises(poll.Failed):
        held.want("q")
