"""ORC-226: the orchestrator plugin's briefing (agent-init.sh) and the `send_message` tool's
description (its MCP server's tools/list) tell the agent to answer a session with an open question
(status `question`) with `answer_question`, not with `send_message`."""
import json
import os
import re
import subprocess
import sys

from support.harness import REPO

MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"


def fold(text):
    return " ".join(text.split()).lower()


def description(name):
    done = subprocess.run([sys.executable, str(MCP)], input='{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}\n',
                          capture_output=True, text=True, timeout=20,
                          env={**os.environ, "SANDBOX_LIB": str(REPO / "src"), "DELEGATION_DIR": "/nonexistent"})
    tools = json.loads(done.stdout.splitlines()[0])["result"]["tools"]
    return fold(next(t["description"] for t in tools if t["name"] == name))


def check(text):
    """A sentence on a session with an open question (or status `question`) that names
    answer_question and says send_message is not for it."""
    sentences = re.split(r"(?<=[.;])\s", text)
    hits = [s for s in sentences if ("open question" in s or "`question`" in s or "status question" in s)
            and "answer_question" in s]
    assert hits, f"ORC-226: no sentence sends a session with an open question to answer_question: {text}"
    assert any("send_message" in s and re.search(r"\bnot\b|never|refuse", s) for s in hits) or \
        re.search(r"send_message[^.]{0,120}(refuse|not)[^.]{0,80}(open question|`question`)", text), \
        f"ORC-226: it does not say send_message is not for a session with an open question: {text}"


def test_ORC_226_the_briefing_says_to_answer_an_open_question_with_answer_question():
    """ORC-226: the plugin's briefing."""
    check(fold((REPO / "plugins/orchestrator/agent-init.sh").read_text()))


def test_ORC_226_the_send_message_description_says_to_use_answer_question_for_an_open_question():
    """ORC-226: the `send_message` tool's description."""
    check(description("send_message"))
