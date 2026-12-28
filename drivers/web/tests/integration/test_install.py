"""What install.sh makes of the driver's flags (driver.json), on a host of stand-ins (tests/support/installing.py): options of the stack, for as long as they are given."""
import os

import pytest
from support.harness import REPO
from support.installing import calls, host  # noqa: F401

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="needs a user that is not root")


def test_the_web_uis_flags_become_the_stacks_options_until_a_run_without_them(host):  # noqa: F811
    """INST-29, INST-30, INST-102, INST-109, INST-161, STK-34: and its image is built once, whatever they say."""
    done = host.run(REPO / "install.sh", "--yes", "--no-launchers", "--bind", "0.0.0.0", "--port", "9123")
    assert done.returncode == 0, done.stdout + done.stderr
    assert host.stack.options["web"] == {"address": "0.0.0.0", "port": 9123, "names": [], "demo_ports": True} and host.stack.options["flags"] == [["--bind", "0.0.0.0"], ["--port", "9123"]]
    assert sorted(b["args"]["tag"].partition(":")[0] for b in host.stack.built) == ["claude-sandbox-drivers", "claude-sandbox-runs", "claude-sandbox-services", "claude-sandbox-web-server"]
    again = host.run(REPO / "install.sh", "--yes", "--no-launchers")
    assert again.returncode == 0, again.stdout + again.stderr
    assert host.stack.options["web"] == {"address": "127.0.0.1", "port": 8787, "names": [], "demo_ports": False} and len(host.stack.built) == 4
    assert [ln.split(":")[0].strip() for ln in again.stdout.splitlines() if "give it again" in ln] == ["--bind 0.0.0.0", "--port 9123"]
    assert not host.user_units().exists() and calls(again, "systemctl --user") == []
