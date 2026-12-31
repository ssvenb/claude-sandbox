"""No systemd unit of the user's (REQUIREMENTS.md › Installation and running: INST-57, INST-158; › Services: STK-30; › Plugins › orchestrator: ORC-76): the drivers' containers are the compose file's to give, and their manifests declare no unit; and the product's code knows no unit but the Docker broker's two.
Through the manifests and the code's files, and what install.sh leaves and asks of systemd over the host of stand-ins (installers.py). On a real systemd, every unit there is: test_stack.py, test_stack_archive.py, test_stack_update.py; after a migration: ../migration/."""
import json
import os
import re
import subprocess

import pytest
from support.harness import REPO

from acceptance.installers import calls

MANIFESTS = sorted(REPO.glob("drivers/*/driver.json"))
ROOTS = {"claude-sandbox-broker.service", "claude-sandbox-broker.socket"}  # the Docker broker's two, and no other (INST-158)
BEFORE = "claude-sandbox-stack.service"  # what the version before had, which its migration script and install-host.sh's refusal alone name (MIG-21, MIG-22)
A_UNIT = r"claude-sandbox-[^\s\"'`/]*\.(?:service|socket|timer|path|target)\b"
OF_THE_USERS = {
    "the user's systemd": r"\b(?:systemctl|systemd-run|journalctl)\b[^#\n]*--user\b|\bsystemd/user\b|\buser@[^\s\"']*\.service\b|\bWantedBy=default\.target\b",
    "a timer": r"\[Timer\]|\bOn(?:Calendar|BootSec|StartupSec|ActiveSec|UnitActiveSec|UnitInactiveSec)\b|\btimers\.target\b",
    "lingering": r"\bloginctl\b|\blinger(?:ing)?\b|-linger\b"}


def product() -> dict:
    """{path: its text} of the product's code: no test, no document, nothing of lab/, research/, the examples and CI."""
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    ours = [p for p in listed if re.search(r"\.(py|sh|mjs|js|ts|tsx|ya?ml|json|service|socket|timer)$|(^|/)Dockerfile[^/]*$", p)
            and not re.search(r"(^|/)(tests|spec)/|^(lab|research|examples|\.github)/|(^|/)package-lock\.json$|^conftest\.py$", p) and (REPO / p).is_file()]
    return {p: (REPO / p).read_text(errors="replace") for p in ours}


def test_INST_158_the_products_code_knows_no_unit_but_the_brokers_two_no_timer_and_no_lingering():
    """INST-158, MIG-21: no line of the product's code installs, enables or relies on a systemd user unit, a timer or lingering: none speaks to the user's systemd or names its directory, none names a unit of the sandbox's but the Docker broker's service and socket, and there is no unit's file but of these two. The unit that the version before had for the stack
    is named by no line but the migration script's and those of install-host.sh that refuse while it is there (MIG-22): none of them installs, enables or starts it."""
    code, wrong = product(), []
    assert {unit for text in code.values() for unit in re.findall(A_UNIT, text)} >= ROOTS, "the check itself: root's units are not found in the code"
    for path, text in code.items():
        if re.fullmatch(r"migrate-to-[\d.]+\.py", path):
            continue
        if path.endswith((".service", ".socket", ".timer")) and path.rpartition("/")[2] not in ROOTS:
            wrong.append(f"{path}: a unit's file")
        for n, line in enumerate(text.splitlines(), 1):
            found = [what for what, pattern in OF_THE_USERS.items() if re.search(pattern, line)] + [unit for unit in re.findall(A_UNIT, line) if unit not in ROOTS and not (unit == BEFORE and path == "install-host.sh" and not re.search(r"\bsystemctl\b|\bwrite_if_changed\b", line))]
            if found:
                wrong.append(f"{path}:{n}: {', '.join(found)}: {line.strip()[:140]}")
    assert not wrong, "INST-158:\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("manifest", MANIFESTS, ids=lambda m: m.parent.name)
def test_INST_57_INST_158_ORC_76_a_drivers_manifest_declares_no_unit(manifest):
    """INST-57, INST-158, ORC-76: neither a unit nor a flag that would change one's command."""
    declared = json.loads(manifest.read_text())
    assert not declared.get("units") and not [f["name"] for f in declared.get("flags", []) if "unitArgs" in f], f"INST-158: {manifest.relative_to(REPO)}: {declared}"


@pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
def test_INST_158_STK_30_install_sh_registers_no_unit_of_the_orchestrator_drivers_and_asks_systemd_for_none(host):
    """INST-158, STK-30, ORC-76: with this repository's own orchestrator driver, the web driver skipped: no file of a unit, no unit enabled, started or restarted."""
    host.session()
    done = host.install("--skip", "web")
    assert done.returncode == 0, done.stdout + done.stderr
    there = [p.name for p in host.user_units().rglob("*")] if host.user_units().exists() else []
    called = calls(done, *(f"systemctl --user {what}" for what in ("enable", "start", "restart", "daemon-reload")))
    assert not there and not called, f"INST-158: {there} {called}"
