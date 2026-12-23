"""STO-13: the one contract test of the storage port's backends: what the port guarantees (STO-05..STO-11;
ARCHITECTURE.md › The storage port, "What the port guarantees"), whichever backend keeps the items. Each test runs
once for each backend of BACKENDS and reaches it through the port alone (storing.py's Store); a backend under
src/storage/ that is not there fails test_STO_13.

A backend beside the files is held to it by an entry in BACKENDS: its module's name, and how these tests damage
what it keeps and take its room away (Files says for the files what each does).

No test measures time: what several processes do at once is asserted of whatever order it came in."""
import json
import random

import pytest

from support.harness import REPO, load

storing = load("src/orchestration/tests/acceptance/storing.py")
MIB = storing.MIB


class Files:
    """The file backend: an item's place is ARCHITECTURE.md's ("What each service keeps", STO-12)."""

    # An item of each shape whose place that table gives: (service, collection, shape, key, its file).
    PLACES = {"record": ("sandbox", "run-records", "record", "a1b2c3", "runs/a1b2c3.json"),
              "log": ("sandbox", "output", "log", "0a1b2c3d", "sessions/0a1b2c3d/out"),
              "blob": ("sandbox", "conversations", "blob", "0a1b2c3d", "sessions/0a1b2c3d/state.json")}

    @staticmethod
    def spoil(file) -> None:
        """What is kept is no longer what was put: a record that is no JSON."""
        file.write_text('{"half": ')

    @staticmethod
    def block(file) -> None:
        """The backend can neither read nor write the item: a directory, not empty, is in its place."""
        file.unlink()
        (file / "in the way").mkdir(parents=True)

    @staticmethod
    def starve(worker) -> None:
        """No room in the backend for more than 1 MiB of an item, for this process."""
        worker.tell("starve", size=MIB)
        assert worker.next() == "done"


BACKENDS = {"files": Files}


def unheld(folder, held) -> set:
    """The backends in `folder` (its modules, but __init__ and those of a name starting with _) not in `held`."""
    found = {p.stem for p in folder.glob("*.py")} | {p.parent.name for p in folder.glob("*/__init__.py")}
    return {name for name in found if not name.startswith("_") and name != "tests"} - set(held)


def test_STO_13_every_backend_is_held_to_this_contract(tmp_path):
    """STO-13: each backend under src/storage/ is among those these tests run on (BACKENDS); one that is not is
    named (a stand-in beside the files)."""
    for name in ("files.py", "__init__.py", "rows.py"):
        (tmp_path / name).write_text("")
    assert unheld(tmp_path, BACKENDS) == {"rows"}
    folder = REPO / "src/storage"
    assert (folder / "files.py").is_file(), "STO-13: there is no file backend: src/storage/files.py is missing"
    left = unheld(folder, BACKENDS)
    assert not left, f"STO-13: the contract test does not run on the backends {sorted(left)} of src/storage/: add them to BACKENDS"


@pytest.fixture(params=BACKENDS)
def backend(request):
    return request.param


@pytest.fixture
def opens(home, backend):
    """`opens(service, collections)`: a Store on the backend."""
    stores = []

    def go(service=storing.SERVICE, collections=None):
        stores.append(storing.Store(home, service, collections, backend))
        return stores[-1]
    yield go
    for s in stores:
        s.close()


@pytest.fixture
def store(opens):
    return opens()


# --- STO-05: replaced whole ------------------------------------------------------------------------------

# How each shape is put anew and read whole: the operation, its field, and what a read says is there.
PUTS = {
    "record": ("record.put", "value", {"collection": "things", "key": ["x"]}, lambda s, at: s.ok("record.get", **at)["value"].encode()),
    "blob": ("blob.put", "data", {"collection": "wholes", "key": ["x"]}, lambda s, at: s.ok("blob.get", **at)),
    "log": ("log.put", "data", {"collection": "lines", "key": ["x"]}, lambda s, at: s.ok("log.read", **at)["data"]),
}


def which(content: bytes, size: int) -> int:
    """The number of the text of the series that `content` is, whole; AssertionError for a mixture or a part."""
    i = int(content[:9] or -1)
    assert content == storing.numbered(i, size).encode(), \
        f"{len(content)} bytes that no put had: they begin with {content[:20]!r} and end with {content[-20:]!r}"
    return i


@pytest.mark.parametrize("shape", PUTS)
def test_STO_05_a_reader_finds_a_put_item_whole_the_one_before_or_the_new_one(store, shape):
    """STO-05: while another process puts 60 texts of 1 MiB one after another (each says its number on every
    line), every read here is one of them whole, never one put before the one read last; once a put is
    answered, a read finds it."""
    op, field, at, read = PUTS[shape]
    size, count = 1_000_000, 60
    w = store.worker()
    w.tell("puts", op=op, args=at, field=field, size=size, first=0, count=count, text=shape == "record")
    first = w.next()
    assert "ok" in first, f"STO-05: {op}: {first}"
    answered, seen = 0, []
    while True:
        seen.append(which(read(store, at), size))
        assert seen[-1] >= answered, f"STO-05: put {answered} was answered, and a read after it finds put {seen[-1]}"
        said = w.next()
        if said == "done":
            break
        assert said and "ok" in said, f"STO-05: {op}: {said}"
        answered = said["i"]
    assert seen == sorted(seen), f"STO-05: a read found an older item than the one before it: {seen}"
    assert which(read(store, at), size) == count - 1


# --- STO-06: no lost change ---------------------------------------------------------------------------------

def test_STO_06_a_put_or_a_removal_takes_effect_only_on_the_version_it_expects(store):
    """STO-06: `expect` None (there is none yet) puts a new record, and is a conflict where there is one; a
    version read before another put is a conflict for a put and a removal, the record left as it was; the
    record's version is not; one that is gone has no version any more."""
    at = {"collection": "things", "key": ["x"]}
    first = store.ok("record.put", **at, value={"n": 1}, expect=None)
    assert store.ok("record.get", **at) == {"value": {"n": 1}, "version": first}
    assert store.error("record.put", **at, value={"n": 9}, expect=None)["kind"] == "conflict"
    second = store.ok("record.put", **at, value={"n": 2}, expect=first)
    assert second != first
    for op, more in (("record.put", {"value": {"n": 9}}), ("record.remove", {})):
        assert store.error(op, **at, **more, expect=first)["kind"] == "conflict", f"STO-06: {op}"
        assert store.ok("record.get", **at) == {"value": {"n": 2}, "version": second}, f"STO-06: {op} changed the record"
    assert store.error("record.remove", **at, expect=None)["kind"] == "conflict"
    assert store.ok("record.remove", **at, expect=second) is True
    for op, more in (("record.put", {"value": {"n": 9}}), ("record.remove", {})):
        assert store.error(op, **at, **more, expect=second)["kind"] == "conflict", f"STO-06: {op} of a record that is gone"
    assert store.ok("record.get", **at) is None


@pytest.mark.parametrize("there", [True, False], ids=["a version", "that there is none"])
@pytest.mark.parametrize("other", ["record.put", "record.remove"])
def test_STO_06_of_two_processes_that_expect_the_same_exactly_one_succeeds(store, there, other):
    """STO-06: 40 times over, two processes at once put different values expecting the same version (or that
    there is none), or one puts and one removes: one is answered, the other told `conflict`, and the record is
    what the one answered made of it."""
    if other == "record.remove" and not there:
        pytest.skip("a removal that expects no record changes nothing")
    a, b = store.worker(), store.worker()
    for n in range(40):
        at = {"collection": "things", "key": [f"r{n}"]}
        expect = store.ok("record.put", **at, value="before") if there else None
        a.tell("ask", op="record.put", args={**at, "value": "a", "expect": expect})
        b.tell("ask", op=other, args={**at, **({"value": "b"} if other == "record.put" else {}), "expect": expect})
        said = [a.next(), b.next()]
        assert sorted("ok" if "ok" in s else s["error"]["kind"] for s in said) == ["conflict", "ok"], f"STO-06: round {n}: {said}"
        found = store.ok("record.get", **at)
        left = "a" if "ok" in said[0] else "b" if other == "record.put" else None
        assert (found and found["value"]) == left, f"STO-06: round {n}: {said} left {found}"


def test_STO_06_no_change_of_four_processes_is_lost(store):
    """STO-06: four processes each add 1 to the same record 25 times, by its version, over again on a conflict:
    100."""
    at = {"collection": "things", "key": ["n"]}
    store.ok("record.put", **at, value=0)
    workers = [store.worker() for _ in range(4)]
    for w in workers:
        w.tell("counts", args=at, times=25)
    assert [w.rest() for w in workers] == [[]] * 4
    assert store.ok("record.get", **at)["value"] == 100


# --- STO-07, STO-08: a log ------------------------------------------------------------------------------------

def test_STO_07_appends_of_several_processes_follow_one_another_whole_where_each_was_answered(store):
    """STO-07: four processes append 60 texts each (from 1 byte to 300 KB): each lies whole right before the
    position its append was answered, and together they are the log."""
    at = {"collection": "lines", "key": ["x"]}
    workers = [store.worker() for _ in range(4)]
    for tag, w in zip("abcd", workers):
        w.tell("appends", args=at, tag=tag, count=60, sizes=[1, 5000, 300_000])
    answered = [w.rest() for w in workers]
    for said in answered:
        assert len(said) == 60 and all("ok" in s for s in said), f"STO-07: {[s for s in said if 'ok' not in s][:3]}"
        ends = [s["ok"] for s in said]
        assert ends == sorted(ends), "STO-07: a process's appends are not in the order they were answered"
    log = store.ok("log.read", **at)
    assert (log["start"], log["end"]) == (0, len(log["data"]))
    end = 0
    for s in sorted((s for said in answered for s in said), key=lambda s: s["ok"]):
        assert s["ok"] == end + len(s["data"]), f"STO-07: {s['data'][:8]!r} was answered {s['ok']}, the one before it {end}"
        assert log["data"][end:s["ok"]] == s["data"], f"STO-07: {s['data'][:8]!r} is not whole at {end}"
        end = s["ok"]
    assert end == log["end"], f"STO-07: the log holds {log['end'] - end} bytes nobody was answered"


def test_STO_08_a_log_read_while_it_grows_is_unbroken_and_holds_what_was_answered(store):
    """STO-08: while another process appends 200 texts of 50 KB, each read from some position, of at most so many
    bytes, is the log's bytes from there without a gap, as many as were asked for or were answered before it."""
    at = {"collection": "lines", "key": ["x"]}
    size, count = 50_000, 200
    w = store.worker()
    w.tell("appends", args=at, tag="x", count=count, sizes=[size])
    whole = b"".join(f"<x{i}:{'x' * size}>".encode() for i in range(count))
    chance = random.Random(8)
    answered = w.next()["ok"]
    while True:
        start, most = chance.randrange(answered), chance.choice([1, 4096, 3 * size, len(whole)])
        got = store.ok("log.read", **at, start=start, most=most)
        assert got["start"] == start, f"STO-08: asked from {start}, answered from {got['start']}"
        assert got["data"] == whole[start:start + len(got["data"])], f"STO-08: what is read from {start} is not the log's bytes there"
        assert min(most, answered - start) <= len(got["data"]) <= most, \
            f"STO-08: {len(got['data'])} bytes from {start}, asked for at most {most}, {answered} answered before"
        assert got["end"] >= max(answered, start + len(got["data"])), got["end"]
        said = w.next()
        if said == "done":
            break
        answered = said["ok"]
    assert store.ok("log.read", **at) == {"start": 0, "data": whole, "end": len(whole)}


# --- STO-09: a process killed ------------------------------------------------------------------------------------

@pytest.mark.parametrize("shape", PUTS)
def test_STO_09_a_process_killed_as_it_puts_leaves_what_was_answered_or_the_next_whole(store, shape):
    """STO-09: six processes, one after another, putting texts of 1 MB until each is killed, at some moment: the
    item is the last one answered or the one after it, whole; nothing else is listed; and it can be put again."""
    op, field, at, read = PUTS[shape]
    size, first, chance = 1_000_000, 0, random.Random(9)
    for _ in range(6):
        w = store.worker()
        w.tell("puts", op=op, args=at, field=field, size=size, first=first, count=10_000, text=shape == "record")
        for _ in range(chance.randint(1, 5)):
            said = w.next()
            assert "ok" in said, f"STO-09: {op}: {said}"
        w.kill()
        last = [said, *w.rest()][-1]["i"]
        found = which(read(store, at), size)
        assert found in (last, last + 1), f"STO-09: put {last} was answered before the kill, and the item is put {found}"
        if shape != "blob":  # a blob's collection has no list
            listed = store.ok(f"{shape}.list", collection=at["collection"])
            keys = [e["key"] for e in listed] if shape == "record" else listed
            assert keys == [["x"]], f"STO-09: what a killed put left is listed: {keys}"
        first = found + 1


def test_STO_09_a_process_killed_as_it_appends_leaves_every_append_answered(store):
    """STO-09: six processes, one after another, appending texts of 200 KB until each is killed: every append
    answered is in the log, whole, after it at most the beginning of the next; and the log can be appended to."""
    at = {"collection": "lines", "key": ["x"]}
    size, whole, chance = 200_000, b"", random.Random(7)
    for tag in "abcdef":
        w = store.worker()
        w.tell("appends", args=at, tag=tag, count=10_000, sizes=[size])
        said = [w.next() for _ in range(chance.randint(1, 5))]
        w.kill()
        said += w.rest()
        assert all("ok" in s for s in said), f"STO-09: {[s for s in said if 'ok' not in s][:2]}"
        whole += b"".join(s["data"] for s in said)
        log = store.ok("log.read", **at)["data"]
        assert log[:len(whole)] == whole, "STO-09: an append that was answered is gone, or not whole"
        after = log[len(whole):]
        following = f"<{tag}{len(said)}:{'x' * size}>".encode()
        assert following.startswith(after), f"STO-09: after the last append answered: {after[:20]!r}… ({len(after)} bytes)"
        whole = log + b"|"
        assert store.ok("log.append", **at, data=b"|") == len(whole), "STO-09: the log cannot be appended to after a kill"


# --- STO-10: limits -------------------------------------------------------------------------------------------------

MOST = 16 * MIB
LIMITS = {
    # an operation, and what it is given to hold n bytes (a record's JSON text has its value's two quotes too)
    "record": ("record.put", {"collection": "things", "key": ["x"]}, lambda n: {"value": "v" * (n - 2)}),
    "append": ("log.append", {"collection": "lines", "key": ["x"]}, lambda n: {"data": b"v" * n}),
    "log.put": ("log.put", {"collection": "lines", "key": ["x"]}, lambda n: {"data": b"v" * n}),
}


def there(store, op, at):
    """The item as it is, whichever its shape."""
    return store.ok("record.get" if op.startswith("record") else "blob.get" if op.startswith("blob") else "log.read", **at)


@pytest.mark.parametrize("case", LIMITS)
def test_STO_10_16_MiB_are_kept_and_one_byte_more_is_too_large(store, case):
    """STO-10: a record's JSON text, an append and a log put anew of 16 MiB are kept; one byte more is refused
    with the kind too_large, and the item is as it was."""
    op, at, given = LIMITS[case]
    store.ok(op, **at, **given(MOST))
    before = there(store, op, at)
    assert store.error(op, **at, **given(MOST + 1))["kind"] == "too_large", f"STO-10: {op}"
    assert there(store, op, at) == before, f"STO-10: the {op} refused changed the item"


def test_STO_10_a_blob_may_be_larger_than_16_MiB_but_not_than_1_GiB(store):
    """STO-10: a blob of 16 MiB and a byte is kept; one of 1 GiB and a byte refused, too_large, the one before
    left. (One of 1 GiB is not put here: it is a gigabyte written to a CI machine's disk.)"""
    at = {"collection": "wholes", "key": ["x"]}
    store.ok("blob.put", **at, data=b"v" * (MOST + 1))
    assert store.error("blob.put", **at, data=bytes(1024 * MIB + 1))["kind"] == "too_large"
    assert store.ok("blob.get", **at) == b"v" * (MOST + 1), "STO-10: the refused blob changed the one before"


def test_STO_10_an_append_past_the_limit_it_names_is_too_large_and_a_log_without_one_grows_on(store):
    """STO-10: an append that makes the log as large as its `limit` is kept; one past it is refused, too_large, the
    log as it was; the same append without a limit is kept, and a log may grow past 16 MiB."""
    at = {"collection": "lines", "key": ["x"]}
    assert store.ok("log.append", **at, data=b"12345", limit=10) == 5
    assert store.ok("log.append", **at, data=b"67890", limit=10) == 10
    assert store.error("log.append", **at, data=b"!", limit=10)["kind"] == "too_large"
    assert store.ok("log.read", **at)["data"] == b"1234567890"
    assert store.ok("log.append", **at, data=b"!") == 11
    assert store.ok("log.append", **at, data=b"v" * MOST) == 11 + MOST
    assert store.ok("log.read", **at, start=-3) == {"start": 8 + MOST, "data": b"vvv", "end": 11 + MOST}


# --- STO-11: failed, never missing ---------------------------------------------------------------------------------------

def failed(err: dict, collection: str, key: str, what: str) -> None:
    assert err["kind"] == "failed", f"STO-11: {what}: {err}"
    assert collection in err["message"] and key in err["message"], f"STO-11: {what}: the message does not name {collection} and {key}: {err}"


def test_STO_11_a_record_that_cannot_be_read_is_failed_and_listed_with_its_error_beside_the_others(opens, home, backend):
    """STO-11: a record that is no JSON: record.get answers `failed`, naming its collection and key, not none; a
    put that expects none does not succeed; record.list answers the two others and names it with its error."""
    service, collection, shape, key, file = BACKENDS[backend].PLACES["record"]
    store = opens(service, {collection: (shape, 1)})
    for k in ("a00000", key, "f00000"):
        store.ok("record.put", collection=collection, key=[k], value={"k": k})
    BACKENDS[backend].spoil(home / storing.STATE / file)
    failed(store.error("record.get", collection=collection, key=[key]), collection, key, "record.get")
    assert store.error("record.put", collection=collection, key=[key], value={}, expect=None)["kind"] in ("failed", "conflict")
    listed = store.ok("record.list", collection=collection)
    assert [e["key"] for e in listed] == [["a00000"], [key], ["f00000"]], f"STO-11: {listed}"
    assert [e.get("value") for e in listed] == [{"k": "a00000"}, None, {"k": "f00000"}], f"STO-11: {listed}"
    assert set(listed[1]) == {"key", "error"}, f"STO-11: {listed[1]}"
    failed(listed[1]["error"], collection, key, "record.list")


BLOCKED = {"record": (("record.get", {}), ("record.put", {"value": 1}), ("record.remove", {})),
           "log": (("log.read", {}), ("log.append", {"data": b"x"}), ("log.put", {"data": b"x"}), ("log.remove", {})),
           "blob": (("blob.get", {}), ("blob.put", {"data": b"x"}), ("blob.remove", {}))}


@pytest.mark.parametrize("shape", BLOCKED)
def test_STO_11_what_the_backend_cannot_carry_out_is_failed_naming_collection_and_key(opens, home, backend, shape):
    """STO-11: an item the backend can neither read, write nor remove: each operation on it answers `failed`,
    naming its collection and key, never none or that there was none."""
    service, collection, shape, key, file = BACKENDS[backend].PLACES[shape]
    store = opens(service, {collection: (shape, 1)})
    store.ok(f"{shape}.put", collection=collection, key=[key], **{"value" if shape == "record" else "data": 1 if shape == "record" else b"x"})
    BACKENDS[backend].block(home / storing.STATE / file)
    for op, more in BLOCKED[shape]:
        failed(store.error(op, collection=collection, key=[key], **more), collection, key, op)


@pytest.mark.parametrize("op", ["record.put", "blob.put", "log.put", "log.append"])
def test_STO_11_an_operation_the_backend_has_no_room_for_leaves_the_item_as_it_was(store, backend, op):
    """STO-11: a put or an append of 4 MiB where the backend has room for one: `failed`, naming collection and
    key; the item is as it was, no part of the new content in it, nothing else is listed, and the next
    operation succeeds."""
    shape = op.split(".")[0]
    at = {"collection": {"record": "things", "blob": "wholes", "log": "lines"}[shape], "key": ["item-x"]}
    field, small, big = ("value", "before", "v" * 4 * MIB) if shape == "record" else ("data", b"before", b"v" * 4 * MIB)
    store.ok(f"{shape}.put", **at, **{field: small})
    before = there(store, op, at)
    w = store.worker()
    BACKENDS[backend].starve(w)
    said = w.ask(op, **at, **{field: big})
    assert "error" in said, f"STO-11: {op} was answered {said}"
    failed(said["error"], at["collection"], "item-x", op)
    assert there(store, op, at) == before, f"STO-11: the {op} that failed changed the item"
    if shape != "blob":
        listed = store.ok(f"{shape}.list", collection=at["collection"])
        assert len(listed) == 1, f"STO-11: what a failed {op} left is listed: {json.dumps(listed, default=str)[:300]}"
    assert "ok" in w.ask(op, **at, **{field: small}), f"STO-11: after the {op} that failed, one with room fails too"
