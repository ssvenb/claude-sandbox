"""drivers/web/domain/signin.py: the agent's hooks are the driver interface's to ask for
(src/interfaces/tests/unit/test_driver_agents.py); what comes of them, as the server answers it."""
import pytest
from domain import errors, signin

from interfaces.driver.host import agents


def test_each_hook_is_the_driver_interfaces(monkeypatch):
    asked = []
    for name in ("signed_in", "sign_in", "sign_in_code", "suggest"):
        monkeypatch.setattr(agents, name, lambda *args, name=name: asked.append((name, args)) or name)
    assert (signin.signed_in("a"), signin.sign_in("a"), signin.sign_in_code("a", "c"), signin.suggestions("a")) == (
        "signed_in", "sign_in", "sign_in_code", "suggest")
    assert asked == [("signed_in", ("a",)), ("sign_in", ("a",)), ("sign_in_code", ("a", "c")), ("suggest", ("a",))]


@pytest.mark.parametrize("raised, answered", [(agents.NoSignIn("no sign-in under way: start it again"), errors.Conflict),
                                               (agents.HookFailed("agent 'b' has no sign-in"), ValueError)])
def test_a_refusal_is_a_conflict_or_a_bad_request(monkeypatch, raised, answered):
    def refuse(*_):
        raise raised
    monkeypatch.setattr(agents, "sign_in_code", refuse)
    with pytest.raises(answered, match=str(raised)):
        signin.sign_in_code("a", "c")
