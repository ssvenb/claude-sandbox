"""ORC-215: where the orchestrator plugin's briefing (agent-init.sh, ORC-114) or the `wait_sessions`
tool's description (its MCP server's tools/list) says what counts as a change, it names exactly what
ORC-97 and ORC-217 count (another status, a new question, the open pull request's CI on the
session's branch finishing as `ok` or `fail`, also with the same result as before) and states that
new events alone, CI turning `pending` alone, and a session's change to `working` or `starting` after
the orchestrator's own `send_message`, `answer_question` or `resume_session` to it do not count."""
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


def check(text):
    assert "status" in text and "question" in text and "ci" in text, text
    assert not re.search(r"\(new events,|new events, another status", text), text  # events no longer listed as a change
    assert re.search(r"new events alone", text) and re.search(r"(do|does|shall) not count", text), text
    # ORC-97: CI counts as it finishes, ok or fail, also as before; turning pending alone does not
    assert "`ok`" in text or " ok " in text or " ok," in text, text
    assert "fail" in text and "pending" in text, text
    assert re.search(r"same result|same as before|again", text), text
    assert re.search(r"pending[^.;]{0,40}(alone|not count)|(not|never)[^.;]{0,60}pending", text), text
    assert "another ci status" not in text, text  # every other CI status no longer counts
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


def test_ORC_215_the_briefing_points_to_read_session_for_a_sessions_messages():
    """ORC-215 (changed): new events alone are no change, so the briefing's `wait_sessions` entry points
    the orchestrator to `read_session` for a session's messages, such as its report of green CI."""
    points_to_read_session(briefing_on_wait())


def test_ORC_215_the_wait_sessions_description_points_to_read_session_for_a_sessions_messages():
    """ORC-215 (changed): the same in the `wait_sessions` tool's description."""
    points_to_read_session(description())
