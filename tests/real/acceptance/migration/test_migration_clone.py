"""The migration of a machine whose sandbox was brought up from a clone (REQUIREMENTS.md › The migration script: MIG-23, MIG-24, MIG-26; INST-158; STK-05, STK-39), on a real Docker under a real systemd (before.py: the version before, by the commit that its release has, which builds its images itself), with a boot of the machine between a run that was cut short and the next.
No PoC ran either. The tests go in the file's order."""
import re

import pytest

from acceptance import stack_host
from acceptance.stack_host import COMPOSE, UID, all_run, answering, only_the_brokers
from acceptance.stack_stub import BUILT, image_of
from real.acceptance.migration.before import HOMES_BEFORE, HOMES_NOW, OPTIONS, STAGED, UNIT, UNITS_FILE, Before, has_copies
from real.acceptance.stack.released import images_run


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = Before()
    try:
        h.cloned()
        h.stamped()
        h.sh(f"install -d -o {UID} -m 700 {HOMES_BEFORE}/claude {HOMES_BEFORE}/claude/0a1b2c && echo a-home-copy >{HOMES_BEFORE}/claude/0a1b2c/file && chown {UID} {HOMES_BEFORE}/claude/0a1b2c/file")
        h.old = images_run(h)
        h.pull()
        yield h
    finally:
        h.close()


def a_home_copy(host, at: str) -> bool:
    return host.run(f"cat {at}/claude/0a1b2c/file").said == "a-home-copy\n"


@pytest.mark.parametrize("when", ["the unit is stopped and disabled", "the home copies have moved"])
def test_MIG_24_cut_short_and_the_machine_booted_nothing_is_lost(host, when):
    """MIG-24 ("with a boot in between"): the script is killed there and the machine boots: the unit does not start (it is disabled), so that nothing of the version before goes over a volume that is half moved; the home copies are at one of the two places, whole. That the stack is down until the script is run again is what the version before makes of a boot
    without its unit."""
    assert host.cut(f"! systemctl is-active --quiet {UNIT} && ! systemctl is-enabled --quiet {UNIT}" if "unit" in when else f"[ -d {HOMES_NOW} ]"), f"the check itself: {host.sh('cat /root/cut.said')[-2000:]}"
    host.reboot()
    assert host.run(f"systemctl is-active {UNIT}").said.strip() != "active" and host.run(f"test -e {UNITS_FILE}").status == 0, "MIG-23: the unit"
    assert a_home_copy(host, HOMES_BEFORE) != a_home_copy(host, HOMES_NOW), "MIG-24: the home copy"


def test_MIG_23_MIG_26_from_a_clone_it_fetches_nothing_and_the_stack_is_up_without_its_unit(host):
    """MIG-23, MIG-26, STK-05, INST-158: `sudo ./migrate-to-0.1.py --user NAME` out of the clone, which `git pull` has brought to the new version, and with no registry to be reached: status 0; the images are those that the machine had, by their bare names; every container runs, no unit is left but the Docker broker's two, nothing is staged, and the home copies are in their new place."""
    host.ghcr(real=False)
    done = host.migrate()
    assert done.status == 0, f"MIG-23: exit status {done.status}: {done.said[-3000:]}"
    all_run(host)
    answering(host)
    only_the_brokers(host, "after the migration of a clone")
    assert images_run(host) == host.old, "MIG-23: other images than the machine had"
    assert a_home_copy(host, HOMES_NOW) and not has_copies(host, HOMES_BEFORE) and host.run(f"test -e {STAGED}").status != 0, "MIG-23"
    assert not re.search(r'image"?: "?ghcr\.io', host.sh(f"cat {COMPOSE}")), "STK-05: the file names the registry"


def test_STK_39_STK_06_the_clones_install_sh_then_brings_the_new_images(host):
    """STK-39, STK-06, STK-09, INST-158: `./install.sh` of the clone, which finds the template's version that it is of: it builds each image that has other inputs than the machine's, and the stack runs these; run again it changes nothing; after a boot all run, and there is no unit but the two."""
    host.ghcr(real=True)
    done = host.install_web(*OPTIONS[0], env=OPTIONS[1])
    assert done.status == 0, done.said[-3000:]
    now = images_run(host)
    built = {image: host.docker("image", "inspect", "--format", "{{.Id}}", image).strip() for image in BUILT}  # one whose inputs are those of the version before is the one of before (STK-39)
    assert now == {name: built[image_of(name)] for name in host.services} != host.old, f"STK-39: {now}, by their names: {built}"
    ids = host.ids()
    assert host.install_web(*OPTIONS[0], env=OPTIONS[1]).status == 0 and host.ids() == ids, "INST-25"
    host.reboot()
    all_run(host)
    assert host.ids() == ids, "STK-46"
    only_the_brokers(host, "after a boot")
