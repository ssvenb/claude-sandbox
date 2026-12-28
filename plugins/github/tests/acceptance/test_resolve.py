"""Acceptance test of REQUIREMENTS.md's Web UI › Dashboard: plugin-provided project content (WEB-45): the
first message an issue's Resolve starts a session with, as the project's view (the github plugin's
issues, composed by the polling service) hands it to the page."""
import re

POLL = {"a-github-provider": {"groupTokens": [{"kind": "github-app", "auth": "coder"}]}}


def test_WEB_45_resolve_tells_the_agent_to_read_the_issue_with_its_comments_ask_then_fix_and_close_it(sb, github, viewed):
    """WEB-45: Resolve's task names the issue and tells the agent to read it with its comments
    (`gh issue view <n> --comments`), to ask the user about each open question or decision before
    changing anything, then to fix it with tests, push and open a pull request that closes it
    (`Closes #<n>`)."""
    sb.config({"repo": "https://github.com/o/r", "plugins": {"github": {"enabled": True}, **POLL}})
    github.issues = [{"number": 7, "title": "A bug", "url": "https://github.com/o/r/issues/7"}]
    said = viewed()
    assert said["lists"], f"no issues listed (the view's token is the group's groupTokens', TOK-56): {said['notes']}"
    assert len(said["lists"][0]["items"]) == 1, said
    [issue] = said["lists"][0]["items"]
    start = issue["start"]
    assert start["label"] == "Resolve"
    task = start["task"]
    assert "#7" in task and "A bug" in task
    assert "gh issue view 7 --comments" in task
    ask, fix = re.search(r"\bask\b", task, re.I), re.search(r"\bfix\b", task, re.I)
    assert ask and fix and ask.start() < fix.start(), "it asks about open questions before it fixes anything"
    assert re.search(r"open questions? or decisions?", task, re.I)
    assert re.search(r"\btests?\b", task, re.I) and re.search(r"\bpush\b", task, re.I)
    assert re.search(r"pull request", task, re.I) and "Closes #7" in task
