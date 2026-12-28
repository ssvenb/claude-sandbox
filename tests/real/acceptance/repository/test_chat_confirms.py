"""SBX-44 (REQUIREMENTS.md › Services › The sandbox service; ARCHITECTURE.md, Which bridge confirms) of each agent's own chat bridge, agents/<name>/chat.mjs, over the stand-ins of their SDKs (support/agents.py): the service numbers the lines
of one alone that says in its hello that it confirms, so one that did not say so would lose prompts as before, and one that said so and did not confirm would get each again and again."""
import json
import shutil

import pytest

from support.harness import REPO

from acceptance.services import until

AGENTS = sorted(p.parent.name for p in (REPO / "agents").glob("*/chat.mjs"))
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
SCRIPT = {"claude": [{"type": "result", "subtype": "success", "result": "", "duration_ms": 1}]}


def test_there_are_bridges_to_check():
    assert {"claude", "copilot", "deepseek"} <= set(AGENTS), AGENTS


@pytest.mark.parametrize("agent", AGENTS)
def test_SBX_44_each_agents_bridge_confirms_what_it_takes_and_takes_a_line_once(bridge, tmp_path, agent):
    """SBX-44: its hello says `confirms`; a prompt sent twice under one number, as after a connection's end, is confirmed both times and reaches the agent's SDK once, the one after it too."""
    b = bridge(agent, tmp_path, SCRIPT.get(agent, []))
    try:
        said = b.until(lambda e: e["type"] == "hello")
        assert said == {"type": "hello", "agent": agent, "confirms": True}, f"SBX-44: {agent}: {said}"
        b.until(lambda e: e["type"] == "ready")
        first, second = {"type": "prompt", "text": "the first words", "n": 1}, {"type": "prompt", "text": "the second words", "n": 2}
        for command in (first, first, second):
            b.say(**command)
        got = []
        while len(got) < 3:
            got.append(b.until(lambda e: e["type"] == "got")["n"])
        assert got == [1, 1, 2], f"SBX-44: {agent}: {got}"
        b.say(type="interrupt", n=3)
        b.until(lambda e: e == {"type": "got", "n": 3})
        until(lambda: b.log.exists() and "the second words" in b.log.read_text(), 20)  # confirmed as it is taken, and handed to the SDK after that
        b.proc.stdin.close()
        b.proc.wait(20)
        calls = json.dumps(b.calls())
        assert (calls.count("the first words") >= 1, calls.count("the second words") >= 1) == (True, True), f"SBX-44: {agent}: {calls[-1500:]}"
        assert calls.count("the first words") == calls.count("the second words"), f"SBX-44: {agent} had one prompt twice: {calls[-1500:]}"
    finally:
        b.proc.kill()
