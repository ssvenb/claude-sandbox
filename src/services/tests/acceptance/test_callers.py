"""Acceptance tests of who a request at a service's address is from (REQUIREMENTS.md › Services › Callers: SVC-14,
SVC-24, SVC-25, SVC-26, SVC-27, SVC-31) and of SECURITY.md's SEC-103, on each service that has
the ops for it. The connection itself, its key and who has none (SEC-97, SEC-102, SEC-104, SVC-28, SVC-75) are in
test_sealed_connections.py; a wrong op of a run's plugin in test_service_interface.py."""
import os
import socket

import pytest

from acceptance import sealed
from acceptance.services import (CALLERS, SANDBOX, Daemon, Wire, address_of, ask, close_run, data_folder, manifest,
                                 open_run, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
RUN = "0a1b2c-1a2b3c4d"
SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}
SERVICES = [("sandbox", "sessions"), ("agent", "agent"), ("credentials", "credentials"), (data_folder(), "plugin-data"),
            ("credproxy", "credproxy"), ("delegation", "delegation"), ("poll", "poll")]
NAMES = ["sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"]


@pytest.fixture(params=SERVICES, ids=NAMES)
def each(home, request):
    """Each service's daemon in turn."""
    folder, name = request.param
    d = Daemon(home, name=name, folder=folder)
    yield d.start()
    d.stop()


def ops_of(d) -> dict:
    with d.wire() as w:
        return w.call("hello")["ok"]["ops"]


def args_for(op: dict) -> dict:
    return {n: SAMPLE[a["type"]] for n, a in (op.get("args") or {}).items() if a.get("required")}


def refused(said, *named) -> str:
    assert isinstance(said, dict) and said.get("error", {}).get("kind") == "refused", f"not refused: {said}"
    message = said["error"]["message"]
    for n in named:
        assert n in message, f"the refusal does not name {n}: {message}"
    return message


# --- SVC-24 ---------------------------------------------------------------------------

def test_SVC_24_a_connection_made_with_the_drivers_key_is_the_drivers(each):
    """SVC-24: with the key of `driver`, forget_run (the driver's alone) is answered (POLL-01: the polling service's
    `get`, for it keeps no run)."""
    ops = ops_of(each)
    op, args = ("forget_run", {"run": RUN}) if "forget_run" in ops else ("get", {"project": "none"})
    with each.wire(each.token("driver")) as w:
        assert "ok" in w.call("hello")
        said = w.call(op, args)
    assert "ok" in said or said["error"]["kind"] != "refused", f"SVC-24: {said}"


# --- SVC-25, SVC-27 -----------------------------------------------------------------------------------

def test_SVC_27_each_op_declares_its_callers_among_those_there_are(each):
    """SVC-27, SVC-15: hello lists each op's callers, of the driver, a plugin and the agent of the run, a plugin's or
    an agent's code without a run, the run's container, one beside it, a job executor and a session's holder; and says of each whether it is a tunnel (SVC-87):
    the credential proxy's `tunnel` alone is."""
    for name, op in ops_of(each).items():
        assert op["callers"] and set(op["callers"]) <= CALLERS, (name, op["callers"])
        assert op.get("tunnel") is (each.name == "credproxy" and name == "tunnel"), f"SVC-15: {name}: {op}"
        if name in ("open_run", "close_run", "forget_run", "hold_run"):
            assert op["callers"] == ["driver"], (name, op["callers"])


@pytest.mark.parametrize("identity", ["plugin:probe", "agent:claude", f"container@{RUN}", f"sibling@{RUN}",
                                      f"executor@{RUN}", "executor", "holder@0a1b2c3d"])
def test_SVC_25_SVC_27_every_identitys_key_is_taken_and_refused_the_drivers_ops_naming_it(daemon, identity):
    """SVC-25: a connection made with the key of a plugin's and an agent's code without a run, a run's container, a
    container beside it, a run's and the user's job executor and a session's holder is that caller's;
    SVC-27: forget_run, the driver's alone, is refused it, naming the caller and the op."""
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        refused(w.call("forget_run", {"run": RUN}), identity, "forget_run")


# What a run's container, and one beside it, may call (SVC-26): of the delegation service its tools (ORC-55), of the credential proxy its tunnel (CPX-07), of the others nothing.
TOOLS = {"group", "start_session", "list_sessions", "read_session", "send_message", "answer_question", "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions", "create_branch", "merge_pull_request"}
MAY = {"delegation": (TOOLS, set()), "credproxy": ({"tunnel"}, {"tunnel"})}


def test_SVC_26_a_runs_container_and_one_beside_it_may_call_the_delegation_tools_and_the_tunnel_alone(each):
    """SVC-26, SVC-27: of each service, the ops that name a run's container among their callers, and those that name a container beside it; each other op, but `hello` and `ping`, whose key makes no difference, is refused both with the kind `refused`, naming the caller and the op."""
    ops = {n: op for n, op in ops_of(each).items() if n not in ("hello", "ping")}
    service = "sandbox" if each.name == SANDBOX[1] else each.name
    for caller, may in zip(("container", "sibling"), MAY.get(service, (set(), set())), strict=True):
        declared = {n for n, op in ops.items() if caller in op["callers"]}
        assert declared == may, f"SVC-26: of the {service} service {caller} may call {declared}"
        with each.wire(each.token(f"{caller}@{RUN}")) as w:
            assert "ok" in w.call("hello")
            for name in sorted(set(ops) - declared):
                refused(w.call(name, args_for(ops[name])), f"{caller}@{RUN}", name)


def test_SVC_27_the_job_executors_and_the_holders_ops_are_theirs_alone(home):
    """SVC-27, JOB-05, SBX-27: on the sandbox service a job executor's `jobs` and `job`, and the op a session's holder
    connects with, are each callable by no other caller."""
    d = Daemon(home, name=SANDBOX[1], folder=SANDBOX[0])
    try:
        ops = ops_of(d.start())
        for name in ("jobs", "job"):
            assert name in ops, f"JOB-05: no op {name}"
            assert ops[name]["callers"] == ["executor"], (name, ops[name]["callers"])
        assert ops["jobs"]["stream"] is True
        holders = [n for n, op in ops.items() if "holder" in op["callers"] and n not in ("hello", "ping")]
        assert holders and all(ops[n]["callers"] == ["holder"] for n in holders), f"SBX-27: {holders}"
    finally:
        d.stop()


# --- SVC-31 -------------------------------------------------------------------------------------------

def test_SVC_31_a_runs_executor_is_refused_while_its_run_is_not_open(home):
    """SVC-31: executor@<run> asking for jobs of a run that is not open on the service: refused, naming both."""
    d = Daemon(home, name=SANDBOX[1], folder=SANDBOX[0])
    try:
        d.start()
        refused(ask(home, "jobs", {}, f"executor@{RUN}", SANDBOX[1]), f"executor@{RUN}", "jobs")
    finally:
        d.stop()


def test_SVC_31_a_runs_token_is_no_other_runs(data, home):
    """SVC-31: while two runs are open, a plugin of one that names the other in `run` is refused, naming it and the op."""
    for run in (RUN, "ffffff"):
        assert "ok" in open_run(home, run, name="plugin-data")
    said = ask(home, "get", {"scope": "run", "key": "k", "run": "ffffff"}, f"plugin:p@{RUN}")
    refused(said, f"plugin:p@{RUN}", "get")
    close_run(home, RUN, name="plugin-data")


# --- SEC-103 ------------------------------------------------------------------------------------------

def test_SEC_103_whatever_address_and_port_a_request_comes_from_its_key_alone_names_the_caller(daemon, home):
    """SEC-103: connections from other loopback addresses than the service's (127.0.0.2, 127.0.0.3), and from a port below
    32768 of a service of the user's: with a plugin's key each is that plugin's; with the driver's, the driver's; with
    none it is nobody's, and ended."""
    for source in (("127.0.0.2", 0), ("127.0.0.3", 0), address_of(home, "poll")):
        for tok in (None, daemon.token("plugin:probe"), daemon.token("driver")):
            sock = until(lambda: connected(source, daemon.address), 10, 0.1)
            assert sock, f"no connection from {source}"
            with sock:
                if tok is None:
                    sock.sendall(b'{"v":2,"op":"hello","args":{}}\n')
                    assert b"{" not in b"".join(iter(lambda: sock.recv(1 << 16), b"")), f"SEC-103: answered at {source}"
                    continue
                w = Wire.__new__(Wire)
                w.sock = sealed.client(sock, tok, "credentials")
                w.file = w.sock.makefile("rb")
                assert "ok" in w.call("hello")
                said = w.call("forget_run", {"run": RUN})
            if tok.startswith("driver"):
                assert "ok" in said, f"SEC-103: the driver from {source}: {said}"
            else:
                refused(said, "forget_run", "plugin:probe")


def connected(source, to) -> socket.socket | None:
    """A connection to `to` from the address `source`, whose port is free again at once; None where it cannot be had."""
    sock = socket.socket()
    sock.settimeout(30)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
    try:
        sock.bind(tuple(source))
        sock.connect(tuple(to))
        return sock
    except OSError:
        sock.close()
        return None


def test_SVC_12_no_service_declares_a_command_of_its_jobs_in_its_manifest():
    """SVC-41: a service names a job by its kind alone: its service.json says nothing of a command that runs them."""
    for folder, _ in SERVICES:
        assert "views.py" not in str(manifest(folder)) and "executor" not in str(manifest(folder)), folder
