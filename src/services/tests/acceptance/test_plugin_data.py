"""Acceptance tests of REQUIREMENTS.md › Services › The plugin data service (DATA-01..DATA-09), PLG-53,
SECURITY.md's DATA-11 and DATA-12, and the service-wide requirements (SVC-02, SVC-10, SVC-12, SVC-15,
SVC-28, SVC-31, SVC-34..SVC-37) as they hold of the plugin data service: its daemon started as its
unit starts it (service.json's command) and spoken to on its socket as any client would
(acceptance/services.py), the run opened and closed by the driver (open_run, close_run, forget_run);
and a run end to end (conftest.py's `cred`) whose plugins keep entries through `run.data`, read back
by their sources through `view.data`.

The wire, as agreed for part 2 (its ops' names are the helpers', PLG-53):

    put     {scope, key, data, run?}      get     {scope, key, run?}      list   {scope, prefix?, run?}
    remove  {scope, key, run?}            append  {scope, key, line, run?} path  {scope, key, run?}

`scope` is "run" or "plugin"; `data` and `line` are text. `run` is the run's id as the services have
it (`<RUN_ID>-<8 hex>`): a run's caller (`plugin:<name>@<run>`) may leave it out (its own run) and is
refused any other (DATA-11, SVC-31); a polling job (`plugin:<name>`) names it for a run's entry, and
its `list` of the scope "run" without one answers its plugin's entries of every run, each with its
run's id ({run: [key, …]} or [{"run", "key"}, …])."""
import json
import os
import stat
from pathlib import Path

import pytest

from acceptance.services import (DATA, STATE, ask, close_run, data_folder, let_go, manifest, manifest_file, open_run,
                                 pairs, run_entries, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
OPS = ("put", "get", "list", "remove", "append", "path")
RUN, OTHER, CLOSED = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b", "0f0f0f-00000000"
KEEPER = f"plugin:keeper@{RUN}"
SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}


def ok(said, what=""):
    assert isinstance(said, dict) and set(said) == {"ok"}, f"{what}: {said}"
    return said["ok"]


def error(said, kind=None):
    """The error of an answer, checked to be SVC-14's and SVC-18's shape."""
    assert isinstance(said, dict) and set(said) == {"error"}, f"not an error answer: {said}"
    err = said["error"]
    assert isinstance(err, dict) and err.get("kind") in KINDS and isinstance(err.get("message"), str), said
    if kind is not None:
        assert err["kind"] == kind, f"expected the kind {kind}: {said}"
    return err


def up(d):
    """The daemon, checked to run (the `data` fixture starts none where service.json is missing)."""
    assert d.proc is not None, f"SVC-02: {manifest_file(data_folder())} is missing: no plugin data service to ask"
    return d


def call(d, identity, op, **args):
    return ask(up(d).home, op, args, identity)


def opened(d, run):
    """The run opened by the driver (SVC-34) and held open as its process holds it (SVC-76), until let_go()."""
    ok(open_run(up(d).home, run, {"HOME": str(d.home), "PATH": os.environ["PATH"]}, DATA), f"open_run {run}")


def args_of(op, key="k"):
    return {"put": {"scope": "run", "key": key, "data": "d"}, "get": {"scope": "run", "key": key},
            "list": {"scope": "run"}, "remove": {"scope": "run", "key": key},
            "append": {"scope": "run", "key": key, "line": "l"}, "path": {"scope": "run", "key": key}}[op]


# --- SVC-02, SVC-10, SVC-12, SVC-15 -------------------------------------------------------------------

def test_SVC_02_the_plugin_data_service_declares_its_user_unit_in_its_own_service_json():
    """SVC-02: src/services/plugin_data/service.json gives the unit's name, description and command."""
    found = manifest(data_folder())
    assert found is not None, f"SVC-02: {manifest_file(data_folder())} is missing"
    assert isinstance(found.get("name"), str) and found["name"].endswith(".service"), found
    assert found["name"] != (manifest() or {}).get("name"), "SVC-02: the credentials service's unit"
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found



def test_SVC_15_PLG_53_DATA_05_hello_lists_put_get_list_remove_append_path_for_plugins_and_polling_jobs(data):
    """SVC-15: hello names the service (plugin-data); PLG-53: its ops put, get, list, remove, append
    and path, each taking a scope, a key (list: an optional prefix instead), put its data and append its
    line, as text, and an optional run; DATA-05: callable by a run's plugin and a polling job, never by
    a run's container."""
    with up(data).wire() as w:
        hello = ok(w.call("hello"))
    assert hello.get("service") == "plugin-data" and hello.get("v") == 1, hello
    ops = hello["ops"]
    assert set(OPS) <= set(ops), f"PLG-53: missing {sorted(set(OPS) - set(ops))}"
    for name in OPS:
        op = ops[name]
        assert {"plugin", "poll"} <= set(op["callers"]) and "container" not in op["callers"], (name, op)
        args = op["args"]
        assert args.get("scope") == {"type": "string", "required": True}, (name, args)
        assert args.get("run") == {"type": "string", "required": False}, (name, args)
        if name == "list":
            assert args.get("prefix", {}).get("type") == "string" and not args["prefix"]["required"], args
        else:
            assert args.get("key") == {"type": "string", "required": True}, (name, args)
    assert ops["put"]["args"].get("data") == {"type": "string", "required": True}, ops["put"]
    assert ops["append"]["args"].get("line") == {"type": "string", "required": True}, ops["append"]


# --- SVC-28, SVC-31 -------------------------------------------------------------------------------

def test_SVC_31_a_runs_plugin_whose_run_is_not_open_is_refused_each_op_naming_caller_and_op(data):
    """SVC-31: plugin:keeper@<run> while its run is not open: each data op refused, naming both."""
    for op in OPS:
        err = error(call(data, KEEPER, op, **args_of(op)), "refused")
        assert KEEPER in err["message"] and op in err["message"], (op, err)


def test_SVC_28_a_token_that_is_not_valid_is_refused_by_the_plugin_data_service(data):
    """SVC-28: a token of another key: refused, naming the op and saying the token is not valid."""
    import hashlib
    import hmac
    opened(data, RUN)
    bad = KEEPER + "." + hmac.new(b"k" * 32, KEEPER.encode(), hashlib.sha256).hexdigest()
    with data.wire(bad) as w:
        ok(w.call("hello"))
        err = error(w.call("get", args_of("get")), "refused")
    assert "get" in err["message"] and "not valid" in err["message"], err


# --- DATA-01, DATA-02, DATA-03 ---------------------------------------------------------------------

def test_DATA_01_DATA_02_entries_are_put_got_listed_and_removed_in_two_scopes(data):
    """DATA-01: a key in the scope `run` and the same key in `plugin` are two entries; DATA-02: put keeps
    the data (a second put replaces it), get answers it, list answers the scope's keys (with a prefix:
    those that start with it), remove removes one, and removing a key never put changes nothing."""
    opened(data, RUN)

    def do(op, **args):
        return ok(call(data, KEEPER, op, **args), f"{op} {args}")
    do("put", scope="run", key="k", data="r1")
    do("put", scope="plugin", key="k", data="p1")
    assert do("get", scope="run", key="k") == "r1"
    assert do("get", scope="plugin", key="k") == "p1"
    do("put", scope="run", key="k", data="r2")
    assert do("get", scope="run", key="k") == "r2", "DATA-02: a second put does not replace the first"
    assert do("get", scope="plugin", key="k") == "p1", "DATA-01: the scopes share an entry"
    for key in ("logs/a", "logs/b", "other"):
        do("put", scope="run", key=key, data=key)
    assert sorted(do("list", scope="run")) == ["k", "logs/a", "logs/b", "other"]
    assert sorted(do("list", scope="run", prefix="logs/")) == ["logs/a", "logs/b"]
    do("remove", scope="run", key="logs/a")
    assert sorted(do("list", scope="run")) == ["k", "logs/b", "other"]
    do("remove", scope="run", key="never-put")
    assert sorted(do("list", scope="run")) == ["k", "logs/b", "other"]
    assert do("list", scope="plugin") == ["k"]


@pytest.mark.parametrize("scope", ["run", "plugin"])
def test_DATA_03_append_makes_the_entry_and_adds_each_line_at_its_end(data, scope):
    """DATA-03: append to a key with no entry makes it; each later line goes at its end (a log)."""
    opened(data, RUN)
    for line in ("one", "two", "three"):
        ok(call(data, KEEPER, "append", scope=scope, key="broker.log", line=line), line)
    got = ok(call(data, KEEPER, "get", scope=scope, key="broker.log"))
    assert got.splitlines() == ["one", "two", "three"], f"DATA-03: {got!r}"


# --- DATA-04, DATA-12 ------------------------------------------------------------------------------

@pytest.mark.parametrize("scope", ["run", "plugin"])
def test_DATA_04_DATA_12_path_answers_a_working_copy_kept_in_step_for_the_user_alone(data, scope):
    """DATA-04: path answers the path of a file that holds the entry's data, one of the service's working files
    (`files`, ARCHITECTURE.md › What stays out of the port), 0600 in directories of mode 0700, the user's; a later
    put, append and removal of the entry, and a put after that, are in it once they are answered; an entry
    there is not: none."""
    opened(data, RUN)
    assert ok(call(data, KEEPER, "path", scope=scope, key="ssh/known_hosts")) is None, "DATA-04: a path of no entry"
    ok(call(data, KEEPER, "put", scope=scope, key="ssh/known_hosts", data="host-key-1\n"))
    path = Path(ok(call(data, KEEPER, "path", scope=scope, key="ssh/known_hosts")))
    root = data.home / STATE / "plugin-data"
    own = root / "runs" / RUN / "files/keeper" if scope == "run" else root / "files/keeper"
    assert own in path.parents, f"DATA-04: {path} is no working copy in {own}"
    assert path.read_text() == "host-key-1\n"
    st = path.lstat()
    assert stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.getuid(), \
        f"DATA-04: {path} is {oct(stat.S_IMODE(st.st_mode))}"
    for folder in [path.parent, *[p for p in path.parent.parents if root in p.parents or p == root]]:
        st = folder.lstat()
        assert stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o700 and st.st_uid == os.getuid(), \
            f"DATA-04, DATA-12: {folder} is {oct(stat.S_IMODE(st.st_mode))}"
    ok(call(data, KEEPER, "put", scope=scope, key="ssh/known_hosts", data="host-key-2\n"))
    assert path.read_text() == "host-key-2\n", "DATA-04: a put that was answered is not in the copy"
    ok(call(data, KEEPER, "append", scope=scope, key="ssh/known_hosts", line="host-key-3"))
    assert path.read_text() == "host-key-2\nhost-key-3\n", "DATA-04: an append that was answered is not in the copy"
    ok(call(data, KEEPER, "remove", scope=scope, key="ssh/known_hosts"))
    assert not path.exists(), "DATA-04: the entry is removed, and its copy is there"
    assert ok(call(data, KEEPER, "path", scope=scope, key="ssh/known_hosts")) is None
    ok(call(data, KEEPER, "put", scope=scope, key="ssh/known_hosts", data="host-key-4\n"))
    assert path.exists() and path.read_text() == "host-key-4\n", "DATA-04: put again after its removal, it is not in the copy"
    assert ok(call(data, KEEPER, "path", scope=scope, key="ssh/known_hosts")) == str(path)


@pytest.mark.parametrize("scope", ["run", "plugin"])
def test_DATA_04_the_entry_is_kept_apart_from_its_working_copy(data, scope):
    """DATA-04, STO-01: the file path answers is a copy, which the plugin only reads: written over all the same, the
    entry is as it was put."""
    opened(data, RUN)
    ok(call(data, KEEPER, "put", scope=scope, key="key", data="kept"))
    Path(ok(call(data, KEEPER, "path", scope=scope, key="key"))).write_text("written over")
    assert ok(call(data, KEEPER, "get", scope=scope, key="key")) == "kept", "DATA-04: the path is the entry's own file"


def test_DATA_04_a_runs_working_copies_go_as_it_closes_and_its_entries_stay(data):
    """DATA-04, SVC-35, DATA-08: the run closed: the working copy of its entry is gone, that of the plugin's own is
    there and still in step; the run's entry is kept, and has a copy again for the run opened anew."""
    opened(data, RUN)
    paths = {}
    for scope in ("run", "plugin"):
        ok(call(data, KEEPER, "put", scope=scope, key="key", data="kept"))
        paths[scope] = Path(ok(call(data, KEEPER, "path", scope=scope, key="key")))
    ok(close_run(data.home, RUN, DATA))
    assert not paths["run"].exists(), "DATA-04, SVC-35: the closed run's working copy is still there"
    ok(call(data, "plugin:keeper", "put", scope="plugin", key="key", data="later"))
    assert paths["plugin"].read_text() == "later", "DATA-04: the copy of the plugin's own entry is not in step any more"
    opened(data, RUN)
    again = Path(ok(call(data, KEEPER, "path", scope="run", key="key")) or "/none")
    assert again.is_file() and again.read_text() == "kept", "DATA-04: no working copy for the run opened again"


# --- DATA-05, DATA-11 ------------------------------------------------------------------------------

def test_DATA_05_a_runs_plugin_reaches_its_runs_entries_and_its_own_a_polling_job_every_runs(data):
    """DATA-05: plugin:keeper@<run> its run's entries and the plugin's own (shared by its runs);
    plugin:keeper (a polling job) each run's (naming it), the plugin's own, and with `list` of the scope
    run without a run every run's, each with its run's id."""
    opened(data, RUN)
    opened(data, OTHER)
    other = f"plugin:keeper@{OTHER}"
    ok(call(data, KEEPER, "put", scope="run", key="items", data="a"))
    ok(call(data, other, "put", scope="run", key="items", data="b"))
    ok(call(data, KEEPER, "put", scope="plugin", key="shared", data="s"))
    assert ok(call(data, other, "get", scope="plugin", key="shared")) == "s", "DATA-05: the plugin's own is not shared by its runs"
    assert ok(call(data, other, "get", scope="run", key="items")) == "b"
    poll = "plugin:keeper"
    assert ok(call(data, poll, "get", scope="run", key="items", run=RUN)) == "a"
    assert ok(call(data, poll, "get", scope="run", key="items", run=OTHER)) == "b"
    assert ok(call(data, poll, "get", scope="plugin", key="shared")) == "s"
    assert {(RUN, "items"), (OTHER, "items")} <= pairs(ok(call(data, poll, "list", scope="run"))), "DATA-05"
    ok(call(data, poll, "put", scope="run", key="from-poll", data="p", run=RUN))
    assert ok(call(data, KEEPER, "get", scope="run", key="from-poll")) == "p"
    assert "ok" not in call(data, poll, "get", scope="run", key="items"), \
        "a polling job's get of a run's entry naming no run was answered"


@pytest.mark.parametrize("op", OPS)
def test_DATA_11_SVC_31_a_runs_plugin_asking_for_another_runs_entries_is_refused_naming_caller_and_op(data, op):
    """DATA-11, SVC-31: plugin:keeper@<run> naming another open run, or one not open: refused."""
    opened(data, RUN)
    opened(data, OTHER)
    ok(call(data, f"plugin:keeper@{OTHER}", "put", scope="run", key="k", data="theirs"))
    for run in (OTHER, CLOSED):
        err = error(call(data, KEEPER, op, **args_of(op), run=run), "refused")
        assert KEEPER in err["message"] and op in err["message"], (run, err)
    assert ok(call(data, f"plugin:keeper@{OTHER}", "get", scope="run", key="k")) == "theirs"


@pytest.mark.parametrize("scope", ["run", "plugin"])
def test_DATA_11_PLG_53_a_plugin_never_reaches_another_plugins_entries(data, scope):
    """DATA-11, PLG-53: each plugin's entries apart: another plugin of the run (or its polling job) asking
    for a key keeper put gets no data of keeper's, lists none of its keys, and removing it leaves
    keeper's as it was."""
    opened(data, RUN)
    ok(call(data, KEEPER, "put", scope=scope, key="secret", data="keeper's"))
    mine = Path(ok(call(data, KEEPER, "path", scope=scope, key="secret")))
    run_args = {"run": RUN} if scope == "run" else {}
    for prober, extra in ((f"plugin:prober@{RUN}", {}), ("plugin:prober", run_args)):
        got = call(data, prober, "get", scope=scope, key="secret", **extra)
        assert got.get("ok") != "keeper's", f"DATA-11: {prober} got keeper's entry"
        if "error" in got:
            assert error(got)["kind"] in ("refused", "not_found"), got
        listed = call(data, prober, "list", scope=scope, **extra)
        assert "secret" not in json.dumps(listed.get("ok")), f"DATA-11: {prober} lists keeper's keys: {listed}"
        path = call(data, prober, "path", scope=scope, key="secret", **extra)
        assert path.get("ok") is None or Path(path["ok"]) != mine, f"DATA-11: {prober} has keeper's file"
        call(data, prober, "remove", scope=scope, key="secret", **extra)
    assert ok(call(data, KEEPER, "get", scope=scope, key="secret")) == "keeper's"
    if scope == "run":
        assert (RUN, "secret") not in pairs(ok(call(data, "plugin:prober", "list", scope="run")))


# --- DATA-06 ---------------------------------------------------------------------------------------

BAD_KEYS = ["", "a" * 201, ".hidden", "-dash", "/abs", "a/../b", "a..b", "..", "a//b", "a b", "ümlaut",
            "a\\b", "a:b", "a\nb"]
GOOD_KEYS = ["a" * 200, "A_b.c-1/d/e.f", "x", "logs/2026-12-17.log"]


@pytest.mark.parametrize("key", BAD_KEYS, ids=lambda k: repr(k[:12]))
def test_DATA_06_a_bad_key_is_refused_as_a_bad_request_naming_it(data, key):
    """DATA-06: a key not of 1 to 200 letters, digits, _ . - /, starting with . - or /, or holding ..
    or //: each op refused, bad_request, naming the key; nothing kept."""
    opened(data, RUN)
    for op in ("put", "get", "remove", "append", "path"):
        err = error(call(data, KEEPER, op, **args_of(op, key)), "bad_request")
        if key:
            named = (key[:20], repr(key)[1:-1][:20], json.dumps(key)[1:-1][:20])
            assert any(n in err["message"] for n in named), f"DATA-06: {op}: the refusal does not name the key: {err}"
    assert ok(call(data, KEEPER, "list", scope="run")) == []


def test_DATA_06_keys_at_the_limits_are_taken(data):
    """DATA-06: 200 characters, and letters, digits, _ . - and / where they may be, are taken."""
    opened(data, RUN)
    for key in GOOD_KEYS:
        ok(call(data, KEEPER, "put", scope="run", key=key, data=key), key)
        assert ok(call(data, KEEPER, "get", scope="run", key=key)) == key
    assert sorted(ok(call(data, KEEPER, "list", scope="run"))) == sorted(GOOD_KEYS)


# --- DATA-07 ---------------------------------------------------------------------------------------

def test_DATA_07_an_append_past_16_MiB_is_refused_too_large_leaving_the_entry_as_it_was(data):
    """DATA-07: a log grown by appends of 1,000,000 characters (each request under SVC-22's 1 MiB) to
    about 16,000,000 bytes takes each; the next, which would pass 16 MiB, is refused too_large and the
    entry stays as it was."""
    opened(data, RUN)
    line = "x" * 1_000_000
    for i in range(16):
        ok(call(data, KEEPER, "append", scope="run", key="big.log", line=line), f"append {i}")
    path = Path(ok(call(data, KEEPER, "path", scope="run", key="big.log")))
    before = path.stat().st_size
    assert 16_000_000 <= before <= 16 * 1024 * 1024, before
    error(call(data, KEEPER, "append", scope="run", key="big.log", line=line), "too_large")
    assert path.stat().st_size == before, "DATA-07: the refused append changed the entry"
    ok(call(data, KEEPER, "put", scope="run", key="big.log", data="small"), "a put that keeps it small")
    assert ok(call(data, KEEPER, "get", scope="run", key="big.log")) == "small"


# --- DATA-08, SVC-34..SVC-37 -----------------------------------------------------------------------

def kept(d, run="r", own="p"):
    """The run's entry and the plugin's own, as keeper's polling job reaches them."""
    return (ok(call(d, "plugin:keeper", "get", scope="run", key="k", run=RUN)) == run
            and ok(call(d, "plugin:keeper", "get", scope="plugin", key="k")) == own)


def put_both(d):
    ok(call(d, KEEPER, "put", scope="run", key="k", data="r"))
    ok(call(d, KEEPER, "put", scope="plugin", key="k", data="p"))


def test_DATA_08_SVC_35_a_runs_entries_outlast_its_close_and_are_there_when_it_is_resumed(data):
    """DATA-08, SVC-35: the run closed (close_run): its entries kept; opened again (a resume): its
    plugin reaches them as before."""
    opened(data, RUN)
    put_both(data)
    ok(close_run(data.home, RUN, DATA))
    assert kept(data), "DATA-08: the run's entries went with its close"
    opened(data, RUN)
    assert ok(call(data, KEEPER, "get", scope="run", key="k")) == "r", "DATA-08: not there on the resume"


def test_DATA_08_SVC_34_a_runs_entries_outlast_its_process(data):
    """DATA-08, SVC-34: the run's process goes (its hold on the run ended, no close_run): the run closes within 10 s (its plugin
    refused, SVC-31), its entries kept."""
    opened(data, RUN)
    put_both(data)
    let_go(data.home, RUN, DATA)
    assert until(lambda: "error" in call(data, KEEPER, "get", scope="run", key="k"), 25), \
        "SVC-34: the run was not closed within 10 s of its process ending"
    assert kept(data), "DATA-08: the run's entries went with its process"


def test_DATA_08_SVC_37_entries_outlast_the_daemons_restart(data):
    """DATA-08, SVC-37: the daemon killed and started again: the run's entries and the plugin's own are
    there, and the run is taken back (its process has 30 s to take hold of it again)."""
    opened(data, RUN)
    put_both(data)
    data.kill()
    data.start()
    assert kept(data), "DATA-08: the entries went with the daemon"
    assert ok(call(data, KEEPER, "get", scope="run", key="k")) == "r", "SVC-37: the run was not taken back"


# --- DATA-13: which of its runs are open ------------------------------------------------------------------

def test_DATA_13_runs_answers_the_plugins_runs_and_whether_each_is_open_and_nothing_else(data):
    """DATA-13: `runs` answers {run: whether it is open here} for each run it keeps an entry of the asking plugin of, to the
    plugin of a run and to its code without one alike: an open run and one that was closed, not a run without an entry of
    the plugin's, nor another plugin's; nothing of the entries; and none of it to the driver (SVC-27)."""
    for run in (RUN, OTHER, CLOSED):
        opened(data, run)
    ok(call(data, KEEPER, "put", scope="run", key="k", data="a-secret-of-keepers"))
    ok(call(data, f"plugin:keeper@{OTHER}", "append", scope="run", key="log", line="x"))
    ok(call(data, f"plugin:other@{CLOSED}", "put", scope="run", key="k", data="theirs"))
    ok(call(data, KEEPER, "put", scope="plugin", key="own", data="p"))
    ok(close_run(data.home, OTHER, DATA))
    for who in (KEEPER, "plugin:keeper"):
        said = ok(call(data, who, "runs"), f"DATA-13: {who}")
        assert said == {RUN: True, OTHER: False}, f"DATA-13: {who}: {said}"
    assert ok(call(data, "plugin:other", "runs")) == {CLOSED: True}
    assert ok(call(data, "plugin:nobody", "runs")) == {}
    ok(call(data, KEEPER, "remove", scope="run", key="k"))
    assert ok(call(data, "plugin:keeper", "runs")) == {OTHER: False}, "DATA-13: a run it keeps no entry of any more"
    error(ask(data.home, "runs", {}, None), "refused")


def test_DATA_13_PLG_53_a_hook_and_a_source_ask_for_their_runs(cred):
    """DATA-13, PLG-53: `run.data.runs()` in a run's hook: its own run, open; `view.data.runs()` in the plugin's source, once
    the run is over: the run, not open."""
    from support.plugins import view_env, view_of
    cred.plugin("asker", COMMON + """
def register(api):
    api.on_start(lambda run: (run.data.put("run", "k", "v"), log(what="runs", got=tried(run.data.runs))))
    api.source("runs", 60, lambda view: {"notes": ["runs " + json.dumps(view.data.runs())]})
""")
    done = cred.ok(cred("asker"))
    [said] = [e["got"] for e in done.log if e["what"] == "runs"]
    assert set(said) == {"ok"} and list(said["ok"].values()) == [True], f"DATA-13: {said}"
    [run] = said["ok"]
    notes = view_of(view_env(cred.sb, {}))["notes"]
    assert f'runs {json.dumps({run: False})}' in notes, f"DATA-13: the source was told {notes}"


def test_DATA_08_SVC_36_forget_run_removes_the_runs_entries_and_keeps_the_plugins_own(data):
    """DATA-08, SVC-36: forget_run (the run deleted for good): the run's entries gone, files and all;
    another run's and the plugin's own kept."""
    opened(data, RUN)
    opened(data, OTHER)
    put_both(data)
    ok(call(data, f"plugin:keeper@{OTHER}", "put", scope="run", key="k", data="theirs"))
    ok(call(data, KEEPER, "put", scope="run", key="deep/forgotten", data="forget-me-77"))
    file = Path(ok(call(data, KEEPER, "path", scope="run", key="deep/forgotten")))
    ok(close_run(data.home, RUN, DATA))
    ok(ask(data.home, "forget_run", {"run": RUN}))
    poll = "plugin:keeper"
    assert "ok" not in call(data, poll, "get", scope="run", key="k", run=RUN), "SVC-36: the run's entry is still answered"
    assert not {k for r, k in pairs(ok(call(data, poll, "list", scope="run"))) if r == RUN}, "SVC-36"
    assert not file.exists(), f"SVC-36: {file} is still there"
    root = data.home / STATE / "plugin-data"
    left = [p for p in root.rglob("*") if p.is_file() and b"forget-me-77" in p.read_bytes()]
    assert not left, f"SVC-36: the run's data is still kept in {left}"
    assert ok(call(data, poll, "get", scope="run", key="k", run=OTHER)) == "theirs"
    assert ok(call(data, poll, "get", scope="plugin", key="k")) == "p", "DATA-08: the plugin's own went"


# --- PLG-53, DATA-05, DATA-08: a run end to end ----------------------------------------------------------

COMMON = '''
import json, os

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps(what) + "\\n")

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "message": getattr(e, "message", None), "text": str(e)}
'''

HELPERS = ("put", "get", "list", "remove", "append", "path")

KEEPING = COMMON + '''
def register(api):
    api.on_start(start)
    api.source("kept", 60, kept)

def start(run):
    d = run.data
    log(what="helpers", has=[n for n in %r if callable(getattr(d, n, None))])
    d.put("run", "notes/a", "run-a")
    d.put("run", "notes/b", "run-b")
    d.put("plugin", "cache", "plugin-c")
    d.append("run", "broker.log", "one")
    d.append("run", "broker.log", "two")
    path = d.path("run", "notes/a")
    log(what="kept", get=d.get("run", "notes/a"), own=d.get("plugin", "cache"), listed=sorted(d.list("run")),
        prefixed=sorted(d.list("run", "notes/")), log=d.get("run", "broker.log"), path_text=open(path).read())
    d.remove("run", "notes/b")
    log(what="removed", listed=sorted(d.list("run")))

def kept(view):
    d = view.data
    listed = d.list("run")
    pairs = [(r, k) for r, ks in listed.items() for k in ks] if isinstance(listed, dict) else [(e["run"], e["key"]) for e in listed]
    runs = sorted({r for r, k in pairs if k == "broker.log"})
    seen = {"runs": runs, "logs": [d.get("run", "broker.log", run=r) for r in runs], "own": d.get("plugin", "cache")}
    return {"notes": ["kept " + json.dumps(seen)]}
''' % (HELPERS,)

PROBING = COMMON + '''
def register(api):
    api.on_start(start)
    api.source("probed", 60, probed)

def start(run):
    d = run.data
    log(what="probed", get=tried(lambda: d.get("run", "notes/a")), own=tried(lambda: d.get("plugin", "cache")),
        listed=tried(lambda: d.list("run")), owns=tried(lambda: d.list("plugin")))

def probed(view):
    d = view.data
    return {"notes": ["probed " + json.dumps({"listed": tried(lambda: d.list("run")), "own": tried(lambda: d.get("plugin", "cache"))})]}
'''


def logged(done, what):
    return [e for e in done.log if e.get("what") == what]


def service_run(sb):
    """The run's id on the services: its RUN_ID, `-` and the first 8 hex digits of the SHA-256 of the
    directory it was started in (INST-01, as test_credentials.py has it)."""
    import hashlib
    key = os.path.realpath(sb.cwd)
    return f"{sb.env['RUN_ID']}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def test_PLG_53_DATA_08_a_runs_hooks_keep_entries_through_run_data_each_plugin_its_own(cred):
    """PLG-53: a hook's run.data has put, get, list, remove, append and path, each working on the
    plugin's own entries (DATA-02..DATA-04): another plugin of the run gets none of them; DATA-08: once
    the run is over its entries are kept, as its plugin's polling job finds them."""
    cred.plugin("keeper", KEEPING, priority=10)
    cred.plugin("prober", PROBING, priority=20)
    done = cred.ok(cred("keeper", "prober"))
    [helpers] = logged(done, "helpers") or [None]
    assert helpers is not None, f"the hook never ran:\n{done.said}"
    assert helpers["has"] == list(HELPERS), f"PLG-53: run.data lacks {sorted(set(HELPERS) - set(helpers['has']))}"
    [k] = logged(done, "kept")
    assert (k["get"], k["own"], k["path_text"]) == ("run-a", "plugin-c", "run-a"), k
    assert k["listed"] == ["broker.log", "notes/a", "notes/b"] and k["prefixed"] == ["notes/a", "notes/b"], k
    assert k["log"].splitlines() == ["one", "two"], k
    assert logged(done, "removed")[0]["listed"] == ["broker.log", "notes/a"]
    [p] = logged(done, "probed")
    assert p["get"].get("ok") != "run-a" and p["own"].get("ok") != "plugin-c", f"PLG-53: prober reached keeper's: {p}"
    assert p["listed"] == {"ok": []} and p["owns"] == {"ok": []}, f"PLG-53: prober lists keeper's: {p}"
    found = run_entries(cred.sb.home, "keeper")
    run = service_run(cred.sb)
    assert found.get((run, "broker.log"), "").splitlines() == ["one", "two"], f"DATA-08: not kept after the run: {found}"


def test_PLG_53_DATA_05_a_sources_view_data_reads_every_runs_entries_and_the_plugins_own(cred):
    """PLG-53, DATA-05: a source's view.data (as plugin:keeper, a polling job) lists keeper's entries of
    every run, each with its run's id, gets them naming the run, and gets the plugin's own; prober's
    source reaches none of keeper's."""
    from support.plugins import view_env, view_of
    cred.plugin("keeper", KEEPING, priority=10)
    cred.plugin("prober", PROBING, priority=20)
    cred.ok(cred("keeper", "prober"))
    cred.sb.config({"agentVersion": "1.2.3", "plugins": {"keeper": {"enabled": True}, "prober": {"enabled": True}}})
    notes = view_of(view_env(cred.sb, {}))["notes"]
    [kept_note] = [n for n in notes if n.startswith("kept ")] or [None]
    assert kept_note is not None, f"keeper's source said nothing of its own: {notes}"
    seen = json.loads(kept_note[len("kept "):])
    assert seen["runs"] == [service_run(cred.sb)], seen
    assert [log.splitlines() for log in seen["logs"]] == [["one", "two"]] and seen["own"] == "plugin-c", seen
    [probed] = [n for n in notes if n.startswith("probed ")] or [None]
    assert probed is not None, notes
    p = json.loads(probed[len("probed "):])
    assert p["own"].get("ok") != "plugin-c" and "broker.log" not in json.dumps(p["listed"]), f"DATA-11: {p}"
