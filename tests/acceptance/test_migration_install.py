"""install.sh refuses an installation of the version before that was not migrated, and holds nothing that migrates one (REQUIREMENTS.md › Installation and running › The migration script: MIG-01, MIG-03), over a host of stand-ins (installers.py, stack_stub.py). What moves it over: test_migration.py."""
import os

import pytest

from acceptance.installers import ME, calls, changes, drivers, tree
from acceptance.migrating import SANDBOX_UNIT, SERVICES, SWEEP, names_the_script

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
OF_BEFORE = "[Service]\nExecStart=/of/the/version/before\n"


def with_units(host, *units: str, dangling: bool = False):
    folder = host.user_units()
    folder.mkdir(parents=True, exist_ok=True)
    for unit in units:
        if dangling:
            (folder / unit).symlink_to("/of/the/version/before")
        else:
            (folder / unit).write_text(OF_BEFORE)
        (folder / "default.target.wants").mkdir(exist_ok=True)
        (folder / "default.target.wants" / unit).symlink_to(folder / unit)
    return folder


@pytest.mark.parametrize("unit", ["a file", "a link that leads nowhere"])
def test_MIG_03_with_the_old_sandbox_services_unit_it_stops_and_names_the_script_before_it_changes_anything(host, unit):
    """MIG-03: `claude-sandbox-sandbox.service` is among the user's units: exit status 1 and a message with `sudo DIR/migrate-to-stack.py --user NAME`, before anything is changed: the home is as it was, no environment made, no image built, no unit touched, no driver's hook run. Run again, the same; with the unit gone it goes on."""
    host.session()
    root = drivers(host)
    folder = with_units(host, *SERVICES, dangling=unit != "a file")
    before = tree(host.home)
    for _ in range(2):
        host.stack.asked.clear()
        done = host.install(root=root)
        assert done.returncode == 1 and names_the_script(done.stderr, root, ME) and "❌ install.sh: " in done.stderr, f"MIG-03: exit status {done.returncode}:\n{done.stdout[-1000:]}{done.stderr[-2000:]}"
        assert tree(host.home) == before, "MIG-03: something in the home is another"
        assert changes(done) == [] and calls(done, "hook", "uv sync", "curl") == [], f"MIG-03: {done.log}"
        assert host.stack.ops() == [], f"MIG-03: the broker was asked for {host.stack.ops()}"
    for there in (folder / SANDBOX_UNIT, folder / "default.target.wants" / SANDBOX_UNIT):
        there.unlink()
    done = host.install(root=root)
    assert done.returncode == 0 and "stack.up" in host.stack.ops(), f"MIG-03: without that unit: exit status {done.returncode}:\n{done.stderr[-2000:]}"


def test_MIG_03_help_is_shown_all_the_same(host):
    """MIG-03 ("in a run without `--help`")."""
    host.session()
    with_units(host, SANDBOX_UNIT)
    done = host.run(drivers(host) / "install.sh", "--help")
    assert done.returncode == 0 and "--skip DRIVER" in done.stdout and "migrate-to-stack" not in done.stderr, done.stdout[-500:] + done.stderr


def test_MIG_01_install_sh_touches_no_other_unit_of_the_version_before_and_ends_no_session(host):
    """MIG-01, STK-30: units of the services and of the sweep of before are there, without the sandbox service's: install.sh, which goes by that one alone (MIG-03), goes on, leaves each as it is, tells systemd nothing of them and speaks of no session that ends."""
    host.session()
    others = [unit for unit in (*SERVICES, *SWEEP) if unit != SANDBOX_UNIT]
    folder = with_units(host, *others)
    done = host.install(root=drivers(host))
    assert done.returncode == 0, done.stdout[-1000:] + done.stderr[-2000:]
    another = [unit for unit in others if not (folder / unit).is_file() or (folder / unit).read_text() != OF_BEFORE or not (folder / "default.target.wants" / unit).is_symlink()]
    assert not another, f"MIG-01: install.sh removed or wrote units of the version before: {another}"
    told = [c for c in calls(done, "systemctl --user") if any(unit in c for unit in (*SERVICES, *SWEEP))]
    assert not told, f"MIG-01: install.sh told systemd of the version before's units: {told}"
    assert "/workspace" not in done.stdout + done.stderr and "resume" not in done.stdout, done.stdout[-1500:]
