"""The session daemon as a process of its own (the sandbox service's daemon, src/services/sandbox/host/
daemon.py, started as its unit starts it: acceptance/services.py's Daemon), its sessions real
processes under their holders: a stand-in run.sh from boot to its end, through a daemon that stops
and starts again (a restart of its unit, an update), and a machine that goes down.
"""
import contextlib
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO

from support.locks import Watched

from acceptance.services import SANDBOX, Daemon, own_block, prepare  # noqa: F401
from interfaces.service.host import sandbox as client
from services.interface import wire
from services.sandbox.host import daemon, sessions

STUB = REPO / "tests/stubs/chat_run.py"  # a sandbox that boots, then an agent speaking chat events


@pytest.fixture
def held(tmp_path, monkeypatch):
    """A client of the sandbox service's daemon of this test's own HOME (a short path, as install.sh
    leaves it), and sessions on the stub: `held.start_run(run_id)`, `held.until(id, test)` (asked of
    the session's snapshot), `held.daemon` (stop() and start() it: a restart of its unit)."""
    import shutil
    import tempfile
    from acceptance.services import SANDBOX, Daemon, prepare
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    # It waits for as long as a file `docker-hold` lies in the test's folder: a Docker slow to answer.
    docker.write_text('#!/bin/sh\n[ "$1" != inspect ] || { echo \'[{"Id": "\'$4\'", "Name": "/\'$4\'", "Config": {"Labels": {"claude-sandbox.owner": "\'$(id -u)\'"}}}]\'; exit; }\n[ "$1" != context ] || exit 1\n'
                      f'while [ -e "{tmp_path}/docker-hold" ]; do sleep 0.02; done\necho "$*" >>"{tmp_path}/docker-calls"\n')
    docker.chmod(0o755)
    path = f"{tmp_path}/bin:/usr/bin:/bin"
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")  # the stand-in docker, never a host's broker
    home = Path(tempfile.mkdtemp(prefix="ss-", dir="/tmp"))
    prepare(home, {"PATH": path})
    service = Daemon(home, {**os.environ, "HOME": str(home)}, name=SANDBOX[1], folder=SANDBOX[0]).start()
    c = client.Client(env={**os.environ, "HOME": str(home)})
    env = {**os.environ, "STUB_BOOT": "0.05", "STUB_DIR": str(tmp_path)}

    def start(run_id="0a1b2c", kind="--run-id", **more):
        return c.start(argv=[sys.executable, str(STUB), kind, run_id, "--chat"], cwd=tmp_path, env={**env, **more},
                       run_id=run_id, key=f"p/{run_id}", meta={"project": "p"})

    def until(sid, test, within=10):
        for _ in range(within * 50):
            snapshot = c.snapshot(sid)
            if test(snapshot):
                return snapshot
            time.sleep(0.02)
        raise AssertionError(f"still {snapshot['status']}: {snapshot['events'][-3:]}")
    c.start_run, c.until, c.tmp, c.daemon, c.dir = start, until, tmp_path, service, service.directory
    yield c
    try:
        if service.proc is None or service.proc.poll() is not None:
            service.start()
        for s in c.list():
            c.remove(s["id"])
        for _ in range(250):
            if not any(c.dir.glob("*/meta.json")):
                break
            time.sleep(0.02)
    finally:
        (tmp_path / "docker-hold").unlink(missing_ok=True)
        (tmp_path / "hold").unlink(missing_ok=True)
        service.stop()
        shutil.rmtree(home, ignore_errors=True)


def running(proc: Path, where: str) -> bool:
    """Whether that process is the stand-in run of a test in the folder `where`."""
    try:
        return str(STUB).encode() in proc.joinpath("cmdline").read_bytes().split(b"\0")[:2] and os.readlink(proc / "cwd") == os.path.realpath(where)
    except OSError:
        return False


def prompts(c):
    """The prompts the stand-in agents were sent, in order."""
    commands = c.tmp / "commands"
    lines = commands.read_text().splitlines() if commands.exists() else []
    return [command["text"] for command in map(json.loads, lines) if command["type"] == "prompt"]


def pid_of(c):
    return c.daemon.proc.pid


def test_every_client_of_a_home_reaches_its_one_daemon(held):
    """INST-141, INST-142: clients at once, each answered by the service's daemon of the HOME."""
    said = []
    threads = [threading.Thread(target=lambda: said.append(client.Client(env=held.env).call("hello")["service"])) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert said == ["sandbox"] * 8 and (held.dir.stat().st_mode & 0o777) == 0o700  # yours alone


def test_prompts_typed_while_the_sandbox_starts_wait_and_reach_the_agent_in_order(held):
    s = held.start_run(STUB_BOOT="0.2")["session"]
    assert s["status"] == "starting"
    assert held.prompt(s["id"], "first, please")["waiting"] == 1
    assert held.prompt(s["id"], "then ask me")["waiting"] == 2 and prompts(held) == []  # nothing sent yet
    done = held.until(s["id"], lambda snap: snap["status"] == "question")
    assert prompts(held) == ["first, please", "then ask me"]
    assert not any(e.get("queued") for e in done["events"]) and held.get(s["id"])["waiting"] == 0
    boot = "\n".join(e["text"] for e in done["events"] if e["type"] == "boot")
    assert "🤖 Agent: claude" in boot and "Cloning into /workspace" in boot
    assert done["info"]["model"] == "fable" and [c["name"] for c in done["info"]["commands"]][0] == "compact"


def test_a_session_is_followed_event_by_event_and_listed_as_it_changes(held):
    (held.tmp / "hold").touch()  # its boot printed whole, its agent not started yet: until the prompt is typed
    s = held.start_run()["session"]
    held.until(s["id"], lambda snap: any("Cloning into" in e.get("text", "") for e in snap["events"] if e["type"] == "boot"))
    watching = iter(held.watch())
    assert [x["id"] for x in next(watching)["ok"]] == [s["id"]]
    events = iter(held.attach(s["id"]))
    assert next(events)["ok"]["type"] == "snapshot"
    held.prompt(s["id"], "change it")  # typed while it starts: no boot line after it, the agent's ready still to come
    (held.tmp / "hold").unlink()
    seen = []
    for message in events:
        seen.append(message["event"]["type"])
        if message["event"]["type"] == "turn":
            break
    assert seen[0] == "user" and "ready" in seen and "delta" in seen and "tool" in seen
    for message in watching:
        if message.get("session", {}).get("said", "").startswith("Done with “change it”."):
            break
    assert message["session"]["status"] in ("working", "idle") and message["session"]["title"] == "change it"


def test_a_session_runs_on_through_a_daemon_that_leaves_and_one_that_takes_its_place(held):
    s = held.start_run()["session"]
    held.prompt(s["id"], "change it")
    held.until(s["id"], lambda snap: snap["ready"])
    first = pid_of(held)
    held.daemon.stop()  # an update, say: perhaps mid-turn
    held.daemon.start()
    back = held.until(s["id"], lambda snap: snap["status"] == "idle" and any(e["type"] == "turn" for e in snap["events"]))
    assert pid_of(held) != first  # another daemon
    kinds = [e["type"] for e in back["events"]]
    assert kinds.count("user") == 1 and kinds.count("turn") == 1  # what it said meanwhile is caught up on, once
    assert next(e for e in back["events"] if e.get("id") == "a1")["text"].startswith("Done with “change it”.")
    assert (back["session"]["title"], back["session"]["exit"]) == ("change it", None)
    held.prompt(s["id"], "ask me")  # and it takes prompts as before
    held.until(s["id"], lambda snap: snap["status"] == "question")
    held.stop(s["id"])
    held.until(s["id"], lambda snap: snap["session"]["exit"] is not None)
    held.daemon.stop()
    held.daemon.start()
    again = held.get(s["id"])  # an ended one stays listed, to read and resume
    assert again["exit"] is not None and again["title"] == "change it" and not again["lost"]
    assert held.snapshot(s["id"])["events"][-1]["type"] == "exit"


def test_a_stopped_session_is_hung_up_and_a_removed_one_leaves_nothing(held):
    s = held.start_run()["session"]
    held.prompt(s["id"], "long")
    held.until(s["id"], lambda snap: snap["status"] == "working")
    held.stop(s["id"])
    ended = held.until(s["id"], lambda snap: snap["session"]["exit"] is not None)
    assert not (held.tmp / "docker-calls").exists()  # no container is removed by its name: a run's go as it closes (SBX-14, INST-147)
    assert ended["status"] is None
    again = held.start_run(kind="--resume")  # resumed: it takes the ended one's place, and carries on
    assert again["new"] and [x["id"] for x in held.list()] == [again["session"]["id"]]
    held.until(again["session"]["id"], lambda snap: len(prompts(held)) == 2)
    assert "while you were working on your turn" in prompts(held)[1]
    folder = held.dir / again["session"]["id"]
    held.remove(again["session"]["id"])  # still running: stopped first
    for _ in range(250):
        if not folder.exists():
            break
        time.sleep(0.02)
    assert not folder.exists() and held.list() == []


def holder_of(sid) -> int:
    """The holder of the session: the process that runs holder.py for it."""
    for file in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = file.read_bytes().split(b"\0")
        except OSError:
            continue
        if sid.encode() in words and any(w.endswith(b"/holder.py") for w in words):
            return int(file.parent.name)
    raise AssertionError(f"session {sid} has no holder")


# The daemon, but that it gives a session's holder 1 s, not 30, to be back after it started (SBX-28).
IMPATIENT = """
import sys
sys.path.insert(0, sys.argv[1])
from services.sandbox.host import daemon, sessions
sessions.RESTARTED = 1.0
sys.exit(daemon.Sandbox().main())
"""


def test_a_session_killed_with_the_machine_is_ended_and_lost_for_its_starter_to_resume(held, monkeypatch):
    s = held.start_run()["session"]
    held.prompt(s["id"], "long")
    held.until(s["id"], lambda snap: snap["status"] == "working")
    folder = held.dir / s["id"]
    holder = holder_of(s["id"])
    [child] = map(int, Path(f"/proc/{holder}/task/{holder}/children").read_text().split())
    held.daemon.kill()  # a reboot: the daemon, the holder and the sandbox go at once, without a word
    os.kill(holder, signal.SIGKILL)  # before its child, so it cannot say how that ended
    with contextlib.suppress(ProcessLookupError):  # it may end by itself, its holder gone
        os.killpg(child, signal.SIGKILL)
    for _ in range(250):
        try:
            os.kill(child, 0)
            time.sleep(0.02)
        except ProcessLookupError:
            break
    assert not (folder / "exit").exists()
    monkeypatch.setattr(held.daemon, "argv", lambda: [sys.executable, "-c", IMPATIENT, str(held.daemon.place() / "src")])
    held.daemon.start()
    back = held.until(s["id"], lambda snap: snap["session"]["exit"] is not None)["session"]  # the next daemon waited for its holder
    assert (back["exit"], back["lost"], back["title"]) == (-1, True, "long")
    resumed = held.start_run(kind="--resume")["session"]
    held.until(resumed["id"], lambda snap: len(prompts(held)) == 2)
    assert "while you were working on your turn" in prompts(held)[1] and [x["id"] for x in held.list()] == [resumed["id"]]


def test_SBX_27_what_a_session_prints_while_no_daemon_listens_is_all_there_with_the_next(held):
    """Its holder looks for one again and again, and starts where the one before left off: nothing twice, nothing lost."""
    said = [sys.executable, "-uc", "import time\nfor n in range(40): print(f'line {n}'); time.sleep(0.05)\ninput()"]
    sid = held.start(argv=said, cwd=held.tmp)["session"]["id"]
    held.until(sid, lambda snap: "line 3" in str(snap["events"]))
    held.daemon.kill()  # without a word: it saved nothing as it went
    time.sleep(0.5)
    held.daemon.start()
    done = held.until(sid, lambda snap: "line 39" in str(snap["events"]))
    assert [line for e in done["events"] for line in e["text"].splitlines()] == [f"line {n}" for n in range(40)]


def test_a_session_that_ended_by_itself_while_no_daemon_listened_stays_ended(held):
    s = held.start_run()["session"]
    held.until(s["id"], lambda snap: snap["ready"])
    held.prompt(s["id"], "now exit")
    held.daemon.stop()

    def runs():  # its process, on this machine, under its holder
        return [p for p in Path("/proc").glob("[0-9]*") if running(p, str(held.tmp))]
    for _ in range(250):
        if not runs():
            break
        time.sleep(0.02)
    else:
        raise AssertionError("the session never ended")
    held.daemon.start()  # its holder still waits to tell a daemon how it ended (SBX-27)
    back = held.until(s["id"], lambda snap: snap["session"]["exit"] is not None)["session"]
    assert (back["exit"], back["lost"]) == (3, False)


DEMO = {"demo app branch fix/x": "The demo of branch fix/x of app"}


@pytest.fixture
def served(tmp_path, monkeypatch):
    """The daemon in this process (to hold its first start in the making), in a HOME of its own, its
    sessions real processes under their holders, asked at its address by clients of their own, as
    different drivers ask it."""
    import shutil
    import tempfile
    path = f"{tmp_path}/bin:/usr/bin:/bin"
    monkeypatch.setenv("PATH", path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/docker").write_text("#!/bin/sh\n")
    (tmp_path / "bin/docker").chmod(0o755)
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")
    home = Path(tempfile.mkdtemp(prefix="sv-", dir="/tmp"))
    prepare(home, {"PATH": path})
    held = daemon.Sandbox()
    held.address = wire.address("sandbox")  # the test's own port, not its manifest's (SVC-71)
    held.start({"HOME": str(home), "PATH": path})
    threading.Thread(target=held.serve, daemon=True).start()
    env = {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}

    def start(c, run_id):
        return c.start(argv=[sys.executable, str(STUB), "--run-id", run_id, "--chat"], cwd=tmp_path, env=env, run_id=run_id,
                       key=f"app/{run_id}", meta={"project": "app", "role": "coder"}, locks=DEMO,
                       prompt={"text": f"build it, {run_id}"})
    held.start_run, held.client = start, lambda: client.Client(env={**os.environ, "HOME": str(home)})
    yield held
    for s in held.sessions.live():
        s.stop()
    for s in list(held.sessions.sessions.values()):
        for _ in range(500):
            if s.exit is not None:
                break
            time.sleep(0.02)
    held.stop()
    shutil.rmtree(home, ignore_errors=True)


def test_of_starts_at_once_from_several_clients_on_one_branch_one_wins_and_the_branch_is_free_once_it_ended(served, monkeypatch):
    """DEV-88 across drivers: each start a client of its own, at the daemon's address. The first is held
    as it starts its holder, until the second has found the sessions' lock held (or got past the check
    to start a holder of its own, as it would if the check and the start were apart). Then DEV-90."""
    entered, arrived, go = threading.Event(), threading.Event(), threading.Event()
    served.sessions.lock = Watched(served.sessions.lock, arrived)
    hold = sessions.hold

    def holding(*a, **kw):
        if entered.is_set():
            arrived.set()
        else:
            entered.set()
            assert go.wait(10)
        return hold(*a, **kw)
    monkeypatch.setattr(sessions, "hold", holding)
    results = {}

    def one(run_id):
        try:
            results[run_id] = served.start_run(served.client(), run_id)["session"]
        except sessions.Conflict as e:
            results[run_id] = e
        arrived.set()
    first, second = threading.Thread(target=one, args=("aaaaaa",)), threading.Thread(target=one, args=("bbbbbb",))
    first.start()
    assert entered.wait(10)
    second.start()
    assert arrived.wait(10)
    go.set()
    for t in (first, second):
        t.join(20)
    assert results["aaaaaa"]["run_id"] == "aaaaaa" and isinstance(results["bbbbbb"], sessions.Conflict)
    assert str(results["bbbbbb"]).startswith("The demo of branch fix/x of app is held by another session: run aaaaaa, role coder")
    asking = served.client()
    assert [s["run_id"] for s in asking.list()] == ["aaaaaa"]  # nothing of the refused one
    with pytest.raises(sessions.Conflict, match="run aaaaaa"):  # nor of a third, later
        served.start_run(served.client(), "cccccc")
    asking.stop(results["aaaaaa"]["id"])
    for _ in range(500):
        if asking.get(results["aaaaaa"]["id"])["exit"] is not None:
            break
        time.sleep(0.02)
    assert served.start_run(served.client(), "cccccc")["new"]  # the holder ended: the branch is free


@pytest.mark.parametrize("spoil, message", [
    (lambda f: f.unlink(), "environment is missing: run ./install.sh"),               # INST-91
    (lambda f: f.chmod(0o666), "environment is writable by others \\(mode 0666\\)"),  # INST-94
])
def test_without_a_safe_environment_file_the_sandbox_service_does_not_start(short_tmp, own_block, spoil, message):  # noqa: F811  the fixture, by name
    """It is a process of the host, whose environment the file gives (until stage 4's part 4.3b2); the services in containers take none of theirs from it."""
    import re
    prepare(short_tmp, {"PATH": os.environ["PATH"]})
    spoil(short_tmp / ".config/claude-sandbox/environment")
    d = Daemon(short_tmp, name=SANDBOX[1], folder=SANDBOX[0])
    d.start(wait=False)
    assert d.proc.wait(30) == 1
    assert re.search("ERROR sandbox service: cannot start: .*" + message, d.said()), d.said()  # LOG-17
