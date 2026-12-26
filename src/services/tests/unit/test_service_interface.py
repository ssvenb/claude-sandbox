"""The service interface (src/services/interface): its server half (the checks before it listens, a request's
answer, callers, run sockets) and its client half's calls (SVC-48, SVC-49), over a service of the test's own, served
in this process. Its wire: test_wire.py; a connection: test_connection.py; its runs' holds: test_runs_held.py; its
jobs: test_service_jobs.py."""
import json
import os
import socket
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from support.poll import until

from acceptance import sealed
from acceptance.services import KEY, Wire, address_of, token
from services.interface import sealed as sealed_, server, wire
from services.interface.connection import greet
from interfaces.service.host.client import Client
from orchestration.host.storage import Storage
from services.interface.server import (RUNS, Ending, Error, Op, Refused, Service, caller_of, check_args, debug_asked, prepare_directories,
                                       read_key)

NAME = "credentials"  # whose name, address and namespace the test's service has


class Probe(Service):
    """A service of the test's own: `echo` for a run's plugin or agent, `poll_only` for a polling job."""

    def __init__(self):
        super().__init__(NAME, run_args={"extra": ("string", False)})
        self.closed_runs, self.forgotten = [], []
        self.op("echo", args={"text": "string", "n": ("integer", False)}, callers=("plugin", "agent"))(
            lambda call, text, n=1: {"text": text * n, "caller": call.caller.identity, "run": call.run.id})
        self.op("poll_only", callers=("poll",))(lambda call: call.caller.identity)
        self.op("count", args={"to": "integer"}, callers=("driver",), stream=True)(self.count)
        self.op("echoes", callers=("driver",), stream=True)(self.echoes)
        self.op("bent", args={"by": "integer"}, callers=("container", "driver"), tunnel=True)(self.bent)
        self.op("mine", callers=("container",))(lambda call: {"caller": call.caller.identity, "run": call.run.id})
        self.ended_connections = []
        self.op("mine_alone", args={"run": ("string", False), "session": ("string", False)}, callers=("plugin", "holder"))(
            lambda call, **named: call.caller.identity)
        self.op("watch", callers=("driver",))(self.watch_end)
        self.op("refuse_and_end", callers=("driver",))(self.refuse_and_end)

    def namespace(self, env):
        return Storage(NAME, RUNS, env)

    def watch_end(self, call):
        """Its connection's end, told once it has ended (Call.closing)."""
        call.closing.append(lambda: self.ended_connections.append(call.op))
        return "watching"

    def refuse_and_end(self, call):
        raise Ending("refused", "not you")

    def bent(self, call, by):
        """A tunnel to what sends each byte back with `by` added, until its client ends, and then a word more."""
        if by < 0:
            raise Error("not_found", "nothing bends so")

        def carries(tunnel):
            while data := tunnel.recv():
                if data == b"break":
                    raise ValueError("a secret of the service's")
                tunnel.sendall(bytes((b + by) % 256 for b in data))
            tunnel.sendall(b"over")
        return carries

    def count(self, call, to):
        yield 0
        for i in range(1, to + 1):
            yield i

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
def served(env, serve):
    service = serve(Probe())
    service.env = env
    return service


def lines(service, *requests):
    """The answers to `requests`, each on the connection of its caller (req's `who`; bytes, as they are, on the driver's), which
    but for the driver's is greeted."""
    conns, out = {}, []
    try:
        for r in requests:
            who, r = r if isinstance(r, tuple) else ("driver", r)
            if who not in conns:
                conns[who] = Wire(address_of(service.home, NAME), token(service.home, who))
                assert who == "driver" or "ok" in conns[who].call("hello")
            conns[who].send(r if isinstance(r, bytes) else wire.encode(r))
            out.append(conns[who].recv())
        return out
    finally:
        for w in conns.values():
            w.close()


def signed(service, identity):
    return token(service.home, identity)


def req(op, args=None, who="driver"):
    return who, {"v": 2, "op": op, "args": args or {}}


HELLO = req("hello")


def driver(service) -> Wire:
    """A connection of the driver's, greeted."""
    w = Wire(address_of(service.home, NAME), signed(service, "driver"))
    assert "ok" in w.call("hello")
    return w


# --- a request's caller and args ----------------------------------------------------------------------

@pytest.mark.parametrize("identity, kind, run", [
    ("plugin:p@0a1b2c", "plugin", "0a1b2c"), ("agent:claude@0a1b2c", "agent", "0a1b2c"), ("plugin:p", "poll", None),
    ("agent:claude", "poll", None), ("container@0a1b2c", "container", "0a1b2c"), ("executor", "executor", None),
    ("executor@0a1b2c", "executor", "0a1b2c"), ("sibling@0a1b2c", "sibling", "0a1b2c")])
def test_a_tokens_identity_is_its_caller(identity, kind, run):
    c = caller_of(identity)
    assert (c.kind, c.run, c.identity, c.session) == (kind, run, identity, None)


def test_a_holders_caller_is_of_its_session_and_the_drivers_is_the_driver():
    assert (caller_of("holder@s1").kind, caller_of("holder@s1").session, caller_of("holder@s1").run) == ("holder", "s1", None)
    assert caller_of("driver") is server.DRIVER


def test_args_are_checked_against_the_ops_declaration():
    op = Op("o", None, {"a": ("string", True), "n": ("integer", False), "x": ("number", False)}, ("driver",))
    check_args(op, {"a": "s", "n": 1, "x": 1.5})
    for args, named in (({}, "'a'"), ({"a": 1}, "'a'"), ({"a": "s", "n": True}, "'n'"), ({"a": "s", "n": 1.5}, "'n'"),
                        ({"a": "s", "zz": 1}, "'zz'")):
        with pytest.raises(Error, match=named) as e:
            check_args(op, args)
        assert e.value.kind == "bad_request"


# --- the checks before it listens (SVC-07, SVC-11, SVC-30) --------------------------------------------

def test_the_directories_are_made_0700_and_an_unsafe_one_refused(home):
    own = prepare_directories(home, "credentials")
    assert own == home / wire.STATE / "credentials" and stat.S_IMODE(own.stat().st_mode) == 0o700
    own.chmod(0o750)
    with pytest.raises(Refused, match=str(own)):
        prepare_directories(home, "credentials")


def test_the_key_is_read_and_refused_where_unsafe(home):
    assert read_key(home) == (home / KEY).read_bytes()
    (home / wire.STATE / wire.KEY).chmod(0o640)
    with pytest.raises(Refused, match=r"service\.key.*\./install\.sh"):
        read_key(home)


@pytest.mark.parametrize("said, asked", [("CLAUDE_SANDBOX_LOG=debug", True), ("PATH=/a\nCLAUDE_SANDBOX_LOG=debug", True), ("CLAUDE_SANDBOX_LOG=info", False),
                                         ("CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=", False), ("PATH=/a", False), (None, False)])
def test_SVC_07_the_environment_file_says_whether_debug_lines_are_wanted_and_may_be_missing(home, said, asked):
    file = home / ".config/claude-sandbox/environment"
    file.unlink()
    if said is not None:
        file.write_text(said + "\n")
    assert debug_asked(home) is asked


def test_SVC_07_what_is_no_file_of_variables_asks_for_no_debug_lines(home):
    file = home / ".config/claude-sandbox/environment"
    file.unlink()
    os.mkfifo(file)  # nobody writes to it: it is not waited for
    assert debug_asked(home) is False
    file.unlink()
    file.symlink_to(home / "elsewhere")
    (home / "elsewhere").write_text("CLAUDE_SANDBOX_LOG=debug\n")
    assert debug_asked(home) is False


def test_LOG_20_the_version_is_the_commit_beside_the_code_and_a_checkouts_own_where_there_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "SANDBOX", tmp_path / "claude-sandbox")
    assert server.version() == "unknown"  # no repository there
    (tmp_path / "claude-sandbox.commit").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert server.version() == "0123456789ab"


# --- its port (SVC-12, SVC-71, SVC-74, SEC-96) ------------------------------------------------------------

def test_SVC_12_a_daemon_listens_on_every_address_of_its_container(env, serve, ports):
    assert serve(Probe()).server.getsockname() == ("0.0.0.0", ports.ports[NAME])


def test_SVC_74_an_address_in_use_is_tried_for_a_while_then_the_daemon_refuses_to_start(home, env, serve, monkeypatch):
    """What listens there is left as it is; one that goes meanwhile leaves the address to the daemon."""
    monkeypatch.setattr(server, "IN_USE", 0.3)
    where = address_of(home, NAME)
    other = socket.create_server(where)
    with pytest.raises(Refused, match=f"port {where[1]} is in use"):
        Probe().start(env)
    with socket.create_connection(where, timeout=5):
        pass  # it still listens
    monkeypatch.setattr(server, "IN_USE", 30.0)
    threading.Timer(0.3, other.close).start()
    assert lines(serve(Probe()), HELLO)[0]["ok"]["service"] == NAME


# --- a request's answer --------------------------------------------------------------------------------

def test_hello_lists_each_op_with_its_args_stream_and_callers(served):
    [said] = lines(served, HELLO)
    ops = said["ok"]["ops"]
    assert said["ok"]["service"] == NAME and said["ok"]["v"] == 2
    assert ops["echo"] == {"args": {"text": {"type": "string", "required": True}, "n": {"type": "integer", "required": False}},
                           "stream": False, "tunnel": False, "callers": ["plugin", "agent"]}
    assert ops["open_run"]["callers"] == ["driver"] and ops["open_run"]["args"]["extra"]["required"] is False
    assert ops["count"]["stream"] is True


def test_requests_before_hello_and_malformed_ones_are_bad_requests_and_the_connection_goes_on(served):
    said = lines(served, req("ping"), HELLO, b"nope\n", b'{"v":1,"op":"ping","args":{}}\n',
                 b'{"v":2,"op":"ping","args":{},"token":"driver.00"}\n', req("nope"), req("ping"))
    assert [s.get("error", {}).get("kind") for s in said] == ["bad_request", None, *["bad_request"] * 3, "unknown_op", None]
    assert said[-1] == {"ok": "pong"}


def test_callers_by_their_key_and_what_their_ops_allow(served):
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "env": {}}))
    plugin = "plugin:p@0a1b2c"
    said = lines(served, HELLO, req("echo", {"text": "ab", "n": 2}, plugin), req("echo", {"text": "a"}, "plugin:p@ffffff"),
                 req("forget_run", {"run": "0a1b2c"}, plugin), req("poll_only", {}, "plugin:p"), req("echo", {"text": "a"}))
    assert said[1] == {"ok": {"text": "abab", "caller": "plugin:p@0a1b2c", "run": "0a1b2c"}}
    assert said[2]["error"]["kind"] == "refused" and "not open" in said[2]["error"]["message"]  # SVC-31
    assert said[3]["error"] == {"kind": "refused", "message": "plugin:p@0a1b2c may not call forget_run"}  # SVC-27
    assert said[4] == {"ok": "plugin:p"}
    assert said[5]["error"] == {"kind": "refused", "message": "the driver may not call echo"}


def test_a_wrong_key_and_a_name_that_is_no_callers_are_ended_and_said_at_debug_alone(served, monkeypatch, capsys):
    """SVC-28, SVC-75: said with the service's name and what the client named as text alone, never a key."""
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    where, psk = address_of(served.home, NAME), sealed.key(token(served.home, "driver"), NAME)
    for identity, key in (("driver", b"x" * 32), ("nobody", psk), ("a\nb", psk)):
        with socket.create_connection(where, timeout=10) as sock, pytest.raises(OSError):
            sealed.Sealed(sock, sealed.client_context(identity, key))
    with socket.create_connection(where, timeout=10) as sock:
        sock.sendall(b'{"v":2,"op":"hello","args":{}}\n')
        assert b"{" not in sock.recv(4096)
    parts = []
    until(lambda: parts.append(capsys.readouterr().err) or "".join(parts).count("is ended") >= 4)
    said = "".join(parts)
    assert said.count("its key is not valid") == 3 and "did no handshake" in said and all(" DEBUG " in ln for ln in said.splitlines())
    assert NAME in said and "'a\\nb'" in said and psk.hex() not in said


def test_SVC_31_a_caller_of_a_run_or_a_session_asks_about_its_own_alone(served):
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "env": {}}))
    plugin, holder = "plugin:p@0a1b2c", "holder@s1"
    said = lines(served, HELLO, req("mine_alone", {"run": "0a1b2c"}, plugin), req("mine_alone", {"run": "ffffff"}, plugin),
                 req("mine_alone", {"session": "s1"}, holder), req("mine_alone", {"session": "s2"}, holder))
    assert (said[1], said[3]) == ({"ok": "plugin:p@0a1b2c"}, {"ok": "holder@s1"})
    assert said[2]["error"] == {"kind": "refused", "message": "plugin:p@0a1b2c may not call mine_alone about run ffffff"}
    assert said[4]["error"] == {"kind": "refused", "message": "holder@s1 may not call mine_alone about session s2"}


def test_a_line_longer_than_1_MiB_is_too_large_and_ends_the_connection(served):
    with driver(served) as w:
        w.send(b"x" * (wire.MAX_LINE + 10) + b"\n")
        assert w.recv()["error"]["kind"] == "too_large"
        assert w.recv() is None


def test_a_stream_answers_its_snapshot_then_each_event_then_its_end(served):
    with driver(served) as w:
        w.send(w.request("count", {"to": 2}))
        assert [w.recv() for _ in range(4)] == [{"ok": 0}, {"event": 1}, {"event": 2}, {"end": True}]


def test_a_streams_connection_ends_with_the_stream_though_its_client_does_not_hang_up(served):
    with Wire(address_of(served.home, NAME), token(served.home, "driver"), timeout=5) as w:
        w.send(wire.request("hello", {}) + wire.request("count", {"to": 0}))
        said = b""
        while data := w.sock.recv(4096):  # a timeout where it stays open
            said += data
    assert json.loads(said.splitlines()[-1]) == {"end": True}


# --- runs (SVC-34..SVC-37) ---------------------------------------------------------------------------

def test_a_run_is_opened_kept_on_disk_closed_and_forgotten(served):
    [_, opened] = lines(served, HELLO, req("open_run", {"run": "0a1b2c", "env": {"A": "1"}, "extra": "e"}))
    directory = Path(opened["ok"]["dir"])
    assert directory == served.dir / "runs/0a1b2c" and stat.S_IMODE(directory.stat().st_mode) == 0o700
    saved = served.store.ask("record.get", {"collection": "runs", "key": ["0a1b2c"]})["value"]
    assert saved == {"run": "0a1b2c", "args": {"env": {"A": "1"}, "extra": "e"}, "state": {}}  # no process of anybody's (SVC-82)
    lines(served, HELLO, req("close_run", {"run": "0a1b2c"}))
    assert served.closed_runs == ["0a1b2c"] and not directory.exists() and "0a1b2c" not in served.runs
    assert served.store.ask("record.list", {"collection": "runs"}) == []
    lines(served, HELLO, req("forget_run", {"run": "0a1b2c"}))
    assert served.forgotten == ["0a1b2c"]


def test_a_run_opened_and_closed_is_one_info_line_each_and_an_abandoned_start_one_error_line(served, capsys):
    """LOG-21: one info line each naming the run and what was done; LOG-18: a close that says why
    the run's start was abandoned, one error line naming the run and why."""
    capsys.readouterr()
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "env": {}}))
    lines(served, HELLO, req("close_run", {"run": "0a1b2c", "why": "its first mint failed: 502"}))
    said = [line.split(" ", 1)[1] for line in capsys.readouterr().err.splitlines()]
    assert [s for s in said if s.startswith("INFO ") and "0a1b2c" in s] == [
        "INFO service: run 0a1b2c: opened", "INFO service: run 0a1b2c: closed"], said
    assert [s for s in said if s.startswith("ERROR ")] == [
        "ERROR service: run 0a1b2c: its start is abandoned: its first mint failed: 502"], said


def test_a_runs_container_is_who_its_key_says_and_calls_what_is_its_own_alone(served):
    """SVC-26, SVC-27, SVC-31: at the service's address, with the token of container@<run>; nothing once its run is closed."""
    me = "container@0a1b2c"
    lines(served, HELLO, req("open_run", {"run": "0a1b2c", "env": {}}))
    mine, *others = lines(served, req("mine", who=me), req("echo", {"text": "x"}, me), req("open_run", {"run": "x", "env": {}}, me))
    assert mine == {"ok": {"caller": "container@0a1b2c", "run": "0a1b2c"}}
    assert [s["error"]["kind"] for s in others] == ["refused", "refused"] and "container@0a1b2c" in others[0]["error"]["message"]
    assert lines(served, HELLO, req("mine"))[1]["error"]["kind"] == "refused"  # the driver: no container
    lines(served, HELLO, req("close_run", {"run": "0a1b2c"}))
    assert lines(served, req("mine", who=me))[0]["error"]["kind"] == "refused"


def test_open_run_refuses_what_is_no_run_and_takes_no_process_id(served):
    """SVC-82: a process ID is nobody's to hand it."""
    said = lines(served, HELLO, req("open_run", {"run": "../x", "env": {}}), req("open_run", {"run": "0a1b2c", "env": {"A": 1}}),
                 req("open_run", {"run": "0a1b2c", "env": {}, "pid": 1}), req("open_run", {"run": "0a1b2c", "env": {}, "job": ["x"]}))
    assert [s["error"]["kind"] for s in said[1:]] == ["bad_request"] * 4 and served.runs == {}


# --- the client half ---------------------------------------------------------------------------------

def test_the_client_calls_an_op_and_raises_the_services_error(served):
    client = Client(NAME, signed(served, "plugin:p"), served.env)
    assert client.call("poll_only") == "plugin:p"
    with pytest.raises(Error) as e:
        client.call("echo", text="x")
    assert (e.value.kind, e.value.message) == ("refused", "plugin:p may not call echo")


def test_the_client_sends_nothing_for_an_op_hello_does_not_list_with_those_args(served):
    """SVC-49."""
    client = Client(NAME, None, served.env)
    for op, args in (("nope", {}), ("count", {"to": "x"}), ("count", {}), ("count", {"to": 1, "more": 2})):
        with pytest.raises(Error, match=rf"{NAME} service.*{op}"):
            client.call(op, **args)


def served_connections() -> list:
    """The threads that serve a connection, in this process as the client is: each has a descriptor of its own."""
    return [t for t in threading.enumerate() if "(connection)" in t.name]


def fds_open() -> int:
    return len(os.listdir("/proc/self/fd"))


def test_no_call_or_stream_leaves_a_descriptor_open_in_the_client(served):
    """Calls, streams read to their end, dropped
    half-read or never read, and refused calls: the client holds no descriptor of theirs after."""
    import gc
    others = set(served_connections())  # of a test before this one, where any are left
    client = Client(NAME, None, served.env)
    client.call("ping")
    gc.collect()
    until(lambda: not set(served_connections()) - others)
    before = fds_open()
    for _ in range(20):
        client.call("ping")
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
    until(lambda: fds_open() <= before)


def test_a_stream_takes_what_its_client_sends_after_its_request(served):
    """A stream op that sets `said` is handed each line its client sends (SVC-17's events after it)."""
    stream = Client(NAME, None, served.env).stream("echoes")
    messages = iter(stream)
    assert next(messages) == {"ok": "ready"}
    assert stream.send({"in": "a"}) and stream.send("b")
    assert next(messages) == {"event": {"in": "a"}} and next(messages) == {"event": "b"}
    stream.send("stop")
    assert next(messages) == {"end": True}


def test_an_op_is_told_once_its_connection_has_ended(served):
    """Call.closing: what an op leaves to be done once its client's connection is gone (a want's
    end, POLL-07), done then and not before."""
    with driver(served) as w:
        assert w.call("watch") == {"ok": "watching"} and w.call("ping") == {"ok": "pong"}
        assert served.ended_connections == []
    until(lambda: served.ended_connections)
    assert served.ended_connections == ["watch"]


def test_a_runs_record_that_cannot_be_read_is_left_as_it_is_and_the_others_taken_back(served, serve, capsys):
    lines(served, HELLO, req("open_run", {"run": "0b1b2c", "env": {}}))
    served.stop()
    ask = served.store.ask
    ask("record.put", {"collection": "runs", "key": ["junk"], "value": ["no run"]})
    again = serve(Probe())
    assert sorted(again.runs) == ["0b1b2c"] and ask("record.get", {"collection": "runs", "key": ["junk"]})["value"] == ["no run"]
    assert "run junk: it cannot be taken back: its record is not one of an open run" in capsys.readouterr().err


def test_what_the_storage_port_refuses_is_the_wires_error_and_a_runs_working_files_go_with_it(served, monkeypatch):
    with pytest.raises(Error) as e:
        served.kept("record.get", collection="nothing", key=["x"])
    assert e.value.kind == "refused" and "nothing" in e.value.message
    served._open_run(None, "0a1b2c", {})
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
    with driver(served) as w:
        assert w.call("refuse_and_end") == {"error": {"kind": "refused", "message": "not you"}}
        assert w.recv() is None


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

s = Signalled("credentials")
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
        assert proc.wait(30) == 0
    finally:
        proc.kill()
        said = proc.communicate()[0].decode(errors="replace")
    assert "serving (version" in said and "stops on SIGTERM" in said, said


# --- a tunnel (SVC-87) and what ends it (SVC-35) ----------------------------------------------------------------------------

def tunnel(service, who="driver", by=1):
    return greet(NAME, signed(service, who), service.env).tunnel("bent", {"by": by})


def rest(end) -> bytes:
    return b"".join(iter(end.recv, b""))


def test_SVC_87_a_tunnels_bytes_go_both_ways_and_each_ends_on_its_own(served):
    ops = Client(NAME, None, served.env).hello()["ops"]
    assert [n for n, op in ops.items() if op["tunnel"]] == ["bent"] and ops["bent"]["stream"] is False
    there = tunnel(served)
    there.sendall(b"HAL")
    assert there.recv() == b"IBM"
    there.end()
    assert rest(there) == b"over"


def test_SVC_87_one_that_is_refused_leaves_the_connection_as_it_was(served):
    conn = greet(NAME, signed(served, "driver"), served.env)
    with pytest.raises(Error, match="nothing bends so") as e:
        conn.tunnel("bent", {"by": -1})
    assert e.value.kind == "not_found"
    there = conn.tunnel("bent", {"by": 0})
    there.sendall(b"same")
    assert there.recv() == b"same"
    there.hang_up()


def test_SVC_87_what_breaks_off_in_a_tunnel_ends_it_without_a_word_or_a_goodbye(served):
    there = tunnel(served)
    there.sendall(b"break")
    with pytest.raises(ConnectionResetError):  # not b"", which would say that all was said
        there.recv()


def test_SVC_87_a_tunnels_client_that_pauses_is_not_taken_for_gone_on_either_end(served, monkeypatch):
    """Regression: TCP_USER_TIMEOUT, by which a hold's peer that is gone is noticed (SVC-79), also ends a connection whose other end is there and has no room."""
    ends, made = [], sealed_.Tunnel.__init__

    def noted(self, conn, lines):
        made(self, conn, lines)
        ends.append(conn.sock)
    monkeypatch.setattr(sealed_.Tunnel, "__init__", noted)
    there = tunnel(served)
    until(lambda: len(ends) == 2)
    assert [end.getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT) for end in ends] == [0, 0]
    assert all(end.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) for end in ends)  # one whose machine is gone is still noticed
    there.hang_up()


def test_SVC_87_a_tunnel_whose_service_has_ended_lasts_until_its_client_has(served, monkeypatch):
    """Regression: it was closed 2 s after, whatever its client still had to read and to say."""
    go, waits = threading.Event(), []

    def carries(tunnel):
        go.wait(30)
        tunnel.sendall(b"all of it")
    served.op("brief", callers=("driver",), tunnel=True)(lambda call: carries)
    there = greet(NAME, signed(served, "driver"), served.env).tunnel("brief", {})
    monkeypatch.setattr(sealed_.Sealed, "settimeout", lambda self, seconds, real=sealed_.Sealed.settimeout: waits.append(seconds) or real(self, seconds))
    go.set()
    assert rest(there) == b"all of it"
    there.sendall(b"still here" * 1000)
    there.end()
    until(lambda: there.conn.sock.recv(1) == b"")  # and then closed
    assert waits == []  # nobody waited for no more than a time


def test_SVC_49_a_tunnel_that_hello_does_not_list_as_one_is_not_asked_for(served):
    conn = greet(NAME, signed(served, "driver"), served.env)
    for op in ("watch", "no_such"):
        with pytest.raises(Error, match=f"has no tunnel {op}"):
            conn.tunnel(op, {})
    assert served.ended_connections == []
    conn.close()
    client = Client(NAME, None, served.env)
    with pytest.raises(Error, match="takes other args than this checkout's \\(by\\)"):
        client.tunnel("bent", by="far")
    there = client.tunnel("bent", by=1)
    there.sendall(b"a")
    assert there.recv() == b"b"
    there.close()


def over(conn) -> bool:
    conn.sock.settimeout(30)
    try:
        return conn.recv() is None
    except TimeoutError:
        return False
    except (OSError, ValueError):
        return True


def test_SVC_35_the_connections_of_a_closing_runs_callers_end_but_its_executors_and_nobody_elses(served):
    """An idle one and one in a tunnel, one that waits for its answer behind that; what is kept of them goes too."""
    free, waiting = threading.Event(), threading.Event()
    served.op("wait", callers=("plugin",))(lambda call: waiting.set() or free.wait(30) and server.hung_up(call.conn))
    client = Client(NAME, None, served.env)
    for run in ("r1", "r2"):
        client.call("open_run", run=run, env={})
    conns = {who: Wire(address_of(served.home, NAME), signed(served, who)) for who in ("plugin:p@r1", "container@r1", "sibling@r1", "agent:a@r1", "executor@r1", "plugin:p@r2", "driver")}
    try:
        for conn in conns.values():
            assert "ok" in conn.call("hello")
        conns["plugin:p@r1"].send(wire.encode({"v": 2, "op": "wait", "args": {}}))
        assert conns["container@r1"].call("bent", {"by": 0}) == {"ok": None} and waiting.wait(30)
        client.call("close_run", run="r1")
        assert [who for who in ("container@r1", "sibling@r1", "agent:a@r1") if not over(conns[who])] == []
        free.set()
        assert conns["plugin:p@r1"].recv() == {"ok": True} and over(conns["plugin:p@r1"])
        assert [conns[who].call("ping") for who in ("executor@r1", "plugin:p@r2", "driver")] == [{"ok": "pong"}] * 3
    finally:
        free.set()
        for conn in conns.values():
            conn.close()
    assert until(lambda: not served.connections)


def test_SVC_35_a_request_on_its_way_as_its_run_closes_is_answered(served, monkeypatch):
    """Regression: its connection was cut in the moment the run closed, and its caller told nothing: not that the run is closed, but that the request may have been carried out."""
    client = Client(NAME, None, served.env)
    client.call("open_run", run="r1", env={})
    cut = []
    monkeypatch.setattr(server.threading, "Timer", lambda after, fn: cut.append((after, fn)) or threading.Thread(target=lambda: None))  # the test says when the time is over
    with Wire(address_of(served.home, NAME), signed(served, "plugin:p@r1")) as late:
        until(lambda: served.connections.get("r1"))  # the service has it too: this end is done with the handshake first
        client.call("close_run", run="r1")
        assert "ok" in late.call("hello")
        assert late.call("echo", {"text": "x"})["error"]["kind"] == "refused"
        [(after, fn)] = cut
        assert after == server.ASKING
        fn()
        assert over(late)
