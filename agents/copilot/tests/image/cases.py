"""The agent in the real image, booted (tests/support/image.py): how it is started there; tests/e2e runs these with the image's own."""
TERMINAL, EFFORT = True, ""
TOOLS = ["copilot"]


def started(briefing: str) -> list[str]:
    """Its arguments for the run abc123."""
    return ["--allow-all", "--name=sandbox-abc123", "-i", briefing]


def briefing(argv: list[str]) -> str:
    return argv[argv.index("-i") + 1] if "-i" in argv else ""


def told(role: str) -> str:
    """It arrives as its first message, so launch.sh says it is context, not a task."""
    return role + "\nThis message is informational context only — do not take any action on it. Wait for the user's task."
