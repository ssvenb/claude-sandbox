"""SVC-52: the sandbox's CI fails, naming the container or the manifest and the file, if a file that the command of a container in the compose file's
template (src/broker/compose.yml, STK-02) or of a driver's manifest (drivers/*/driver.json, CMP-14) names, or the command a service manifest (src/services/*/service.json, SVC-02) declares, is missing from the tree or is not executable there.
A container of an image of its own names none of the sandbox's.

"The tree" is what git holds (`git ls-files -s`): a file executable only in one's working copy is not.
CI runs this file on every pull request that is not a draft (.github/workflows/tests.yml, the "Unit commands" job)."""
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
BESIDE = ("sweep", "jobs")  # STK-30: the containers of the sandbox's own images that are no service's and no driver's
# Of each driver's containers those that its manifest declares without an image of the driver's own, by their names: the program that each is started with, from the repository's root (CMP-14).
DRIVERS = {name: f.parent / its["command"][0] for f in sorted(REPO.glob("drivers/*/driver.json")) for name, its in json.loads(f.read_text()).get("containers", {}).items() if "image" not in its}


def tree() -> dict[str, str]:
    """Each file git holds, by its path from the repository's root: its mode (100755 executable)."""
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s"], capture_output=True, text=True, check=True)
    return {line.split("\t", 1)[1]: line.split()[0] for line in out.stdout.splitlines()}


def declared() -> list[tuple[str, str]]:
    """(`the <name> service's manifest` or `the container <name>`, a file its command names, from the repository's root) of every service manifest and of every container of the template whose command names a program of the sandbox's own code."""
    found = []
    for manifest in sorted(REPO.glob("src/services/*/service.json")):
        m = json.loads(manifest.read_text())
        if "command" in m:
            found.append((f"the {manifest.parent.name.replace('_', '-')} service's manifest", manifest.parent / m["command"].split()[0]))
    for name, its in yaml.safe_load((REPO / "src/broker/compose.yml").read_text())["services"].items():
        for word in (*(its.get("entrypoint") or []), *(its.get("command") or [])):
            if inside := re.fullmatch(r"/opt/claude-sandbox/([\w./-]+)", word):
                found.append((f"the container {name}", REPO / inside[1]))
    found += [(f"the container {name}", file) for name, file in DRIVERS.items()]
    return [(name, file.relative_to(REPO).as_posix()) for name, file in found]


DECLARED = declared()


def test_SVC_52_the_template_and_the_manifests_name_their_programs():
    """SVC-52: the check has something to check: each service's manifest (SVC-02) and container, and the containers of the sandbox's own images that are no service's (STK-30)."""
    names = {n for n, _ in DECLARED}
    services = ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll")
    wanted = {*(f"the {n} service's manifest" for n in services), *(f"the container {n}" for n in (*services, *BESIDE, *DRIVERS))}
    assert DRIVERS, "CMP-14: no driver has a container without an image of its own"
    assert wanted <= names, f"SVC-52: no program is named by {sorted(wanted - names)}"


@pytest.mark.parametrize(("what", "file"), DECLARED, ids=[n for n, _ in DECLARED])
def test_SVC_52_the_file_a_command_names_is_in_the_tree_and_executable(what, file):
    """SVC-52: the file that the command of the container or of the manifest names is in the tree, as an executable file;
    the failure names the container or the manifest, and the file."""
    mode = tree().get(file)
    assert mode is not None, f"SVC-52: {what}: {file} is missing from the tree"
    assert mode == "100755", f"SVC-52: {what}: {file} is not executable in the tree (mode {mode})"
