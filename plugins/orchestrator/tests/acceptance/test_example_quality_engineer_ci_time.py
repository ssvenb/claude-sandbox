"""ORC-155, ORC-156: the example quality-engineer role watches how long the CI runs take."""
import json
from pathlib import Path

ROLE = Path(__file__).resolve().parents[4] / "examples/roles/quality-engineer.json"


def _briefing():
    return " ".join(json.loads(ROLE.read_text())["quality-engineer"]["briefing"].split()).lower()


def test_orc_155_checks_how_long_the_ci_runs_take():
    """ORC-155: check how long the CI runs take."""
    assert "check how long the ci runs take" in _briefing()


def test_orc_155_shortens_long_runs_by_parallelism():
    """ORC-155: shorten a long-running workflow or job by parallelism: a job matrix of groups of about equal run time, or parallel tests sharing no global state."""
    b = _briefing()
    assert "parallelism" in b
    assert "job matrix" in b
    assert "about equal run time" in b
    assert "share no global state" in b


def test_orc_155_keeps_the_same_tests_on_push_and_pull_request():
    """ORC-155: keep the same set of tests running on a push and on a pull request."""
    assert "keep the same set of tests running on a push and on a pull request" in _briefing()


def test_orc_156_ci_run_time_stays_its_responsibility_in_later_rounds():
    """ORC-156: watching CI run times stays its responsibility in the coding and review rounds after its acceptance tests."""
    b = _briefing()
    assert "how long the ci runs take stays your responsibility" in b
    assert "rounds of coding and review" in b


def test_orc_156_proposes_changes_to_its_user_before_making_them():
    """ORC-156: propose any change it wants to make in those rounds to its user before making it."""
    assert "propose it to your user before you make it" in _briefing()
