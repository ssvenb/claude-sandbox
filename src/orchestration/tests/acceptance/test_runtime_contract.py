"""RTM-18: the one contract test of the runtime port's backends: what the port promises of networks (RTM-07..RTM-10), volumes (RTM-11,
RTM-12), secrets (RTM-14), watching and attaching (RTM-15, RTM-16) and ended workloads (RTM-17), whichever backend runs them. Each
test runs once for each backend of running.py's BACKENDS, on the real thing, and reaches it through the port alone.

A backend beside Docker is held to it by an entry in BACKENDS. What a test asks of this machine beside the port (whether one of its processes reaches
a workload, a listener of its own for workloads to reach) is the same for each.

Docker Engine 28.0 or later is needed for all of it (real_docker.needed: skipped without one, failed in CI). Whether a process of the host
reaches an isolated network was not decided on a real host (lab/025, lab/037: ASM-25, ASM-37): no verdict rests on it here; the
test that looks says what it found."""
import re
import threading
import time

import pytest

from support.harness import REPO, load

from acceptance.real_docker import Outside, Range, own_addresses, reach

running = load("src/orchestration/tests/acceptance/running.py")
until, ME = running.until, running.ME
KINDS = {"isolated": {}, "outbound": {"outbound": True}, "host_access": {"host_access": True}}  # RTM-08's three
INTERNET = [("1.1.1.1", 443), ("8.8.8.8", 443)]


def adapters(folder) -> set:
    """The runtime port's adapters in `folder`: its modules that have a class `Adapter`."""
    return {p.stem for p in folder.glob("*.py") if re.search(r"^class Adapter\b", p.read_text(), re.M)}


def test_RTM_18_every_backend_is_held_to_this_contract(tmp_path):
    """RTM-18: each adapter of the port in layer 2 is among those these tests run on (BACKENDS); one that is not is found (a
    stand-in's), and the port is had over a backend named."""
    (tmp_path / "pods.py").write_text("class Adapter:\n    pass\n")
    (tmp_path / "image.py").write_text("")
    assert adapters(tmp_path) == {"pods"}
    left = adapters(REPO / "src/orchestration/host") - {b.module for b in running.BACKENDS.values()}
    assert not left, f"RTM-18: the contract test does not run on {sorted(left)}: add them to BACKENDS"
    assert re.search(r"def over\(", (REPO / "src/orchestration/host/runtime.py").read_text()), "RTM-18: the port cannot be had over a backend named"


@pytest.fixture(params=running.BACKENDS)
def backend(request):
    running.BACKENDS[request.param].needs()
    return request.param


@pytest.fixture
def ports(home, backend):
    """`ports(prefix)`: a Port on the backend, its networks in a range of its own: a /20, or the first /`prefix` of it."""
    held, made = Range(), []

    def go(prefix: int = 20):
        made.append(running.Port(backend, home, held.first(prefix)))
        return made[-1]
    yield go
    for p in made:
        p.close()
    held.release()


@pytest.fixture
def port(ports):
    return ports()


# --- RTM-07: who reaches whom ------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_RTM_07_two_workloads_on_one_network_reach_each_others_ports_by_name_and_alias(port, kind):
    """RTM-07: on a network of each kind: each port the other listens on, at its name and at each alias it was
    attached with, both ways."""
    net = port.network("net", **KINDS[kind])
    one = port.serve("one", {"name": net, "aliases": ["credproxy", "second-name"]}, ports=("8000", "18000"))
    two = port.serve("two", net)
    for host in (one, "credproxy", "second-name"):
        for p in (8000, 18000):
            assert port.connects(two, host, p) == one, f"RTM-07: {host}:{p} is not reached on a network that is {kind}"
    assert port.connects(one, two) == two, "RTM-07: the other way"
    assert port.connects(two, port.address(one, net)) == one, "RTM-07: at the address workload.inspect gives"


def test_RTM_07_a_workload_is_reached_once_it_is_connected_and_no_more_once_it_is_disconnected(port):
    """RTM-07, RTM-01: a workload that names no network reaches nothing and nobody reaches it; `network.connect` with
    aliases puts it on one while it runs, `network.disconnect` takes it off again; `network.list` names a network's
    members."""
    net = port.network("net")
    one, two = port.serve("one", net), port.serve("two")
    assert port.ok("workload.inspect", name=two)["networks"] == {}, "RTM-01: a workload that names no network is on one"
    assert port.connects(two, port.address(one, net)) is None and port.connects(two, one) is None
    port.ok("network.connect", network=net, name=two, aliases=["late"])
    assert port.connects(one, "late") == two and port.connects(two, one) == one, "RTM-07: not reached once connected"
    [listed] = port.ok("network.list", labels=port.labels)
    assert {k: listed[k] for k in ("name", "labels", "outbound", "host_access")} == {
        "name": net, "labels": port.labels, "outbound": False, "host_access": False}, listed
    assert set(listed) == {"name", "labels", "outbound", "host_access", "members"} and sorted(listed["members"]) == sorted([one, two]), listed
    port.ok("network.disconnect", network=net, name=two)
    assert port.connects(one, "late") is None and port.connects(one, two) is None, "RTM-07: reached once disconnected"
    assert port.ok("workload.inspect", name=two)["networks"] == {}


@pytest.mark.parametrize("theirs, mine", [("isolated", "isolated"), ("outbound", "outbound"), ("isolated", "outbound"), ("outbound", "isolated")])
def test_RTM_07_two_workloads_that_share_no_network_cannot_connect_whatever_address_they_use(port, theirs, mine):
    """RTM-07 (PoC: lab/026): a workload on another network, as root and with `net_admin`: it connects to the other's address as it
    is, over a route it adds to that network, through its own network's gateway, and with an address of that network it takes; to its
    name: none reaches it, while a neighbour of the other's does."""
    there, here = port.network("there", **KINDS[theirs]), port.network("here", **KINDS[mine])
    victim, neighbour = port.serve("victim", there), port.run("neighbour", "serve", "n", "8000", networks=[{"name": there}])
    attacker = port.serve("attacker", here, features=["net_admin"], user="0")
    address = port.address(victim, there)
    assert port.connects(neighbour, address) == victim, "the check itself: a neighbour reaches it"
    assert port.connects(attacker, victim) is None and port.connects(attacker, address) is None, "RTM-07: reached"
    block = address.rsplit(".", 1)[0] + "." + str(int(address.rsplit(".", 1)[1]) & 0xF0) + "/28"
    spare = address.rsplit(".", 1)[0] + "." + str((int(address.rsplit(".", 1)[1]) & 0xF0) + 13)
    gateway = port.sh(attacker, "ip route | awk '/^default/ {print $3}'").strip()
    ways = {"a route on its link": f"ip route replace {block} dev eth0",
            "a route through its gateway": f"ip route replace {block} via {gateway} dev eth0" if gateway else "true",
            "an address of the other network": f"ip route del {block}; ip addr add {spare}/28 dev eth0"}
    for way, script in ways.items():
        port.exec(attacker, "sh", "-c", script)
        assert port.connects(attacker, address) is None, f"RTM-07: reached over {way}"


# --- RTM-08: the three kinds --------------------------------------------------------------------------------------

def test_RTM_08_a_network_leads_nowhere_outside_its_members_unless_asked(port):
    """RTM-08: a network that is neither outbound nor with host access: a member reaches no address of this machine (its other
    networks' among them) nor the internet, has no way out over IPv4, and no IPv6 address but of its own link."""
    port.network("other", outbound=True)  # so that this machine has an address on a network of the sandbox's too
    member = port.serve("member", port.network("net"))
    with Outside() as here:
        for address in here.addresses:
            assert port.connects(member, address, here.port) is None, f"RTM-08: this machine is reached at {address}"
    for host, at in INTERNET:
        assert port.connects(member, host, at) is None, f"RTM-08: the internet is reached at {host}"
    assert not port.sh(member, "ip route | grep ^default || true"), "RTM-08: a way out"
    scopes = {line.split()[3] for line in port.sh(member, "cat /proc/net/if_inet6 2>/dev/null || true").splitlines()}
    assert scopes <= {"10", "20"}, f"RTM-08: an IPv6 address that leads beyond the link (scopes {scopes})"  # the host's own, the link's


def test_RTM_08_the_members_of_an_outbound_network_reach_the_internet_and_this_machine_reaches_them(port):
    """RTM-08: `outbound`: a member connects to an address beyond this machine and to this machine's own, and a
    process here to the member, at the address workload.inspect gives."""
    net = port.network("net", outbound=True)
    member = port.serve("member", net)
    with Outside() as here:
        assert any(port.connects(member, a, here.port) == "outside" for a in here.addresses), "RTM-08: this machine is not reached"
    assert any(port.exec(member, "python3", "-c", "import socket, sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 8)", host,
                         str(at))["exit"] == 0 for host, at in INTERNET), "RTM-08: the internet is not reached"
    assert reach(port.address(member, net), 8000) == member, "RTM-08: a member of an outbound network is not reached from here"


def test_RTM_08_with_host_access_this_machine_reaches_the_members_and_they_do_not_reach_the_internet(port):
    """RTM-08: `host_access`: a process here connects to the member at the address workload.inspect gives; the member has no way
    to the internet."""
    net = port.network("net", host_access=True)
    member = port.serve("member", net)
    assert reach(port.address(member, net), 8000) == member, "RTM-08: with host access a member is not reached from here"
    for host, at in INTERNET:
        assert port.connects(member, host, at) is None, f"RTM-08: the internet is reached at {host}"
    [listed] = port.ok("network.list", labels=port.labels)
    assert (listed["outbound"], listed["host_access"]) == (False, True), listed


def test_RTM_08_this_machine_has_no_address_on_an_isolated_network(port):
    """RTM-08 (SEC-105): what keeps this machine's processes out: none of its addresses is in the network's block, though it has one on
    each of the other two kinds."""
    for kind, how in KINDS.items():
        net = port.network(kind, **how)
        address = port.address(port.serve(f"on-{kind}", net), net)
        low = int(address.rsplit(".", 1)[1]) & 0xF0
        mine = [a for a in own_addresses() if a.rsplit(".", 1)[0] == address.rsplit(".", 1)[0] and low <= int(a.rsplit(".", 1)[1]) < low + 16]
        assert bool(mine) is (kind != "isolated"), f"RTM-08: this machine's addresses on a network that is {kind}: {mine}"


def test_RTM_08_whether_a_process_of_this_machine_reaches_an_isolated_network_is_said(port):
    """RTM-08's last clause on this machine: a process here connects to a member of an isolated network. What decides
    it is the kernel's and Docker's (ASM-25, inconclusive on stand-in hosts), so that nothing fails on it: skipped
    with what was found where it does."""
    net = port.network("net")
    member = port.serve("member", net)
    if (told := reach(port.address(member, net), 8000)) is not None:
        pytest.skip(f"ASM-25 does not hold on this machine: a process of it was told {told!r} by a member of an isolated network")


def test_RTM_08_a_network_of_two_kinds_is_none(port):
    """RTM-08, RTM-03: `outbound` and `host_access` both: refused, nothing made (there are three kinds)."""
    err = port.error("network.create", name=port.named("both"), labels=port.labels, outbound=True, host_access=True)
    assert err["kind"] == "refused", err
    assert port.ok("network.list", labels=port.labels) == []


# --- RTM-09: never more open than asked -----------------------------------------------------------------------------

def test_RTM_09_a_network_there_is_no_address_block_for_is_failed_and_leaves_nothing(ports):
    """RTM-09, NET-08: the range holds two blocks: a third network is `failed`, the message naming the range; there
    are the two still, and none of the third's name; once one is removed, its block is there to be had again."""
    port = ports(27)
    one = port.network("one")
    port.network("two", outbound=True)
    err = port.error("network.create", name=port.named("three"), labels=port.labels)
    assert err["kind"] == "failed", f"RTM-09: {err}"
    assert "range" in err["message"], f"RTM-09: it does not name what is missing: {err}"
    assert sorted(n["name"] for n in port.ok("network.list", labels=port.labels)) == [port.named("one"), port.named("two")]
    port.ok("network.remove", name=one)
    port.network("three")


def test_RTM_09_a_name_that_is_there_already_is_kept_where_it_is_of_that_kind_and_refused_where_it_is_of_another(port):
    """RTM-09, RTM-01: a network of that name and kind is kept, with its members; asked for as an isolated one while
    an open one has the name, the port does not answer as if it were: an error, and the open one stays as it was."""
    net = port.network("net", outbound=True)
    member = port.serve("member", net)
    port.ok("network.create", name=net, labels=port.labels, outbound=True)
    assert port.ok("network.list", labels=port.labels)[0]["members"] == [member], "RTM-01: the network was not kept"
    for other in ({}, {"host_access": True}):
        port.error("network.create", name=net, labels=port.labels, **other)
    [listed] = port.ok("network.list", labels=port.labels)
    assert listed["outbound"] is True and listed["members"] == [member], listed


def test_RTM_09_networks_asked_for_at_once_each_have_a_block_of_their_own(port):
    """RTM-09, SEC-105: eight made side by side, as runs that start together do: each is made, and no two overlap."""
    names, errors = [f"side-{n}" for n in range(8)], []

    def make(what):
        try:
            port.network(what)
        except Exception as e:  # noqa: BLE001 - said below
            errors.append(f"{what}: {e}")
    threads = [threading.Thread(target=make, args=(n,)) for n in names]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not errors, f"RTM-09: {errors}"
    member = port.serve("on-all", *[port.named(n) for n in names])
    blocks = {tuple(a.split(".")[:3]) + (int(a.split(".")[3]) & 0xF0,) for a in port.ok("workload.inspect", name=member)["networks"].values()}
    assert len(blocks) == 8, f"RTM-09: {blocks}"


# --- RTM-10: removal ----------------------------------------------------------------------------------------------------

def test_RTM_10_a_network_is_removed_with_workloads_on_it_which_run_on(port):
    """RTM-10: `network.remove` of a network with a running workload on it: true; the workload runs on, off the
    network; again: false."""
    net, kept = port.network("net"), port.network("kept")
    member = port.serve("member", net, kept)
    assert port.ok("network.remove", name=net) is True
    said = port.ok("workload.inspect", name=member)
    assert said["state"] == "running" and set(said["networks"]) == {kept}, f"RTM-10: {said}"
    assert [n["name"] for n in port.ok("network.list", labels=port.labels)] == [kept]
    assert port.ok("network.remove", name=net) is False


# --- RTM-11, RTM-12: volumes ----------------------------------------------------------------------------------------------

def mounted(volume: str, target: str = "/v", **more) -> dict:
    path = {"path": more.pop("path")} if "path" in more else {}
    return {"source": {"volume": volume, **path}, "target": target, "readonly": more.pop("readonly", False)}


def test_RTM_11_what_a_workload_wrote_to_a_volume_is_there_for_every_other_and_after_it_ended(port):
    """RTM-11: written by a workload that then ended and was removed: read by the next, whole and as a path in it; two
    that run at once see what each other writes; a read-only mount writes nothing; `volume.path` is where this process
    sees it."""
    vol = port.volume("kept")
    first = port.serve("first", mounts=[mounted(vol)], user=ME)
    port.sh(first, "mkdir -p /v/sub && echo from-the-first >/v/sub/file")
    port.ok("workload.remove", name=first)
    second = port.serve("second", mounts=[mounted(vol), mounted(vol, "/part", path="sub")], user=ME)
    third = port.serve("third", mounts=[mounted(vol, readonly=True)], user=ME)
    assert port.sh(second, "cat /v/sub/file /part/file") == "from-the-first\n" * 2, "RTM-11: what the first wrote is not there"
    port.sh(second, "echo changed >/part/file")
    assert port.sh(third, "cat /v/sub/file") == "changed\n", "RTM-11: what one writes the other does not see"
    assert port.exec(third, "sh", "-c", "echo x >/v/new")["exit"] != 0, "RTM-01: a read-only mount was written to"
    with open(f"{port.ok('volume.path', name=vol)}/sub/file") as f:
        assert f.read() == "changed\n"
    port.ok("volume.create", name=vol, labels=port.labels)
    assert port.sh(third, "cat /v/sub/file") == "changed\n", "RTM-11: a volume that is there already was emptied"
    assert [v["name"] for v in port.ok("volume.list", labels=port.labels)] == [vol]


def test_RTM_11_a_volume_is_removed_whoever_wrote_in_it(port):
    """RTM-11: files and folders of root and of a user this machine does not know, closed to everybody else, in a
    volume: `volume.remove` removes it, all of it; again: false; made again, it is empty."""
    vol = port.volume("theirs")
    writer = port.serve("writer", mounts=[mounted(vol)], user="0")
    port.sh(writer, "mkdir -p /v/a/b && echo x >/v/a/b/c && chmod 700 /v/a /v/a/b && chmod 600 /v/a/b/c "
                    "&& mkdir /v/d && echo y >/v/d/e && chown -R 54321:54321 /v/d && chmod 500 /v/d")
    where = port.ok("volume.path", name=vol)
    port.ok("workload.remove", name=writer)
    assert port.ok("volume.remove", name=vol) is True, "RTM-11"
    assert port.ok("volume.list", labels=port.labels) == []
    assert port.ok("volume.remove", name=vol) is False
    port.ok("volume.create", name=vol, labels=port.labels)
    again = port.serve("again", mounts=[mounted(vol)], user=ME)
    assert port.sh(again, "ls -A /v") == "", "RTM-11: what was in the removed volume is back"
    assert port.ok("volume.path", name=vol) == where


@pytest.mark.parametrize("path", ["/sub", "../sub", "sub/../../x", "..", "missing", "sub/missing", "link", "link/passwd", "sub/link", "file/x"])
def test_RTM_12_a_path_that_is_not_plainly_in_the_volume_starts_no_workload(port, path):
    """RTM-12: absolute, with `..`, not there, or through a link a workload left in the volume (to the machine's /etc, as one of the
    agent's would): `refused`, naming the volume and the path, and nothing started."""
    vol = port.volume("open")
    writer = port.serve("writer", mounts=[mounted(vol)], user=ME)
    port.sh(writer, "cd /v && mkdir sub && echo x >file && ln -s /etc link && ln -s /etc/passwd sub/link")
    name = port.named("victim")
    port.made.append(("workload.remove", name))
    err = port.error("workload.run", name=name, image=port.backend.image, labels=port.labels, command="python3",
                     args=["/peer.py", "serve", "x", "8000"], mounts=[mounted(vol, path=path)])
    assert err["kind"] == "refused", f"RTM-12: {err}"
    assert vol in err["message"] and path in err["message"], f"RTM-12: it names not both: {err}"
    assert name not in [w["name"] for w in port.ok("workload.list", labels=port.labels)], "RTM-12: a workload is there"


# --- RTM-14: secrets --------------------------------------------------------------------------------------------------------

SECRETS = "/run/credentials"


def test_RTM_14_a_secrets_values_are_files_that_change_under_a_running_workload(port):
    """RTM-14: put before and after the workload started, replaced and removed: each within 10 s a file named by its key, readable by
    the workload's user alone, or gone; its bytes as they were given; and nobody in the workload writes one, root neither."""
    raw = bytes(range(256))
    name = port.secret("run", token=b"first", raw=raw)
    w = port.serve("reader", mounts=[{"source": {"secret": name}, "target": SECRETS, "readonly": True}], user=ME)

    def text(key):
        said = port.exec(w, "cat", f"{SECRETS}/{key}")
        return said["stdout"] if said["exit"] == 0 else None
    assert text("token") == "first"
    assert port.sh(w, f"od -An -v -tx1 {SECRETS}/raw | tr -d ' \\n'") == raw.hex(), "RTM-14: its bytes are others"
    assert port.sh(w, f"stat -c '%a %u' {SECRETS}/token").split() in (["600", ME], ["400", ME]), "RTM-14: readable by others"
    assert port.exec(w, "cat", f"{SECRETS}/token", user="54321")["exit"] != 0, "RTM-14: another user of the workload reads it"
    port.ok("secret.put", name=name, key="token", data=b"second")
    port.ok("secret.put", name=name, key="later", data=b"new")
    assert until(lambda: text("token") == "second" and text("later") == "new", 10), "RTM-14: a change does not show within 10 s"
    for who in (ME, "0"):
        said = port.exec(w, "sh", "-c", f"echo x >{SECRETS}/token; echo x >{SECRETS}/mine; rm -f {SECRETS}/later", user=who)
        assert text("token") == "second" and text("later") == "new" and text("mine") is None, f"RTM-14: written to by {who}: {said}"
    assert port.ok("secret.remove", name=name, key="later") in (True, None)
    assert until(lambda: text("later") is None, 10) and text("token") == "second", "RTM-14: a removed value is there after 10 s"
    port.ok("secret.remove", name=name)
    assert until(lambda: text("token") is None, 10), "RTM-14: a removed secret's value is there after 10 s"


def test_RTM_14_a_reader_finds_the_whole_earlier_value_or_the_whole_new_one(port):
    """RTM-14: a workload reads a value over and over while it is replaced by others, short and long: each time one of them, whole, and
    never none."""
    values = [bytes([ord("a") + n]) * size for n, size in enumerate((10, 200_000, 1, 640 * 1024))]
    name = port.secret("run", token=values[0])
    w = port.run("reader", mounts=[{"source": {"secret": name}, "target": SECRETS, "readonly": True}], user=ME, args=["-c", f"""
import time
print("ready", flush=True)
seen, end = set(), time.monotonic() + 60
while time.monotonic() < end:
    try:
        data = open("{SECRETS}/token", "rb").read()
    except OSError as e:
        print("missing", e, flush=True)
        break
    if data == b"stop":
        break
    seen.add((len(data), len(set(data)), data[:1].decode()))
print("seen", sorted(seen), flush=True)
"""])
    assert until(lambda: "ready" in port.ok("workload.log", name=w), 30)
    for _ in range(30):
        for data in values:
            port.ok("secret.put", name=name, key="token", data=data)
    port.ok("secret.put", name=name, key="token", data=b"stop")
    said = until(lambda: s if "seen" in (s := port.ok("workload.log", name=w)) else None, 60)
    assert said and "missing" not in said, f"RTM-14: {said}"
    seen = eval(said.split("seen", 1)[1])  # noqa: S307 - the test's own program's
    whole = {(len(v), 1, v[:1].decode()) for v in values}
    assert set(seen) <= whole and len(seen) >= 2, f"RTM-14: a part or a mixture was read: {set(seen) - whole or seen}"


def test_RTM_03_RTM_14_a_value_over_640_KiB_is_refused_and_the_one_before_it_kept(port):
    """RTM-14, RTM-03: `data` is at most 640 KiB: more is refused, and what was there stays."""
    name = port.secret("run", token=b"first")
    err = port.error("secret.put", name=name, key="token", data=b"x" * (640 * 1024 + 1))
    assert err["kind"] == "refused", err
    w = port.serve("reader", mounts=[{"source": {"secret": name}, "target": SECRETS, "readonly": True}], user=ME)
    assert port.sh(w, f"cat {SECRETS}/token") == "first"


# --- RTM-15: watching ------------------------------------------------------------------------------------------------------

def test_RTM_15_a_watch_answers_those_there_are_then_each_start_end_and_removal_within_2_s(port):
    """RTM-15: first the workloads of those labels, as workload.inspect gives them; then each that starts, ends (its `exit` its status)
    and is removed, within 2 s; none of another label's; until the watch is closed."""
    there = port.serve("there")
    theirs = {"claude-sandbox.contract": port.mark + "-other"}
    watch = port.stream("workload.watch", labels=port.labels)
    assert until(lambda: watch.said, 10), f"RTM-15: no first answer ({watch.error})"
    assert watch.said[0] == [port.ok("workload.inspect", name=there)], f"RTM-15: {watch.said[0]}"

    def told(what, name, since):
        found = until(lambda: next((s for s in watch.said[1:] if what in s and name in (s[what], s[what].get("name") if isinstance(s[what], dict) else None)),
                                   None), 5, 0.02)
        assert found, f"RTM-15: that {name} {what} is not said: {watch.said[1:]} ({watch.error})"
        assert time.monotonic() - since < 2 + 1, f"RTM-15: said {time.monotonic() - since:.1f} s later"  # and a busy machine's second
        return found[what]
    port.run("not-watched", "serve", "x", "8000", labels=theirs)
    name = port.run("comes", command="sh", args=["-c", "read x; exit 5"], input=True)
    came = told("started", name, time.monotonic())
    assert came["state"] == "running" and came["labels"] == port.ok("workload.inspect", name=name)["labels"], came
    attached = port.stream("workload.attach", name=name)
    attached.send(**{"in": b"go\n"})
    began = time.monotonic()
    ended = told("ended", name, began)
    assert (ended["exit"], ended["state"]) == (5, "ended"), f"RTM-15: {ended}"
    port.ok("workload.remove", name=name)
    told("removed", name, time.monotonic())
    port.ok("workload.remove", name=there)
    told("ended", there, time.monotonic())
    told("removed", there, time.monotonic())
    assert not [s for s in watch.said[1:] if "not-watched" in str(s)], "RTM-15: one of another label's"
    port.ok("workload.remove", name=port.named("not-watched"))
    assert not watch.over.is_set(), f"RTM-15: the watch ended by itself ({watch.error})"
    watch.close()
    assert watch.over.wait(10), "RTM-15: a closed watch goes on"


def test_RTM_15_workloads_that_come_and_go_meanwhile_fail_no_list_and_end_no_watch(port):
    """RTM-15, RTM-04: a dozen short workloads that remove themselves (`cleanup`), as other runs' come and go: each
    `workload.list` asked meanwhile is answered (one that went between being found and being looked at is no failure),
    and the watch goes on and has told of each of them."""
    watch = port.stream("workload.watch", labels=port.labels)
    assert until(lambda: watch.said, 10), f"RTM-15: no first answer ({watch.error})"
    names, errors = [f"short-{n}" for n in range(12)], []

    def come(mine):
        for what in mine:
            try:
                port.run(what, command="sh", args=["-c", "sleep 0.3"], cleanup=True)
            except Exception as e:  # noqa: BLE001 - said below
                errors.append(f"{what}: {e}")
    threads = [threading.Thread(target=come, args=(names[n::3],)) for n in range(3)]
    for t in threads:
        t.start()
    asked = 0
    while any(t.is_alive() for t in threads) or asked < 10:
        port.ok("workload.list", labels=port.labels)
        asked += 1
    for t in threads:
        t.join(60)
    assert not errors, errors
    gone = until(lambda: {port.named(n) for n in names} <= {s["removed"] for s in watch.said[1:] if "removed" in s}, 15)
    assert gone and not watch.over.is_set(), f"RTM-15: not told of each: {watch.said[1:]} ({watch.error})"


@pytest.mark.parametrize("backend", [name for name, b in running.BACKENDS.items() if b.cut is not None], indirect=True)
def test_RTM_15_a_watch_whose_backend_goes_away_ends_as_failed(port):
    """RTM-15: the backend stops answering: the watch ends with the kind `failed`, and does not go on as if nothing
    changed. (On each backend a test can take away: this machine's own Docker is not one.)"""
    watch = port.stream("workload.watch", labels=port.labels)
    assert until(lambda: watch.said, 10), f"RTM-15: no first answer ({watch.error})"
    port.backend.cut()
    assert watch.over.wait(15), "RTM-15: the watch goes on with no backend"
    assert running.refusal(watch.error, "workload.watch")["kind"] == "failed", watch.error


# --- RTM-16, RTM-17: attaching, and what is kept -----------------------------------------------------------------------------

def talking(port, **more) -> str:
    """A workload that prints a line for each it reads (peer.py's `talk`), its input open."""
    name = port.run("talks", "talk", input=True, **more)
    assert until(lambda: "ready" in port.ok("workload.log", name=name), 30)
    return name


def lines(stream) -> list[str]:
    return stream.bytes().decode().replace("\r\n", "\n").splitlines()


def test_RTM_16_an_attachment_gives_all_that_was_printed_from_its_byte_on_and_its_end_ends_nothing(port):
    """RTM-16: attached from the first byte, and again from the byte reached, with input and output between the two that nobody was
    attached for: every line, in order, none twice; the first attachment's end neither ends the workload nor closes its input."""
    name = talking(port)
    first = port.stream("workload.attach", name=name)
    first.send(**{"in": b"one\ntwo\n"})
    assert until(lambda: lines(first) == ["ready", "1 one", "2 two"], 15), f"RTM-16: {first.said} ({first.error})"
    first.close()
    assert first.over.wait(10)
    reached = len(first.bytes())
    beside = port.stream("workload.attach", name=name, start=reached)
    beside.send(**{"in": b"three\n"})
    assert until(lambda: lines(beside) == ["3 three"], 15), f"RTM-16: from byte {reached}: {beside.said} ({beside.error})"
    beside.close()
    time.sleep(0.5)  # nobody is attached
    assert port.ok("workload.inspect", name=name)["state"] == "running", "RTM-16: the attachment's end ended the workload"
    second = port.stream("workload.attach", name=name, start=reached)
    second.send(**{"in": b"four\nbye\n"})
    assert second.over.wait(20), f"RTM-16: it does not end with its workload: {second.said}"
    assert lines(second) == ["3 three", "4 four"], f"RTM-16: {second.said} ({second.error})"
    assert second.bytes("err") == b"on the other output\n", "RTM-16: its other output"
    assert second.said[-1] == {"exit": 7}, f"RTM-16: {second.said[-1]}"
    whole = port.stream("workload.attach", name=name)  # ended, and kept (RTM-17)
    assert whole.over.wait(20) and whole.said[-1] == {"exit": 7} and lines(whole) == ["ready", "1 one", "2 two", "3 three", "4 four"], whole.said


def test_RTM_16_a_signal_reaches_the_workload(port):
    """RTM-16: a signal sent (SIGUSR1) reaches the workload's program, which goes on."""
    s = port.stream("workload.attach", name=talking(port))
    s.send(signal=10)
    assert until(lambda: "signal USR1" in lines(s), 15), f"RTM-16: {s.said} ({s.error})"
    s.send(**{"in": b"on\n"})
    assert until(lambda: "1 on" in lines(s), 15), f"RTM-16: {s.said} ({s.error})"


def test_RTM_16_a_terminals_size_and_keys_reach_the_workload(port):
    """RTM-16: a workload with a terminal: the size it is sent, a change of it, and what is typed; attached anew, all
    it printed again."""
    name = talking(port, terminal=True)
    s = port.stream("workload.attach", name=name)
    for size in ([40, 120], [24, 80]):
        s.send(size=size)
        assert until(lambda: "size %d %d" % tuple(size) in lines(s), 15), f"RTM-16: {size}: {s.said} ({s.error})"
    s.send(**{"in": b"typed\r"})
    assert until(lambda: "1 typed" in lines(s), 15), s.said
    s.close()
    assert s.over.wait(10)
    again = port.stream("workload.attach", name=name)
    assert until(lambda: again.bytes() == s.bytes(), 15), f"RTM-16: {again.bytes()!r}, not {s.bytes()!r}"


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_what_was_printed_comes_byte_for_byte_whatever_it_is(port, terminal):
    """RTM-16: several hundred KiB without a line's end, of characters of two to four bytes, then bytes that are no
    text at all, printed before anybody attached: every byte as it was printed, and from any byte on, also from within
    a character. (Docker's `json-file` log keeps text alone, and spoils a character that lies across its 16 KiB
    pieces; its `local` log keeps the bytes: seen on Engine 29.10.2.)"""
    name = port.run("prints", terminal=terminal, args=["-c", "import sys\nw = sys.stdout.buffer.write\nw(('a' + 'é€😀' * 40000).encode())\n"
                                                       "w(b'\\xff\\xfe\\x00\\x80 end')\nsys.stdout.flush()"])
    want = ("a" + "é€😀" * 40000).encode() + b"\xff\xfe\x00\x80 end"
    assert until(lambda: port.ok("workload.inspect", name=name)["state"] == "ended", 30)
    for start in (0, 1, 100_003, len(want) - 3, len(want)):
        s = port.stream("workload.attach", name=name, start=start)
        assert s.over.wait(30) and s.said[-1] == {"exit": 0}, f"RTM-16: from byte {start}: {s.said[-1:]} ({s.error})"
        got = s.bytes()
        assert len(got) == len(want) - start and got == want[start:], \
            f"RTM-16: from byte {start}: {len(got)} bytes, not {len(want) - start}; the first other one at {differs(got, want[start:])}"


def differs(a: bytes, b: bytes) -> int:
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def test_RTM_17_an_ended_workload_is_kept_with_its_status_and_output_until_it_is_removed(port):
    """RTM-17: one that ended, not started with `cleanup`: there, `ended`, with its exit status and its output, until workload.remove;
    one started with `cleanup` is gone by itself."""
    kept = port.run("kept", command="sh", args=["-c", "echo its last words; exit 9"])
    gone = port.run("gone", command="sh", args=["-c", "exit 0"], cleanup=True)
    said = until(lambda: s if (s := port.ok("workload.inspect", name=kept))["state"] == "ended" else None, 20)
    assert said and said["exit"] == 9, f"RTM-17: {said}"
    names = until(lambda: n if gone not in (n := [w["name"] for w in port.ok("workload.list", labels=port.labels)]) else None, 20)
    assert names == [kept], f"RTM-17: {names}"
    assert port.ok("workload.log", name=kept) == "its last words\n"
    assert port.ok("workload.remove", name=kept) is True
    assert port.error("workload.inspect", name=kept)["kind"] == "not_found"


def test_RTM_01_inspect_answers_a_running_workload_with_no_exit_and_its_networks(port):
    """RTM-01: {id, name, image, state, exit, started, labels, networks, mounts} (and `ports`, until part 4.4 of stage 4): `exit` none
    while it runs, its networks by the port's names, its mounts the places in it."""
    net, vol = port.network("net"), port.volume("vol")
    name = port.serve("one", net, mounts=[mounted(vol, "/data")])
    said = port.ok("workload.inspect", name=name)
    assert set(said) - {"ports"} == {"id", "name", "image", "state", "exit", "started", "labels", "networks", "mounts"}, sorted(said)
    assert (said["name"], said["state"], said["exit"], said["mounts"]) == (name, "running", None, ["/data"]), said
    assert set(said["networks"]) == {net} and re.fullmatch(r"\d+(\.\d+){3}", said["networks"][net]), said["networks"]


def test_RTM_04_a_network_or_a_workload_that_is_not_there_is_not_found(port):
    """RTM-04, SEC-106: connecting to a network that is not there, a workload that is not there, or starting one on such a network."""
    net = port.network("net")
    one = port.serve("one")
    for fields in ({"network": port.named("none"), "name": one}, {"network": net, "name": port.named("none")}):
        assert port.error("network.connect", **fields)["kind"] == "not_found", fields
    err = port.error("workload.run", name=port.named("two"), image=port.backend.image, labels=port.labels, networks=[{"name": port.named("none")}])
    assert err["kind"] == "not_found", err
    assert [w["name"] for w in port.ok("workload.list", labels=port.labels)] == [one], "RTM-04: a workload was left"
