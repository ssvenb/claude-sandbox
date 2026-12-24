"""Acceptance tests of what the Docker broker makes of a network, and of whose networks and containers it lets a caller touch (SECURITY.md: SEC-105, SEC-106;
ARCHITECTURE.md › The Docker broker), asked on its socket as the runtime port's Docker adapter asks, over a real Docker (Engine 28.0 or later),
which is then asked what is there. What such networks let through is the runtime port's contract (src/orchestration's
test_runtime_contract.py).

The broker's operations as they are pinned here: `network.create` {name, labels, outbound, host_access}, `network.connect` {network, id,
aliases}, `network.disconnect` {network, id}, `network.remove` {network}, `network.list` {labels}; `sandbox.create`'s `networks`
[{name, aliases}] in place of `network`; `--network-range CIDR` of broker.py."""
import ipaddress
import threading

import pytest

from support.harness import load

from acceptance import real_docker

between = load("src/broker/tests/acceptance/between.py")
ME, OWNER = between.ME, "claude-sandbox.owner"
MODE = "com.docker.network.bridge.gateway_mode_ipv"
KINDS = {"isolated": {}, "outbound": {"outbound": True}, "host_access": {"host_access": True}}


def on(found: dict) -> list:
    """This machine's addresses in the network's block."""
    block = ipaddress.ip_network(found["IPAM"]["Config"][0]["Subnet"])
    return [a for a in real_docker.own_addresses() if ipaddress.ip_address(a) in block]


# --- SEC-105 -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_SEC_105_a_network_is_made_by_the_brokers_own_rules(broker, kind):
    """SEC-105: Docker's own word on a network of each kind: the caller's by its owner's label, a /28 of the broker's range, no IPv6;
    isolated: `internal` and the gateway modes `isolated`, no address of this machine on it; with host access: `internal`."""
    broker.network("net", **KINDS[kind])
    found = real_docker.network(broker.docker_name("net"))
    assert found["Labels"].get(OWNER) == str(ME) and found["Labels"].items() >= broker.labels.items(), f"SEC-105: {found['Labels']}"
    blocks = [ipaddress.ip_network(c["Subnet"]) for c in found["IPAM"]["Config"]]
    assert len(blocks) == 1 and blocks[0].prefixlen == 28 and blocks[0].subnet_of(broker.network_range), f"SEC-105, INST-144: {blocks}"
    assert found["EnableIPv6"] is False and found["Driver"] == "bridge", found
    assert found["Internal"] is (kind != "outbound"), f"SEC-105: {kind}: internal is {found['Internal']}"
    modes = {found["Options"].get(f"{MODE}{v}") for v in (4, 6)}
    if kind == "isolated":
        assert modes == {"isolated"} and not on(found), f"SEC-105: {found['Options']}, {on(found)}"
    else:
        assert "isolated" not in modes and on(found), f"SEC-105, RTM-08: {kind}: {found['Options']}"


@pytest.mark.parametrize("more", [{"subnet": "10.0.0.0/28"}, {"driver": "host"}, {"internal": False}, {"ipv6": True}, {"options": {f"{MODE}4": "nat"}},
                                  {"labels": {OWNER: "0"}}, {"labels": {"com.docker.compose.project": "x"}}, {"outbound": True, "host_access": True},
                                  {"outbound": "yes"}, {"name": "../x"}, {"name": ""}],
                         ids=["subnet", "driver", "internal", "ipv6", "options", "owner", "another-label", "two-kinds", "a-text", "a-path", "no-name"])
def test_SEC_105_nothing_but_a_name_labels_and_the_kind_is_the_callers_to_say(broker, more):
    """SEC-105: anything else in a request, the owner's label, a label that is not the sandbox's, two kinds: refused, nothing made."""
    said = broker.ask("network.create", **{"name": broker.name("net"), "labels": broker.labels, **more})
    assert said.get("refused") is True, f"SEC-105: {more}: {said}"
    assert broker.docker_name("net") not in real_docker.networks()


def drop(key, name=None):
    def change(body):
        if name is None:
            body.pop(key, None)
        else:
            (body.get(key) or {}).pop(name, None)
    return change


def other_block(body):
    first = ipaddress.ip_network(body["IPAM"]["Config"][0]["Subnet"])
    body["IPAM"]["Config"][0]["Subnet"] = str(ipaddress.ip_network((int(first.network_address) & 0xFFFFF000, 24)))


# What an engine does otherwise than it was asked, by the kinds of network it matters for.
OTHERWISE = {"not internal": (("isolated", "host_access"), drop("Internal")),
             "no gateway mode for IPv4": (("isolated",), drop("Options", f"{MODE}4")),
             "no gateway mode for IPv6": (("isolated",), drop("Options", f"{MODE}6")),
             "IPv6 on": (("isolated", "outbound", "host_access"), lambda body: body.update(EnableIPv6=True)),
             "no owner": (("isolated", "outbound"), drop("Labels", OWNER)),
             "another block": (("isolated", "outbound"), other_block)}


@pytest.mark.parametrize("how, kind", [(how, kind) for how, (kinds, _) in OTHERWISE.items() for kind in kinds])
def test_SEC_105_RTM_09_a_network_the_engine_made_otherwise_is_removed_and_an_error(brokers, how, kind):
    """SEC-105, RTM-09: the engine takes the request and makes the network otherwise: more open, with IPv6, of nobody
    or with another block: the broker reads it back, removes it, the one that has no owner too, and answers with an
    error."""
    with between.Between(change=OTHERWISE[how][1]) as engine:
        broker = brokers(engine)
        said = broker.ask("network.create", name=broker.name("net"), labels=broker.labels, **KINDS[kind])
        assert "error" in said, f"SEC-105: a network with {how} was answered {said}"
        assert ("POST" in {m for m, _ in engine.asked}), "the check itself: the engine was asked for no network"
        left = [n for n in real_docker.networks() if broker.mark in n]
        assert left == [], f"SEC-105: a network with {how} is left: {left}"


def test_SEC_105_a_caller_with_1024_networks_is_refused_another(brokers):
    """SEC-105: with 1024 networks of the caller's there, another is refused; with 1023, and any number of another
    user's, it is made."""
    mine = [between.network(n, ME) for n in range(1, 1025)]
    theirs = [between.network(n, 4242) for n in range(2000, 2010)]
    with between.Between(beside=[*mine[1:], *theirs]) as engine:
        broker = brokers(engine)
        # The caller's of this machine count too (another test's beside this one): made up to 1023 with them.
        own = [n for n in real_docker.networks() if n.startswith(f"cs-{ME}-")]
        for n in mine[1:1 + len(own) + 8]:
            engine.beside.pop(n["Id"])
        broker.network("net")
        for n in mine:
            engine.beside[n["Id"]] = n
        said = broker.ask("network.create", name=broker.name("more"), labels=broker.labels)
        assert "error" in said and "1024" in said["error"], f"SEC-105: {said}"
        assert broker.docker_name("more") not in real_docker.networks()


def test_SEC_105_networks_asked_for_at_once_get_blocks_that_do_not_overlap(broker):
    """SEC-105: six requests side by side: six networks, each with a block of its own."""
    said = {}
    threads = [threading.Thread(target=lambda n=n: said.update({n: broker.ask("network.create", name=broker.name(f"n{n}"), labels=broker.labels)}))
               for n in range(6)]
    broker.up()
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert all("result" in s for s in said.values()) and len(said) == 6, f"SEC-105: {said}"
    blocks = {real_docker.network(broker.docker_name(f"n{n}"))["IPAM"]["Config"][0]["Subnet"] for n in range(6)}
    assert len(blocks) == 6, blocks


# --- SEC-106 --------------------------------------------------------------------------------------------------------

@pytest.fixture
def strangers(broker):
    """What is on this machine and not the caller's: networks of another owner under the names the broker gives the
    caller's, one without an owner, Docker's own; a container of another owner and one of nobody: their names."""
    real_docker.image()
    names = {"another's": broker.name("another"), "nobody's": broker.name("nobody")}
    labels = {"another's": ["--label", f"{OWNER}=4242"], "nobody's": []}
    block = broker.network_range.subnets(new_prefix=24)
    next(block)  # the broker takes its own from the first
    for who, name in names.items():
        real_docker.docker("network", "create", "--subnet", str(next(block)), *labels[who], f"cs-{ME}-{name}")
        real_docker.docker("run", "--detach", "--name", name, "--label", f"claude-sandbox.contract={broker.mark}", *labels[who],
                           "python:3.13-alpine", "sleep", "600")  # not IMAGE, whose own label says it is the caller's
    return names


@pytest.mark.parametrize("whose", ["another's", "nobody's", "Docker's bridge", "Docker's host"])
def test_SEC_106_a_network_that_is_not_the_callers_is_as_if_there_were_none(broker, strangers, whose):
    """SEC-106: connect, disconnect, remove and a container started on it: each answered as for a network that is not there, word for
    word but its name; it stays, with nobody more or less on it."""
    name = strangers.get(whose) or {"Docker's bridge": "bridge", "Docker's host": "host"}[whose]
    mine = broker.container("mine")
    for op, args in (("network.connect", {"id": mine}), ("network.disconnect", {"id": mine}), ("network.remove", {})):
        said, none = (broker.ask(op, network=n, **args) for n in (name, broker.name("none")))
        assert said.get("missing") is True and said == {**none, "error": none["error"].replace(broker.name("none"), name)}, f"SEC-106: {op}: {said}, not {none}"
    said = broker.ask("sandbox.create", name=broker.name("on-it"), image=real_docker.IMAGE, networks=[{"name": name}], labels=broker.labels)
    assert said.get("missing") is True, f"SEC-106: a container was made on {whose} network: {said}"
    assert real_docker.container(broker.name("on-it")) is None, "SEC-106: the container is there"
    there = f"cs-{ME}-{name}" if whose in strangers else name
    assert there in real_docker.networks(), "SEC-106: it was removed"
    assert there not in real_docker.networks_of(mine)
    listed = {n["name"] for n in broker.ok("network.list", labels={})}  # asked once: other tests' networks come and go meanwhile
    assert not listed & set(strangers.values()), f"SEC-106: network.list gives those that are not the caller's: {listed}"


@pytest.mark.parametrize("whose", ["another's", "nobody's"])
def test_SEC_106_a_container_that_is_not_the_callers_is_put_on_none_of_their_networks(broker, strangers, whose):
    """SEC-106: the caller's own network, and another's container: connecting and disconnecting it are answered as for
    a container that is not there."""
    net = broker.network("net")
    for op in ("network.connect", "network.disconnect"):
        assert broker.ask(op, network=net, id=strangers[whose]).get("missing") is True, f"SEC-106: {op}"
    assert broker.docker_name("net") not in real_docker.networks_of(strangers[whose])


def test_SEC_106_the_callers_own_are_connected_disconnected_and_removed(broker):
    """SEC-106's other side: with the caller's own network and container each of the operations is carried out."""
    net, name = broker.network("net"), broker.container("mine")
    broker.ok("network.connect", network=net, id=name, aliases=["late"])
    assert broker.docker_name("net") in real_docker.networks_of(name)
    broker.ok("network.disconnect", network=net, id=name)
    assert broker.docker_name("net") not in real_docker.networks_of(name)
    second = broker.container("second", networks=[{"name": net, "aliases": ["x"]}])
    assert set(real_docker.networks_of(second)) == {broker.docker_name("net")}, real_docker.networks_of(second)
    broker.ok("network.remove", network=net)
    assert broker.docker_name("net") not in real_docker.networks()


def test_SEC_105_NET_05_no_container_is_made_on_dockers_shared_bridge(broker):
    """ARCHITECTURE.md › The Docker broker: `network` is a field no more, whatever it says; a container asked for
    without networks is on none, where Docker would put it on the bridge every container shares."""
    for value in ("bridge", "none", "host"):
        said = broker.ask("sandbox.create", name=broker.name("x"), image=real_docker.image(), network=value)
        assert said.get("refused") is True and "network" in said["error"], f"{value}: {said}"
    found = real_docker.container(broker.container("alone"))
    assert set(found["NetworkSettings"]["Networks"]) <= {"none"}, f"NET-05: {found['NetworkSettings']['Networks']}"
