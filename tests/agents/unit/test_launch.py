"""What every agent's launch has in common: a chat runs its bridge instead of its terminal UI."""
import pytest
from support.harness import REPO


@pytest.mark.parametrize("agent", ["claude", "copilot"])
def test_a_chat_launches_the_agents_bridge_instead_of_its_tui(sb, agent):
    """AGENT_UI=chat (run.sh --chat): the bridge takes the agent's place, with the briefing, the
    run and the resume flag in its environment; the agent's own CLI is the SDK's to start."""
    out = sb.tmp / "node"
    sb.stub("node", f'printf "%s\\n" "$1" "$AGENT_PROMPT" "$RUN_ID" "$RESUME" >"{out}"\n')
    sb.stub("fake-agent", "exit 9\n")
    sb.sh("agent_run_stage launch", AGENT=agent, AGENT_UI="chat", AGENT_LAUNCH_CMD="fake-agent",
          AGENT_PROMPT="Context.", RUN_ID="0a1b2c", RESUME="1").ok()
    assert out.read_text().splitlines() == [f"{REPO}/agents/{agent}/chat.mjs", "Context.", "0a1b2c", "1"]
