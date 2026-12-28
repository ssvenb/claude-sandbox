"""The two containers of the stack that are no service's, on a real Docker under a real systemd (stack_host.py, stack_runs.py): the stack's executor, `jobs`, which has nothing of the user's home, with what root's program makes of the stack's options, and the sweep, for step 6.2 of stage 6 (REQUIREMENTS.md › Services ›
The services' containers: STK-06, STK-27, STK-28, STK-30, STK-37; › Jobs: JOB-03, JOB-06; › A run's plan: USR-01, USR-10; › Service daemons: SVC-61, SVC-65; › The sandbox service: SBX-55; › The runs' networks: NET-09; › Installation and running: INST-88, INST-90, INST-93, INST-95; SECURITY.md: SEC-108 to SEC-110, SEC-122,
SEC-129). What install.sh works out and hands over is seen in test_stack_options.py; an agent's sign-in: test_stack_sign_in.py; the export and the import: test_stack_export.py.

One host for the file, on which install.sh has run once; each test leaves the stack as it found it."""
import base64
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.entered import HOST_CERTIFICATES
from acceptance.services import EXECUTORS_LINES
from acceptance.stack_host import HOME, KEPT, NAME, SETTINGS, STATE, UID, Up, answering, confined, kept
from real.acceptance.stack.stack_runs import Runs, inside, lay_out, names, project
from acceptance.stack_stub import texts
from acceptance.sweeping import LINES

EXECUTOR, SWEEP = "claude-sandbox-jobs-1", "claude-sandbox-sweep-1"
SECRET = "of-nina-alone $HOME \"q\" 'x' \x0c\u2028."  # what `--env` names, a secret maybe (INST-95); its last but one ends a line for Python's splitlines() alone (INST-88)
OTTO = "otto"
ADDED = "/usr/local/share/ca-certificates"  # where root adds a certificate by hand (STK-37)
ODD = "odd ${HOME} $(id) \"q\": 'x', {a: [b]} #c:rw.crt"  # what YAML, Docker Compose and a shell would read otherwise
CERTIFICATES = {"ours.crt": "certificate-of-the-company", "more of them/inner.crt": "certificate-of-a-folder", ODD: "certificate-of-an-odd-name"}  # what they hold is nobody's to look at here (CA-02)
MOST = 640 << 10
WITH = ("--env", "MY_SECRET")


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
        h.sh(f"""umask 077; mkdir -p {HOME}/.ssh {HOME}/.copilot {HOME}/.config/gcloud {HOME}/.claude
for at in .ssh/id notes.txt .config/other .claude.json .claude/.credentials.json .copilot/config.json .config/gcloud/application_default_credentials.json; do echo of-the-home >{HOME}/$at; done""", user=NAME)
        h.sh(f"mkdir -p {ADDED}")
        certificates(h, CERTIFICATES)
        h.installed = h.install(*WITH, env={"MY_SECRET": SECRET})
        yield h
    finally:
        h.close()


def certificates(host, files: dict) -> None:
    """What root has in ADDED from now on."""
    host.sh(f"find {ADDED} -mindepth 1 -delete")
    for name, text in files.items():
        at = shlex.quote(f"{ADDED}/{name}")
        host.sh(f"mkdir -p \"$(dirname {at})\" && cat >{at} && chmod 644 {at}", input=text)


@pytest.fixture
def stack(host):
    """The host with its stack up, by the options install.sh handed over; brought up so again where a test left it otherwise."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        host.install(*WITH, env={"MY_SECRET": SECRET}) if set(running(host)) != set(host.services) or options(host) != host.first else None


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
    assert host.installed.status == 0, f"STK-06: after it ./install.sh does not bring the stack up: {host.installed.said[-1500:]}"
    assert {"jobs", "sweep"} <= set(running(host)), f"STK-30: there run {running(host)}"


# --- STK-30, JOB-03, SEC-110, SEC-129, USR-01, STK-37: what the container is and has ----------------------------------------------------------------------------------------

def test_STK_30_JOB_03_SEC_110_SEC_129_USR_01_the_stacks_executor_has_nothing_of_the_home(stack):
    """STK-30, JOB-03, SEC-110, SEC-129, USR-01, SVC-33: the container is `jobs`, NAME's with nothing to gain, and writes to /tmp alone; it has its token, the environment file and, each by itself or in one directory, the certificates of STK-37 mounted, all of it read-only and none of it from the home; no key, no other's token, no file of the home, no socket; it listens on no address."""
    assert "jobs" in stack.ids(), f"JOB-03: the stack has {sorted(stack.ids())}"
    confined(stack, EXECUTOR, [])
    mounts = its_mounts(stack, EXECUTOR)
    its = {at.rpartition("/")[2] for at in mounts}
    assert {"environment", "executor.token"} <= its and not {"service.key", "driver.token"} & its and not any(mounts.values()), f"STK-14, SVC-33: {mounts}"
    begins = [line.split()[3] for line in run_in(stack, EXECUTOR, "cat", "/proc/self/mountinfo").said.splitlines()]
    assert not [at for at in begins if at == HOME or at.startswith(f"{HOME}/")], f"USR-01: of the home are mounted {begins}"
    seen = run_in(stack, EXECUTOR, "grep", "-rl", "of-the-home", HOME).said + run_in(stack, EXECUTOR, "find", "/", "-xdev", "-name", "*.sock").said
    assert "of-the-home" not in seen and ".sock" not in seen, f"SEC-129: {seen}"
    listens = inside(stack, EXECUTOR, "import json\nprint(json.dumps([l.split()[1] for f in ('tcp', 'tcp6') for l in open('/proc/net/' + f).read().splitlines()[1:] if l.split()[3] == '0A' and not l.split()[1].startswith('0B00007F')]))")
    assert listens == [], f"SEC-129, JOB-05: it listens on {listens}"


def test_USR_01_SEC_129_no_container_has_a_directory_or_a_file_of_the_home(stack, runs):
    """USR-01, SEC-129: with a run up: what every container of the stack and of the run has mounted at a place in the home is the sandbox's own state, a token or the environment file, and by the kernel's own word nothing of it begins in NAME's home; the settings directory of before, a login or anything else of NAME's own is in none."""
    runs.start().up()
    state = (STATE, f"{HOME}/.agent-workspaces", f"{HOME}/.local/share/claude-sandbox", f"{SETTINGS}/environment")
    wrong = {name: found for name in names(stack) if (found := [at for at in its_mounts(stack, name) if at.startswith(HOME) and not any(at == s or at.startswith(s + "/") for s in state)])}
    assert not wrong, f"USR-01: {wrong}"
    for name in names(stack):
        pid = json.loads(stack.docker("inspect", name))[0]["State"]["Pid"]
        begins = [line.split()[3] for line in stack.sh(f"cat /proc/{pid}/mountinfo").splitlines()]
        assert not [at for at in begins if at == HOME or at.startswith(f"{HOME}/")], f"USR-01: {name} has of the home {begins}"


def handed_certificates(host, name: str) -> dict:
    """{its path in the directory where the stack's executor has them (entered.py): what it holds} of the certificates that the container has."""
    return inside(host, name, "import json, os, sys\nat = sys.argv[1]\nprint(json.dumps({os.path.relpath(os.path.join(top, f), at): open(os.path.join(top, f)).read() for top, _, files in os.walk(at) for f in files}))", HOST_CERTIFICATES)


def test_STK_37_the_certificates_added_to_the_host_are_in_the_executors_container_alone_and_as_install_sh_found_them(stack):
    """STK-37, USR-03, JOB-03: each file of the host's /usr/local/share/ca-certificates and of the directories in it is, with its name and what it holds, in the stack's executor's container, read-only, and in no other of the stack. One changed there, one added and one removed: nothing is another until the next ./install.sh, after which the container has what is there then; it alone was made anew."""
    assert "jobs" in stack.ids(), f"JOB-03: the stack has {sorted(stack.ids())}"
    there = lambda: handed_certificates(stack, EXECUTOR)  # noqa: E731
    assert there() == CERTIFICATES, f"STK-37: the stack's executor has {there()}"
    others = {n: at for n in names(stack) if n != EXECUTOR and n.startswith("claude-sandbox-") for at in its_mounts(stack, n) if run_in(stack, n, "grep", "-rqs", "certificate-of-", at).status == 0}
    assert not others, f"STK-37: also in {others}"
    changed = {**CERTIFICATES, "ours.crt": "certificate-of-another-company", "new.crt": "certificate-of-the-new-one"}
    del changed["more of them/inner.crt"]
    certificates(stack, changed)
    before = stack.ids()
    try:
        assert "result" in stack.ask("stack.up") and there() == CERTIFICATES, "STK-37: a file changed on the host counts before ./install.sh"
        assert stack.install(*WITH, env={"MY_SECRET": SECRET}).status == 0
        assert there() == changed, f"STK-37: after ./install.sh it has {there()}"
        assert {n for n, i in stack.ids().items() if i != before[n]} == {"jobs"}, "JOB-03, STK-06: made anew is another than the stack's executor's alone"
    finally:
        certificates(stack, CERTIFICATES)
        stack.install(*WITH, env={"MY_SECRET": SECRET})


def test_STK_37_more_certificates_than_640_kib_stop_install_sh_before_it_hands_anything_over(stack):
    """STK-37 (as the lead decided): the files in /usr/local/share/ca-certificates hold 700 KiB together, none too much alone: install.sh stops with exit status 1 and a message that names that size and the limit; it has handed nothing
    over: the options of the stack are as they were, those that this install.sh was given among them, no container is another, and the executor has the certificates of before. With 640 KiB to the byte it goes through."""
    assert "jobs" in stack.ids(), f"JOB-03: the stack has {sorted(stack.ids())}"
    held = sum(len(text.encode()) for text in CERTIFICATES.values())
    filled = lambda total: {**CERTIFICATES, "big-1.crt": "x" * (400 << 10), "big-2.crt": "x" * (total - (400 << 10) - held)}  # noqa: E731
    before, had = stack.ids(), options(stack)
    try:
        certificates(stack, filled(700 << 10))
        done = stack.install(*WITH, "--env", "MY_OTHER", env={"MY_SECRET": SECRET, "MY_OTHER": "x"})
        assert done.status == 1, f"STK-37: exit status {done.status}:\n{done.said[-2000:]}"
        message = done.said.rpartition("❌ install.sh: ")[2]
        assert re.search(r"\b700(\.0+)? ?Ki?B\b|\b716[ ,.]?800\b", message) and re.search(r"\b640 ?Ki?B\b|\b655[ ,.]?360\b", message), f"STK-37: the size and the limit are not named:\n{done.said[-2000:]}"
        assert options(stack) == had and stack.ids() == before, "STK-37: something of the stack is another"
        assert "result" in stack.ask("stack.up") and stack.ids() == before and handed_certificates(stack, EXECUTOR) == CERTIFICATES, "STK-37: it goes by what was not handed over"
        certificates(stack, filled(MOST))
        assert stack.install(*WITH, env={"MY_SECRET": SECRET}).status == 0, "STK-37: 640 KiB are not taken"
        assert handed_certificates(stack, EXECUTOR) == filled(MOST)
    finally:
        certificates(stack, CERTIFICATES)
        stack.install(*WITH, env={"MY_SECRET": SECRET})


def test_JOB_03_no_process_of_the_stacks_executor_or_the_sweep_is_on_the_host_itself(stack):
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
    """USR-10, USR-02, INST-90: a run that is started with another SANDBOX_HOST_NAME has the host's name, as the environment file has it; the plugin's settings are those that were entered since the container was made."""
    project(stack, "named", {"probe": {"enabled": True, "host": "written-just-now"}})
    env = runs.start(project="named", env={"SANDBOX_HOST_NAME": "of-the-starter"}).up().probe()["env"]
    assert env.get("SANDBOX_HOST_NAME") == "box" and env.get("PROBE_HOST") == "written-just-now", f"USR-10: {env.get('SANDBOX_HOST_NAME')}, {env.get('PROBE_HOST')}"


# --- JOB-03, STK-06, STK-28: when it is made anew ----------------------------------------------------------------------------------------------------------------------------

def test_JOB_03_STK_06_STK_28_another_environment_file_makes_the_containers_that_have_it_anew_and_no_other(stack):
    """JOB-03, STK-06, STK-28: nothing changed: no container made anew. Another value of a variable that `--env` names: those that have the environment file, the orchestrator driver's among them, and no service's; and as long as install.sh hands over no others, `stack.up` without options goes by these. (Other certificates: above.)"""
    def changed(do) -> set:
        before = stack.ids()
        do()
        return {n for n, i in stack.ids().items() if i != before[n]}

    def installed(secret=SECRET):
        done = stack.install(*WITH, env={"MY_SECRET": secret})
        assert done.status == 0, done.said[-2500:]
    try:
        assert changed(installed) == set(), "INST-25: made anew though nothing changed"
        assert changed(lambda: installed("another")) == {"jobs", "sweep", "orchestrator"}, "JOB-03: the environment file is another"
        assert changed(lambda: stack.ask("stack.up")) == set() and "MY_SECRET=another" in run_in(stack, EXECUTOR, "cat", *[at for at in its_mounts(stack, EXECUTOR) if at.endswith("/environment")]).said, "STK-28: `stack.up` without options does not go by those it has"
    finally:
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

def holding(name: str, text: str = "x") -> dict:
    return {"certificates": {name: base64.b64encode(text.encode()).decode()}}


WRONG = {"an option there is not": {"volumes": ["/:/host"]}, "a compose file": {"file": f"{HOME}/planted/compose.yml"}, "a directory of the home to mount": {"mounts": [{"path": f"{HOME}/.claude", "source": f"{HOME}/.claude", "write": True}]}, "no directory to mount": {"mounts": []},
         "a certificate above its place": holding("../../etc/passwd"), "a certificate with `..` in it": holding("a/../../b.crt"), "a certificate by a path of the host": holding("/etc/passwd"), "a certificate whose name ends with a `/`": holding("folder/"), "a certificate without a name": holding(""),
         "a certificate with a NUL in its name": holding("a\0b.crt"), "a certificate that is no text": {"certificates": {"a.crt": 5}}, "a certificate that is no base64": {"certificates": {"a.crt": "-----BEGIN CERTIFICATE-----"}}, "certificates that are no object": {"certificates": ["a.crt"]},
         "more certificates than there may be": {"certificates": {f"{n}.crt": base64.b64encode(b"x" * (MOST // 4)).decode() for n in range(5)}},
         "a service left out": {"without": ["agent"]}, "the stack's executor left out": {"without": ["jobs"]}, "a driver there is not left out": {"without": ["nobodys"]}, "the web server alone left out": {"without": ["web-server"]}, "no list of drivers": {"without": "orchestrator"},
         "a line that is no variable": {"environment": "SANDBOX_HOST_NAME=box\nnothing\n"}, "a name with a space": {"environment": "A B=1\n"}, "a NUL": {"environment": "A=\0\n"}, "no text": {"environment": ["A=1"]}}


@pytest.mark.parametrize("which", WRONG)
def test_SEC_122_USR_01_an_option_that_is_not_to_be_is_refused_and_nothing_is_another(stack, which):
    """SEC-122, USR-01, STK-37, SEC-108: refused, naming the option, a mount of the home, which is none any more, among them; the stack and the options it has are as they were; the containers those of before."""
    before, had = stack.ids(), options(stack)
    [name] = WRONG[which]
    said = stack.ask("stack.up", **stack.options_with(**WRONG[which]))
    assert said.get("refused") is True, f"SEC-122: {which}: {said}"
    assert name in said["error"], f"SEC-122: the option is not named: {said}"
    assert options(stack) == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"
    assert "result" in stack.ask("stack.up") and stack.ids() == before, f"SEC-122: {which}: what was refused is gone by all the same"


# --- SEC-122, STK-28: the flags as they were typed ------------------------------------------------------------------------------------------------------------------------------------

def test_STK_28_INST_161_the_flags_are_kept_as_they_were_typed_and_hold_no_value_of_a_variable(stack):
    """STK-28, INST-161, SEC-122: `stack.status` hands `./install.sh` the option `flags`: `--env` with the variable's name and `--skip` with the driver as they were typed, each a text, and the variable's value nowhere. A run without the first has the option without it."""
    its = texts(options(stack).get("flags"))
    assert {"MY_SECRET", "web"} <= set(its) and {"env", "skip"} <= {str(t).lstrip("-") for t in its} and all(isinstance(t, str) for t in its), f"STK-28: flags: {options(stack).get('flags')}"
    assert "of-nina-alone" not in json.dumps(its), "SEC-122: a variable's value is among the flags"
    try:
        done = stack.install()
        assert done.status == 0, done.said[-2500:]
        assert "MY_SECRET" not in set(texts(options(stack).get("flags"))), f"INST-161: flags of the run before: {options(stack)['flags']}"
    finally:
        stack.install(*WITH, env={"MY_SECRET": SECRET})


def other(what, old: str, new):
    """`what` with `new` wherever it has the text `old`, as a name with its dashes or without them; a name of an object too."""
    one = lambda t: new if t == old else "--" + new if isinstance(new, str) and t == "--" + old else t  # noqa: E731
    if isinstance(what, dict):
        return {one(k) if isinstance(new, str) else k: other(v, old, new) for k, v in what.items()}
    return [other(v, old, new) for v in what] if isinstance(what, list) else one(what)


VALUE = "MY_SECRET"  # the value of `--env` as it was typed
WRONG_FLAGS = {"a flag ./install.sh does not know": ("env", "privileged"), "one it does not know any more": ("env", "mount"), "a line break": (VALUE, f"{VALUE}\nx"), "a carriage return": (VALUE, f"{VALUE}\rx"), "a NUL": (VALUE, f"{VALUE}\0"),
               "a terminal's control sequence": (VALUE, f"{VALUE}\x1b[2J"), "a DEL": (VALUE, f"{VALUE}\x7f"), "a value without an end": (VALUE, "/" + "x" * 20_000), "a number for a value": (VALUE, 5), "an object for a value": (VALUE, {"a": "b"})}


@pytest.mark.parametrize("which", [*WRONG_FLAGS, "a text for all of them", "a number for all of them"])
def test_SEC_122_flags_that_are_not_to_be_are_refused_and_nothing_is_another(stack, which):
    """SEC-122: the option `flags` as install.sh handed it over, but for one thing: refused, naming the option; the stack and the options it has are as they were."""
    before, had = stack.ids(), options(stack)
    assert VALUE in texts(had.get("flags")), f"STK-28: the flags that were typed are not in the option: {had.get('flags')}"
    if which in WRONG_FLAGS:
        wrong = other(had["flags"], *WRONG_FLAGS[which])
        assert wrong != had["flags"], "the check itself: nothing of it is changed"
    else:
        wrong = "--env X" if "text" in which else 5
    said = stack.ask("stack.up", **stack.options_with(flags=wrong))
    assert said.get("refused") is True and "flags" in said["error"], f"SEC-122: {which}: {said}"
    assert options(stack) == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"


# --- SEC-109: what a container left in the volume --------------------------------------------------------------------------------------------------------------------------------------

def test_SEC_109_a_link_that_a_container_puts_in_a_mounted_directorys_place_mounts_nothing_of_the_host(stack):
    """SEC-109: in the stack's volume a link to root's directory lies in the place of the agent service's own, as a container with a hole in it might leave it, and that service's container is asked for anew: nothing of it is ever in the container; the operation fails and names the directory; put back, it comes up."""
    folder, agent = f"{KEPT}/state/agent", "claude-sandbox-agent-1"
    stack.sh("echo of-roots >/root/secret")
    stack.sh(f"mv {folder} {folder}.aside && ln -s /root {folder}")
    try:
        for op, args in (("stack.restart", {"container": "agent"}), ("stack.up", {})):
            said = stack.ask(op, **args)
            assert "error" in said and "agent" in said["error"], f"SEC-109: {op} with a link to /root in the place of the agent service's directory: {said}"
            assert "of-roots" not in run_in(stack, agent, "sh", "-c", f"ls -A {STATE}/agent; cat {STATE}/agent/secret").said, "SEC-109: root's directory is in the container"
    finally:
        stack.sh(f"rm -rf {folder}; mv {folder}.aside {folder}")
    assert "result" in stack.ask("stack.up"), "SEC-109: it does not come up once the directory is there again"
    answering(stack)


# --- NET-09 -----------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_09_a_job_without_a_run_reaches_a_service_of_the_host(stack):
    """NET-09: a program of the host that listens on more than loopback is reached from the stack's executor's container as host.docker.internal; one that listens on loopback alone is not."""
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
    """STK-28, STK-03, STK-30: the machine boots anew and NAME logs in nowhere: the executor and the sweep run, with the certificates and the environment file as install.sh handed them over before."""
    had, mounts = options(stack), its_mounts(stack, EXECUTOR)
    stack.sh(f"rm -f /var/lib/systemd/linger/{NAME}")
    try:
        stack_host.docker("restart", "--time", "60", stack.id, timeout=180)
        assert stack.until(lambda: stack.run("systemctl is-active claude-sandbox-stack.service").said.strip() == "active", 120), "STK-03: root's unit does not come up"
        assert NAME not in stack.run("loginctl list-users --no-legend").said, "the check itself: NAME is logged in"
        assert stack.until(lambda: {"jobs", "sweep"} <= set(running(stack)), 90), f"STK-30: there run {running(stack)}"
        assert options(stack) == had and its_mounts(stack, EXECUTOR) == mounts, "STK-28: other options after the boot"
        assert handed_certificates(stack, EXECUTOR) == CERTIFICATES, "STK-37: not the certificates of before"
        [at] = [at for at in mounts if at.endswith("/environment")]
        assert f"MY_SECRET={SECRET}" in run_in(stack, EXECUTOR, "cat", at).said
    finally:
        stack.sh(f"touch /var/lib/systemd/linger/{NAME} && systemctl start user@{UID}.service")
