"""The service interface (src/services/interface): its wire (tokens), its server half (the checks
before it listens, a request's answer, callers, runs), its client half (SVC-08, SVC-48, SVC-49) and
its job runner (SVC-41..SVC-46), over a service of the test's own, served in this process."""
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from services.interface import wire
from interfaces.service.host.client import Client, unit, unreachable
from orchestration.host.storage import Storage
from services.interface.server import (RUNS, Ending, Error, Op, Refused, Service, caller_of, check_args, hung_up, prepare_directories,
                                       read_environment, read_key, started)
from services.interface.server import jobs

KEY = b"k" * 32


@pytest.fixture
def home():
    path = Path(tempfile.mkdtemp(prefix="si-", dir="/tmp"))
    (path / ".config/claude-sandbox").mkdir(parents=True)
    (path / ".config/claude-sandbox/environment").write_text(f"PATH={os.environ['PATH']}\n")
    (path / ".config/claude-sandbox/environment").chmod(0o600)
    state = path / wire.STATE
    state.mkdir(parents=True, mode=0o700)
    (state / wire.KEY).write_bytes(KEY)
    (state / wire.KEY).chmod(0o600)
    yield path
    shutil.rmtree(path, ignore_errors=True)


class Probe(Service):
    """A service of the test's own: `echo` for a run's plugin or agent, `poll_only` for a polling job."""

    def __init__(self):
        super().__init__("probe", run_args={"extra": ("string", False)})
        self.closed_runs, self.forgotten = [], []
        self.op("echo", args={"text": "string", "n": ("integer", False)}, callers=("plugin", "agent"))(
            lambda call, text, n=1: {"text": text * n, "caller": call.caller.identity, "run": call.run.id})
        self.op("poll_only", callers=("poll",))(lambda call: call.caller.identity)
        self.op("count", args={"to": "integer"}, callers=("driver",), stream=True)(self.count)
        self.op("hand", callers=("driver",))(self.hand)
        self.op("take", args={"text": "string"}, callers=("driver",))(self.take)
        self.op("echoes", callers=("driver",), stream=True)(self.echoes)
        self.op("mine", callers=("container",))(lambda call: {"caller": call.caller.identity, "run": call.run.id})
        self.ended_connections = []
        self.op("watch", callers=("driver",))(self.watch_end)
        self.op("refuse_and_end", callers=("driver",))(self.refuse_and_end)

    def namespace(self, env):
        return Storage("poll", RUNS, env)  # of a service there is

    def watch_end(self, call):
        """Its connection's end, told once it has ended (Call.closing)."""
        call.closing.append(lambda: self.ended_connections.append(call.op))
        return "watching"

    def refuse_and_end(self, call):
        raise Ending("refused", "not you")

    def count(self, call, to):
        yield 0
        for i in range(1, to + 1):
            yield i

    def hand(self, call):
        """A pipe's read end handed, "handed" in it."""
        r, w = os.pipe()
        os.write(w, b"handed")
        os.close(w)
        return wire.Handed("here", [r])

    def take(self, call, text):
        """`text` written to the descriptor that came with the request, which it keeps (and closes)."""
        fd = call.fds.pop(0)
        os.write(fd, text.encode())
        os.close(fd)
        return len(call.fds)

    def echoes(self, call):
        """What its client sends after the request, each line an event, until it says "stop"."""
        import queue
        q = queue.Queue()
        call.said = q.put
        yield "ready"
        while True:
            said = q.get(timeout=10)
            if said == "stop":
                return
            yield said

    def closing(self, run):
        self.closed_runs.append(run.id)

    def forgetting(self, run_id):
        self.forgotten.append(run_id)


@pytest.fixture
def served(home):
    service = Probe()
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    service.start(env)
    threading.Thread(target=service.serve, daemon=True).start()
    service.env = env
    yield service
    service.stop()


def connect(service) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX)
    fd = os.open(service.dir, os.O_PATH)
    sock.connect(f"/proc/self/fd/{fd}/{wire.SOCKET}")
    os.close(fd)
    return sock


def lines(service, *requests):
    """The answers to `requests` on one connection (each a dict, or bytes as they are)."""
    sock = connect(service)
    with sock, sock.makefile("rb") as f:
        out = []
        for r in requests:
            sock.sendall(r if isinstance(r, bytes) else wire.encode(r))
            out.append(json.loads(f.readline()))
        return out


def req(op, args=None, token=None):
    r = {"v": 1, "op": op, "args": args or {}}
    if token is not None:
        r["token"] = token
    return r


HELLO = req("hello")


# --- the wire ----------------------------------------------------------------------------------------

def test_a_token_is_its_identity_and_its_hmac_and_only_that_verifies():
    good = wire.sign("plugin:p@0a1b2c", KEY)
    assert good.startswith("plugin:p@0a1b2c.") and len(good.rsplit(".", 1)[1]) == 64
    assert wire.verify(good, KEY) == "plugin:p@0a1b2c"
    for bad in (good.upper(), "plugin:q@0a1b2c." + good.rsplit(".", 1)[1], wire.sign("plugin:p@0a1b2c", b"x" * 32),
                "plugin:p@0a1b2c", "x", "nobody:p." + "0" * 64, None):
        assert wire.verify(bad, KEY) is None


@pytest.mark.parametrize("identity, kind, run", [
    ("plugin:p@0a1b2c", "plugin", "0a1b2c"), ("agent:claude@0a1b2c", "agent", "0a1b2c"), ("plugin:p", "poll", None)])
def test_a_tokens_identity_is_its_caller(identity, kind, run):
    c = caller_of(identity)
    assert (c.kind, c.run, c.identity) == (kind, run, identity)


def test_args_are_checked_against_the_ops_declaration():
    op = Op("o", None, {"a": ("string", True), "n": ("integer", False), "x": ("number", False)}, ("driver",))
    check_args(op, {"a": "s", "n": 1, "x": 1.5})
    for args, named in (({}, "'a'"), ({"a": 1}, "'a'"), ({"a": "s", "n": True}, "'n'"), ({"a": "s", "n": 1.5}, "'n'"),
                        ({"a": "s", "zz": 1}, "'zz'")):
        with pytest.raises(Error, match=named) as e:
            check_args(op, args)
        assert e.value.kind == "bad_request"


# --- the checks before it listens (SVC-07, SVC-11, SVC-30) --------------------------------------------

def test_the_environment_file_is_read_and_refused_where_unsafe(home):
    file = home / ".config/claude-sandbox/environment"
    file.write_text("PATH=/a:/b\nSANDBOX_SETTINGS_DIR=/s\nOTHER=x\n")
    assert read_environment(home) == {"PATH": "/a:/b", "SANDBOX_SETTINGS_DIR": "/s"}
    file.chmod(0o620)
    with pytest.raises(Refused, match="writable"):
        read_environment(home)
    file.unlink()
    with pytest.raises(Refused, match=r"missing.*\./install\.sh"):
        read_environment(home)


def test_the_directories_are_made_0700_and_an_unsafe_one_refused(home):
    own = prepare_directories(home, "credentials")
    assert own == home / wire.STATE / "credentials" and stat.S_IMODE(own.stat().st_mode) == 0o700
    own.chmod(0o750)
    with pytest.raises(Refused, match=str(own)):
        prepare_directories(home, "credentials")


def test_the_key_is_read_and_refused_where_unsafe(home):
    assert read_key(home) == KEY
    (home / wire.STATE / wire.KEY).chmod(0o640)
    with pytest.raises(Refused, match=r"service\.key.*\./install\.sh"):
        read_key(home)


# --- a request's answer --------------------------------------------------------------------------------

def test_hello_lists_each_op_with_its_args_stream_and_callers(served):
    [said] = lines(served, HELLO)
    ops = said["ok"]["ops"]
    assert said["ok"]["service"] == "probe" and said["ok"]["v"] == 1
    assert ops["echo"] == {"args": {"text": {"type": "string", "required": True}, "n": {"type": "integer", "required": False}},
                           "stream": False, "callers": ["plugin", "agent"]}
    assert ops["open_run"]["callers"] == ["driver"] and ops["open_run"]["args"]["extra"]["required"] is False
    assert ops["count"]["stream"] is True


def test_requests_before_hello_and_malformed_ones_are_bad_requests_and_the_connection_goes_on(served):
    said = lines(served, req("ping"), HELLO, b"nope\n", b'{"v":2,"op":"ping","args":{}}\n', req("nope"), req("ping"))
    assert [s.get("error", {}).get("kind") for s in said] == ["bad_request", None, "bad_request", "bad_request", "unknown_op", None]
    assert said[-1] == {"ok": "pong"}


def test_callers_by_token_and_what_their_ops_allow(served):
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {}}))
    plugin = wire.sign("plugin:p@0a1b2c", KEY)
    other = wire.sign("plugin:p@ffffff", KEY)
    said = lines(served, HELLO, req("echo", {"text": "ab", "n": 2}, plugin), req("echo", {"text": "a"}, other),
                 req("forget_run", {"run": "0a1b2c"}, plugin), req("poll_only", {}, wire.sign("plugin:p", KEY)),
                 req("echo", {"text": "a"}, "plugin:p@0a1b2c.bad"), req("echo", {"text": "a"}))
    assert said[1] == {"ok": {"text": "abab", "caller": "plugin:p@0a1b2c", "run": "0a1b2c"}}
    assert said[2]["error"]["kind"] == "refused" and "not open" in said[2]["error"]["message"]  # SVC-31
    assert said[3]["error"] == {"kind": "refused", "message": "plugin:p@0a1b2c may not call forget_run"}  # SVC-27
    assert said[4] == {"ok": "plugin:p"}
    assert said[5]["error"]["kind"] == "refused" and "not valid" in said[5]["error"]["message"]  # SVC-28
    assert said[6]["error"] == {"kind": "refused", "message": "the driver may not call echo"}


def test_a_line_longer_than_1_MiB_is_too_large_and_ends_the_connection(served):
    sock = connect(served)
    with sock, sock.makefile("rb") as f:
        sock.sendall(wire.encode(HELLO))
        f.readline()
        sock.sendall(b"x" * (wire.MAX_LINE + 10) + b"\n")
        assert json.loads(f.readline())["error"]["kind"] == "too_large"
        assert f.readline() == b""


def test_a_stream_answers_its_snapshot_then_each_event_then_its_end(served):
    sock = connect(served)
    with sock, sock.makefile("rb") as f:
        sock.sendall(wire.encode(HELLO) + wire.encode(req("count", {"to": 2})))
        f.readline()
        assert [json.loads(f.readline()) for _ in range(4)] == [{"ok": 0}, {"event": 1}, {"event": 2}, {"end": True}]


# --- runs (SVC-34..SVC-37) ---------------------------------------------------------------------------

def test_a_run_is_opened_kept_on_disk_closed_and_forgotten(served):
    [_, opened] = lines(served, HELLO, req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {"A": "1"}, "extra": "e"}))
    directory = Path(opened["ok"]["dir"])
    assert directory == served.dir / "runs/0a1b2c" and stat.S_IMODE(directory.stat().st_mode) == 0o700
    saved = served.store.ask("record.get", {"collection": "runs", "key": ["0a1b2c"]})["value"]
    assert saved["args"] == {"env": {"A": "1"}, "job": None, "extra": "e"} and saved["pid"] == os.getpid()
    lines(served, HELLO, req("close_run", {"run": "0a1b2c"}))
    assert served.closed_runs == ["0a1b2c"] and not directory.exists() and "0a1b2c" not in served.runs
    assert served.store.ask("record.list", {"collection": "runs"}) == []
    lines(served, HELLO, req("forget_run", {"run": "0a1b2c"}))
    assert served.forgotten == ["0a1b2c"]


def test_a_run_opened_and_closed_is_one_info_line_each_and_an_abandoned_start_one_error_line(served, capsys):
    """LOG-21: one info line each naming the run and what was done; LOG-18: a close that says why
    the run's start was abandoned, one error line naming the run and why."""
    capsys.readouterr()
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {}}))
    lines(served, HELLO, req("close_run", {"run": "0a1b2c", "why": "its first mint failed: 502"}))
    said = [line.split(" ", 1)[1] for line in capsys.readouterr().err.splitlines()]
    assert [s for s in said if s.startswith("INFO ") and "0a1b2c" in s] == [
        "INFO service: run 0a1b2c: opened (process %d)" % os.getpid(), "INFO service: run 0a1b2c: closed"], said
    assert [s for s in said if s.startswith("ERROR ")] == [
        "ERROR service: run 0a1b2c: its start is abandoned: its first mint failed: 502"], said

def test_a_run_socket_takes_each_request_as_the_runs_container_and_goes_with_the_run(served):
    """SVC-26, SVC-39, SVC-35: a run socket (0600) in a directory of the run's own (0700): every request on
    it is container@<run>'s whatever token it carries; the driver's socket is no container's; the run's
    close closes it and takes its file."""
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {}}))
    run = served.runs["0a1b2c"]
    path = served.listen(run, served.dir / "run-0a1b2c", "s.sock")
    assert path == served.dir / "run-0a1b2c/s.sock" and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    sock = socket.socket(socket.AF_UNIX)
    sock.connect(str(path))
    token = wire.sign("plugin:p@0a1b2c", KEY)
    with sock, sock.makefile("rb") as f:
        said = []
        for r in (HELLO, req("mine", token=token), req("echo", {"text": "x"}, token=token), req("open_run", {"run": "x", "pid": 1, "env": {}})):
            sock.sendall(wire.encode(r))
            said.append(json.loads(f.readline()))
    assert said[1] == {"ok": {"caller": "container@0a1b2c", "run": "0a1b2c"}}
    assert [s["error"]["kind"] for s in said[2:]] == ["refused", "refused"] and "container@0a1b2c" in said[2]["error"]["message"]
    assert lines(served, HELLO, req("mine"))[1]["error"]["kind"] == "refused"  # the driver's socket: no container's
    assert served.listen(run, served.dir / "run-0a1b2c", "s.sock") == path  # made anew where it was
    lines(served, HELLO, req("close_run", {"run": "0a1b2c"}))
    assert not path.exists() and run.sockets == {}
    with pytest.raises(Error, match="closed"):
        served.listen(run, served.dir / "run-0a1b2c", "s.sock")
    assert not path.exists()


def test_unlisten_closes_a_run_socket_and_takes_its_file(served):
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {}}))
    run = served.runs["0a1b2c"]
    path = served.listen(run, served.dir / "run-0a1b2c", "s.sock")
    served.unlisten(run, path)
    served.unlisten(run, path)  # gone already: nothing to do
    assert not path.exists() and run.sockets == {}
    with socket.socket(socket.AF_UNIX) as probe, pytest.raises(OSError):
        probe.connect(str(path))


def test_open_run_refuses_what_is_no_run(served):
    said = lines(served, HELLO, req("open_run", {"run": "../x", "pid": os.getpid(), "env": {}}),
                 req("open_run", {"run": "0a1b2c", "pid": 999999999, "env": {}}),
                 req("open_run", {"run": "0a1b2c", "pid": os.getpid(), "env": {"A": 1}}))
    assert [s["error"]["kind"] for s in said[1:]] == ["bad_request"] * 3


def test_a_run_whose_process_ended_is_closed_and_one_taken_back_on_a_restart(home, monkeypatch):
    proc = subprocess.Popen(["sleep", "30"])
    service = Probe()
    service.start({"HOME": str(home), "PATH": os.environ["PATH"]})
    service._open_run(None, "0a1b2c", proc.pid, {})
    service._open_run(None, "0b1b2c", os.getpid(), {})
    service.stop()
    proc.kill()
    proc.wait()
    again = Probe()
    again.start({"HOME": str(home), "PATH": os.environ["PATH"]})  # SVC-37
    try:
        assert sorted(again.runs) == ["0b1b2c"] and again.closed_runs == ["0a1b2c"]
        assert not (again.dir / "runs/0a1b2c").exists()
        monkeypatch.setattr("services.interface.server.WATCH", 0.05)
        again.runs["0b1b2c"].start = "0"  # its process is another one now: as one that ended
        threading.Thread(target=again.watch, daemon=True).start()
        deadline = time.monotonic() + 5
        while again.runs and time.monotonic() < deadline:
            time.sleep(0.05)
        assert again.runs == {}  # SVC-34
    finally:
        again.stop()


def test_started_is_none_for_a_process_that_does_not_run():
    assert started(os.getpid()) and started(999999999) is None


# --- the client half ---------------------------------------------------------------------------------

def test_the_client_calls_an_op_and_raises_the_services_error(served):
    client = Client("probe", wire.sign("plugin:p", KEY), served.env)
    assert client.call("poll_only") == "plugin:p"
    with pytest.raises(Error) as e:
        client.call("echo", text="x")
    assert (e.value.kind, e.value.message) == ("refused", "plugin:p may not call echo")


def test_the_client_sends_nothing_for_an_op_hello_does_not_list_with_those_args(served):
    """SVC-49."""
    client = Client("probe", None, served.env)
    for op, args in (("nope", {}), ("count", {"to": "x"}), ("count", {}), ("count", {"to": 1, "more": 2})):
        with pytest.raises(Error, match=rf"probe service.*{op}"):
            client.call(op, **args)


def test_descriptors_go_with_a_request_and_with_an_answer(served):
    """A request's descriptors reach its op (those it does not take closed), and an answer's the
    client (SCM_RIGHTS beside the line)."""
    client = Client("probe", None, served.env)
    value, fds = client.exchange("hand", {})
    assert value == "here" and len(fds) == 1
    with os.fdopen(fds[0], "rb") as f:
        assert f.read() == b"handed"
    r, w = os.pipe()
    try:
        assert client.exchange("take", {"text": "taken"}, [w])[0] == 0
    finally:
        os.close(w)
    assert os.read(r, 100) == b"taken"
    os.close(r)


def fds_open() -> int:
    return len(os.listdir("/proc/self/fd"))


def test_no_call_or_stream_leaves_a_descriptor_open_in_the_client(served):
    """Calls whose answers hand descriptors (the caller's to close), streams read to their end, dropped
    half-read or never read, and refused calls: the client holds no descriptor of theirs after."""
    import gc
    client = Client("probe", None, served.env)
    client.call("ping")
    gc.collect()
    before = fds_open()
    for _ in range(20):
        _, fds = client.exchange("hand", {})
        for fd in fds:
            os.close(fd)
        list(client.stream("count", to=2))  # to its end
        half = iter(client.stream("count", to=5))
        next(half), next(half)  # dropped half-read
        del half
        client.stream("count", to=1)  # never read
        with client.stream("count", to=3):
            pass
        with pytest.raises(Error):
            client.call("echo", text="x")  # refused: the driver may not call it
    gc.collect()
    time.sleep(0.2)
    assert fds_open() <= before


def test_descriptors_no_op_takes_are_closed_by_the_server(served):
    """Descriptors sent with a request whose op takes none (or with one it refuses) are closed by the
    service once it has answered, none kept per call."""
    client = Client("probe", None, served.env)
    client.call("ping")
    before = fds_open()
    for _ in range(20):
        r, w = os.pipe()
        client.exchange("ping", {}, [w])
        with pytest.raises(Error):
            client.exchange("nope", {}, [r])  # not listed by its hello: nothing sent, the caller's still
        os.close(r)
        os.close(w)
    time.sleep(0.2)
    assert fds_open() <= before


def test_a_stream_takes_what_its_client_sends_after_its_request(served):
    """A stream op that sets `said` is handed each line its client sends (SVC-17's events after it)."""
    stream = Client("probe", None, served.env).stream("echoes")
    messages = iter(stream)
    assert next(messages) == {"ok": "ready"}
    assert stream.send({"in": "a"}) and stream.send("b")
    assert next(messages) == {"event": {"in": "a"}} and next(messages) == {"event": "b"}
    stream.send("stop")
    assert next(messages) == {"end": True}


def test_a_detached_job_runs_on_with_the_descriptors_it_was_given(monkeypatch, tmp_path):
    """A run's job (start): its own session, the given standard output, left to run."""
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    out = tmp_path / "out"
    with open(out, "wb") as f:
        pid, unit = jobs.start(job("import os; print(os.getsid(0) == os.getpid(), os.environ['SANDBOX_SERVICE_TOKEN'])"),
                               {"PATH": os.environ["PATH"]}, "agent:a@r.mac", f.fileno(), f.fileno())
    assert unit is None
    for _ in range(100):
        if started(pid) is None and out.read_text():
            break
        time.sleep(0.05)
    assert out.read_text() == "True agent:a@r.mac\n"


def test_a_service_that_does_not_answer_fails_naming_it_and_its_unit(home):
    """SVC-08: within its wait, and no daemon started."""
    began = time.monotonic()
    with pytest.raises(Error, match=r"systemctl --user status claude-sandbox-credentials\.service"):
        Client("credentials", None, {"HOME": str(home)}, wait=0.5).call("ping")
    assert time.monotonic() - began < 5
    assert not (home / wire.STATE / "credentials" / wire.SOCKET).exists()
    assert unit("credentials") == "claude-sandbox-credentials.service" and unit("nothing") == "claude-sandbox-nothing.service"
    assert "nothing" in unreachable("nothing").message


def test_an_op_is_told_once_its_connection_has_ended(served):
    """Call.closing: what an op leaves to be done once its client's connection is gone (a want's
    end, POLL-07), done then and not before."""
    sock = connect(served)
    with sock, sock.makefile("rb") as f:
        for r in (HELLO, req("watch")):
            sock.sendall(wire.encode(r))
            assert "ok" in json.loads(f.readline())
        time.sleep(0.2)
        assert served.ended_connections == []
    for _ in range(50):
        if served.ended_connections:
            break
        time.sleep(0.05)
    assert served.ended_connections == ["watch"]


def test_a_runs_record_that_cannot_be_read_is_left_as_it_is_and_the_others_taken_back(home, capsys):
    service = Probe()
    service.start({"HOME": str(home), "PATH": os.environ["PATH"]})
    service._open_run(None, "0b1b2c", os.getpid(), {})
    service.stop()
    ask = service.store.ask
    ask("record.put", {"collection": "runs", "key": ["junk"], "value": ["no run"]})
    again = Probe()
    again.start({"HOME": str(home), "PATH": os.environ["PATH"]})
    again.stop()
    assert sorted(again.runs) == ["0b1b2c"] and ask("record.get", {"collection": "runs", "key": ["junk"]})["value"] == ["no run"]
    assert "run junk: it cannot be taken back: its record is not one of an open run" in capsys.readouterr().err


def test_what_the_storage_port_refuses_is_the_wires_error_and_a_runs_working_files_go_with_it(served, monkeypatch):
    with pytest.raises(Error) as e:
        served.kept("record.get", collection="nothing", key=["x"])
    assert e.value.kind == "refused" and "nothing" in e.value.message
    served._open_run(None, "0a1b2c", os.getpid(), {})
    run = served.runs["0a1b2c"]
    (run.dir / "sockets").mkdir()
    (run.dir / "else").mkdir()
    monkeypatch.setattr(served, "working", lambda run_id: ["sockets"])
    served.close(run)
    assert [p.name for p in run.dir.iterdir()] == ["else"]
    (run.dir / "else").rmdir()
    served._forget_run(None, "0a1b2c")
    assert not run.dir.exists()


def test_an_ending_error_is_answered_then_the_connection_ends(served):
    """Ending (POLL-22's refusal): its answer, then nothing more on that connection."""
    sock = connect(served)
    with sock, sock.makefile("rb") as f:
        sock.sendall(wire.encode(HELLO) + wire.encode(req("refuse_and_end")))
        assert "ok" in json.loads(f.readline())
        assert json.loads(f.readline()) == {"error": {"kind": "refused", "message": "not you"}}
        try:
            sock.sendall(wire.encode(req("ping")))
        except OSError:
            pass
        assert f.readline() == b""


# --- the job runner -----------------------------------------------------------------------------------

def job(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_a_job_answers_with_the_json_value_it_prints_and_has_its_token_in_its_environment(monkeypatch):
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    said = []
    value = jobs.run(job("import json, os, sys; sys.stderr.write('a warning\\n'); "
                         "print(json.dumps([os.environ.get('SANDBOX_SERVICE_TOKEN'), os.environ.get('X'), os.getsid(0) == os.getpid()]))"),
                     {"X": "1", "PATH": os.environ["PATH"]}, "plugin:p.mac", 30, said=said)
    assert value == ["plugin:p.mac", "1", True] and said == ["a warning\n"]



@pytest.mark.parametrize("daemons, runs, handed", [("debug", "info", "debug"), (None, "debug", "debug"), (None, None, None)],
                         ids=["the daemon's over the run's", "the run's where the daemon has none", "none"])
def test_a_job_is_handed_the_daemons_CLAUDE_SANDBOX_LOG_where_it_has_one(monkeypatch, daemons, runs, handed):
    """LOG-13: debug on in a service is debug on in its jobs."""
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    environ = {"PATH": os.environ["PATH"], **({"CLAUDE_SANDBOX_LOG": daemons} if daemons else {})}
    env = {"PATH": os.environ["PATH"], **({"CLAUDE_SANDBOX_LOG": runs} if runs else {})}
    value = jobs.run(job("import json, os; print(json.dumps(os.environ.get('CLAUDE_SANDBOX_LOG')))"), env, None, 30, environ=environ)
    assert value == handed

@pytest.mark.parametrize("code, kind, message", [
    ("import sys; sys.stderr.write('\\nthe vault is sealed\\nmore\\n'); sys.exit(3)", "failed", "the vault is sealed"),
    ("print('not json')", "failed", "printed no answer"),
    ("import sys; sys.exit(4)", "failed", "status 4"),
    ("import sys; [sys.stderr.write('x' * 1048576) for _ in range(70)]", "too_large", "64 MiB"),
])
def test_a_job_that_fails_is_answered_with_its_kind_and_first_line(monkeypatch, code, kind, message):
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    with pytest.raises(Error, match=message) as e:
        jobs.run(job(code), {"PATH": os.environ["PATH"]}, None, 30)
    assert e.value.kind == kind
    assert isinstance(e.value, jobs.Failed) == ("vault" in message)  # said by the job itself (CPX-06)


def test_a_job_past_its_timeout_is_killed_with_what_it_started(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    pids = tmp_path / "pids"
    code = (f"import subprocess, os, time; c = subprocess.Popen(['sleep', '60']); "
            f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}'); time.sleep(60)")
    began = time.monotonic()
    with pytest.raises(Error) as e:
        jobs.run(job(code), {"PATH": os.environ["PATH"]}, None, 1.5)
    assert e.value.kind == "timeout" and time.monotonic() - began < 15
    for pid in map(int, pids.read_text().split()):
        assert started(pid) is None


def test_the_user_systemd_is_reached_at_the_runtime_directory_where_the_environment_names_none(monkeypatch):
    """SVC-38: a daemon started without a login's variables still reaches the user's systemd, at
    /run/user/<uid> where that is there; the environment's own wins."""
    monkeypatch.setattr(jobs.os.path, "isdir", lambda path: path == f"/run/user/{os.getuid()}")
    assert jobs.bus({}) == {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    assert jobs.bus({"XDG_RUNTIME_DIR": "/r", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/r/bus"}) == \
        {"XDG_RUNTIME_DIR": "/r", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/r/bus"}
    monkeypatch.setattr(jobs.os.path, "isdir", lambda path: False)
    assert jobs.bus({}) == {}


def test_a_job_in_a_scope_is_handed_the_runtime_directory_to_reach_the_user_systemd(monkeypatch):
    """SVC-38: systemd-run, which starts the job in its scope, gets the runtime directory: the job's
    command is systemd-run's words, its unit and the job's argv."""
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: [sys.executable, "-c", "import json, os, sys; "
                        "print(json.dumps([os.environ.get('XDG_RUNTIME_DIR'), sys.argv[1:3]]))"])
    monkeypatch.setattr(jobs, "bus", lambda environ=None: {"XDG_RUNTIME_DIR": "/run/user/7"})
    runtime, words = jobs.run(["the-job", "arg"], {"PATH": os.environ["PATH"]}, None, 30)
    assert runtime == "/run/user/7" and words[0].startswith("--unit=claude-sandbox-job-") and words[1] == "--"


# --- a long-lived job: a source's job worker (POLL-10) -------------------------------------------------

WORKER = r"""
import json, os, subprocess, sys, time
out = os.fdopen(os.dup(1), "w")
out.write(json.dumps({"ready": True}) + "\n"); out.flush()
for line in sys.stdin:
    what = json.loads(line).get("do")
    if what == "hang":
        child = subprocess.Popen(["sleep", "60"])
        open(os.environ["PIDS"], "w").write(f"{os.getpid()} {child.pid}")
        time.sleep(60)
    if what == "err":
        for _ in range(int(os.environ.get("MIB", "40"))):
            sys.stderr.write("x" * 1048576)
        sys.stderr.flush()
    if what == "exit":
        sys.exit(3)
    if what == "big":
        out.write("x" * (70 << 20)); out.flush(); time.sleep(60)
    answer = {"error": "it raised"} if what == "raise" else {"ok": [what, os.getpid(), os.environ.get("SANDBOX_SERVICE_TOKEN")]}
    out.write(json.dumps(answer) + "\n"); out.flush()
"""


@pytest.fixture
def worker(monkeypatch, tmp_path):
    """`worker(**env)`: a jobs.Worker of WORKER, ready; stopped at the test's end."""
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    made = []

    def make(**env):
        w = jobs.Worker(job(WORKER), {"PATH": os.environ["PATH"], "PIDS": str(tmp_path / "pids"), **env}, "plugin:p.mac", 30)
        made.append(w)
        return w
    yield make
    for w in made:
        w.stop()


def test_a_worker_answers_each_call_in_its_one_process_with_its_token(worker):
    """POLL-10, SVC-45: many calls, one process, one at a time; a call's own error is that call's."""
    w = worker()
    first, second = w.call({"do": "a"}, 10), w.call({"do": "b"}, 10)
    assert first == ["a", w.pid, "plugin:p.mac"] and second == ["b", w.pid, "plugin:p.mac"]
    with pytest.raises(Error, match="it raised") as e:
        w.call({"do": "raise"}, 10)
    assert e.value.kind == "failed" and w.alive and w.call({"do": "c"}, 10)[0] == "c"


def test_a_worker_past_a_calls_timeout_is_killed_with_what_it_started(worker, tmp_path):
    """POLL-11, SVC-42."""
    w = worker()
    began = time.monotonic()
    with pytest.raises(Error) as e:
        w.call({"do": "hang"}, 1.5)
    assert e.value.kind == "timeout" and time.monotonic() - began < 10 and not w.alive
    for pid in map(int, (tmp_path / "pids").read_text().split()):
        for _ in range(50):
            if started(pid) is None:
                break
            time.sleep(0.1)
        assert started(pid) is None


def test_a_workers_64_MiB_are_counted_anew_from_each_call(worker):
    """SVC-43: 40 MiB to its standard error in each of two calls is under the cap; 70 in one is not."""
    w = worker()
    assert w.call({"do": "err"}, 30)[0] == "err" and w.call({"do": "err"}, 30)[0] == "err"
    w = worker(MIB="70")
    with pytest.raises(Error, match="64 MiB") as e:
        w.call({"do": "err"}, 30)
    assert e.value.kind == "too_large" and not w.alive and w.exited is None  # killed, not ended on its own


def test_a_worker_answering_past_64_MiB_is_killed(worker):
    """SVC-43, SEC-46."""
    w = worker()
    with pytest.raises(Error, match="answered more than 64 MiB") as e:
        w.call({"do": "big"}, 30)
    assert e.value.kind == "too_large" and not w.alive


def test_a_worker_that_ends_mid_call_fails_the_call_and_takes_no_more(worker):
    """POLL-35."""
    w = worker()
    with pytest.raises(Error) as e:
        w.call({"do": "exit"}, 10)
    assert e.value.kind == "failed" and not w.alive
    assert w.exited == 3  # LOG-25: its status, for whoever logs it
    with pytest.raises(Error, match="has ended"):
        w.call({"do": "a"}, 10)


def test_a_worker_that_cannot_get_ready_says_why(monkeypatch):
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: None)
    with pytest.raises(Error, match="no plugin here"):
        jobs.Worker(job("import json; print(json.dumps({'error': 'no plugin here'}))"), {"PATH": os.environ["PATH"]}, None, 10)
    with pytest.raises(Error, match="the job worker ended before it could get ready"):
        jobs.Worker(job("pass"), {"PATH": os.environ["PATH"]}, None, 10)


def test_no_worker_leaves_a_descriptor_open(worker):
    """Its three pipes, closed once it is stopped."""
    before = fds_open()
    for _ in range(5):
        w = worker()
        w.call({"do": "a"}, 10)
        w.stop()
    for _ in range(50):
        if fds_open() <= before:
            break
        time.sleep(0.1)
    assert fds_open() <= before


# A daemon of a service of its own (Service.main(), as a unit starts one) in HOME argv[2], whose thread
# other than its main one is sent the SIGTERM: the kernel hands a process's signal to any of its threads.
SIGNALLED = """
import signal, socket, sys, threading, time
sys.path.insert(0, sys.argv[1])
from services.interface.server import Service

class Signalled(Service):
    def serve(self):
        def term():
            self.listening_now.wait()
            time.sleep(0.3)  # the main thread in accept() by then
            signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
        threading.Thread(target=term, daemon=True).start()
        super().serve()

s = Signalled("probe")
s.listening_now = threading.Event()
accept = socket.socket.accept
def accepting(sock):
    s.listening_now.set()
    return accept(sock)
socket.socket.accept = accepting
sys.exit(s.main())
"""


def test_a_daemon_ends_on_a_sigterm_its_main_thread_is_not_the_one_given(home):
    """systemd stops a unit with SIGTERM: the daemon ends, whichever of its threads the kernel hands
    it to (the main one blocked in accept() is never interrupted by one another thread takes)."""
    proc = subprocess.Popen([sys.executable, "-c", SIGNALLED, str(Path(__file__).parents[3])],
                            env={**os.environ, "HOME": str(home)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        assert proc.wait(5) == 0
    finally:
        proc.kill()
        said = proc.communicate()[0].decode(errors="replace")
    assert "listening on" in said, said


# --- whether a request's asker hung up -------------------------------------------------------------------

def test_a_connection_past_descriptor_1024_is_not_taken_for_hung_up():
    """A daemon with many connections: select() cannot look at a descriptor past 1024, poll() can."""
    import fcntl
    import resource
    import socket
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard <= 1100:
        pytest.skip("this process may not open a descriptor past 1024")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1100), hard))
    try:
        a, b = socket.socketpair(socket.AF_UNIX)
        high = socket.socket(fileno=fcntl.fcntl(a.fileno(), fcntl.F_DUPFD, 1050))
        a.close()
        try:
            assert high.fileno() >= 1024 and not hung_up(high)
            b.close()
            assert hung_up(high)
        finally:
            high.close()
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_a_connection_is_hung_up_once_its_other_end_closed_it():
    import socket
    a, b = socket.socketpair(socket.AF_UNIX)
    assert not hung_up(a)
    b.close()
    assert hung_up(a)
    a.close()
