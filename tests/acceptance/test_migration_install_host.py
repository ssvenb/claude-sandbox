"""install-host.sh refuses an installation of the version before that was not migrated (REQUIREMENTS.md › Installation and running › The migration script: MIG-02), over a host of stand-ins (installers.py). What moves it over: test_migration.py."""
import json
import os
import shutil

import pytest

from acceptance.installers import calls, changes, file_hosts, tree
from acceptance.migrating import names_the_script
from support.harness import REPO

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")


def of_before(host, *running: str, says: bool = True) -> None:
    """Root's copy of the Docker broker and its units as the version before set them up: without stack.py, mounts.py and a compose file; and the agents' containers `running`, of which Docker `says` nothing where that is so."""
    host.root()
    assert host.install_host().returncode == 0, "the check itself"
    for name in ("stack.py", "mounts.py"):
        (host.broker / name).unlink()
    (host.broker / "broker.py").write_text("# of the version before\n")
    for unit in host.units.glob("claude-sandbox-stack.service"):
        unit.unlink()
    shutil.rmtree(host.compose)
    host.cache("2GB")
    (host.tmp / "containers.json").write_text(json.dumps([{"id": f"{n:064x}", "name": name, "image": "sha256:" + "0" * 64, "labels": {"claude-sandbox.owner": "1001"}, "running": True} for n, name in enumerate(running, 1)]))
    if not says:
        text = (host.stubs / "docker").read_text().split("\n", 2)
        (host.stubs / "docker").write_text("\n".join([*text[:2], 'case "$1 $2" in ps*|"container ls"*|"container list"*|inspect*) echo "Error response from daemon: context deadline exceeded" >&2; exit 1 ;; esac', text[2]]))


@pytest.mark.parametrize("sessions", ["none runs", "two run", "Docker does not say"])
def test_MIG_02_beside_the_broker_of_the_version_before_it_stops_and_names_the_script_before_it_changes_anything(host, sessions):
    """MIG-02: root's copy of the broker has no stack.py: exit status 1 and a message with `sudo DIR/migrate-to-stack.py --user NAME`, whichever sessions run; no package is installed, though jq and Sysbox are missing, the build cache is as small as it was, no unit or file is another and systemd and Docker were told nothing. Run again, the same."""
    of_before(host, *(["sandbox-0a1b2c", "sandbox-d4e5f6"] if sessions != "none runs" else []), says=sessions != "Docker does not say")
    host.without("jq", "sysbox-runc")
    before = file_hosts(host)
    for _ in range(2):
        done = host.install_host()
        said = done.stdout + done.stderr
        assert done.returncode == 1 and names_the_script(done.stderr, REPO, "svc") and "❌ install-host.sh: " in done.stderr, f"MIG-02: exit status {done.returncode}:\n{said[-2500:]}"
        assert file_hosts(host) == before, "MIG-02: files were changed"
        assert changes(done) == [] and calls(done, "curl", "docker rm", "docker stop", "docker restart") == [], f"MIG-02: {done.log}"


@pytest.mark.parametrize("docker", ["says which containers run", "does not say"])
@pytest.mark.parametrize("broker", ["of an earlier version of the stack", "none"])
def test_MIG_02_beside_a_broker_with_the_stacks_program_or_none_it_goes_on_and_says_nothing_of_sessions(host, broker, docker):
    """MIG-02, MIG-01: root's copy of the broker has stack.py, though its broker.py is another version's, or there is none; sessions run: install-host.sh goes on, exit status 0, with the broker of this checkout's in place, names no script and speaks of no session that ends (what INST-155 had it warn of)."""
    of_before(host, "sandbox-0a1b2c", says=docker != "does not say")
    if broker == "none":
        shutil.rmtree(host.broker)
        for unit in host.units.iterdir():
            unit.unlink()
    else:
        (host.broker / "stack.py").write_text("# of an earlier version of the stack\n")
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.broker / "broker.py").read_bytes() == (REPO / "src/broker/broker.py").read_bytes(), "MIG-02: it did not go on"
    assert "migrate-to-stack" not in done.stdout + done.stderr and "/workspace" not in done.stderr, f"MIG-02: {done.stderr}"


def test_MIG_02_a_first_install_that_was_cut_short_is_not_taken_for_the_version_before(host):
    """MIG-02 ("as the version before set it up"), INST-154: on a host with nothing of the sandbox's install-host.sh is ended by the system once it has put its first file, its second and so on in place, so that root's copy of the broker may have no stack.py yet: the next run goes on, and all is there."""
    host.root()
    real = os.path.realpath(host.system / "mv")
    cut = []
    for n in range(1, 12):
        for folder in (host.broker, host.compose):
            shutil.rmtree(folder, ignore_errors=True)
        for unit in host.units.iterdir():
            unit.unlink()
        count = host.tmp / "moved"
        count.write_text("")
        host.stub("mv", f'"{real}" "$@" || exit\necho x >>"{count}"\n[ "$(wc -l <"{count}")" != {n} ] || kill -9 $PPID\n')
        if host.install_host().returncode == 0:
            break
        cut.append(sorted(p.name for p in host.broker.iterdir()) if host.broker.exists() else [])
        (host.stubs / "mv").unlink()
        done = host.install_host()
        assert done.returncode == 0, f"MIG-02, INST-154: cut short with {cut[-1]} in {host.broker}: {done.stderr[-1500:]}"
        assert {"broker.py", "stack.py"} <= set(tree_names(host.broker)), cut[-1]
    assert [names for names in cut if "broker.py" in names or "stack.py" in names], f"the check itself: it was never cut short between two files: {cut}"


def tree_names(folder) -> list[str]:
    return [os.path.basename(path) for path in tree(folder)]
