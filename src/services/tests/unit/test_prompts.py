"""src/services/sandbox/host/sessions.py: a prompt on its way to the agent (SBX-44, SBX-45): the lines numbered, kept, sent again until the bridge has them, and handed to the run's next session, in-process, with the test in
the holder's place. The whole way, through kills and cuts, is the acceptance tests' (test_prompts.py there)."""
import base64
import hashlib
import json
import queue
import time

import pytest

from orchestration.host import Failed, PortError
from services.sandbox.host import sessions


@pytest.fixture
def all_(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sessions, "hold", lambda *_, **__: None)
    return sessions.Sessions(tmp_path / ".local/state/claude-sandbox/sessions")


def start(all_, key="p/1", **more):
    return all_.start(argv=["run.sh"], cwd="/", key=key, **more)[0]


def say(s, *events):
    s._data(b"".join(sessions.RS + json.dumps(e).encode() + b"\n" for e in events))


def up(s, confirms=True):
    """Its holder connected and its bridge ready: the holder's queue."""
    q, _ = s.held_by()
    say(s, {"type": "hello", "agent": "a", **({"confirms": True} if confirms else {})}, {"type": "ready", "agent": "a", "sides": True})
    return q


def raw(q) -> list:
    return [base64.b64decode(m["in"]) for m in [q.get_nowait() for _ in range(q.qsize())] if isinstance(m, dict) and "in" in m]


def lines(q) -> list:
    """(number, text or type) of each line the holder was given since."""
    return [(c.get("n"), c.get("text", c["type"])) for c in map(json.loads, raw(q))]


def shown(s) -> list:
    return [(e["text"], "queued" if e.get("queued") else "undelivered" if e.get("undelivered") else "") for e in s.events if e["type"] == "user"]


def full_disk(monkeypatch, s):
    """What is kept of the conversation cannot be written until the test undoes it."""
    real = s._ask

    def ask(op, collection, **fields):
        if op == "blob.put":
            raise Failed("No space left on device")
        return real(op, collection, **fields)
    monkeypatch.setattr(s, "_ask", ask)
    return lambda: monkeypatch.setattr(s, "_ask", real)


def later(s, seconds):
    s.since -= seconds
    s.all.look()


def test_a_line_is_kept_before_it_goes(all_):
    """SBX-44: a daemon killed right after finds it, under the number it went with."""
    s = start(all_)
    q = up(s)
    s.prompt("one")
    s.tell({"type": "interrupt"})
    kept = json.loads((s.dir / "state.json").read_text())
    assert [(line["n"], line["command"]["type"]) for line in kept["lines"]] == [(1, "prompt"), (2, "interrupt")] and kept["numbered"] == 2
    assert lines(q) == [(1, "one"), (2, "interrupt")]


def test_every_line_has_the_digest_of_what_follows_it(all_):
    s = start(all_)
    q = up(s)
    s.prompt("ünï")
    [line] = raw(q)
    head, rest = line[:-1].split(b'", ', 1)
    assert head == b'{"n": "' + hashlib.sha256(rest).hexdigest().encode() and json.loads(line)["n"] == 1


def test_one_got_confirms_all_up_to_its_number_and_the_messages_keep_their_order(all_):
    s = start(all_)
    up(s)
    for text in ("a", "b", "c"):
        s.prompt(text)
    say(s, {"type": "text", "id": "t", "text": "said meanwhile"}, {"type": "got", "n": 2})
    assert [e.get("text") for e in s.events] == ["said meanwhile", "a", "b", "c"] and shown(s) == [("a", ""), ("b", ""), ("c", "queued")]
    assert [line["n"] for line in s.lines] == [3]


@pytest.mark.parametrize("n", [None, True, "1", -1, 1.5, {}])
def test_a_got_that_is_none_changes_nothing(all_, n):
    s = start(all_)
    q = up(s)
    s.prompt("a")
    lines(q)
    say(s, {"type": "got", "n": n})
    assert shown(s) == [("a", "queued")] and lines(q) in ([], [(1, "a")])


def test_lines_that_came_too_early_have_the_rest_sent_again_once(all_):
    """Each of them is answered with the last the bridge has: the rest goes again for the first of those answers alone."""
    s = start(all_)
    q = up(s)
    for text in "abcd":
        s.prompt(text)
    lines(q)
    say(s, {"type": "got", "n": 1}, {"type": "got", "n": 1}, {"type": "got", "n": 1})
    assert lines(q) == [(2, "b"), (3, "c"), (4, "d")]
    say(s, {"type": "got", "n": 2}, {"type": "got", "n": 2})
    assert lines(q) == [(3, "c"), (4, "d")]


def test_what_is_not_confirmed_goes_again_after_10_s_then_ever_later_while_nothing_comes(all_):
    """An agent that takes nothing for an hour is not sent a big prompt 360 times; one that says something is sent it again after 10 s."""
    s = start(all_)
    q = up(s)
    s.prompt("a")
    lines(q)
    later(s, 9)
    assert lines(q) == []
    later(s, 1)
    assert lines(q) == [(1, "a")]
    later(s, 10)
    assert lines(q) == []
    later(s, 10)
    assert lines(q) == [(1, "a")]
    say(s, {"type": "status", "state": "idle"})
    later(s, 10)
    assert lines(q) == [(1, "a")]
    say(s, {"type": "got", "n": 1})
    later(s, 1000)
    assert lines(q) == []


def test_nothing_goes_again_before_the_agent_is_ready_or_once_the_session_is_stopped(all_):
    s = start(all_)
    q = up(s)
    s.prompt("a")
    s.stop()
    lines(q)
    later(s, 100)
    assert lines(q) == []


def test_a_command_that_cannot_be_kept_goes_without_a_number_and_leaves_no_gap(all_, monkeypatch):
    """An agent can be interrupted though the disk is full, as before."""
    s = start(all_)
    q = up(s)
    undo = full_disk(monkeypatch, s)
    s.tell({"type": "interrupt"})
    undo()
    s.prompt("after")
    assert lines(q) == [(None, "interrupt"), (1, "after")]


def test_a_prompt_that_cannot_be_kept_is_as_if_it_had_not_come(all_, monkeypatch):
    """Waiting for the agent, too; and the error says nothing of it (the prompt is the user's)."""
    s = start(all_)
    s.held_by()
    undo = full_disk(monkeypatch, s)
    with pytest.raises(PortError) as e:
        s.prompt("a secret plan")
    assert e.value.kind == "failed" and "secret plan" not in str(e.value)
    assert (s.events, s.waiting, s.title, s.sent) == ([], [], "", 0)
    undo()
    s.prompt("fine")
    assert shown(s) == [("fine", "queued")] and s.title == "fine"


def test_what_cannot_be_kept_as_the_agent_gets_ready_goes_once_it_can_be(all_, monkeypatch, caplog):
    """No line goes under a number that is not kept: the one after a kill would have it too."""
    s = start(all_, prompt={"text": "a secret plan"})
    q, _ = s.held_by()
    undo = full_disk(monkeypatch, s)
    say(s, {"type": "hello", "agent": "a", "confirms": True}, {"type": "ready", "agent": "a"})
    later(s, 2)
    assert lines(q) == [] and shown(s) == [("a secret plan", "queued")]
    undo()
    later(s, 2)
    assert lines(q) == [(1, "a secret plan")] and "secret plan" not in caplog.text


def test_a_bridge_that_confirms_nothing_is_sent_what_waited_once_though_the_service_is_killed_right_after(all_):
    """SBX-44: `ready` is read again from the log by the next daemon, unless what it did is kept."""
    s = start(all_, prompt={"text": "a"})
    q = up(s, confirms=False)
    assert lines(q) == [(None, "a")]
    after = sessions.Sessions(all_.dir)
    after.restore()
    [back] = after.sessions.values()
    assert back.ready and lines(back.held_by()[0]) == []


def test_a_daemon_that_stops_hands_each_holder_what_it_has_for_it_first(all_, monkeypatch):
    """Regression: hold_session ended as the daemon stopped, with a prompt just accepted still in its queue."""
    s = start(all_)
    q = up(s, confirms=False)
    s.prompt("last")
    started = time.monotonic()
    all_.hand_over(0.2)  # nobody takes it: not waited for longer than that
    assert 0.15 < time.monotonic() - started < 5
    told = [q.get_nowait() for _ in range(q.qsize())]
    assert "in" in told[0] and not isinstance(told[-1], dict)
    with pytest.raises(PortError, match="stops"):  # neither handed on nor kept: not accepted
        s.prompt("too late")
    assert shown(s) == [("last", "")]


def test_the_holder_of_a_session_deleted_just_before_is_told_to_hang_up(all_):
    """Regression: the session is no longer among those there are, and its process ran on."""
    s = start(all_)
    q = up(s)
    all_.remove(s)
    all_.hand_over(0)
    told = [q.get_nowait() for _ in range(q.qsize())]
    assert {"hangup": True} in told and not isinstance(told[-1], dict)
    s.let_go(q)
    assert not all_.holders


def test_one_that_confirms_accepts_to_the_last_since_the_next_daemon_sends_it(all_):
    s = start(all_)
    up(s)
    all_.hand_over(0)
    s.prompt("late")
    after = sessions.Sessions(all_.dir)
    after.restore()
    [back] = after.sessions.values()
    back.confirms, back.ready = True, True
    assert [line["command"]["text"] for line in back.lines] == ["late"]


# --- SBX-45 ---------------------------------------------------------------------------------------------------------------------

def test_what_was_not_confirmed_goes_to_the_runs_next_session_with_a_pick_its_agent_never_took(all_):
    s = start(all_)
    up(s)
    s.prompt("had")
    say(s, {"type": "got", "n": 1}, {"type": "status", "state": "idle"})
    s.tell({"type": "model", "id": "two"})
    s.prompt("not had", files=[{"name": "a.txt", "data": "aGk="}])
    listening, heard = queue.Queue(), []
    s.listeners.append(listening)
    with s.lock:
        s.ended(0)
    while (e := listening.get(timeout=1)) is not None:
        heard.append(e["type"])
    assert heard[-2:] == ["undelivered", "exit"] and shown(s) == [("had", ""), ("not had", "undelivered")]
    again = start(all_)
    q = up(again)
    sent = [json.loads(line) for line in raw(q)]
    assert [(c["n"], c.get("id") or c["text"].split(">")[0]) for c in sent] == [(1, "two"), (2, "<session-resumed"), (3, "not had")]
    assert sent[-1]["files"] == [{"name": "a.txt", "data": "aGk="}] and list(all_.sessions) == [again.id]


def test_a_session_that_ended_under_a_service_of_before_shows_what_waited_as_not_delivered(all_):
    """WEB-333: it kept them as `queued`, which the page would show as waiting for ever."""
    s = start(all_, prompt={"text": "never had"})
    with s.lock:
        s.ended(1)
    file = s.dir / "state.json"
    kept = json.loads(file.read_text())
    for event in (kept["events"][0], kept["waiting"][0][0]):
        del event["undelivered"]
        event["queued"] = True
    file.write_text(json.dumps({k: v for k, v in kept.items() if k not in ("confirms", "numbered", "lines")}))
    after = sessions.Sessions(all_.dir)
    after.restore()
    assert shown(after.get(s.id)) == [("never had", "undelivered")]
    assert [text for _, text in lines(up(start(after)))] == ["never had"]


def test_what_a_session_without_a_record_left_that_cannot_be_removed_stops_no_service(all_, monkeypatch):
    s = start(all_)
    after = sessions.Sessions(all_.dir)
    real = after.store.ask

    def ask(op, args):
        if op == "log.list":
            raise Failed("Permission denied")
        return real(op, args)
    monkeypatch.setattr(after.store, "ask", ask)
    after.restore()
    assert list(after.sessions) == [s.id]


@pytest.mark.parametrize("killed", ["before the new one has a record", "before the old one is forgotten"])
def test_a_daemon_killed_as_a_run_is_resumed_loses_no_prompt_and_gives_none_twice(all_, monkeypatch, killed):
    """SBX-45: the session of before goes only once the new one is kept with all it took over; a daemon that starts then finds one of them."""
    class Killed(BaseException):
        pass

    def kill(*_, **__):
        raise Killed()
    s = start(all_, prompt={"text": "never had"})
    with s.lock:
        s.ended(1)
    if killed == "before the old one is forgotten":
        monkeypatch.setattr(all_, "drop", kill)
    else:
        real = sessions.Session._ask
        monkeypatch.setattr(sessions.Session, "_ask", lambda self, op, collection, **f: kill() if (op, collection) == ("record.put", "sessions") else real(self, op, collection, **f))
    with pytest.raises(Killed):
        start(all_)
    monkeypatch.undo()
    monkeypatch.setenv("HOME", str(all_.home))
    monkeypatch.setattr(sessions, "hold", lambda *_, **__: None)
    after = sessions.Sessions(all_.dir, home=all_.home)
    after.restore()
    [left] = after.sessions.values()
    assert (left.id == s.id) == (killed == "before the new one has a record")
    assert [p.name for p in all_.dir.iterdir()] == [left.id]  # nothing of the other, whose prompt it holds too
    if left.exit is None:  # its holder never started
        with left.lock:
            left.lost()
    q = up(start(after))
    assert [text for _, text in lines(q) if not text.startswith("<")] == ["never had"]


def test_a_resumed_run_that_cannot_start_leaves_the_session_of_before_with_its_prompts(all_, monkeypatch):
    s = start(all_, prompt={"text": "never had"})
    with s.lock:
        s.ended(1)

    def fail(*_, **__):
        raise OSError("no python")
    monkeypatch.setattr(sessions, "hold", fail)
    with pytest.raises(OSError):
        start(all_)
    assert list(all_.sessions) == [s.id] and shown(s) == [("never had", "undelivered")] and (s.dir / "state.json").exists()
