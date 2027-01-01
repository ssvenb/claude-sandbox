"""plugins/gcp-vm/install.sh: a sandbox with the plugin has ssh, for `ssh gcp`, and `gcp` on its PATH."""
import subprocess

import pytest
from support.harness import REPO


@pytest.mark.parametrize("has_ssh", [False, True])
def test_install_builds_in_ssh_unless_the_image_has_it_and_links_vm(tmp_path, has_ssh):
    log = tmp_path / "log"
    stubs = ["apt-get", "ln", "rm"] + (["ssh"] if has_ssh else [])
    for name in stubs:
        (tmp_path / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n')
        (tmp_path / name).chmod(0o755)
    done = subprocess.run(["/bin/sh", str(REPO / "plugins/gcp-vm/install.sh")], env={"PATH": str(tmp_path)},
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    calls = log.read_text().splitlines()
    assert calls[0] == "ln -sf /opt/plugins/gcp-vm/bin/gcp /usr/local/bin/gcp"
    installed = "apt-get install -y --no-install-recommends openssh-client" in calls
    assert installed is not has_ssh
