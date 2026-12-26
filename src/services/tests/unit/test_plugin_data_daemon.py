"""The plugin data service's daemon (src/services/plugin_data/host/daemon.py), served in this process,
and its typed wrappers (client.py, SVC-48): entries per plugin in the scopes run and plugin (DATA-01..
DATA-05), the key rules and the size limit (DATA-06, DATA-07), a run's entries kept past its close
until forget_run (DATA-08), the files' modes (DATA-12)."""
import stat
import threading
import types
from pathlib import Path

import pytest

from acceptance.services import token
from services.interface import wire
from services.interface.server import Error
from services.plugin_data.host import daemon as data_daemon
from interfaces.service.host.plugin_data import PluginData
from services.plugin_data.host.entries import ENTRY_MAX, key_ok

RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"


@pytest.fixture
def svc(home, env, serve):
    s = types.SimpleNamespace(service=serve(data_daemon.PluginData()), home=home, env=env)
    s.driver = PluginData(None, env)
    s.as_ = lambda identity: PluginData(token(home, identity), env)
    s.open = lambda run=RUN: s.driver.open_run(run, env)
    return s


@pytest.mark.parametrize("key, ok", [
    ("a", True), ("a" * 200, True), ("A_b.c-1/d", True), ("logs/2026.log", True),
    ("", False), ("a" * 201, False), (".a", False), ("-a", False), ("/a", False), ("a/../b", False),
    ("a..b", False), ("a//b", False), ("a b", False), ("ä", False), ("a+b", False), ("a\n", False), (3, False),
])
def test_a_key_is_1_to_200_of_its_characters_not_starting_with_a_dot_dash_or_slash(key, ok):
    assert key_ok(key) is ok


def test_hello_names_the_service_and_its_ops_for_plugins_and_polling_jobs(svc):
    hello = svc.driver.client.hello()
    assert hello["service"] == "plugin-data" and "path" not in hello["ops"]
    for op in ("put", "get", "list", "remove", "append", "runs"):
        assert hello["ops"][op]["callers"] == ["plugin", "poll"], op


def test_a_runs_plugin_puts_gets_lists_and_removes_its_entries_in_either_scope(svc):
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    me.put("run", "k", "r")
    me.put("plugin", "k", "p")
    me.put("run", "logs/a", "a")
    me.put("run", "logs", "l")  # beside logs/a: an entry of its own
    assert (me.get("run", "k"), me.get("plugin", "k"), me.get("run", "logs")) == ("r", "p", "l")
    assert me.get("run", "missing") is None
    assert me.list("run") == ["k", "logs", "logs/a"] and me.list("run", "logs/") == ["logs/a"]
    me.remove("run", "logs")
    me.remove("run", "never")
    assert me.list("run") == ["k", "logs/a"] and me.list("plugin") == ["k"]
    assert svc.as_(f"plugin:other@{RUN}").list("run") == []


def test_append_adds_a_line_and_makes_the_entry(svc):
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    me.append("run", "x.log", "one")
    me.append("run", "x.log", "two\n")
    assert me.get("run", "x.log") == "one\ntwo\n"


def test_DATA_12_an_entry_is_in_a_file_of_0600_in_directories_of_0700(svc):
    svc.open()
    svc.as_(f"plugin:keeper@{RUN}").put("run", "ssh/known_hosts", "host-key")
    root = svc.home / wire.STATE / "plugin-data"
    [file] = [p for p in root.rglob("*") if p.is_file() and b"host-key" in p.read_bytes()]
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert all(stat.S_IMODE(folder.stat().st_mode) == 0o700 for folder in [root, *[p for p in file.parents if root in p.parents]])


def test_the_working_copies_a_service_of_before_left_go_as_it_starts(svc, serve):
    """Regression: gcp-vm's keys were among them, and nothing removed them any more."""
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    me.put("run", "k", "kept")
    left = [svc.service.dir / "files/keeper", svc.service.run_dir(RUN) / "files/keeper", svc.service.run_dir(OTHER) / "files/keeper"]
    for folder in left:
        folder.mkdir(parents=True)
        (folder / "k").write_text("a key")
    svc.service.stop()
    serve(data_daemon.PluginData())
    assert not [folder for folder in left if folder.exists()] and me.get("run", "k") == "kept"


def test_a_bad_scope_or_key_is_a_bad_request_naming_it(svc):
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    with pytest.raises(Error) as e:
        me.put("runs", "k", "d")
    assert e.value.kind == "bad_request" and "'runs'" in e.value.message
    with pytest.raises(Error) as e:
        me.get("run", "a//b")
    assert e.value.kind == "bad_request" and "'a//b'" in e.value.message


def test_a_put_or_append_past_16_MiB_is_too_large_and_leaves_the_entry(svc, monkeypatch):
    monkeypatch.setattr(data_daemon, "ENTRY_MAX", 10)
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    me.put("run", "k", "12345")
    for attempt in (lambda: me.put("run", "k", "x" * 11), lambda: me.append("run", "k", "123456")):
        with pytest.raises(Error) as e:
            attempt()
        assert e.value.kind == "too_large"
    assert me.get("run", "k") == "12345"
    assert ENTRY_MAX == 16 * 1024 * 1024


def test_a_polling_job_names_the_run_and_lists_every_runs_entries_with_their_run(svc):
    svc.open(RUN)
    svc.open(OTHER)
    svc.as_(f"plugin:keeper@{RUN}").put("run", "items", "a")
    svc.as_(f"plugin:keeper@{OTHER}").put("run", "items", "b")
    svc.as_(f"plugin:other@{OTHER}").put("run", "theirs", "c")
    poll = svc.as_("plugin:keeper")
    assert poll.list("run") == {RUN: ["items"], OTHER: ["items"]}
    assert poll.list("run", run=RUN) == ["items"]
    assert poll.get("run", "items", run=OTHER) == "b"
    poll.put("run", "from-poll", "p", run=RUN)
    assert svc.as_(f"plugin:keeper@{RUN}").get("run", "from-poll") == "p"
    for attempt in (lambda: poll.get("run", "items"), lambda: poll.put("run", "k", "d"), lambda: poll.get("run", "k", run="../x")):
        with pytest.raises(Error) as e:
            attempt()
        assert e.value.kind == "bad_request"
    for attempt in (lambda: poll.get("run", "k", run="ffffff-00000000"), lambda: poll.put("run", "k", "d", run="ffffff-00000000")):
        with pytest.raises(Error) as e:
            attempt()
        assert e.value.kind == "not_found"
    assert poll.list("run", run="ffffff-00000000") == []
    poll.remove("run", "k", run="ffffff-00000000")  # nothing there: nothing changes


def test_a_runs_plugin_is_refused_another_run(svc):
    svc.open(RUN)
    svc.open(OTHER)
    with pytest.raises(Error) as e:
        svc.as_(f"plugin:keeper@{RUN}").get("run", "k", run=OTHER)
    assert e.value.kind == "refused"


def test_a_runs_entries_outlast_its_close_and_the_daemons_restart_until_forget_run(svc):
    svc.open()
    svc.as_(f"plugin:keeper@{RUN}").put("run", "k", "r")
    svc.as_(f"plugin:keeper@{RUN}").put("plugin", "k", "p")
    svc.driver.close_run(RUN)
    poll = svc.as_("plugin:keeper")
    assert poll.get("run", "k", run=RUN) == "r"
    assert not (svc.service.run_dir(RUN) / "run.json").exists()
    svc.service.restore()  # a restart: a closed run's entries are no run to take back
    assert RUN not in svc.service.runs and poll.get("run", "k", run=RUN) == "r"
    svc.open()
    assert svc.as_(f"plugin:keeper@{RUN}").get("run", "k") == "r"
    svc.driver.forget_run(RUN)
    assert not svc.service.run_dir(RUN).exists() and poll.list("run") == {}
    assert poll.get("plugin", "k") == "p"


def test_DATA_13_a_plugin_is_told_its_runs_and_whether_each_is_open_nothing_of_anothers(svc):
    for run, plugin in ((RUN, "keeper"), (OTHER, "keeper"), ("ffffff-00000000", "other")):
        svc.open(run)
        svc.as_(f"plugin:{plugin}@{run}").put("run", "k", "secret")
    svc.driver.close_run(OTHER)
    assert svc.as_("plugin:keeper").runs() == svc.as_(f"plugin:keeper@{RUN}").runs() == {RUN: True, OTHER: False}
    svc.driver.forget_run(OTHER)
    assert svc.as_("plugin:keeper").runs() == {RUN: True} and svc.as_("plugin:third").runs() == {}
    with pytest.raises(Error, match="it is a plugin's") as e:  # DATA-11: an agent of a plugin's name has no entries
        svc.as_("agent:keeper").runs()
    assert e.value.kind == "refused"
