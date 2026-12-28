"""No systemd unit of the user's (REQUIREMENTS.md › Installation and running: INST-57, INST-158; › Services: STK-30; › Plugins › orchestrator: ORC-76): the drivers' containers are the compose file's to give, and their manifests declare no unit.
Through the manifests, and what install.sh leaves and asks of systemd over the host of stand-ins (installers.py). On a real systemd: test_stack_web.py, test_stack_orchestrator.py."""
import json
import os

import pytest
from support.harness import REPO

from acceptance.installers import calls

MANIFESTS = sorted(REPO.glob("drivers/*/driver.json"))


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
