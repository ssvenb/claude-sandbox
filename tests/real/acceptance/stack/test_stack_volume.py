"""One Docker volume for what the sandbox keeps (REQUIREMENTS.md › The services' containers: STK-21, STK-22; › Runtime port: RTM-13; › Workspace mirror: MIR-01, MIR-04, MIR-05; › Plugins › data-mounts: DM-03; SECURITY.md: SEC-109, SEC-128), for step 5.1 of stage 5, on a host of the test's own (stack_host.py: a real Docker
under a real systemd) on which the sandbox is installed for the first time: the volume starts empty. What each service's container has of it: test_stack.py; where the broker takes a mount from: test_stack_broker.py; every kind of a run's containers: test_stack_boundaries.py; what an earlier version kept in the home: test_migration.py, on which nothing here depends.

The first row of ARCHITECTURE.md's table "To be shown first" in stage 5 is shown here (the volume outlives what happens to the stack), in test_stack_docker_restart.py (what install-host.sh does, Sysbox and Docker's restart among it) and in test_stack_two_networks.py (a volume and a secret of it in a container, one under Sysbox too)."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import DATA, GID, HOME_DATA, HOME_STATE, HOME_WORKSPACES, KEPT, NAME, PARTS, UID, VOLUME, WORKSPACES, Up, answering, kept
from real.acceptance.stack.stack_runs import Runs, inside, lay_out, mounted, project
from real.acceptance.stack.test_stack_docker_restart import MARKS, holds

UNIT = "claude-sandbox-stack.service"
MIRROR = {"name": "mirror", "title": "mirror", "scope": "project", "priority": 60}
MIRRORS = "def register(api):\n    api.on_start(lambda run: run.workspace_mirror())\n"


@pytest.fixture(scope="module")
def host():
    """The host with both installers run on it, and two projects with data and a mirror; `.first` what was in the volume then."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        at = f"{shlex.quote(h.checkout)}/plugins/mirror"
        h.sh(f"mkdir -p {at} && cat >{at}/plugin.json", user=NAME, input=json.dumps(MIRROR))
        h.sh(f"cat >{at}/plugin.py", user=NAME, input=MIRRORS)
        lay_out(h)
        for name in ("kept", "other"):
            project(h, name, {"data-mounts": {"enabled": True}, "mirror": {"enabled": True}})
        h.installed = h.install()
        h.first = h.run(f"find {KEPT} -mindepth 2 2>/dev/null").said.splitlines()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up, whatever the test before left."""
    if host.installed.status == 0 and set(host.ids()) != set(host.services):
        host.ask("stack.up")
    yield Up(host)


def at_home(host) -> set:
    """What there is of the sandbox's three directories in NAME's home."""
    return set(host.sh(f"find {HOME_STATE} {HOME_WORKSPACES} {HOME_DATA} -mindepth 1 2>/dev/null; ls -d {HOME_WORKSPACES} {HOME_DATA} 2>/dev/null; true").splitlines())


# --- STK-21 -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_21_a_first_installation_starts_with_an_empty_volume_and_keeps_nothing_in_the_home(stack):
    """STK-21: after both installers on a machine that had no sandbox: there is one Docker volume of the sandbox's, `claude-sandbox-<uid>`, with the three directories, NAME's alone; no mirror and no project's data is in it, and neither the service key nor a token; in the home there is nothing of what the
    sandbox keeps."""
    assert stack.ids()
    assert [v for v in stack.docker("volume", "ls", "--quiet").split() if "claude" in v] == [VOLUME], "STK-21: not one volume of that name"
    assert json.loads(stack.docker("volume", "inspect", VOLUME))[0]["Mountpoint"] == KEPT, "the check itself: the tests look for the volume elsewhere"
    assert stack.sh(f"stat -c '%u %a' {' '.join(f'{KEPT}/{part}' for part in PARTS.values())}").splitlines() == [f"{UID} 700"] * 3, "STK-21: the three directories in the volume are not NAME's alone"
    wrong = [path for path in stack.first if not path.startswith(f"{KEPT}/state/") or path.endswith((".key", ".token"))]
    assert stack.first and not wrong, f"STK-21: in the volume of a first installation there is {wrong or 'nothing at all'}"
    assert not at_home(stack), f"STK-21: in the home there is {sorted(at_home(stack))}"


def test_STK_21_SEC_109_what_lies_in_the_home_at_these_paths_is_nothing_to_the_stack(stack):
    """STK-21, SEC-109, SEC-128: NAME has directories with files in the home at the paths by which the sandbox called its own there, and then links to root's in their place: `stack.up`, a service made anew and root's unit mind neither: the services have the volume's, with what they kept there, and nothing of the home comes into it."""
    stack.sh(f"install -d -o {UID} -g {GID} -m 700 {kept(DATA)}/data {kept(DATA)}/data/new && echo of-a-run >{kept(DATA)}/data/new/file && chown {UID}:{GID} {kept(DATA)}/data/new/file; mkdir -m 755 /srv/trap && echo of-roots >/srv/trap/of-roots")
    stack.sh(f"mkdir -p {HOME_DATA}/data/new {HOME_WORKSPACES} {HOME_STATE}/plugin-data && touch {HOME_DATA}/data/new/of-the-home {HOME_WORKSPACES}/of-the-home {HOME_STATE}/plugin-data/of-the-home", user=NAME)
    ways = {"stack.up": lambda: stack.ask("stack.up").get("error"), "a restart": lambda: stack.ask("stack.restart", container="sandbox").get("error"),
            "root's unit": lambda: done.said if (done := stack.run(f"systemctl restart {UNIT}")).status else ""}
    try:
        for links in (False, True):
            if links:
                stack.sh(f"for d in {HOME_DATA} {HOME_WORKSPACES} {HOME_STATE}/plugin-data; do rm -r $d; ln -s /srv/trap $d; done")
            for name, way in ways.items():
                assert not (why := way()), f"STK-21: {name} fails with {'links' if links else 'directories'} at these places of the home: {why}"
                answering(stack)
                found = stack.sh(f"find {KEPT} -name of-the-home -o -name of-roots").split()
                assert not found, f"STK-21: {name} brought from the home {found}"
                assert stack.sh(f"docker exec claude-sandbox-sandbox-1 cat {DATA}/data/new/file") == "of-a-run\n", f"STK-22: after {name} what was kept is gone"
    finally:
        stack.sh(f"rm -rf {HOME_DATA} {HOME_WORKSPACES} {HOME_STATE}/plugin-data /srv/trap {kept(DATA)}/data/new")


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
        assert stack.until(lambda: set(stack.ids()) == set(stack.services), 90), f"STK-03: after {event} there run {sorted(stack.ids())}"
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
    """DM-03, STK-21, MIR-01, MIR-04, RTM-13, SEC-128: a run finds at /data nothing of what NAME put into the home at that path; what its agent writes at /data and in its /workspace is in the project's directory and in the run's mirror in the stack's volume, NAME's, and those two directories
    alone are mounted there; nothing of it is in the home. The run over, its mirror is gone from the volume, and a later run of the project finds the data, one of another project's does not."""
    stack.sh(f"mkdir -p {HOME_DATA}/data/kept && echo by-hand >{HOME_DATA}/data/kept/by-hand", user=NAME)
    before = at_home(stack)
    try:
        s = runs.start(project="kept").up()
        assert writes(stack, s) == ["of-the-agent"], "DM-03, STK-21: at /data is what lies in the home"
        has = mounted(stack, s.agent)
        assert has["/data"] == f"{DATA}/data/kept" and re.fullmatch(rf"{re.escape(WORKSPACES)}/widget-\d{{8}}-{s.run}", has["/workspace"]), f"RTM-13, MIR-01, SEC-128: {has}"
        for at in ("/data", "/workspace"):
            file = f"{kept(has[at])}/of-the-agent"
            assert stack.sh(f"stat -c %u {file}; cat {file}") == f"{UID}\nby the agent", f"DM-03: {at}"
        s.stop(), s.over()
        assert stack.until(lambda: stack.run(f"test -e {kept(has['/workspace'])}").status != 0, 60), "MIR-04: the mirror is in the volume still"
        assert inside(stack, runs.start(project="kept").up().agent, "import json, os; print(json.dumps(sorted(os.listdir('/data'))))") == ["of-the-agent"], "DM-03: the project's next run does not find it"
        assert writes(stack, runs.start(project="other").up()) == ["of-the-agent"] and stack.sh(f"find {kept(DATA)}/data -name of-the-agent | wc -l").strip() == "2", "DM-03: the two projects share their data"
        assert at_home(stack) == before, f"STK-21: the runs left in the home {sorted(at_home(stack) - before)}"
    finally:
        stack.sh(f"rm -rf {HOME_DATA} {kept(DATA)}/data/kept/of-the-agent {kept(DATA)}/data/other")


# In the agent's container, as the user: what lies in its home that the test or the user has written, and a word of the agent's own there.
AT_HOME = """import json, os, sys
top, word = "/home/node/.claude", sys.argv[1]
found = {}
for at, _, files in os.walk("/home/node"):
    for name in files:
        try:
            text = open(os.path.join(at, name), errors="replace").read()
        except OSError:
            continue
        found.update({os.path.join(at, name): w for w in ("of-nina-alone", "of-the-agent") if w in text})
if word:
    open(top + "/of-the-agent.md", "w").write(word)
print(json.dumps({"found": found, "uid": [os.getuid(), os.stat(top).st_uid]}))"""


def test_AGT_96_AGS_02_AGS_06_USR_01_a_run_has_a_home_of_its_agents_in_the_volume_and_nothing_of_the_users(stack, runs):
    """AGT-96, AGS-02, AGS-06, USR-01, STK-21, STK-40: the containers' home is /home/sandbox, the user's another, and in the user's lie files of the same agent's: a run of the agent comes up all the same; its agent's container has the run's own home copy at /home/node/.claude, a directory of the stack's volume,
    the user's to write, and nothing of what lies in the user's home; what the agent writes there is there again as the run is resumed, and another run has none of it; the user's own files are as they were."""
    theirs = f"{stack_host.HOME}/.claude"
    stack.sh(f"umask 077; mkdir -p {theirs} && echo of-nina-alone | tee {theirs}/CLAUDE.md {theirs}/settings.json {stack_host.HOME}/.claude.json >/dev/null", user=NAME)
    look = lambda: stack.sh(f"cd {stack_host.HOME} && find .claude .claude.json -type f -exec sha256sum {{}} + | sort")  # noqa: E731
    before = look()

    def home(s, word: str = "") -> dict:
        assert mounted(stack, s.agent).get("/home/node/.claude", "").startswith(f"{stack_host.STATE}/agent/homes/claude/{s.run}"), f"AGS-02, AGT-96: {mounted(stack, s.agent)}"
        return json.loads(stack.sh(f"docker exec -i -u {UID} {s.agent} python3 -I - '{word}'", input=AT_HOME))
    try:
        s = runs.start().up()
        said = home(s, "of-the-agent")
        assert said == {"found": {}, "uid": [UID, UID]}, f"USR-01, AGS-02: a new run's agent finds {said}"
        s.stop(), s.over()
        again = home(runs.start(s.run, resume=True).up())
        assert again["found"] == {"/home/node/.claude/of-the-agent.md": "of-the-agent"}, f"AGS-06: the run resumed finds {again}"
        assert home(runs.start().up())["found"] == {}, "AGS-02: another run has this one's home"
        assert look() == before, "USR-01: the user's own files are others"
    finally:
        stack.sh(f"rm -rf {theirs} {stack_host.HOME}/.claude.json")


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
            text = "\n".join([*texts(json.loads(s.said())), stack.sh("journalctl --no-pager --output cat -t claude-sandbox-sandbox")])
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
