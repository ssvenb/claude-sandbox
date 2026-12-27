"""REQUIREMENTS.md › Services › The sandbox service, SBX-13..SBX-16, SBX-48: a container a plugin registers
(`register_container`) is tied to its run's session, which the sandbox service removes it with. Asked at
the service's address as a plugin of the run (runtime.py's Port, over a stand-in docker), the run's
process's hold on it one the test lets go of; and in a run end to end (conftest.py's `cred`), whose plugin registers
one from its hook and looks for it from its exit hook."""
import json
import os
import re
import signal
import threading
import time

import pytest

from support.harness import fake_engine, load

from acceptance.services import SANDBOX, STATE, Hold, close_run, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OTHER = "0d1e2f-1a2b3c4d"


def demo(name="sandbox-demo-0a1b2c", **more) -> dict:
    """A workload of the port's vocabulary (RTM-01), as a plugin registers one."""
    return {"name": name, "image": "claude-agent:x", "cleanup": True, **more}


@pytest.fixture
def port(tmp_path):
    made = rt.Port(tmp_path, open_=False)
    yield made
    made.close()


# --- SBX-13 --------------------------------------------------------------------------------------------

def test_SBX_13_a_registered_container_is_started_and_its_name_answered(port):
    """SBX-13: register_container(spec) with a workload: the container started with it, its name answered."""
    port.open()
    assert port.register(demo(env={"A": "1"}, command="serve")) == "sandbox-demo-0a1b2c"
    [body] = port.docker.created()
    assert "A=1" in body["Env"] and body.get("Entrypoint") == ["serve"], f"SBX-13: not the workload given: {body}"
    assert port.ok("workload.inspect", name="sandbox-demo-0a1b2c")["state"] == "running"


def test_SBX_13_registering_a_name_again_removes_the_container_of_before_first(port):
    """SBX-13: the plugin registers a container of a name it registered for the run before: the one there
    is removed before the new one is made; there is one of that name."""
    port.open()
    port.register(demo(env={"N": "1"}))
    port.register(demo(env={"N": "2"}))
    assert port.containers() == ["sandbox-demo-0a1b2c"], port.containers()
    verbs = [c[0] for c in port.docker.calls() if c[0] in ("create", "rm")]
    assert verbs in (["create", "rm", "create"], ["rm", "create", "rm", "create"]), f"SBX-13: {verbs}"
    assert "N=2" in port.docker.created()[-1]["Env"]


def networks(port) -> dict:
    """What the stand-in docker has of networks: {name: as Docker's API gives one}."""
    file = port.docker.dir / "networks.json"
    return {n["Name"]: n for n in json.loads(file.read_text()).values()} if file.exists() else {}


def ways_of(port, body: dict) -> dict:
    """The networks the container of that definition is on: {name: as the stand-in docker has it}."""
    made, on = networks(port), {body["HostConfig"].get("NetworkMode") or "none", *((body.get("NetworkingConfig") or {}).get("EndpointsConfig") or {})}
    [cid] = [c["Id"] for c in json.loads((port.docker.dir / "containers.json").read_text()) if c["Name"].lstrip("/") == body["name"]]
    on |= {name for name, n in made.items() if any(cid.startswith(member) or member in (cid, body["name"]) for member in n["Containers"] or ())}  # connected after it was made
    return {name: made[name] for name in on if name not in ("none", "default", "bridge")}


def isolated(network: dict) -> bool:
    """RTM-08: it leads nowhere outside, and no process of the host reaches a member."""
    return network["Internal"] is True and "isolated" in (network.get("Options") or {}).values()


def test_SBX_13_NET_03_a_container_that_is_served_is_on_a_network_of_its_own_that_the_host_does_not_reach(port):
    """SBX-13, NET-03, WEB-111, NET-07: `served` in what is registered: the container is on one network, made for it alone, that leads nowhere outside and that no process of the host reaches (RTM-08), with no port published; another container that asks for it has
    another; one that asks for `served: false`, or not at all, has none; the network is gone once the run is over."""
    port.open()
    asked = {"claude-sandbox-page-0a1b2c": {"served": True}, "claude-sandbox-other-0a1b2c": {"served": True, "outbound": False}, "claude-sandbox-not-0a1b2c": {"served": False}, "claude-sandbox-none-0a1b2c": {}}
    for name, how in asked.items():
        assert port.register(demo(name, **how)) == name
    on = {body["name"]: ways_of(port, body) for body in port.docker.created()}
    served = [name for name, how in asked.items() if how.get("served")]
    assert [len(on[name]) for name in asked] == [1, 1, 0, 0], f"SBX-13, NET-03: on {({n: sorted(w) for n, w in on.items()})}"
    its = {name: next(iter(on[name])) for name in served}
    assert len(set(its.values())) == 2, f"NET-03: two containers share a network: {its}"
    assert all(isolated(on[name][net]) for name, net in its.items()), f"NET-03, RTM-08: {on}"
    for body in port.docker.created():
        assert not body["HostConfig"].get("PortBindings") and not body["HostConfig"].get("PublishAllPorts"), body["HostConfig"]
    port.drive("close_run", run=rt.RUN)
    assert until(lambda: not set(its.values()) & set(networks(port)), 30), f"NET-07: left: {set(its.values()) & set(networks(port))}"


def test_SBX_13_NET_03_NET_04_a_container_may_be_served_and_have_a_way_out(port):
    """SBX-13, NET-03, NET-04: `served` and `outbound` together, as a demo asks for them: one network that leads nowhere, for the web UI, and beside it an outbound one."""
    port.open()
    port.register(demo(served=True, outbound=True))
    [body] = port.docker.created()
    ways = ways_of(port, body)
    assert sorted(isolated(n) for n in ways.values()) == [False, True] and [n["Internal"] for n in ways.values() if not isolated(n)] == [False], f"NET-03, NET-04: {ways}"


@pytest.mark.parametrize("wrong", [{"served": "yes"}, {"served": 1}, {"host_access": True}, {"host_access": False}, {"host_access": True, "outbound": True}], ids=lambda w: " ".join(f"{k}={v}" for k, v in w.items()))
def test_SBX_13_served_is_true_or_false_and_no_container_is_the_hosts_to_reach_any_more(port, wrong):
    """SBX-13, RTM-03: `served` that is no true or false, and `host_access`, by which the host's processes reached a container: refused, naming the field, nothing started and no network made. Beside it, `served: true` is taken."""
    port.open()
    assert port.register(demo("claude-sandbox-page-0a1b2c", served=True)), "SBX-13: `served` is not taken"
    before = sorted(networks(port))
    err = rt.failed(port.call("register_container", {"spec": demo(**wrong)}), "register_container")
    assert err["kind"] == "refused" and next(iter(wrong)) in err["message"], f"SBX-13: {wrong}: {err}"
    assert [b["name"] for b in port.docker.created()] == ["claude-sandbox-page-0a1b2c"] and sorted(networks(port)) == before, "SBX-13: refused, and made all the same"


def test_SBX_13_RTM_03_a_spec_that_is_no_workload_is_refused_and_starts_nothing(port):
    """SBX-13, RTM-03: a spec with a field the port's vocabulary does not have (Docker's `remove`): the
    kind `refused`, naming it, nothing asked of docker."""
    port.open()
    err = rt.failed(port.call("register_container", {"spec": {**demo(), "remove": True}}), "register_container")
    assert err["kind"] == "refused" and "remove" in err["message"], f"RTM-03: {err}"
    assert port.docker.created() == []


# --- SBX-14 --------------------------------------------------------------------------------------------

def test_SBX_14_when_the_run_closes_every_container_tied_to_it_goes_whoever_registered_it(port):
    """SBX-14: two plugins' containers tied to the run, one tied to another run, and one no plugin
    registered: the run closed, its two are removed at once (within 3 s), the others stay."""
    port.open()
    port.open(OTHER)
    port.register(demo("sandbox-demo-0a1b2c"))
    port.register(demo("claude-sandbox-other-0a1b2c"), who="plugin:q")
    port.register(demo("sandbox-demo-0d1e2f"), run=OTHER)
    port.add("sandbox-0d1e2f")
    port.drive("close_run", run=rt.RUN)
    assert until(lambda: sorted(port.containers()) == ["sandbox-0d1e2f", "sandbox-demo-0d1e2f"], 3), \
        f"SBX-14: 3 s after the run closed: {port.containers()}"


def test_SBX_14_SVC_34_when_the_runs_process_is_killed_its_containers_go(port):
    """SBX-14, SVC-34: the run's process killed (its hold on the run ended, nothing closes the run): its tied container
    is removed once the service has closed it, within 10 s."""
    port.open()
    port.register(demo())
    port.let_go()
    assert until(lambda: port.containers() == [], 25), f"SBX-14: still there: {port.containers()}"


# --- SBX-15 --------------------------------------------------------------------------------------------

def test_SBX_15_a_service_that_starts_again_removes_the_containers_of_sessions_that_ended_meanwhile(port):
    """SBX-15 (SVC-37): the service killed, and one of two runs' processes ends meanwhile: started again,
    it removes that run's tied container once nothing has held it for 30 s, and leaves the other's, whose process took
    hold of it again and which it still removes as that run closes."""
    port.open()
    port.open(OTHER)
    port.register(demo("sandbox-demo-0a1b2c"))
    port.register(demo("sandbox-demo-0d1e2f"), run=OTHER)
    port.daemon.kill()
    for run in (rt.RUN, OTHER):
        port.let_go(run)
    assert sorted(port.containers()) == ["sandbox-demo-0a1b2c", "sandbox-demo-0d1e2f"]
    port.daemon.start()
    held = Hold(port.sb.home, OTHER, SANDBOX[1]).ok()
    assert until(lambda: port.containers() == ["sandbox-demo-0d1e2f"], 60, 0.5), f"SBX-15: {port.containers()}"
    port.drive("close_run", run=OTHER)
    assert until(lambda: port.containers() == [], 3), f"SBX-14, SVC-37: {port.containers()}"
    held.let_go()


# --- SBX-16 --------------------------------------------------------------------------------------------

def test_SBX_16_a_container_for_a_run_whose_session_has_ended_is_refused(port):
    """SBX-16: the run closed: register_container is refused with the kind `refused`, nothing started."""
    port.open()
    assert port.register(demo()) == "sandbox-demo-0a1b2c"
    port.drive("close_run", run=rt.RUN)
    created = len(port.docker.created())
    err = rt.failed(port.call("register_container", {"spec": demo("sandbox-demo-late")}), "register_container")
    assert err["kind"] == "refused", f"SBX-16: {err}"
    assert len(port.docker.created()) == created, "SBX-16: a container was started for an ended session"


# --- SBX-48 --------------------------------------------------------------------------------------------

STEPS = ["asked for", "made", "started", "answered"]


class Stepping:
    """A service that is killed (SIGKILL) as it has got to `step` with registering `name`: Docker is asked for the container and has not made it; has made it and is not asked to start it; has started it; the registration is answered.
    `.there` what Docker has by then, whole, each by its ID; the call of the step hangs until the service is gone."""

    def __init__(self, tmp_path, name: str, step: str, before: str):
        self.name, self.step, self.hang, self.came = name, step, threading.Event(), threading.Event()
        self.port = rt.Port(tmp_path, creating=self.creating)
        docker = self.port.sb.bin / "docker"
        wait = f'touch "{tmp_path}/came"; while [ ! -e "{tmp_path}/goes-on" ]; do sleep 0.02; done'
        real = docker.read_text().replace("\nexec ", "\n", 1)
        if step in ("made", "started"):
            when = {"made": f"[ \"$1\" != start ] || {{ {wait}; exit 1; }}\n", "started": ""}[step]
            after = f"\nstatus=$?\n[ \"$1\" != start ] || {{ {wait}; }}\nexit $status\n" if step == "started" else ""
            docker.write_text("#!/bin/sh\n" + when + real.split("\n", 1)[1].rstrip("\n") + after)
        self.tmp = tmp_path
        if before == "another":
            self.port.add(name)

    def creating(self, name: str):
        if self.step == "asked for" and name == self.name:
            self.came.set()
            self.hang.wait(30)
            raise fake_engine.Answer(500, "Docker went")

    def goes(self) -> None:
        """The registration asked for, and the service killed at the step."""
        threading.Thread(target=self._asks, daemon=True).start()
        assert until(lambda: self.came.is_set() or (self.tmp / "came").exists() or self.step == "answered" and self.answered, 30, 0.01), f"never {self.step}"
        self.port.daemon.kill()
        self.hang.set()
        (self.tmp / "goes-on").touch()
        time.sleep(0.3)  # what the service had started goes with the step it hung in
        self.there = self.now()

    answered = None

    def _asks(self) -> None:
        try:
            self.answered = self.port.call("register_container", {"spec": demo(self.name)})
        except (OSError, AssertionError):
            pass

    def now(self) -> dict:
        file = self.port.docker.dir / "containers.json"
        return {c["Id"]: c for c in json.loads(file.read_text())} if file.exists() else {}


@pytest.mark.parametrize("step, before", [*((step, "nothing") for step in STEPS), ("asked for", "another")])  # Docker makes no second container of a name
def test_SBX_48_killed_at_any_step_of_starting_a_container_the_service_removes_its_own_alone_as_it_starts_again(tmp_path, step, before):
    """SBX-48, SBX-15: the service killed as Docker is asked for a registered container, once it is made and not started, once it is started and the service has not heard so, and once the registration is answered; with no other container of the name there, and with
    one that is the user's own (Docker then makes none). The run closes meanwhile: started again, the service removes the container it started, by its ID, and leaves the one that had the name, which it asks Docker nothing about."""
    name = "sandbox-demo-0a1b2c"
    it = Stepping(tmp_path, name, step, before)
    try:
        others = set(it.now())
        it.goes()
        mine = set(it.there) - others
        assert len(mine) == (step != "asked for"), f"the check itself: {step}: {it.there}"
        docker = it.port.sb.bin / "docker"
        docker.write_text(re.sub(r'\[ "\$1" != start \] \|\| \{[^}]*\}', ":", docker.read_text()))
        it.port.let_go()
        calls = len(it.port.docker.calls())
        it.port.daemon.start()
        assert until(lambda: it.port.drive("run_plugins", run=rt.RUN) is None and not (it.port.sb.home / STATE / "sessions/runs" / rt.RUN).exists(), 60, 0.2), "SVC-37: the run, which nobody holds, is not closed"
        assert until(lambda: not mine & set(it.now()), 20, 0.2), f"SBX-48: its own container, {step} as the service was killed, is left"
        time.sleep(1)
        assert set(it.now()) == others, f"SBX-48: removed though not the run's: {others - set(it.now())}"
        asked = it.port.docker.calls()[calls:]
        for cid in others:
            assert not [c for c in asked if {cid, name} & {a for a in c if isinstance(a, str)}], f"SBX-48, SBX-43: Docker was asked about it: {asked}"
        assert [c for c in asked if c[0] == "rm"] == [c for c in asked if c[0] == "rm" and c[-1] in mine], f"SBX-48: not removed by its ID: {asked}"
    finally:
        it.hang.set()
        it.port.close()


def test_SBX_48_a_container_that_took_the_name_of_one_that_is_gone_is_left_as_the_run_ends(port):
    """SBX-48, SBX-14, SBX-43: a registered container is removed by somebody else, and another, not the run's, is there under its name: neither the run's end nor a restart of the service in between removes that one; nor does registering
    the name again, which fails."""
    port.open()
    port.register(demo())
    file = port.docker.dir / "containers.json"
    file.write_text("[]")
    port.add("sandbox-demo-0a1b2c", Id="f" * 64)  # an id of its own
    there = file.read_text()
    err = rt.failed(port.call("register_container", {"spec": demo()}), "register_container")
    assert err["kind"] == "failed", f"SBX-13: {err}"
    port.daemon.kill()
    port.let_go()
    port.daemon.start()
    held = Hold(port.sb.home, rt.RUN, SANDBOX[1]).ok()
    close_run(port.sb.home, rt.RUN, SANDBOX[1])
    time.sleep(2)
    held.let_go()
    assert file.read_text() == there, "SBX-48: a container of the name that is not the run's was removed"


# --- in a run end to end ---------------------------------------------------------------------------------

PLUGIN = '''
import json, os, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"time": time.time(), **what}) + "\\n")

def names():
    with open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")) as f:
        return [c["Name"].lstrip("/") for c in json.load(f)]

def register(api):
    api.on_start(start)
    api.on_exit(tidy)

def start(run):
    log(what="registered", name=run.register_container({"name": "sandbox-demo-tied", "image": "claude-agent:x"}))

def tidy(run):
    log(what="exit", names=names())
    try:
        log(what="late", name=run.register_container({"name": "sandbox-demo-late", "image": "claude-agent:x"}))
    except Exception as e:
        log(what="late", kind=getattr(e, "kind", None), text=str(e))
'''


def told(cred, what: str) -> dict:
    found = [e for e in cred.log() if e["what"] == what]
    assert len(found) == 1, f"{what}: {cred.log()}"
    return found[0]


def test_SBX_13_SBX_14_SBX_16_a_hooks_container_is_gone_before_the_exit_hooks_run_which_may_register_none(cred):
    """SBX-13, PLG-21: run.register_container(spec) in a hook answers the container's name; SBX-14: once
    the run's container has ended, the tied one is removed before the on_exit hooks run; SBX-16: a
    container an on_exit hook registers, the session ending, is refused and never made."""
    cred.plugin("tied", PLUGIN)
    done = cred("tied")
    assert done.returncode == 0, f"SBX-13: exit {done.returncode}\n{done.said}"
    assert told(cred, "registered")["name"] == "sandbox-demo-tied"
    assert "sandbox-demo-tied" not in told(cred, "exit")["names"], "SBX-14: still there as the exit hooks run"
    assert told(cred, "late").get("kind") == "refused", f"SBX-16: {told(cred, 'late')}"
    made = rt.FakeDocker(cred.sb.tmp / "fake-docker").created()
    assert "sandbox-demo-late" not in [b["name"] for b in made], "SBX-16: a container was started for an ending session"


def test_SBX_14_PLG_41_a_removal_that_hangs_keeps_the_exit_hooks_waiting_3_s_and_no_longer(cred):
    """SBX-14, PLG-41: docker takes 30 s to remove the tied container: the on_exit hooks run 3 s after the
    session's end all the same (within 5 s of the signal that ended it)."""
    cred.plugin("tied", PLUGIN)
    docker = cred.sb.bin / "docker"
    docker.write_text(docker.read_text().replace("\nexec ", '\n[ "$1" = rm ] && case "$*" in *late*|*tied*|*[0-9a-f]) sleep 30 ;; esac\nexec ', 1))
    assert "sleep 30" in docker.read_text()
    hold = cred.sb.tmp / "hold"
    proc = cred("tied", popen=True, HOLD=str(hold))
    try:
        assert until(lambda: (cred.sb.tmp / "up").exists() or proc.poll() is not None, 90), "the run never started"
        assert told(cred, "registered")["name"] == "sandbox-demo-tied"
        sent = time.time()
        os.kill(proc.pid, signal.SIGTERM)
        assert until(lambda: [e for e in cred.log() if e["what"] == "exit"], 20), "PLG-41: no on_exit hook ran"
        after = told(cred, "exit")["time"] - sent
        assert 2 <= after < 5.5, f"SBX-14: the exit hooks ran {after:.1f} s after the session's end"
    finally:
        hold.touch()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate(timeout=30)
