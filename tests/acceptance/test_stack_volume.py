"""One Docker volume for what the sandbox keeps, copied in once from the user's home (REQUIREMENTS.md › The services' containers: STK-21 to STK-27; › Runtime port: RTM-13; › Storage: STO-12; › Workspace mirror: MIR-01, MIR-04, MIR-05; › Plugins › data-mounts: DM-03; SECURITY.md: SEC-109, SEC-118), for step 5.1 of stage 5.

On a host of the test's own (stack_host.py: a real Docker under a real systemd) whose user has what an earlier version kept in the home (stack_volume.py). The first two rows of ARCHITECTURE.md's table "To be shown first" in stage 5 are shown here (the volume outlives what happens to the stack, with test_stack_docker_restart.py for what
install-host.sh does and test_stack_two_networks.py for Sysbox; the copy, and one that is cut short), and in test_stack_update.py with sessions of real earlier versions that run. What install.sh asks for in which order: test_stack_install.py.

A test that is about the copy begins on the host as it is between install-host.sh and ./install.sh (`before`); each other one with the stack up and the volume complete (`stack`)."""
import json
import re
import shlex
from concurrent.futures import ThreadPoolExecutor

import pytest

from acceptance import stack_host
from acceptance.stack_host import DATA, HOME, KEPT, KEYS, NAME, PARTS, STATE, UID, VOLUME, WORKSPACES, Up, answering, kept
from acceptance.stack_runs import Runs, inside, lay_out, mounted, names, project
from acceptance.stack_stub import IN_THE_STACK
from acceptance.stack_volume import catch, caught, differs, listing, plant
from acceptance.test_stack_docker_restart import MARKS, holds
from acceptance.test_stack_install import about, sizes

UNIT = "claude-sandbox-stack.service"
BULK = 600  # MB of a home copy, beside some thousand small files: the copy takes long enough to be caught in the middle
MIRROR = {"name": "mirror", "title": "mirror", "scope": "project", "priority": 60}
MIRRORS = "def register(api):\n    api.on_start(lambda run: run.workspace_mirror())\n"


@pytest.fixture(scope="module")
def host():
    """The host with the home of an earlier version (`.home` its listing), and the installers run on it."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        at = f"{shlex.quote(h.checkout)}/plugins/mirror"
        h.sh(f"mkdir -p {at} && cat >{at}/plugin.json", user=NAME, input=json.dumps(MIRROR))
        h.sh(f"cat >{at}/plugin.py", user=NAME, input=MIRRORS)
        lay_out(h)
        for name in ("kept", "other"):  # `kept`: the project whose data the home has already
            project(h, name, {"data-mounts": {"enabled": True}, "mirror": {"enabled": True}})
        plant(h, BULK)
        h.home = listing(h, "home")
        h.installed = h.install()
        h.volume = listing(h, "volume")
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up and its volume complete, whatever the test before left."""
    if host.installed.status == 0 and (set(host.ids()) != set(IN_THE_STACK) or host.run(f"test -e {KEPT}/complete").status != 0):
        done = host.install()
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
    ways = {"install.sh": lambda: run(stack.install), "stack.up": lambda: stack.ask("stack.up").get("error"), "a restart": lambda: stack.ask("stack.restart", service="sandbox").get("error"),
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
    for when, said in (("the run that copied", stack.installed.said), ("a later one", stack.install().said)):
        lines = [line for line in said.splitlines() if "sudo rm -rf" in line]
        assert len(lines) == 1 and all(at in lines[0].partition("sudo rm -rf")[2] for at in (STATE, WORKSPACES, DATA)), f"STK-26: {when}: {lines}"
        assert about(occupied(stack), lines[0]), f"STK-26: {when} names {sizes(lines[0])} bytes, and they hold {occupied(stack)}: {lines[0]}"


def occupied(host) -> int:
    return int(host.sh(f"du -s --total --block-size=1 {STATE} {WORKSPACES} {DATA} | tail -n 1").split()[0])


# --- STK-24: a copy that fails or is cut short -----------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", ["the container that copies is killed", "root's program is killed and the container goes on", "the machine goes down"])
def test_STK_24_a_copy_cut_short_starts_nothing_and_the_next_run_makes_it_good(before, what):
    """STK-24, STK-27, to be shown first: in the middle of the copy the container that makes it is killed, or root's program is (its container copying on, with nobody waiting for it), or the machine goes down: install.sh, where it still runs, stops with a message and exit status 1; no container of the stack is started, by root's
    unit neither, nor after a boot; the home is as it was. The next ./install.sh copies from nothing: what the half copy left is gone, and all is as in the home."""
    then = {"the container that copies is killed": "copier", "root's program is killed and the container goes on": "broker", "the machine goes down": "nothing"}[what]
    for _ in range(5):
        catch(before, then)
        with ThreadPoolExecutor(1) as beside:
            running = beside.submit(before.install)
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
    good(before, before.install(), f"the next run after {what}")
    left = before.sh(f"find {KEPT} -name of-the-half").split()
    assert not left, f"STK-24: it did not copy from nothing: {left}"


@pytest.mark.parametrize("how", ["a link", "somebody else's"])
def test_STK_24_SEC_109_a_directory_that_is_a_link_or_not_NAMEs_is_not_copied_and_nothing_starts(before, how):
    """STK-24, SEC-109 (ARCHITECTURE.md, The update to stage 5, The copy): in the place of ~/.agent-workspaces NAME has a link to a directory of root's, or there is one of another user's: install.sh stops with exit status 1 and names it; nothing it leads to is in the volume, and no container of the stack is started. Put back, the next run
    makes it good."""
    before.sh(f"mkdir -p /root/theirs && echo of-roots >/root/theirs/of-roots && mv {WORKSPACES} {WORKSPACES}.aside && " +
              (f"ln -s /root/theirs {WORKSPACES} && chown -h {UID} {WORKSPACES}" if how == "a link" else f"mkdir -m 755 {WORKSPACES} && echo of-ottos >{WORKSPACES}/of-roots && chown -R otto {WORKSPACES}"))
    try:
        done = before.install()
        assert done.status == 1 and WORKSPACES in done.said.partition("❌ install.sh: ")[2], f"STK-24: exit status {done.status}:\n{done.said[-2500:]}"
        nothing_started(before, f"with {how} in the place of a directory")
        assert not before.run(f"find {KEPT} -name of-roots 2>/dev/null").said.strip(), "SEC-109: what is root's or another user's was copied"
    finally:
        before.sh(f"rm -rf {WORKSPACES} && mv {WORKSPACES}.aside {WORKSPACES}")
    good(before, before.install(), "the run after it was put back")


# --- STK-25 ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_25_with_too_little_free_space_nothing_is_copied_or_started(before):
    """STK-25: Docker keeps its volumes on a file system of 64 MB (the host's /dev/shm, to which a link leads from Docker's own directory), and the home holds over 600 MB: install.sh stops with exit status 1 and a message that names both sizes; no container of the stack is started and the home is as it was. With room enough, the next run copies."""
    place = KEPT.partition(f"/{VOLUME}/")[0]
    before.sh(f"mkdir -p /dev/shm/volumes && mv {place} {place}.aside && ln -s /dev/shm/volumes {place}")
    try:
        free = int(before.sh(f"df --output=avail -B1 {place}/").split()[-1])
        assert free < 1 << 27, f"the check itself: {free} bytes are free"
        done = before.install()
        said = done.said.partition("❌ install.sh: ")[2]
        assert done.status == 1 and about(free, said) and about(occupied(before), said), f"STK-25: exit status {done.status}; {free} bytes are free, the home holds {occupied(before)}, and it names {sizes(said)}:\n{done.said[-2500:]}"
        nothing_started(before, "with too little free space")
        unchanged(before, "with too little free space")
    finally:
        before.docker("volume", "rm", "--force", VOLUME)
        before.sh(f"rm {place} && mv {place}.aside {place} && rm -rf /dev/shm/volumes")
    good(before, before.install(), "the run with room enough")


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
    good(before, before.install(), "the first run of install.sh")


# --- STK-22: what the volume outlives ----------------------------------------------------------------------------------------------------------------------------------------------------------

def anew(host) -> None:
    """install-host.sh with a template of another version, as an update of the checkout brings it."""
    file = f"{shlex.quote(host.checkout)}/src/broker/compose.yml"
    host.sh(f"sed -i 's/^x-claude-sandbox-version:.*/x-claude-sandbox-version: 9999/' {file}", user=NAME)
    try:
        assert host.install_host().status == 0 and host.install().status == 0
    finally:
        host.sh(f"git -C {shlex.quote(host.checkout)} checkout --quiet src/broker/compose.yml", user=NAME)
        assert host.install_host().status == 0 and host.install().status == 0


def killed(host) -> None:
    host.sh("systemctl kill --signal KILL docker.service; systemctl reset-failed docker.service; systemctl start docker.socket docker.service && systemctl restart " + UNIT)


EVENTS = {"install.sh run again": lambda h: h.install(), "install-host.sh run again": lambda h: h.install_host(), "a new template of the stack": anew, "Docker killed": killed, "the machine restarted": lambda h: h.reboot(),
          "every container of the stack removed": lambda h: (h.docker("rm", "--force", "--volumes", *h.ids().values()), h.ask("stack.up"))}


@pytest.mark.parametrize("event", EVENTS)
def test_STK_22_the_volume_outlives_what_happens_to_the_stack(stack, event):
    """STK-22, to be shown first: with a file in each of the volume's three directories: after each of these the files are there, and each service that has the directory has them. With Docker restarted by install-host.sh, Sysbox to install and another NAME: test_stack_docker_restart.py."""
    for file in MARKS:
        stack.sh(f"mkdir -p {kept(file).rpartition('/')[0]} && echo of-before >{kept(file)} && chown -R {UID} {kept(file).rpartition('/')[0]}")
    try:
        EVENTS[event](stack)
        assert stack.until(lambda: set(stack.ids()) == set(IN_THE_STACK), 90), f"STK-03: after {event} there run {sorted(stack.ids())}"
        answering(stack, 90)
        holds(stack, event)
    finally:
        stack.sh(f"rm -rf {' '.join(kept(file) for file in MARKS)}")


# --- DM-03, MIR-01, MIR-04, MIR-05, SEC-128: runs ---------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def runs(stack):
    assert stack.ids()
    made = Runs(stack)
    yield made
    made.end()


WRITES = "import json, os\nfor f in ('/data/of-the-agent', '/workspace/of-the-agent'):\n    open(f, 'w').write('by the agent')\nprint(json.dumps(sorted(os.listdir('/data'))))"


def writes(host, s) -> list[str]:
    done = host.sh(f"docker exec -i -u {UID} {s.agent} python3 -I -", input=WRITES)
    return json.loads(done)


def test_DM_03_MIR_01_MIR_04_what_an_agent_writes_is_in_the_volume_as_the_users_where_the_projects_later_runs_find_it(stack, runs):
    """DM-03, STK-21, STK-23, MIR-01, MIR-04, RTM-13, SEC-128: a run of the project whose data the home had finds at /data what was put there by hand before the update, and not what NAME puts there now; what its agent writes at /data and in its /workspace is in the project's directory and in the run's mirror in the stack's volume, NAME's, and those two directories
    alone are mounted there; nothing of it is in the home. The run over, its mirror is gone from the volume, and a later run of the project finds the data, one of another project's does not."""
    stack.sh(f"echo of-later >{DATA}/data/kept/of-later", user=NAME)
    try:
        before = listing(stack, "home")
        s = runs.start(project="kept").up()
        assert writes(stack, s) == ["by-hand", "of-the-agent", "sub"], "DM-03, STK-23, STK-26: at /data is not what the update copied there"
        has = mounted(stack, s.agent)
        assert has["/data"] == f"{DATA}/data/kept" and re.fullmatch(rf"{re.escape(WORKSPACES)}/widget-\d{{8}}-{s.run}", has["/workspace"]), f"RTM-13, MIR-01, SEC-128: {has}"
        for at in ("/data", "/workspace"):
            file = f"{kept(has[at])}/of-the-agent"
            assert stack.sh(f"stat -c %u {file}; cat {file}") == f"{UID}\nby the agent", f"DM-03: {at}"
        assert listing(stack, "home") == before, "STK-26, STK-21: the run wrote in the home"
        s.stop(), s.over()
        assert stack.until(lambda: stack.run(f"test -e {kept(has['/workspace'])}").status != 0, 60), "MIR-04: the mirror is in the volume still"
        assert inside(stack, runs.start(project="kept").up().agent, "import json, os; print(json.dumps(sorted(os.listdir('/data'))))") == ["by-hand", "of-the-agent", "sub"], "DM-03: the project's next run does not find it"
        assert writes(stack, runs.start(project="other").up()) == ["of-the-agent"], "DM-03: another project's run finds it"
    finally:
        stack.sh(f"rm -rf {DATA}/data/kept/of-later {kept(DATA)}/data/kept/of-the-agent; python3 -I -c 'import os; os.utime(\"{DATA}/data/kept\", ns=({stack.home[DATA + '/data/kept'][3]},) * 2)'")


# An image as the sandbox's run builds one, by its label, and the newest: the sandbox removes with it what another user wrote (ARCHITECTURE.md, Removing a volume), and it has no program to do so.
EMPTY = "FROM scratch\nLABEL claude-sandbox.inputs=empty\nCOPY Dockerfile /Dockerfile\n"


def texts(value) -> list[str]:
    """Every text in a JSON value."""
    return [value] if isinstance(value, str) else [t for one in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()) for t in texts(one)]


def test_MIR_05_MIR_04_the_command_that_a_mirror_which_stays_is_named_with_removes_it_and_nothing_else(stack, runs):
    """MIR-05, MIR-04: in a run's mirror lies what its container wrote as root, and the image that the sandbox removes such with can run nothing: the run over, the directory is there still and is named, with one command: that command, run by root as it is printed, removes this directory of the stack's volume, and nothing beside it."""
    s = runs.start(project="kept").up()
    writes(stack, s)
    stack.docker("exec", "-u", "0", s.agent, "sh", "-c", "umask 077; mkdir /workspace/of-roots && echo x >/workspace/of-roots/file")
    mirror = mounted(stack, s.agent)["/workspace"]
    assert stack.build("claude-agent:empty", EMPTY) == 0, "the check itself: the image is not built"
    stack.docker("create", "--name", "uses-the-empty-image", "claude-agent:empty", "nothing")  # or the run would remove it, as one of its old ones (INST-136)
    try:
        s.stop(), s.over(120)

        def said() -> list[str]:  # Docker's own words, which may have a line break, stand between the two
            text = "\n".join([*texts(json.loads(s.said())), stack.sh("journalctl --no-pager --output cat -t claude-sandbox-run -t claude-sandbox-sandbox")])
            return re.findall(rf"could not[^\n]*{re.escape(mirror)}.{{0,2000}}?\b(sudo [^\n]+)|{re.escape(mirror)}[^\n]*?\b(sudo [^\n]+)", text, re.S)
        assert stack.until(said, 60), f"MIR-05: no line names {mirror} and how to remove it: {s.said()[-2500:]}"
    finally:
        stack.sh("docker rm uses-the-empty-image; docker image rm claude-agent:empty")
    assert stack.run(f"test -e {kept(mirror)}/of-roots").status == 0, "the check itself: the mirror was removed"
    beside = stack.sh(f"find {KEPT} -maxdepth 3 -not -path '{kept(mirror)}*' -not -path '*/sessions/*' -not -path '*/runs/*' | sort")
    command = "".join(said()[0])
    stack.sh('sudo() { "$@"; }\n' + command)
    assert stack.run(f"test -e {kept(mirror)}").status != 0, f"MIR-05: it is there after `{command}`"
    assert stack.sh(f"find {KEPT} -maxdepth 3 -not -path '*/sessions/*' -not -path '*/runs/*' | sort") == beside, f"MIR-05: `{command}` removed more"


# --- STK-21: the home ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_21_with_the_old_directories_removed_the_sandbox_goes_on_and_makes_none_anew(stack, runs):
    """STK-21, STK-26: the old directories are gone, but for the service key and the tokens, which stay in the home until step 5.11: install.sh, a run with data and a mirror, and its end go on as before, with exit status 0, and nothing but those three is in the home after them."""
    stack.sh(f"mkdir /root/old && mv {WORKSPACES} {DATA} /root/old/ && mkdir /root/old/state && cd {STATE} && find . -mindepth 1 -maxdepth 1 -not -name service.key -not -name '*.token' -exec mv {{}} /root/old/state/ ';'")
    try:
        done = stack.install()
        assert done.status == 0, f"STK-26: {done.said[-2500:]}"
        s = runs.start(project="kept").up()
        writes(stack, s)
        s.stop(), s.over()
        there = set(stack.sh(f"find {STATE} {WORKSPACES} {DATA} -mindepth 1 2>/dev/null; true").splitlines())
        assert there == set(KEYS) and stack.run(f"ls -d {WORKSPACES} {DATA}").status != 0, f"STK-21: in the home there is again {sorted(there)}"
    finally:
        stack.sh(f"rm -rf {WORKSPACES} {DATA}; mv /root/old/.agent-workspaces {HOME}/; mv /root/old/claude-sandbox {DATA}; mv /root/old/state/* {STATE}/; rm -rf /root/old {kept(DATA)}/data/kept/of-the-agent")
