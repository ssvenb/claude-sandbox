"""src/interfaces/driver/host/ending.py: the sessions of a sandbox service of before part 4.3b2 listed and ended as install.sh updates (STK-19): how that service is asked,
in either version of the wire, which sessions run, and when all is over."""
import json
import socket
import threading

import pytest

from interfaces.driver.host import ending
from interfaces.service.host.client import Error

OP = {"args": {}, "stream": False, "callers": ["driver"]}
OPS = {"list": OP, "stop": {**OP, "args": {"id": {"type": "string", "required": True}}}}  # as part 4.3b1's service lists them


def session(sid, exit=None, title="a title", **meta):
    return {"id": sid, "exit": exit, "title": title, "meta": meta}


class Service:
    """The service of before, asked in this process: `.sessions`; one stopped has ended by the next `list`; `.asked` each request."""

    def __init__(self, *sessions):
        self.sessions, self.asked, self.lock = {s["id"]: s for s in sessions}, [], threading.Lock()
        self.on_stop = lambda s: s.update(exit=0)

    def __call__(self, op, **args):
        with self.lock:
            self.asked.append((op, *args.values()))
        if op == "list":
            return list(self.sessions.values())
        self.on_stop(self.sessions[args["id"]])

    def told(self):
        return sorted(a[1] for a in self.asked if a[0] == "stop")


@pytest.fixture
def at_once(monkeypatch):
    monkeypatch.setattr(ending, "AGAIN", 0.001)


@pytest.fixture
def record(services_home, monkeypatch):
    """The record of a run the service keeps as open, in this process's HOME."""
    monkeypatch.setenv("HOME", str(services_home.path))
    file = services_home.path / ".local/state/claude-sandbox/sessions/runs/r-1/run.json"
    file.parent.mkdir(parents=True)
    file.write_text("{}")
    return file


@pytest.fixture
def old_socket(services_home, monkeypatch):
    """A service of version 1 on its socket: `.heard` each connection's requests, `.answers` {op: its answer's line}."""
    monkeypatch.setenv("HOME", str(services_home.path))
    folder = services_home.path / ".local/state/claude-sandbox/sessions"
    folder.mkdir(exist_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(folder / "daemon.sock"))
    server.listen(8)
    answers = {"hello": b'{"ok": {"v": 1}}\n', "list": json.dumps({"ok": [session("a")]}).encode() + b"\n", "stop": b'{"error": {"kind": "not_found", "message": "gone"}}\n'}

    class Old:
        heard = []
    Old.answers = answers

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            Old.heard.append([])
            with conn, conn.makefile("rwb") as f:
                for line in f:
                    Old.heard[-1].append(json.loads(line))
                    f.write(Old.answers[Old.heard[-1][-1]["op"]])
                    f.flush()
                    if not Old.answers[Old.heard[-1][-1]["op"]]:
                        break  # it hangs up
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield Old
    server.shutdown(socket.SHUT_RDWR)
    server.close()
    thread.join(5)


def test_STK_19_a_service_of_before_stage_3_is_asked_on_its_socket_in_version_1_without_a_token(old_socket):
    ask = ending.of_before()
    assert ask is ending.version_1 and [s["id"] for s in ask("list")] == ["a"]
    with pytest.raises(Error, match="gone") as e:
        ask("stop", id="a")
    assert e.value.kind == "not_found"
    assert old_socket.heard[-1] == [{"v": 1, "op": "hello", "args": {}}, {"v": 1, "op": "stop", "args": {"id": "a"}}]


@pytest.mark.parametrize("answer", [b"", b"not json\n", b"[]\n"])
def test_what_answers_on_the_socket_in_another_way_is_an_error_and_no_crash(old_socket, answer):
    old_socket.answers["list"] = answer
    with pytest.raises(Error):
        ending.version_1("list")


def test_STK_19_any_other_is_asked_at_its_address_as_the_driver(stand_in, monkeypatch, services_home):
    for name, value in services_home.env.items():
        monkeypatch.setenv(name, value)
    there = stand_in("sandbox", lambda request: {"ok": [session("a")]}, ops=OPS)
    ask = ending.of_before()
    assert ending.running(ask) == [{"id": "a", "project": "", "title": "a title"}]
    ask("stop", id="a")
    assert there.asked_by("stop") == [("driver", {"v": 2, "op": "stop", "args": {"id": "a"}})]


def test_STK_20_the_sessions_that_run_by_their_id_project_and_title_and_none_that_ended():
    ask = Service(session("1", project="p", group="g"), session("2", group="g", title=None), session("3", project="", cwd="/of/mine"), session("4", exit=0, project="p"), session("5", exit=-1))
    assert ending.running(ask) == [{"id": "1", "project": "p", "title": "a title"}, {"id": "2", "project": "@g", "title": ""}, {"id": "3", "project": "/of/mine", "title": "a title"}]


def test_STK_19_each_is_stopped_once_and_none_waits_for_another(record, at_once):
    """Each `stop` is answered only once all have been asked: one after the other they would wait for good."""
    record.unlink()
    ask, together = Service(session("1"), session("2"), session("3", exit=0)), threading.Barrier(2)

    def on_stop(s):
        together.wait(30)
        s.update(exit=0)
    ask.on_stop = on_stop
    assert ending.stop(ask, ["1", "2"], within=60) and ask.told() == ["1", "2"]


def test_STK_19_it_is_over_once_no_session_runs_and_no_run_is_kept_as_open(record):
    ask = Service(session("1"))
    assert not ending.over(ask)
    ask.sessions["1"]["exit"] = 0
    assert not ending.over(ask)  # its exit hooks run
    record.unlink()
    assert ending.over(ask)


def test_STK_19_with_no_session_to_stop_a_run_that_is_ending_is_waited_for(record, at_once):
    asked = []

    def ask(op):
        asked.append(op)
        if len(asked) == 3:
            record.unlink()
        return []
    assert ending.stop(ask, [], within=60) and asked == ["list"] * 3


def test_STK_19_what_does_not_end_is_waited_for_so_long_and_no_longer(record, at_once):
    ask = Service(session("1"))
    ask.on_stop = lambda s: None
    assert ending.stop(ask, ["1"], within=0.05) is False and ask.told() == ["1"]


def test_a_service_that_is_away_for_a_moment_as_it_is_waited_for_is_asked_again(record, at_once):
    record.unlink()
    ask, fails = Service(session("1")), iter([True, True, False])

    def asked(op, **args):
        if op == "list" and next(fails, False):
            raise Error("failed", "away")
        return ask(op, **args)
    assert ending.stop(asked, ["1"], within=60)


def test_what_install_sh_is_told(monkeypatch, capsys):
    """`running`: the sessions in JSON, or null and why; `stop`: a word where not all was over; both end with status 0, for the update to go on (SBX-49)."""
    ask = Service(session("1", project="p"))
    monkeypatch.setattr(ending, "of_before", lambda: ask)
    assert ending.main(["running", "/root"]) == 0 and json.loads(capsys.readouterr().out) == [{"id": "1", "project": "p", "title": "a title"}]
    stopped = []
    monkeypatch.setattr(ending, "stop", lambda ask, ids: stopped.append(ids) or len(stopped) == 1)
    assert ending.main(["stop", "1", "2", "/root"]) == 0 and capsys.readouterr() == ("", "")
    assert ending.main(["stop", "/root"]) == 0 and "not every session has ended within 120 s" in capsys.readouterr().err
    assert stopped == [["1", "2"], []]

    def away(op, **args):
        raise Error("failed", "nobody there")
    monkeypatch.setattr(ending, "of_before", lambda: away)
    assert ending.main(["running", "/root"]) == 0
    said = capsys.readouterr()
    assert said.out == "null\n" and "nobody there" in said.err and said.err.startswith("⚠️  install.sh: ")
    assert ending.main(["x", "/root"]) == 2 and ending.main([]) == 2
