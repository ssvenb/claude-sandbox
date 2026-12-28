"""src/orchestration/host/storage.py, the storage port: what it checks before its backend is asked, and how it
answers in its own terms, over a backend that stands in."""
import os

import pytest

import storage as backends
from orchestration.host import storage
from orchestration.host.storage import Conflict, Failed, Refused, Storage, TooLarge


class Backend:
    """Notes what it is asked, and answers `.says` (an exception: raises it)."""

    def __init__(self):
        self.asked, self.says = [], None

    def __getattr__(self, op):
        def ask(*args):
            self.asked.append((op, *args))
            if isinstance(self.says, Exception):
                raise self.says
            return self.says
        return ask


@pytest.fixture
def store(tmp_path):
    s = Storage("agent", {"things": ("record", 2), "lines": ("log", 1), "wholes": ("blob", 1)}, {"HOME": str(tmp_path)})
    s.backend = Backend()
    return s


def test_an_expectation_reaches_the_backend_only_where_it_is_given(store):
    at = {"collection": "things", "key": ["a", "b"]}
    store.ask("record.put", {**at, "value": 1})
    store.ask("record.put", {**at, "value": 1, "expect": None})
    store.ask("record.remove", {**at, "expect": "v"})
    assert store.backend.asked == [("record_put", "things", ["a", "b"], b"1"), ("record_put", "things", ["a", "b"], b"1", None),
                                   ("record_remove", "things", ["a", "b"], "v")]


@pytest.mark.parametrize("says, kind, message", [
    (backends.Conflict(), Conflict, "things a b: it is not as expected"),
    (backends.Broken("its file is a symbolic link"), Failed, "things a b: its file is a symbolic link"),
    (OSError(28, "No space left on device"), Failed, "things a b: No space left on device"),
    (OSError("odd"), Failed, "things a b: the backend could not"),
])
def test_what_the_backend_raises_is_the_ports_refusal_naming_the_item(store, says, kind, message):
    store.backend.says = says
    with pytest.raises(kind) as e:
        store.ask("record.put", {"collection": "things", "key": ["a", "b"], "value": "hunter2", "expect": "v"})
    assert message in e.value.message and "hunter2" not in e.value.message and e.value.__cause__ is None


@pytest.mark.parametrize("value", [{1: "a"}, {"a": [{2: 0}]}, {"x": {1}}, b"x", float("inf")])
def test_a_value_json_would_not_give_back_is_refused_unsaid(store, value):
    with pytest.raises(Refused, match="record.put: value: not a JSON value$"):
        store.ask("record.put", {"collection": "things", "key": ["a", "b"], "value": value})
    deep = []
    deep.append(deep)
    with pytest.raises(Refused, match="not a JSON value"):
        store.ask("record.put", {"collection": "things", "key": ["a", "b"], "value": deep})
    assert store.backend.asked == []


@pytest.mark.parametrize("op, args, why", [
    ("record.get", {"collection": "things"}, "the field 'key' is missing"),
    ("record.get", {"collection": "things", "key": "ab"}, "key: a list of texts"),
    ("record.put", {"collection": "things", "key": ["a", "b"], "value": 1, "expect": 3}, "expect: a version, or none"),
    ("log.append", {"collection": "lines", "key": ["a"], "data": "text"}, "data: bytes"),
    ("log.append", {"collection": "lines", "key": ["a"], "data": b"", "limit": -1}, "limit: a whole number from 0 on"),
    ("log.read", {"collection": "lines", "key": ["a"], "start": True}, "start: a whole number"),
    ("log.read", {"collection": "lines", "key": ["a"], "most": 1.5}, "most: a whole number from 0 on"),
    ("log.read", {"key": ["a"]}, "no collection None"),
    ("log.read", ["a"], "its fields are a map"),
])
def test_a_field_that_is_not_what_it_takes_is_refused(store, op, args, why):
    with pytest.raises(Refused, match=why):
        store.ask(op, args)
    assert store.backend.asked == []


def test_what_is_too_large_never_reaches_the_backend(store, monkeypatch):
    monkeypatch.setattr(storage, "MOST", 10)
    monkeypatch.setattr(storage, "BLOB", 20)
    for op, args in (("record.put", {"collection": "things", "key": ["a", "b"], "value": "123456789"}),
                     ("log.put", {"collection": "lines", "key": ["a"], "data": b"x" * 11}), ("blob.put", {"collection": "wholes", "key": ["a"], "data": b"x" * 21})):
        with pytest.raises(TooLarge):
            store.ask(op, args)
    store.ask("blob.put", {"collection": "wholes", "key": ["a"], "data": b"x" * 20})
    assert [asked[0] for asked in store.backend.asked] == ["blob_put"]


def test_a_listing_is_in_the_order_of_the_keys_without_what_no_key_names(store):
    store.backend.says = [(["b", "a"], (b"1", "v1")), (["a", "c d"], (b"2", "v2")), (["a", "b"], (b"{", "v3")), (["a", "a"], backends.Broken("why"))]
    said = store.ask("record.list", {"collection": "things", "under": ["a"]})
    assert store.backend.asked == [("record_list", "things", ["a"])]
    assert [r["key"] for r in said] == [["a", "a"], ["a", "b"], ["b", "a"]] and said[2] == {"key": ["b", "a"], "value": 1, "version": "v1"}
    assert [r["error"]["kind"] for r in said[:2]] == ["failed", "failed"]
    assert "why" in said[0]["error"]["message"] and "is no JSON" in said[1]["error"]["message"]


@pytest.mark.parametrize("service, collections, why", [
    ("nobody", {}, "no service 'nobody'"), ("sessions", {}, "no service"), ("agent", {"Things": ("record", 1)}, "the collection"),
    ("agent", {"things": ("file", 1)}, "the collection"), ("agent", {"things": ("record", 5)}, "the collection"),
    ("agent", {"homes": ("record", 3)}, "keys of 3 parts"),
])
def test_a_namespace_that_cannot_be_opened_is_refused(service, collections, why):
    with pytest.raises(Refused, match=why):
        Storage(service, collections)


def test_the_processes_home_counts_by_default(tmp_path, monkeypatch):
    monkeypatch.setitem(os.environ, "HOME", str(tmp_path))
    Storage("agent", {"things": ("record", 1)}).ask("record.put", {"collection": "things", "key": ["x"], "value": 1})
    assert (tmp_path / ".local/state/claude-sandbox/agent/things/x").read_text() == "1"
