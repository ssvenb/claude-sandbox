"""src/services/delegation/host/daemon.py: the delegation service (ORC-58, ORC-216): which orchestrator runs'
requests it takes, the shape of each, and the hand-over to the one orchestrator driver connected
(ORC-295..ORC-299, ORC-302), a stand-in here. The service in this process, in a HOME of its own."""
import json
import os
import threading
import time

import pytest
from support.poll import until

from acceptance.services import Hold, address_of, greeted, token
from interfaces.service.host.client import Error
from interfaces.service.host.delegation import PART, Delegation
from services.delegation.host import contract, daemon as delegation_daemon
from services.interface import server
from services.interface.server import Refused


class Daemon:
    """The delegation service in this process, in HOME `home`: started, serving in a thread, stopped."""

    def __init__(self, home, env):
        self.home, self.env = home, env
        self.svc = delegation_daemon.Delegation()
        self.svc.start(dict(self.env))
        self.thread = threading.Thread(target=self.svc.serve, daemon=True)
        self.thread.start()

    def stop(self, close=True):
        for run in list(self.svc.runs.values()) if close else ():  # else as the daemon goes: what it keeps of them kept
            self.svc.close(run)
        self.svc.stop()
        self.thread.join(5)

    def driver(self):
        return Delegation(None, self.env)

    def plugin(self, run="abc123"):
        return Delegation(token(self.home, f"plugin:orchestrator@{run}"), self.env)

    def open(self, run="abc123", **env):
        """The run opened and its requests taken, as its driver interface and its plugin have it: its container."""
        self.driver().open_run(run, run_env(**env), starter=STARTER)
        self.driver().delegation_serve(run=run)
        return self.container(run)

    def container(self, run="abc123", **how):
        """A connection of the run's container's, at the service's address with its token, hello said, each time it is called."""
        return lambda: greeted(address_of(self.home, "delegation"), token(self.home, f"container@{run}"), **how)


@pytest.fixture
def daemon(home, env, monkeypatch):
    monkeypatch.setattr(delegation_daemon, "WAIT", 1.0)
    monkeypatch.setattr(delegation_daemon, "HANDOVER", 0.3)
    d = Daemon(home, env)
    yield d
    d.stop()


class Driver:
    """An orchestrator driver connected to `daemon`: `.told` every event, `.next(key)` the next with that key."""

    def __init__(self, daemon):
        self.service = daemon.driver()
        self.stream = self.service.requests()
        self.events = iter(self.stream)
        self.runs = next(self.events)["ok"]["runs"]

    def next(self, key):
        for said in self.events:
            if key in said.get("event", {}):
                return said["event"][key]
        raise AssertionError(f"the stream ended before a {key}")

    def close(self):
        self.stream.close()


STARTER = {"HOME": "/s"}  # a run's starter's environment, as the driver interface hands it over with open_run (ORC-67)


def run_env(**more):
    return {"SANDBOX_GROUP": "work", "SANDBOX_ROLE": "lead", "RUN_ID": "abc123", "HOME": "/h", **more}


def container(connect, *requests):
    """Requests as a run's container sends them, on one connection: their answers."""
    with connect() as w:
        out = []
        for r in requests:
            w.send(json.dumps({"v": 2, **r}).encode() + b"\n")
            out.append(w.recv())
        return out


def asking(connect, op, **args):
    """A request of a run's container's from a thread of its own: its answer, once `.get()` is called."""
    said = []
    thread = threading.Thread(target=lambda: said.extend(container(connect, {"op": op, "args": args})), daemon=True)
    thread.start()

    def get(within=10):
        thread.join(within)
        assert said, f"{op} was never answered"
        return said[0]
    return get


# --- whose requests are taken -------------------------------------------------------------------------------------------

def test_hello_offers_each_op_to_its_callers_alone(daemon):
    """ORC-216, ORC-302, SVC-15, SVC-27."""
    ops = daemon.driver().client.hello()["ops"]
    assert ops["delegation_serve"]["callers"] == ["driver", "plugin"]
    assert ops["open_run"]["callers"] == ["driver"] and "starter" in ops["open_run"]["args"]
    assert ops["requests"]["callers"] == ops["answer"]["callers"] == ["driver"] and ops["requests"]["stream"]
    assert all(ops[tool]["callers"] == ["container"] for tool in contract.TOOLS)
    assert ops["start_session"]["args"]["task"] == {"type": "string", "required": True}


def not_taken(daemon, run="abc123") -> bool:
    """Whether a request of the run's container is refused as one the service does not take."""
    error = container(daemon.container(run), {"op": "group", "args": {}})[0].get("error", {})
    return error.get("kind") == "refused" and "are not taken" in error["message"]


def test_a_runs_requests_are_taken_from_its_serve_on_and_nothing_of_it_is_a_file(daemon, home):
    """ORC-59, ORC-61, SVC-13: open alone, the run's container is refused; asked for again, its new limits hold."""
    daemon.driver().open_run("abc123", run_env(), starter=STARTER)
    assert not_taken(daemon)
    driver = Driver(daemon)
    for most in (3, 5):
        assert daemon.driver().delegation_serve(run="abc123", max_sessions=most) is None
        assert driver.next("open")["max_sessions"] == most
    said = asking(daemon.container(), "group")
    driver.service.answer(driver.next("request")["id"], {"ok": 1})
    assert said() == {"ok": 1}
    folder = home / ".local/state/claude-sandbox/delegation"
    assert not [p for p in folder.rglob("*") if p.is_socket()] and not (folder / "run-abc123").exists()
    driver.close()


@pytest.mark.parametrize("starter", [None, {}])
def test_a_run_opened_without_its_starters_environment_has_no_request_taken(daemon, starter):
    """ORC-67: its sessions would run with the orchestrator run's own environment."""
    driver = daemon.driver()
    driver.open_run("abc123", run_env(), starter=starter)
    with pytest.raises(Error, match="starter's environment") as e:
        driver.delegation_serve(run="abc123")
    assert e.value.kind == "refused" and not_taken(daemon)


def test_a_plugin_of_the_run_serves_its_own_run_alone(daemon):
    """ORC-216, SVC-31: plugin:orchestrator@<run> has its own run's requests taken; another run's is refused,
    as is a run not open."""
    daemon.driver().open_run("abc123", run_env(), starter=STARTER)
    driver = Driver(daemon)
    daemon.plugin().delegation_serve(max_sessions=1)
    assert driver.next("open")["max_sessions"] == 1
    driver.close()
    with pytest.raises(Error) as e:
        daemon.plugin().delegation_serve(run="def456")
    assert e.value.kind == "refused"
    with pytest.raises(Error, match="not open on the delegation service") as e:
        daemon.plugin("def456").delegation_serve()
    with pytest.raises(Error, match="not open") as e:
        daemon.driver().delegation_serve(run="def456")
    assert e.value.kind == "not_found"
    with pytest.raises(Error, match="the driver names the run") as e:
        daemon.driver().delegation_serve()
    assert e.value.kind == "bad_request"


@pytest.mark.parametrize("args, match", [({"max_sessions": 0}, "max_sessions"), ({"roles": ["-x"]}, "roles"),
                                         ({"roles": [1]}, "roles")])
def test_a_serve_with_limits_that_are_none_is_refused(daemon, args, match):
    daemon.driver().open_run("abc123", run_env(), starter=STARTER)
    with pytest.raises(Error, match=match) as e:
        daemon.driver().delegation_serve(run="abc123", **args)
    assert e.value.kind == "bad_request" and not_taken(daemon)


def test_a_run_without_a_group_has_no_request_taken(daemon):
    daemon.driver().open_run("abc123", run_env(SANDBOX_GROUP=""), starter=STARTER)
    with pytest.raises(Error, match="no project group") as e:
        daemon.driver().delegation_serve(run="abc123")
    assert e.value.kind == "bad_request"


def test_close_takes_no_request_any_more_and_close_run_neither(daemon):
    """ORC-62, SVC-35; the driver told, once each."""
    driver = Driver(daemon)
    daemon.open()
    for _ in range(2):  # closed already: nothing to do
        daemon.plugin().delegation_serve(close=True)
        assert not_taken(daemon) and "abc123" in daemon.svc.runs
    assert driver.next("close") == "abc123"
    daemon.driver().delegation_serve(run="abc123")
    assert "open" in next(driver.events)["event"]
    daemon.driver().close_run("abc123")
    assert driver.next("close") == "abc123" and daemon.svc.runs == {}
    assert container(daemon.container(), {"op": "group", "args": {}})[0]["error"]["kind"] == "refused"
    driver.close()


def test_a_request_of_a_runs_container_is_refused_by_its_kind(daemon):
    """ORC-216, ORC-159, SVC-20, SVC-26, with no driver connected: no tool: unknown_op (an old op's name too); another
    shape: bad_request; delegation_serve: refused; a token in a request: bad_request (SVC-19)."""
    driver = daemon.driver()
    driver.open_run("abc123", run_env(SANDBOX_SETTINGS_DIR="/nowhere"), starter=STARTER)
    driver.delegation_serve(run="abc123")
    said = container(daemon.container(), {"op": "start", "args": {}}, {"op": "no_such_tool", "args": {}},
                     {"op": "start_session", "args": {"project": "-app", "role": "coder", "task": "x"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "nope": 1}},
                     {"op": "send_message", "args": {"id": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": ""}},
                     {"op": "wait_sessions", "args": {"ids": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "effort": "huge"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "base": "a..b"}},
                     {"op": "group", "args": {}, "token": daemon.plugin().client.token}, {"op": "delegation_serve", "args": {}})
    kinds = [a.get("error", {}).get("kind") for a in said]
    assert kinds == ["unknown_op", "unknown_op"] + ["bad_request"] * 8 + ["refused"], said


def test_a_restarted_service_takes_again_the_requests_of_the_runs_still_going_and_closes_the_others(home, env, monkeypatch):
    """ORC-64, ORC-77, SVC-37: the service goes, one run's process ends meanwhile; started again, it
    takes the requests of the run still going, whose container has the token it had, and closes the other, which nothing
    holds again."""
    monkeypatch.setattr(server, "RESTARTED", 600.0)
    first = Daemon(home, env)
    kept, _ = first.open("aaa111"), first.open("bbb222")
    first.driver().open_run("ccc333", run_env(), starter=STARTER)  # open, its requests never taken
    first.stop(close=False)
    again = Daemon(home, env)
    try:
        holds = [Hold(home, run, "delegation").ok() for run in ("aaa111", "ccc333")]
        again.svc.runs["bbb222"].lapse = 0  # its time is over
        until(lambda: sorted(again.svc.runs) == ["aaa111", "ccc333"])
        driver = Driver(again)
        assert [r["run"] for r in driver.runs] == ["aaa111"]
        for run in ("bbb222", "ccc333"):
            assert container(again.container(run), {"op": "group", "args": {}})[0]["error"]["kind"] == "refused"
        answer = asking(kept, "group")
        assert driver.next("request")["run"] == "aaa111"
        driver.close()
        assert answer()["error"]["kind"] == "failed"
        for hold in holds:
            hold.let_go()
    finally:
        again.stop()


@pytest.mark.parametrize("shape", ["a link", "not yours"])
def test_a_directory_that_is_a_link_or_not_yours_stops_it_naming_sudo_rm(home, env, monkeypatch, shape):
    """SEC-59."""
    folder = home / ".local/state/claude-sandbox/delegation"
    if shape == "a link":
        (home / "elsewhere").mkdir()
        folder.symlink_to(home / "elsewhere")
    else:
        folder.mkdir()
        real = os.lstat

        def lstat(path, *a, **k):
            st = real(path, *a, **k)
            if str(path) == str(folder):
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, os.getuid() + 1, *st[5:]))
            return st
        monkeypatch.setattr(delegation_daemon.os, "lstat", lstat)
    svc = delegation_daemon.Delegation()
    with pytest.raises(Refused, match=f"sudo rm -r {folder}"):
        svc.start(env)
    assert svc.server is None  # nothing listens


# --- the hand-over ------------------------------------------------------------------------------------------

def test_ORC_295_a_request_goes_to_the_driver_checked_and_comes_back_as_it_answers(daemon):
    """ORC-302: which run it is from by its key alone; what the run was opened with told before."""
    driver = Driver(daemon)
    assert driver.runs == []
    sock = daemon.open()
    run = driver.next("open")
    assert (run["run"], run["env"], run["starter"], run["max_sessions"], run["roles"]) == ("abc123", run_env(), STARTER, 3, [])
    for answer in ({"ok": [1, {"a": "é"}]}, {"ok": None}, {"error": {"kind": "conflict", "message": "no"}}):
        said = asking(sock, "read_session", id="s1")
        request = driver.next("request")
        assert {k: request[k] for k in ("run", "op", "args")} == {"run": "abc123", "op": "read_session", "args": {"id": "s1", "after": None}}
        driver.service.answer(request["id"], answer)
        assert said() == answer
    with pytest.raises(Error) as e:  # answered already
        driver.service.answer(request["id"], {"ok": 1})
    assert e.value.kind == "not_found"
    driver.close()


def test_an_answer_longer_than_a_requests_line_comes_whole(daemon):
    """SVC-22: 1 MiB a line; a session's conversation may be more."""
    driver = Driver(daemon)
    said = asking(daemon.open(), "read_session", id="s1")
    text = '"\n\x01é' * (3 * PART // 4)
    driver.service.answer(driver.next("request")["id"], {"ok": text})
    assert said() == {"ok": text}
    driver.close()


def test_an_answer_that_is_none_fails_the_request(daemon):
    driver = Driver(daemon)
    sock = daemon.open()
    for answer in ([1], {"error": "x"}):
        said = asking(sock, "group")
        driver.service.answer(driver.next("request")["id"], answer)
        assert said()["error"]["kind"] == "failed"
    driver.close()


def test_ORC_297_a_request_waits_for_a_driver_then_fails_naming_what_shows_its_lines(daemon):
    sock = daemon.open()
    said = asking(sock, "group")()
    assert said["error"]["kind"] == "failed" and contract.DRIVERS_LINES in said["error"]["message"]
    late = asking(sock, "group")
    time.sleep(0.3)
    driver = Driver(daemon)
    assert [r["run"] for r in driver.runs] == ["abc123"]
    driver.service.answer(driver.next("request")["id"], {"ok": "late"})
    assert late() == {"ok": "late"}
    driver.close()


def test_ORC_298_a_request_whose_driver_went_fails_and_is_handed_out_never_again(daemon):
    first = Driver(daemon)
    sock = daemon.open()
    said = asking(sock, "group")
    first.next("request")
    first.close()
    answer = said()
    assert answer["error"]["kind"] == "failed" and "may have been carried out" in answer["error"]["message"]
    second = Driver(daemon)
    fresh = asking(sock, "list_sessions")
    assert second.next("request")["op"] == "list_sessions"
    second.close()
    fresh()


def test_ORC_299_one_driver_at_a_time_the_one_before_given_a_moment_to_be_gone(daemon):
    first = Driver(daemon)
    with pytest.raises(Error) as e:
        daemon.driver().requests()
    assert e.value.kind == "conflict"
    first.close()
    Driver(daemon).close()


def test_ORC_296_a_plugins_serve_waits_for_a_driver_then_fails_naming_what_shows_its_lines_and_install_sh(daemon):
    daemon.driver().open_run("abc123", run_env(), starter=STARTER)
    with pytest.raises(Error, match=f"{contract.DRIVERS_LINES}.*./install.sh") as e:
        daemon.plugin().delegation_serve()
    assert e.value.kind == "failed" and not_taken(daemon)
    late = []
    coming = threading.Timer(0.3, lambda: late.append(Driver(daemon)))
    coming.start()
    daemon.plugin().delegation_serve()
    coming.join(10)
    assert late[0].next("open")["run"] == "abc123"
    late[0].close()


def test_ORC_62_a_run_that_closes_while_its_serve_waits_for_a_driver_is_not_taken(daemon, monkeypatch):
    """ORC-77: its start was given up meanwhile; the driver that connects then is told of no such run."""
    monkeypatch.setattr(delegation_daemon, "WAIT", 30.0)
    daemon.driver().open_run("abc123", run_env(), starter=STARTER)
    run, waits, said = daemon.svc.runs["abc123"], threading.Event(), []
    wait_for = daemon.svc.changed.wait_for

    def waiting(test, timeout=None):  # called with `changed` held, which it lets go of as it waits: no driver gets in before
        waits.set()
        return wait_for(test, timeout)
    monkeypatch.setattr(daemon.svc.changed, "wait_for", waiting)
    asking = threading.Thread(target=lambda: said.append(pytest.raises(Error, daemon.plugin().delegation_serve)), daemon=True)
    asking.start()
    assert waits.wait(10)
    daemon.driver().close_run("abc123")
    driver = Driver(daemon)
    asking.join(10)
    assert not asking.is_alive() and said and said[0].value.kind == "conflict" and "abc123 is closed" in said[0].value.message
    assert driver.runs == [] and "serving" not in run.state
    daemon.open("def456")  # the first the driver is told of
    assert next(driver.events)["event"]["open"]["run"] == "def456"
    driver.close()


def test_ORC_108_a_request_whose_asker_hung_up_is_told_the_driver(daemon):
    driver = Driver(daemon)
    with daemon.open()() as gone:
        gone.send(json.dumps({"v": 2, "op": "wait_sessions", "args": {"timeout": 30}}).encode() + b"\n")
        request = driver.next("request")
    assert driver.next("gone") == request["id"]
    driver.close()
