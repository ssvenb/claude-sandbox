"""The two containers of the stack that are no service's, on a real Docker under a real systemd (stack_host.py, stack_runs.py): the user's executor, the only one that sees the user's home, with what root's program makes of the stack's options, and the sweep, for steps 5.6 and 5.7 of stage 5 (REQUIREMENTS.md › Services ›
The services' containers: STK-06, STK-27, STK-28, STK-30; › Jobs: JOB-03, JOB-06; › The user's own files: USR-10, USR-20 to USR-22; › Service daemons: SVC-61, SVC-65; › The sandbox service: SBX-55; › The runs' networks: NET-09; › Installation and running: INST-88, INST-90, INST-93, INST-95; SECURITY.md: SEC-108 to SEC-110, SEC-122,
SEC-129). What install.sh works out and hands over is seen in test_stack_options.py; an agent's sign-in: test_stack_sign_in.py.

Three of its tests show what the step rests on (ARCHITECTURE.md, To be shown first in stage 5), in the container itself: a directory mounted from the home is the same on both sides, for a file replaced by a rename and for a lock; and a file mounted by itself is the old one, whole, once another took its place.

One host for the file, on which install.sh has run once; each test leaves the stack as it found it."""
import json
import re
import shlex
import subprocess

import pytest

from acceptance import stack_host
from acceptance.services import EXECUTORS_LINES
from acceptance.stack_host import GID, HOME, NAME, STATE, UID, Up, confined, kept
from real.acceptance.stack.stack_runs import GROUP, PROJECT, Runs, inside, lay_out, names
from acceptance.stack_stub import texts
from acceptance.sweeping import LINES

EXECUTOR, SWEEP = "claude-sandbox-user-executor-1", "claude-sandbox-sweep-1"
SETTINGS, CLAUDE = f"{HOME}/.config/claude-sandbox", f"{HOME}/.claude"
EXTRA = f"{HOME}/files of a project"  # what `--mount` names
READ = {f"{HOME}/.copilot", f"{HOME}/.config/gcloud", f"{HOME}/.claude.json", EXTRA}
SECRET = "of-nina-alone $HOME \"q\" 'x' \x0c\u2028."  # what `--env` names, a secret maybe (INST-95); its last but one ends a line for Python's splitlines() alone (INST-88)
OTTO = "otto"


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        # As a boot between the two installers would (STK-27).
        h.early = h.run("systemctl start claude-sandbox-stack.service", timeout=180), h.docker("ps", "--all", "--format", "{{.Names}}").split(), h.sh("journalctl --no-pager -o cat -u claude-sandbox-stack.service")
        lay_out(h)
        h.sh(f"""umask 077; mkdir -p {HOME}/.ssh {HOME}/.copilot {HOME}/.config/gcloud {CLAUDE} {shlex.quote(EXTRA)}
echo of-the-home >{HOME}/.ssh/id; echo of-the-home >{HOME}/notes.txt; echo of-the-home >{HOME}/.config/other; echo '{{"mcpServers": {{"first": {{}}}}}}' >{HOME}/.claude.json; echo of-claude >{CLAUDE}/file""", user=NAME)
        h.installed = h.install("--env", "MY_SECRET", "--mount", EXTRA, env={"MY_SECRET": SECRET})
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up, by the options install.sh handed over; brought up so again where a test left it otherwise."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        host.install("--env", "MY_SECRET", "--mount", EXTRA, env={"MY_SECRET": SECRET}) if set(running(host)) != set(host.services) or options(host) != host.first else None


@pytest.fixture(autouse=True)
def first(host):
    """The options as install.sh handed them over the first time."""
    if not hasattr(host, "first") and host.installed.status == 0:
        host.first = options(host)


def options(host) -> dict:
    said = host.ask("stack.status")
    return said.get("result", {}).get("options", said)


def running(host) -> list:
    return [n for n, c in host.ask("stack.status").get("result", {}).get("containers", {}).items() if c["running"]]


def its_mounts(host, name: str) -> dict:
    return {m["Destination"]: m["RW"] for m in json.loads(host.docker("inspect", name))[0]["Mounts"] if m["Type"] == "bind" and (at := m["Destination"]) and (at == "/usr/local/share/ca-certificates" or not stack_host.of_itself(at))}


def run_in(host, name: str, *command, **more):
    return host.run(shlex.join(["docker", "exec", *(["-i"] if "input" in more else []), name, *command]), **more)


@pytest.fixture
def runs(host):
    r = Runs(host)
    yield r
    r.end()


# --- STK-27: before there are options -------------------------------------------------------------------------------------------------------------------------

def test_STK_27_before_the_first_install_sh_roots_unit_starts_no_container_and_names_it(host):
    """STK-27, STK-03: install-host.sh has run and ./install.sh never: root's unit, started as a boot does, fails, there is no container, running or not, and its message in the journal names ./install.sh, which then brings the stack up all the same."""
    done, containers, said = host.early
    assert done.status != 0 and not containers, f"STK-27: exit status {done.status}, and there are {containers}: {said[-1500:]}"
    assert "install.sh" in said.replace("install-host.sh", ""), f"STK-27: ./install.sh is not named: {said[-1500:]}"
    assert host.installed.status == 0 and {"user-executor", "sweep"} <= set(running(host)), f"STK-06: after it ./install.sh does not bring the stack up: {host.installed.said[-1500:]}"


# --- STK-30, SEC-110, SEC-129, USR-20: what the container is and has ----------------------------------------------------------------------------------------------

def test_STK_30_SEC_110_SEC_129_USR_20_the_users_executor_has_of_the_home_what_is_mounted_and_no_more(stack):
    """STK-30, SEC-110, SEC-129, USR-20, SVC-33: the container is NAME's with nothing to gain, and writes to /tmp, the settings directory and claude's config directory alone; it has these, copilot's directory, gcloud's, ~/.claude.json and the directory that `--mount` names, each at its path, the last four read-only, beside its token and the environment file;
    no key, no other's token, no other file of the home, no socket; it listens on no address."""
    confined(stack, EXECUTOR, [SETTINGS, CLAUDE])
    mounts = its_mounts(stack, EXECUTOR)
    beside = {at: rw for at, rw in mounts.items() if at not in {SETTINGS, CLAUDE, *READ, "/usr/local/share/ca-certificates"}}
    assert {at: mounts.get(at) for at in (SETTINGS, CLAUDE, *READ)} == {SETTINGS: True, CLAUDE: True, **dict.fromkeys(READ, False)}, f"USR-20: {mounts}"
    assert sorted(at.rpartition("/")[2] for at in beside) == ["environment", "executor.token"] and not any(beside.values()), f"STK-14, SVC-33: {beside}"
    seen = run_in(stack, EXECUTOR, "grep", "-rl", "of-the-home", HOME).said + run_in(stack, EXECUTOR, "find", "/", "-xdev", "-name", "*.sock").said
    assert "of-the-home" not in seen and "/.ssh" not in seen and "notes.txt" not in seen and ".sock" not in seen, f"SEC-129: {seen}"
    assert run_in(stack, EXECUTOR, "cat", f"{EXTRA}/../notes.txt").status != 0
    listens = inside(stack, EXECUTOR, "import json\nprint(json.dumps([l.split()[1] for f in ('tcp', 'tcp6') for l in open('/proc/net/' + f).read().splitlines()[1:] if l.split()[3] == '0A' and not l.split()[1].startswith('0B00007F')]))")
    assert listens == [], f"SEC-129, JOB-05: it listens on {listens}"


def test_SEC_129_no_other_container_has_a_directory_of_the_home_that_is_the_users_own(stack, runs):
    """SEC-129: with a run up: what the services, the sweep and the run's containers have mounted of the home is the sandbox's own state (and, of the sweep, its token and the environment file); in none is the settings directory, a login or anything else of NAME's own."""
    runs.start().up()
    state = (STATE, f"{HOME}/.agent-workspaces", f"{HOME}/.local/share/claude-sandbox", f"{SETTINGS}/environment")
    wrong = {name: found for name in names(stack) if name != EXECUTOR and (found := [at for at in its_mounts(stack, name) if at.startswith(HOME) and not any(at == s or at.startswith(s + "/") for s in state)])}
    assert not wrong, f"SEC-129: {wrong}"


def test_JOB_03_no_process_of_the_users_executor_or_the_sweep_is_on_the_host_itself(stack):
    """JOB-03, STK-30: the programs of both run in their containers alone: no process of NAME's of theirs is outside."""
    inner = {pid for c in names(stack) for pid in stack.run(f"docker top {shlex.quote(c)} -eo pid").said.split()[1:]}
    there = [line for line in stack.sh("ps -eo pid,args --no-headers").splitlines() if re.search(r"driver/host/executor\.py|--sweep-runs", line) and line.split()[0] not in inner and "ps -eo" not in line]
    assert not there, f"JOB-03: on the host itself: {there}"


# --- INST-88, INST-90, INST-93, INST-95: the environment file ------------------------------------------------------------------------------------------------------

def test_INST_93_INST_95_SEC_122_the_environment_file_is_its_readers_alone_and_in_no_definition(stack):
    """INST-93, INST-95, STK-28: in the executor's and the sweep's container the environment file is NAME's to read, mode 0400, with the variable that `--env` named, each character as it is; on the host it lies where root alone can reach it; neither the variable nor its value is in a container's
    definition, in what `stack.status` says or in a file of the stack's that NAME can read; no service's container has the file."""
    for name in (EXECUTOR, SWEEP):
        [at] = [at for at in its_mounts(stack, name) if at.endswith("/environment")]
        assert run_in(stack, name, "stat", "-c", "%a %u", at).said.split() == ["400", str(UID)], f"INST-93: {name}"
        text = run_in(stack, name, "cat", at).said
        assert sorted(text.removesuffix("\n").split("\n")) == sorted(["SANDBOX_HOST_NAME=box", f"MY_SECRET={SECRET}"]), f"INST-88: {text!r}"
    for name in names(stack):
        definition = json.dumps(json.loads(stack.docker("inspect", name)))
        assert "MY_SECRET" not in definition and "of-nina-alone" not in definition, f"INST-95: the variable is in the definition of {name}"
    assert "of-nina-alone" not in json.dumps(stack.ask("stack.status")), "STK-08: `stack.status` says a secret"
    kept = stack.sh("grep -rl of-nina-alone /var/lib/claude-sandbox /run/claude-sandbox-stack /etc/claude-sandbox 2>/dev/null; true").splitlines()
    assert [k for k in kept if k.startswith("/var/lib/claude-sandbox/")], f"STK-28: root keeps it nowhere: {kept}"
    for path in kept:
        for who in (NAME, OTTO):
            assert stack.run(f"cat {shlex.quote(path)}", user=who).status != 0, f"INST-93: {who} reads {path}"
    services = [n for n in names(stack) if n not in (EXECUTOR, SWEEP, "claude-sandbox-orchestrator-1")]
    assert not [n for n in services if [at for at in its_mounts(stack, n) if at.endswith("/environment")]], "INST-95, SVC-07: a service has the environment file"


def test_USR_10_INST_90_the_runs_plan_is_worked_out_in_the_container_by_its_environment_file(stack, runs):
    """USR-10, USR-02, INST-90: a run that is started with another SANDBOX_HOST_NAME has the host's name, as the environment file has it; the plugin's settings are those of the settings directory that is mounted, changed since the container was made."""
    stack.sh(f"cat >{SETTINGS}/projects/named.json", user=NAME, input=json.dumps({"group": GROUP, "repo": "https://github.com/o/widget.git", "plugins": {"probe": {"enabled": True, "host": "written-just-now"}}}))
    env = runs.start(project="named", env={"SANDBOX_HOST_NAME": "of-the-starter"}).up().probe()["env"]
    assert env.get("SANDBOX_HOST_NAME") == "box" and env.get("PROBE_HOST") == "written-just-now", f"USR-10: {env.get('SANDBOX_HOST_NAME')}, {env.get('PROBE_HOST')}"


# --- to be shown first: the mounts --------------------------------------------------------------------------------------------------------------------------------------

LOCKED = """import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("free")
except OSError:
    print("held")
"""
HOLDS = """import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX)
print("has it", flush=True)
sys.stdin.read()
"""


def test_USR_20_AGS_13_a_directory_of_the_home_is_the_same_on_both_sides(stack):
    """USR-20, AGS-13 (To be shown first): in claude's config directory a file that the host replaces by a rename is the new one in the container at once, and the other way round; an exclusive lock (`flock`) that a program of the host has on the directory holds in the container, and one taken in the container on the host."""
    there = lambda: run_in(stack, EXECUTOR, "cat", f"{CLAUDE}/file").said  # noqa: E731
    try:
        assert there() == "of-claude\n"
        stack.sh(f"echo renamed-here >{CLAUDE}/new && mv {CLAUDE}/new {CLAUDE}/file", user=NAME)
        assert there() == "renamed-here\n", "USR-20: the container has the file of before"
        assert run_in(stack, EXECUTOR, "sh", "-c", f"echo renamed-there >{CLAUDE}/new && mv {CLAUDE}/new {CLAUDE}/file").status == 0
        assert stack.sh(f"cat {CLAUDE}/file; stat -c %U {CLAUDE}/file", user=NAME).split() == ["renamed-there", NAME], "USR-20: the host has the file of before"
        on_the_host = lambda: stack.sh(f"python3 -I - {CLAUDE}", user=NAME, input=LOCKED).strip()  # noqa: E731
        in_there = lambda: run_in(stack, EXECUTOR, "python3", "-I", "-", CLAUDE, input=LOCKED).said.strip()  # noqa: E731
        assert (on_the_host(), in_there()) == ("free", "free"), "the check itself"
        for holder, looks in ((["-u", NAME, stack.id, "python3"], in_there), ([stack.id, "docker", "exec", "-i", EXECUTOR, "python3"], on_the_host)):
            held = subprocess.Popen(["docker", "exec", "-i", *holder, "-I", "-c", HOLDS, CLAUDE], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            try:
                assert held.stdout.readline() == b"has it\n", "the check itself: the lock is not taken"
                assert looks() == "held", "AGS-13: a lock on the directory does not hold on the other side"
            finally:
                held.stdin.close()
                held.wait(30)
            assert looks() == "free", "AGS-13: the lock outlives who had it"
    finally:
        stack.sh(f"echo of-claude >{CLAUDE}/file", user=NAME)


def test_USR_22_a_file_directly_in_the_home_is_the_one_of_the_containers_last_start_and_whole(stack):
    """USR-22 (To be shown first): ~/.claude.json, replaced by a rename on the host as Claude Code replaces it, is in the container what it was, whole; after `stack.restart` of the executor's container it is the new one."""
    old, new = '{"mcpServers": {"first": {}}}\n', '{"mcpServers": {"first": {}, "second": {}}}\n'
    there = lambda: run_in(stack, EXECUTOR, "cat", f"{HOME}/.claude.json").said  # noqa: E731
    try:
        assert there() == old, "the check itself"
        stack.sh(f"cat >{HOME}/.claude.json.tmp.1 && mv {HOME}/.claude.json.tmp.1 {HOME}/.claude.json", user=NAME, input=new)
        assert there() == old, "USR-22: not as it was when the container was started"
        assert "result" in stack.ask("stack.restart", container="user-executor")
        assert there() == new, "USR-22: a restart does not bring the new one"
    finally:
        stack.sh(f"cat >{HOME}/.claude.json.tmp.1 && mv {HOME}/.claude.json.tmp.1 {HOME}/.claude.json", user=NAME, input=old)
        stack.ask("stack.restart", container="user-executor")


# --- USR-21 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_USR_21_a_file_outside_the_mounts_refuses_the_run_naming_it_and_mount(stack, runs):
    """USR-21, USR-20: a project's file that PROJECT_CONFIG_FILE names lies in no mount; and a project's file in the settings directory is a link that leads out of every mount: the run is refused with a message that names the path, that the sandbox sees only what ./install.sh mounted, and `--mount DIR`. A link that leads into the
    directory that `--mount` names starts one."""
    text = stack.sh(f"cat {SETTINGS}/projects/{PROJECT}.json", user=NAME)
    away = f"{HOME}/away"
    stack.sh(f"mkdir -p {away} && tee {away}/far.json {shlex.quote(EXTRA)}/near.json >/dev/null && ln -sf {away}/far.json {SETTINGS}/projects/leads-out.json && ln -sf {shlex.quote(EXTRA)}/near.json {SETTINGS}/projects/leads-in.json", user=NAME, input=text)
    try:
        by_its_file = stack.run(f"{shlex.quote(stack.checkout)}/run.sh --chat", user=NAME, env={"PROJECT_CONFIG_FILE": f"{away}/far.json"}, timeout=120)
        assert by_its_file.status == 1, f"USR-21: a run was started by a file that the sandbox does not see: {by_its_file}"
        by_a_link = runs.asked(project="leads-out")
        assert "error" in by_a_link, f"USR-21: a run was started by a file that the sandbox does not see: {by_a_link}"
        for said, path in ((by_its_file.said, f"{away}/far.json"), (by_a_link["error"], f"{SETTINGS}/projects/leads-out.json")):
            assert path in said and "./install.sh" in said and "--mount" in said, f"USR-21: {said[-1500:]}"
        runs.start(project="leads-in").up()
    finally:
        stack.sh(f"rm -rf {away} {SETTINGS}/projects/leads-out.json {SETTINGS}/projects/leads-in.json", user=NAME)


# --- JOB-03, STK-06, STK-28: when it is made anew ----------------------------------------------------------------------------------------------------------------------------

def test_JOB_03_STK_06_STK_28_another_option_or_directory_makes_the_containers_that_have_it_anew_and_no_other(stack):
    """JOB-03, STK-06, STK-28: nothing changed: no container made anew. Another value of a variable that `--env` names: those that have the environment file, the orchestrator driver's among them, and no service's. One more directory mounted: the executor's alone, which has it then; and as long as install.sh hands over no others, `stack.up` without options goes by these. A mounted
    directory replaced by another one: the executor's alone, with the new one."""
    def changed(do) -> set:
        before = stack.ids()
        do()
        return {n for n, i in stack.ids().items() if i != before[n]}

    def installed(*more, secret=SECRET):
        done = stack.install("--env", "MY_SECRET", "--mount", EXTRA, *more, env={"MY_SECRET": secret})
        assert done.status == 0, done.said[-2500:]
    more = f"{HOME}/one more"
    stack.sh(f"mkdir -p {shlex.quote(more)}", user=NAME)
    try:
        assert changed(installed) == set(), "INST-25: made anew though nothing changed"
        assert changed(lambda: installed(secret="another")) == {"user-executor", "sweep", "orchestrator"}, "JOB-03: the environment file is another"
        assert changed(lambda: installed("--mount", more, secret="another")) == {"user-executor"}, "JOB-03: what is mounted is another"
        assert changed(lambda: stack.ask("stack.up")) == set() and its_mounts(stack, EXECUTOR).get(more) is False, "STK-28: `stack.up` without options does not go by those it has"
        stack.sh(f"mv {CLAUDE} {CLAUDE}.aside && cp -a {CLAUDE}.aside {CLAUDE} && echo of-another >{CLAUDE}/file", user=NAME)
        assert changed(lambda: stack.ask("stack.up")) == {"user-executor"}, "JOB-03, STK-06: a mounted directory is another"
        assert run_in(stack, EXECUTOR, "cat", f"{CLAUDE}/file").said == "of-another\n"
    finally:
        stack.sh(f"[ ! -d {CLAUDE}.aside ] || {{ rm -rf {CLAUDE}; mv {CLAUDE}.aside {CLAUDE}; }}", user=NAME)
        installed()


def test_JOB_06_without_it_a_run_is_refused_naming_it(stack, runs):
    """JOB-06, USR-02: the executor's container is stopped: a run's start is refused, naming the command that shows its lines, which are there."""
    stack.docker("stop", EXECUTOR)
    try:
        said = runs.asked()
        assert EXECUTORS_LINES in said.get("error", ""), f"JOB-06: {said}"
        assert stack.sh(EXECUTORS_LINES.removeprefix("sudo ") + " --no-pager -o cat | tail -1").strip(), "STK-11: it has no lines"
    finally:
        assert "result" in stack.ask("stack.up")
    runs.start().up()


# --- SEC-122, SEC-109: the options that are not taken ------------------------------------------------------------------------------------------------------------------------------

def mount(path: str, source: str | None = None, write: bool = False) -> dict:
    return {"mounts": [{"path": path, "source": source or path, "write": write}]}


WRONG = {"an option there is not": {"volumes": ["/:/host"]}, "a compose file": {"file": f"{HOME}/planted/compose.yml"}, "the home": mount(HOME), "above the home": mount("/home"), "the root": mount("/"), "the home by its source alone": mount(EXTRA, HOME),
         "one of the image's own": mount("/etc"), "over the sandbox's code": mount("/opt/claude-sandbox/src", EXTRA), "over a program": mount("/usr/bin", EXTRA), "another user's": mount("/srv/of-otto"), "below another user's": mount("/srv/of-otto/of-nina"), "a link": mount(f"{HOME}/a-link"),
         "on the way a link": mount(f"{HOME}/a-link/sub"), "not there": mount(f"{HOME}/nowhere"), "with `..`": mount(f"{EXTRA}/../.ssh"), "not absolute": mount("notes"), "with a line break": mount(f"{EXTRA}\nx"), "Docker's socket": mount("/run/docker.sock"), "no list": {"mounts": "/"}, "no field more": {"mounts": [{"path": EXTRA, "source": EXTRA, "write": False, "z": 1}]},
         "a service left out": {"without": ["agent"]}, "the user's executor left out": {"without": ["user-executor"]}, "a driver there is not left out": {"without": ["nobodys"]}, "the web server alone left out": {"without": ["web-server"]}, "no list of drivers": {"without": "orchestrator"},
         "a line that is no variable": {"environment": "SANDBOX_HOST_NAME=box\nnothing\n"}, "a name with a space": {"environment": "A B=1\n"}, "a NUL": {"environment": "A=\0\n"}, "no text": {"environment": ["A=1"]}}


@pytest.mark.parametrize("which", WRONG)
def test_SEC_122_SEC_109_an_option_that_is_not_to_be_is_refused_and_nothing_is_another(stack, which):
    """SEC-122, SEC-109, SEC-108: refused, naming the option (the path, for a mount), and the stack and the options it has are as they were; the containers those of before."""
    stack.sh(f"mkdir -p /srv/of-otto/of-nina && chown {OTTO} /srv/of-otto && chown {NAME} /srv/of-otto/of-nina && ln -sfn {shlex.quote(EXTRA)} {HOME}/a-link && mkdir -p {shlex.quote(EXTRA)}/sub && chown -R {UID}:{GID} {shlex.quote(EXTRA)}")
    before, had = stack.ids(), options(stack)
    [(name, value)] = WRONG[which].items()
    said = stack.ask("stack.up", **stack.options_with(**WRONG[which]))
    assert said.get("refused") is True, f"SEC-122: {which}: {said}"
    path = value[0]["path"] if name == "mounts" and isinstance(value, list) else None
    assert name in said["error"] or path and path.splitlines()[0] in said["error"], f"SEC-122: the option is not named: {said}"
    assert options(stack) == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"
    assert "result" in stack.ask("stack.up") and stack.ids() == before, f"SEC-122: {which}: what was refused is gone by all the same"


# --- SEC-122, STK-28: the flags as they were typed ------------------------------------------------------------------------------------------------------------------------------------

def test_STK_28_INST_161_the_flags_are_kept_as_they_were_typed_and_hold_no_value_of_a_variable(stack):
    """STK-28, INST-161, SEC-122: `stack.status` hands `./install.sh` the option `flags`: `--env` with the variable's name, `--mount` with the directory and `--skip` with the driver as they were typed, each a text, and the variable's value nowhere. A run without the first two has the option without them."""
    its = texts(options(stack).get("flags"))
    assert {"MY_SECRET", EXTRA, "web"} <= set(its) and {"env", "mount", "skip"} <= {str(t).lstrip("-") for t in its} and all(isinstance(t, str) for t in its), f"STK-28: flags: {options(stack).get('flags')}"
    assert "of-nina-alone" not in json.dumps(its), "SEC-122: a variable's value is among the flags"
    try:
        done = stack.install()
        assert done.status == 0, done.said[-2500:]
        assert not {"MY_SECRET", EXTRA} & set(texts(options(stack).get("flags"))), f"INST-161: flags of the run before: {options(stack)['flags']}"
    finally:
        stack.install("--env", "MY_SECRET", "--mount", EXTRA, env={"MY_SECRET": SECRET})


def other(what, old: str, new):
    """`what` with `new` wherever it has the text `old`, as a name with its dashes or without them; a name of an object too."""
    one = lambda t: new if t == old else "--" + new if isinstance(new, str) and t == "--" + old else t  # noqa: E731
    if isinstance(what, dict):
        return {one(k) if isinstance(new, str) else k: other(v, old, new) for k, v in what.items()}
    return [other(v, old, new) for v in what] if isinstance(what, list) else one(what)


WRONG_FLAGS = {"a flag ./install.sh does not know": ("mount", "privileged"), "a line break": (EXTRA, f"{EXTRA}\nx"), "a carriage return": (EXTRA, f"{EXTRA}\rx"), "a NUL": (EXTRA, f"{EXTRA}\0"),
               "a terminal's control sequence": (EXTRA, f"{EXTRA}\x1b[2J"), "a DEL": (EXTRA, f"{EXTRA}\x7f"), "a value without an end": (EXTRA, "/" + "x" * 20_000), "a number for a value": (EXTRA, 5), "an object for a value": (EXTRA, {"a": "b"})}


@pytest.mark.parametrize("which", [*WRONG_FLAGS, "a text for all of them", "a number for all of them"])
def test_SEC_122_flags_that_are_not_to_be_are_refused_and_nothing_is_another(stack, which):
    """SEC-122: the option `flags` as install.sh handed it over, but for one thing: refused, naming the option; the stack and the options it has are as they were."""
    before, had = stack.ids(), options(stack)
    assert EXTRA in texts(had.get("flags")), f"STK-28: the flags that were typed are not in the option: {had.get('flags')}"
    if which in WRONG_FLAGS:
        wrong = other(had["flags"], *WRONG_FLAGS[which])
        assert wrong != had["flags"], "the check itself: nothing of it is changed"
    else:
        wrong = "--mount /" if "text" in which else 5
    said = stack.ask("stack.up", **stack.options_with(flags=wrong))
    assert said.get("refused") is True and "flags" in said["error"], f"SEC-122: {which}: {said}"
    assert options(stack) == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"


# --- SEC-122: a home that is a link ---------------------------------------------------------------------------------------------------------------------------------------------------

REAL = "/data/alice"  # where NAME's home really is while it is a link


@pytest.fixture
def linked(stack):
    """The host with NAME's home a link to REAL: the very directory, which the containers that run have their mounts from still."""
    classic = "export LIBMOUNT_FORCE_MOUNT2=always; "  # the mount call that root's program uses: a machine may allow a container that one alone
    stack.sh(f"{classic}mkdir -p -m 755 /data {REAL} && mount --bind {HOME} {REAL} && mount -t tmpfs -o mode=755 none /home && ln -s {REAL} {HOME}")
    try:
        yield stack
    finally:
        stack.sh(f"umount /home && umount {REAL} && rm -d {REAL} /data")


REALLY = {"the home": mount(REAL), "above the home": mount("/data"), "the home by its source alone": mount(EXTRA, REAL), "the sandbox's state": mount(f"{REAL}/.local/state/claude-sandbox"), "above the sandbox's state": mount(f"{REAL}/.local"),
          "the service key alone": mount(f"{REAL}/notes", f"{REAL}/.local/state/claude-sandbox/service.key")}


@pytest.mark.parametrize("which", REALLY)
def test_SEC_122_a_home_that_is_a_link_is_not_mounted_by_where_it_really_is(linked, which):
    """SEC-122, SEC-129: NAME's home is a link; NAME asks root's program, past install.sh, for a mount of the home, of what is above it or of the sandbox's state, by where these really are: refused, naming the path, the options and the containers those of before."""
    before, had = linked.ids(), options(linked)
    said = linked.ask("stack.up", **linked.options_with(**REALLY[which]))
    assert said.get("refused") is True and REALLY[which]["mounts"][0]["path"] in said["error"], f"SEC-122: {which}: {said}"
    assert options(linked) == had and linked.ids() == before, f"SEC-122: {which}: refused, and something is another"


def test_USR_20_USR_22_with_a_home_that_is_a_link_what_may_be_is_mounted(linked):
    """SEC-122's other side, USR-20, USR-22: the same home: claude's directory, by the path that HOME gives it and from where it really is, and a file directly in the real home by itself: mounted, and of the home nothing else is in the container."""
    said = linked.ask("stack.up", **linked.options_with(mounts=[{"path": CLAUDE, "source": f"{REAL}/.claude", "write": True}, {"path": f"{REAL}/notes.txt", "source": f"{REAL}/notes.txt", "write": False}]))
    assert "result" in said, f"SEC-122: {said}"
    assert run_in(linked, EXECUTOR, "cat", f"{CLAUDE}/file", f"{REAL}/notes.txt").said == "of-claude\nof-the-home\n"
    assert run_in(linked, EXECUTOR, "ls", "-A", REAL).said.split() == ["notes.txt"], "USR-22: more of the home than the file"


def test_SEC_122_a_path_puts_nothing_but_itself_into_what_docker_is_asked_to_do(stack):
    """SEC-122: a directory of NAME's whose name is what YAML, Docker Compose and a shell would read otherwise: mounted at that very path, read-only, and nothing else is."""
    odd = f"{HOME}/odd ${{HOME}} $(id) \"q\": 'x', {{a: [b]}} #c:rw"
    stack.sh(f"mkdir -p {shlex.quote(odd)} && echo here >{shlex.quote(odd + '/file')}", user=NAME)
    before = its_mounts(stack, EXECUTOR)
    had = options(stack)
    try:
        said = stack.ask("stack.up", **stack.options_with(mounts=[*had["mounts"], {"path": odd, "source": odd, "write": False}]))
        assert "result" in said, f"SEC-122: {said}"
        assert its_mounts(stack, EXECUTOR) == {**before, odd: False}, f"SEC-122: {its_mounts(stack, EXECUTOR)}"
        assert run_in(stack, EXECUTOR, "cat", f"{odd}/file").said == "here\n"
    finally:
        stack.install("--env", "MY_SECRET", "--mount", EXTRA, env={"MY_SECRET": SECRET})


@pytest.mark.parametrize("to", ["/root", "of-otto"])
def test_SEC_109_what_NAME_puts_in_a_mounted_directorys_place_mounts_nothing_of_the_host(stack, to):
    """SEC-109: once the stack is up NAME puts a link to root's directory, or OTTO's own directory, in the place of claude's config directory, and asks for the executor's container anew: nothing of it is ever in the container; the operation fails and names the path; put back, it comes up."""
    stack.sh("echo of-roots >/root/secret")
    stack.sh(f"mv {CLAUDE} {CLAUDE}.aside", user=NAME)
    stack.sh(f"ln -s /root {CLAUDE}" if to == "/root" else f"mkdir -m 755 {CLAUDE} && echo of-ottos >{CLAUDE}/secret && chown -R {OTTO} {CLAUDE}")
    try:
        for op, args in (("stack.restart", {"container": "user-executor"}), ("stack.up", {})):
            said = stack.ask(op, **args)
            assert "error" in said and CLAUDE in said["error"], f"SEC-109: {op} with {CLAUDE} → {to}: {said}"
            seen = run_in(stack, EXECUTOR, "sh", "-c", f"ls -A {CLAUDE}; cat {CLAUDE}/secret").said
            assert "of-roots" not in seen and "of-ottos" not in seen, f"SEC-109: {seen}"
    finally:
        stack.sh(f"rm -rf {CLAUDE}; mv {CLAUDE}.aside {CLAUDE}")
    assert "result" in stack.ask("stack.up"), "SEC-109: it does not come up once the directory is NAME's again"


# --- NET-09 -----------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_09_a_job_without_a_run_reaches_a_service_of_the_host(stack):
    """NET-09: a program of the host that listens on more than loopback is reached from the user's executor's container as host.docker.internal; one that listens on loopback alone is not."""
    stack.sh("systemd-run --quiet --unit cs-open python3 -I -m http.server --bind 0.0.0.0 -d /srv 9571; systemd-run --quiet --unit cs-closed python3 -I -m http.server --bind 127.0.0.1 -d /srv 9572")
    try:
        assert stack.until(lambda: all(stack.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{p}'").status == 0 for p in (9571, 9572)), 30), "the check itself"
        found = inside(stack, EXECUTOR, """import json, socket
said = {}
for port in (9571, 9572):
    try:
        socket.create_connection(("host.docker.internal", port), 5).close()
        said[port] = True
    except OSError as e:
        said[port] = str(e)
print(json.dumps(said))""")
        assert found["9571"] is True and found["9572"] is not True, f"NET-09: {found}"
    finally:
        stack.run("systemctl stop cs-open cs-closed")


# --- the sweep: SVC-61, SVC-63, SVC-65, SBX-55, STK-30 -------------------------------------------------------------------------------------------------------------------------------

def swept(stack):
    return stack.run(f"{shlex.quote(stack.checkout)}/run.sh --sweep-runs", user=NAME, timeout=120)


def a_kept_run(stack, runs) -> str:
    """A run that is over, its record marked as that of a kept run (SVC-54): its RUN_ID."""
    s = runs.start().up()
    s.stop(), s.over()
    file = kept(f"{STATE}/runs/{s.run}.json")
    stack.sh(f"cp -p {file} {file}.new && jq '.deleted = true' {file} >{file}.new && mv {file}.new {file}")  # NAME's still
    return s.run


def test_STK_30_SEC_110_the_sweeps_container_has_the_drivers_token_and_nothing_to_write_to(stack):
    """STK-30, SEC-110, SVC-33: the sweep's container is NAME's with nothing to gain, writes to /tmp alone, and has the driver's token and the environment file, read-only: no key, nothing of the state, of the settings or of the logins."""
    confined(stack, SWEEP, [])
    mounts = its_mounts(stack, SWEEP)
    assert sorted(at.rpartition("/")[2] for at in mounts) == ["driver.token", "environment"] and not any(mounts.values()), f"STK-14: {mounts}"


def test_SVC_61_SBX_55_run_sh_has_the_sweeps_container_sweep(stack, runs):
    """SVC-61, SBX-55, SVC-65: a kept run with nothing on its branch: `run.sh --sweep-runs` on the host, without a terminal, deletes it for good, prints it and ends with status 0; the lines are in the sweep's own journal, for the sweep ran in its container. With that one stopped, run.sh deletes nothing, ends with status 1 and names the command that shows its lines; with it back, the next
    deletes the run."""
    run = a_kept_run(stack, runs)
    done = swept(stack)
    assert done.status == 0 and run in done.said, f"SVC-61: exit status {done.status}: {done.said[-1500:]}"
    assert stack.run(f"test -e {kept(STATE)}/runs/{run}.json").status != 0, "SVC-57: its record is there still"
    assert stack.until(lambda: run in stack.sh(LINES.removeprefix("sudo ") + " --no-pager -o cat"), 20), "SVC-65, STK-11: the sweep's container says nothing of it"
    another = a_kept_run(stack, runs)
    stack.docker("stop", SWEEP)
    try:
        done = swept(stack)
        assert done.status == 1 and LINES in done.said, f"SBX-55: exit status {done.status}: {done.said[-1500:]}"
        assert stack.run(f"test -e {kept(STATE)}/runs/{another}.json").status == 0, "SVC-65: run.sh swept by itself"
    finally:
        assert "result" in stack.ask("stack.up")
    done = swept(stack)
    assert done.status == 0 and another in done.said, f"SVC-61: exit status {done.status}: {done.said[-1500:]}"


# --- STK-03, STK-28: a boot ----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_28_STK_03_after_a_boot_the_stack_goes_by_the_options_it_was_handed(stack):
    """STK-28, STK-03, STK-30: the machine boots anew and NAME logs in nowhere: the executor and the sweep run, with what was mounted and the environment file as install.sh handed them over before."""
    had, mounts = options(stack), its_mounts(stack, EXECUTOR)
    stack.sh(f"rm -f /var/lib/systemd/linger/{NAME}")
    try:
        stack_host.docker("restart", "--time", "60", stack.id, timeout=180)
        assert stack.until(lambda: stack.run("systemctl is-active claude-sandbox-stack.service").said.strip() == "active", 120), "STK-03: root's unit does not come up"
        assert NAME not in stack.run("loginctl list-users --no-legend").said, "the check itself: NAME is logged in"
        assert stack.until(lambda: {"user-executor", "sweep"} <= set(running(stack)), 90), f"STK-30: there run {running(stack)}"
        assert options(stack) == had and its_mounts(stack, EXECUTOR) == mounts, "STK-28: other options after the boot"
        assert run_in(stack, EXECUTOR, "cat", f"{CLAUDE}/file").said == "of-claude\n", "SEC-109: not the directory of the home"
        [at] = [at for at in mounts if at.endswith("/environment")]
        assert f"MY_SECRET={SECRET}" in run_in(stack, EXECUTOR, "cat", at).said
    finally:
        stack.sh(f"touch /var/lib/systemd/linger/{NAME} && systemctl start user@{UID}.service")
