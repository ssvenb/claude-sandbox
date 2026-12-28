"""The migration script's copy into the stack's volume where it does not go through at once (REQUIREMENTS.md › Installation and running › The migration script: MIG-06, MIG-07, MIG-11, MIG-12, MIG-14; SECURITY.md: SEC-134): a volume that holds something, too little room, a copy that fails, is ended, is killed or takes longer than any command of Docker's may, and links that a process of NAME's
puts in the way. Each on a host of its own (stack_host.py, migrating.py), so that any worker may take any. The copy where all goes well: test_migration_copy.py. It goes with the script (MIG-16).

What is to happen in the middle of the copy does: the processes that copy are stopped there (migrating.hold), for as long as the test needs, however fast the machine is."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from acceptance import stack_host
from acceptance.migrating import (BROKER, COPY, ENVIRONMENT, KEY, LAUNCHER, OLD_UNITS, SANDBOX_UNIT, SESSIONS, SWEEP, TOKENS, UNITS, about, active, at_home, differ, differs, events, held, hold, in_volume, installed, left, let, listing, migrate, plant,
                                  sizes, small_disk, snapshot, there)
from acceptance.stack_host import BEFORE, HOME, HOME_DATA as DATA, HOME_STATE as STATE, KEPT, UID, VOLUME


@pytest.fixture
def host():
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    try:
        yield h
    finally:
        h.sh("systemctl stop cs-test-hold 2>/dev/null; true")
        h.close()


@contextmanager
def caught(host, top: str = KEPT):
    """The script run, and stopped in the middle of its copy: (what is held, the run: a future). A test that fails there leaves nothing stopped."""
    hold(host, top)
    with ThreadPoolExecutor(1) as beside:
        running = beside.submit(migrate, host, timeout=900)
        its = held(host, running)
        try:
            yield its, running
        finally:
            let(host, its)


def of_before(host) -> dict:
    """What the version before is, but for what its services write by themselves: its units, root's part, the launcher, the environment file, the key and the tokens, and what is to be copied."""
    return {**listing(host, UNITS, "/etc/systemd/system", BROKER), **at_home(host), **{file: host.run(f"readlink {file} || sha256sum {file}").said for file in (LAUNCHER, ENVIRONMENT, KEY, *TOKENS)}}


def runs_on(host, before: dict, done, why: str) -> None:
    """MIG-12: the version before is there and runs, and the script said so."""
    assert done.status == 1 and "Traceback" not in done.said, f"MIG-12: {why}: exit status {done.status}:\n{done.said[-2500:]}"
    message = done.said.partition("❌ migrate-to-stack.py: ")[2]
    assert "version before" in message and re.search(r"\bwithout\b.*\bsessions?\b", message, re.S), f"MIG-12: {why}: it does not say that the version before runs on without the sessions that were ended:\n{done.said[-2500:]}"
    assert not differ(before, of_before(host)), f"MIG-12: {why}: of the version before these are another: {differ(before, of_before(host))[:10]}"
    wanted = {u for u in OLD_UNITS if u != SWEEP[1]}
    assert host.until(lambda: wanted <= set(active(host)), 60), f"MIG-12: {why}: of the old units there run only {active(host)}"
    assert host.sh("systemctl is-active claude-sandbox-broker.socket").strip() == "active", f"MIG-12: {why}: the Docker broker of before does not run"
    assert host.until(lambda: [e["what"] for e in events(host)].count("serves") > 1, 30), f"MIG-12: {why}: the sandbox service of before does not serve again: {[(e['what'], e['of']) for e in events(host)]}"


def good(host, done, what: str, top: str = KEPT) -> None:
    """MIG-14: as after one whole run: nothing of the version before runs or is set up, and all that lies in the home now is in the volume, and nothing else is."""
    assert done.status == 0, f"MIG-14: {what}: exit status {done.status}:\n{done.said[-3000:]}"
    assert not left(host), f"MIG-14: {what}: there is still {left(host)}"
    wrong = differs(at_home(host), in_volume(host, top))
    assert not wrong, f"MIG-11, MIG-14: {what}: {len(wrong)} are not as they are in the home: {wrong[:10]}"
    assert not host.sh(f"find {top} -name of-the-half -o -name .migrating").split(), f"MIG-14: {what}: it did not copy from nothing, or its mark is there still"


def test_MIG_12_a_copy_that_fails_leaves_the_version_before_running_and_the_next_run_makes_it_good(host):
    """MIG-12, MIG-14: Docker's volumes lie on a file system of 64 MB, on which there was room as the script looked; in the middle of the copy something else takes all of it: exit status 1 and a message with the reason, and that the version before runs on without the sessions that were ended; its units run again, its broker too, and all of it and of the home is as it was. With room again
    the next run copies anew."""
    top = small_disk(host)
    installed(host, SESSIONS)
    plant(host, 16)
    before = of_before(host)
    with caught(host, top) as (its, running):
        host.sh("cat /dev/zero >/dev/shm/filler 2>/dev/null; true")
        let(host, its)
        done = running.result()
    runs_on(host, before, done, "with no room left")
    assert re.search(r"no space|\broom\b|\bfull\b", done.said.partition("❌ migrate-to-stack.py: ")[2], re.I), f"MIG-12: it does not say why:\n{done.said[-1500:]}"
    host.sh("rm /dev/shm/filler")
    good(host, migrate(host), "after a copy that failed", top)


@pytest.mark.parametrize("signal", ["HUP", "INT"])
def test_MIG_12_a_signal_in_the_middle_of_the_copy_leaves_the_version_before_running(host, signal):
    """MIG-12, MIG-14, MIG-13: before the copy is complete nothing of the version before is removed; the script gets a signal then: exit status 1, and a message that the version before runs on without the sessions that were ended; its units run again, its broker too, and all of it and of the home is as it was. The next run copies from nothing: what the half copy left, and what is not in the home, is gone."""
    installed(host, SESSIONS)
    plant(host, 100)
    before = of_before(host)
    with caught(host) as (its, running):
        assert not differ(before, of_before(host)), f"MIG-13: in the middle of the copy something of the version before is another already: {differ(before, of_before(host))[:10]}"
        let(host, its, signal)
        done = running.result()
    runs_on(host, before, done, f"after a SIG{signal}")
    host.sh(f"docker volume inspect {VOLUME} >/dev/null 2>&1 && mkdir -p {there(COPY)} && echo x >{there(COPY)}/of-the-half; true")
    good(host, migrate(host), f"after a SIG{signal}")


@pytest.mark.parametrize("what", ["the script is killed", "the machine goes down"])
def test_MIG_14_after_a_copy_cut_short_the_next_one_begins_from_nothing_with_what_the_home_holds_then(host, what):
    """MIG-14, MIG-11: in the middle of the copy the script is killed, or the machine goes down and boots; the version before, whose units are there still, may have run since: a file in the home is another then, and one is gone. The next run copies what the home holds now, and nothing of the half copy is left."""
    installed(host, SESSIONS)
    plant(host, 100)
    with caught(host) as (its, running):
        if what == "the script is killed":
            let(host, its, "KILL")
            assert running.result().status != 0
        else:
            stack_host.docker("kill", host.id)
            stack_host.docker("start", host.id)
            host._booted()
            running.result()
            its["pids"] = [1]  # those there were are no more, and their numbers may be another's
    assert host.run(f"test -e {UNITS}/{SANDBOX_UNIT}").status == 0, f"MIG-13: {what}, and {SANDBOX_UNIT} is gone before the copy was complete"
    host.sh(f"echo changed-since >{DATA}/data/kept/by-hand; rm {COPY}/settings.json; mkdir -p {there(COPY)} && echo x >{there(COPY)}/of-the-half")
    good(host, migrate(host), f"after {what}")


def test_MIG_11_a_copy_that_takes_longer_than_a_command_of_Dockers_may_goes_through(host):
    """MIG-11: the Docker broker ends any command of Docker's after 200 s, and a copy may take longer: one that has gone on for 210 s, since it stood still for so long, is not given up: exit status 0, and all is in the volume. Nothing of the version before was removed meanwhile (MIG-13)."""
    installed(host, SESSIONS)
    plant(host, 100)
    before = of_before(host)
    with caught(host) as (its, running):
        since = time.monotonic()
        while time.monotonic() - since < 210:
            assert not running.done(), f"MIG-11: it was given up after {time.monotonic() - since:.0f} s: {running.result().said[-2000:]}"
            time.sleep(1)
        assert not differ(before, of_before(host)), f"MIG-13: before the copy is complete these are another: {differ(before, of_before(host))[:10]}"
        let(host, its)
        done = running.result()
    good(host, done, "after 210 s in the middle of the copy")


def test_MIG_06_a_volume_that_holds_something_stops_it_and_the_command_it_names_removes_it(host):
    """MIG-06: the stack's volume is there with a file of somebody's: exit status 1 and a message naming the volume and the command that removes it, before anything is another: no session was asked to end, every unit and container is as it was. Run as it is printed, the command removes the volume. Then one that is there and holds nothing is none in the way: exit status 0."""
    installed(host, SESSIONS)
    plant(host)
    host.docker("volume", "create", VOLUME)
    host.sh(f"mkdir {KEPT}/state && echo of-somebody >{KEPT}/state/file")
    before, heard = snapshot(host), len(events(host))
    done = migrate(host)
    assert done.status == 1 and VOLUME in done.said and "Traceback" not in done.said, f"MIG-06: exit status {done.status}:\n{done.said[-2000:]}"
    assert not differ(before, snapshot(host)), f"MIG-06: {differ(before, snapshot(host))[:10]}"
    assert not [e for e in events(host)[heard:] if e["what"] in ("stop", "stopping")], "MIG-06: it ended a session or a unit first"
    assert host.sh(f"cat {KEPT}/state/file") == "of-somebody\n", "MIG-06: what was in the volume is another"
    command = re.search(rf"(?:sudo )?docker volume rm (?:-\S+ )*{VOLUME}\b", done.said)
    assert command, f"MIG-06: no command that removes it:\n{done.said[-1500:]}"
    host.sh('sudo() { "$@"; }\n' + command[0])
    assert VOLUME not in host.docker("volume", "ls", "--quiet").split(), "MIG-06: the volume is there after that command"
    host.docker("volume", "create", "--label", f"claude-sandbox.owner={UID}", VOLUME)
    good(host, migrate(host), "with an empty volume there")


def test_MIG_07_too_little_room_stops_it_naming_both_sizes_before_anything_ends(host):
    """MIG-07, MIG-11, MIG-17: Docker's volumes lie on a file system of 64 MB, and what is to be copied is 100 MB: exit status 1 and a message naming both sizes, before anything is another: no session was asked to end, every unit and container is as it was, and no volume holds anything. What of the settings directory is to be put there counts too: 150 files of authentications,
    600 KiB each, and little else. What stays in the home counts for nothing: 100 MB in ~/.agent-workspaces and little to copy, and it goes through."""
    top = small_disk(host)
    installed(host, SESSIONS)
    plant(host, 100)
    before, heard = snapshot(host), len(events(host))
    free = int(host.sh("df --output=avail -B1 /dev/shm").split()[-1])
    done = migrate(host)
    said = done.said.partition("❌ migrate-to-stack.py: ")[2]
    takes = [int(host.sh(f"du -s --block-size=1 {how} {COPY}").split()[0]) for how in ("", "--apparent-size")]
    assert done.status == 1 and about(free, said) and any(about(its, said) for its in takes), f"MIG-07: exit status {done.status}; {free} bytes are free and {takes} (on the disk, by themselves) are to be copied:\n{done.said[-2000:]}"
    assert not differ(before, snapshot(host)), f"MIG-07: {differ(before, snapshot(host))[:10]}"
    assert not [e for e in events(host)[heard:] if e["what"] in ("stop", "stopping")], "MIG-07: it ended a session or a unit first"
    assert not host.run(f"ls -A {top} 2>/dev/null").said.strip(), "MIG-07: something was copied"
    host.sh(f"mv {COPY}/bulk {HOME}/.agent-workspaces/bulk")
    host.python(MANY, f"{HOME}/.config/claude-sandbox", 150, 600 << 10)
    before, heard = snapshot(host), len(events(host))
    done = migrate(host)
    said = done.said.partition("❌ migrate-to-stack.py: ")[2]
    assert done.status == 1 and about(free, said) and [n for n in sizes(said) if n >= 150 * (600 << 10) * 0.9], f"MIG-07, MIG-17: exit status {done.status}; {free} bytes are free, and the authentications' files alone take {150 * (600 << 10)}:\n{done.said[-2000:]}"
    assert not differ(before, snapshot(host)) and not [e for e in events(host)[heard:] if e["what"] in ("stop", "stopping")], f"MIG-07: {differ(before, snapshot(host))[:10]}, or it ended a session or a unit first"
    host.sh(f"rm -r {HOME}/.config/claude-sandbox/auth.json {HOME}/.config/claude-sandbox/auth-files")
    good(host, migrate(host), "with 100 MB that stay in the home", top)


# Authentications with a file each, as the version before had them in its settings directory argv[1]: argv[2] of them, of argv[3] bytes.
MANY = """import json, os, sys
top, many, size = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
os.umask(0o077)
os.makedirs(top, exist_ok=True)
with open(top + "/auth.json", "w") as f:
    json.dump({f"app-{n}": {"type": "github-app", "appId": str(n)} for n in range(many)}, f)
for n in range(many):
    os.makedirs(f"{top}/auth-files/app-{n}")
    with open(f"{top}/auth-files/app-{n}/privateKey", "wb") as f:
        f.write(os.urandom(size))
"""


def test_SEC_134_no_link_that_a_process_of_NAMEs_puts_there_while_it_copies_has_it_read_another_file(host):
    """SEC-134: in the middle of the copy a process of NAME's puts, in the place of each file that is not copied yet, a link to a file of root's, and in the place of each directory one to a directory of root's with files of the same names: however the script ends, nothing of root's is in the volume, and root's files are as they were."""
    installed(host, SESSIONS)
    plant(host, 100)
    host.sh("mkdir -p /root/theirs && echo of-roots-alone >/root/theirs/secret && chmod 600 /root/theirs/secret")
    with caught(host) as (its, running):
        host.python(SWAP, "/root/theirs", *(x for at in (COPY, f"{STATE}/plugin-data/plugins/of-before", f"{STATE}/agent/runs/0a1b2c", f"{DATA}/data/kept") for x in (at, there(at))), user="root")
        was = listing(host, "/root/theirs")
        let(host, its)
        done = running.result()
    assert "Traceback" not in done.said, f"SEC-134: {done.said[-2000:]}"
    found = host.run(f"grep -rl of-roots-alone {KEPT}").said.split()
    assert not found, f"SEC-134: by a link of NAME's a file of root's was copied: {found[:10]}"
    assert listing(host, "/root/theirs") == was, f"SEC-134: {differ(was, listing(host, '/root/theirs'))[:10]}"


# What the script has not copied yet, made links into the directory argv[1]; argv[2:]: a directory of the home and its place in the volume, in turn.
SWAP = """import os, shutil, sys
trap, pairs = sys.argv[1], list(zip(sys.argv[2::2], sys.argv[3::2]))
def links(at, place):
    if not os.path.lexists(place):
        aside = f"{trap}/{len(os.listdir(trap))}"
        os.makedirs(aside)
        for name in os.listdir(at) if os.path.isdir(at) else ():
            shutil.copy(f"{trap}/secret", os.path.join(aside, name))
        os.rename(at, at + ".aside")
        os.symlink(aside, at)
        return
    for name in os.listdir(at):
        path, its = os.path.join(at, name), os.path.join(place, name)
        if os.path.isdir(path) and not os.path.islink(path):
            links(path, its)
        elif os.path.isfile(path) and not os.path.lexists(its):
            os.unlink(path)
            os.symlink(f"{trap}/secret", path)
for at, place in pairs:
    links(at, place)
"""


# Directories it copies, one on the way to such a one, and a single project's, which a user may have on another disk.
LINKED = {"the home copies": f"{STATE}/agent/homes", "the plugins' data": f"{STATE}/plugin-data", "the projects' data": f"{DATA}/data", "the directory the projects' data is in": DATA, "one project's data": f"{DATA}/data/kept"}


@pytest.mark.parametrize("which", LINKED)
def test_MIG_11_SEC_134_a_directory_to_copy_that_is_a_link_stops_it_before_anything_ends_and_is_named(host, which):
    """MIG-11, SEC-134 (decided by the lead on 2026-12-27; the requirement's sentence follows): in the place of a directory that is to be copied, of one on the way to it, or of a single project's data directory, there is a link, here to a directory of root's: the script, which follows none and leaves nothing out in silence, stops with exit status 1 and a message naming the link, before anything is another: no session was asked to end,
    every unit and container is as it was, nothing of what the link leads to is in the volume, and that is as it was. With the directory back in its place the script goes through."""
    at = LINKED[which]
    installed(host, SESSIONS)
    plant(host)
    host.sh("mkdir -p /root/theirs && echo of-roots-alone >/root/theirs/file && cp -r /root/theirs /root/copy && for d in claude/0a1b2c kept plugins/of-before data/kept; do mkdir -p /root/theirs/$d && cp /root/copy/file /root/theirs/$d/; done")
    host.sh(f"mv {at} {at}.aside && ln -s /root/theirs {at} && chown -h {UID} {at}")
    before, theirs, heard = snapshot(host), listing(host, "/root/theirs"), len(events(host))
    done = migrate(host)
    message = done.said.partition("❌ migrate-to-stack.py: ")[2]
    found = host.run(f"grep -rl of-roots-alone {KEPT} 2>/dev/null").said.split()
    assert not found, f"SEC-134: by the link {at} of NAME's root's files were copied: {found}"
    assert listing(host, "/root/theirs") == theirs, f"SEC-134: {differ(theirs, listing(host, '/root/theirs'))}"
    assert done.status == 1 and re.search(rf"{re.escape(at)}(?![\w/.-]*\w)", message) and "Traceback" not in done.said, f"MIG-11: it does not stop and name the link {at}: exit status {done.status}:\n{done.said[-2500:]}"
    assert not differ(before, snapshot(host)), f"MIG-11: with a link at {at}: {differ(before, snapshot(host))[:10]}"
    assert not [e for e in events(host)[heard:] if e["what"] in ("stop", "stopping")], "MIG-11: it ended a session or a unit first"
    host.sh(f"rm {at} && mv {at}.aside {at}")
    good(host, migrate(host), "with the directory back in its place")
