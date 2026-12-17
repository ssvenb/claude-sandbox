"""ORC-215: where the orchestrator plugin's briefing (agent-init.sh, ORC-114) or the `wait_sessions`
tool's description (its MCP server's tools/list) says what counts as a change, it names exactly what
ORC-97 counts (another status, a new question, another CI status of the open pull request on the
session's branch) and states that new events alone do not count."""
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
    assert re.search(r"new events alone (do|does|shall) not count", text), text


def test_ORC_215_the_briefing_names_what_counts_as_a_change_and_not_new_events_alone():
    """ORC-215: the plugin's briefing."""
    check(briefing_on_wait())


def test_ORC_215_the_wait_sessions_description_names_what_counts_and_not_new_events_alone():
    """ORC-215: the `wait_sessions` tool's description."""
    check(description())
