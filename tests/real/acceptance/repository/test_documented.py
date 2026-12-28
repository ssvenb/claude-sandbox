"""What the sandbox is to document of its limits for its user (SECURITY.md › What the agent can reach): SEC-113; of who reaches what it publishes: SEC-130; of what of the environment file can be read elsewhere: INST-95; of who can act as the service accounts that the sandbox mints for: SEC-142."""
import re

import pytest

from support.harness import REPO


def said_together(texts: dict, *wanted: str) -> list[str]:
    """The texts that have a paragraph, or an item of a list, in which each of the patterns is found."""
    return [name for name, text in texts.items() for part in re.split(r"\n\s*\n|\n(?=[-*] )", text) if all(re.search(w, " ".join(part.split()), re.I) for w in wanted)]


ANYBODY = r"\b(local|other|every|any) (local )?users?\b"  # of the machine
# The root's README and each component's, in which what a user has to know of it lies (CMP-02).
README = {f.relative_to(REPO).as_posix(): f.read_text() for f in [REPO / "README.md", *(f for depth in ("*", "*/*", "*/*/*") for f in sorted(REPO.glob(f"{depth}/README.md")))]
          if f.relative_to(REPO).parts[0] in ("README.md", "plugins", "agents", "drivers", "web", "src")}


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
    """SEC-130: a README says, each in one paragraph or item: that every local user of the machine has the web UI by default, without a login; that with `--bind HOST` whoever reaches HOST has it, the agents' and the demos' containers among them, without a login; that with `--sign-in` whoever reaches the machine gets to the sign-in and no
    further; that every local user can connect to the sandbox service's port, which answers nothing without the key; and that Docker publishes a port past the rules of the host's own firewall, so that only the address keeps anybody out."""
    assert said_together(README, *wanted), f"SEC-130: the README has no paragraph on {what}: none with all of {wanted}"


def test_INST_95_that_a_proxys_password_can_be_read_in_the_sign_ins_container_is_documented():
    """INST-95: a README says that whoever may look at the definition of the sign-in's container, which takes root or the `docker` group, reads there a password that a proxy's address holds."""
    assert said_together(README, r"sign-in", r"\bprox(y|ies)", r"password", r"\broot\b", r"docker.{0,3} group"), "INST-95: the README does not say it"


@pytest.mark.parametrize("what, wanted", [
    ("who has read the credentials service's part of the volume", [r"\bsigning key\b", r"\bvolume\b", r"\bservice accounts?\b", r"\banywhere\b|\bany (place|machine)\b|\banother machine\b", r"\bkey set\b.*\breplace|\breplace.*\bkey set\b"]),
    ("that stopping or removing the sandbox ends nothing of it", [r"\bkey set\b", r"\bstop", r"\bremov", r"\bneither\b|\bnot\b|\bnor\b"]),
    ("what a run's plugins and agent can do", [r"\bsigned tokens?\b", r"\bplugins?\b", r"\bagent\b", r"\brun\b", r"\bhour\b|\buntil\b|\bend\b"]),
    ("what plugin code without a run can do", [r"\bplugins?\b", r"\bwithout a run\b", r"\b(every|all|each)\b", r"\btokens?\b"]),
    ("whom to ask first in an organisation", [r"\borgani[sz]ation", r"\bservice account", r"\bkeys?\b", r"\bask", r"\bbefore\b"]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_SEC_142_who_can_act_as_the_service_accounts_is_documented_in_the_README(what, wanted):
    """SEC-142: a README says, each in one paragraph or item: that whoever has read the credentials service's part of the stack's volume has the signing key and can act from any place as each service account that has let in a subject of the pool, until the key set at Google is replaced; that neither
    stopping nor removing the sandbox does that; what whoever has a run's signed tokens can, its plugins' and agent's code among them, and until when; that plugin code without a run has every entry's; and that who forbids keys of service accounts in an organisation is to be asked before the sandbox is registered. That the menu General
    says it too is the page's own test."""
    assert said_together(README, *wanted), f"SEC-142: no README has a paragraph on {what}: none with all of {wanted}"
