"""The plugin's fragment of the agent's managed policy (settings.json), merged into it as the container does (src/services/agent/container/merge-settings.py)."""
import json
import subprocess
import sys

from support.harness import REPO

MERGE = REPO / "src/services/agent/container/merge-settings.py"


def test_base_plus_a_plugins_fragment_installs_its_hook():
    out = subprocess.run([sys.executable, MERGE, REPO / "src/services/agent/container/settings-base.json", REPO / "plugins/agent-status/settings.json"],
                         capture_output=True, text=True, check=True).stdout
    [entry] = json.loads(out)["hooks"]["PreToolUse"]
    assert entry["matcher"] == "*"
    command = entry["hooks"][0]["command"]
    # The image installs plugins/ at /opt/plugins, so the hook must exist at the mapped path.
    assert command.startswith("/opt/plugins/")
    assert (REPO / "plugins" / command.removeprefix("/opt/plugins/")).is_file()
