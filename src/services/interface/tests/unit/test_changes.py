"""src/services/interface/server/changes.py: what a service keeps, followed by whoever goes by it (USR-05, USR-09)."""
import threading
import types

import pytest

from services.interface.server import changes
from support.poll import until


@pytest.fixture
def world(monkeypatch):
    """.kept {name: what the storage port says of it}; .follow(*names) a stream of them, what it said in the list this gives, .stop() its client gone."""
    monkeypatch.setattr(changes, "LOOK", 0.02)
    w = types.SimpleNamespace(kept={"a": "1", "b": "1"}, closed=[])
    w.changes = changes.Changes(types.SimpleNamespace(stopping=threading.Event()), lambda name: w.kept.get(name))

    def follow(*names):
        said, call = [], types.SimpleNamespace(closed=threading.Event())
        w.closed.append(call.closed)
        threading.Thread(target=lambda: [said.append(one) for one in w.changes.stream(call, list(names))], daemon=True).start()
        until(lambda: said)
        return said
    w.follow = follow
    yield w
    for one in w.closed:
        one.set()


def test_USR_05_each_save_is_told_to_who_follows_it_also_of_the_same_content(world):
    said = world.follow("a", "none")
    assert said == [{"a": "1", "none": None}]
    world.kept["a"] = "2"
    world.changes.saved("a")
    until(lambda: len(said) == 2)
    assert said[1]["changed"] == "a" and said[1]["version"][0] == "2"
    world.changes.saved("a")
    until(lambda: len(said) == 3)
    assert said[2]["version"][0] == "2" and said[2]["version"] != said[1]["version"]
    world.changes.saved("b")
    del world.kept["a"]
    world.changes.saved("a")
    until(lambda: len(said) == 4)
    assert said[3] == {"changed": "a", "version": None}


def test_USR_09_a_version_is_the_same_as_long_as_nothing_is_saved_and_another_after_it(world):
    before = world.changes.version("a")
    assert before == world.changes.version("a") == "1"
    world.changes.saved("a")
    assert world.changes.version("a") != before and world.changes.version("a") == world.changes.version("a")


def test_AUTH_39_what_is_followed_is_known_until_its_client_goes(world):
    world.follow("a")
    world.follow("a", "b")
    assert world.changes.followed() == {"a", "b"}
    world.closed[1].set()
    until(lambda: world.changes.followed() == {"a"})
