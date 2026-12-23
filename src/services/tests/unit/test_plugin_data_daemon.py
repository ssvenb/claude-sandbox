"""The plugin data service's daemon (src/services/plugin_data/host/daemon.py), served in this process,
and its typed wrappers (client.py, SVC-48): entries per plugin in the scopes run and plugin (DATA-01..
DATA-05), the key rules and the size limit (DATA-06, DATA-07), a run's entries kept past its close
until forget_run (DATA-08), the files' modes (DATA-12)."""
import os
import shutil
import stat
import tempfile
import threading
from pathlib import Path

import pytest

from interfaces.service.host import client as service_client
from services.interface import wire
from services.interface.server import Error
from services.plugin_data.host import daemon as data_daemon
from interfaces.service.host.plugin_data import PluginData
from services.plugin_data.host.entries import ENTRY_MAX, key_ok

KEY = b"k" * 32
RUN, OTHER = "0a1b2c-1a2b3c4d", "0d1e2f-5e6f7a8b"


@pytest.fixture
def svc():
    home = Path(tempfile.mkdtemp(prefix="pd-", dir="/tmp"))
    (home / ".config/claude-sandbox").mkdir(parents=True)
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={os.environ['PATH']}\n")
    (home / ".config/claude-sandbox/environment").chmod(0o600)
    (home / wire.STATE).mkdir(parents=True, mode=0o700)
    (home / wire.STATE / wire.KEY).write_bytes(KEY)
    (home / wire.STATE / wire.KEY).chmod(0o600)
    service = data_daemon.PluginData()
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    service.start(env)
    threading.Thread(target=service.serve, daemon=True).start()

    class Svc:
        pass
    s = Svc()
    s.service, s.home, s.env = service, home, env
    s.driver = PluginData(None, env)
    s.as_ = lambda identity: PluginData(wire.sign(identity, KEY), env)
    s.open = lambda run=RUN: s.driver.open_run(run, os.getpid(), env)
    yield s
    service.stop()
    shutil.rmtree(home, ignore_errors=True)


@pytest.mark.parametrize("key, ok", [
    ("a", True), ("a" * 200, True), ("A_b.c-1/d", True), ("logs/2026.log", True),
    ("", False), ("a" * 201, False), (".a", False), ("-a", False), ("/a", False), ("a/../b", False),
    ("a..b", False), ("a//b", False), ("a b", False), ("ä", False), ("a+b", False), ("a\n", False), (3, False),
])
def test_a_key_is_1_to_200_of_its_characters_not_starting_with_a_dot_dash_or_slash(key, ok):
    assert key_ok(key) is ok


def test_hello_names_the_service_and_its_ops_for_plugins_and_polling_jobs(svc):
    hello = svc.driver.client.hello()
    assert hello["service"] == "plugin-data"
    for op in ("put", "get", "list", "remove", "append", "path"):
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


def test_path_answers_the_entrys_file_0600_in_0700_directories_and_none_without_one(svc):
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    assert me.path("run", "ssh/known_hosts") is None
    me.put("run", "ssh/known_hosts", "h\n")
    path = Path(me.path("run", "ssh/known_hosts"))
    assert path.read_text() == "h\n" and stat.S_IMODE(path.stat().st_mode) == 0o600
    root = svc.home / wire.STATE / "plugin-data"
    for folder in [p for p in path.parents if root in p.parents]:
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700, folder


@pytest.mark.parametrize("scope", ["run", "plugin"])
def test_a_working_copy_follows_its_entry_by_whoever_it_is_changed(svc, scope):
    """DATA-04: a polling job's changes too; an entry no path was asked of has no copy."""
    svc.open()
    me, poll = svc.as_(f"plugin:keeper@{RUN}"), svc.as_("plugin:keeper")
    of = {"run": RUN} if scope == "run" else {}
    me.put(scope, "a", "1")
    me.put(scope, "b", "2")
    path = Path(me.path(scope, "a"))
    assert [p.name for p in path.parent.iterdir()] == ["a"]
    poll.append(scope, "a", "more", **of)
    assert path.read_text() == "1more\n" and poll.path(scope, "a", **of) == str(path)
    poll.remove(scope, "a", **of)
    assert not path.exists()
    me.put(scope, "a", "3")
    assert path.read_text() == "3" and [p.name for p in path.parent.iterdir()] == ["a"]


def test_a_restarted_daemon_goes_on_with_an_open_runs_copies_and_leaves_no_other(svc):
    """DATA-04, SVC-37: the run's programs have their paths; the plugin's own copies end with the daemon, and
    so does what a polling job was given of a run that had closed."""
    svc.open()
    svc.open(OTHER)
    svc.as_(f"plugin:keeper@{OTHER}").put("run", "k", "closed")
    svc.driver.close_run(OTHER)
    me = svc.as_(f"plugin:keeper@{RUN}")
    for scope in ("run", "plugin"):
        me.put(scope, "k", "1")
    paths = [Path(me.path("run", "k")), Path(me.path("plugin", "k")), Path(svc.as_("plugin:keeper").path("run", "k", run=OTHER))]
    assert [p.read_text() for p in paths] == ["1", "1", "closed"]
    svc.service.stop()
    paths[0].write_text("behind")
    again = data_daemon.PluginData()
    again.start(svc.env)
    threading.Thread(target=again.serve, daemon=True).start()
    try:
        assert [p.exists() for p in paths] == [True, False, False] and paths[0].read_text() == "1"
        me.put("run", "k", "2")
        assert paths[0].read_text() == "2"
    finally:
        again.stop()


def test_a_change_on_its_way_as_the_run_closes_makes_no_copy_anew(svc, monkeypatch):
    """DATA-04, SVC-35: the copy may be a key: once the run closed, none is left behind."""
    svc.open()
    me, poll = svc.as_(f"plugin:keeper@{RUN}"), svc.as_("plugin:keeper")
    me.put("run", "k", "1")
    path = Path(me.path("run", "k"))
    changing, go, refresh = threading.Event(), threading.Event(), svc.service.refresh

    def slow(entry):
        changing.set()
        go.wait(5)
        refresh(entry)
    monkeypatch.setattr(svc.service, "refresh", slow)
    putting = threading.Thread(target=poll.put, args=("run", "k", "2"), kwargs={"run": RUN})
    putting.start()
    assert changing.wait(5)
    closing = threading.Thread(target=svc.driver.close_run, args=(RUN,))
    closing.start()
    closing.join(0.2)
    go.set()
    putting.join(5)
    closing.join(5)
    assert not path.exists() and poll.get("run", "k", run=RUN) == "2"


def test_a_working_copy_that_cannot_be_written_is_said_in_words(svc, monkeypatch):
    svc.open()
    me = svc.as_(f"plugin:keeper@{RUN}")
    me.put("run", "k", "1")
    path = Path(me.path("run", "k"))
    path.unlink()
    path.mkdir()
    with pytest.raises(Error, match="the working copy of 'k' could not be brought up to date: Is a directory") as e:
        me.put("run", "k", "2")
    assert e.value.kind == "failed" and me.get("run", "k") == "2"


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
    for attempt in (lambda: poll.get("run", "k", run="ffffff-00000000"), lambda: poll.put("run", "k", "d", run="ffffff-00000000"),
                    lambda: poll.path("run", "k", run="ffffff-00000000")):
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


def test_the_client_names_the_plugin_data_services_unit_from_its_folder():
    assert service_client.unit("plugin-data") == "claude-sandbox-plugin-data.service"
    assert service_client.unit("credentials") == "claude-sandbox-credentials.service"
