"""src/services/sandbox/host/daemon.py and client.py: the sandbox service's sessions (SBX-07) served on
its socket and asked over it, the daemon in this process and its sessions held by no holder."""
import base64
import json
import os
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from acceptance.services import prepare
from services.interface import wire
from interfaces.service.host import sandbox as client
from services.sandbox.host import daemon, sessions


@pytest.fixture
def home():
    """A HOME (a short path: a socket's is at most 108 bytes) as install.sh leaves it for the services:
    the environment file and the service key."""
    path = Path(tempfile.mkdtemp(prefix="sd-", dir="/tmp"))
    prepare(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


def serve(home):
    """The sandbox service's daemon in this process, in `home`: `.all` its sessions, `.client` the driver's."""
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    served = daemon.Sandbox()
    served.start(dict(env))
    threading.Thread(target=served.serve, daemon=True).start()
    served.all, served.client = served.sessions, client.Client(env=env)
    served.client.service.wait = 0.5
    return served


@pytest.fixture
def served(monkeypatch, home):
    """A daemon in this process over sessions of no holder: `served.all`, and `served.client`."""
    monkeypatch.setattr(sessions, "hold", lambda home, folder, argv, cwd, env=None, size=None: None)
    monkeypatch.setattr(sessions.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    monkeypatch.setattr(sessions.Session, "_ctl", lambda self, message: self.__dict__.setdefault("ctl", []).append(message))
    monkeypatch.setattr(daemon, "SETTLE", 0.01)
    served = serve(home)
    yield served
    served.stop()


def say(s, *events):
    s._data(b"".join(sessions.RS + json.dumps(e).encode() + b"\n" for e in events))


def started(served, **kw):
    """A session started over the socket: what the client was told, and the session itself."""
    told = served.client.start(**{"argv": ["run.sh"], "cwd": "/", "run_id": "0a1b2c", "key": "/p/0a1b2c", **kw})
    return told, served.all.get(told["session"]["id"])


def test_a_session_is_started_listed_and_told_over_the_socket(served):
    assert served.client.list() == []
    told, s = started(served, meta={"project": "/p"}, info={"model": "fable"})
    assert told["new"] and told["session"] == s.summary() and told["session"]["meta"] == {"project": "/p"}
    assert served.client.list() == [s.summary()] and served.client.get(s.id) == s.summary()
    again, same = started(served)
    assert not again["new"] and same is s  # the live one of that run
    assert served.client.prompt(s.id, "first", nonce="n1")["waiting"] == 1
    say(s, {"type": "ready", "agent": "claude", "sides": True})
    assert served.client.tell(s.id, {"type": "task", "id": "t1"})["status"] == "working"
    assert served.client.side(s.id, None, "why?") == "1"
    sent = [json.loads(base64.b64decode(m["in"])) for m in s.ctl if "in" in m]
    assert sent == [{"type": "prompt", "text": "first"}, {"type": "task", "id": "t1"}, {"type": "side", "id": "1", "text": "why?"}]
    snapshot = served.client.snapshot(s.id)
    assert snapshot["type"] == "snapshot" and [e["text"] for e in snapshot["events"]] == ["first"] and len(snapshot["sides"]) == 1


def test_a_refusal_is_the_sessions_own_whoever_asks(served, monkeypatch):
    with pytest.raises(sessions.NotFound, match="no such session"):
        served.client.get("nope")
    with pytest.raises(ValueError, match="a run id is 6 hex chars"):
        served.client.start(argv=["x"], cwd="/", run_id="nothex")
    _, s = started(served)
    with pytest.raises(sessions.Conflict, match="not ready"):
        served.client.side(s.id, None, "too early")
    with pytest.raises(ValueError, match="a prompt is text"):
        served.client.prompt(s.id, "  ")
    with pytest.raises(ValueError, match="a command is an object with its type"):
        served.client.tell(s.id, "interrupt")
    with pytest.raises(client.Failed, match="no op exec"):  # SVC-49: not sent
        served.client.call("exec")
    with pytest.raises(client.Failed, match="takes other args"):
        served.client.call("get")

    def fail(*a, **kw):
        raise OSError("no python")
    monkeypatch.setattr(sessions, "hold", fail)
    with pytest.raises(client.Failed, match="no python"):
        served.client.start(argv=["x"], cwd="/")


def test_a_start_refused_for_a_lock_another_session_holds_is_a_conflict_over_the_socket(served):
    """DEV-83, DEV-84: whichever driver asks, the daemon refuses it, naming the holder."""
    locks = {"demo app branch fix/x": "The demo of branch fix/x of app"}
    _, holder = started(served, meta={"project": "app", "role": "coder"}, locks=locks)
    with pytest.raises(sessions.Conflict, match="The demo of branch fix/x of app is held by another session: run 0a1b2c, role coder"):
        served.client.start(argv=["run.sh"], cwd="/", run_id="ffffff", key="app/ffffff", locks=locks)
    assert [s["id"] for s in served.client.list()] == [holder.id]


def raw(served, *lines):
    """The answers to `lines` on one connection to the daemon's socket."""
    conn = socket.socket(socket.AF_UNIX)
    fd = os.open(served.dir, os.O_PATH)
    conn.connect(f"/proc/self/fd/{fd}/{wire.SOCKET}")
    os.close(fd)
    with conn, conn.makefile("rb") as f:
        out = []
        for line in lines:
            conn.sendall(line + b"\n")
            out.append(json.loads(f.readline()))
        return out


def test_the_sessions_ops_are_the_drivers_alone(served, home):
    """SBX-07, SVC-27: a run's plugin (a valid token) calling list is refused, naming it and the op."""
    hello = b'{"v": 1, "op": "hello", "args": {}}'
    token = wire.sign("plugin:p@0a1b2c-00000000", (home / wire.STATE / wire.KEY).read_bytes())
    said = raw(served, hello, json.dumps({"v": 1, "op": "list", "args": {}, "token": token}).encode())[1]
    assert said["error"]["kind"] == "refused" and "plugin:p@0a1b2c-00000000 may not call list" in said["error"]["message"]
    assert raw(served, hello, b'{"v": 1, "op": "list"}')[1] == {"ok": []}
    assert raw(served, b'{"v": 1, "op": "list"}')[0]["error"]["kind"] == "bad_request"  # hello first (SVC-15)


def test_an_attached_client_gets_the_conversation_then_each_event_until_it_ends(served):
    _, s = started(served)
    say(s, {"type": "ready", "agent": "claude"})
    stream = iter(served.client.attach(s.id))
    first = next(stream)["ok"]
    assert first["type"] == "snapshot" and first["ready"] and s.listeners
    served.client.prompt(s.id, "hi")
    say(s, {"type": "delta", "id": "a", "text": "Done."})
    assert [next(stream) for _ in range(3)] == [
        {"event": {"type": "user", "id": "u1", "text": "hi"}}, {"event": {"type": "status", "state": "working"}},
        {"event": {"type": "delta", "id": "a", "text": "Done."}}]
    s._end(0)
    assert list(stream) == [{"event": {"type": "exit", "code": 0}}, {"end": True}]
    with pytest.raises(sessions.NotFound):
        served.client.attach("nope")


def until(test, within=5):
    for _ in range(within * 100):
        if test():
            return
        time.sleep(0.01)
    raise AssertionError("it did not happen")


def test_a_client_that_hangs_up_is_let_go_of_at_once(served):
    """Regression: a closed tab was only noticed at the next ping, its listener filling up meanwhile."""
    _, s = started(served)
    stream = served.client.attach(s.id)
    watching = served.client.watch()
    until(lambda: s.listeners and served.all.watchers)
    stream.close()
    watching.close()
    until(lambda: not s.listeners and not served.all.watchers)


def test_a_watcher_gets_every_summary_then_each_change_gathered_and_what_went(served):
    told, s = started(served)
    watching = iter(served.client.watch())
    assert next(watching) == {"ok": [told["session"]]}
    say(s, {"type": "ready", "agent": "claude"}, *({"type": "delta", "id": "a", "text": f"{i} "} for i in range(50)))
    change = next(watching)["session"]  # fifty words: one change, not fifty
    assert (change["id"], change["said"], change["ready"]) == (s.id, " ".join(map(str, range(50))), True)
    other, o = started(served, run_id="ffffff", key="/p/ffffff")
    assert next(watching)["session"]["id"] == o.id
    served.client.remove(o.id)
    assert served.all.sessions == {s.id: s}
    messages = []
    for message in watching:
        messages.append(message)
        if "gone" in message:
            break
    assert messages[-1] == {"gone": o.id}


def test_a_stopped_session_is_stopped_and_a_removed_one_forgotten(served, monkeypatch):
    killed = []
    monkeypatch.setattr(sessions.os, "killpg", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(sessions, "remove_container", lambda run_id: killed.append(run_id))
    _, s = started(served)
    assert served.client.stop(s.id)["id"] == s.id
    until(lambda: killed == [4242, "0a1b2c"] or killed == ["0a1b2c", 4242])
    s._end(0)
    assert served.client.remove(s.id) == {} and served.client.list() == [] and not s.dir.exists()


def test_hello_names_the_sandbox_service(served):
    hello = served.client.call("hello")
    assert hello["service"] == "sandbox" and hello["v"] == 1 and hello["ops"]["attach"]["stream"] is True


def test_a_daemon_saves_what_it_knows_as_it_stops(served):
    _, s = started(served)
    s.title = "Kept"
    served.stop()
    assert json.loads((s.dir / "state.json").read_text())["title"] == "Kept"
    with pytest.raises(client.Failed, match="systemctl --user status claude-sandbox-sandbox.service"):
        served.client.list()
    served.stop()  # twice is once


def test_a_daemon_takes_the_place_of_a_socket_one_left_behind(home):
    folder = home / wire.STATE / "sessions"
    folder.mkdir(mode=0o700)
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(folder / wire.SOCKET))
    stale.close()  # its file stays, nobody listens
    d = serve(home)
    try:
        assert d.client.list() == []
        assert (folder / wire.SOCKET).stat().st_mode & 0o777 == 0o600  # yours alone
    finally:
        d.stop()


def test_a_terminal_session_is_attached_to_both_ways(served):
    told, s = started(served, ui="terminal", title="fix it", size=[30, 100])
    assert (told["session"]["ui"], told["session"]["title"], told["session"]["status"]) == ("terminal", "fix it", "working")
    (s.dir / "out").write_bytes(b"0123456789")
    s._data(b"0123456789")
    stream = served.client.attach(s.id, most=4)
    messages = iter(stream)
    first = next(messages)["ok"]
    assert first["type"] == "terminal" and base64.b64decode(first["printed"]) == b"6789"
    assert stream.send({"in": base64.b64encode(b"ls\r").decode()}) and stream.send({"size": [40, 120]})
    assert stream.send({"junk": 1}) and stream.send({"size": "wide"}) and stream.send({"in": "%%"})  # none of them ends it
    until(lambda: len(s.__dict__.get("ctl", [])) >= 2)
    assert s.ctl[:2] == [{"in": base64.b64encode(b"ls\r").decode()}, {"size": [40, 120]}]
    s._data(b"\x1b[2Jdrawn")
    assert next(messages) == {"o": base64.b64encode(b"\x1b[2Jdrawn").decode()}
    with served.all.lock:
        s._end(5)
    assert list(messages) == [{"event": {"type": "exit", "code": 5}}, {"end": True}]
    assert not stream.send({"in": ""}) or True  # to a stream that ended: not an error
    whole = next(iter(served.client.attach(s.id, most=None)))["ok"]
    assert base64.b64decode(whole["printed"]) == b"0123456789" and whole["session"]["exit"] == 5


def test_a_chat_takes_no_keys_from_whoever_attached(served):
    _, s = started(served)
    stream = served.client.attach(s.id)
    next(iter(stream))
    stream.send({"in": base64.b64encode(b"x").decode()})
    stream.send({"size": [40, 120]})
    time.sleep(0.1)
    assert "ctl" not in s.__dict__
    stream.close()


def test_a_daemon_that_closes_hangs_up_on_whoever_is_attached(served):
    """Regression: a stream's connection stayed open under the thread that reads what its client
    sends, so a terminal attached to a daemon that left was never told, and never attached anew."""
    _, s = started(served, ui="terminal")
    stream = served.client.attach(s.id)
    messages = iter(stream)
    next(messages)
    served.stop()
    assert list(messages) == []  # it ends, without a word: what the session prints from here on is its holder's to keep
    until(lambda: not s.listeners)


def gated(monkeypatch):
    """Sessions whose first key is held up until `go`: what was typed after it stays unread in the
    daemon's end of the stream's socket meanwhile. `typing` is set once the first is being typed."""
    go, typing = threading.Event(), threading.Event()

    def ctl(self, message):
        if "in" in message and not typing.is_set():
            typing.set()
            assert go.wait(5)
        self.__dict__.setdefault("ctl", []).append(message)
    monkeypatch.setattr(sessions.Session, "_ctl", ctl)
    return go, typing


def key(data):
    return {"in": base64.b64encode(data).decode()}


def test_a_daemon_that_closes_hands_on_the_keys_its_client_already_sent(served, monkeypatch):
    """Regression (#316): a key whose send() went, but which the daemon had not read yet as it
    closed, was lost with the daemon's process: its client could not know to send it again."""
    go, typing = gated(monkeypatch)
    _, s = started(served, ui="terminal")
    stream = served.client.attach(s.id)
    messages = iter(stream)
    next(messages)
    assert stream.send(key(b"a")) and stream.send(key(b"b")) and stream.send({"size": [40, 120]}) and stream.send(key(b"c"))
    assert typing.wait(5)  # "a" is being typed, the rest unread
    threading.Timer(0.2, go.set).start()
    served.stop()
    assert s.ctl == [key(b"a"), key(b"b"), {"size": [40, 120]}, key(b"c")]  # all of it, in order, once, before it closed
    assert list(messages) == []  # and its client is hung up on, to attach to the next daemon


def test_what_a_client_sends_once_the_daemon_is_closing_fails_to_be_sent_again(served, monkeypatch):
    """A key sent as the daemon drains its streams either went, and is typed, or fails, for the
    client to send it to the next daemon (terminal.py): never both, never neither."""
    go, typing = gated(monkeypatch)
    _, s = started(served, ui="terminal")
    stream = served.client.attach(s.id)
    next(iter(stream))
    assert stream.send(key(b"a"))
    assert typing.wait(5)
    closing = threading.Thread(target=served.stop)
    closing.start()
    went = 0
    while stream.send(key(b"z")):  # until the daemon takes no more, while it still drains what it has
        went += 1
        assert went < 10000 and closing.is_alive()
    assert closing.is_alive()  # it failed while the connection was still open
    go.set()
    closing.join(5)
    assert s.ctl == [key(b"a")] + [key(b"z")] * went
    stream.close()


def test_an_open_runs_plugins_are_what_its_open_run_was_told_till_it_closes(served):
    """WEB-305: what a run started with (its ENABLED_PLUGINS, its role's included), as its open_run said it."""
    run = client.RunSandbox(None, served.client.env)
    run.client.wait = 0.5
    assert served.client.run_plugins("0a1b2c-12345678") is None  # not open
    run.open_run("0a1b2c-12345678", os.getpid(), {"ENABLED_PLUGINS": "git-workspace mermaid", "RUN_ID": "0a1b2c"})
    assert served.client.run_plugins("0a1b2c-12345678") == ["git-workspace", "mermaid"]
    assert served.client.run_plugins("../0a1b2c-12345678") is None  # no path, only a run's id
    run.client.call("close_run", run="0a1b2c-12345678")
    assert served.client.run_plugins("0a1b2c-12345678") is None


def test_a_summary_keeps_the_whole_title_and_the_whole_last_message(served):
    """WEB-322: the first message (its title, whitespace squeezed) and the last one are listed whole,
    not cut, for the dashboard's extended view to show them all."""
    told, s = started(served, title="  " + "word " * 60)
    assert told["session"]["title"] == " ".join(["word"] * 60)
    plain, p = started(served, run_id="ffffff", key="/p/ffffff")
    served.client.prompt(p.id, "ask " * 80)
    say(p, {"type": "ready", "agent": "claude"}, {"type": "text", "id": "a", "text": "said " * 200})
    got = served.client.get(p.id)
    assert got["title"] == " ".join(["ask"] * 80) and got["said"] == " ".join(["said"] * 200)
