"""Acceptance tests of the networks a run's containers get (REQUIREMENTS.md › Networks: NET-04 for the agent's container and those
beside it, NET-05, NET-07, NET-08), in runs end to end (conftest.py's `cred`) on a real Docker, Engine 28.0 or later: the services and the
runs' processes as ever, `docker` this machine's own but that it builds a small image (acceptance/real_docker.py's) in place of the agent's. In it the "agent"
listens on a port and says who it is.

Pinned here: a plugin asks for its container's way out with `outbound: true` in what it registers (`run.register_container({…,
"outbound": True})`), a field of the registration beside the workload's, and names no network (`networks` there is refused): the service makes it. Without a
broker the networks' addresses are of the range CLAUDE_SANDBOX_NETWORK_RANGE (acceptance's running.py). NET-01, NET-06 and the executors' of NET-04 need the services in containers: tests/real/acceptance/stack/test_stack_runs.py, test_stack_runs_end.py; so does NET-02, but for
what it takes of the range: test_stack_agents.py; and NET-03 of the credential proxy: test_stack_tunnels.py. NET-03 and NET-06 of the web UI's container are here, with a container in its place that has the labels the compose file's template
gives that one, by which the sandbox service is to find it."""
import ipaddress
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest
import yaml

from support.harness import REPO

from acceptance import real_docker
from acceptance.services import STATE, needs_services, until

from acceptance import running
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
OWNER = "claude-sandbox.owner"
WEB = "cs-test-web-"  # what stands in for the web UI's container (WebUi)

BESIDE = '''
import os

def container(run, what, **more):
    return run.register_container({"name": f"claude-sandbox-{what}-{run.env['RUN_ID']}", "image": "claude-sandbox-contract:1", "command": "python3",
                                   "args": ["/peer.py", "serve", what, "8000"], "reaper": True, **more})

def register(api):
    api.on_start(start)

def start(run):
    if os.environ.get("BESIDE"):
        container(run, "demo", outbound=True)
        container(run, "closed")
    if os.environ.get("SERVED"):
        container(run, "page", served=True)
        container(run, "shown", served=True, outbound=True)
'''
# The user's docker, but for the build of the agent's image: real_docker's, whose program listens and says `agent`, with the build's tag and labels;
# and it removes no image: a run tidies away the user's old ones (INST-136), and to this test's HOME every image of a real sandbox on this machine is old.
DOCKER = r'''#!/bin/sh
unset DOCKER_HOST
case "$1 $2" in rmi*|"image rm"*|"image remove"*|"image prune"*) echo "Error response from daemon: conflict: not in a test" >&2; exit 1 ;; esac
[ "$1" = build ] || exec "{docker}" "$@"
cat >/dev/null
shift
for word do
  shift
  case "$word" in
    --label|--tag) flag=$word; set -- "$@" "$word" ;;
    *) case "$last" in --label|--tag) set -- "$@" "$word" ;; esac ;;
  esac
  last=$word
done
printf 'FROM claude-sandbox-contract:1\nENTRYPOINT ["python3", "/peer.py", "serve", "agent", "8000"]\n' | exec "{docker}" build --label "claude-sandbox.test={test}" "$@" -
'''


class Up:
    """A run whose container runs: `.id` its RUN_ID, `.agent`, `.demo`, `.closed` its containers' names, `.proc` its process."""

    def __init__(self, runs, run_id: str, **env):
        self.runs, self.id = runs, run_id
        self.agent, self.demo, self.closed = f"sandbox-{run_id}", f"claude-sandbox-demo-{run_id}", f"claude-sandbox-closed-{run_id}"
        self.page, self.shown = f"claude-sandbox-page-{run_id}", f"claude-sandbox-shown-{run_id}"
        runs.cred.sb.env["RUN_ID"] = run_id
        self.image = None
        self.proc = runs.cred("beside", popen=True, **env)
        runs.up.append(self)  # before it is up: one that does not come up is cleared away too
        up = until(lambda: self.proc.poll() is not None or "ready" in real_docker.docker("logs", self.agent, check=False), 90, 0.3)
        assert up and self.proc.poll() is None, f"the run's container did not come up: {self.said() if self.proc.poll() is not None else 'the run goes on'}"
        self.image = real_docker.container(self.agent)["Image"]

    def said(self) -> str:
        out, err = self.proc.communicate(timeout=60)
        return f"exit {self.proc.returncode}\n{out}\n{err}"

    def containers(self) -> list[str]:
        return [n for n in (self.agent, self.demo, self.closed) if real_docker.container(n)]

    def stop(self) -> None:
        if self.proc.poll() is None:
            os.kill(self.proc.pid, signal.SIGTERM)
        assert until(lambda: self.proc.poll() is not None, 40), "the run's process does not end"


class Runs:
    def __init__(self, cred):
        self.cred, self.held, self.up, self.ids = cred, real_docker.Range(), [], []
        cred.plugin("beside", BESIDE)
        docker = cred.sb.bin / "docker"
        docker.write_text(DOCKER.replace("{docker}", shutil.which("docker", path=os.environ["PATH"])).replace("{test}", str(cred.sb.tmp)))
        docker.chmod(0o755)
        cred.sb.env.pop("DOCKER_HOST", None)
        cred.sb.env[running.RANGE] = self.held.cidr
        cred.sb.env["CLAUDE_SANDBOX_BROKER"] = ""
        real_docker.image()

    def start(self, run_id=None, **env) -> Up:
        """A run brought up, with its two containers beside it."""
        self.ids.append(run_id or os.urandom(3).hex())
        return Up(self, self.ids[-1], **{"BESIDE": "1", **env})

    def networks(self) -> list[dict]:
        """What Docker has of networks in the test's range."""
        found = []
        for name in real_docker.networks():
            try:
                n = real_docker.network(name)
            except AssertionError:
                continue  # another test's, removed meanwhile
            if any(ipaddress.ip_network(c["Subnet"]).overlaps(self.held.network) for c in n["IPAM"]["Config"] or [] if ":" not in c["Subnet"]):
                found.append(n)
        return found

    def close(self):
        """Nothing of the test's is left in Docker, however it ended: first what would make more of it is gone, the runs' processes and
        the sandbox service, then the containers, those on a network of the test's range among them, and the networks."""
        try:
            for run in self.up:
                if run.proc.poll() is None:
                    os.killpg(run.proc.pid, signal.SIGKILL)
                    run.proc.wait(10)
            if self.cred.service is not None and self.cred.service.sandbox is not None:
                self.cred.service.sandbox.stop()
        finally:
            images = {run.image for run in self.up if run.image}
            names = {f"sandbox-{run_id}" for run_id in self.ids}
            names |= {f"claude-sandbox-{w}-{run_id}" for w in ("demo", "closed", "page", "shown") for run_id in self.ids}
            names |= {c["Name"] for n in self.networks() for c in n["Containers"].values() if not c["Name"].startswith(WEB)}
            # Those that have ended are on no network any more: a run's executor, which the service was stopped before it removed.
            listed = real_docker.docker("ps", "--all", "--filter", "label=claude-sandbox.run", "--format", '{{.Names}} {{.Label "claude-sandbox.run"}}', check=False)
            names |= {name for name, run in map(str.split, listed.splitlines()) if run.partition("-")[0] in self.ids}
            for name in names:
                if name.startswith("sandbox-") and (found := real_docker.container(name)):
                    images.add(found["Image"])
                real_docker.docker("rm", "--force", "--volumes", name, check=False)
            for n in self.networks():
                for c in n["Containers"].values():  # a web UI's of a test beside this one, which this one's service took for its own too
                    real_docker.docker("network", "disconnect", "--force", n["Name"], c["Name"], check=False)
                real_docker.docker("network", "rm", n["Name"], check=False)
            # What the runs built, the one that got no container too: by the label that DOCKER gives them, as the tag may be a project's of the user's.
            built = f"label=claude-sandbox.test={self.cred.sb.tmp}"
            images |= set(real_docker.docker("images", "--quiet", "--no-trunc", "--filter", built, check=False).split())
            for image in images:
                real_docker.docker("rmi", image, check=False)
            left = [n["Name"] for n in self.networks()]
            self.held.release()
        assert not left, f"the test's networks are left in Docker: {left}"


@pytest.fixture
def runs(cred):
    real_docker.needed()
    needs_services(cred.copy.root)
    made = Runs(cred)
    yield made
    made.close()


def connects(name: str, host: str, port: int = 8000) -> str | None:
    """What the container is told by whoever it connects to; None where it cannot connect."""
    said = real_docker.docker("exec", name, "python3", "/peer.py", "connect", host, str(port)).strip()
    assert said.startswith(("reached", "failed")), said
    return said.removeprefix("reached").strip() if said.startswith("reached") else None


def of(name: str) -> dict:
    """{network's Docker name: the container's address on it}, none of Docker's `none`."""
    return {n: a for n, a in real_docker.networks_of(name).items() if n != "none"}


# --- NET-04, NET-05 ---------------------------------------------------------------------------------------------------

def test_NET_04_the_agent_and_a_container_that_asks_have_an_outbound_network_each_and_one_that_does_not_none(runs):
    """NET-04: the agent's container and the one whose registration asks for it reach out over an outbound network of
    their own, which no other container is on, the user's by its owner's label; the one that does not ask has no way
    out; none is on Docker's shared bridge."""
    run = runs.start()
    assert sorted(run.containers()) == sorted([run.agent, run.demo, run.closed])
    with real_docker.Outside() as here:
        for name in (run.agent, run.demo):
            assert any(connects(name, a, here.port) == "outside" for a in here.addresses), f"NET-04: {name} has no way out"
        assert not any(connects(run.closed, a, here.port) for a in here.addresses), "NET-04: a container that asked for no way out has one"
    nets = {name: of(name) for name in run.containers()}
    assert "bridge" not in {n for found in nets.values() for n in found}, f"NET-05: on Docker's shared bridge: {nets}"
    for name in (run.agent, run.demo):
        [out] = [n for n in map(real_docker.network, nets[name]) if not n["Internal"]] or [None]
        assert out, f"NET-04: {name} is on no outbound network: {nets}"
        assert out["Labels"].get(OWNER) == str(os.getuid()), out["Labels"]
        assert {c["Name"] for c in out["Containers"].values()} == {name}, f"NET-04: {name}'s outbound network is others' too: {out['Containers']}"
    assert not [n for n in map(real_docker.network, nets[run.closed]) if not n["Internal"]]


def test_NET_05_no_container_of_one_run_connects_to_one_of_another_run(runs):
    """NET-05 (PoC: lab/026): two runs of the user's at once: from the agent's container and the one beside it, no
    container of the other run is reached at any address it has, nor by its name, either way; this machine's own
    processes reach each (they are outbound networks), so each does listen."""
    one, two = runs.start(), runs.start()
    for mine, theirs in ((one, two), (two, one)):
        for to in (theirs.agent, theirs.demo):
            addresses = of(to).values()
            # The agent's container is up; one beside it, started before, may be about to listen still.
            assert addresses and until(lambda: any(real_docker.reach(a, 8000) for a in addresses), 20), f"the check itself: {to} does not listen at {addresses}"
            for name in (mine.agent, mine.demo):
                for host in (*addresses, to):
                    assert connects(name, host) is None, f"NET-05: {name} reached {to} at {host}"


class WebUi:
    """What stands in for the web UI's container: this file's image, under a name of the test's own, with the labels that the compose file gives the container that is put on the runs' networks, for this user."""

    def __init__(self):
        # The template as install-host.sh has root's program render it, the containers of the drivers' manifests in it (CMP-14).
        done = subprocess.run([sys.executable, "-I", "-B", str(REPO / "src/broker/stack.py"), "render", str(REPO / "src/broker/compose.yml"), str(os.getuid()), str(os.getgid()), "198.18.0.0/16", ""],  # of no release, as in a clone
                              capture_output=True, text=True, check=True).stdout
        relays = [its["labels"] for its in yaml.safe_load(done)["services"].values() if (its.get("labels") or {}).get("claude-sandbox.kind") == "relay"]
        assert len(relays) == 1, f"NET-03, STK-30: of the stack's containers {len(relays)} are to be put on the networks of what a run serves"
        self.labels = {k: str(v) for k, v in relays[0].items() if "@" not in str(v)}  # but what root's program puts in by the options
        self.name = f"{WEB}{os.urandom(4).hex()}"
        self.start()

    def start(self) -> None:
        """A container of its own, on no network of a run's."""
        self.close()
        real_docker.docker("run", "--detach", "--init", "--name", self.name, "--network", "bridge", *[x for k, v in self.labels.items() for x in ("--label", f"{k}={v}")], real_docker.image(), "python3", "/peer.py", "serve", "it", "8000")

    def close(self) -> None:
        real_docker.docker("rm", "--force", "--volumes", self.name, check=False)

    def on(self, run) -> set[str]:
        """The run's networks it is on: a sandbox service that another has, a test beside this one, takes it for its own web UI's too."""
        return {n for n in of(self.name) if n != "bridge" and (real_docker.network(n)["Labels"] or {}).get("claude-sandbox.run", "").startswith(run.id)}


@pytest.fixture
def web():
    made = []

    def start() -> WebUi:
        real_docker.needed()
        made.append(WebUi())
        return made[-1]
    yield start
    for one in made:
        one.close()


def members(net: str, ui: WebUi) -> set[str]:
    """Of the network, but the web UI's of a test beside this one."""
    return {name for c in real_docker.network(net)["Containers"].values() if (name := c["Name"]) == ui.name or not name.startswith(WEB)}


def kinds(name: str) -> tuple[list[str], list[str]]:
    """The container's networks that lead nowhere, and those that lead out."""
    on = {n: real_docker.network(n)["Internal"] for n in of(name)}
    return [n for n, internal in on.items() if internal], [n for n, internal in on.items() if not internal]


def test_NET_03_SBX_13_a_served_container_is_reached_by_the_web_ui_alone_and_by_no_process_of_the_host(runs, web):
    """NET-03, SBX-13, RTM-08, NET-05: a plugin registers two containers with `served`, one of them with a way out besides. Each is on a network of its own that leads nowhere, whose only other member is the web UI's container, which reaches it there by its name. No process of this machine reaches the first at any address, nor does the
    run's agent's container, one beside it, or one of another run; and the first reaches neither them, nor the other served one, nor this machine at any address. Its network goes with the run, the web UI's container still on it."""
    ui = web()
    run, other = runs.start(SERVED="1"), runs.start()
    of_page, out = kinds(run.page)
    assert len(of_page) == 1 and not out, f"NET-03: on {of_page} and {out}"
    of_shown, out = kinds(run.shown)
    assert len(of_shown) == 1 and len(out) == 1 and of_shown != of_page, f"NET-03, NET-04: on {of_shown} and {out}"
    for name, net in ((run.page, of_page[0]), (run.shown, of_shown[0])):
        assert until(lambda: members(net, ui) == {name, ui.name}, 60), f"NET-03: on the network of {name}: {members(net, ui)}"  # noqa: B023
        assert until(lambda: connects(ui.name, name), 60), f"NET-03: the web UI's container does not reach {name} by its name"  # noqa: B023
        assert not real_docker.reach(of(name)[net], 8000), f"RTM-08: a process of this machine reaches {name} on the network it shares with the web UI's container"
    address = of(run.page)[of_page[0]]
    for name in (run.agent, run.demo, run.closed, run.shown, other.agent, other.demo):
        for host in (address, run.page):
            assert connects(name, host) is None, f"NET-05: {name} reached it at {host}"
    with real_docker.Outside() as here:
        beside = [a for name in (run.agent, run.demo, run.shown, other.agent) for a in of(name).values()]
        assert any(real_docker.reach(a, 8000) for a in beside), "the check itself: the others do not listen"
        assert not [a for a in beside if connects(run.page, a)], "NET-05: it reaches another container"
        gateways = {c["Gateway"] for n in of(run.agent) for c in real_docker.network(n)["IPAM"]["Config"] if c.get("Gateway")}
        first = [str(next(ipaddress.ip_network(c["Subnet"]).hosts())) for c in real_docker.network(of_page[0])["IPAM"]["Config"]]
        assert gateways and all(connects(run.agent, a, here.port) == "outside" for a in gateways), f"the check itself: who has a way out does not reach this machine at {gateways}"
        assert not [a for a in (*gateways, *here.addresses, *first) if connects(run.page, a, here.port)], "it reaches this machine"
    run.stop()
    gone = {*of_page, *of_shown, *out}
    assert until(lambda: not gone & set(real_docker.networks()), 30), f"NET-07: left: {gone & set(real_docker.networks())}"
    assert real_docker.container(ui.name)["State"]["Running"], "NET-07: the web UI's container went with it"


def test_NET_06_the_web_uis_container_made_anew_is_on_the_networks_of_what_it_serves_again(runs, web):
    """NET-06, NET-03: a run has two containers that are served and two that are not; the web UI's container is made anew: it is on the networks of the two again, and on no other of the run's, and reaches each; and so where the sandbox service was gone as it started. (How soon, with many: tests/acceptance/, on the services' stack.)"""
    ui = web()
    run = runs.start(SERVED="1")
    wanted = {kinds(name)[0][0] for name in (run.page, run.shown) if kinds(name)[0]}
    assert len(wanted) == 2, f"NET-03: the two are on {wanted}"
    service = runs.cred.service.sandbox
    for how in ("as it starts", "made anew", "made anew while the sandbox service is gone"):
        if how != "as it starts":
            if "gone" in how:
                service.kill()
            ui.start()
            if "gone" in how:
                service.start()
        assert until(lambda: ui.on(run) >= wanted, 60), f"NET-06: {how}: the web UI's container is on {ui.on(run)}, not on {wanted}"
        assert ui.on(run) == wanted, f"{how}: it is on another network of the run too: {ui.on(run) - wanted}"
        for name in (run.page, run.shown):
            assert until(lambda: connects(ui.name, name), 60), f"NET-06: {how}: it does not reach {name}"  # noqa: B023


# --- NET-07 --------------------------------------------------------------------------------------------------------------

def test_NET_07_a_runs_networks_go_once_it_is_over_and_another_runs_stay(runs):
    """NET-07: one of two runs ended: its networks are gone, the other's are there and its containers on them."""
    one, two = runs.start(), runs.start()
    before = {n: set(of(n)) for n in two.containers()}
    gone = {n for name in one.containers() for n in of(name)}
    assert gone, "NET-04: the run's containers are on no network"
    one.stop()
    assert until(lambda: not gone & set(real_docker.networks()), 30), f"NET-07: left: {gone & set(real_docker.networks())}"
    assert {n: set(of(n)) for n in two.containers()} == before, "NET-07: another run's network went too"
    two.stop()
    assert until(lambda: not runs.networks(), 30), f"NET-07: left: {[n['Name'] for n in runs.networks()]}"


def test_NET_07_a_service_that_starts_removes_the_networks_of_a_run_that_is_not_open_and_leaves_an_open_ones(runs):
    """NET-07: the sandbox service, the process and the containers of one run killed, and what the service kept of it
    as an open run gone: as the service starts, that run's networks are removed; those of a run that goes on stay."""
    lost, on = runs.start(), runs.start()
    left, kept = ({n for name in run.containers() for n in of(name)} for run in (lost, on))
    service = runs.cred.service.sandbox
    service.kill()
    os.killpg(lost.proc.pid, signal.SIGKILL)
    for name in lost.containers():
        real_docker.docker("rm", "--force", name)
    [record] = (runs.cred.sb.home / STATE / "sessions/runs").glob(f"{lost.id}-*/run.json")
    record.unlink()
    assert left <= set(real_docker.networks()), "the check itself: the networks went with the containers"
    service.start()
    assert until(lambda: not left & set(real_docker.networks()), 20), f"NET-07: left after the service's start: {left}"
    assert kept <= set(real_docker.networks()), "NET-07: an open run's network was removed"
    assert of(on.agent), "NET-07: an open run's agent was taken off its network"


def test_NET_07_a_service_of_another_home_leaves_this_ones_networks(runs, tmp_path):
    """NET-07, INST-141: a sandbox service of the same user in another HOME (a second installation, a test) starts
    while a run of this one is open: the run is none of its, and none of the run's networks is removed."""
    from acceptance.services import SANDBOX, Daemon, drop_block, new_block, prepare
    run = runs.start()
    before = {n: set(of(n)) for n in run.containers()}
    block = new_block()
    env = {**runs.cred.sb._env({}), "HOME": str(tmp_path / "other"), "CLAUDE_SANDBOX_SERVICES": block.value}
    (tmp_path / "other").mkdir()
    prepare(tmp_path / "other", env)
    other = Daemon(tmp_path / "other", env, name=SANDBOX[1], folder=SANDBOX[0], root=runs.cred.copy.root)
    try:
        other.start()
        time.sleep(3)  # what it removes as it starts it has removed by then
        assert {n: set(of(n)) for n in run.containers()} == before, "NET-07: another HOME's service removed this one's networks"
    finally:
        other.stop()
        drop_block(block)


# --- NET-08 ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("free", [0, 1, 3, 4])
def test_NET_08_a_run_whose_network_cannot_be_made_stops_with_the_ports_message_and_leaves_none(runs, free):
    """NET-08, RTM-09: the address range has no block left, or fewer than the run needs, whose own network, its executor's way out, the way out of the container beside it, and its agent's own network and way out want one each (NET-01, NET-02, NET-04):
    the run stops with an error message, the runtime port's (which names the range), before its agent's container
    starts; what it made is removed."""
    prefix = next(p for p in range(28, 24, -1) if 1 << (28 - p) > free)  # the smallest range of blocks of 16 addresses that holds more than are to be free
    runs.cred.sb.env[running.RANGE] = runs.held.first(prefix)
    service = runs.cred.service.sandbox
    service.env[running.RANGE] = runs.held.first(prefix)  # the range is the service's to know, whatever the run's environment says (RTM-02)
    service.start()
    blocks = list(ipaddress.ip_network(runs.held.first(prefix)).subnets(new_prefix=28))
    taken = [f"nt-taken-{os.urandom(3).hex()}" for _ in blocks[free:]]
    for name, block in zip(taken, blocks, strict=False):
        real_docker.docker("network", "create", "--subnet", str(block), name)
    try:
        runs.ids.append(run_id := os.urandom(3).hex())
        runs.cred.sb.env["RUN_ID"] = run_id
        proc = runs.cred("beside", popen=True, BESIDE="1")
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            raise AssertionError("NET-08: the run goes on") from None
        assert proc.returncode != 0, f"NET-08: exit 0\n{out}\n{err}"
        assert "range" in err and "❌" in err, f"NET-08: no error message giving the port's: {err[-1500:]}"
        assert real_docker.container(f"sandbox-{run_id}") is None, "NET-08: the agent's container was started"
        until(lambda: {n["Name"] for n in runs.networks()} == set(taken), 20)
        assert {n["Name"] for n in runs.networks()} == set(taken), f"NET-08: left: {[n['Name'] for n in runs.networks()]}"
    finally:
        real_docker.docker("network", "rm", *taken, check=False)
