"""The `kvm` command by itself (REQUIREMENTS.md › Plugins › virtualization: VIRT-19, VIRT-30), as a process in the agent's container has it: the name `virtualization`, at which the plugin's broker serves the agent (SBX-39), here an address where nobody answers, and the broker's secret in the directory that SANDBOX_HANDED
names. With a broker: tests/real/acceptance/stack/test_stack_kvm.py."""
import os
import re
import subprocess
import sys

import pytest

from support.harness import REPO

from acceptance.plugin_containers import names_env

KVM = REPO / "plugins/virtualization/bin/kvm"
NOWHERE = "127.0.0.2"  # where nothing listens


@pytest.fixture
def kvm(tmp_path):
    (tmp_path / "plugin-virtualization").write_text("0" * 64 + "\n")

    def run(*args):
        env = names_env({**os.environ, "SANDBOX_HANDED": str(tmp_path), "HOME": str(tmp_path)}, virtualization=NOWHERE)
        return subprocess.run([sys.executable, str(KVM), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=60)
    return run


@pytest.mark.parametrize("args", [("up",), ("down",), ("status",)], ids=" ".join)
def test_VIRT_30_without_the_broker_it_exits_1_naming_the_address_and_what_brings_another(kvm, args):
    """VIRT-30: nobody answers at the broker's address: each command exits 1 with an error message that names the address, `<name>:<port>`, and says that a new or a resumed session of the run starts another broker."""
    done = kvm(*args)
    said = done.stderr
    assert done.returncode == 1 and "Traceback" not in said, f"VIRT-30: exit status {done.returncode}: {said}"
    assert re.search(r"\bvirtualization:\d+\b", said), f"VIRT-30: it does not name the address: {said}"
    assert re.search(r"\bresumed?\b", said) and re.search(r"\bnew\b", said) and "session" in said, f"VIRT-30: it does not say what starts another broker: {said}"


@pytest.mark.parametrize("args", [(), ("start",), ("up", "--sha256", "0" * 64), ("up", "--image")], ids=lambda a: " ".join(a) or "nothing")
def test_VIRT_19_what_is_none_of_its_commands_is_an_error_that_says_which_there_are(kvm, args):
    """VIRT-19: no command, one there is not, a checksum without an image, and `--image` without one: an exit status other than 0 before anybody is asked, and the commands there are."""
    done = kvm(*args)
    said = done.stdout + done.stderr
    assert done.returncode not in (0, -9) and "Traceback" not in said, f"VIRT-19: {args}: {done.returncode}: {said}"
    assert "up" in said and not re.search(r"\bvirtualization:\d+\b", said), f"VIRT-19: {args}: {said}"
