"""STO-01 and STO-12 as they hold of the services: what each keeps is in its namespace of the storage port, in the
collections of ARCHITECTURE.md › What each service keeps, read here through the port beside the daemons (the
port's own storing.py); and a service started after the update reads what an installation already has, in the
files as the services wrote them before there was a port."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from support.harness import load

from acceptance.services_fixtures import made_home
from acceptance.services import AGENT, CREDPROXY, DATA, SANDBOX, STATE, Daemon, ask, data_folder, open_run, started_in, until

storing = load("src/orchestration/tests/acceptance/storing.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN = "0a1b2c-1a2b3c4d"
# Each service that keeps something: its name (its namespace's), its folder and its directory.
KEEPING = {"sandbox": SANDBOX, "agent": AGENT, "credentials": ("credentials", "credentials"), "plugin-data": (data_folder(), DATA),
           "credproxy": CREDPROXY, "delegation": ("delegation", "delegation")}


@pytest.fixture
def home():
    """As install.sh leaves one for the services."""
    yield from made_home()


@pytest.fixture
def serve(home, docker_env):
    """`serve(name)`: that service's daemon in `home`, answering."""
    daemons = []

    def go(name):
        folder, directory = KEEPING[name]
        daemons.append(Daemon(home, {**os.environ, "HOME": str(home), **docker_env}, name=directory, folder=folder).start())
        return daemons[-1]
    yield go
    for d in daemons:
        d.stop()


def ok(said):
    assert isinstance(said, dict) and set(said) == {"ok"}, said
    return said["ok"]


def opened(d):
    ok(open_run(d.home, RUN, {"HOME": str(d.home), "TOLD": "it-7"}, d.name))


@pytest.mark.parametrize("name", KEEPING)
def test_STO_01_an_open_run_is_a_record_of_the_services_namespace(home, serve, name):
    """STO-01, SVC-37: a run open on the service is the record `runs` of its namespace, keyed by the run's id, with
    its environment and no process ID (SVC-82); once the run is forgotten, it is gone."""
    d = serve(name)
    opened(d)
    store = storing.Store(home, name, {"runs": ("record", 1)})
    listed = store.ok("record.list", collection="runs")
    assert [e["key"] for e in listed] == [[RUN]], f"STO-01: {listed}"
    text = json.dumps(listed[0]["value"])
    assert "it-7" in text, f"STO-01: the run's record lacks its environment: {text[:500]}"
    assert "pid" not in listed[0]["value"], f"SVC-82: the run's record names a process: {text[:500]}"
    ok(ask(home, "forget_run", {"run": RUN}, name=d.name))
    assert store.ok("record.list", collection="runs") == []


def test_STO_01_a_plugins_entries_are_logs_of_the_plugin_data_services_namespace(home, serve):
    """STO-01: an entry of a run is the log `run-entries` (plugin, run, key), a plugin's own the log `entries`
    (plugin, key); what the port puts there, the service answers."""
    opened(serve("plugin-data"))
    ok(ask(home, "append", {"scope": "run", "key": "logs/a", "line": "one"}, f"plugin:keeper@{RUN}"))
    ok(ask(home, "put", {"scope": "plugin", "key": "own", "data": "p"}, f"plugin:keeper@{RUN}"))
    store = storing.Store(home, "plugin-data", {"run-entries": ("log", 3), "entries": ("log", 2)})
    at = {"collection": "run-entries", "key": ["keeper", RUN, "logs/a"]}
    assert store.ok("log.read", **at)["data"] == b"one\n"
    assert store.ok("log.list", collection="run-entries") == [at["key"]]
    assert store.ok("log.list", collection="entries") == [["keeper", "own"]]
    store.ok("log.append", **at, data=b"two\n")
    assert ok(ask(home, "get", {"scope": "run", "key": "logs/a"}, f"plugin:keeper@{RUN}")) == "one\ntwo\n"


def test_STO_01_a_session_is_four_items_of_the_sandbox_services_namespace(home, serve):
    """STO-01: a session that has ended: who it is (`sessions`), its conversation (`conversations`, a blob), what
    its process printed (`output`, a log) and how that ended (`exits`), all keyed by its id, no process ID among them
    (SVC-82), and none left once it is removed."""
    d = serve("sandbox")
    argv = [sys.executable, "-c", "import sys; print('printed-7'); sys.exit(3)"]
    sid = ok(ask(home, "start", {"argv": argv, **started_in(home, home), "ui": "chat", "run_id": "0a1b2c", "key": "k"}, name=SANDBOX[1]))["session"]["id"]
    assert until(lambda: ok(ask(home, "get", {"id": sid}, name=SANDBOX[1]))["exit"] == 3, 30), d.said()
    store = storing.Store(home, "sandbox", {"sessions": ("record", 1), "conversations": ("blob", 1), "output": ("log", 1),
                                            "exits": ("record", 1)})
    assert [e["key"] for e in store.ok("record.list", collection="sessions")] == [[sid]]
    assert store.ok("record.get", collection="sessions", key=[sid])["value"]["run_id"] == "0a1b2c"
    assert until(lambda: b"printed-7" in (store.ok("blob.get", collection="conversations", key=[sid]) or b""), 20), \
        "STO-01: the session's conversation is not its blob"
    assert b"printed-7" in store.ok("log.read", collection="output", key=[sid])["data"]
    assert store.ok("record.get", collection="exits", key=[sid])["value"] == 3
    assert not (d.directory / sid / "pid").exists(), "SVC-82: the session's process ID is kept"
    ok(ask(home, "remove", {"id": sid}, name=SANDBOX[1]))
    left = {c: store.ok({"blob": "blob.get", "log": "log.read", "record": "record.get"}[shape], collection=c, key=[sid])
            for c, (shape, _) in store.collections.items()}
    assert not any(left.values()), f"STO-01: left of a session removed: {left}"


# --- STO-12: what an installation already has ------------------------------------------------------------------

def before_the_update(home, folder: str, files: dict) -> None:
    for name, content in files.items():
        file = home / STATE / folder / name
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        file.write_text(content if isinstance(content, str) else json.dumps(content))
    for d in (home / STATE / folder, *(p for p in (home / STATE / folder).rglob("*") if p.is_dir())):
        d.chmod(0o700)


def test_STO_12_the_sessions_of_before_the_update_are_there_with_their_conversations(home, serve, request):
    """STO-12: a session's files as the service wrote them (meta.json, state.json, out, exit), and the
    process ID it kept then (pid), now another process's: the daemon started on them lists the session, ended as it
    had, with its title and its conversation; the session is removed, and that process runs on (SVC-82)."""
    other = subprocess.Popen(["sleep", "300"], start_new_session=True)  # a group of its own, as a session's process had
    request.addfinalizer(lambda: (other.kill(), other.wait()))
    before_the_update(home, "sessions", {
        "0a1b2c3d/meta.json": {"id": "0a1b2c3d", "ui": "chat", "run_id": "0a1b2c", "key": "p/0a1b2c", "started": 1766000000.5,
                               "meta": {"project": "p", "role": "coder"}, "locks": {}},
        "0a1b2c3d/state.json": {"exit": 0, "events": [{"type": "user", "id": "u1", "text": "the question"},
                                                      {"type": "text", "id": "t1", "text": "the answer-7"}],
                                "title": "An old one", "info": {"model": "opus"}, "ready": True, "offset": 0, "sides": {}, "sided": 0},
        "0a1b2c3d/out": "", "0a1b2c3d/pid": str(other.pid), "0a1b2c3d/exit": "0"})
    serve("sandbox")
    [s] = ok(ask(home, "list", name=SANDBOX[1]))
    assert (s["id"], s["exit"], s["title"], s["meta"]["project"]) == ("0a1b2c3d", 0, "An old one", "p"), s
    said = json.dumps(ok(ask(home, "snapshot", {"id": "0a1b2c3d"}, name=SANDBOX[1])))
    assert "the question" in said and "the answer-7" in said, f"STO-12: the conversation is not there: {said[:800]}"
    ok(ask(home, "remove", {"id": "0a1b2c3d"}, name=SANDBOX[1]))
    assert ok(ask(home, "list", name=SANDBOX[1])) == []
    assert other.poll() is None, "SVC-82: the process whose ID an old pid file holds was signalled"


def test_STO_12_the_open_runs_and_the_plugins_data_of_before_the_update_are_there(home, serve):
    """STO-12, SVC-37: a run's run.json, with the process ID it had then, and its plugin's entries, as the plugin data
    service wrote them: the daemon started on them has the run open, and answers the run's entries and the
    plugin's own."""
    start = Path(f"/proc/{os.getpid()}/stat").read_text().rsplit(")", 1)[1].split()[19]
    before_the_update(home, "plugin-data", {
        f"runs/{RUN}/run.json": {"run": RUN, "pid": os.getpid(), "start": start, "args": {"env": {}, "job": None}, "state": {}},
        f"runs/{RUN}/entries/keeper/logs+a": "one\ntwo\n", "plugins/keeper/own": "p"})
    serve("plugin-data")
    who = f"plugin:keeper@{RUN}"
    assert ok(ask(home, "get", {"scope": "run", "key": "logs/a"}, who)) == "one\ntwo\n"
    assert ok(ask(home, "list", {"scope": "run"}, who)) == ["logs/a"]
    assert ok(ask(home, "get", {"scope": "plugin", "key": "own"}, who)) == "p"
