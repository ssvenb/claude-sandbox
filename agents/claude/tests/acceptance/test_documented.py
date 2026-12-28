"""What the claude agent is to say of its limits for its user (REQUIREMENTS.md of step 5.7, until step 6.2: USR-22)."""
import json
import re

from support.harness import REPO

AGENT = REPO / "agents/claude"


def test_USR_22_that_a_changed_claude_json_counts_from_the_next_start_of_the_stack_on_is_documented():
    """USR-22: the README, the agent's own (CMP-02), and the description of its `mcp` setting say of ~/.claude.json that what is put there counts from the next `./install.sh` or start of the stack on."""
    [setting] = [s for s in json.loads((AGENT / "agent.json").read_text())["settings"] if s["key"] == "mcp"]
    parts = {"README.md": re.split(r"\n\s*\n|\n(?=[-*|] ?)", (AGENT / "README.md").read_text()), "agent.json": [setting["description"]]}
    lacking = [name for name, texts in parts.items() if not [t for t in texts if ".claude.json" in t and "./install.sh" in t and re.search(r"\b(next|until|after|again|restart\w*)\b", t)]]
    assert not lacking, f"USR-22: not said in {lacking}"
