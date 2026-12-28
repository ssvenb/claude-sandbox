"""REQUIREMENTS.md › Storage port (STO-01..STO-04, STO-12) and SECURITY.md › Storage port (SEC-93..SEC-95): the
operations, fields, answers and errors of the port's vocabulary (ARCHITECTURE.md › The storage port), whose namespace
is whose, and where and how its file backend keeps each item (ARCHITECTURE.md › What each service keeps), asked as a
service asks them (storing.py: `Storage(service, collections, env)`, `.ask(op, args)`). What it guarantees whichever
the backend is test_storage_contract.py's; that the services keep nothing beside it, tests/acceptance/'s (STO-14) and
the services' own (src/orchestration/tests/acceptance/test_kept_state.py)."""
import json
import os
import shutil
import stat
import subprocess

import pytest

from support.harness import load

storing = load("src/orchestration/tests/acceptance/storing.py")
STATE = storing.STATE
MIB = storing.MIB


@pytest.fixture
def opens(home):
    """`opens(service, collections)`: a Store on the port's own backend."""
    stores = []

    def go(service=storing.SERVICE, collections=None):
        stores.append(storing.Store(home, service, collections))
        return stores[-1]
    yield go
    for s in stores:
        s.close()


@pytest.fixture
def store(opens):
    return opens()


def tree(home) -> dict:
    """Every file and directory under HOME: {path: what is in it, or None for a directory}."""
    return {str(p.relative_to(home)): p.read_bytes() if p.is_file() else None for p in sorted(home.rglob("*"))}


# --- STO-01: the vocabulary --------------------------------------------------------------------------------

def test_STO_01_the_operations_on_a_record_answer_in_the_ports_terms(store):
    """STO-01: record.put answers the new version, a text; record.get {value, version}, or none; record.list each
    record {key, value, version}, in the order of their keys, `under` the first parts of a key; record.remove
    whether there was one. A value is any JSON value, null among them."""
    at = {"collection": "things", "key": ["x"]}
    assert store.ok("record.get", **at) is None and store.ok("record.remove", **at) is False
    assert store.ok("record.list", collection="things") == []
    for value in ({"a": [1, 2.5, None, True, "é\n"], "b": {}}, None, "text", 0, []):
        version = store.ok("record.put", **at, value=value)
        assert isinstance(version, str) and version, f"STO-01: record.put answers its version: {version!r}"
        assert store.ok("record.get", **at) == {"value": value, "version": version}
    keys = [["b", "a"], ["a-b", "z"], ["a/b", "z"], ["a", "c"], ["a", "b/c"], ["a", "b"]]
    versions = {tuple(k): store.ok("record.put", collection="pairs", key=k, value=k) for k in keys}
    said = [{"key": k, "value": k, "version": versions[tuple(k)]} for k in sorted(keys)]
    assert store.ok("record.list", collection="pairs") == said
    assert store.ok("record.list", collection="pairs", under=["a"]) == [e for e in said if e["key"][0] == "a"]
    assert store.ok("record.list", collection="pairs", under=["none"]) == []
    assert store.ok("record.remove", **at) is True and store.ok("record.get", **at) is None


def test_STO_01_the_operations_on_a_log_answer_in_the_ports_terms(store):
    """STO-01: log.append and log.put answer the position after what was put; log.read {start, data, end} from
    `start` (negative: that many bytes before the end), at most `most` bytes, or none; log.list the keys, in
    their order; log.remove whether there was one."""
    at = {"collection": "lines", "key": ["x"]}
    assert store.ok("log.read", **at) is None and store.ok("log.remove", **at) is False
    assert store.ok("log.append", **at, data=b"one\n") == 4
    assert store.ok("log.append", **at, data=b"\xfftwo") == 8
    whole = b"one\n\xfftwo"
    assert store.ok("log.read", **at) == {"start": 0, "data": whole, "end": 8}
    assert store.ok("log.read", **at, start=2, most=3) == {"start": 2, "data": whole[2:5], "end": 8}
    assert store.ok("log.read", **at, start=-3) == {"start": 5, "data": b"two", "end": 8}
    assert store.ok("log.read", **at, start=-100) == {"start": 0, "data": whole, "end": 8}
    assert store.ok("log.put", **at, data=b"new") == 3
    assert store.ok("log.read", **at) == {"start": 0, "data": b"new", "end": 3}
    keys = [["b", "a"], ["a-b", "z"], ["a/b", "z"], ["a", "c"]]
    for k in keys:
        store.ok("log.append", collection="duos", key=k, data=b"")
    assert store.ok("log.list", collection="duos") == sorted(keys)
    assert store.ok("log.list", collection="duos", under=["a"]) == [["a", "c"]]
    assert store.ok("log.read", collection="duos", key=["a", "c"]) == {"start": 0, "data": b"", "end": 0}
    assert store.ok("log.remove", **at) is True and store.ok("log.read", **at) is None


def test_STO_01_the_operations_on_a_blob_answer_in_the_ports_terms(store):
    """STO-01: blob.put answers nothing; blob.get the bytes, or none; blob.remove whether there was one."""
    at = {"collection": "wholes", "key": ["x"]}
    assert store.ok("blob.get", **at) is None and store.ok("blob.remove", **at) is False
    for data in (b"\0\xff one", b""):
        assert store.ok("blob.put", **at, data=data) is None
        assert store.ok("blob.get", **at) == data
    assert store.ok("blob.remove", **at) is True and store.ok("blob.get", **at) is None


# --- STO-02, STO-03: whose it is, and where ------------------------------------------------------------------

def test_STO_02_a_services_namespace_is_its_own(opens):
    """STO-02: two services with a collection of one name: neither reads, lists, changes nor removes what the
    other put; no field names a namespace, and no key leads out of one."""
    one, other = opens("agent"), opens("credentials")
    at = {"collection": "things", "key": ["x"]}
    one.ok("record.put", **at, value="agent's")
    assert other.ok("record.get", **at) is None and other.ok("record.list", collection="things") == []
    assert other.ok("record.remove", **at) is False
    other.ok("record.put", **at, value="credentials'")
    assert one.ok("record.get", **at)["value"] == "agent's"
    for field in ("namespace", "service"):
        assert one.error("record.get", **at, **{field: "credentials"})["kind"] == "refused"
    assert one.error("record.get", collection="things", key=["../../credentials/things/x"])["kind"] == "refused"


def test_STO_03_the_items_are_files_under_HOME_whatever_the_environment_says(home, monkeypatch):
    """STO-03: the port opened with no word of a backend, XDG_STATE_HOME elsewhere: every item is under
    $HOME/.local/state/claude-sandbox, nothing anywhere else."""
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "elsewhere"))
    store = storing.Store(home)
    store.ok("record.put", collection="things", key=["x"], value="kept-7")
    store.ok("log.append", collection="lines", key=["x"], data=b"kept-7")
    store.ok("blob.put", collection="wholes", key=["x"], data=b"kept-7")
    files = {p: data for p, data in tree(home).items() if data is not None}
    assert len([p for p, data in files.items() if b"kept-7" in data]) == 3, f"STO-03: {sorted(files)}"
    assert all(p.startswith(STATE + "/") for p in files), f"STO-03: {sorted(files)}"


# --- STO-04: what is not in the vocabulary ----------------------------------------------------------------------

THING, LINE, WHOLE = ({"collection": c, "key": ["x"]} for c in ("things", "lines", "wholes"))
NOT_IN_IT = {
    # {case: (operation, fields, what the refusal names)}
    "op-record.update": ("record.update", {**THING, "value": 1}, "record.update"),
    "op-file.read": ("file.read", {"path": "/etc/hostname"}, "file.read"),
    "op-blob.list": ("blob.list", {"collection": "wholes"}, "blob.list"),
    "op-lock": ("record.lock", THING, "record.lock"),
    "field-path": ("record.get", {**THING, "path": "/etc/hostname"}, "path"),
    "field-mode": ("record.put", {**THING, "value": 1, "mode": 0o644}, "mode"),
    "field-limit-of-another": ("log.put", {**LINE, "data": b"", "limit": 1}, "limit"),
    "field-expect-of-another": ("blob.put", {**WHOLE, "data": b"", "expect": None}, "expect"),
    "collection-undeclared": ("record.get", {"collection": "sessions", "key": ["x"]}, "sessions"),
    "shape-log-on-a-record": ("log.append", {**THING, "data": b"x"}, "things"),
    "shape-record-on-a-blob": ("record.get", WHOLE, "wholes"),
    "shape-blob-on-a-log": ("blob.get", LINE, "lines"),
    "shape-list-on-a-blob": ("log.list", {"collection": "wholes"}, "wholes"),
    "key-too-few-parts": ("record.get", {"collection": "pairs", "key": ["only"]}, "pairs"),
    "key-too-many-parts": ("log.read", {"collection": "lines", "key": ["a", "b"]}, "lines"),
    "key-no-part": ("blob.get", {"collection": "wholes", "key": []}, "wholes"),
    "under-too-many-parts": ("record.list", {"collection": "pairs", "under": ["a", "b", "c"]}, "pairs"),
    "part-of-under": ("record.list", {"collection": "pairs", "under": ["../x"]}, "../x"),
    "value-a-set": ("record.put", {**THING, "value": {"s": {1, 2}}}, "value"),
    "value-bytes": ("record.put", {**THING, "value": b"x"}, "value"),
    "value-nan": ("record.put", {**THING, "value": [float("nan")]}, "value"),
}
BAD_PARTS = {"empty": "", "201": "a" * 201, "dot": ".hidden", "dash": "-x", "slash": "/abs", "dots": "a/../b", "dots-within": "a..b",
             "slashes": "a//b", "space": "a b", "umlaut": "ä", "plus": "a+b", "newline": "a\n", "nul": "a\0b", "no-text": 7}
GOOD_PARTS = ["a" * 200, "0", "_x", "A.b-c_d/e.f", "a/", "x.json", "run.json"]


def refused_untouched(home, store, op, fields, named) -> None:
    """The kind `refused`, naming `named`, and the backend asked nothing: what is kept is as it was, unread too."""
    for w, shape in (("things", "record"), ("lines", "log"), ("wholes", "blob")):
        store.ok(f"{shape}.put", collection=w, key=["x"], **({"value": 1} if shape == "record" else {"data": b"1"}))
    before, times = tree(home), {p: p.lstat().st_mtime_ns for p in home.rglob("*")}
    err = store.error(op, **fields)
    assert err["kind"] == "refused", f"STO-04: {op}: {err}"
    assert named in err["message"], f"STO-04: {op}: the refusal does not name {named!r}: {err}"
    assert tree(home) == before and {p: p.lstat().st_mtime_ns for p in home.rglob("*")} == times, f"STO-04: {op}: the backend was asked"


@pytest.mark.parametrize("case", NOT_IN_IT)
def test_STO_04_what_the_vocabulary_has_not_is_refused_by_name(home, store, case):
    """STO-04: an operation or a field the vocabulary does not have, a collection not declared, an operation of
    another shape, a key of another number of parts, a value that is not JSON: `refused`, naming it, the
    backend asked nothing."""
    refused_untouched(home, store, *NOT_IN_IT[case])


@pytest.mark.parametrize("part", BAD_PARTS)
def test_STO_04_a_part_of_a_key_that_breaks_the_rule_is_refused_by_name(home, store, part):
    """STO-04: a part that is not 1 to 200 letters, digits, _ . - and /, starts with . - or /, or holds .. or //,
    whichever place it has in the key: `refused`, naming it."""
    bad = BAD_PARTS[part]
    named = str(bad).split("\0")[0].strip()[:3]
    for op, fields in (("record.get", {"collection": "things", "key": [bad]}), ("record.put", {"collection": "pairs", "key": ["a", bad], "value": 1}),
                       ("log.append", {"collection": "lines", "key": [bad], "data": b"x"}), ("blob.remove", {"collection": "wholes", "key": [bad]})):
        refused_untouched(home, store, op, fields, named)


def test_STO_04_parts_at_the_limits_of_the_rule_are_items_of_their_own(store):
    """STO-04: 200 characters, a / in a part, and names a file might have are taken, each an item of its own."""
    for part in GOOD_PARTS:
        for op, collection, field, value in (("record", "things", "value", part), ("log", "lines", "data", part.encode()),
                                             ("blob", "wholes", "data", part.encode())):
            store.ok(f"{op}.put", collection=collection, key=[part], **{field: value})
    assert store.ok("record.list", collection="things") == [
        {"key": [p], "value": p, "version": store.ok("record.get", collection="things", key=[p])["version"]} for p in sorted(GOOD_PARTS)]
    assert store.ok("log.list", collection="lines") == [[p] for p in sorted(GOOD_PARTS)]
    assert [store.ok("blob.get", collection="wholes", key=[p]) for p in GOOD_PARTS] == [p.encode() for p in GOOD_PARTS]


# --- STO-12: where each item lies --------------------------------------------------------------------------------

RUN, SESSION, RUN_ID = "0a1b2c-1a2b3c4d", "0a1b2c3d", "a1b2c3"
DIRECTORIES = {"sandbox": "sessions", "agent": "agent", "credentials": "credentials", "plugin-data": "plugin-data",
               "credproxy": "credproxy", "delegation": "delegation"}
PLACES = {
    # ARCHITECTURE.md's table: {id: (service, collection, shape, key, the item's file)}
    **{f"{service}-runs": (service, "runs", "record", [RUN], f"{folder}/runs/{RUN}/run.json") for service, folder in DIRECTORIES.items()},
    "sessions": ("sandbox", "sessions", "record", [SESSION], f"sessions/{SESSION}/meta.json"),
    "conversations": ("sandbox", "conversations", "blob", [SESSION], f"sessions/{SESSION}/state.json"),
    "output": ("sandbox", "output", "log", [SESSION], f"sessions/{SESSION}/out"),
    "exits": ("sandbox", "exits", "record", [SESSION], f"sessions/{SESSION}/exit"),
    "tied": ("sandbox", "tied", "record", [RUN], f"sessions/runs/{RUN}/tied.json"),
    "run-records": ("sandbox", "run-records", "record", [RUN_ID], f"runs/{RUN_ID}.json"),
    "offers": ("sandbox", "offers", "record", ["offers"], "sessions/offers.json"),
    "homes": ("agent", "homes", "record", [RUN], f"agent/runs/{RUN}/home.json"),
    "run-entries": ("plugin-data", "run-entries", "log", ["keeper", RUN, "notes/a"], f"plugin-data/runs/{RUN}/entries/keeper/notes+a"),
    "entries": ("plugin-data", "entries", "log", ["keeper", "notes/a"], "plugin-data/plugins/keeper/notes+a"),
    "a-collection-it-does-not-list": ("agent", "marks", "record", ["a/b", "c"], "agent/marks/a+b/c"),
}
KEPT = {"exits": -9}  # what this file holds: a number; the others an object, or bytes


def item(where: str) -> tuple:
    """What an installation keeps there: (the field's name, its value, the file's bytes)."""
    shape = PLACES[where][2]
    if shape != "record":
        return "data", b"\x1e{\"type\": \"text\"}\nplain \xff\n", b"\x1e{\"type\": \"text\"}\nplain \xff\n"
    value = KEPT.get(where, {"id": "x", "nested": {"list": [1, None, "é"]}})
    return "value", value, json.dumps(value).encode()


def read(store, shape, collection, key):
    said = store.ok({"record": "record.get", "log": "log.read", "blob": "blob.get"}[shape], collection=collection, key=key)
    return said if shape == "blob" or said is None else said["value" if shape == "record" else "data"]


@pytest.mark.parametrize("where", PLACES)
def test_STO_12_an_item_an_installation_already_has_is_read_where_it_lies(home, opens, where):
    """STO-12: a file as the services kept it before there was a port, at the place ARCHITECTURE.md gives for its
    collection, beside what is no item there (the socket a service left there before it had an address, a lock, the process ID and the socket a session's
    holder left before SVC-82, a run's other files): read, listed alone, and put again there."""
    service, collection, shape, key, place = PLACES[where]
    field, value, data = item(where)
    file = home / STATE / place
    file.parent.mkdir(parents=True, mode=0o700)
    file.write_bytes(data)
    for beside in (home / STATE / DIRECTORIES[service] / "daemon.sock", file.parent / ".lock", file.parent / ".sweep.lock",
                   *(home / STATE / "sessions" / SESSION / name for name in ("pid", "sock") if service == "sandbox")):
        beside.parent.mkdir(parents=True, exist_ok=True)
        beside.touch()
    store = opens(service, {collection: (shape, len(key))})
    assert read(store, shape, collection, key) == value, f"STO-12: {place}"
    if shape != "blob":
        listed = store.ok(f"{shape}.list", collection=collection)
        assert [e["key"] for e in listed] == [key] if shape == "record" else listed == [key], f"STO-12: {listed}"
    new = {"new": 1} if shape == "record" else b"new"
    store.ok(f"{shape}.put", collection=collection, key=key, **{field: new})
    kept = file.read_bytes()
    assert (json.loads(kept) if shape == "record" else kept) == new, f"STO-12: put anew, but {place} holds {kept[:80]!r}"


@pytest.mark.parametrize("where", PLACES)
def test_STO_12_SEC_93_an_item_put_lies_at_its_place_for_the_user_alone(home, opens, where):
    """STO-12, SEC-93: put into an empty HOME, under a umask that takes nothing away: the item's file is where
    ARCHITECTURE.md says, mode 0600, every directory from claude-sandbox down to it 0700."""
    service, collection, shape, key, place = PLACES[where]
    field, value, _ = item(where)
    w = opens(service, {collection: (shape, len(key))}).worker()
    w.tell("umask", mask=0)
    w.next()
    said = w.ask(f"{shape}.put", collection=collection, key=key, **{field: value})
    assert "ok" in said, f"STO-12: {said}"
    file = home / STATE / place
    assert file.is_file(), f"STO-12: nothing at {place}: {sorted(tree(home))}"
    kept = file.read_bytes()
    assert (json.loads(kept) if shape == "record" else kept) == value
    modes(home, file)


def modes(home, file) -> None:
    """SEC-93: the file 0600, the directories above it up to claude-sandbox 0700."""
    assert stat.S_IMODE(file.stat().st_mode) == 0o600, f"SEC-93: {file} is {oct(stat.S_IMODE(file.stat().st_mode))}"
    folder = file.parent
    while folder != (home / STATE).parent:
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700, f"SEC-93: {folder} is {oct(stat.S_IMODE(folder.stat().st_mode))}"
        folder = folder.parent


# --- SEC-93: tightened at the next write ----------------------------------------------------------------------------

@pytest.mark.parametrize("op, where", [("record.put", "run-records"), ("blob.put", "conversations"), ("log.put", "entries"),
                                       ("log.append", "run-entries")])
def test_SEC_93_a_file_and_directories_open_to_others_are_tightened_by_the_next_write(home, opens, op, where):
    """SEC-93: an item from before the port in a file of mode 0644, in directories of mode 0755 from claude-sandbox
    down: after a put, or an append, 0600 and 0700."""
    service, collection, shape, key, place = PLACES[where]
    field, value, data = item(where)
    file = home / STATE / place
    file.parent.mkdir(parents=True)
    file.write_bytes(data)
    file.chmod(0o644)
    folder = file.parent
    while folder != (home / STATE).parent:
        folder.chmod(0o755)
        folder = folder.parent
    opens(service, {collection: (shape, len(key))}).ok(op, collection=collection, key=key, **{field: value})
    modes(home, file)


# --- SEC-94: nothing through a link, or in what is not the user's --------------------------------------------------------

RECORDS = {"run-records": ("record", 1)}
WAYS = {"the state directory": "", "a directory on the way": "runs", "the item's file": f"runs/{RUN_ID}.json"}
ASKED = (("record.get", {}), ("record.put", {"value": "new"}), ("record.remove", {}))


def refuses(home, store, there, elsewhere) -> None:
    """Every operation on the record answers `failed`, naming what is in the way: a directory by its name or its path,
    the file by its path or by the item's collection and key; what is `elsewhere` is neither told nor touched."""
    before = tree(elsewhere)
    is_file = there.suffix == ".json"

    def check(op, err) -> None:
        said = err["message"]
        named = str(there) in said or ("run-records" in said and RUN_ID in said) if is_file else there.name in said
        assert err["kind"] == "failed", f"SEC-94: {op}: {err}"
        assert named, f"SEC-94: {op}: the message does not name {there}: {err}"
        assert "theirs-7" not in said, f"SEC-94, SEC-95: {op}: {err}"
    for op, more in ASKED:
        check(op, store.error(op, collection="run-records", key=[RUN_ID], **more))
    if is_file:
        [listed] = store.ok("record.list", collection="run-records")
        assert listed["key"] == [RUN_ID] and "error" in listed, f"SEC-94: record.list: {listed}"
        check("record.list", listed["error"])
    else:
        check("record.list", store.error("record.list", collection="run-records"))
    assert tree(elsewhere) == before, "SEC-94: something was written through it"


@pytest.mark.parametrize("way", WAYS)
def test_SEC_94_nothing_is_read_or_written_through_a_symbolic_link(home, opens, way):
    """SEC-94: the state directory, the directory `runs` in it or the record's file is a symbolic link to a place
    that has all of it: get, put, remove and list answer `failed`, naming it, and what it leads to is not
    changed."""
    there = home / STATE / WAYS[way] if WAYS[way] else home / STATE
    elsewhere = home / "elsewhere"
    (elsewhere / "runs").mkdir(parents=True)
    (elsewhere / f"runs/{RUN_ID}.json").write_text('"theirs-7"')
    there.parent.mkdir(parents=True)
    there.symlink_to(elsewhere / WAYS[way])
    refuses(home, opens("sandbox", RECORDS), there, elsewhere)


@pytest.mark.parametrize("way", WAYS)
def test_SEC_94_nothing_is_read_or_written_in_what_is_not_the_users(home, opens, way):
    """SEC-94: the same of a directory or a file that is another user's (root's, open to everyone), which only
    root can make: where the tests may use sudo, as CI's may."""
    if shutil.which("sudo") is None or subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
        pytest.skip("no sudo here to make a file that is another user's")
    there = home / STATE / WAYS[way] if WAYS[way] else home / STATE
    (home / STATE / "runs").mkdir(parents=True)
    (home / STATE / f"runs/{RUN_ID}.json").write_text('"theirs-7"')
    there.chmod(0o777)
    subprocess.run(["sudo", "-n", "chown", "0:0", str(there)], check=True)
    try:
        refuses(home, opens("sandbox", RECORDS), there, home / STATE)
    finally:
        subprocess.run(["sudo", "-n", "chown", f"{os.getuid()}:{os.getgid()}", str(there)], check=True)


# --- SEC-95: an item's content is a secret ----------------------------------------------------------------------------------

def test_SEC_95_no_content_of_an_item_is_in_an_error_or_a_diagnostic(home, opens):
    """SEC-95: puts that are too large, that conflict, whose value is no JSON and that the disk has no room for, a
    record that is no JSON read and listed, with diagnostics at debug: no message and no line of the process's
    standard error holds what was put or kept."""
    secret = "hunter2-very-secret"
    store = opens("sandbox", {**RECORDS, "output": ("log", 1), "conversations": ("blob", 1)})
    at = {"collection": "run-records", "key": [RUN_ID]}
    store.ok("record.put", **at, value={"environment": {"TOKEN": secret}})
    spoiled = home / STATE / "runs/f00000.json"
    spoiled.write_text('{"environment": {"TOKEN": "' + secret)
    w = store.worker(CLAUDE_SANDBOX_LOG="debug")
    said = {"conflict": w.ask("record.put", **at, value=secret, expect="another"),
            "too large": w.ask("record.put", **at, value=secret * MIB),
            "too large an append": w.ask("log.append", collection="output", key=[SESSION], data=secret.encode() * MIB),
            "past the limit": w.ask("log.append", collection="output", key=[SESSION], data=secret.encode(), limit=3),
            "unread": w.ask("record.get", collection="run-records", key=["f00000"]),
            "listed": w.ask("record.list", collection="run-records")}
    w.tell("starve", size=100_000)
    w.next()
    said["no room"] = w.ask("record.put", **at, value=secret * 100_000)
    said["no room for a blob"] = w.ask("blob.put", collection="conversations", key=[SESSION], data=secret.encode() * 100_000)
    said["listed"] = next(e for e in said.pop("listed")["ok"] if e["key"] == ["f00000"])
    kinds = {what: s.get("error", {}).get("kind") for what, s in said.items()}
    assert kinds == {"conflict": "conflict", "too large": "too_large", "too large an append": "too_large", "past the limit": "too_large",
                     "unread": "failed", "listed": "failed", "no room": "failed", "no room for a blob": "failed"}, kinds
    said["no JSON"] = {"error": store.error("record.put", **at, value={"TOKEN": secret, "x": {1}})}
    for what, s in said.items():
        assert secret not in json.dumps(s), f"SEC-95: {what}: {s['error']['message'][:300]}"
        if what != "no JSON":
            assert any(k in s["error"]["message"] for k in (RUN_ID, "f00000", SESSION)), f"SEC-95: {what}: the item is not named: {s}"
    logged = w.close()
    assert secret not in logged, f"SEC-95: in the diagnostics:\n{logged[:3000]}"
