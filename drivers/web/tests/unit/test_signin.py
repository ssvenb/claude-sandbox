"""drivers/web/domain/signin.py: the agent's hooks are the driver interface's to run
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


def test_the_server_runs_the_hooks_of_the_agents_the_interface_finds(signing_agent, tmp_path, monkeypatch):
    """Integration: the real interface, with the agents a test put where it looks (AGENT_ROOT)."""
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(agents, "_signing_in", {})
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    with pytest.raises(ValueError, match="Bad code"):
        signin.sign_in_code("a", "bad")
    with pytest.raises(errors.Conflict, match="no sign-in under way"):
        signin.sign_in_code("a", "good")
