"""src/services/interface/connection.py and the client half on it: a connection that is handed on once the service has
proved itself (SEC-97, SEC-98), and what a caller is told of a service that is not there (SVC-08), went (SVC-80) or
takes too long (SVC-81); at its other end a stand-in of the test's, or a service in this process."""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from support.imposter import ODD, Imposter
from support.poll import until

from acceptance.services import StandIn, Wire, address_of, drop_block, new_block, token
from interfaces.service.host.client import Client, own_token, token_of
from services.interface import connection, wire
from services.interface.connection import Gone, TimedOut, Unreachable, greet, look
from services.interface.wire import Error

NAME = "credentials"
OPS = {"put": {"args": {"name": {"type": "string", "required": True}}, "stream": False, "callers": ["plugin"]},
       "watch": {"args": {}, "stream": True, "callers": ["plugin"]}}
WHO = "plugin:p@0a1b2c"


@pytest.fixture
def client(home, env):
    return Client(NAME, token(home, WHO), env, wait=0)


def shown(home) -> str:
    return "%s:%s" % address_of(home, NAME)


# --- the handshake ------------------------------------------------------------------------------------------

def test_a_service_that_does_the_handshake_is_handed_the_request_without_a_token(client, home):
    with StandIn(home, NAME, OPS, answer=lambda request: {"ok": 7}) as there:
        assert client.call("put", name="x") == 7
    assert there.callers == [WHO]
    assert there.heard == [{"v": 2, "op": "hello", "args": {}}, {"v": 2, "op": "put", "args": {"name": "x"}}]


@pytest.mark.parametrize("holds", ["none", "wrong", "another"])
def test_SEC_98_one_that_does_not_is_sent_nothing_of_the_request(client, home, holds):
    with StandIn(home, NAME, OPS, holds=holds) as other:
        with pytest.raises(Unreachable, match=f"what answers at {shown(home)} is not the user's credentials service: it does not do the handshake"):
            client.call("put", name="hunter2")
        assert until(lambda: other.tries) and other.heard == []


# --- a service that is not there, or goes ----------------------------------------------------------------

def test_SVC_08_a_service_that_is_not_there_is_tried_for_its_wait_then_named_with_its_address_and_unit(client, home):
    client.wait = 0.5
    began = time.monotonic()
    with pytest.raises(Unreachable) as e:
        client.call("put", name="x")
    assert time.monotonic() - began >= 0.5 and not isinstance(e.value, Gone) and e.value.kind == "failed"
    assert shown(home) in e.value.message and "sudo journalctl -t claude-sandbox-credentials" in e.value.message
    with pytest.raises(OSError):  # and none was started
        Wire(address_of(home, NAME), token(home, WHO))


def test_one_that_comes_up_meanwhile_is_taken(client, home):
    client.wait = 30
    there = StandIn(home, NAME, OPS)
    late = threading.Timer(0.3, there.__enter__)
    late.start()
    try:
        assert client.call("put", name="x") is None
    finally:
        late.join()
        there.__exit__()


def test_what_hangs_up_or_is_no_service_at_all_is_unreachable(client, home, monkeypatch):
    with StandIn(home, NAME, OPS) as other:
        for answer in ({"ok": None}, {"ok": [1]}, {"error": {"kind": "refused", "message": "go away"}}, {"nope": 1}):
            monkeypatch.setattr(other, "_answered", lambda line, conn, request, answer=answer: line.sendall(json.dumps(answer).encode() + b"\n") or True)
            with pytest.raises(Unreachable, match="does not say hello as this checkout's does"):
                client.call("put", name="x")
        monkeypatch.setattr(other, "_serve", lambda conn: conn.close())
        with pytest.raises(Unreachable, match="is not the user's credentials service"):
            client.call("put", name="x")


@pytest.mark.parametrize("answer", ODD.values(), ids=ODD.keys())
def test_whatever_answers_with_what_is_no_handshake_is_unreachable(client, home, answer):
    """Regression: some of these raised what no caller that connects again catches. Its message is text a terminal and a log
    take as it is."""
    with Imposter(home, NAME, answer):
        with pytest.raises(Unreachable) as e:
            client.call("put", name="x")
    assert e.value.message.isprintable() and e.value.message.encode() and shown(home) in e.value.message


def test_SEC_98_a_handshake_that_never_ends_is_given_up_in_time(client, home, monkeypatch):
    """Regression: each byte gave it another STEP seconds."""
    monkeypatch.setattr(connection, "STEP", 0.5)
    began = time.monotonic()
    with Imposter(home, NAME) as other:
        with pytest.raises(Unreachable, match="is not the user's credentials service"):
            client.call("put", name="x")
        assert 0.5 <= time.monotonic() - began < 10 and len(other.met) == 1
        client.wait, began = 1.2, time.monotonic()  # tries after the first have what is left of the wait
        with pytest.raises(Unreachable):
            client.call("put", name="x")
        assert 1.2 <= time.monotonic() - began < 10 and len(other.met) >= 3


def test_what_a_connection_waits_for_its_answers_is_not_what_was_left_for_its_hello(client, home, monkeypatch):
    monkeypatch.setattr(connection, "STEP", 0.5)

    def answer(request):
        time.sleep(1)
        return {"ok": 7}
    with StandIn(home, NAME, OPS, answer=answer):
        assert client.call("put", name="x") == 7


def test_SVC_80_one_that_goes_before_it_answers_may_have_done_it_and_is_not_asked_again(client, home):
    client.wait = 5
    with StandIn(home, NAME, OPS, answer=lambda request: None) as there:
        with pytest.raises(Gone, match="the credentials service went before it answered put.*may have been carried out") as e:
            client.call("put", name="x")
    assert e.value.kind == "failed" and len(there.asked("put")) == 1


def test_SVC_81_one_that_does_not_answer_in_time_is_a_timeout_and_a_stream_has_none_after_its_first_answer(home, env):
    go = threading.Event()

    def answer(request):
        if request["op"] == "put":
            go.wait(30)
            return None

        def stream():
            yield {"ok": "first"}
            time.sleep(0.6)
            yield {"event": 1}
            yield {"end": True}
        return stream()
    client = Client(NAME, token(home, WHO), env, wait=0, timeout=0.3)
    with StandIn(home, NAME, OPS, answer=answer) as there:
        with pytest.raises(TimedOut, match="the credentials service did not answer put within 0.3 s") as e:
            client.call("put", name="x")
        assert e.value.kind == "timeout" and not isinstance(e.value, Unreachable) and len(there.asked("put")) == 1
        go.set()
        assert list(client.stream("watch")) == [{"ok": "first"}, {"event": 1}, {"end": True}]


def test_a_wrong_entry_of_the_addresses_fails_at_once_and_connects_to_nothing(home, env):
    """SVC-72."""
    client = Client(NAME, token(home, WHO), {**env, "CLAUDE_SANDBOX_SERVICES": "credentials"}, wait=30)
    began = time.monotonic()
    with pytest.raises(Error, match="CLAUDE_SANDBOX_SERVICES: the entry 'credentials'") as e:
        client.call("put", name="x")
    assert not isinstance(e.value, Unreachable) and time.monotonic() - began < 10


def test_a_connection_goes_where_the_callers_own_environment_says(home, env):
    other = new_block()
    try:
        with StandIn(home, NAME, OPS), pytest.raises(Unreachable, match=f"127.0.0.1:{other.ports[NAME]}"):
            greet(NAME, token(home, WHO), {**env, "CLAUDE_SANDBOX_SERVICES": other.value}, wait=0)
    finally:
        drop_block(other)


@pytest.mark.parametrize("name", ["plugin-data", "sandbox"])
def test_SVC_08_where_to_look_is_the_stacks_containers_and_the_services_lines_in_the_journal(name):
    assert look(name) == f"sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all, sudo journalctl -t claude-sandbox-{name}"


def test_SVC_08_a_service_known_by_its_name_on_a_runs_network_has_30_s(monkeypatch):
    """One made anew is there only once the sandbox service has connected it (NET-06); on the host, 10 s."""
    now, tried = [0.0], []
    monkeypatch.setattr(connection, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + 1)))

    def greeted(service, token, where, timeout, until):
        tried.append(now[0])
        raise Unreachable("failed", "nobody")
    monkeypatch.setattr(connection, "_greeted", greeted)
    for addresses, wait in ((wire.named(), 30), ("poll=127.0.0.1:1", 10), ("poll=gateway:1", 10)):
        now[0], tried[:] = 0.0, []
        with pytest.raises(Unreachable):
            greet("poll", "driver.x", {wire.ADDRESSES: addresses})
        assert tried[-1] == wait, addresses


# --- whose token a process has -----------------------------------------------------------------------------

def test_SEC_99_the_drivers_token_is_read_from_its_file_and_an_unsafe_one_is_not_taken(home, env):
    with StandIn(home, NAME, OPS) as there:
        Client(NAME, None, env, wait=0).call("put", name="x")
        assert there.callers == ["driver"]
        (home / ".local/state/claude-sandbox/driver.token").chmod(0o644)
        with pytest.raises(Error, match="driver.token is open to its group or others.*install.sh"):
            Client(NAME, None, env, wait=0).call("put", name="x")
        assert len(there.heard) == 2  # nothing was sent


def test_SVC_32_a_process_has_the_token_it_was_handed_and_no_others(home):
    env = {"SANDBOX_SERVICE_TOKEN": token(home, WHO)}
    assert own_token(env) == token_of(WHO, env) == token(home, WHO) and own_token({}) is None
    with pytest.raises(Error, match="handed no token of plugin:q@0a1b2c") as e:
        token_of("plugin:q@0a1b2c", env)
    assert e.value.kind == "refused"


# --- whether a container's service answers (STK-06) ------------------------------------------------------------

def test_STK_06_the_health_check_asks_the_service_of_its_container_at_its_own_port(tmp_path, monkeypatch, capsys):
    from services.interface.server import ready
    monkeypatch.setenv("HOME", str(tmp_path))
    assert ready.main("poll") == 1 and "service.key is missing" in capsys.readouterr().err
    key = tmp_path / ".local/state/claude-sandbox/service.key"
    key.parent.mkdir(parents=True)
    key.write_bytes(b"k" * 32)
    key.chmod(0o600)
    asked = []

    class Conn:
        def send(self, op, args):
            asked.append(op)

        def answer(self, op):
            if fails:
                raise ready.wire.Error("failed", "it went")

        def close(self):
            asked.append("closed")

    def greet(service, token, env, wait, timeout):
        assert (service, token, env, wait) == ("poll", ready.wire.sign("driver", b"k" * 32), {}, 0)
        return Conn()
    monkeypatch.setattr(ready, "greet", greet)
    for fails, status in ((False, 0), (True, 1)):
        assert ready.main("poll") == status and asked[-2:] == ["ping", "closed"]
