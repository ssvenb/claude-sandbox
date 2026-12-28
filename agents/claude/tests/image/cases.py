"""The agent in the real image, booted (tests/support/image.py): how it is started there; tests/e2e runs these with the image's own."""
TERMINAL, EFFORT = True, "CLAUDE_EFFORT"
TOOLS = ["claude", "playwright-mcp"]


def started(briefing: str) -> list[str]:
    """Its arguments for the run abc123 at the effort `high`."""
    return ["--dangerously-skip-permissions", "--session-id", "5a4db0c0-0000-4000-8000-000000abc123", "--effort", "high", "--model", "claude-opus-5-5",
            "--append-system-prompt", briefing]


def briefing(argv: list[str]) -> str:
    return argv[argv.index("--append-system-prompt") + 1] if "--append-system-prompt" in argv else ""


def told(role: str) -> str:
    return role
