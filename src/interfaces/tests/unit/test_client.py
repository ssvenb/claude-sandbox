"""src/interfaces/service/host/client.py: the services' client: the tokens a process was handed, and which it is a caller by
(SVC-32, SEC-99, SEC-100); a call checked against the service's hello before anything of it is sent (SVC-49); several calls on
one connection. Over a service stood in for (acceptance/services.py's StandIn), its ops the test's."""
import pytest

from acceptance.services import StandIn, address_of, token
from interfaces.service.host import client
from interfaces.service.host.client import Client, Error, Gone, Unreachable

OPS = {"put": {"args": {"name": {"type": "string", "required": True}, "size": {"type": "integer", "required": False},
                        "deep": {"type": "object", "required": False}, "on": {"type": "boolean", "required": False}},
               "stream": False, "callers": ["driver"]},
       "watch": {"args": {}, "stream": True, "callers": ["driver"]}}


# --- a caller's token ------------------------------------------------------------------------------------------------

def test_a_process_has_the_token_in_its_environment_and_those_its_job_was_handed(monkeypatch):
    """SVC-32: its own where the identity is the token's; one of several (SBX-02) by its identity, before its own; Error,
    refused, for an identity it was handed none of: nothing is made up."""
    env = {client.TOKEN_VARIABLE: "plugin:p@r-1.mac"}
    assert client.own_token(env) == "plugin:p@r-1.mac" and client.own_token({client.TOKEN_VARIABLE: ""}) is None
    assert client.token_of("plugin:p@r-1", env) == "plugin:p@r-1.mac"
    client.hold({"agent:a@r-1": "agent:a@r-1.mac", "plugin:p@r-1": "plugin:p@r-1.held"})
    assert client.token_of("agent:a@r-1", env) == "agent:a@r-1.mac" and client.token_of("plugin:p@r-1", env) == "plugin:p@r-1.held"
    for other in ("plugin:p", "plugin:p@r-2", "plugin:q@r-1", "driver"):
        with pytest.raises(Error, match=f"handed no token of {other}") as e:
            client.token_of(other, env)
        assert e.value.kind == "refused"
    monkeypatch.setenv(client.TOKEN_VARIABLE, "plugin:p.mac")  # this process's, where no environment is given
    assert client.token_of("plugin:p") == "plugin:p.mac"


def test_the_drivers_and_the_executors_tokens_are_their_files(services_home):
    """SEC-99."""
    for identity in ("driver", "executor"):
        assert client.file_token(identity, services_home.env) == token(services_home.path, identity)


@pytest.mark.parametrize("how, why", [("missing", "is missing: run ./install.sh to write it"), ("a link", "is a link"),
                                      ("open", "open to its group or others"), ("empty", "is empty"), ("a directory", "is not a regular file")])
def test_SEC_100_a_token_file_that_is_not_the_users_alone_is_not_taken(services_home, how, why):
    file = services_home.path / ".local/state/claude-sandbox/driver.token"
    right = file.read_text()
    if how == "open":
        file.chmod(0o640)
    elif how == "empty":
        file.write_text("")
    else:
        file.unlink()
        if how == "a link":
            (file.parent / "elsewhere").write_text(right)
            (file.parent / "elsewhere").chmod(0o600)
            file.symlink_to(file.parent / "elsewhere")
        elif how == "a directory":
            file.mkdir(mode=0o700)
    with pytest.raises(Error, match=why) as e:
        client.file_token("driver", services_home.env)
    assert str(file) in e.value.message and "install.sh" in e.value.message and e.value.kind == "failed"


# --- a call ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def service(services_home):
    with StandIn(services_home.path, "agent", OPS, answer=lambda r: {"ok": r["args"].get("name")}) as standing:
        yield standing


@pytest.fixture
def driver(services_home):
    return Client("agent", None, services_home.env, wait=0)


def test_a_call_is_the_drivers_or_of_the_token_given_its_unset_args_left_out(service, services_home):
    assert Client("agent", None, services_home.env).call("put", name="a", size=None) == "a"
    assert Client("agent", "plugin:p@r-1." + "0" * 64, services_home.env, wait=0).token.startswith("plugin:p@r-1.")
    mine = token(services_home.path, "plugin:p@r-1")
    Client("agent", mine, services_home.env).call("put", name="b", on=False)
    [first, second] = service.asked("put")
    assert (first["args"], first["token"]) == ({"name": "a"}, token(services_home.path, "driver"))
    assert (second["args"], second["token"]) == ({"name": "b", "on": False}, mine)


@pytest.mark.parametrize("op, args, says", [
    ("nope", {}, "the agent service has no op nope"), ("put", {}, r"other args than this checkout's \(name\)"),
    ("put", {"name": 1}, r"\(name\)"), ("put", {"name": "a", "size": True}, r"\(size\)"), ("put", {"name": "a", "size": 1.5}, r"\(size\)"),
    ("put", {"name": "a", "deep": []}, r"\(deep\)"), ("put", {"name": "a", "new": 1}, r"\(new\)"),
    ("put", {"size": "x"}, r"\(name, size\)")])
def test_SVC_49_a_call_the_service_does_not_list_so_is_not_sent(service, driver, op, args, says):
    """An op its hello does not list, an arg it does not take, one of another type, one it requires that is not given: the
    service is of another version than this checkout: its unit named."""
    with pytest.raises(Error, match=says) as e:
        driver.call(op, **args)
    assert e.value.kind == "failed" and "restart claude-sandbox-agent.service" in e.value.message
    assert [r["op"] for r in service.heard] == ["hello"]


def test_several_calls_go_in_their_order_on_one_connection_each_checked(service, driver):
    """Line: one hello, one proof; a call that is refused before it is sent leaves the connection to the next."""
    with driver.line() as line:
        assert [line.call("put", name=n) for n in ("a", "b")] == ["a", "b"]
        with pytest.raises(Error, match="has no op nope"):
            line.call("nope")
        assert line.call("put", name="c") == "c"
    assert [r["op"] for r in service.heard] == ["hello", "put", "put", "put"] and len(service.conns) == 1


def test_a_service_that_is_not_there_is_told_from_one_that_goes_before_it_answers(services_home, driver):
    """SVC-08: Unreachable, naming its address and unit: nothing was sent. SVC-80: Gone: the op may have been carried out, and it
    is asked once."""
    with pytest.raises(Unreachable, match="systemctl --user status claude-sandbox-agent.service") as e:
        driver.call("put", name="a")
    assert "%s:%s" % address_of(services_home.path, "agent") in e.value.message and not isinstance(e.value, Gone)
    with StandIn(services_home.path, "agent", OPS, answer=lambda r: None) as service:
        with pytest.raises(Gone, match="went before it answered put.*may have been carried out"):
            driver.call("put", name="a")
        assert len(service.asked("put")) == 1


@pytest.mark.parametrize("proof", ["wrong", "replayed", "none"])
def test_SEC_98_what_does_not_prove_that_it_is_the_users_service_is_sent_nothing_else(services_home, driver, proof):
    with StandIn(services_home.path, "agent", OPS, proof=proof) as service:
        with pytest.raises(Unreachable, match="is not the user's agent service"):
            driver.call("put", name="a")
        assert [r["op"] for r in service.heard] == ["hello"] and "token" not in service.heard[0]


def test_an_answer_that_does_not_come_in_time_is_a_timeout(services_home):
    """SVC-81."""
    import threading
    over = threading.Event()
    with StandIn(services_home.path, "agent", OPS, answer=lambda r: over.wait(30) and None):
        with pytest.raises(Error, match="did not answer put within 0.2 s") as e:
            Client("agent", None, services_home.env, timeout=0.2).call("put", name="a")
        assert e.value.kind == "timeout"
        over.set()


def test_a_stream_is_its_first_answer_then_each_event_until_its_end_or_the_services(services_home, driver):
    """SVC-17: ended by the service, or its connection lost: iterating it stops either way, the end told apart by the message."""
    said = [{"ok": 1}, {"event": 2}, {"end": True}]
    with StandIn(services_home.path, "agent", OPS, answer=lambda r: list(said)) as service:
        stream = driver.stream("watch")
        assert stream.first == 1 and list(stream) == said
        said[:] = [{"ok": 1}, {"event": 2}]
        stream = driver.stream("watch")
        messages = iter(stream)
        assert [next(messages), next(messages)] == [{"ok": 1}, {"event": 2}]
        service.hang_up()
        assert list(messages) == []
        said[:] = [{"error": {"kind": "conflict", "message": "another watches"}}]
        with pytest.raises(Error, match="another watches"):
            driver.stream("watch")
