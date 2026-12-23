"""src/services/delegation/host/daemon.py: the delegation service (ORC-58, ORC-216): the orchestrator runs'
sockets, the shape of what comes on them, and the hand-over to the one orchestrator driver connected
(ORC-295..ORC-299, ORC-302), a stand-in here. The service in this process, in a HOME of its own."""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from interfaces.service.host.client import Error, sign
from interfaces.service.host.delegation import PART, Delegation
from services.delegation.host import contract, daemon as delegation_daemon
from services.interface.server import Refused


@pytest.fixture
def home():
    """A HOME with a short path (the run's socket is under it), as install.sh leaves it for the services."""
    import shutil
    import tempfile
    from support.harness import host_environment
    path = Path(tempfile.mkdtemp(prefix="sbu-", dir="/tmp"))
    host_environment(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


class Daemon:
    """The delegation service in this process, in HOME `home`: started, serving in a thread, stopped."""

    def __init__(self, home):
        self.env = {"HOME": str(home), "PATH": os.environ["PATH"]}
        self.svc = delegation_daemon.Delegation()
        self.svc.start(dict(self.env))
        self.thread = threading.Thread(target=self.svc.serve, daemon=True)
        self.thread.start()

    def stop(self, close=True):
        for run in list(self.svc.runs.values()):
            if close:
                self.svc.close(run)
            else:  # as the daemon goes: its runs' sockets with it, what it keeps of them kept
                for path in list(run.sockets):
                    run.sockets.pop(path).close()
        self.svc.stop()
        self.thread.join(5)

    def driver(self):
        return Delegation(None, self.env)

    def plugin(self, run="abc123"):
        return Delegation(sign(f"plugin:orchestrator@{run}", self.env), self.env)

    def open(self, run="abc123", pid=None, **env):
        """The run opened and its socket served, as its driver interface and its plugin have it: the socket."""
        self.driver().open_run(run, pid or os.getpid(), run_env(**env), starter=STARTER)
        return Path(self.driver().delegation_serve(run=run)["dir"]) / contract.SOCKET


@pytest.fixture
def daemon(home, monkeypatch):
    monkeypatch.setattr(delegation_daemon, "WAIT", 1.0)
    monkeypatch.setattr(delegation_daemon, "HANDOVER", 0.3)
    d = Daemon(home)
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


def container(path, *requests):
    """Requests on a run's socket as its container sends them, hello first: their answers."""
    import socket
    with socket.socket(socket.AF_UNIX) as s, s.makefile("rb") as f:
        s.connect(str(path))
        out = []
        for r in ({"op": "hello", "args": {}}, *requests):
            s.sendall(json.dumps({"v": 1, **r}).encode() + b"\n")
            out.append(json.loads(f.readline()))
        return out[1:]


def asking(path, op, **args):
    """A request on a run's socket from a thread of its own: its answer, once `.get()` is called."""
    said = []
    thread = threading.Thread(target=lambda: said.extend(container(path, {"op": op, "args": args})), daemon=True)
    thread.start()

    def get(within=10):
        thread.join(within)
        assert said, f"{op} was never answered"
        return said[0]
    return get


# --- the sockets -------------------------------------------------------------------------------------------

def test_hello_offers_each_op_to_its_callers_alone(daemon):
    """ORC-216, ORC-302, SVC-15, SVC-27."""
    ops = daemon.driver().client.hello()["ops"]
    assert ops["delegation_serve"]["callers"] == ["driver", "plugin"]
    assert ops["open_run"]["callers"] == ["driver"] and "starter" in ops["open_run"]["args"]
    assert ops["requests"]["callers"] == ops["answer"]["callers"] == ["driver"] and ops["requests"]["stream"]
    assert all(ops[tool]["callers"] == ["container"] for tool in contract.OPS)
    assert ops["start_session"]["args"]["task"] == {"type": "string", "required": True}


def test_a_runs_socket_is_in_a_directory_of_its_own_in_homes(daemon, home):
    """ORC-59, ORC-61, SVC-39: the run's socket (0600) alone in run-<run> (0700) in HOME's delegation directory;
    served anew, in the same directory: a container that has it mounted keeps it."""
    sock = daemon.open()
    folder = sock.parent
    assert folder == home / ".local/state/claude-sandbox/delegation/run-abc123" and os.listdir(folder) == [contract.SOCKET]
    assert (folder.stat().st_mode & 0o777) == 0o700 and (sock.stat().st_mode & 0o777) == 0o600
    inode = folder.stat().st_ino
    assert daemon.driver().delegation_serve(run="abc123", max_sessions=5)["dir"] == str(folder) and folder.stat().st_ino == inode


@pytest.mark.parametrize("starter", [None, {}])
def test_a_run_opened_without_its_starters_environment_is_served_no_socket(daemon, starter):
    """ORC-67: its sessions would run with the orchestrator run's own environment."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(), starter=starter)
    with pytest.raises(Error, match="starter's environment") as e:
        driver.delegation_serve(run="abc123")
    assert e.value.kind == "refused" and not (daemon.svc.dir / "run-abc123" / contract.SOCKET).exists()


def test_a_plugin_of_the_run_serves_its_own_run_alone(daemon):
    """ORC-216, SVC-31: plugin:orchestrator@<run> asks for its own run's socket; another run's is refused,
    as is a run not open."""
    daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    driver = Driver(daemon)
    assert daemon.plugin().delegation_serve(max_sessions=1)["dir"].endswith("/run-abc123")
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
    daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    with pytest.raises(Error, match=match) as e:
        daemon.driver().delegation_serve(run="abc123", **args)
    assert e.value.kind == "bad_request" and not (daemon.svc.dir / "run-abc123").exists()


def test_a_run_without_a_group_has_no_socket(daemon):
    daemon.driver().open_run("abc123", os.getpid(), run_env(SANDBOX_GROUP=""), starter=STARTER)
    with pytest.raises(Error, match="no project group") as e:
        daemon.driver().delegation_serve(run="abc123")
    assert e.value.kind == "bad_request"


def test_close_takes_the_socket_and_its_directory_and_close_run_too(daemon):
    """ORC-62, SVC-35; the driver told."""
    driver = Driver(daemon)
    folder = daemon.open().parent
    assert daemon.plugin().delegation_serve(close=True) == {}
    assert not folder.exists() and "abc123" in daemon.svc.runs and driver.next("close") == "abc123"
    assert daemon.plugin().delegation_serve(close=True) == {}  # closed already: nothing to do
    daemon.driver().delegation_serve(run="abc123")
    daemon.driver().close_run("abc123")
    assert not folder.exists() and daemon.svc.runs == {}
    driver.close()


def test_on_the_runs_socket_a_request_is_refused_by_its_kind(daemon):
    """ORC-216, ORC-159, SVC-20, SVC-26, with no driver connected: no tool: unknown_op (an old op's name too); another
    shape: bad_request; delegation_serve (whatever token): refused."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(SANDBOX_SETTINGS_DIR="/nowhere"), starter=STARTER)
    sock = Path(driver.delegation_serve(run="abc123")["dir"]) / contract.SOCKET
    said = container(sock, {"op": "start", "args": {}}, {"op": "no_such_tool", "args": {}},
                     {"op": "start_session", "args": {"project": "-app", "role": "coder", "task": "x"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "nope": 1}},
                     {"op": "send_message", "args": {"id": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": ""}},
                     {"op": "wait_sessions", "args": {"ids": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "effort": "huge"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "base": "a..b"}},
                     {"op": "delegation_serve", "args": {}, "token": daemon.plugin().client.token})
    kinds = [a.get("error", {}).get("kind") for a in said]
    assert kinds == ["unknown_op", "unknown_op"] + ["bad_request"] * 7 + ["refused"], said


def test_a_restarted_service_serves_again_the_sockets_of_the_runs_still_going_and_closes_the_others(home):
    """ORC-64, ORC-77, SVC-37: the service goes, one run's process ends meanwhile; started again, it
    answers on the socket of the run still going, in the same directory, and closes the other's."""
    first = Daemon(home)
    living, dying = subprocess.Popen(["sleep", "300"]), subprocess.Popen(["sleep", "300"])
    try:
        kept, lost = first.open("aaa111", living.pid), first.open("bbb222", dying.pid)
        first.driver().open_run("ccc333", living.pid, run_env(), starter=STARTER)  # open, its socket never served
        first.stop(close=False)
        dying.kill()
        dying.wait()
        again = Daemon(home)
        try:
            driver = Driver(again)
            assert [r["run"] for r in driver.runs] == ["aaa111"] and sorted(again.svc.runs) == ["aaa111", "ccc333"]
            assert not lost.exists()
            answer = asking(kept, "group")
            assert driver.next("request")["run"] == "aaa111"
            driver.close()
            assert answer()["error"]["kind"] == "failed"
        finally:
            again.stop()
    finally:
        living.kill()
        living.wait()


@pytest.mark.parametrize("shape", ["a link", "not yours"])
def test_a_directory_that_is_a_link_or_not_yours_stops_it_naming_sudo_rm(home, monkeypatch, shape):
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
        svc.start({"HOME": str(home), "PATH": os.environ["PATH"]})
    assert not [p for p in home.rglob("*") if p.is_socket()]


# --- the hand-over ------------------------------------------------------------------------------------------

def test_ORC_295_a_request_goes_to_the_driver_checked_and_comes_back_as_it_answers(daemon):
    """ORC-302: which run it is from by its socket alone; what the run was opened with told before."""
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


def test_ORC_297_a_request_waits_for_a_driver_then_fails_naming_its_unit(daemon):
    sock = daemon.open()
    said = asking(sock, "group")()
    assert said["error"]["kind"] == "failed" and contract.DRIVER_UNIT in said["error"]["message"]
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


def test_ORC_296_a_plugins_serve_waits_for_a_driver_then_fails_naming_its_unit_and_install_sh(daemon):
    daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    with pytest.raises(Error, match=f"{contract.DRIVER_UNIT}.*./install.sh") as e:
        daemon.plugin().delegation_serve()
    assert e.value.kind == "failed" and not (daemon.svc.dir / "run-abc123").exists()
    late = []
    threading.Timer(0.3, lambda: late.append(Driver(daemon))).start()
    assert daemon.plugin().delegation_serve()["dir"]
    late[0].close()


def test_ORC_108_a_request_whose_asker_hung_up_is_told_the_driver(daemon):
    import socket
    driver = Driver(daemon)
    sock = daemon.open()
    with socket.socket(socket.AF_UNIX) as gone:
        gone.connect(str(sock))
        for op, args in (("hello", {}), ("wait_sessions", {"timeout": 30})):
            gone.sendall(json.dumps({"v": 1, "op": op, "args": args}).encode() + b"\n")
        request = driver.next("request")
    assert driver.next("gone") == request["id"]
    driver.close()
