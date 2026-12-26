"""Acceptance tests of a start that comes to nothing, through the web UI server's HTTP API (REQUIREMENTS.md › Services › A run's plan and the user's own files, USR-02; stage 5, step 5.4): the server asks the sandbox
service, which has the user's executor work the run's plan out, and hands on the message of whatever stands in its way. The server, the services and the user's executor are processes of a HOME of the test's (tests/support's `ui`)."""
import json

import pytest

from acceptance.services import needs_services


@pytest.mark.parametrize("wrong, named", [("the group's agent profile", ["nobodys-profile"]), ("the project's file", ["'proj'", "repo"])])
def test_USR_02_a_run_there_can_be_no_plan_of_is_refused_saying_why_and_is_no_session_of_the_list(ui, wrong, named):
    """USR-02: the settings name an agent profile that is none, or the project names a git URL that is none: the server answers the start with an error that names it, and lists no session."""
    needs_services()
    settings = ui.tmp / ".config/claude-sandbox"
    if wrong == "the project's file":
        (settings / "projects/proj.json").write_text(json.dumps({"group": "work", "repo": "nobodys-repo"}))
    else:
        (settings / "groups/work.json").write_text(json.dumps({"agentProfile": "nobodys-profile"}))
    said = ui("/api/sessions", json.dumps({"project": "proj", "kind": "run"}).encode())
    answer = json.load(said)
    assert said.status >= 400 and all(word in answer.get("error", "") for word in named), f"USR-02: the start is answered {said.status}: {answer}"
    assert json.load(ui("/api/state"))["sessions"] == [], "USR-02: a start that was refused is a session of the list"
