"""REQUIREMENTS.md › Services › The sandbox service: the runs' records and the agents' last offers (SBX-17, SBX-18),
one sweep at a time (SBX-19), what forget_run leaves of a run (SVC-36), where the records lie (SVC-10, STO-12,
SEC-93), and the plugins an open run started with (WEB-305). Asked at the service's address as the driver interface asks (acceptance/services.py). The wire, whose terms
are the storage port's (ARCHITECTURE.md › The storage port), as `runtime` has the runtime port's:

    records {"op": "record.get" | "record.put" | "record.remove" | "record.list", "args": {<field>: …}}
        its fields `collection` ("run-records", key [RUN_ID]; "offers", key ["offers"]; no other), `key`, `value`,
        `expect` (a version; null: that there is none yet), `under`; its answers the port's:
        {"value", "version"} | null · a version · true | false · [{"key", "value", "version"}, …]
    sweep {}    a stream: {"ok": …} once the caller holds the sweep, until its connection ends; an error of the
                kind `conflict` while another's holds it
    run_plugins {"run": <the run's id on the services>}    [<plugin's name>, …] | null"""
import json
import os
import signal
import stat
import subprocess
import sys
import threading

import pytest

from support.harness import REPO

from acceptance.services import (ADDRESSES, SANDBOX, STATE, TOKENS, ask, close_run, manifest_file, open_run, shown,
                                 token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN, RUN_ID = "0a1b2c-1a2b3c4d", "0a1b2c"
RECORD = {"agent": "an-agent", "branch": "an-agent/20261223-0a1b2c", "project": "p", "started": "2026-12-23T10:00:00+00:00"}
OFFERS = {"p": {"model": "opus", "effort": "high", "commands": [{"name": "compact"}]}}


class Records:
    """The driver's `records` on the daemon `d`."""

    def __init__(self, d):
        assert d.proc is not None, f"SVC-02: {manifest_file(SANDBOX[0])} is missing: no sandbox service to ask"
        self.d, self.home = d, d.home

    def ask(self, op, collection="run-records", key=RUN_ID, who=None, **fields):
        args = {"collection": collection, **({"key": [key]} if key is not None else {}), **fields}
        return ask(self.home, "records", {"op": op, "args": args}, who, name=SANDBOX[1])

    def ok(self, op, *a, **k):
        said = self.ask(op, *a, **k)
        assert isinstance(said, dict) and set(said) == {"ok"}, f"SBX-17: records({op}) answered {said}"
        return said["ok"]

    def error(self, op, *a, **k) -> dict:
        said = self.ask(op, *a, **k)
        assert isinstance(said, dict) and set(said) == {"error"}, f"records({op}) answered {said}, no error"
        assert said["error"]["kind"] != "unknown_op", f"SBX-17: {said}"
        return said["error"]

    def file(self, run_id=RUN_ID):
        return self.home / STATE / "runs" / f"{run_id}.json"


@pytest.fixture
def records(sandbox):
    return Records(sandbox)


# --- SBX-17 -----------------------------------------------------------------------------------------------

def test_SBX_17_SBX_19_hello_lists_records_and_the_sweep_as_the_drivers_alone(records):
    """SBX-17, SBX-19, SVC-15: `records` takes an operation (`op`) and its fields (`args`); `sweep` is a stream; both
    are the driver's alone."""
    with records.d.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert {"records", "sweep"} <= set(ops), f"SBX-17, SBX-19: the sandbox service has no {sorted({'records', 'sweep'} - set(ops))}"
    assert ops["records"] == {"args": {"op": {"type": "string", "required": True}, "args": {"type": "object", "required": False}},
                              "stream": False, "tunnel": False, "callers": ["driver"]}
    assert ops["sweep"] == {"args": {}, "stream": True, "tunnel": False, "callers": ["driver"]}


def test_SBX_17_a_runs_record_is_put_read_listed_and_removed_its_content_as_given(records):
    """SBX-17: a run's record is whatever JSON the driver interface puts: read back as it was with its version,
    listed with the others by RUN_ID, replaced, removed; none for a run without one."""
    assert records.ok("record.get") is None and records.ok("record.remove") is False
    assert records.ok("record.list", key=None) == []
    first = records.ok("record.put", value=RECORD)
    assert records.ok("record.get") == {"value": RECORD, "version": first}
    odd = {"agent": 7, "é": [None, {"deleted": "no"}]}
    other = records.ok("record.put", key="f00000", value=odd)
    assert records.ok("record.list", key=None) == [{"key": [RUN_ID], "value": RECORD, "version": first},
                                                   {"key": ["f00000"], "value": odd, "version": other}]
    second = records.ok("record.put", value={**RECORD, "deleted": True})
    assert records.ok("record.get") == {"value": {**RECORD, "deleted": True}, "version": second}
    assert records.ok("record.remove") is True and records.ok("record.get") is None
    assert [e["key"] for e in records.ok("record.list", key=None)] == [["f00000"]]


def test_SBX_17_SVC_10_what_the_agents_offered_is_one_record_in_offers_json(records):
    """SBX-17, SVC-10: the record `offers`, whatever it holds, kept in offers.json beside the services' directories,
    for the user alone."""
    version = records.ok("record.put", "offers", "offers", value=OFFERS, expect=None)
    assert records.ok("record.get", "offers", "offers") == {"value": OFFERS, "version": version}
    file = records.home / STATE / "offers.json"
    assert file.is_file() and json.loads(file.read_text()) == OFFERS, f"SVC-10: nothing of it at {file}"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600, f"SEC-93: {oct(file.stat().st_mode)}"


def test_SBX_17_STO_12_a_record_from_before_the_update_is_read_and_replaced_where_it_lies(records):
    """SBX-17, SVC-10, STO-12: a run's record the driver interface wrote itself (runs/<RUN_ID>.json, mode 0644, its
    locks beside it): read and listed as it is, and replaced there, then for the user alone (SEC-93)."""
    file = records.file()
    file.parent.mkdir(mode=0o755)
    file.write_text(json.dumps(RECORD))
    file.chmod(0o644)
    for lock in (".lock", ".sweep.lock"):
        (file.parent / lock).touch()
    found = records.ok("record.get")
    assert found["value"] == RECORD
    assert [e["key"] for e in records.ok("record.list", key=None)] == [[RUN_ID]]
    records.ok("record.put", value={**RECORD, "deleted": True}, expect=found["version"])
    assert json.loads(file.read_text()) == {**RECORD, "deleted": True}
    assert (stat.S_IMODE(file.stat().st_mode), stat.S_IMODE(file.parent.stat().st_mode)) == (0o600, 0o700)


def test_SBX_17_the_records_outlast_the_daemon(records):
    """SBX-17: the daemon killed and started again: the records are there, of the versions they had."""
    version = records.ok("record.put", value=RECORD)
    records.d.kill()
    records.d.start()
    assert records.ok("record.get") == {"value": RECORD, "version": version}


@pytest.mark.parametrize("who", [f"plugin:p@{RUN}", f"agent:mine@{RUN}", "plugin:p"])
@pytest.mark.parametrize("op", ["records", "sweep"])
def test_SBX_17_SBX_19_no_plugin_and_no_agent_may_ask(records, op, who):
    """SBX-17, SBX-19, SVC-27: a run's plugin, its agent and a polling job are refused both ops, naming them."""
    said = open_run(records.home, RUN, {}, SANDBOX[1], agent="mine", plugins=[{"name": "p", "sibling": False}])
    assert "ok" in said, said
    args = {"op": "record.list", "args": {"collection": "run-records"}} if op == "records" else {}
    err = ask(records.home, op, args, who, name=SANDBOX[1]).get("error", {})
    assert err.get("kind") == "refused" and who in err["message"] and op in err["message"], f"SBX-17: {err}"


@pytest.mark.parametrize("op, collection, more", [
    ("record.get", "sessions", {}), ("record.list", "runs", {"key": None}), ("record.put", "exits", {"value": 0}),
    ("blob.get", "conversations", {}), ("log.read", "output", {}), ("record.get", "nothing-7", {}),
    ("log.put", "run-records", {"data": "x"}), ("record.update", "run-records", {})])
def test_SBX_17_the_rest_of_what_the_service_keeps_is_not_the_drivers_to_ask(records, op, collection, more):
    """SBX-17: another collection of the service's (its sessions, its open runs, a conversation), one it has not, or
    an operation that is none on a record: `refused`."""
    assert records.error(op, collection, **more)["kind"] == "refused"


# --- SBX-18 -----------------------------------------------------------------------------------------------

def test_SBX_18_a_put_or_a_removal_naming_a_version_that_has_passed_is_a_conflict(records):
    """SBX-18: replaced meanwhile: a put and a removal naming the version read before are refused, `conflict`, the
    record as it is; so are they of one that is gone, and a put that expects none where there is one."""
    old = records.ok("record.put", value=RECORD, expect=None)
    assert records.error("record.put", value={}, expect=None)["kind"] == "conflict"
    new = records.ok("record.put", value={**RECORD, "deleted": True}, expect=old)
    for op, more in (("record.put", {"value": {}}), ("record.remove", {})):
        assert records.error(op, **more, expect=old)["kind"] == "conflict", f"SBX-18: {op}"
        assert records.ok("record.get") == {"value": {**RECORD, "deleted": True}, "version": new}, f"SBX-18: {op}"
    assert records.ok("record.remove", expect=new) is True
    for op, more in (("record.put", {"value": {}}), ("record.remove", {})):
        assert records.error(op, **more, expect=new)["kind"] == "conflict", f"SBX-18: {op} of a record that is gone"
    assert records.ok("record.get") is None


def test_SBX_18_of_two_that_change_one_record_at_once_neither_undoes_the_other(records):
    """SBX-18: 30 times over, two callers at once replace the record naming the version both read: one is
    answered, the other told `conflict`, and the record is the first's."""
    version = records.ok("record.put", value={"n": -1})
    for n in range(30):
        said, start = {}, threading.Barrier(2)

        def change(who):
            start.wait()
            said[who] = records.ask("record.put", value={"n": n, "who": who}, expect=version)
        both = [threading.Thread(target=change, args=(who,)) for who in "ab"]
        for t in both:
            t.start()
        for t in both:
            t.join()
        won = [who for who in "ab" if "ok" in said.get(who, {})]
        assert len(won) == 1, f"SBX-18: round {n}: {said}"
        assert [s["error"]["kind"] for s in said.values() if "error" in s] == ["conflict"], f"SBX-18: round {n}: {said}"
        found = records.ok("record.get")
        assert found == {"value": {"n": n, "who": won[0]}, "version": said[won[0]]["ok"]}, f"SBX-18: round {n}"
        version = found["version"]


# --- SBX-19 -----------------------------------------------------------------------------------------------

# A process that asks for the sweep and holds it until it ends: what it was answered, then nothing.
HOLDER = """import socket, sys
sys.path.insert(0, sys.argv[3])
from acceptance import sealed
s = sealed.client(socket.create_connection((sys.argv[1], int(sys.argv[2]))), sys.stdin.readline().strip(), "sandbox")
f = s.makefile("rb")
for asked in ('{"v":2,"op":"hello","args":{}}', '{"v":2,"op":"sweep","args":{}}'):
    s.sendall(asked.encode() + b"\\n")
    said = f.readline()
print(said.decode().strip(), flush=True)
f.readline()
"""


def swept(records) -> dict:
    """What one more that asks for the sweep is answered; it lets go of it at once."""
    return ask(records.home, "sweep", name=SANDBOX[1])


@pytest.mark.parametrize("how", ["ends", "is killed"])
def test_SBX_19_while_one_holds_the_sweep_another_is_refused_until_the_first_is_gone(records, how):
    """SBX-19: a process holds the sweep on its connection: two that ask for it meanwhile are refused, `conflict`;
    once that process has closed its connection, or was killed, it is there to be had again."""
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, *map(str, records.d.address), str(REPO / "tests")], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True)
    try:
        holder.stdin.write(token(records.home, "driver") + "\n")  # never on a command line (SVC-32)
        holder.stdin.close()
        said = json.loads(holder.stdout.readline())
        assert "ok" in said, f"SBX-19: {said}"
        for _ in range(2):
            assert swept(records).get("error", {}).get("kind") == "conflict", "SBX-19: a second sweep while one runs"
        assert records.ok("record.list", key=None) == [], "SBX-19: the records are held with the sweep"
    finally:
        holder.send_signal(signal.SIGKILL if how == "is killed" else signal.SIGTERM)
        holder.wait(10)
        holder.stdout.close()
    assert until(lambda: "ok" in swept(records), 20), "SBX-19: the sweep is still held, though its holder is gone"
    assert until(lambda: "ok" in swept(records), 20), "SBX-19: the sweep is held by one that let go of it"


# --- SVC-36 ----------------------------------------------------------------------------------------------

def test_SVC_36_forget_run_removes_what_the_service_keeps_of_the_run_but_its_record(records):
    """SVC-36: forget_run of a run: nothing of it is left in the sandbox service's directory, and its record, which
    the driver interface removes itself, is there as it was."""
    version = records.ok("record.put", value=RECORD)
    said = open_run(records.home, RUN, {}, SANDBOX[1], agent="mine", plugins=[])
    assert "ok" in said, said
    assert (records.d.directory / "runs" / RUN).exists()
    for op in ("close_run", "forget_run"):
        assert "ok" in ask(records.home, op, {"run": RUN}, name=SANDBOX[1])
    assert not (records.d.directory / "runs" / RUN).exists(), "SVC-36: the run's state is still there"
    assert records.ok("record.get") == {"value": RECORD, "version": version}, "SVC-36: forget_run touched the run's record"


# --- WEB-305: the plugins an open run started with ------------------------------------------------------------

STARTED_WITH = {"ENABLED_PLUGINS": "one-plugin another-plugin", "RUN_ID": RUN_ID, "GH_TOKEN": "hunter2-very-secret"}


def opened(records, env, run=RUN) -> None:
    said = open_run(records.home, run, env, SANDBOX[1], agent="mine", plugins=[{"name": "p", "sibling": False}])
    assert "ok" in said, said


def run_plugins(records, run=RUN, who=None) -> dict:
    return ask(records.home, "run_plugins", {"run": run}, who, name=SANDBOX[1])


def test_WEB_305_hello_lists_run_plugins_as_the_drivers_alone(records):
    """WEB-305, SVC-15: `run_plugins` takes the run's id on the services (`run`), is no stream, and is the driver's alone."""
    with records.d.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert ops.get("run_plugins") == {"args": {"run": {"type": "string", "required": True}}, "stream": False, "tunnel": False, "callers": ["driver"]}, \
        f"WEB-305: the sandbox service lists run_plugins as {ops.get('run_plugins')}"


def test_WEB_305_run_plugins_answers_the_open_runs_plugins_and_nothing_else_of_its_environment(records):
    """WEB-305: two runs open, each answered its own ENABLED_PLUGINS as a list of names, and nothing else (the
    environment holds a secret); one that started with no plugin, an empty list; the same after a restart of the daemon."""
    other, bare = "f00000-1a2b3c4d", "f00001-1a2b3c4d"
    opened(records, STARTED_WITH)
    opened(records, {**STARTED_WITH, "ENABLED_PLUGINS": "a-third"}, other)
    opened(records, {**STARTED_WITH, "ENABLED_PLUGINS": ""}, bare)
    for when in ("opened", "the daemon killed and started again"):
        if when != "opened":
            records.d.kill()
            records.d.start()
        said = [run_plugins(records, run) for run in (RUN, other, bare)]
        assert said == [{"ok": ["one-plugin", "another-plugin"]}, {"ok": ["a-third"]}, {"ok": []}], f"WEB-305: {when}: {said}"


def test_WEB_305_run_plugins_answers_null_where_no_such_run_is_open(records):
    """WEB-305: null for a run never opened, though another run of its RUN_ID is open, and for one that was closed."""
    opened(records, STARTED_WITH)
    never = run_plugins(records, f"{RUN_ID}-99999999")
    assert never == {"ok": None}, f"WEB-305: a run never opened: {never}"
    assert "ok" in close_run(records.home, RUN, SANDBOX[1])
    closed = run_plugins(records)
    assert closed == {"ok": None}, f"WEB-305: a run that was closed: {closed}"


@pytest.mark.parametrize("who", [f"plugin:p@{RUN}", f"agent:mine@{RUN}", "plugin:p"])
def test_WEB_305_SVC_27_run_plugins_is_refused_to_a_caller_that_is_not_the_driver(records, who):
    """WEB-305, SVC-27: the open run's own plugin, its agent and a polling job are refused, naming the caller and the op."""
    opened(records, STARTED_WITH)
    err = run_plugins(records, who=who).get("error", {})
    assert err.get("kind") == "refused" and who in err["message"] and "run_plugins" in err["message"], f"WEB-305: {err}"


def test_WEB_305_the_service_client_asks_the_service_for_a_runs_plugins(records):
    """WEB-305: the service client's run_plugins(run), in an environment that names the service's address and a HOME with
    the driver's token and nothing of the service's state: the open run's plugins, and None once it is closed: it
    asks the service and reads no run.json."""
    import shutil
    from interfaces.service.host import sandbox as client
    elsewhere = records.home / "elsewhere"
    (elsewhere / STATE).mkdir(parents=True, mode=0o700)
    shutil.copy2(records.home / TOKENS["driver"], elsewhere / TOKENS["driver"])
    asked = client.Client(env={**records.d.env, "HOME": str(elsewhere), ADDRESSES: f"sandbox={shown(records.d.address)}"})
    assert asked.list() == [], "the client does not reach the service at its address"
    opened(records, STARTED_WITH)
    said = asked.run_plugins(RUN)
    assert said == ["one-plugin", "another-plugin"], f"WEB-305: the client answered {said} of an open run"
    assert "ok" in close_run(records.home, RUN, SANDBOX[1])
    assert asked.run_plugins(RUN) is None
