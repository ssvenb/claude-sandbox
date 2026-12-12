"""src/services/sandbox/host/daemon.py and client.py: the sessions served on a socket and asked
over it, the daemon in this process and its sessions held by no holder."""
import base64
import json
import socket
import sys
import threading
import time

import pytest

from services.sandbox.host import client, daemon, sessions


@pytest.fixture
def served(monkeypatch, tmp_path):
    """A daemon in this process over sessions of no holder: `served.all`, and `served.client`."""
    monkeypatch.setattr(sessions, "hold", lambda folder, argv, cwd, env=None, size=None: None)
    monkeypatch.setattr(sessions.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    monkeypatch.setattr(sessions.Session, "_ctl", lambda self, message: self.__dict__.setdefault("ctl", []).append(message))
    monkeypatch.setattr(daemon, "SETTLE", 0.01)
    served = daemon.Daemon(sessions.Sessions(tmp_path / "state"))
    served.all, served.client = served.sessions, client.Client(tmp_path / "state", spawn=False)
    threading.Thread(target=served.serve, daemon=True).start()
    yield served
    served.close()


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
    with pytest.raises(ValueError, match="no such op"):
        served.client.call("exec")
    with pytest.raises(ValueError, match="missing 'id'"):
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


def raw(served, line):
    conn = served.client._dial()
    conn.sendall(line + b"\n")
    answer = conn.makefile("rb").readline()
    conn.close()
    return json.loads(answer)


def test_a_request_that_is_none_is_answered_with_why(served):
    assert raw(served, b"not json")["error"]["kind"] == "ValueError"
    assert "speaks version 1" in raw(served, b'{"v": 2, "op": "list"}')["error"]["message"]
    assert "args are an object" in raw(served, b'{"v": 1, "op": "list", "args": []}')["error"]["message"]
    assert raw(served, b'{"v": 1, "op": "list"}') == {"ok": []}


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


def test_pings_keep_a_quiet_stream_and_are_not_the_clients_to_see(served, monkeypatch):
    monkeypatch.setattr(daemon, "PING", 0.02)
    _, s = started(served)
    stream = iter(served.client.attach(s.id))
    next(stream)
    time.sleep(0.1)  # several pings' worth
    say(s, {"type": "notice", "text": "after a while"})
    assert next(stream) == {"event": {"type": "notice", "text": "after a while"}}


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


def test_hello_says_which_code_the_daemon_is(served):
    hello = served.client.call("hello")
    assert hello == {"v": 1, "stamp": daemon.stamp(), "pid": daemon.os.getpid()}


def test_a_daemon_leaves_its_socket_and_saves_what_it_knows_as_it_closes(served):
    _, s = started(served)
    s.title = "Kept"
    served.close()
    assert not (served.dir / daemon.SOCKET).exists()
    assert json.loads((s.dir / "state.json").read_text())["title"] == "Kept"
    with pytest.raises(client.Failed, match="no session daemon answers"):
        served.client.list()
    served.close()  # twice is once


def test_a_daemon_takes_the_place_of_a_socket_one_left_behind(tmp_path):
    folder = tmp_path / "state"
    folder.mkdir()
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(folder / daemon.SOCKET))
    stale.close()  # its file stays, nobody listens
    d = daemon.Daemon(sessions.Sessions(folder))
    threading.Thread(target=d.serve, daemon=True).start()
    assert client.Client(folder, spawn=False).list() == []
    assert (folder / daemon.SOCKET).stat().st_mode & 0o777 == 0o600  # yours alone
    d.close()


def test_an_idle_daemon_leaves_once_nothing_runs_and_nobody_asks(monkeypatch, tmp_path):
    monkeypatch.setattr(sessions, "hold", lambda folder, argv, cwd, env=None, size=None: None)
    monkeypatch.setattr(sessions.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    d = daemon.Daemon(sessions.Sessions(tmp_path / "state"), idle=0.1)
    thread = threading.Thread(target=d.serve, daemon=True)
    thread.start()
    c = client.Client(tmp_path / "state", spawn=False)
    s = d.sessions.get(c.start(argv=["x"], cwd="/")["session"]["id"])
    time.sleep(0.4)
    assert c.list()  # something runs: it stays
    with d.sessions.lock:
        s._end(0)
    watching = c.watch()
    time.sleep(0.4)
    assert c.list()  # somebody watches: it stays
    watching.close()
    thread.join(5)
    assert not thread.is_alive() and d.closing.is_set()


def test_a_main_without_its_folder_says_how_it_is_called(capsys):
    assert daemon.main([]) == 2 and "usage: daemon.py DIR" in capsys.readouterr().err


def test_a_daemon_that_went_as_it_was_asked_is_asked_once_more(served, monkeypatch):
    """Regression: a daemon killed that moment still took the connection, and the request failed
    (connection reset) instead of reaching the daemon started in its place."""
    c = client.Client(served.dir)
    c.checked = True
    real, dialled = c._connect, []

    def dying():
        conn = real()
        dialled.append(conn)
        if len(dialled) == 1:
            conn.close()  # the first answers nothing: sending on it fails
        return conn
    monkeypatch.setattr(c, "_connect", dying)
    assert c.list() == [] and len(dialled) == 2
    dialled.clear()
    monkeypatch.setattr(c, "_connect", lambda: (_ for _ in ()).throw(ConnectionRefusedError("gone")))
    with pytest.raises(client.Failed, match="the session daemon: .*gone"):
        c.list()
    quiet = client.Client(served.dir, spawn=False)  # one that starts none says so at once
    served.close()
    with pytest.raises(client.Failed):
        quiet.list()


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
    served.close()
    assert list(messages) == []  # it ends, without a word: what the session prints from here on is its holder's to keep
    until(lambda: not s.listeners)


def test_a_daemon_that_gives_up_at_its_start_is_a_failure_saying_what_it_said_at_once(tmp_path):
    class GivesUp(client.Client):
        def _command(self, script):
            return [sys.executable, "-c", "import sys; print('earlier', flush=True); sys.exit('❌ session daemon: it will not')"]
    began = time.monotonic()
    with pytest.raises(client.Failed) as failed:
        GivesUp(tmp_path / "sessions").list()
    assert str(failed.value) == f"the session daemon did not start: ❌ session daemon: it will not (see {tmp_path / 'sessions/daemon.log'})"
    assert time.monotonic() - began < client.STARTING  # not the whole wait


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
    served.close()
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
    closing = threading.Thread(target=served.close)
    closing.start()
    went = 0
    while stream.send(key(b"z")):  # until the daemon takes no more, while it still drains what it has
        went += 1
        assert went < 10000 and closing.is_alive()
    assert closing.is_alive() and not served.closed.is_set()  # it failed while the connection was still open
    go.set()
    closing.join(5)
    assert s.ctl == [key(b"a")] + [key(b"z")] * went
    stream.close()
