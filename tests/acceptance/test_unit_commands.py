"""SVC-52: the sandbox's CI fails, naming the unit or the service and the file, if a file that the `ExecStart` command of a
systemd unit declared by a driver manifest (drivers/*/driver.json, ORC-76), or the command a service manifest (src/services/*/service.json, SVC-02)
declares, names is missing from the tree or is not executable there; and so for the user's job
executor's unit (JOB-03), which install.sh registers itself.

"The tree" is what git holds (`git ls-files -s`): a file executable only in one's working copy is not.
CI runs this file on every push (.github/workflows/tests.yml, the "Unit commands" job)."""
import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EXECUTOR, EXECUTOR_UNIT = "src/interfaces/driver/host/executor.py", "claude-sandbox-jobs.service"  # JOB-03: of no manifest


def tree() -> dict[str, str]:
    """Each file git holds, by its path from the repository's root: its mode (100755 executable)."""
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s"], capture_output=True, text=True, check=True)
    return {line.split("\t", 1)[1]: line.split()[0] for line in out.stdout.splitlines()}


def declared_units() -> list[tuple[str, str]]:
    """(the unit, or `the <name> service`, the file its command names, from the repository's root) of every manifest."""
    units = []
    for manifest in sorted(REPO.glob("src/services/*/service.json")):
        m = json.loads(manifest.read_text())
        if "command" in m:
            units.append((f"the {manifest.parent.name.replace('_', '-')} service", manifest.parent / m["command"].split()[0]))
    for manifest in sorted(REPO.glob("drivers/*/driver.json")):
        for u in json.loads(manifest.read_text()).get("units", []):
            units.append((u["name"], manifest.parent / u["command"].split()[0]))
    units.append((EXECUTOR_UNIT, REPO / EXECUTOR))
    return [(name, file.relative_to(REPO).as_posix()) for name, file in units]


UNITS = declared_units()


def test_SVC_52_the_manifests_declare_units():
    """SVC-52: the check has something to check: each service's command (SVC-02), and the drivers' units (ORC-76)."""
    names = {n for n, _ in UNITS}
    assert {f"the {n} service" for n in ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll")} <= names, names
    assert "claude-sandbox-orchestrator.service" in names, names


@pytest.mark.parametrize(("unit", "file"), UNITS, ids=[n for n, _ in UNITS])
def test_SVC_52_a_units_ExecStart_file_is_in_the_tree_and_executable(unit, file):
    """SVC-52: the file the unit's ExecStart command names is in the tree, as an executable file;
    the failure names the unit and the file."""
    mode = tree().get(file)
    assert mode is not None, f"SVC-52: {unit}: {file} is missing from the tree"
    assert mode == "100755", f"SVC-52: {unit}: {file} is not executable in the tree (mode {mode})"
