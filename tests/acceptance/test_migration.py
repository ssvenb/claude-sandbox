"""Moving what an earlier version kept in the user's home into the stack's volume, once (REQUIREMENTS.md › The services' containers: STK-23 to STK-27; › Runtime port: RTM-13; › Storage: STO-12; SECURITY.md: SEC-109; ARCHITECTURE.md, The update to stage 5), on a host of the test's own (stack_host.py) whose user has what such a version left (migrating.py).

**These tests wait for their requirements**: the user decided that a migration script at the repository's root moves an installation, and neither install.sh nor install-host.sh. The command that moves it is `migrating.migrate` alone; nothing else depends on this file, on migrating.py, on test_migration_install.py (the same over a host of stand-ins) or on
test_stack_update.py (with sessions of real earlier versions that run). The volume itself, whatever filled it: test_stack_volume.py.

The second row of ARCHITECTURE.md's table "To be shown first" in stage 5 is shown here: the copy, and one that is cut short."""
import json
import re
import shlex
from concurrent.futures import ThreadPoolExecutor

import pytest

from acceptance import stack_host
from acceptance.migrating import about, catch, caught, differs, listing, migrate, plant, sizes
from acceptance.stack_host import DATA, KEPT, NAME, PARTS, STATE, UID, VOLUME, WORKSPACES, Up, answering, kept
from acceptance.stack_runs import names
from acceptance.stack_stub import IN_THE_STACK

UNIT = "claude-sandbox-stack.service"
BULK = 600  # MB of a home copy, beside some thousand small files: the copy takes long enough to be caught in the middle


@pytest.fixture(scope="module")
def host():
    """The host with the home of an earlier version (`.home` its listing), moved: `.installed` what the command that moves it said, `.volume` the listing of the volume after it."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        plant(h, BULK)
        h.home = listing(h, "home")
        h.installed = migrate(h)
        h.volume = listing(h, "volume")
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up and the home moved, whatever the test before left."""
    if host.installed.status == 0 and (set(host.ids()) != set(IN_THE_STACK) or host.run(f"test -e {KEPT}/complete").status != 0):
        done = migrate(host)
        assert done.status == 0, f"the check itself: {done.said[-2500:]}"
    yield Up(host)


@pytest.fixture
def before(host):
    """The host between install-host.sh and ./install.sh: the image is there, no container and no volume, and in the home what the earlier version kept."""
    assert host.installed.status == 0, f"STK-06: install.sh ended with {host.installed.status}:\n{host.installed.said[-3500:]}"
    reset(host)
    yield host
    host.sh("systemctl stop cs-test-catch 2>/dev/null; docker ps --all --quiet | xargs --no-run-if-empty docker rm --force >/dev/null")


def reset(host) -> None:
    host.sh(f"systemctl stop cs-test-catch {UNIT} 2>/dev/null; systemctl reset-failed 2>/dev/null; docker ps --all --quiet | xargs --no-run-if-empty docker rm --force >/dev/null; docker volume rm --force {VOLUME}")
    assert not host.docker("volume", "ls", "--quiet", "--filter", f"name={VOLUME}").strip(), "the check itself: the volume is there still"


def nothing_started(host, when: str) -> None:
    there = names(host)
    assert not [n for n in there if n.startswith("claude-sandbox-") and re.search(r"-\d+$", n)], f"STK-24, STK-27: {when} there are containers of the stack: {there}"


def unchanged(host, when: str) -> None:
    now = listing(host, "home")
    wrong = [path for path in {*now, *host.home} if now.get(path) != host.home.get(path) and path != STATE]  # in which install.sh writes the key and the tokens
    assert not wrong, f"STK-24, STK-26: {when} in the home is another than before: {wrong[:10]}"


def good(host, done, when: str) -> None:
    """install.sh has copied: all is in the volume, and the stack is up."""
    assert done.status == 0, f"STK-23: {when}: exit status {done.status}:\n{done.said[-3000:]}"
    wrong = differs(host.home, listing(host, "volume"))
    assert not wrong, f"STK-23: {when}: {len(wrong)} are not as they were: {wrong[:10]}"
    assert set(host.ids()) == set(IN_THE_STACK), f"STK-23: {when}: there run {sorted(host.ids())}"
    answering(host)


# --- STK-21, STK-23, STO-12, RTM-13: the copy ----------------------------------------------------------------------------------------------------------------------------------

def test_STK_23_STO_12_RTM_13_all_the_home_held_is_in_the_volume_as_it_was_but_the_key_and_the_tokens(host):
    """STK-23, STK-21, STO-12, RTM-13, to be shown first: files of NAME's, and ones that containers wrote as root and as another uid, read-only and setuid ones, links that lead nowhere, to /etc/shadow and to themselves, a pipe, a socket, names with a line break and bytes that are no text, 600 MB of a home copy: after install.sh each is in
    the stack's volume under the name it had, with its content, owner, mode and times, and each link as a link; the service key and the tokens are not; the three directories there are NAME's, 0700; and in the home everything is as it was."""
    assert host.installed.status == 0, f"STK-06: install.sh ended with {host.installed.status}:\n{host.installed.said[-3500:]}"
    assert host.docker("volume", "ls", "--quiet", "--filter", f"name={VOLUME}").split() == [VOLUME], "STK-21: there is no volume of that name"
    assert json.loads(host.docker("volume", "inspect", VOLUME))[0]["Mountpoint"] == KEPT, "the check itself: the tests look for the volume elsewhere"
    wrong = differs(host.home, host.volume)
    assert not wrong, f"STK-23: {len(wrong)} of {len(host.home)} are not as they were: {wrong[:10]}"
    assert host.sh(f"stat -c '%u %a' {' '.join(f'{KEPT}/{part}' for part in PARTS.values())}").splitlines() == [f"{UID} 700"] * 3, "STK-21: the three directories in the volume are not NAME's alone"
    assert not host.sh(f"find {KEPT} -name service.key -o -name driver.token -o -name executor.token"), "STK-23: the service key or a token was copied"
    unchanged(host, "after the copy")


def test_STK_23_STK_26_it_is_copied_once_and_the_old_directories_are_never_read_again(stack):
    """STK-23, STK-26, STK-21, SEC-109: the content is there; then NAME puts a file into the home's directories, and later links to root's in the place of two of them; a service has written in the volume. Neither ./install.sh run again, nor `stack.up`, nor a service made anew, nor root's unit brings anything of the home into the volume or
    minds the links, and what the services wrote there stays."""
    stack.sh(f"echo of-later >{DATA}/data/kept/of-later; echo of-later >{STATE}/plugin-data/plugins/of-before/of-later", user=NAME)
    stack.sh(f"mkdir -p {kept(DATA)}/data/new && echo of-a-run >{kept(DATA)}/data/new/file && chown -R {UID} {kept(DATA)}/data/new; mkdir -m 755 /srv/trap && echo of-roots >/srv/trap/of-roots")
    def run(command, *args) -> str:
        done = command(*args)
        return "" if done.status == 0 else done.said[-2500:]
    ways = {"install.sh": lambda: run(migrate, stack), "stack.up": lambda: stack.ask("stack.up").get("error"), "a restart": lambda: stack.ask("stack.restart", service="sandbox").get("error"),
            "root's unit": lambda: run(stack.run, f"systemctl restart {UNIT}")}
    try:
        for trapped in (False, True):
            if trapped:
                stack.sh(f"for d in {DATA} {WORKSPACES}; do mv $d $d.aside; ln -s /srv/trap $d; done")
            for name, way in ways.items():
                assert not (why := way()), f"STK-26: {name} fails{' with links in the place of the old directories' if trapped else ''}: {why}"
                answering(stack)
                found = stack.sh(f"find {KEPT} -name of-later -o -name of-roots").split()
                assert not found, f"STK-23, STK-26: {name} brought from the home {found}"
                assert stack.sh(f"docker exec claude-sandbox-sandbox-1 cat {DATA}/data/new/file") == "of-a-run\n", f"STK-22: after {name} what was kept is gone"
    finally:
        stack.sh(f"for d in {DATA} {WORKSPACES}; do [ ! -d $d.aside ] || {{ rm $d; mv $d.aside $d; }}; done; rm -rf /srv/trap {kept(DATA)}/data/new {DATA}/data/kept/of-later {STATE}/plugin-data/plugins/of-before/of-later; "
                 f"python3 -I -c \"import os; [os.utime(p, ns=(t, t)) for p, t in ({(DATA + '/data/kept', stack.home[DATA + '/data/kept'][3])}, {(STATE + '/plugin-data/plugins/of-before', stack.home[STATE + '/plugin-data/plugins/of-before'][3])})]\"")


def test_STK_26_the_old_directories_are_named_in_each_run_until_they_are_gone(stack):
    """STK-26: the run that copied and a later one print one line with the paths of the three directories, their size (over 600 MB) and `sudo rm -rf` with each path."""
    for when, said in (("the run that copied", stack.installed.said), ("a later one", migrate(stack).said)):
        lines = [line for line in said.splitlines() if "sudo rm -rf" in line]
        assert len(lines) == 1 and all(at in lines[0].partition("sudo rm -rf")[2] for at in (STATE, WORKSPACES, DATA)), f"STK-26: {when}: {lines}"
        assert about(occupied(stack), lines[0]), f"STK-26: {when} names {sizes(lines[0])} bytes, and they hold {occupied(stack)}: {lines[0]}"


def occupied(host) -> int:
    return int(host.sh(f"du -s --total --block-size=1 {STATE} {WORKSPACES} {DATA} | tail -n 1").split()[0])


# --- STK-24: a copy that fails or is cut short -----------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", ["the container that copies is killed", "root's program is killed and the container stays at its work", "the machine goes down"])
def test_STK_24_a_copy_cut_short_starts_nothing_and_the_next_run_makes_it_good(before, what):
    """STK-24, STK-27, to be shown first: in the middle of the copy the container that makes it is killed, or root's program is (its container still at it, with nobody waiting for it), or the machine goes down: install.sh, where it still runs, stops with a message and exit status 1; no container of the stack is started, by root's
    unit neither, nor after a boot; the home is as it was. The next ./install.sh copies from nothing: what the half copy left is gone, a container that was still at it too, and all is as in the home."""
    then = {"the container that copies is killed": "copier", "root's program is killed and the container stays at its work": "broker", "the machine goes down": "nothing"}[what]
    for _ in range(5):
        catch(before, then)
        with ThreadPoolExecutor(1) as beside:
            running = beside.submit(migrate, before)
            assert before.until(lambda: before.run("test -e /root/caught").status == 0 or running.done(), 300, 0.2) and before.until(lambda: before.run("test -e /root/caught").status == 0, 10), \
                f"STK-23: no container copied while install.sh ran: {running.result().said[-2500:]}"
            middle = caught(before)
            if middle and then == "nothing":
                stack_host.docker("kill", before.id)
                stack_host.docker("start", before.id)
                before._booted()
            done = running.result()
        if middle:
            break
        reset(before)
    assert middle, "the check itself: the copy was never caught in the middle"
    if then != "nothing":
        assert done.status == 1 and re.search(r"❌ install\.sh: \S", done.said), f"STK-24: {what}: exit status {done.status}:\n{done.said[-2500:]}"
    nothing_started(before, f"after {what}")
    before.sh(f"systemctl reset-failed {UNIT} 2>/dev/null; true")
    assert before.run(f"systemctl restart {UNIT}").status != 0, f"STK-27: root's unit succeeds after {what}"
    nothing_started(before, f"after {what} and root's unit")
    unchanged(before, f"after {what}")
    before.sh(f"mkdir -p {KEPT}/state/sessions {KEPT}/data/data/kept && echo x >{KEPT}/data/data/kept/of-the-half && echo x >{KEPT}/state/sessions/of-the-half")
    good(before, migrate(before), f"the next run after {what}")
    left = before.sh(f"find {KEPT} -name of-the-half").split()
    assert not left, f"STK-24: it did not copy from nothing: {left}"
    assert not before.there(middle), "STK-24: the container of the copy that was cut short is there still, and would go on writing into the volume"


@pytest.mark.parametrize("how", ["a link", "somebody else's"])
def test_STK_24_SEC_109_a_directory_that_is_a_link_or_not_NAMEs_is_not_copied_and_nothing_starts(before, how):
    """STK-24, SEC-109 (ARCHITECTURE.md, The update to stage 5, The copy): in the place of ~/.agent-workspaces NAME has a link to a directory of root's, or there is one of another user's: install.sh stops with exit status 1 and names it; nothing it leads to is in the volume, and no container of the stack is started. Put back, the next run
    makes it good."""
    before.sh(f"mkdir -p /root/theirs && echo of-roots >/root/theirs/of-roots && mv {WORKSPACES} {WORKSPACES}.aside && " +
              (f"ln -s /root/theirs {WORKSPACES} && chown -h {UID} {WORKSPACES}" if how == "a link" else f"mkdir -m 755 {WORKSPACES} && echo of-ottos >{WORKSPACES}/of-roots && chown -R otto {WORKSPACES}"))
    try:
        done = migrate(before)
        assert done.status == 1 and WORKSPACES in done.said.partition("❌ install.sh: ")[2], f"STK-24: exit status {done.status}:\n{done.said[-2500:]}"
        nothing_started(before, f"with {how} in the place of a directory")
        assert not before.run(f"find {KEPT} -name of-roots 2>/dev/null").said.strip(), "SEC-109: what is root's or another user's was copied"
    finally:
        before.sh(f"rm -rf {WORKSPACES} && mv {WORKSPACES}.aside {WORKSPACES}")
    good(before, migrate(before), "the run after it was put back")


# --- STK-25 ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_25_with_too_little_free_space_nothing_is_copied_or_started(before):
    """STK-25: Docker keeps its volumes on a file system of 64 MB (the host's /dev/shm, to which a link leads from Docker's own directory), and the home holds over 600 MB: install.sh stops with exit status 1 and a message that names both sizes; no container of the stack is started and the home is as it was. With room enough, the next run copies."""
    place = KEPT.partition(f"/{VOLUME}/")[0]
    before.sh(f"mkdir -p /dev/shm/volumes && mv {place} {place}.aside && ln -s /dev/shm/volumes {place}")
    try:
        free = int(before.sh(f"df --output=avail -B1 {place}/").split()[-1])
        assert free < 1 << 27, f"the check itself: {free} bytes are free"
        done = migrate(before)
        said = done.said.partition("❌ install.sh: ")[2]
        assert done.status == 1 and about(free, said) and about(occupied(before), said), f"STK-25: exit status {done.status}; {free} bytes are free, the home holds {occupied(before)}, and it names {sizes(said)}:\n{done.said[-2500:]}"
        nothing_started(before, "with too little free space")
        unchanged(before, "with too little free space")
    finally:
        before.docker("volume", "rm", "--force", VOLUME)
        before.sh(f"rm {place} && mv {place}.aside {place} && rm -rf /dev/shm/volumes")
    good(before, migrate(before), "the run with room enough")


def test_STK_25_STK_08_stack_status_says_whether_the_volume_has_its_content_and_how_much_is_free(stack):
    """STK-25, STK-08 (ARCHITECTURE.md, The Docker broker, `stack.status`): `volume`: `complete`, whether it has its content, and `free`, the bytes free where it lies."""
    said = stack.ask("stack.status").get("result", {}).get("volume")
    assert isinstance(said, dict) and said.get("complete") is True and isinstance(said.get("free"), int) and said["free"] > 0, f"STK-25: {said}"


# --- STK-27 ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_27_before_install_sh_roots_unit_starts_nothing_copies_nothing_and_says_so(before):
    """STK-27 (ARCHITECTURE.md: "or without install.sh's word"): install-host.sh has run and ./install.sh has not: root's unit, as at a boot, fails, with a message in the journal that names ./install.sh; it and the broker's `stack.up` and `stack.restart` start no container and copy nothing. ./install.sh then copies."""
    assert before.install_host().status == 0
    cursor = before.sh("journalctl --lines 0 --show-cursor").partition("cursor: ")[2].strip()
    assert before.run(f"systemctl restart {UNIT}").status != 0, "STK-27: root's unit succeeds before ./install.sh has run"
    said = before.sh(f"journalctl --no-pager --output cat --unit {UNIT} --after-cursor {shlex.quote(cursor)}")
    assert "./install.sh" in said, f"STK-27: the journal does not name ./install.sh: {said}"
    for op, args in (("stack.up", {}), ("stack.restart", {"service": "agent"})):
        assert "error" in (answer := before.ask(op, **args)) and "./install.sh" in answer["error"], f"STK-27: {op}: {answer}"
    nothing_started(before, "before ./install.sh")
    assert not before.run(f"find {KEPT} -name by-hand 2>/dev/null").said.strip(), "STK-27: the home was copied without install.sh's word"
    good(before, migrate(before), "the first run of install.sh")
