"""REQUIREMENTS.md › Services › The sandbox service: SBX-13 and SBX-62, › The runs' networks: NET-03, for a container beside the sandbox that a process of the plugin's own is to reach (`reached`), in runs end to end (conftest.py's `cred`) over a stand-in Docker that runs each plugin's process as a process of this machine
(acceptance/plugin_containers.py) and keeps who is on which network. The container is asked for with the plugin's token, as the plugin's process itself asks (lab/057). That the two reach each other there, by the container's name, a real Docker shows: tests/real/acceptance/stack/test_stack_kvm.py.

The plugins, `first` and `second`, and their processes, each `work`, are test_plugin_processes.py's."""
import json
import os
import signal

import pytest

from support.harness import FakeDocker, load

from acceptance.services import SANDBOX, ask, until

processes = load("src/services/sandbox/tests/acceptance/test_plugin_processes.py")
run, BOTH = processes.run, processes.BOTH  # `run`: the fixture
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


class Beside:
    """The run's processes, and what is asked for beside them: `.register(name, who=, **spec)` the service's answer, `.on(container)` {network: as the stand-in Docker has it}, `.members(network)` the names of who is on it."""

    def __init__(self, cred, run):
        run()
        self.cred, self.run_id, self.docker = cred, cred.sb.env["RUN_ID"], cred.sb.tmp / "fake-docker"
        self.work = {who: run.containers.one(self.run_id, f"{who}-work") for who in BOTH}

    def register(self, name: str, who: str = "first", **spec) -> dict:
        asked = {"name": f"claude-sandbox-{name}-{self.run_id}", "image": "claude-agent:x", "cleanup": True, **spec}
        return ask(self.cred.sb.home, "register_container", {"spec": asked}, f"plugin:{who}@{self.work[who].run}", SANDBOX[1])

    def registered(self, name: str, **spec) -> str:
        said = self.register(name, **spec)
        assert "ok" in said, f"SBX-13: {spec}: {said}"
        return said["ok"]

    def _there(self) -> list[dict]:
        return json.loads((self.docker / "containers.json").read_text())

    def _made(self) -> dict:
        file = self.docker / "networks.json"
        return {n["Name"]: n for n in json.loads(file.read_text()).values()} if file.exists() else {}

    def members(self, network: str) -> set[str]:
        """Whoever was made on it, or connected to it since."""
        its, found = self._made()[network], set()
        for c in self._there():
            name = c["Name"].lstrip("/")
            body = next(b for b in reversed(FakeDocker(self.docker).created()) if b["name"] == name)
            asked = {body["HostConfig"].get("NetworkMode"), *((body.get("NetworkingConfig") or {}).get("EndpointsConfig") or {})}
            if asked & {network, its["Id"]} or any(m in (c["Id"], name) or len(m) >= 12 and c["Id"].startswith(m) for m in its["Containers"] or ()):
                found.add(name)
        return found

    def on(self, container: str) -> dict:
        return {name: n for name, n in self._made().items() if container in self.members(name)}

    def names(self) -> list[str]:
        return sorted(c["Name"].lstrip("/") for c in self._there())


@pytest.fixture
def asks(cred, run):  # noqa: F811
    """`asks()`: a run up, its Beside; the services answer once the test's body runs, and not before."""
    return lambda: Beside(cred, run)


def isolated(network: dict) -> bool:
    """RTM-08: it leads nowhere outside, and no process of the host reaches a member."""
    return network["Internal"] is True and "isolated" in (network.get("Options") or {}).values()


def test_SBX_13_NET_03_a_container_that_is_reached_shares_a_network_of_its_own_with_that_process_alone(asks):
    """SBX-13, NET-03, NET-04: `reached` names a process of the plugin's: the container is on one network that leads nowhere, whose only other member is that process's container, once register_container has answered; not the other plugin's process, nor the agent's container. With `outbound` it has a way out besides, on which it is
    alone. Another container that names the same process has a network of its own with it."""
    beside = asks()
    its = beside.registered("vm", reached="work", outbound=True)
    more = beside.registered("another", reached="work")
    work = beside.work["first"].name
    ways = {name: beside.on(name) for name in (its, more)}
    inner = {name: [n for n, made in on.items() if isolated(made)] for name, on in ways.items()}
    assert [len(inner[its]), len(inner[more])] == [1, 1] and inner[its] != inner[more], f"NET-03: {inner}"
    for name, [network] in inner.items():
        assert beside.members(network) == {name, work}, f"NET-03: on {name}'s network are {beside.members(network)}"
    out = set(ways[its]) - set(inner[its])
    assert len(out) == 1 and len(ways[more]) == 1, f"NET-04: {name} is on {sorted(ways[its])}, the other on {sorted(ways[more])}"
    assert beside.members(*out) == {its}, f"NET-04: on its way out are {beside.members(*out)}"


def test_SBX_13_NET_03_a_container_without_reached_is_on_no_network_of_a_process(asks):
    """NET-03: a container that names no process shares no network with one."""
    beside = asks()
    name = beside.registered("plain", outbound=True)
    assert beside.on(name) and not [n for n in beside.on(name) if beside.members(n) != {name}], f"NET-03: {({n: beside.members(n) for n in beside.on(name)})}"


def test_SBX_13_registered_again_under_its_name_it_is_reached_as_before(asks):
    """SBX-13, NET-03: the plugin registers the container once more, as the next VM's is: the one of before is gone, and the new one shares one network with the process, which is on no network more than before."""
    beside = asks()
    first = beside.registered("vm", reached="work", env={"N": "1"})
    before = set(beside.on(beside.work["first"].name))
    again = beside.registered("vm", reached="work", env={"N": "2"})
    assert first == again and beside.names().count(first) == 1, f"SBX-13: {beside.names()}"
    assert beside.members(next(n for n, made in beside.on(again).items() if isolated(made))) == {again, beside.work["first"].name}, "NET-03: the new one is not reached"
    assert set(beside.on(beside.work["first"].name)) == before, "NET-03: the process is on one network more"


@pytest.mark.parametrize("which", ["none of that name", "another plugin's", "one that has ended"])
def test_SBX_62_reached_that_names_no_process_of_the_plugins_that_runs_starts_nothing(cred, asks, which):
    """SBX-62: `reached` names a process that nobody started, one that only the other plugin has under that name, or one of the plugin's own that has ended: `not_found`, naming `reached` and the process, and no container is made, nor a network."""
    beside = asks()
    name = {"none of that name": "nobody", "another plugin's": "theirs", "one that has ended": "work"}[which]
    if which == "another plugin's":
        assert "ok" in processes.starts(cred, beside.work["second"], "plugin:second", name), "the check itself: the other plugin starts no second process"
    if which == "one that has ended":
        beside.work["first"].kill(signal.SIGKILL)
        assert until(lambda: not beside.work["first"].runs(), 30), "the check itself: the process goes on"
    there, networks, created = beside.names(), set(beside._made()), len(FakeDocker(beside.docker).created())
    said = beside.register("vm", reached=name)
    error = said.get("error") or {}
    assert error.get("kind") == "not_found" and "reached" in error["message"] and name in error["message"], f"SBX-62: {said}"
    assert not [n for n in beside.names() if n not in there] and len(FakeDocker(beside.docker).created()) == created and set(beside._made()) <= networks, "SBX-62: something was started, or a network made"


@pytest.mark.parametrize("wrong", [True, 1, ["work"], {"name": "work"}], ids=["true", "a number", "a list", "an object"])
def test_SBX_13_RTM_03_reached_is_a_name(asks, wrong):
    """SBX-13, RTM-03: `reached` that is no text: refused, naming the field, and nothing started; a name is taken: the check itself."""
    beside = asks()
    assert "ok" in beside.register("one", reached="work"), "SBX-13: `reached` is not taken"
    there = beside.names()
    said = beside.register("vm", reached=wrong)
    assert (said.get("error") or {}).get("kind") == "refused" and "reached" in said["error"]["message"], f"RTM-03: {said}"
    assert beside.names() == there, "SBX-13: refused, and started all the same"
