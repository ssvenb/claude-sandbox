"""ORC-154: the example orchestrator role waits for its sessions' results before it ends its turn."""
import json
from pathlib import Path

LEAD = Path(__file__).resolve().parents[4] / "examples/roles/lead.json"


def _briefing():
    return " ".join(json.loads(LEAD.read_text())["lead"]["briefing"].split()).lower()


def test_orc_154_the_example_lead_waits_for_the_result_of_each_session_it_started():
    """ORC-154: wait for the result of each session it started."""
    assert "wait for the result of each session you started" in _briefing()


def test_orc_154_the_example_lead_ends_its_turn_only_when_no_session_works_or_it_waits_for_the_user():
    """ORC-154: end the turn only when none of its sessions is still working or when it waits for the user's answer."""
    briefing = _briefing()
    assert "end your turn only when none of your sessions is still working" in briefing
    assert "or when you wait for an answer from the user" in briefing


def test_orc_154_the_example_lead_does_not_wait_for_an_approval_it_may_give_itself():
    """ORC-154: do not wait for an approval from the user that it may give itself."""
    assert "do not wait for an approval from the user that you may give yourself" in _briefing()
