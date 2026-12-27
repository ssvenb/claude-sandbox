"""What the sandbox is to document of its limits for its user (SECURITY.md › What the agent can reach): SEC-113; and of what it sees of the user's files: USR-22."""
import json
import re

from support.harness import REPO


def test_SEC_113_that_every_local_user_reaches_what_a_runs_containers_listen_on_is_documented():
    """SEC-113: the repository's README, or the manifest of the plugin whose container it is, says in one place that every local user of the machine can open connections to what an agent's
    container, a demo's and VS Code's listen on, at the container's own address."""
    texts = {str(p.relative_to(REPO)): p.read_text() for p in (REPO / "README.md", REPO / "plugins/dev-server/plugin.json", REPO / "plugins/vs-code/plugin.json")}
    who = r"\b(local|other|every|any) (local )?users?\b"
    found = [name for name, text in texts.items() for part in re.split(r"\n\s*\n", text)
             if re.search(who, part, re.I) and "container" in part and "address" in part and all(re.search(w, part, re.I) for w in (r"\bagent", r"\bdemo", r"VS Code"))]
    assert found, f"SEC-113: none of {sorted(texts)} documents that every local user can connect to what a run's containers listen on"


def test_USR_22_that_a_changed_claude_json_counts_from_the_next_start_of_the_stack_on_is_documented():
    """USR-22: the README, and the claude agent's description of its `mcp` setting, say of ~/.claude.json that what is put there counts from the next `./install.sh` or start of the stack on."""
    [setting] = [s for s in json.loads((REPO / "agents/claude/agent.json").read_text())["settings"] if s["key"] == "mcp"]
    parts = {"README.md": re.split(r"\n\s*\n", (REPO / "README.md").read_text()), "agents/claude/agent.json": [setting["description"]]}
    lacking = [name for name, texts in parts.items() if not [t for t in texts if ".claude.json" in t and "./install.sh" in t and re.search(r"\b(next|until|after|again|restart\w*)\b", t)]]
    assert not lacking, f"USR-22: not said in {lacking}"
