"""The stand-in plugins, agents and driver of tests/stubs/ (README.md there), by what the tests call them, and which of them a component's tests have."""
import atexit
import json
import shutil
import tempfile
from functools import cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STUBS = REPO / "tests/stubs"
PLUGINS, AGENTS, DRIVERS = STUBS / "plugins", STUBS / "agents", STUBS / "drivers"
A_PLUGIN, A_PROVIDER, ANOTHER_PLUGIN = "a-plugin", "a-token-provider", "another-plugin"
AN_AGENT, ANOTHER_AGENT, A_DRIVER, A_PUBLISHED_DRIVER = "an-agent", "another-agent", "a-driver", "a-published-driver"


@cache
def beside(component: str) -> tuple[Path, Path]:
    """The plugins and the agents that a component's own tests find in place of the checkout's (CMP-12): the stand-ins and, of a plugin or an agent, itself."""
    kind, _, name = component.partition("/")
    if kind not in ("plugins", "agents"):
        return PLUGINS, AGENTS
    made = Path(tempfile.mkdtemp(prefix="beside-", dir="/tmp"))
    atexit.register(shutil.rmtree, made, True)
    for one in [*(PLUGINS if kind == "plugins" else AGENTS).iterdir(), REPO / component]:
        (made / one.name).symlink_to(one)
    return (made, AGENTS) if kind == "plugins" else (PLUGINS, made)


def component_of(test: Path) -> str | None:
    """The component whose unit or integration tests a test file is among; None for its acceptance tests, which take the checkout as it is, for the root's, and for the
    examples', which set the real plugins, agents and drivers up together and are built on them all (CMP-22)."""
    try:
        parts = Path(test).resolve().relative_to(REPO).parts
    except ValueError:
        return None
    if parts[0] in ("tests", "examples") or "tests" not in parts or "acceptance" in parts:
        return None
    return "/".join(parts[:parts.index("tests")])


def default_agent() -> str:
    """The agent of a run whose group names none, as the sandbox itself has it."""
    kernel = json.loads((REPO / "src/interfaces/driver/host/kernel.json").read_text())
    return next(s["default"] for s in kernel["settings"] if s["key"] == "agent")


def pages_driver() -> Path | None:
    """The directory of the driver that hands out the pages (`pages` in its manifest); None in a copy of the repository without it (CMP-12)."""
    return next((d.parent for d in sorted((REPO / "drivers").glob("*/driver.json")) if json.loads(d.read_text()).get("pages")), None)
