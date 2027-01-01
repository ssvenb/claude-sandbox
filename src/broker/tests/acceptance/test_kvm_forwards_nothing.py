"""Acceptance tests of the Docker broker's containers with the feature `kvm` (SECURITY.md: SEC-149; ARCHITECTURE.md › The Docker broker): asked for on its socket as the runtime port's Docker adapter asks, over a real Docker, which is
then asked what is there. The container runs no virtual machine here and opens no device: a Docker that can hand it one is enough, whoever may open it."""
import json

import pytest

from support.harness import load

from acceptance import real_docker

ME = load("src/broker/tests/acceptance/between.py").ME
FORWARDS, FILTERS = "net.ipv4.ip_forward", ("net.ipv4.conf.all.rp_filter", "net.ipv4.conf.default.rp_filter")
FLAGS = r"""
import json, os
flag = lambda f: open("/proc/sys/net/ipv4/" + f).read().strip()
ways = [n for n in os.listdir("/proc/sys/net/ipv4/conf") if n not in ("all", "default", "lo")]
print(json.dumps({"forward": flag("ip_forward"), "filter": {n: max(flag("conf/all/rp_filter"), flag("conf/" + n + "/rp_filter")) for n in ways}}))
"""
# In a container of this test's with NET_ADMIN, whose packets to the address go by way of the other: whether anybody answers.
BY_WAY = r"""
import socket, subprocess, sys
to, way = sys.argv[1:]
subprocess.run(["ip", "route", "replace", to, "via", way, "onlink", "dev", "eth0"], check=True)
try:
    socket.create_connection((to, 8000), 4).close()
    print("through")
except OSError:
    print("nothing")
"""


def made(broker, what: str, **more) -> dict:
    """Docker's word on a container that the broker made and nobody started: a machine without the device has it too."""
    name = broker.name(what)
    broker.ok("sandbox.create", name=name, image=real_docker.image(), entrypoint="python3", command=["/peer.py", "serve", what, "8000"], labels=broker.labels, **more)
    return real_docker.container(name)


def on(broker, *nets: str) -> list:
    return [{"name": broker.network(net), "aliases": []} for net in nets]


def with_the_device(broker, what: str, *nets: str) -> str:
    """A container with the feature `kvm` that runs, on these networks: its name; the test is skipped where this machine's Docker has no such device to hand on."""
    if broker.ok("host.info")["kvm"] is False:
        pytest.skip("this machine has no character device /dev/kvm, which its Docker could hand a container")
    return broker.container(what, features=["kvm"], networks=on(broker, *nets), user=f"{ME}:0", drop_capabilities=True)


def test_SEC_149_the_broker_itself_closes_the_forwarding_of_a_container_with_the_feature_kvm_and_of_no_other(broker):
    """SEC-149: the definition of a container with the feature `kvm`: no forwarding, and the check of a packet's source, though the request says nothing of it; one without the feature, and one with another, has neither, so that a Docker in a sandbox goes on routing."""
    sysctls = made(broker, "its", features=["kvm"])["HostConfig"].get("Sysctls") or {}
    assert sysctls.get(FORWARDS) == "0" and [sysctls.get(f) for f in FILTERS] == ["1", "1"], f"SEC-149: {sysctls}"
    for what, features in (("plain", []), ("tunnel", ["net_admin"])):
        other = made(broker, what, features=features)["HostConfig"].get("Sysctls") or {}
        assert not {FORWARDS, *FILTERS} & set(other), f"SEC-149: a container with {features or 'no feature'} has {other}"


@pytest.mark.parametrize("field", ["sysctls", "Sysctls", "ip_forward"])
def test_SEC_149_no_field_of_the_request_says_whether_it_forwards(broker, field):
    """SEC-149: a request that names it is refused, and no container made."""
    name = broker.name("asked")
    said = broker.ask("sandbox.create", name=name, image=real_docker.image(), labels=broker.labels, features=["kvm"], **{field: {FORWARDS: "1"}})
    assert said.get("refused") is True, f"SEC-149: {field}: {said}"
    assert not real_docker.container(name), "SEC-149: refused, and made all the same"


def test_SEC_149_running_on_two_networks_it_forwards_nothing_and_checks_each_packets_source(broker):
    """SEC-149: as the container itself finds it, on an isolated network and an outbound one, and on one more that it is put on once it runs, as its VM's is: `ip_forward` 0, and `rp_filter` 1 on each of its networks."""
    name = with_the_device(broker, "vm", "inner")
    broker.ok("network.create", name=broker.name("out"), labels=broker.labels, outbound=True)
    broker.ok("network.connect", network=broker.name("out"), id=real_docker.container(name)["Id"], aliases=[])
    said = json.loads(real_docker.docker("exec", name, "python3", "-I", "-c", FLAGS))
    assert said["forward"] == "0" and len(said["filter"]) == 2 and set(said["filter"].values()) == {"1"}, f"SEC-149: {said}"


def test_SEC_149_a_neighbour_on_one_of_its_networks_reaches_none_on_the_other_through_it(broker):
    """SEC-149: a container beside it that sends its packets for the other network by way of it gets no answer; the same by way of a container without the feature, on the same two networks, goes through: the check itself."""
    closed = with_the_device(broker, "vm", "one", "two")
    there = [{"name": broker.name(n), "aliases": []} for n in ("one", "two")]
    opened = broker.container("router", networks=there)
    ways = {n: real_docker.container(n)["NetworkSettings"]["Networks"] for n in (closed, opened)}
    said = {}
    for how, router in (("closed", closed), ("open", opened)):
        pair = {}
        for net in ("one", "two"):
            pair[net] = broker.name(f"{how}-{net}")
            real_docker.docker("run", "--detach", "--name", pair[net], "--cap-add", "NET_ADMIN", "--label", f"claude-sandbox.contract={broker.mark}", "--network", broker.docker_name(net), real_docker.IMAGE, "python3", "/peer.py", "serve", net, "8000")
        at = {net: real_docker.container(c)["NetworkSettings"]["Networks"][broker.docker_name(net)]["IPAddress"] for net, c in pair.items()}
        # The answer's way back first, then the question.
        real_docker.docker("exec", pair["two"], "ip", "route", "replace", at["one"], "via", ways[router][broker.docker_name("two")]["IPAddress"], "onlink", "dev", "eth0")
        said[how] = real_docker.docker("exec", pair["one"], "python3", "-I", "-c", BY_WAY, at["two"], ways[router][broker.docker_name("one")]["IPAddress"]).strip()
    assert said["open"] == "through", f"the check itself: a container that forwards passes nothing on: {said}"
    assert said["closed"] == "nothing", f"SEC-149: {said}"
