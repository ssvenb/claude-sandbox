"""Acceptance: REQUIREMENTS.md › Services › The sandbox service, SBX-17 as the web UI server uses it: what a
project's agent last offered (its model, effort and commands) is kept by the sandbox service, which the server asks,
and shown in the project's next chat while its sandbox starts, after a restart of the daemon too.

The server is this process's (tests/support's `chat`), a chat on the stand-in run.sh; the sandbox service answers in a
HOME of its own, which is the server's too, and is asked as the driver (`records`, src/services/tests/acceptance's
test_run_records.py has its wire)."""
import json
import stat

from acceptance.services import SANDBOX, STATE, ask, at_an_address, until
from domain import state


def kept(home) -> dict:
    """The record `offers` as the sandbox service answers the driver."""
    said = ask(home, "records", {"op": "record.get", "args": {"collection": "offers", "key": ["offers"]}}, name=SANDBOX[1])
    assert set(said) == {"ok"}, f"SBX-17: records(record.get) of the offers answered {said}"
    return (said["ok"] or {}).get("value") or {}


def test_SBX_17_what_a_projects_agent_offers_is_a_record_of_the_sandbox_service_and_its_next_chat_shows_it(chat, monkeypatch, executing):
    """SBX-17, SVC-10: a chat's agent says it is ready, on its model: the sandbox service's record `offers` has that
    model for the project, in sessions/offers.json (0600), which no other process wrote; the project's next chat has it
    before its own agent is ready."""
    at_an_address(SANDBOX[0])
    home = chat.daemon.home
    monkeypatch.setenv("HOME", str(home))
    executing()
    first = chat()
    model = chat.until(first, lambda r: r.ready).info["model"]
    project = first.project
    assert until(lambda: kept(home).get(project, {}).get("model") == model, 20), f"SBX-17: the offers kept: {kept(home)}"
    file = home / STATE / "sessions/offers.json"
    assert json.loads(file.read_text())[project]["model"] == model
    assert stat.S_IMODE(file.stat().st_mode) == 0o600, f"SEC-93: {oct(stat.S_IMODE(file.stat().st_mode))}"
    monkeypatch.setenv("STUB_BOOT", "30")  # the next one's agent is not ready for a while
    second = chat()
    with state.lock:
        assert not second.ready and second.info.get("model") == model, f"SBX-17: the next chat shows {second.info}"
