"""Acceptance test: REQUIREMENTS.md › Components, CMP-22: the orchestrator plugin's manifest says that it is built on the orchestrator driver (`builtOn`), so a
ready pull request that changes the driver runs the plugin's tests, and one that changes the plugin none of the driver's. Asked of .github/ci.py, as
the workflow asks it."""
import json
import subprocess
import sys

from support.harness import REPO

PLUGIN, DRIVER = "plugins/orchestrator", "drivers/orchestrator"


def runs(path) -> str:
    done = subprocess.run([sys.executable, "-I", ".github/ci.py", "pull"], cwd=REPO, input=path, capture_output=True, text=True, check=True)
    said = dict(line.split("=", 1) for line in done.stdout.splitlines())
    return " ".join([said["unit"], *(part["tests"] for part in json.loads(said["tests"]))])


def test_cmp_22_the_plugin_is_built_on_its_driver():
    assert json.loads((REPO / PLUGIN / "plugin.json").read_text()).get("builtOn") == DRIVER, "CMP-22: the manifest does not say it"
    after = runs(f"{DRIVER}/main.py")
    assert f"{DRIVER}/tests/unit" in after and f"{PLUGIN}/tests/unit" in after and f"{PLUGIN}/tests/acceptance" in after, after


def test_cmp_22_the_driver_is_not_built_on_the_plugin():
    after = runs(f"{PLUGIN}/plugin.py")
    assert f"{PLUGIN}/tests/unit" in after and DRIVER not in after, after
