"""src/boot/briefing.md: the general briefing every agent starts with."""
from support.harness import REPO

# --- src/boot/briefing.md: the general briefing ----------------------------------------------

def test_general_briefing_states_the_testing_rules():
    brief = (REPO / "src/boot/briefing.md").read_text()
    for rule in ("must be covered by unit tests", "also be covered by integration tests",
                 "covered by a regression test", "an integration test if the bug only shows",
                 "Fix bugs test first", "run it against the unfixed code. It must fail",
                 "Green: fix the bug", "Refactor:"):
        assert rule in brief


def test_general_briefing_opens_the_prompt_file_ahead_of_the_plugins():
    """agent-setup.sh only runs in the image (tests/e2e boots it); check it reads the briefing
    from where the Dockerfile puts it, before any stage can append to the file."""
    setup = (REPO / "src/boot/agent-setup.sh").read_text()
    docker = (REPO / "Dockerfile").read_text()
    assert "COPY src/boot/briefing.md /usr/local/share/sandbox/briefing.md" in docker
    seed = 'cat /usr/local/share/sandbox/briefing.md >"$AGENT_PROMPT_FILE"'
    assert seed in setup and setup.index(seed) < setup.index("agent_run_stage agent-init")
