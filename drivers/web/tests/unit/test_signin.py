"""drivers/web/domain/signin.py: the agent's hooks are the driver interface's to ask for
(src/interfaces/driver/tests/unit/test_driver_agents.py); what comes of them, as the server answers it."""
import pytest
from domain import errors, signin

from interfaces.driver.host import agents


def test_each_hook_is_the_driver_interfaces(monkeypatch):
    asked = []
    for name in ("signed_in", "sign_in_code", "suggest"):
        monkeypatch.setattr(agents, name, lambda *args, name=name: asked.append((name, args)) or name)
    assert (signin.signed_in("a"), signin.sign_in_code("a", "c"), signin.suggestions("a")) == ("signed_in", "sign_in_code", "suggest")
    assert asked == [("signed_in", ("a",)), ("sign_in_code", ("a", "c")), ("suggest", ("a",))]


def test_WEB_339_a_sign_in_is_handed_on_step_by_step_to_its_link_and_a_refusal_is_a_bad_request(monkeypatch):
    def steps(agent):
        yield {"building": agent}
        yield {"link": "x"}
        raise AssertionError("asked for more than the link")
    monkeypatch.setattr(agents, "sign_in", steps)
    assert [*signin.sign_in("a")] == [{"building": "a"}, {"link": "x"}]

    def fails(agent):
        yield {"building": agent}
        raise agents.HookFailed("not built")
    monkeypatch.setattr(agents, "sign_in", fails)
    its = signin.sign_in("a")
    assert next(its) == {"building": "a"}
    with pytest.raises(ValueError, match="not built"):
        next(its)


@pytest.mark.parametrize("raised, answered", [(agents.NoSignIn("no sign-in under way: start it again"), errors.Conflict),
                                               (agents.HookFailed("agent 'b' has no sign-in"), ValueError)])
def test_a_refusal_is_a_conflict_or_a_bad_request(monkeypatch, raised, answered):
    def refuse(*_):
        raise raised
    monkeypatch.setattr(agents, "sign_in_code", refuse)
    with pytest.raises(answered, match=str(raised)):
        signin.sign_in_code("a", "c")
