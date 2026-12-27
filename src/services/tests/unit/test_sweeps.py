"""src/services/sandbox/host/sweeps.py: a sweep asked of the sweep's container (SBX-55), the service and its callers stood in for. Over the wire: test_sweep_requests.py (acceptance)."""
import threading
import types

import pytest

from services.interface.wire import Error
from services.sandbox.host import sweeps


@pytest.fixture
def its(monkeypatch):
    monkeypatch.setattr(sweeps, "LOOK", 0.01)
    return sweeps.Sweeps(types.SimpleNamespace(stopping=threading.Event()))


def call():
    return types.SimpleNamespace(closed=threading.Event())


def begun(stream):
    assert next(stream) == {}
    return stream


def test_SBX_55_each_line_and_the_end_reach_who_asked_and_nobody_else(its):
    container = begun(its.requests(call()))
    one, two = begun(its.now(call())), begun(its.now(call()))
    said = {}

    def ask(name, stream):
        said[name] = [*stream]
    asking = [threading.Thread(target=ask, args=(n, s)) for n, s in (("one", one), ("two", two))]
    asking[0].start()
    first = next(container)["sweep"]
    asking[1].start()
    second = next(container)["sweep"]
    its.said(call(), second, line="b")
    its.said(call(), first, line="a")
    its.said(call(), first, exit=1)
    its.said(call(), second, exit=0)
    for t in asking:
        t.join(10)
    assert said == {"one": [{"line": "a"}, {"exit": 1}], "two": [{"line": "b"}, {"exit": 0}]}
    with pytest.raises(Error, match="nobody waits"):
        its.said(call(), first, line="late")


def test_SBX_55_without_a_container_it_fails_naming_where_to_look(its, monkeypatch):
    monkeypatch.setattr(sweeps, "CONNECT", 0.05)
    with pytest.raises(Error, match="sudo journalctl -t claude-sandbox-sweep") as e:
        next(begun(its.now(call())))
    assert e.value.kind == "failed"


def test_SBX_55_a_container_that_goes_fails_what_it_was_handed_and_the_next_takes_its_place(its):
    old, new = begun(its.requests(call())), None
    asked = begun(its.now(call()))
    failed = []

    def ask():
        try:
            [*asked]
        except Error as e:
            failed.append(e.message)
    t = threading.Thread(target=ask)
    t.start()
    next(old)
    new = begun(its.requests(call()))  # made anew before the connection of the one before has ended
    old.close()
    t.join(10)
    assert failed and "went before the sweep was over" in failed[0]
    again = begun(its.now(call()))
    t = threading.Thread(target=lambda: next(again))
    t.start()
    its.said(call(), next(new)["sweep"], line="x")
    t.join(10)
    assert not t.is_alive()


def test_who_asked_and_went_is_told_nothing_more(its):
    begun(its.requests(call()))
    mine = call()
    stream = begun(its.now(mine))
    mine.closed.set()
    assert [*stream] == [] and its.asked == {}
