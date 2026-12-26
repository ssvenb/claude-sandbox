"""How a run's own containers end and what outlives what, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for step 2 of part 4.3b2 of stage 4: REQUIREMENTS.md › The sandbox service: SBX-04,
SBX-28, SBX-32 to SBX-35, SBX-49; › The runs' networks: NET-06, NET-07; › Service daemons: SVC-37, SVC-38; › The services' containers: STK-04, STK-11; › Jobs: JOB-02, JOB-12; › Web UI: WEB-37; SECURITY.md: SEC-120. What they are: test_stack_runs.py.

What is a matter of time in a requirement ("within 5 s") is told here by what only the quick way knows, the container's exit status in the message, and not by a clock: a slow machine makes nothing false."""
import json
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import NAME, STATE, Up, answering
from acceptance.stack_runs import Runs, container, ended, inside, lay_out, names, networks
from acceptance.stack_stub import IN_THE_STACK
from acceptance.test_stack_runs import REACHES, members

SANDBOX = "claude-sandbox-sandbox-1"


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        h.installed = h.install()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up; `.runs` the test's own. After it no session of the test's is left, and every service answers."""
    up, host.runs = Up(host), Runs(host)
    yield up
    if up.looked and host.installed.status == 0 and set(host.ids()) >= {"sandbox"}:
        if set(host.ids()) != set(IN_THE_STACK):
            host.ask("stack.up")
        answering(host)
        host.runs.end()


def started(stack, s) -> dict:
    """{each of the session's containers: when it started}."""
    return {name: container(stack, name)["State"]["StartedAt"] for name in (s.own, s.executor, s.agent)}


def connected(stack, s) -> bool:
    """Whether every service is on the run's network and answers there under its name (NET-06)."""
    [network] = container(stack, s.own)["NetworkSettings"]["Networks"]
    return members(stack, network) >= {f"claude-sandbox-{n}-1" for n in PORTS} and all(v is True for v in inside(stack, s.own, REACHES, *(f"{n}:{p}" for n, p in PORTS.items())).values())


def goes_on(stack, s, before: dict, after: str) -> None:
    """The run is as it was: its containers those of before, its session one that runs, every service back on its network (NET-06)."""
    answering(stack)
    assert stack.until(lambda: connected(stack, s), 60, 1), f"NET-06: after {after} not every service is on the run's network again"
    assert s.get()["exit"] is None and not s.get()["lost"], f"SVC-38: after {after} the session is over: {s.get()}\n{s.said()[-2500:]}"
    assert started(stack, s) == before, f"SVC-38: after {after} a container of the run's is another"


# --- SBX-33, NET-07, SBX-04: a session that ends --------------------------------------------------------------------------------------------------------------------------

def test_SBX_33_NET_07_of_a_session_that_was_stopped_nothing_is_left_and_its_hook_ran_once(stack):
    """SBX-33, NET-07, SBX-04, JOB-02: a run is stopped: its `on_exit` hook runs, once, in its executor's container; then none of its containers, networks and secrets is there; the session is kept, ended and not lost, and a run beside it goes on."""
    s, other = stack.runs.start().up(), stack.runs.start().up()
    before = started(stack, other)
    s.stop()
    assert s.over()["lost"] is False
    assert stack.until(lambda: not ended(stack, s), 60), f"SBX-33, NET-07: of the session that is over there is left {ended(stack, s)}"
    assert s.left() == 1, f"SBX-04: the on_exit hook ran {s.left()} times"
    goes_on(stack, other, before, "another run's end")


def test_SBX_32_a_resumed_runs_containers_are_none_of_the_session_before_it(stack):
    """SBX-32, SBX-33, NET-07: a run is stopped and resumed: its containers have the new session's names and networks, and what the end of the first session removes is none of them: they run on once it has nothing left."""
    first = stack.runs.start().up()
    first.stop()
    first.over()
    second = stack.runs.start(first.run, resume=True).up()
    assert second.id != first.id and {second.own, second.executor, second.agent} <= set(names(stack)), f"SBX-32: {names(stack)}"
    before = started(stack, second)
    assert stack.until(lambda: not ended(stack, first, but=(second.agent,)), 60), f"SBX-33: of the first session there is left {ended(stack, first, but=(second.agent,))}"
    goes_on(stack, second, before, "the end of the session before it")


# --- SBX-34, JOB-12, WEB-37: a container that is gone ---------------------------------------------------------------------------------------------------------------------------

def test_SBX_34_a_run_whose_container_is_killed_is_over_with_its_exit_status(stack):
    """SBX-34, WEB-37, SBX-33: the run's container is killed: the session is taken as ended, its holder having gone without a word (`lost`, so that the web UI resumes it), and says the status the container ended with, 137; then nothing of it is left, and it was not started again."""
    s = stack.runs.start().up()
    stack.docker("kill", s.own)
    assert s.over()["lost"] is True, f"WEB-37: {s.get()}"
    assert "137" in s.said(), f"SBX-34: the container's exit status is not said: {s.said()[-2500:]}"
    assert stack.until(lambda: not ended(stack, s), 90), f"SBX-33: {ended(stack, s)}"


def test_SBX_34_JOB_12_a_run_whose_executor_is_killed_has_no_job_any_more_and_its_executor_is_not_started_again(stack):
    """SBX-34, SBX-32, JOB-12: the executor's container is killed while the run's agent works: the run's job is taken as ended: no executor of the run's is started again, its `on_exit` hook does not run, and once the run is stopped all of it is gone."""
    s = stack.runs.start().up()
    stack.docker("kill", s.executor)
    s.stop()
    s.over()
    assert stack.until(lambda: not ended(stack, s), 90), f"SBX-33: {ended(stack, s)}"
    assert s.left() == 0, "SBX-34: a hook ran after the run's executor was killed"
    assert not [n for n in names(stack) if n.startswith("claude-sandbox-executor-")], f"SBX-32: {names(stack)}"


@pytest.mark.parametrize("how", ["killed while the service was away", "the machine booted"])
def test_SBX_34_WEB_37_a_container_that_ended_while_the_service_was_away_is_taken_so_as_it_is_back(stack, how):
    """SBX-34, WEB-37, SBX-33, STK-03: a run's container ends while the sandbox service is stopped, or as the machine is booted anew: once the service is back the session is over and `lost`, for the web UI to resume; nothing of its containers, networks and secrets is left; and resumed it runs."""
    s = stack.runs.start().up()
    if how == "the machine booted":
        stack.reboot()
    else:
        stack.docker("stop", SANDBOX)
        stack.docker("kill", s.own)
        assert "result" in stack.ask("stack.up")
    answering(stack, 120)
    assert s.over()["lost"] is True, f"WEB-37: {s.get()}"
    assert stack.until(lambda: not ended(stack, s), 90), f"SBX-33: {ended(stack, s)}"
    stack.runs.start(s.run, resume=True).up()


# --- SBX-35, STK-11: one that does not come up ---------------------------------------------------------------------------------------------------------------------------------------

# The programs of the two containers, and what each finds in its secret (ARCHITECTURE.md): there alone it does what the test has it do, neither on the host nor in the sandbox service's container.
PROGRAMS = {"executor": ("src/interfaces/driver/host/executor.py", "token"), "own": ("src/services/sandbox/host/holder.py", "holder")}
BROKEN = """import os, sys, time
if os.path.exists("/run/claude-sandbox/{key}"):
    for i in range(40):
        print("a line of its", i, flush=True)
    sys.stdout.write("{word}{end}")
    sys.stdout.flush()
    {then}
"""


@pytest.mark.parametrize("then", ["sys.exit(3)", "time.sleep(3600)"], ids=["ends at once", "never connects"])
@pytest.mark.parametrize("which", PROGRAMS, ids=["the run's executor", "the run's own"])
def test_SBX_35_STK_11_a_run_one_of_whose_containers_does_not_come_up_ends_with_its_last_lines(stack, which, then):
    """SBX-35, SBX-33, STK-11: the program of the run's container, or of its executor's, prints 40 lines and one more, which has no newline where it then ends (of one that runs on, what has none yet is in no log of Docker's), and ends, or stays without ever connecting: the session ends with a message that names the container and has its last 20 lines, not the first; nothing that was started for the run is
    left; and its lines are in the host's journal under claude-sandbox-run after that."""
    path, key = PROGRAMS[which]
    program, word = f"{shlex.quote(stack.checkout)}/{path}", f"the end of {which} by {then.split('(')[0]}"
    kept = stack.sh(f"cat {program}", user=NAME)
    lines = kept.splitlines(keepends=True)
    at = next(i for i, line in enumerate(lines) if line.startswith("import "))
    try:
        stack.sh(f"cat >{program}", user=NAME, input="".join([*lines[:at], BROKEN.replace("{word}", word).replace("{end}", "" if "exit" in then else "\\n").replace("{then}", then).replace("{key}", key), *lines[at:]]))
        stack.committed(f"a program that does not come up: {path}")
        assert stack.install().status == 0
        s = stack.runs.start()
        s.over(180)
        said = s.said()
        assert getattr(s, which) in said and word in said and "a line of its 39" in said and "a line of its 5\\" not in said, f"SBX-35: {said[-3500:]}"
        assert stack.until(lambda: not ended(stack, s), 90), f"SBX-33: {ended(stack, s)}"
        assert stack.until(lambda: word in stack.sh("journalctl --no-pager -o cat -t claude-sandbox-run"), 30), "STK-11: the container's lines are not in the journal"
    finally:
        stack.sh(f"cat >{program}", user=NAME, input=kept)
        stack.committed(f"{path} as before")
        assert stack.install().status == 0


# --- SVC-38, NET-06, SVC-37, STK-04: a service's container that ends ------------------------------------------------------------------------------------------------------------------------

HOW = ["the sandbox service made anew", "the sandbox service crashed", "the credentials service made anew", "every service made anew"]


@pytest.mark.parametrize("how", HOW)
def test_SVC_38_NET_06_a_run_goes_on_when_a_services_container_ends(stack, how):
    """SVC-38, NET-06, SVC-37, STK-04: a run is up; the container of the sandbox service, of another, or of every service ends, and is started again or made anew: the run's containers are those of before, its session runs on, and each service is on the run's network again under its name; stopped after that, the
    run's `on_exit` hook runs, once, reaching the plugin data service, and nothing is left: nobody had closed it meanwhile."""
    s = stack.runs.start().up()
    before = started(stack, s)
    if how == "the sandbox service crashed":
        c = container(stack, SANDBOX)
        stack.sh(f"kill -9 {c['State']['Pid']}")
        assert stack.until(lambda: (now := container(stack, SANDBOX)["State"])["Running"] and now["StartedAt"] != c["State"]["StartedAt"], 90), "STK-04: it is not started again"
        assert container(stack, SANDBOX)["Id"] == c["Id"]
    elif how == "every service made anew":
        stack.docker("rm", "--force", *stack.ids().values())
        assert "result" in stack.ask("stack.up")
    else:
        assert "result" in stack.ask("stack.restart", service=how.split()[1])
    goes_on(stack, s, before, how)
    s.stop()
    assert s.over()["lost"] is False and s.left() == 1, f"SVC-37: after {how} the on_exit hook ran {s.left()} times: {s.get()}"
    assert stack.until(lambda: not ended(stack, s), 60), f"SBX-33: {ended(stack, s)}"


# --- SBX-33, NET-07, SBX-49: what the service finds as it starts ----------------------------------------------------------------------------------------------------------------------------------

def test_SBX_33_NET_07_a_service_that_starts_removes_what_no_session_of_its_has(stack):
    """SBX-33, NET-07: while the sandbox service is away there are containers and a network labelled as a run's own, of a session it does not keep: gone once it is back; a run's that goes on, and a container and a network of somebody's, are left."""
    s = stack.runs.start().up()
    before = started(stack, s)
    [network] = container(stack, s.own)["NetworkSettings"]["Networks"]
    theirs = json.loads(stack.docker("network", "inspect", network))[0]["Labels"]
    stack.docker("stop", SANDBOX)

    def alike(labels: dict) -> list[str]:
        return [x for k, v in labels.items() for x in ("--label", f"{k}={'deadbeef' if v == s.id else v}")]
    for name in (s.own, s.executor):
        stack.docker("run", "--detach", *alike(container(stack, name)["Config"]["Labels"]), "--name", name.replace(s.id, "deadbeef"), "--network", "none", "--entrypoint", "sleep", "claude-sandbox-host", "3600")
    left = network.replace(s.id, "deadbeef") if s.id in network else "cs-of-deadbeef"
    stack.docker("network", "create", *alike(theirs), left)
    stack.docker("run", "--detach", "--name", "somebodys", "--entrypoint", "sleep", "claude-sandbox-host", "3600")
    stack.docker("network", "create", "somebodys")
    try:
        assert "result" in stack.ask("stack.up")
        goes_on(stack, s, before, "the service's start")
        assert stack.until(lambda: not [n for n in names(stack) if "deadbeef" in n], 60), f"SBX-33: {names(stack)}"
        assert "somebodys" in names(stack) and "somebodys" in stack.docker("network", "ls", "--format", "{{.Name}}").split(), "SBX-33: what is somebody's was removed"
        # NET-07 speaks of the run's networks: the run of this one is open still, by another session, so it goes with the end of that at the latest.
        s.stop(), s.over()
        assert "result" in stack.ask("stack.restart", service="sandbox")
        assert stack.until(lambda: left not in [n["Name"] for n in networks(stack)], 60), "NET-07: the network of a session that is not kept is there still"
    finally:
        stack.run(f"docker rm --force somebodys claude-sandbox-run-deadbeef claude-sandbox-executor-deadbeef; docker network rm somebodys {left}")


def test_SBX_49_a_session_kept_as_running_without_a_container_of_its_own_was_stopped_not_lost(stack):
    """SBX-49, as a session of before step 2 looks to the service that starts: it is kept as running and has no container of its own (they were removed while the service was away): the session is over at once, not `lost`: the web UI resumes none of these (WEB-37); its agent's container, its networks and secrets are
    gone; no `on_exit` hook ran; its holder and its executor, should they ask, are refused for good; it is listed, and can be resumed."""
    s = stack.runs.start().up()
    run = container(stack, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    stack.docker("stop", SANDBOX)
    stack.docker("rm", "--force", s.own, s.executor)
    assert "result" in stack.ask("stack.up")
    answering(stack)
    assert s.over()["lost"] is False, f"SBX-49, WEB-37: {s.get()}"
    assert stack.until(lambda: not ended(stack, s), 60), f"SBX-49: there is left {ended(stack, s)}"
    assert s.left() == 0, "SBX-49: an on_exit hook ran"
    said = json.loads(stack.sh(f"{shlex.quote(stack.checkout)}/.venv/bin/python - {shlex.quote(stack.checkout)} {STATE}/service.key {s.id} {shlex.quote(run)}", user=NAME, input=OF_BEFORE))
    assert said == {"holder": "refused", "executor": "refused"}, f"SBX-49, SBX-29, JOB-13: {said}"
    assert s.id in stack.runs.sessions(), "STK-12: the session is not listed any more"
    stack.runs.start(s.run, resume=True).up()


# A holder and an executor of before, on the host still, asking the service again.
OF_BEFORE = """import hashlib, hmac, json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
key, session, run = open(sys.argv[2], "rb").read(), sys.argv[3], sys.argv[4]
def asked(who, op, **args):
    try:
        Client("sandbox", who + "." + hmac.new(key, who.encode(), hashlib.sha256).hexdigest()).stream(op, **args).close()
        return "taken"
    except Error as e:
        return e.kind
print(json.dumps({"holder": asked("holder@" + session, "hold_session", session=session, end=0), "executor": asked("executor@" + run, "jobs")}))
"""


# --- SEC-120: what a run's code puts in a socket's place -----------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", ["a link to the broker's socket", "a file"])
def test_SEC_120_a_page_server_whose_socket_is_something_else_is_not_taken_as_listening(stack, what):
    """SEC-120, SBX-23: a plugin's page server puts, in its socket's place, a link to the Docker broker's socket, which the sandbox service has and could connect to, or a file, and ends some seconds later: the driver is told `failed` with the server's last line, not where a server listens."""
    place = f"{shlex.quote(stack.checkout)}/plugins/probe"
    server = {"a link to the broker's socket": "os.symlink('/run/claude-sandbox/broker.sock', at)", "a file": "open(at, 'w').write('x')"}[what]
    kept = stack.sh(f"cat {place}/plugin.py", user=NAME)
    try:
        stack.sh(f"cat >{place}/page.py && chmod 755 {place}/page.py", user=NAME, input=f"#!/usr/bin/env python3\nimport os, sys, time\nat = os.environ['WEB_SOCKET']\n{server}\ntime.sleep(5)\nsys.exit('it never listened')\n")
        stack.sh(f"cat >{place}/plugin.py", user=NAME, input=kept.replace("    api.on_exit(left)\n", "    api.on_exit(left)\n    api.server(['./page.py'])\n"))
        stack.committed("a page server that puts something else there")
        assert stack.install().status == 0
        s = stack.runs.start().up()
        run = container(stack, s.own)["Config"]["Labels"]["claude-sandbox.run"]
        said = json.loads(stack.sh(f"{shlex.quote(stack.checkout)}/.venv/bin/python - {shlex.quote(stack.checkout)} {shlex.quote(run)}", user=NAME, input=PAGE))
        assert said.get("kind") == "failed" and "it never listened" in said["message"], f"SEC-120: with {what} in its socket's place: {said}"
    finally:
        stack.sh(f"cat >{place}/plugin.py && rm -f {place}/page.py", user=NAME, input=kept)
        stack.committed("the plugin of before")
        assert stack.install().status == 0


PAGE = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
try:
    print(json.dumps({"ok": Client("sandbox").call("page_server", run=sys.argv[2], plugin="probe")}))
except Error as e:
    print(json.dumps({"kind": e.kind, "message": e.message}))
"""
