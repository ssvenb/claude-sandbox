"""install-host.sh on a host whose services run in containers, which always do (REQUIREMENTS.md › install-host.sh: INST-15, INST-108, INST-151, INST-153, INST-154, INST-165, INST-166; › Docker's build cache: INST-39, INST-41, INST-149, INST-150; › The services' containers: STK-18, STK-46, STK-47), for part 4.3b2
of stage 4: what a run of it that was cut short leaves is made good by the next one (INST-153, INST-154); the build cache is set and Docker restarted, which starts the stack's containers again itself (STK-46); Sysbox is installed, for which they are removed first, and they are back before install-host.sh ends, whether or not it succeeded; and a run's container still holds both back. Whatever of it happens, the stack's volume is there after it with what it held, and each service has its part (STK-22; ARCHITECTURE.md, To be shown first in stage 5).

Before the step already, and to go on holding: any other container holds both back, and nothing is touched where it never comes to installing.

On a host of the test's own (stack_host.py: a real Docker under a real systemd), with Sysbox's real package from its GitHub release, whose scripts want no container there, running or not (ARCHITECTURE.md, To be shown first: this is the
second of its two rows). What of it is a stand-in: Docker is not a Debian package there, but its programs under a unit of the test's."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import COMPOSE, DATA, GID, NAME, STATE, UID, WORKSPACES, Up, answering, kept, pings

OTTO = "otto"
DAEMON = "/etc/docker/daemon.json"
VERSION, SHA256 = "0.7.1", "9d6d5484f980d0a17f86c492c1262015c2afb66280bdb97215b79fde6a0261c5"  # of its .deb for amd64, on GitHub
PINNED = ("--sysbox-version", VERSION, "--sysbox-sha256", SHA256)
DOWN = "/etc/systemd/system/docker.service.d/test-does-not-start.conf"


# STK-22: a file in each of the three directories of the stack's volume, of a name that no service takes for its own, and the service that has it.
MARKS = {f"{STATE}/plugin-data/of-before": "plugin-data", f"{WORKSPACES}/of-before/file": "sandbox", f"{DATA}/of-before/file": "sandbox"}


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.installed = h.install()
        h.kept = h.sh(f"cat {DAEMON}")
        for file in MARKS:
            h.sh(f"mkdir -p {kept(file).rpartition('/')[0]} && echo of-before >{kept(file)} && chown {UID}:{GID} {kept(file).rpartition('/')[0]} {kept(file)}")  # a directory that is there keeps its mode
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up, Sysbox there (its stand-in) and the build cache set, as the file's first run left it; each test takes away what it is about."""
    up = Up(host)
    yield up
    if not up.looked or host.installed.status != 0:
        return
    if host.sh("dpkg --audit; ls /var/lib/dpkg/updates"):  # what a test had killed: no later one is about it
        host.sh("dpkg --purge --force-all sysbox-ce >/dev/null 2>&1; dpkg --configure -a >/dev/null 2>&1; true")
    # Docker first, which a test may have left down.
    if host.sh(f"cat {DAEMON}") != host.kept or host.run("systemctl is-active docker").status != 0 or host.run("test -e /usr/local/bin/sysbox-runc").status != 0:
        host.sh("ln -sf /usr/local/bin/runc /usr/local/bin/sysbox-runc")
        docker_with(host, host.kept)
    for name in host.docker("ps", "--all", "--format", "{{.Names}}").split():
        if name not in {f"claude-sandbox-{n}-1" for n in host.services}:
            host.docker("rm", "--force", name)
    if set(ids(host)) != set(host.services):
        host.ask("stack.up")
    host.until(lambda: all(v == "pong" for v in pings(host, *PORTS).values()), 60, 1)


def docker_with(host, text: str) -> None:
    """Docker started anew with that daemon.json; the stack's containers run after it, as Docker has them (STK-46)."""
    host.sh(f"rm -f {DOWN}; cat >{DAEMON} && systemctl daemon-reload && systemctl reset-failed docker.service && systemctl restart docker.service", input=text)
    host.until(lambda: set(host.ids()) == set(host.services), 60)


def ids(host) -> dict:
    """{service: the ID of its container that runs}."""
    return host.ids()


def small_cache(host) -> None:
    """The build cache keeps too little: install-host.sh is to set it and restart Docker (INST-39, INST-49)."""
    docker_with(host, json.dumps({**json.loads(host.kept), "builder": {"gc": {"enabled": True, "defaultKeepStorage": "2GB"}}}))


def no_sysbox(host) -> None:
    """Neither Sysbox nor its runtime in Docker: install-host.sh is to install its package."""
    host.sh("rm -f /usr/local/bin/sysbox-runc; dpkg --purge --force-all sysbox-ce >/dev/null 2>&1; dpkg --configure -a >/dev/null 2>&1; true")
    text = json.loads(host.sh(f"cat {DAEMON}"))
    text.pop("runtimes", None)
    docker_with(host, json.dumps(text))
    assert "sysbox" not in runtimes(host), "the check itself: Docker lists it still"


def runtimes(host) -> str:
    return host.docker("info", "--format", "{{range $name, $_ := .Runtimes}}{{$name}} {{end}}")


def keeps(host) -> str:
    return json.loads(host.sh(f"cat {DAEMON}")).get("builder", {}).get("gc", {}).get("defaultKeepStorage")


def docker_pid(host) -> str:
    return host.sh("systemctl show -p MainPID --value docker.service").strip()


def holds(host, when: str) -> None:
    """STK-22: the stack's volume has what it held, and the services have it in their containers."""
    there = {file: host.run(f"cat {kept(file)}").said.strip() for file in MARKS}
    assert set(there.values()) == {"of-before"}, f"STK-22: {when}: of what the stack's volume held there is: {there}"
    seen = {file: host.run(f"docker exec claude-sandbox-{name}-1 cat {file}").said.strip() for file, name in MARKS.items()}
    assert set(seen.values()) == {"of-before"}, f"STK-22: {when}: the services' containers have of it: {seen}"


def back(host, before: dict, when: str, removed: bool = True) -> None:
    """INST-151, STK-46, STK-22: every service answers within 60 s, in a container made anew where they were removed, not only stopped, for Sysbox's package, or else in the one of before, which Docker started again itself; and has what it kept."""
    answering(host, 60)
    host.until(lambda: set(ids(host)) == set(host.services), 60)
    now = ids(host)
    assert set(now) == set(host.services), f"INST-151: {when}: of the services there run {sorted(now)}"
    assert removed or now == before, f"INST-151, STK-46: {when}: made anew, though Docker was only restarted: {[n for n in now if now[n] != before.get(n)]}"
    assert not removed or not set(now.values()) & set(before.values()), f"INST-151: {when}: a service's container is the one of before: it was not removed for Sysbox's package"
    holds(host, when)


# --- INST-39, INST-49, INST-151: the build cache ---------------------------------------------------------------------------------------------------------------------------

def test_INST_39_INST_151_the_services_alone_do_not_hold_the_build_cache_back(stack):
    """INST-39, INST-41, INST-15, INST-151, STK-46: the services' containers run and no other, and the build cache keeps 2 GB: install-host.sh sets it to 40 GB, restarts Docker and ends with status 0, saying nothing of running containers; no container of the stack was removed, and each answers after it, started by Docker. Run
    again, it changes nothing: Docker and each container are those of before (INST-18)."""
    small_cache(stack)
    before, docker = ids(stack), docker_pid(stack)
    done = stack.install_host()
    assert done.status == 0 and keeps(stack) == "40GB", f"INST-39: exit status {done.status}, it keeps {keeps(stack)}:\n{done.said[-2000:]}"
    assert "containers are running" not in done.said and "⚠️" not in done.said, f"INST-41: {done.said[-2000:]}"
    assert docker_pid(stack) != docker, "INST-49: Docker was not restarted"
    back(stack, before, "the build cache", removed=False)
    now, docker = ids(stack), docker_pid(stack)
    again = stack.install_host()
    assert again.status == 0 and ids(stack) == now and docker_pid(stack) == docker, f"INST-18: the second run changed something: {again.said[-1500:]}"


# Another container than the services', running: what each is made with.
OTHERS = {"a run's agent's": ("sandbox-0a1b2c", ("--label", f"claude-sandbox.owner={UID}")),
          "one with the project's label that is not the stack's": ("claude-sandbox-stranger", ("--label", "com.docker.compose.project=claude-sandbox", "--label", "com.docker.compose.service=agent")),
          "somebody's": ("somebodys", ())}


@pytest.mark.parametrize("whose", OTHERS)
def test_INST_41_INST_108_any_other_container_holds_both_back_and_nothing_is_touched(stack, whose):
    """INST-41, INST-108, INST-15: beside the services one other container runs (the last by SEC-121's reading of whose a container is): neither Sysbox nor the build cache is set up, both are said, and the run goes on, with status 0: Docker, its file, the services' containers and that one are as they were."""
    small_cache(stack)
    no_sysbox(stack)
    name, how = OTHERS[whose]
    cid = stack.docker("run", "--detach", "--name", name, *how, "--entrypoint", "sleep", "claude-sandbox-runs", "3600").strip()
    before, docker, text = ids(stack), docker_pid(stack), stack.sh(f"cat {DAEMON}")
    done = stack.install_host()
    assert done.status == 0, done.said[-2000:]
    assert "Sysbox is left as it is" in done.said, f"INST-108: {done.said[-2000:]}"
    assert [line for line in done.said.splitlines() if "containers are running" in line and DAEMON in line], f"INST-41: {done.said[-2000:]}"
    assert (stack.sh(f"cat {DAEMON}"), docker_pid(stack), ids(stack)) == (text, docker, before), "INST-41, INST-108: something was changed"
    assert cid in stack.docker("ps", "--quiet", "--no-trunc").split(), f"INST-15: the container that is not the services' was ended: {whose}"


# --- INST-108, INST-151: Sysbox, its real package --------------------------------------------------------------------------------------------------------------------------------

def test_INST_151_sysbox_installs_on_a_host_whose_services_run(stack):
    """INST-151, INST-12, INST-108: the services run, no other container does, Sysbox is missing and the build cache too small: `install-host.sh --sysbox-version … --sysbox-sha256 …` installs the package and sets the cache, status 0; Docker lists the runtime; every
    service answers within 60 s after it, in a container made anew. Run again, it changes nothing."""
    small_cache(stack)
    no_sysbox(stack)
    before = ids(stack)
    done = stack.install_host(*PINNED)
    assert done.status == 0, f"INST-151: exit status {done.status}\n{done.said[-3500:]}"
    assert "Sysbox is left as it is" not in done.said, f"INST-151, INST-108: the services alone held Sysbox back: {done.said[-2000:]}"
    assert stack.sh("dpkg-query -W -f='${Status} ${Version}' sysbox-ce") == f"install ok installed {VERSION}.linux", f"INST-12: {done.said[-2500:]}"
    assert "sysbox-runc" in runtimes(stack).split() and keeps(stack) == "40GB", f"INST-12, INST-39: {runtimes(stack)}, {keeps(stack)}"
    back(stack, before, "Sysbox and the build cache")
    now = ids(stack)
    again = stack.install_host(*PINNED)
    assert again.status == 0 and ids(stack) == now, f"INST-18: {again.said[-1500:]}"


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "not pinned"])
def test_INST_151_where_sysboxs_package_does_not_install_the_services_come_back_all_the_same(stack, pinned):
    """INST-151: beside the services lies a container of somebody's that has ended, which does not hold Sysbox back (nothing but the services runs), but which its package does not install beside: the package's own scripts fail, after the services were removed. The version asked for:
    install-host.sh stops with exit status 1; none asked for: it warns and goes on, with status 0. Every service answers within 60 s after it, either way, and that container is there still."""
    no_sysbox(stack)
    stack.docker("create", "--name", "somebodys", "--entrypoint", "sleep", "claude-sandbox-runs", "3600")
    before = ids(stack)
    done = stack.install_host(*(PINNED if pinned else ()))
    assert "Sysbox is left as it is" not in done.said, f"INST-151, INST-108: the services alone held Sysbox back: {done.said[-2000:]}"
    assert re.search(r"(❌|⚠️ ) install-host\.sh: Sysbox did not install", done.said), f"the check itself: the package installed: {done.said[-2500:]}"
    assert done.status == (1 if pinned else 0), f"INST-12: exit status {done.status}\n{done.said[-2500:]}"
    back(stack, before, "a package that does not install")
    assert "somebodys" in stack.docker("ps", "--all", "--format", "{{.Names}}").split(), "INST-15: the container of somebody's is gone"


def test_INST_151_the_services_run_on_where_it_never_comes_to_installing(stack):
    """INST-151, INST-12: Sysbox's .deb does not match the hash given: install-host.sh stops with exit status 1 before anything is to restart Docker: no service's container was touched."""
    no_sysbox(stack)
    before = ids(stack)
    done = stack.install_host("--sysbox-version", VERSION, "--sysbox-sha256", "0" * 64)
    assert done.status == 1 and "does not match" in done.said, done.said[-1500:]
    assert ids(stack) == before, "INST-151: the services were ended for nothing"


def test_INST_151_a_daemon_json_that_is_none_stops_it_and_the_stack_is_back(stack):
    """INST-151 ("whatever stops install-host.sh after it"), INST-39: Sysbox is missing and Docker's daemon.json, which Docker read before, is no JSON by now: whatever comes of the package, for which the stack's containers go, install-host.sh stops at the build cache with exit status 1, naming the file, and leaves it as it is. The stack is up as it ends, where Docker runs; where
    the package's scripts had restarted Docker, which does not start with such a file, it is up once the file is mended, Docker started and the stack's command given."""
    no_sysbox(stack)
    stack.sh(f"cat >{DAEMON}", input='{"runtimes": ')
    done = stack.install_host()
    assert done.status == 1 and DAEMON in done.said.rpartition("❌")[2], f"INST-39: exit status {done.status}: {done.said[-2500:]}"
    assert stack.sh(f"cat {DAEMON}") == '{"runtimes": ', "INST-39: the file is another"
    if stack.run("systemctl is-active docker").status != 0:
        stack.sh(f"cat >{DAEMON} && systemctl reset-failed docker.service && systemctl start docker.service", input=stack.kept)
        assert stack.stack_up().status == 0
    answering(stack, 60)
    assert stack.until(lambda: set(ids(stack)) == set(stack.services), 60), f"INST-151: there run {sorted(ids(stack))}"
    holds(stack, "a daemon.json that is none")


# --- INST-153: a Sysbox that was begun and not finished ------------------------------------------------------------------------------------------------------------------------------

SYSBOX = f"https://github.com/nestybox/sysbox/releases/download/v{VERSION}/sysbox-ce_{VERSION}.linux_amd64.deb"
STATUS = "dpkg-query -W -f='${db:Status-Status}' sysbox-ce 2>/dev/null; true"
# How the package came to be begun: what root's shell ran, and the states of dpkg's at which it was killed, all of it, with SIGKILL, as a machine that goes down does; none: it ended by itself.
BEGUN = {"unpacked, its scripts never run": ("dpkg --unpack /root/sysbox.deb", ()), "killed while it was being unpacked": ("dpkg --install /root/sysbox.deb", ("half-installed",)),
         "killed while its scripts ran": ("dpkg --install /root/sysbox.deb", ("half-configured", "unpacked")), "killed while it was being removed": ("dpkg --remove sysbox-ce", ("half-configured", "half-installed"))}
# dpkg's own records of the package say how far it came; they are looked at as fast as a shell can, and dpkg is killed, with what it started, in the moment they say one of the states.
KILLED = r"""import os, re, signal, subprocess, sys, time
command, wanted = sys.argv[1], sys.argv[2:]
def state():
    found = ""
    for file in ["/var/lib/dpkg/status", *sorted(os.path.join("/var/lib/dpkg/updates", n) for n in os.listdir("/var/lib/dpkg/updates") if n.isdigit())]:
        try:
            text = open(file, errors="replace").read()
        except OSError:
            continue
        m = re.search(r"^Package: sysbox-ce\nStatus: \S+ \S+ (\S+)", text, re.M)
        found = m[1] if m else found
    return found
work = subprocess.Popen(["bash", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
while work.poll() is None:
    if state() in wanted:
        os.killpg(work.pid, signal.SIGKILL)
        work.wait()
        sys.exit(0)
sys.exit(1)
"""


def begun(host, how: str) -> str:
    """Sysbox's package on that host as `how` says; dpkg's word for it. The services are out of the way for it, as install-host.sh has them (INST-151), and back after it."""
    command, wanted = BEGUN[how]
    host.sh(f"[ -e /root/sysbox.deb ] || {{ curl -fsSL -o /root/sysbox.new {SYSBOX} && echo '{SHA256}  /root/sysbox.new' | sha256sum -c --quiet && mv /root/sysbox.new /root/sysbox.deb; }}")
    host.sh("docker ps --all --quiet | xargs --no-run-if-empty docker rm --force")
    try:
        caught = not wanted and host.sh(command) is not None
        for _ in range(20):
            if caught:
                break
            host.sh("dpkg --install /root/sysbox.deb >/dev/null 2>&1; docker info >/dev/null" if "remove" in command else "dpkg --purge --force-all sysbox-ce >/dev/null 2>&1; true")
            done = host.run(f"python3 -I - {shlex.quote(command)} {' '.join(wanted)}", input=KILLED)
            assert done.status in (0, 1) and not done.said, f"the check itself: {done.said}"
            caught = done.status == 0
        assert caught, f"the check itself: dpkg was never caught as it was {how}"
    finally:
        # Its scripts may have stopped Docker for a moment, and been killed then.
        host.sh("systemctl daemon-reload; systemctl reset-failed docker.service; systemctl start docker.service")
        assert host.stack_up().status == 0
        host.until(lambda: set(host.ids()) == set(host.services), 60)
    state = host.sh(STATUS).strip()
    assert state not in ("installed", "not-installed", "config-files", ""), f"the check itself: {how}: the package is {state!r}"
    return state


@pytest.mark.parametrize("pinned", [True, False], ids=["pinned", "not pinned"])
@pytest.mark.parametrize("how", BEGUN)
def test_INST_153_a_sysbox_that_was_only_begun_is_installed_by_the_next_run(stack, how, pinned):
    """INST-153, INST-151, INST-12: the package manager has Sysbox's package as begun: unpacked only, or killed at some moment of its installation or its removal, so that the package manager itself wants a command of the user's first. install-host.sh, run once, takes it as missing, installs it and ends with
    status 0: dpkg has it as installed and nothing as begun, Docker lists the runtime, and every service answers."""
    no_sysbox(stack)
    state = begun(stack, how)
    done = stack.install_host(*(PINNED if pinned else ()))
    now = stack.sh(STATUS).strip()
    assert done.status == 0 and now == "installed", f"INST-153: {how} ({state}): exit status {done.status}, and the package is {now}:\n{done.said[-3500:]}"
    assert "sysbox-runc" in runtimes(stack).split(), f"INST-153: {how} ({state}): Docker does not list the runtime: {runtimes(stack)}\n{done.said[-2500:]}"
    assert not stack.sh("dpkg --audit"), f"INST-153: the package manager has something as begun still: {stack.sh('dpkg --audit')}"
    answering(stack, 60)
    holds(stack, f"a Sysbox that was {how}")


def test_INST_153_INST_108_beside_another_container_a_sysbox_only_begun_is_left_as_it_is(stack):
    """INST-153, INST-108: the package is unpacked only, and somebody's container runs: Sysbox is left as it is, and said, with status 0; that container runs on."""
    no_sysbox(stack)
    state = begun(stack, "unpacked, its scripts never run")
    cid = stack.docker("run", "--detach", "--name", "somebodys", "--entrypoint", "sleep", "claude-sandbox-runs", "3600").strip()
    done = stack.install_host()
    assert done.status == 0 and "Sysbox is left as it is" in done.said, f"INST-108: exit status {done.status}: {done.said[-2500:]}"
    assert stack.sh(STATUS).strip() == state and cid in stack.docker("ps", "--quiet", "--no-trunc").split(), "INST-108: something was changed"


# --- INST-151, INST-154, INST-150: a run that was cut short --------------------------------------------------------------------------------------------------------------------------------------

def cut_short(host) -> None:
    """install-host.sh killed, with what it started, after it had removed the stack's containers for Sysbox's package and before it had brought them back."""
    no_sysbox(host)
    host.sh(f"cd /; setsid {shlex.quote(host.checkout)}/install-host.sh --user {NAME} {shlex.join(PINNED)} >/root/cut.said 2>&1 </dev/null & echo $! >/root/cut.pid")
    assert host.until(lambda: not host_containers(host), 180, 0.1), f"the check itself: the stack's containers were never removed: {host.sh('cat /root/cut.said')}"
    host.sh("kill -9 -- -$(ps -o pgid= -p $(cat /root/cut.pid) | tr -d ' '); true")
    assert host.run("pgrep -f '[i]nstall-host.sh --user'").status != 0, "the check itself: it runs on"
    assert not host_containers(host), f"the check itself: it had brought them back: {host.sh('cat /root/cut.said')}"
    host.sh("systemctl daemon-reload; systemctl reset-failed docker.service; systemctl start docker.socket docker.service")  # its package's scripts may have stopped Docker for a moment, and been killed then


def host_containers(host) -> list[str]:
    return host.run("docker ps --all --quiet --filter label=com.docker.compose.project=claude-sandbox").said.split()


@pytest.mark.parametrize("who", ["the next run of install-host.sh", "the stack's command"])
def test_INST_151_INST_165_after_a_cut_the_next_run_or_the_stacks_command_brings_the_stack_back(stack, who):
    """INST-151, INST-165, STK-47: install-host.sh was killed after it had removed the stack's containers for Sysbox's package. install-host.sh run again: status 0, Sysbox there, and every container of the stack; or, the package left as it is, the stack's command by itself: every service answers, with what it kept."""
    cut_short(stack)
    done = stack.install_host(*PINNED) if "next" in who else stack.stack_up()
    assert done.status == 0, f"INST-151: exit status {done.status}\n{done.said[-2500:]}"
    answering(stack, 60)
    assert stack.until(lambda: set(ids(stack)) == set(stack.services), 60), f"INST-151: there run {sorted(ids(stack))}"
    holds(stack, "a run that was cut short")
    assert "next" not in who or stack.sh(STATUS).strip() == "installed", "INST-153"


def test_INST_165_INST_18_a_container_that_was_down_is_up_after_the_next_run_and_no_other_is_touched(stack):
    """INST-165, INST-18: with nothing to install and nothing to restart Docker for: one container of the stack is stopped and one is gone: install-host.sh ends with status 0, both run, every other container is the one of before, started when it was, and Docker's process too."""
    stack.docker("stop", "claude-sandbox-poll-1")
    stack.docker("rm", "--force", "claude-sandbox-delegation-1")
    before, docker = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in ids(stack).items()}, docker_pid(stack)
    done = stack.install_host()
    now = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in ids(stack).items()}
    assert done.status == 0 and docker_pid(stack) == docker, f"INST-165: exit status {done.status}\n{done.said[-2500:]}"
    assert set(now) == set(stack.services) and {n: now[n] for n in before} == before, f"INST-18: {sorted(now)}, touched: {[n for n in before if now.get(n) != before[n]]}"
    answering(stack, 60)


def test_INST_146_INST_150_with_a_docker_that_somebody_stopped_it_stops_and_leaves_it_so(stack):
    """INST-146, INST-150: Docker is down because somebody stopped it, the networks of the stack still there: install-host.sh says that Docker does not run and how to start it, ends with status 1 and leaves Docker stopped, with nothing said of the address range, whose routes are the sandbox's own (INST-145). Docker started as it says, every service answers, in the container of before, and install-host.sh goes
    through."""
    before = ids(stack)
    stack.sh("systemctl stop docker.socket docker.service")
    try:
        done = stack.install_host()
        state = stack.sh("systemctl show -p ActiveState --value docker.service").strip()
    finally:
        stack.sh("systemctl start docker")
    assert state == "inactive", f"INST-150: Docker, which somebody stopped, is {state} after install-host.sh, which ended with {done.status}:\n{done.said[-2500:]}"
    assert done.status == 1 and "sudo systemctl start docker" in done.said.rpartition("❌")[2] and "overlaps" not in done.said, f"INST-146: exit status {done.status}: {done.said[-2500:]}"
    back(stack, before, "a Docker that somebody had stopped", removed=False)
    assert (done := stack.install_host()).status == 0 and ids(stack) == before, f"INST-18: {done.said[-1500:]}"


# install-host.sh, killed with all it started in the moment a file has the text it is to write there.
CUT = r"""import os, signal, subprocess, sys
file, wanted, command = sys.argv[1], sys.stdin.read(), sys.argv[2:]
work = subprocess.Popen(command, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
while work.poll() is None:
    try:
        there = open(file).read() == wanted
    except OSError:
        there = False
    if there:
        os.killpg(work.pid, signal.SIGKILL)
        work.wait()
        sys.exit(0)
sys.exit(1)
"""


@pytest.mark.parametrize("what", ["the code", "the unit"])
def test_INST_154_the_broker_runs_with_the_code_and_the_unit_of_this_run(stack, what):
    """INST-154: the broker of an earlier version runs; the install-host.sh that brings this one's is killed once it has written the broker's new code, or its new unit, and before it has restarted the broker: the next run, which finds that file as it would write it, restarts it all the same; a run after that
    does not."""
    broker, pid = "claude-sandbox-broker.service", lambda: stack.sh("systemctl show -p MainPID --value claude-sandbox-broker.service").strip()
    file = {"the code": "/usr/local/lib/claude-sandbox/broker.py", "the unit": f"/etc/systemd/system/{broker}"}[what]
    ours = stack.sh(f"cat {file}")
    before = ours.replace('"""', '"""Of before. ', 1) if what == "the code" else ours.replace("[Service]\n", "[Service]\nEnvironment=OF=before\n", 1)
    assert before != ours
    for _ in range(20):
        stack.sh(f"cat >{file} && systemctl daemon-reload && systemctl restart {broker}", input=before)
        assert "result" in stack.ask("host.info")
        old = pid()
        done = stack.run(f"python3 -I -c {shlex.quote(CUT)} {file} {shlex.quote(stack.checkout)}/install-host.sh --user {NAME}", input=ours)
        assert done.status == 0, f"the check itself: it never wrote {file}: {done.said}"
        if pid() == old:
            break
    assert pid() == old != "0", "the check itself: it was never caught before it restarted the broker"
    done = stack.install_host()
    assert done.status == 0, done.said[-2500:]
    assert "result" in stack.ask("host.info")
    now = pid()
    assert now != old, f"INST-154: the broker that runs was started with {what} of before"
    assert "OF=before" not in stack.sh(f"tr '\\0' '\\n' </proc/{now}/environ"), "INST-154: it runs with the unit of before"
    assert stack.install_host().status == 0 and pid() == now, "INST-18: restarted though nothing changed"


# --- INST-149 with INST-166: Docker itself does not come back --------------------------------------------------------------------------------------------------------------------

def test_INST_149_INST_166_where_docker_does_not_start_again_it_says_so_and_what_to_do(stack):
    """INST-149, INST-166: the build cache is set, and Docker does not start with it: install-host.sh goes on, with status 0, and warns that Docker is down, and that the stack is not up, with its command to be given again. Docker mended and started, every service answers, in the container of before."""
    small_cache(stack)
    before = ids(stack)
    stack.sh(f"mkdir -p $(dirname {DOWN}) && printf '[Service]\\nExecStartPre=/bin/false\\n' >{DOWN} && systemctl daemon-reload")
    done = stack.install_host()
    assert done.status == 0 and keeps(stack) == "40GB", f"INST-39, INST-151: the services alone held the build cache back: {done.said[-2000:]}"
    assert stack.run("systemctl is-active docker").status != 0, "the check itself: Docker started"
    warned = [line for line in done.said.splitlines() if "install-host.sh" in line or "own" in line]
    assert [line for line in warned if "Docker" in line and "down" in line], f"INST-149: {done.said[-2000:]}"
    assert f"sudo {stack_host.STACKS_COMMAND}" in done.said, f"INST-166: it does not say what to do: {done.said[-2000:]}"
    stack.sh(f"rm {DOWN} && systemctl daemon-reload && systemctl reset-failed docker.service && systemctl restart docker.service")
    back(stack, before, "a Docker that did not start", removed=False)


# --- STK-18 ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def warnings(done) -> list:
    return [line for line in done.said.splitlines() if line.startswith("⚠️")]


def test_STK_18_install_host_for_another_user_warns_whose_sandbox_no_longer_works_and_goes_on(stack):
    """STK-18, STK-22, STK-27, INST-165: the stack is NAME's; `install-host.sh --user otto`: a warning that names both, says that the machine's broker and stack are otto's from now on and that NAME's sandbox no longer works; status 0, and they are. Run again for otto: no such warning. Then for NAME: the same warning the other way round, and the services have what they kept."""
    def of_two(done) -> list:
        return [line for line in warnings(done) if NAME in line and OTTO in line]
    try:
        done = stack.install_host(user=OTTO)
        assert done.status == 0, done.said[-2000:]
        [said] = of_two(done) or [None]
        assert said and re.search(rf"\b{OTTO}\b.*from now on.*\b{NAME}\b.*no longer works", said), f"STK-18: {done.said[-2500:]}"
        assert f"{stack.sh(f'id -u {OTTO}').strip()}:" in stack.sh(f"cat {COMPOSE}"), "STK-18: it did not go on"
        assert "result" in stack.ask("host.info", who=OTTO), f"STK-18: the broker is not {OTTO}'s: {stack.ask('host.info', who=OTTO)}"
        assert stack.ask("host.info").get("unreached") is True, f"STK-18, SEC-111: {NAME} is answered by the broker that is {OTTO}'s now"
        assert not of_two(stack.install_host(user=OTTO)), "STK-18: warned though the stack is otto's own"
    finally:
        done = stack.install_host()
    [said] = of_two(done) or [None]
    assert done.status == 0 and said and re.search(rf"\b{NAME}\b.*from now on.*\b{OTTO}\b.*no longer works", said), f"STK-18: {done.said[-2500:]}"
    assert not of_two(stack.install_host()), "STK-18: warned though the stack is NAME's own"
    assert stack.until(lambda: set(ids(stack)) == set(stack.services), 60), f"INST-165: NAME's stack is not up again after their install-host.sh: {sorted(ids(stack))}"
    answering(stack)
    holds(stack, "install-host.sh for another user and back")
