"""Acceptance tests of who a request at a service's address is from (REQUIREMENTS.md › Services › Callers: SVC-14,
SVC-24, SVC-25, SVC-27, SVC-31, SVC-75) and of SECURITY.md's SEC-97, SEC-102 and SEC-103, on each service that has
the ops for it. What a wrong token and a wrong op of a run's plugin meet is in test_service_interface.py."""
import os
import re
import secrets
import socket
import threading
import time

import pytest

from acceptance.services import (CALLERS, SANDBOX, Daemon, Wire, address_of, ask, close_run, data_folder, greeted,
                                 manifest, open_run, proof, until)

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
    with d.wire(None) as w:
        return w.call("hello")["ok"]["ops"]


def args_for(op: dict) -> dict:
    return {n: SAMPLE[a["type"]] for n, a in (op.get("args") or {}).items() if a.get("required")}


def refused(said, *named) -> str:
    assert isinstance(said, dict) and said.get("error", {}).get("kind") == "refused", f"not refused: {said}"
    message = said["error"]["message"]
    for n in named:
        assert n in message, f"the refusal does not name {n}: {message}"
    return message


# --- SVC-75, SVC-24, SVC-14 ---------------------------------------------------------------------------

def test_SVC_75_SVC_14_a_request_without_a_token_is_refused_but_hello_and_ping(each):
    """SVC-75: whoever asks (this process is the service's own user), every op but hello and ping, without a token:
    `refused`, naming the op and saying that the request names no caller; the connection goes on."""
    ops = ops_of(each)
    with each.wire(None) as w:
        assert "ok" in w.call("hello")
        assert w.call("ping") == {"ok": "pong"}
        for name in sorted(set(ops) - {"hello", "ping"}):
            message = refused(w.call(name, args_for(ops[name])), name)
            assert re.search(r"no caller|no token", message), f"SVC-75: {message}"
        assert w.call("ping") == {"ok": "pong"}


def test_SVC_24_the_drivers_token_makes_a_request_the_drivers(each):
    """SVC-24: with the token of `driver`, forget_run (the driver's alone) is answered (POLL-01: the polling service's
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
    an agent's code without a run, the run's container, a job executor and a session's holder."""
    for name, op in ops_of(each).items():
        assert op["callers"] and set(op["callers"]) <= CALLERS, (name, op["callers"])
        if name in ("open_run", "close_run", "forget_run", "hold_run"):
            assert op["callers"] == ["driver"], (name, op["callers"])


@pytest.mark.parametrize("identity", ["plugin:probe", "agent:claude", f"container@{RUN}", f"executor@{RUN}", "executor",
                                      "holder@0a1b2c3d"])
def test_SVC_25_SVC_27_every_identitys_token_is_taken_and_refused_the_drivers_ops_naming_it(daemon, identity):
    """SVC-25: the token of a plugin's and an agent's code without a run, a run's container, a run's and the user's job
    executor and a session's holder names that caller; SVC-27: forget_run, the driver's alone, is refused it, naming
    the caller and the op."""
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        message = refused(w.call("forget_run", {"run": RUN}), identity, "forget_run")
    assert "not valid" not in message, f"SVC-25: {message}"


@pytest.mark.parametrize("identity", ["driver@0a1b2c", "executor:x", "holder", "container", "root", "plugin:@a"])
def test_SVC_25_a_signed_name_that_is_no_identity_names_no_caller(daemon, identity):
    """SVC-25, SVC-28: a token signed with the service key for what is no identity is not valid."""
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        assert "not valid" in refused(w.call("forget_run", {"run": RUN}), "forget_run")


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


# --- SEC-97 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("identity", ["driver", "executor", f"plugin:probe@{RUN}", "holder@0a1b2c3d"])
def test_SEC_97_hello_with_an_identity_and_a_nonce_is_answered_with_the_services_proof(each, identity):
    """SEC-97: the HMAC-SHA256 of the service's name, `.` and the nonce, under the 64 hexadecimal digits that end that
    identity's token, in lowercase hexadecimal: another for another nonce, for no run needs to be open; and no token
    of anyone's in the answer."""
    seen = set()
    for _ in range(2):
        nonce = secrets.token_hex(32)
        with each.wire(None) as w:
            said = w.call("hello", {"identity": identity, "nonce": nonce})
        assert "ok" in said, f"SEC-97: {said}"
        assert said["ok"].get("proof") == proof(each.token(identity), each.service, nonce), f"SEC-97: {said['ok'].get('proof')}"
        assert each.token(identity).rpartition(".")[2] not in str(said)
        seen.add(said["ok"]["proof"])
    assert len(seen) == 2


def test_SEC_97_a_hello_that_asks_for_no_proof_gets_none(daemon):
    """SEC-97, SVC-15: with neither an identity nor a nonce the answer is hello's alone, with no proof."""
    with daemon.wire(None) as w:
        assert "proof" not in w.call("hello")["ok"]


# --- SEC-102 ------------------------------------------------------------------------------------------

class Ended(threading.Thread):
    """When the service ends the connection `w` opened at `began` (`.took`, seconds; None: not within 40 s), read by a thread
    of its own, so that one ended too soon is seen beside the others; `busy`: it pings twice a second meanwhile. `.said`:
    what came on it that answers nothing."""

    def __init__(self, w, began: float, busy: bool):
        super().__init__(daemon=True)
        self.w, self.began, self.busy, self.took, self.said = w, began, busy, None, b""
        self.start()

    def run(self):
        end = self.began + 40
        try:
            while self.busy and time.monotonic() < end and self.w.call("ping") is not None:
                time.sleep(0.5)
            self.said = b"" if self.busy else self.w.recv_raw()
        except socket.timeout:
            return
        except (OSError, ValueError, AssertionError):  # reset, or ended between a ping and its answer
            pass
        if time.monotonic() < end:
            self.took = time.monotonic() - self.began


def test_SEC_102_a_connection_without_a_valid_token_within_10_s_is_ended_and_one_with_goes_on(daemon):
    """SEC-102: a connection that says nothing, one whose hello names the driver and a nonce and that says nothing more, one
    that says hello and pings, once or all along, one whose request has no token and one whose token is not valid: each
    ended by the service, none before 10 s; one that brought a request with a valid token, its op answered or refused, and
    nothing since, lives on past them."""
    named = {"identity": "driver", "nonce": secrets.token_hex(32)}

    def silent(w):
        pass

    def pings(w):
        assert w.call("ping") == {"ok": "pong"}

    def asks(w):
        refused(w.call("forget_run", {"run": RUN}), "forget_run")
    cases = {"says nothing": (None, None, silent), "names the driver in its hello": (None, named, silent),
             "says hello and pings": (None, {}, pings), "pings all along": (None, {}, pings),
             "asks without a token": (None, {}, asks), "has a wrong token": ("driver." + "0" * 64, {}, asks)}
    opened, watched = [], {}
    known = {"answered": greeted(daemon.address, daemon.token("driver")),
             "refused": greeted(daemon.address, daemon.token(f"plugin:probe@{RUN}"))}
    try:
        assert "ok" in known["answered"].call("forget_run", {"run": RUN})
        refused(known["refused"].call("forget_run", {"run": RUN}), "forget_run")
        for name, (tok, hello, does) in cases.items():
            began = time.monotonic()
            w = Wire(daemon.address, tok, timeout=40)
            opened.append(w)
            if hello is not None:
                said = w.call("hello", hello)
                assert "ok" in said and ("proof" in said["ok"]) == bool(hello), said
            does(w)
            watched[name] = Ended(w, began, name == "pings all along")
        for name, ended in watched.items():
            ended.join(60)
            assert ended.took is not None, f"SEC-102: a connection that {name} is not ended after 40 s"
            assert ended.said == b"", f"SEC-102: a connection that {name} was sent {ended.said[:200]!r}"
            assert ended.took >= 9.9, f"SEC-102: a connection that {name} was ended after {ended.took:.1f} s"
        for name, w in known.items():
            assert w.call("ping") == {"ok": "pong"}, f"SEC-102: a connection whose request with a valid token was {name} was ended too"
    finally:
        for w in [*known.values(), *opened]:
            w.close()


# --- SEC-103 ------------------------------------------------------------------------------------------

def test_SEC_103_whatever_address_and_port_a_request_comes_from_its_token_alone_names_the_caller(daemon, home):
    """SEC-103: requests from other loopback addresses than the service's (127.0.0.2, 127.0.0.3), and from a port below
    32768 of a service of the user's: without a token each is refused; with a plugin's token it is that plugin's; with
    the driver's, the driver's."""
    for source in (("127.0.0.2", 0), ("127.0.0.3", 0), address_of(home, "poll")):
        for tok, outcome in ((None, "refused"), (daemon.token("plugin:probe"), "refused"), (daemon.token("driver"), "ok")):
            w = Wire.__new__(Wire)
            w.tok, w.link = tok, None

            def connected():
                w.sock = socket.socket()
                w.sock.settimeout(30)
                w.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                w.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")  # its port free again at once
                try:
                    w.sock.bind(source)
                    w.sock.connect(daemon.address)
                    return True
                except OSError:
                    w.sock.close()
                    return False
            assert until(connected, 10, 0.1), f"no connection from {source}"
            w.file = w.sock.makefile("rb")
            with w:
                assert "ok" in w.call("hello")
                said = w.call("forget_run", {"run": RUN})
            if outcome == "ok":
                assert "ok" in said, f"SEC-103: the driver's token from {source}: {said}"
            else:
                refused(said, "forget_run")
                assert tok is None or "plugin:probe" in said["error"]["message"], said


def test_SVC_12_no_service_declares_a_command_of_its_jobs_in_its_manifest():
    """SVC-41: a service names a job by its kind alone: its service.json says nothing of a command that runs them."""
    for folder, _ in SERVICES:
        assert "views.py" not in str(manifest(folder)) and "executor" not in str(manifest(folder)), folder
