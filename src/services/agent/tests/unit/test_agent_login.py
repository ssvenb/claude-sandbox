"""An agent's login as the agent service keeps it (src/services/agent/host/daemon.py, AGS-08, AGS-13), served in this process: asked for, locked and replaced by the agent's own code."""
import contextlib
import threading
import types

import pytest

from acceptance.services import token, until
from interfaces.service.host.agent import AgentService, Error
from interfaces.service.host.client import Client
from services.agent.host import daemon as agent_daemon

RUN = "0a1b2c-1a2b3c4d"


@pytest.fixture
def svc(home, env, serve):
    """.agent the code of the agent `a` for a run, .alone without one, .other(identity) anybody; .service the daemon."""
    service = serve(agent_daemon.Agent())
    AgentService(None, env).open_run(RUN, {**env, "RUN_ID": "0a1b2c"})
    other = lambda identity: AgentService(token(home, identity), env)  # noqa: E731
    return types.SimpleNamespace(home=home, env=env, service=service, agent=other(f"agent:a@{RUN}"), alone=other("agent:a"), other=other)


def put(who, text: str) -> dict:
    with contextlib.closing(who.login_lock()):
        return who.agent_login_put(text)


def test_AGS_08_a_login_is_kept_as_it_is_for_its_agent_alone(svc):
    assert svc.agent.agent_login() == {"login": None, "version": None}
    text = "any text\n\udcff{"  # what a file holds that is no UTF-8 too
    said = put(svc.alone, text)
    assert svc.agent.agent_login() == {"login": text, **said} and svc.other("agent:b").agent_login()["login"] is None
    assert put(svc.agent, text)["version"] != said["version"]  # USR-05: kept again, though the same


def test_AGS_13_the_lock_is_waited_for_in_turn_and_goes_with_its_stream(svc):
    got, first = [], svc.agent.login_lock()

    def second():
        with contextlib.closing(svc.alone.login_lock()) as held:
            got.append(held.first["login"])
    asking = threading.Thread(target=second, daemon=True)
    asking.start()
    svc.agent.agent_login_put("refreshed")
    asking.join(0.5)
    assert asking.is_alive() and got == []
    first.close()
    asking.join(20)
    assert got == ["refreshed"] and until(lambda: not svc.service.locks["a"], 10)


def test_AGS_08_nothing_is_kept_of_who_does_not_hold_the_lock_or_of_no_login(svc):
    put(svc.agent, "kept")
    with contextlib.closing(svc.agent.login_lock()):
        for who in (svc.alone, svc.other("agent:b")):
            with pytest.raises(Error, match="does not hold the login's lock") as e:
                who.agent_login_put("theirs")
            assert e.value.kind == "refused"
        with pytest.raises(Error, match="a login is 1 byte to 16 MiB"):
            svc.agent.agent_login_put("")
    assert svc.agent.agent_login()["login"] == "kept"


def test_AGS_08_a_plugin_is_refused_though_it_has_the_agents_name(svc):
    for who in (svc.other(f"plugin:a@{RUN}"), svc.other("plugin:a")):
        for ask in (who.agent_login, who.login_lock, lambda who=who: who.agent_login_put("x")):
            with pytest.raises(Error) as e:
                ask()
            assert e.value.kind == "refused"


def test_USR_05_a_new_login_is_told_to_who_follows_it_as_that_agent_and_nothing_of_it(svc):
    put(svc.agent, "one")
    client = Client("agent", token(svc.home, "agent:a"), svc.env)
    with client.stream("login_changes", names=["login:a"]) as stream:
        assert stream.first == {"login:a": svc.agent.agent_login()["version"]}
        said = put(svc.agent, "two")
        assert next(one["event"] for one in stream if "event" in one) == {"changed": "login:a", **said}
    with pytest.raises(Error, match="about another's") as e:
        client.stream("login_changes", names=["login:b"])
    assert e.value.kind == "refused"
