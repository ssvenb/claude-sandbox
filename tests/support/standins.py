"""The stand-in plugins, agents and driver of tests/stubs/ (README.md there), by what the tests call them."""
from pathlib import Path

STUBS = Path(__file__).resolve().parents[1] / "stubs"
PLUGINS, AGENTS, DRIVERS = STUBS / "plugins", STUBS / "agents", STUBS / "drivers"
A_PLUGIN, A_PROVIDER, ANOTHER_PLUGIN = "a-plugin", "a-token-provider", "another-plugin"
AN_AGENT, ANOTHER_AGENT, A_DRIVER = "an-agent", "another-agent", "a-driver"
