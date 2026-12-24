"""src/services/interface/connection.py and the client half on it: a connection that is handed on once the service has
proved itself (SEC-97, SEC-98), and what a caller is told of a service that is not there (SVC-08), went (SVC-80) or
takes too long (SVC-81); at its other end a stand-in of the test's, or a service in this process."""
import json
import threading
import time

import pytest
from support.imposter import ODD, Imposter
from support.poll import until

from acceptance.services import StandIn, Wire, address_of, drop_block, new_block, proof, token
from interfaces.service.host.client import Client, own_token, token_of
from services.interface import connection
from services.interface.connection import Gone, TimedOut, Unreachable, greet, unit
from services.interface.server import Service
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


# --- the proof ------------------------------------------------------------------------------------------

def test_a_service_that_proves_itself_is_handed_the_request_with_the_token(client, home):
    with StandIn(home, NAME, OPS, answer=lambda request: {"ok": 7}) as there:
        assert client.call("put", name="x") == 7
    hello, put = there.heard
    assert set(hello) == {"v", "op", "args"} and hello["args"]["identity"] == WHO  # no token with it
    assert put == {"v": 1, "op": "put", "args": {"name": "x"}, "token": token(home, WHO)}


@pytest.mark.parametrize("given", ["none", "wrong", "replayed"])
def test_SEC_98_one_that_proves_nothing_is_sent_no_token_and_nothing_of_the_request(client, home, given):
    with StandIn(home, NAME, OPS, proof=given) as other:
        with pytest.raises(Unreachable, match=f"what answers at {shown(home)} is not the user's credentials service: it gave no proof"):
            client.call("put", name="hunter2")
        until(lambda: other.heard)
    said = json.dumps(other.heard)
    assert [r["op"] for r in other.heard] == ["hello"] and "hunter2" not in said and token(home, WHO).rpartition(".")[2] not in said


def test_each_hello_asks_with_a_nonce_of_its_own(client, home):
    with StandIn(home, NAME, OPS) as there:
        for _ in range(3):
            client.call("put", name="x")
    assert len({r["args"]["nonce"] for r in there.asked("hello")}) == 3


def test_a_service_proves_that_it_holds_the_key_to_whoever_asks_and_says_nothing_it_signs_otherwise(home, serve):
    """SEC-97, over the service itself: its proof is of the identity named, the nonce and its own name; a hello that names one
    of the two alone, or what is none, is a bad request."""
    serve(Service(NAME))
    nonce = "ab" * 32
    with Wire(address_of(home, NAME)) as w:
        said = w.call("hello", {"identity": WHO, "nonce": nonce})["ok"]
        assert said["proof"] == proof(token(home, WHO), NAME, nonce)
        for args in ({"identity": WHO}, {"nonce": nonce}, {"identity": "root", "nonce": nonce}, {"identity": WHO, "nonce": "ab"},
                     {"identity": WHO, "nonce": nonce.upper()}):
            assert w.call("hello", args)["error"]["kind"] == "bad_request", args


# --- a service that is not there, or goes ----------------------------------------------------------------

def test_SVC_08_a_service_that_is_not_there_is_tried_for_its_wait_then_named_with_its_address_and_unit(client, home):
    client.wait = 0.5
    began = time.monotonic()
    with pytest.raises(Unreachable) as e:
        client.call("put", name="x")
    assert time.monotonic() - began >= 0.5 and not isinstance(e.value, Gone) and e.value.kind == "failed"
    assert shown(home) in e.value.message and "systemctl --user status claude-sandbox-credentials.service" in e.value.message
    with pytest.raises(OSError):  # and none was started
        Wire(address_of(home, NAME))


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
            monkeypatch.setattr(other, "_hello", lambda args, answer=answer: answer)
            with pytest.raises(Unreachable, match="is not the user's credentials service"):
                client.call("put", name="x")
        monkeypatch.setattr(other, "_serve", lambda conn: conn.close())
        with pytest.raises(Unreachable, match="does not answer at"):
            client.call("put", name="x")


@pytest.mark.parametrize("answer", ODD.values(), ids=ODD.keys())
def test_whatever_answers_hello_with_what_is_no_answer_is_unreachable(client, home, answer):
    """Regression: some of these raised what no caller that connects again catches. Its message is text a terminal and a log
    take as it is."""
    with Imposter(home, NAME, answer):
        with pytest.raises(Unreachable) as e:
            client.call("put", name="x")
    assert e.value.message.isprintable() and e.value.message.encode() and shown(home) in e.value.message


def test_SVC_08_a_hello_whose_answer_never_ends_is_given_up_in_time(client, home, monkeypatch):
    """Regression: each byte gave it another STEP seconds."""
    monkeypatch.setattr(connection, "STEP", 0.5)
    began = time.monotonic()
    with Imposter(home, NAME) as other:
        with pytest.raises(Unreachable, match="does not answer at"):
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


def test_a_services_unit_is_its_manifests_and_one_that_is_none_is_named_all_the_same():
    assert unit("credentials") == connection.unit("credentials") == "claude-sandbox-credentials.service"
    assert unit("plugin-data") == "claude-sandbox-plugin-data.service" and unit("nothing") == "claude-sandbox-nothing.service"


# --- whose token a process has -----------------------------------------------------------------------------

def test_SEC_99_the_drivers_token_is_read_from_its_file_and_an_unsafe_one_is_not_taken(home, env):
    with StandIn(home, NAME, OPS) as there:
        Client(NAME, None, env, wait=0).call("put", name="x")
        assert there.asked("put")[0]["token"] == token(home, "driver")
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
