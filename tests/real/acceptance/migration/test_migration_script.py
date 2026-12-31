"""The migration script as a file, and what points to it (REQUIREMENTS.md › The migration script: MIG-21, MIG-22, MIG-25, MIG-27), over a host of stand-ins (installers.py). What it does, on a real machine that has the version before: test_migration.py, test_migration_clone.py."""
import os
import re
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.installers import changes, file_hosts
from real.acceptance.migration.before import SCRIPT, UNIT

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")


def product() -> dict:
    """{path: its text} of what is no test, no document, and nothing of lab/, research/ and CI."""
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    return {p: (REPO / p).read_text(errors="replace") for p in listed if (REPO / p).is_file() and not re.search(r"(^|/)(tests|spec)/|^(lab|research|examples|\.github)/|\.md$|(^|/)conftest\.py$", p)}


def test_MIG_21_there_is_one_script_at_the_root_whose_head_names_both_versions():
    """MIG-21: `migrate-to-0.1.py`, executable, the one migration script; its head names the version it migrates from, by the stack's unit and the template's version 11, and the one it migrates to, 0.1.0."""
    scripts = sorted(p.name for p in REPO.glob("migrate*"))
    assert scripts == [SCRIPT] and os.access(REPO / SCRIPT, os.X_OK), f"MIG-21: at the root there are {scripts}"
    head = (REPO / SCRIPT).read_text()[:3000]
    assert UNIT in head and re.search(r"\b11\b", head) and "0.1.0" in head, f"MIG-21: {head}"


def test_MIG_21_MIG_27_nothing_else_of_the_product_needs_the_script_or_goes_by_what_the_version_before_left():
    """MIG-21, MIG-27: no other file of the product's names the script but install-host.sh, which refuses and names it (MIG-22); none but these two names the stack's unit or what root's program put under /run, or looks for home copies in the agent service's directory by moving them."""
    code = product()
    names = {p for p, text in code.items() if SCRIPT in text or "migrate_to" in text or "migrate-to" in text} - {SCRIPT}
    assert names <= {"install-host.sh"}, f"MIG-27: the script is named in {sorted(names)}"
    left = {p for p, text in code.items() if UNIT in text or "/run/claude-sandbox-stack" in text} - {SCRIPT, "install-host.sh"}
    assert not left, f"MIG-21: what the version before left is named in {sorted(left)}"


def test_MIG_22_with_the_old_unit_there_install_host_stops_before_it_changes_anything(host):
    """MIG-22: the file `claude-sandbox-stack.service` is among the system's units: exit status 1, a message with `sudo DIR/migrate-to-0.1.py --user NAME`, DIR the checkout's absolute path; not even a package is installed. Without the file it goes on."""
    host.root()
    host.cache("2GB")
    host.without("jq")
    unit = host.units / UNIT
    unit.write_text("[Service]\nExecStart=/usr/bin/true\n")
    before = file_hosts(host)
    done = host.install_host()
    assert done.returncode == 1, f"MIG-22: exit status {done.returncode}\n{done.stdout}{done.stderr}"
    assert re.search(rf"❌ install-host\.sh: .*sudo {re.escape(str(REPO))}/{re.escape(SCRIPT)} --user svc\b", done.stderr, re.S), f"MIG-22: {done.stderr}"
    assert changes(done) == [] and file_hosts(host) == before, f"MIG-22: it changed something: {changes(done)}"
    unit.unlink()
    (host.stubs / "jq").symlink_to("/usr/bin/jq")
    assert (done := host.install_host()).returncode == 0, f"MIG-22: without the file: {done.stderr[-2000:]}"


def test_MIG_25_as_a_user_that_is_not_root_it_stops():
    """MIG-25: exit status 1 and a message that says root is needed; nothing is asked of Docker or systemd."""
    assert (REPO / SCRIPT).is_file(), "MIG-21: there is no script"
    done = subprocess.run([REPO / SCRIPT, "--user", Path.home().name], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60, cwd="/")
    assert done.returncode == 1 and "root" in done.stderr and "Traceback" not in done.stderr, f"MIG-25: exit status {done.returncode}: {done.stderr}"
