"""ORC-215 (changed): where the orchestrator plugin's briefing (agent-init.sh, ORC-114) or the
`wait_sessions` tool's description (its MCP server's tools/list) says what counts as a change, it names
exactly what ORC-97 and ORC-217 count (another status, a new question) and states that new events alone,
a pull request's CI, and a session's change to `working` or `starting` after the orchestrator's own
`send_message`, `answer_question` or `resume_session` to it do not count; it points to `read_session`
for a session's messages once `wait_sessions` reports its status changed; and it says that a message of the
orchestrator's own triggers ends its open wait with an empty list (ORC-285)."""
import json
import os
import re
import subprocess
import sys

from support.harness import REPO

MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"


def fold(text):
    return " ".join(text.split()).lower()


def briefing_on_wait():
    """The briefing's entry on `wait_sessions` (from its bullet to the next tool's)."""
    text = (REPO / "plugins/orchestrator/agent-init.sh").read_text()
    at = text.index("- `wait_sessions`")
    end = text.find("\n- `", at + 1)
    return fold(text[at:end if end != -1 else None])


def description():
    done = subprocess.run([sys.executable, str(MCP)], input='{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}\n',
                          capture_output=True, text=True, timeout=20,
                          env={**os.environ, "SANDBOX_LIB": str(REPO / "src"), "DELEGATION_DIR": "/nonexistent"})
    tools = json.loads(done.stdout.splitlines()[0])["result"]["tools"]
    return fold(next(t["description"] for t in tools if t["name"] == "wait_sessions"))


def sentences(text):
    return [x for x in re.split(r"(?<=[.;])\s", text) if x.strip()]


def check(text):
    assert "status" in text and "question" in text, text
    assert not re.search(r"\(new events,|new events, another status", text), text  # events no longer listed as a change
    assert re.search(r"new events alone", text) and re.search(r"(do|does|shall) not count", text), text
    # ORC-97 (changed): a pull request's CI is no change at all, ok, fail or pending
    assert "`ok`" not in text and not re.search(r"\bok\b", text), f"ORC-215: CI turning `ok` is named as a change: {text}"
    assert "pending" not in text, f"ORC-215: CI turning `pending` is still named: {text}"
    assert not re.search(r"same result|same as before", text), f"ORC-215: CI's same result again is still named: {text}"
    assert any(re.search(r"\bci\b", x) and re.search(r"(do|does|shall) not count", x) for x in sentences(text)), \
        f"ORC-215: it does not say that a pull request's CI does not count: {text}"
    # ORC-217: the working/starting right after its own send_message, answer_question, resume_session
    assert "working" in text and "starting" in text, text
    for tool in ("send_message", "answer_question", "resume_session"):
        assert re.search(re.escape(tool) + r"[^.]*(do|does|shall) not count|(do|does|shall) not count[^.]*" + re.escape(tool),
                         text), (tool, text)


def test_ORC_215_the_briefing_names_what_counts_as_a_change_and_what_does_not():
    """ORC-215: the plugin's briefing."""
    check(briefing_on_wait())


def test_ORC_215_the_wait_sessions_description_names_what_counts_and_what_does_not():
    """ORC-215: the `wait_sessions` tool's description."""
    check(description())


def points_to_read_session(text):
    assert "new events alone" in text, text
    assert re.search(r"read_session", text), "it does not point to `read_session` for a session's messages"
    assert re.search(r"read_session[^.]*(message|report)|(message|report)[^.]*read_session", text), text
    # ORC-215 (changed): once `wait_sessions` reports the session's status changed
    assert any("read_session" in x and re.search(r"\bstatus\b[^.;]*\bchang", x) for x in sentences(text)), \
        f"ORC-215: it does not point to `read_session` once `wait_sessions` reports a session's status changed: {text}"


def test_ORC_215_the_briefing_points_to_read_session_for_a_sessions_messages():
    """ORC-215 (changed): new events alone are no change, so the briefing's `wait_sessions` entry points
    the orchestrator to `read_session` for a session's messages, such as its report of green CI, once
    `wait_sessions` reports that its status changed."""
    points_to_read_session(briefing_on_wait())


def test_ORC_215_the_wait_sessions_description_points_to_read_session_for_a_sessions_messages():
    """ORC-215 (changed): the same in the `wait_sessions` tool's description: `read_session` once
    `wait_sessions` reports a session's status changed."""
    points_to_read_session(description())


def ends_on_own_trigger(text):
    """ORC-215 (changed), ORC-285: a sentence that says a message of the orchestrator's own triggers ends
    its open wait with an empty list."""
    hit = [x for x in sentences(text)
           if re.search(r"\btriggers?\b", x) and re.search(r"\b(your|its|the orchestrator's) own\b", x)
           and re.search(r"\bend(s|ed)?\b[^.;]*\bwait|\bwait[^.;]*\bend(s|ed)?\b|\banswer(s|ed)? at once\b", x)
           and re.search(r"\bempty (list|\[\])|`?\[\]`?", x)]
    assert hit, "ORC-215: it does not say that a message of the orchestrator's own triggers ends its open wait " \
                f"with an empty list (ORC-285): {text}"


def test_ORC_215_ORC_285_the_briefing_says_a_message_of_its_own_triggers_ends_the_wait():
    """ORC-215 (changed): the briefing's `wait_sessions` entry says that a message of the orchestrator's
    own triggers ends its open wait with an empty list (ORC-285)."""
    ends_on_own_trigger(briefing_on_wait())


def test_ORC_215_ORC_285_the_wait_sessions_description_says_a_message_of_its_own_triggers_ends_the_wait():
    """ORC-215 (changed): the same in the `wait_sessions` tool's description."""
    ends_on_own_trigger(description())
