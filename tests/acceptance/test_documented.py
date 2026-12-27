"""What the sandbox is to document of its limits for its user (SECURITY.md › What the agent can reach): SEC-113; of who reaches what it publishes: SEC-130; of what of the environment file can be read elsewhere: INST-95; and of what it sees of the user's files: USR-22."""
import json
import re

import pytest

from support.harness import REPO


def said_together(texts: dict, *wanted: str) -> list[str]:
    """The texts that have a paragraph, or an item of a list, in which each of the patterns is found."""
    return [name for name, text in texts.items() for part in re.split(r"\n\s*\n|\n(?=[-*] )", text) if all(re.search(w, " ".join(part.split()), re.I) for w in wanted)]


ANYBODY = r"\b(local|other|every|any) (local )?users?\b"  # of the machine
README = {"README.md": (REPO / "README.md").read_text()}


def test_SEC_113_that_every_local_user_reaches_what_a_runs_containers_listen_on_is_documented():
    """SEC-113: the repository's README, or the manifest of the plugin whose container it is, says in one place that every local user of the machine can open connections to what an agent's
    container and a demo's listen on, at the container's own address; and VS Code's is nowhere said to be reached so, since it has no address that they reach (RTM-08)."""
    texts = {**README, **{name: (REPO / name).read_text() for name in ("plugins/dev-server/plugin.json", "plugins/vs-code/plugin.json")}}
    assert said_together(texts, ANYBODY, "container", "address", r"\bagent", r"\bdemo"), f"SEC-113: none of {sorted(texts)} documents that every local user can connect to what an agent's and a demo's container listen on"
    paragraphs = [" ".join(part.split()) for text in texts.values() for part in re.split(r"\n\s*\n", text)]
    stale = [s for part in paragraphs if re.search(ANYBODY, part, re.I) and "own address" in part for s in re.split(r"(?<=[.;:]) ", part) if "VS Code" in s and not re.search(r"\b(no|not|none|nobody|never|cannot|but)\b", s)]
    assert not stale, f"SEC-113: VS Code's container is said to be reached by every local user still: {stale}"


@pytest.mark.parametrize("what, wanted", [
    ("the web UI by default", [ANYBODY, r"\bweb UI\b", r"(without a|no) (login|sign-in)", r"127\.0\.0\.1|loopback|by default"]),
    ("the web UI with --bind", [r"--bind", r"\bwhoever|\bany(body|one)|\bevery(body|one)", r"\bagent", r"\bdemo", r"container", r"(without a|no) (login|sign-in)"]),
    ("the web UI with --sign-in", [r"--sign-in", r"\bwhoever|\bany(body|one)|\bevery(body|one)", r"no further|only as far as|not past|stops? at|nothing but the sign-in"]),
    ("the sandbox service's port", [ANYBODY, r"17810|sandbox service's port|port of the sandbox service", r"\bkey\b|\btoken\b"]),
    ("the host's own firewall", [r"\bufw\b|\bfirewall", r"\bDocker\b", r"\bport", r"\baddress"]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_SEC_130_who_can_reach_what_the_sandbox_publishes_is_documented(what, wanted):
    """SEC-130: the README says, each in one paragraph or item: that every local user of the machine has the web UI by default, without a login; that with `--bind HOST` whoever reaches HOST has it, the agents' and the demos' containers among them, without a login; that with `--sign-in` whoever reaches the machine gets to the sign-in and no
    further; that every local user can connect to the sandbox service's port, which answers nothing without the key; and that Docker publishes a port past the rules of the host's own firewall, so that only the address keeps anybody out."""
    assert said_together(README, *wanted), f"SEC-130: the README has no paragraph on {what}: none with all of {wanted}"


def test_INST_95_that_a_proxys_password_can_be_read_in_the_sign_ins_container_is_documented():
    """INST-95: the README says that whoever may look at the definition of the sign-in's container, which takes root or the `docker` group, reads there a password that a proxy's address holds."""
    assert said_together(README, r"sign-in", r"\bprox(y|ies)", r"password", r"\broot\b", r"docker.{0,3} group"), "INST-95: the README does not say it"


def test_USR_22_that_a_changed_claude_json_counts_from_the_next_start_of_the_stack_on_is_documented():
    """USR-22: the README, and the claude agent's description of its `mcp` setting, say of ~/.claude.json that what is put there counts from the next `./install.sh` or start of the stack on."""
    [setting] = [s for s in json.loads((REPO / "agents/claude/agent.json").read_text())["settings"] if s["key"] == "mcp"]
    parts = {"README.md": re.split(r"\n\s*\n", (REPO / "README.md").read_text()), "agents/claude/agent.json": [setting["description"]]}
    lacking = [name for name, texts in parts.items() if not [t for t in texts if ".claude.json" in t and "./install.sh" in t and re.search(r"\b(next|until|after|again|restart\w*)\b", t)]]
    assert not lacking, f"USR-22: not said in {lacking}"
