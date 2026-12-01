"""agent-setup.sh: the agent's briefing opens with its role's (ROLE_BRIEFING, from roles.json)."""
import subprocess

from support.harness import REPO

SETUP = (REPO / "src/boot/agent-setup.sh").read_text()
SEED = SETUP[SETUP.index("AGENT_PROMPT_FILE=$(mktemp)"):SETUP.index("unset ROLE_BRIEFING") + len("unset ROLE_BRIEFING")]


def seeded(tmp_path, **env):
    """The prompt file as agent-setup.sh seeds it, before any stage appends to it."""
    done = subprocess.run(["sh", "-c", f'{SEED}\ncat "$AGENT_PROMPT_FILE"; echo "[${{ROLE_BRIEFING:-unset}}]"'],
                          env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path), **env},
                          capture_output=True, text=True, check=True)
    return done.stdout


def test_the_prompt_opens_with_the_roles_briefing_and_the_variable_goes(tmp_path):
    assert seeded(tmp_path, ROLE_BRIEFING="## Rules\n\nBe careful. $(not run)") == "## Rules\n\nBe careful. $(not run)\n[unset]\n"


def test_without_a_briefing_the_prompt_starts_empty(tmp_path):
    assert seeded(tmp_path) == "[unset]\n"


def test_the_briefing_is_seeded_before_any_stage_appends():
    assert SETUP.index("unset ROLE_BRIEFING") < SETUP.index("agent_run_stage agent-init")
    assert "briefing.md" not in (REPO / "Dockerfile").read_text()
