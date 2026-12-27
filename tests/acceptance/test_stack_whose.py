"""Whose a container is, on a host of the test's own with the services' stack up (stack_host.py: a real Docker under a real systemd): SECURITY.md SEC-119 (the broker) and SEC-121 (root's stack.py); ARCHITECTURE.md › Whose a container is; and
REQUIREMENTS.md › install.sh: INST-152 with real units, for part 4.3b2 of stage 4: its step 1, and of SEC-121 what step 2 adds: a number counts from 1 up.

Tried as whoever it is to hold off would: NAME, who may ask the broker and have it build images, and wants a container that Docker Compose takes for a service's; and with what a broker of before this step let through and Docker Compose itself
left half made, put there by root. What holds before the step already, and is to go on holding: what a service may ask of a services' container, that
a stranger hides no taken port, that no container without the stack's label is touched, and that install.sh does not restart the unit it runs in. The rule in every case: a service's own container runs, and no other has its place."""
import json
import re
import shlex
import time

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import HOME, NAME, STATE, UID, Up, answering, pings

STACK_UNIT = "claude-sandbox-stack.service"
HASH = "0" * 64
AGENTS = {"service": "agent", "config_hash": HASH, "oneoff": "False", "container_number": "1"}  # what Compose's own container of the agent service is labelled with, but for the project


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.installed = h.install()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up; after the test nothing is there but the services' own containers, up again where the test left them otherwise."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        own = {f"claude-sandbox-{n}-1" for n in host.services}
        names = dict(reversed(line.split()) for line in host.docker("ps", "--all", "--no-trunc", "--format", "{{.ID}} {{.Names}}").splitlines())
        for cid in (cid for name, cid in names.items() if name not in own):
            host.docker("rm", "--force", cid)
        if set(running(host)) != set(host.services):
            host.ask("stack.up")
        host.until(lambda: all(v == "pong" for v in pings(host, *PORTS).values()), 60, 1)


def running(host) -> dict:
    """{service: the ID of its own container, by its name, which runs}, as Docker itself has it."""
    lines = host.docker("ps", "--no-trunc", "--filter", f"label=com.docker.compose.project={stack_host.PROJECT}", "--format", '{{.Names}} {{.Label "com.docker.compose.service"}} {{.ID}}').splitlines()
    return {service: cid for name, service, cid in (line.split() for line in lines if len(line.split()) == 3) if name == f"claude-sandbox-{service}-1"}


def sound(host, *strays, when: str) -> dict:
    """Every service's own container runs and answers, and none of the strays is there: running()."""
    now = running(host)
    assert set(now) == set(host.services), f"SEC-121: {when}: of the services' own containers there run {sorted(now)}:\n{host.docker('ps', '--all')}"
    left = [cid for cid in strays if host.there(cid)]
    assert not left, f"SEC-121: {when}: the container that is not the stack's is there still:\n{host.docker('ps', '--all')}"
    answering(host)
    return now


# --- SEC-119: the broker, asked as NAME ---------------------------------------------------------------------------------------------------------------------------------

ON_ONE = {"sandbox.start": {}, "sandbox.stop": {"timeout": 0}, "sandbox.remove": {"force": True}, "sandbox.exec": {"command": ["cat", f"{STATE}/service.key"]}, "sandbox.logs": {}, "sandbox.attach": {}}


@pytest.mark.parametrize("op", ON_ONE)
def test_SEC_119_a_container_of_the_stack_is_to_NAME_as_if_there_were_none(stack, op):
    """SEC-119: NAME names a service's container, the user's executor's or the sweep's to the broker, by its name, its ID and the first 12 characters of it, to start, stop or remove it, to run a command in it (one that reads the service key), for its output and to attach to it:
    answered as for a container that never was, word for word but its name; every service's container is the one of before, running since it did."""
    before = running(stack)
    since = {n: stack.service(n)["State"]["StartedAt"] for n in before}
    never = json.dumps(stack.ask(op, id="claude-sandbox-never", **ON_ONE[op])).replace("claude-sandbox-never", "<name>")
    assert json.loads(never).get("missing") is True, f"SEC-106: {never}"
    wrong = {}
    for name in ("agent", "poll", "user-executor", "sweep"):
        for named in (f"claude-sandbox-{name}-1", before[name], before[name][:12]):
            said = json.dumps(stack.ask(op, id=named, **ON_ONE[op])).replace(named, "<name>")
            if said != never:
                wrong[named] = said[:300]
    assert not wrong, f"SEC-119: {op} is answered otherwise than for one that never was ({never}): {wrong}"
    time.sleep(1)
    assert running(stack) == before and {n: stack.service(n)["State"]["StartedAt"] for n in before} == since, f"SEC-119: {op} changed the stack"


def test_SEC_119_what_a_service_may_ask_of_a_services_container_is_answered(stack):
    """SEC-119's other side: `sandbox.inspect`, `sandbox.list`, `sandbox.watch`, `network.connect` and `network.disconnect` of a service's container: carried out, the container running all the while (the sandbox service connects it to a run's
    networks by them from step 2 on: NET-06)."""
    cid = running(stack)["poll"]
    assert stack.ask("sandbox.inspect", id="claude-sandbox-poll-1")["result"]["id"] == cid
    assert cid in [c["id"] for c in stack.ask("sandbox.list")["result"]]
    assert cid in json.dumps(stack.ask("sandbox.watch"))
    assert "result" in stack.ask("network.create", name="cs-of-a-run")
    try:
        for op, on in (("network.connect", True), ("network.disconnect", False)):
            more = {"aliases": ["poll"]} if on else {}
            said = stack.ask(op, network="cs-of-a-run", id="claude-sandbox-poll-1", **more)
            assert "result" in said, f"SEC-119: {op}: {said}"
            assert (f"cs-{UID}-cs-of-a-run" in stack.service("poll")["NetworkSettings"]["Networks"]) is on, op
    finally:
        stack.ask("network.remove", network="cs-of-a-run")
    assert running(stack)["poll"] == cid


# What NAME has built, that a container of it would be one of the stack's to Compose: the label in the recipe, and brought by the image it is built on.
RECIPE = "FROM claude-sandbox-host\nLABEL com.docker.compose.project=claude-sandbox com.docker.compose.service=agent com.docker.compose.oneoff=False com.docker.compose.container-number=1 com.docker.compose.config-hash=" + HASH + "\n"


def test_SEC_119_NAME_gets_no_container_that_compose_would_take_for_a_services(stack):
    """SEC-119, SEC-121, on the whole way NAME has without the sandbox service: the broker builds an image with Compose's labels of the agent service in it, and one on top of that; a container of either, with a mount and without, and one under a service's
    container's name or under that of a container of STK-30, there or not, also while that service has none: refused each time, nothing made and no mount left staged; then `stack.restart` and `stack.up`: each service's own container runs."""
    for tag, recipe in (("claude-sandbox-mine", RECIPE), ("claude-sandbox-mine:on-top", "FROM claude-sandbox-mine\nLABEL more=1\n")):
        assert stack.build(tag, recipe) == 0, "the check itself: the image is not built"
    stack.sh(f"mkdir -p {HOME}/shared", user=NAME)
    before = stack.docker("ps", "--all", "--quiet", "--no-trunc")
    asked = [{"name": "claude-sandbox-stranger", "image": image, **more} for image in ("claude-sandbox-mine", "claude-sandbox-mine:on-top")
             for more in ({}, {"mounts": [{"source": f"{HOME}/shared", "target": "/m"}]})]
    asked += [{"name": f"claude-sandbox-{name}-{n}", "image": "claude-sandbox-host"} for name in ("agent", "sandbox", "user-executor", "sweep", "web", "orchestrator") for n in (1, 2)]
    asked += [{"name": "0123456789ab_claude-sandbox-agent-1", "image": "claude-sandbox-host"}]  # as Compose names a new one for a moment
    for args in asked:
        said = stack.ask("sandbox.create", entrypoint="sleep", command=["600"], **args)
        assert said.get("refused") is True, f"SEC-119: {args}: {said}"
        assert stack.docker("ps", "--all", "--quiet", "--no-trunc") == before, f"SEC-119: refused, and a container is there: {args}"
        assert not stack.sh("find /run/claude-sandbox-broker -mindepth 1"), f"SEC-119: a mount of what was refused is staged still: {args}"
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    said = stack.ask("sandbox.create", name="claude-sandbox-agent-1", image="claude-sandbox-host", entrypoint="sleep", command=["600"])
    assert said.get("refused") is True, f"SEC-119: while the agent service has no container, its name is had: {said}"
    assert "result" in stack.ask("stack.up")
    sound(stack, when="after what was refused")
    assert "result" in stack.ask("stack.restart", container="agent")
    sound(stack, when="after what was refused, and a restart")
    for image in ("claude-sandbox-mine:on-top", "claude-sandbox-mine"):
        stack.docker("rmi", image)


# --- SEC-121: root's stack.py ----------------------------------------------------------------------------------------------------------------------------------------------

# Containers with the label by which Compose finds the stack's project that are none of the stack's: (their name, their other labels). ARCHITECTURE.md, Whose a container is, has what Compose does with each.
STRAYS = {
    "a service's labels and a hash": ("claude-sandbox-stranger", AGENTS),
    "a service's label and no hash": ("claude-sandbox-stranger", {"service": "agent"}),
    "a hash and a service the file does not have": ("claude-sandbox-stranger", {**AGENTS, "service": "nosuch"}),
    "the project's label alone": ("claude-sandbox-stranger", {}),
    "a one-off's labels": ("claude-sandbox-stranger", {**AGENTS, "oneoff": "True"}),
    "what Compose left half made": ("0123456789ab_claude-sandbox-agent-1", AGENTS),
    "another service's name": ("claude-sandbox-agent-11", {**AGENTS, "service": "poll", "container_number": "11"}),
    "the number 0": ("claude-sandbox-agent-0", {**AGENTS, "container_number": "0"}),
    "a number with a zero in front": ("claude-sandbox-agent-01", {**AGENTS, "container_number": "01"}),
    # Under a name that Compose would give, so that no name tells it from the service's own: each lacks one thing alone, and the last nothing but the lowest number.
    "all but a hash": ("claude-sandbox-agent-2", {k: v for k, v in {**AGENTS, "container_number": "2"}.items() if k != "config_hash"}),
    "all, but marked as a one-off": ("claude-sandbox-agent-2", {**AGENTS, "container_number": "2", "oneoff": "True"}),
    "all but the service's label": ("claude-sandbox-agent-2", {k: v for k, v in {**AGENTS, "container_number": "2"}.items() if k != "service"}),
    "all, but another number than its name's": ("claude-sandbox-agent-2", AGENTS),
}


@pytest.mark.parametrize("which", STRAYS)
def test_SEC_121_a_container_that_has_only_the_projects_label_is_removed_and_every_service_runs(stack, which):
    """SEC-121: such a container, running, and `stack.restart` of the agent service; then another, only made, and `stack.up` with the agent's container to be made anew: each succeeds, the container is gone, the one only made without ever having been started,
    and each container of the stack is the service's own, which runs and answers; no other service's was touched by the restart."""
    name, labels = STRAYS[which]
    before, cid = running(stack), stack.stray(name, **labels)
    said = stack.ask("stack.restart", container="agent")
    assert "result" in said, f"SEC-121: stack.restart beside {which}: {said}"
    now = sound(stack, cid, when=f"stack.restart beside a container with {which}")
    assert now.pop("agent") not in (before.pop("agent"), cid) and now == before, "STK-08: not the agent service's container alone was made anew"
    since = stack.sh("date +%s.%N").strip()
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    cid = stack.stray(name, run=False, **labels)
    said = stack.ask("stack.up")
    assert "result" in said, f"SEC-121: stack.up beside {which}: {said}"
    sound(stack, cid, when=f"stack.up beside a container with {which}")
    started = stack.docker("events", "--since", since, "--until", stack.sh("date +%s.%N").strip(), "--filter", f"container={cid}", "--filter", "event=start")
    assert not started, f"SEC-121: the container that is not the stack's was started: {started}"


def test_SEC_121_at_an_update_every_service_is_made_anew_beside_such_containers(stack):
    """SEC-121 at the moment that hurt (measured: Compose removed the service's own container, did not start the one it made, and ended with status 0): the definition of every service's container is another (its log level, SVC-07), and there is one container
    with Compose's labels and a hash for each of two services: `./install.sh` ends with status 0, no container is one of before, each service answers, and the strangers are gone."""
    before = running(stack)
    strays = [stack.stray(f"claude-sandbox-stranger-of-{n}", **{**AGENTS, "service": n}) for n in ("agent", "credentials")]
    try:
        done = stack.install(env={"CLAUDE_SANDBOX_LOG": "debug"})
        assert done.status == 0, f"SEC-121: {done.said[-2500:]}"
        now = sound(stack, *strays, when="after an update")
        assert not set(now.values()) & set(before.values()), "STK-06: a container of before runs on"
    finally:
        stack.install()


def test_SEC_121_roots_unit_brings_the_stack_up_beside_such_a_container(stack):
    """SEC-121, STK-03: the same by root's unit, as at a boot: the services' containers are gone and two with the agent service's labels run, one with a hash: the unit succeeds, and every service has its own."""
    strays = [stack.stray("claude-sandbox-stranger", **AGENTS), stack.stray("claude-sandbox-stranger-2", service="agent")]
    stack.docker("rm", "--force", *running(stack).values())
    done = stack.run(f"systemctl restart {STACK_UNIT}")
    assert done.status == 0, f"SEC-121: {done.said}{stack.run(f'journalctl -u {STACK_UNIT} -n 20 --no-pager').said}"
    sound(stack, *strays, when="after root's unit")


def test_SEC_121_status_counts_the_stacks_own_containers_alone(stack):
    """SEC-121, STK-08: `stack.status` beside a running container with the agent service's labels: with the service's own there it says that one's start; with the service's own gone it says that the agent service does not run, and names no service that the file does
    not have."""
    since = stack.service("agent")["State"]["StartedAt"]
    stack.stray("claude-sandbox-stranger", **AGENTS)
    stack.stray("claude-sandbox-stranger-2", service="nosuch")
    said = stack.ask("stack.status")["result"]["containers"]
    assert set(said) == set(stack.services) and said["agent"]["running"] is True and said["agent"]["since"] == since, f"SEC-121: {said['agent']}, the agent service's own runs since {since}"
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    said = stack.ask("stack.status")["result"]["containers"]
    assert said["agent"]["running"] is False, f"SEC-121: a stranger is counted as the agent service's container: {said['agent']}"


def test_SEC_121_of_several_that_pass_for_one_services_the_lowest_number_counts(stack):
    """SEC-121: beside the agent service's own container two more run that have all that Compose gives one, numbered 2 and 10: `stack.status` gives the start of number 1, then, that one gone, of number 2, and not of 10, which comes before it as text;
    `stack.restart`, with number 1 there, removes both and leaves the service its own."""
    since = stack.service("agent")["State"]["StartedAt"]
    more = {n: stack.stray(f"claude-sandbox-agent-{n}", **{**AGENTS, "container_number": n}) for n in ("2", "10")}
    starts = {n: json.loads(stack.docker("inspect", cid))[0]["State"]["StartedAt"] for n, cid in more.items()}
    said = stack.ask("stack.status")["result"]["containers"]["agent"]
    assert (said["running"], said["since"]) == (True, since), f"SEC-121: not number 1's start, {since}, of these: {starts}: {said}"
    assert "result" in stack.ask("stack.restart", container="agent")
    sound(stack, *more.values(), when="stack.restart beside the numbers 2 and 10")
    more = {n: stack.stray(f"claude-sandbox-agent-{n}", **{**AGENTS, "container_number": n}) for n in ("2", "10")}
    starts = {n: json.loads(stack.docker("inspect", cid))[0]["State"]["StartedAt"] for n, cid in more.items()}
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    said = stack.ask("stack.status")["result"]["containers"]["agent"]
    assert (said["running"], said["since"]) == (True, starts["2"]), f"SEC-121: not number 2's start of these: {starts}: {said}"


@pytest.mark.parametrize("which", ["another service's name", "all but the service's label", "all, but another number than its name's"])
def test_SEC_121_status_counts_none_whose_labels_and_name_do_not_agree(stack, which):
    """SEC-121: such a container runs, and the services whose name or label it has have none of their own: `stack.status` says of each that it does not run."""
    name, labels = STRAYS[which]
    stack.stray(name, **labels)
    stack.docker("rm", "--force", "claude-sandbox-agent-1", "claude-sandbox-poll-1")
    said = stack.ask("stack.status")["result"]["containers"]
    assert [n for n in ("agent", "poll") if said[n]["running"]] == [], f"SEC-121: a container with {which} is counted as a service's: {said}"


@pytest.mark.parametrize("number", ["0", "01"])
def test_SEC_121_only_a_number_from_1_up_is_a_services(stack, number):
    """SEC-121: a container that has all of the agent service's but its number, `0` or one with a zero in front, in its label and its name alike, which would be the first by its number: with the service's own there `stack.status` gives that one's start; with that one gone it says that the service
    does not run; and `stack.restart` leaves the service with a container of its own, numbered 1, and no other."""
    since = stack.service("agent")["State"]["StartedAt"]
    cid = stack.stray(f"claude-sandbox-agent-{number}", **{**AGENTS, "container_number": number})
    said = stack.ask("stack.status")["result"]["containers"]["agent"]
    assert (said["running"], said["since"]) == (True, since), f"SEC-121: the container numbered {number} is taken for the agent service's: {said}, whose own runs since {since}"
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    said = stack.ask("stack.status")["result"]["containers"]["agent"]
    assert said["running"] is False, f"SEC-121: the container numbered {number} stands in for the agent service: {said}"
    assert "result" in stack.ask("stack.restart", container="agent")
    sound(stack, cid, when=f"stack.restart beside a container numbered {number}")


def test_SEC_121_STK_17_a_stranger_does_not_hide_that_a_services_port_is_taken(stack):
    """SEC-121, STK-17: the agent service's own container is gone, another program has its port, and a container with the service's labels runs: `stack.up` fails naming the port and the service, as without the stranger, not as if the service ran."""
    port = PORTS["agent"]
    stack.docker("rm", "--force", "claude-sandbox-agent-1")
    stack.stray("claude-sandbox-stranger", service="agent")
    stack.sh(f"systemd-run --quiet --unit cs-test-taken python3 -c \"import socket, time; s = socket.create_server(('127.0.0.1', {port})); time.sleep(3600)\"")
    try:
        assert stack.until(lambda: stack.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{port}'").status == 0, 20)
        said = stack.ask("stack.up")
        assert "error" in said and "refused" not in said and re.search(rf"\b{port}\b", said["error"]) and "agent" in said["error"], f"STK-17: {said}"
    finally:
        stack.run("systemctl stop cs-test-taken; systemctl reset-failed cs-test-taken")


def test_SEC_121_no_container_without_the_stacks_label_is_touched(stack):
    """SEC-121's other side: containers of another project of Compose's, one of them named like a service's, one of a run's agent and one with no label at all run on through `stack.up`, `stack.restart` and an update of nothing."""
    theirs = [stack.stray("widget-agent-1", **{**AGENTS, "project": "widget"}), stack.stray("claude-sandbox-stranger", **{**AGENTS, "project": "claude-sandbox-2"}),
              stack.docker("run", "--detach", "--name", "sandbox-0a1b2c", "--label", f"claude-sandbox.owner={UID}", "--entrypoint", "sleep", "claude-sandbox-host", "3600").strip(),
              stack.docker("run", "--detach", "--name", "somebodys", "--entrypoint", "sleep", "claude-sandbox-host", "3600").strip()]
    for op, args in (("stack.up", {}), ("stack.restart", {"container": "agent"})):
        assert "result" in stack.ask(op, **args)
        there = stack.docker("ps", "--quiet", "--no-trunc").split()
        assert set(theirs) <= set(there), f"SEC-121: {op} touched a container that has not the stack's label:\n{stack.docker('ps', '--all')}"


# --- INST-152: a driver's unit, under a real systemd ----------------------------------------------------------------------------------------------------------------------------

DRIVER = "claude-sandbox-orchestrator.service"


def main_pid(host) -> str:
    return host.sh(f"systemctl --user show -p MainPID --value {DRIVER}", user=NAME).strip()


def test_INST_152_a_plain_install_restarts_a_drivers_unit_whose_code_changed_and_no_other(stack):
    """INST-152, with the orchestrator driver's unit as install.sh registered it: run again with nothing changed, its process is the one of before; its own code changed, then the driver interface's: another process each time, and the unit active; and what it asks the services with is
    the code that is there, since the process started after the file was written."""
    first = main_pid(stack)
    assert first != "0", f"the check itself: {DRIVER} does not run: {stack.run(f'systemctl --user status {DRIVER} --no-pager', user=NAME).said}"
    assert stack.install().status == 0 and main_pid(stack) == first, "INST-152: restarted though nothing changed"
    for file in ("drivers/orchestrator/main.py", "src/interfaces/driver/host/sessions.py"):
        time.sleep(1.1)  # systemd says when a unit started in whole seconds
        stack.sh(f"echo '# an update' >>{shlex.quote(f'{stack.checkout}/{file}')}", user=NAME)
        stack.committed(f"an update of {file}")
        before, done = main_pid(stack), stack.install()
        assert done.status == 0, done.said[-2500:]
        assert main_pid(stack) not in (before, "0"), f"INST-152: {file} changed, and the unit runs on with the code of before"
        assert stack.sh(f"systemctl --user is-active {DRIVER}", user=NAME).strip() == "active"


def test_INST_152_an_install_that_runs_in_the_unit_itself_does_not_restart_it(stack):
    """INST-152: install.sh started by the unit's own process, after the driver's code changed: it runs to its end, with exit status 0, and the unit's process is the one of before: whoever runs it in there restarts it."""
    place, said = f"{HOME}/.config/systemd/user/{DRIVER}.d", f"{HOME}/in-the-unit"
    script = f"#!/bin/bash\nwhile [ ! -e {said}.go ]; do sleep 0.2; done\n{shlex.quote(stack.checkout)}/install.sh --yes --no-launchers --skip web >{said}.said 2>&1 </dev/null\necho $? >{said}.new && mv {said}.new {said}.status\nsleep 3600\n"
    stack.sh(f"mkdir -p {place} && cat >{said}.sh && chmod 755 {said}.sh", user=NAME, input=script)
    try:
        stack.sh(f"cat >{place}/test.conf && systemctl --user daemon-reload && systemctl --user restart {DRIVER}", user=NAME, input=f"[Service]\nExecStart=\nExecStart={said}.sh\nEnvironment=HOME={HOME}\n")
        pid = main_pid(stack)
        time.sleep(1.1)
        stack.sh(f"echo '# an update' >>{shlex.quote(stack.checkout)}/drivers/orchestrator/main.py", user=NAME)
        stack.committed("an update of the driver")
        stack.sh(f"touch {said}.go", user=NAME)
        assert stack.until(lambda: stack.run(f"test -e {said}.status").status == 0 or main_pid(stack) != pid, 600, 1), "the check itself: install.sh did not end"  # it builds the image anew, which has the drivers' code (STK-05)
        assert main_pid(stack) == pid, "INST-152: install.sh ended the unit it runs in, and itself with it"
        assert stack.sh(f"cat {said}.status").strip() == "0", stack.sh(f"tail -c 2500 {said}.said")
    finally:
        stack.sh(f"rm -rf {place} {said}.*; systemctl --user daemon-reload; systemctl --user restart {DRIVER}", user=NAME)
