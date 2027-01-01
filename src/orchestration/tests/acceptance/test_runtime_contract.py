"""RTM-18: the one contract test of the runtime port's backends: what the port promises of networks (RTM-07..RTM-10), volumes (RTM-11,
RTM-12), secrets (RTM-14), watching and attaching (RTM-15, RTM-16), ended workloads (RTM-17) and the removal of images (RTM-20), whichever backend runs them. Each
test runs once for each backend of running.py's BACKENDS, on the real thing, and reaches it through the port alone.

A backend beside Docker is held to it by an entry in BACKENDS. What a test asks of this machine beside the port (whether one of its processes reaches
a workload, a listener of its own for workloads to reach) is the same for each.

Docker Engine 28.0 or later is needed for all of it (real_docker.needed: skipped without one, failed in CI). Whether a process of the host
reaches an isolated network was not decided on a real host (lab/025, lab/037: ASM-25, ASM-37): no verdict rests on it here; the
test that looks says what it found."""
import hashlib
import re
import threading
import time

import pytest

from support.harness import REPO

from acceptance.real_docker import Outside, Range, docker, own_addresses, reach

from acceptance import running
until, ME = running.until, running.ME
KINDS = {"isolated": {}, "outbound": {"outbound": True}}  # RTM-08's two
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
    assert {k: listed[k] for k in ("name", "labels", "outbound")} == {"name": net, "labels": port.labels, "outbound": False}, listed
    assert set(listed) == {"name", "labels", "outbound", "members"} and sorted(listed["members"]) == sorted([one, two]), listed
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


# --- RTM-08: the two kinds --------------------------------------------------------------------------------------

def test_RTM_08_a_network_leads_nowhere_outside_its_members_unless_asked(port):
    """RTM-08: a network that is not outbound: a member reaches no address of this machine (its other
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


def test_RTM_08_this_machine_has_no_address_on_an_isolated_network(port):
    """RTM-08 (SEC-105): what keeps this machine's processes out: none of its addresses is in the network's block, though it has one on
    an outbound one."""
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


def test_RTM_08_there_is_no_third_kind_of_network(port):
    """RTM-08, RTM-03: `host_access`, by which the host's processes once reached the members of a network that leads nowhere, is no field any more: refused, naming it, with `outbound` and without, true or false; nothing is made."""
    for how in ({"host_access": True}, {"host_access": False}, {"outbound": True, "host_access": True}):
        err = port.error("network.create", name=port.named("third"), labels=port.labels, **how)
        assert err["kind"] == "refused" and "host_access" in err["message"], f"RTM-08: {how}: {err}"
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
    port.error("network.create", name=net, labels=port.labels)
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
    beside = port.stream("workload.attach", name=name, start={"out": reached, "err": 0})
    beside.send(**{"in": b"three\n"})
    assert until(lambda: lines(beside) == ["3 three"], 15), f"RTM-16: from byte {reached}: {beside.said} ({beside.error})"
    beside.close()
    time.sleep(0.5)  # nobody is attached
    assert port.ok("workload.inspect", name=name)["state"] == "running", "RTM-16: the attachment's end ended the workload"
    second = port.stream("workload.attach", name=name, start={"out": reached, "err": 0})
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
    assert until(lambda: s.bytes().endswith(b"1 typed\r\n"), 15), s.said  # its line's end too, which a terminal may give after it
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
        s = port.stream("workload.attach", name=name, start={"out": start})
        assert s.over.wait(30) and s.said[-1] == {"exit": 0}, f"RTM-16: from byte {start}: {s.said[-1:]} ({s.error})"
        got = s.bytes()
        assert len(got) == len(want) - start and got == want[start:], \
            f"RTM-16: from byte {start}: {len(got)} bytes, not {len(want) - start}; the first other one at {differs(got, want[start:])}"


def differs(a: bytes, b: bytes) -> int:
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


LONG = 112  # MiB: more than the 5 files of 20 MB Docker's `local` log keeps by default (ARCHITECTURE.md › A container's log)
BLOCK = "(b'%07d ' % i * 2047 + b'       \\n') * 64"  # its MiB `i`, in lines of 16 KiB, a log's entry each: printed and read back in a second or two


def test_RTM_16_more_than_100_MB_printed_before_anybody_attached_come_whole_from_the_first_byte(port):
    """RTM-16: 112 MiB (117 MB) printed, and the workload ended, before the first attachment: from byte 0 every byte, in order, then
    its exit status; none dropped as a log of a size limit drops its oldest. Read as it comes and kept nowhere."""
    name = port.run("prints", args=["-c", f"import os\nfor i in range({LONG}):\n    b = {BLOCK}\n    while b:\n        b = b[os.write(1, b):]"])
    ended = until(lambda: s if (s := port.ok("workload.inspect", name=name))["state"] == "ended" else None, 90, 0.5)
    assert ended and ended["exit"] == 0, f"the check itself: it did not print it all: {ended}"
    got, last, count, first, went = hashlib.sha256(), [], 0, b"", []
    answer = port.ok("workload.attach", name=name)

    def read():
        nonlocal count, first
        try:
            for one in answer:
                if "out" in one:
                    first = first or one["out"][:7]
                    got.update(one["out"])
                    count += len(one["out"])
                else:
                    last.append(one)
        except Exception as e:  # noqa: BLE001 - said below
            went.append(e)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(90)
    over = not reader.is_alive()
    answer.close()
    assert over and not went and last == [{"exit": 0}], f"RTM-16: after {count} bytes: {last or went or 'it goes on after 90 s'}"
    want = hashlib.sha256()
    for i in range(LONG):
        want.update(eval(BLOCK, {"i": i}))  # noqa: S307 - this file's own
    assert (count, first) == (LONG << 20, b"0000000"), f"RTM-16: {count} bytes of {LONG << 20}, the first of MiB {first!r}"
    assert got.digest() == want.digest(), "RTM-16: as many bytes, but others or in another order"


def test_RTM_16_start_counts_each_output_on_its_own(port):
    """RTM-16 (ARCHITECTURE.md › What an attachment gives): a workload that prints on its two outputs by turns, in pieces of several
    lengths: attached from counts of each, at a piece's beginning, within one, and at the end, a key left out being 0: exactly the
    rest of each output, in its own order. In which order the two come to each other is promised nowhere, and not looked at."""
    name = port.run("turns", args=["-c", "import os\nfor i in range(20):\n    for fd in (1, 2):\n"
                                         "        os.write(fd, b'%d:%d;' % (fd, i) * (i % 4 + 1) + b'\\n')"])
    assert until(lambda: port.ok("workload.inspect", name=name)["state"] == "ended", 30)
    out, err = (b"".join(b"%d:%d;" % (fd, i) * (i % 4 + 1) + b"\n" for i in range(20)) for fd in (1, 2))
    assert len(out) == len(err)
    second = out.index(b"\n") + 1  # where the second piece begins
    for start in ({}, {"out": 0, "err": 0}, {"out": 1}, {"err": 1}, {"out": second, "err": second + 2}, {"out": 100, "err": 3},
                  {"out": len(out)}, {"err": len(err)}, {"out": len(out) - 1, "err": len(err)}, {"out": len(out), "err": len(err)}):
        s = port.stream("workload.attach", name=name, start=start)
        assert s.over.wait(30) and s.said[-1] == {"exit": 0}, f"RTM-16: from {start}: {s.said[-1:]} ({s.error})"
        for which, whole in (("out", out), ("err", err)):
            want = whole[start.get(which, 0):]
            assert s.bytes(which) == want, f"RTM-16: from {start}: {which}: {s.bytes(which)[:60]!r}…, not {want[:60]!r}…"


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_RTM_03_a_plain_number_is_no_start(port, terminal):
    """RTM-16, RTM-03: `start` has the one form, `{"out": n, "err": m}`, for a terminal too: a number is `refused`, naming `start`."""
    name = talking(port, terminal=terminal)
    for number in (0, 3):
        err = port.error("workload.attach", name=name, start=number)
        assert err["kind"] == "refused" and "start" in err["message"], f"RTM-03: start={number}: {err}"


PIECES = """import os, sys, time
def told(n):
    while not os.path.exists(f"/tmp/go-{n}"):
        time.sleep(0.01)
for n, piece in enumerate(sys.argv[1:]):
    told(n)
    fd, what = piece.split(" ", 1)
    left = memoryview(eval(what))
    while left:
        left = left[os.write(int(fd), left):]
    open(f"/tmp/did-{n}", "w").close()
told(len(sys.argv) - 1)
"""


class Pieces:
    """A workload that prints one of `pieces`, (which output, a Python expression of its bytes) each, whenever the test has it do so,
    by files in it: nobody need be attached for it, and the test knows what was printed when."""

    def __init__(self, port, *pieces, **more):
        self.port, self.pieces, self.done = port, pieces, 0
        self.terminal = more.get("terminal", False)
        self.name = port.run("pieces", args=["-c", PIECES, *(f"{('out', 'err').index(which) + 1} {what}" for which, what in pieces)], **more)

    def print(self, count: int = 1) -> None:
        """Its next `count` pieces, printed as this returns, and in Docker's log where a line of theirs ends."""
        for _ in range(count):
            self.port.sh(self.name, f"touch /tmp/go-{self.done}; timeout 30 sh -c 'until [ -e /tmp/did-{self.done} ]; do sleep 0.01; done'")
            self.done += 1

    def end(self) -> None:
        self.port.sh(self.name, f"touch /tmp/go-{len(self.pieces)}")

    def printed(self, which: str) -> bytes:
        """All it printed on that output so far; a terminal's lines end in both characters."""
        whole = b"".join(eval(what) for on, what in self.pieces[:self.done] if on == which)  # noqa: S307 - this file's own
        return whole.replace(b"\n", b"\r\n") if self.terminal else whole

    def ended(self) -> bool:
        return self.port.ok("workload.inspect", name=self.name)["state"] == "ended"


def all_from(s, pieces, start: dict, when: str) -> None:
    """The attachment `s`, over with its workload, had each output from its count in `start` on: every byte, once."""
    assert s.over.wait(30) and s.said[-1] == {"exit": 0}, f"RTM-16: {when}: {s.said[-1:]} ({s.error})"
    for which in ("out", "err"):
        got, want = s.bytes(which), pieces.printed(which)[start.get(which, 0):]
        assert got == want, (f"RTM-16: {when}, from {start}: {which}: {len(got)} bytes, not {len(want)}, the first other one at "
                             f"{differs(got, want)}: {got[:40]!r}, not {want[:40]!r}")


A_E_B = (("out", "b'a'"), ("err", "b'E\\n'"), ("out", "b'b\\n'"))
MORE = ("out", "b''.join(b'%07d\\n' % i for i in range(200_000))")  # 1.6 MB


def a_e_b(port, *more, **fields) -> Pieces:
    """`a`, then `E\\n` on the other output, then `b\\n`: each printed, and `E\\n` logged, before the next. In Docker's log `E\\n` lies
    before `ab\\n` (ARCHITECTURE.md › An attachment on Docker), so a count of both together leaves out another byte there than here."""
    p = Pieces(port, *A_E_B, *more, **fields)
    p.print(2)
    assert until(lambda: "E" in port.ok("workload.log", name=p.name), 15), "the check itself: E is not logged"
    p.print()
    assert until(lambda: "ab" in port.ok("workload.log", name=p.name), 15), "the check itself: ab is not logged"
    return p


GOT_A = {"out": 1, "err": 0}  # what a client has that had `a` as it was printed, and went


def test_RTM_16_a_client_that_had_a_piece_of_a_line_gets_the_rest_after_more_than_a_MiB_of_further_output(port):
    """RTM-16: printed `a`, `E\\n` on the other output, `b\\n`, then 1.6 MB: attached from {"out": 1, "err": 0}: `E\\n`, and `b\\n` with
    what follows it."""
    p = a_e_b(port, MORE)
    p.print()
    s = port.stream("workload.attach", name=p.name, start=GOT_A)
    p.end()
    all_from(s, p, GOT_A, "after 1.6 MB more")


@pytest.mark.parametrize("ended", [False, True], ids=["running", "ended"])
def test_RTM_16_a_client_that_had_a_piece_of_a_line_gets_the_rest_once_what_was_kept_live_is_gone(port, ended):
    """RTM-16: printed `a`, `E\\n` on the other output, `b\\n`; the process that started the workload is gone (the broker was started
    again; without one, another process of the user's started it), while the workload runs, and after it ended: attached from
    {"out": 1, "err": 0}: exactly `E\\n` and `b\\n`."""
    p = a_e_b(port, elsewhere=True)
    if ended:
        p.end()
        assert until(p.ended, 30)
    port.backend.again()
    s = port.stream("workload.attach", name=p.name, start=GOT_A)
    if not ended:
        assert until(lambda: (s.bytes(), s.bytes("err")) == (b"b\n", b"E\n"), 15), f"RTM-16: {s.said} ({s.error})"
        p.end()
    all_from(s, p, GOT_A, "after a restart")
    assert (s.bytes(), s.bytes("err")) == (b"b\n", b"E\n"), s.said


def test_RTM_16_a_count_beyond_what_the_log_has_leaves_out_that_many_bytes_of_that_output_alone(port):
    """RTM-16 (ARCHITECTURE.md: a count beyond what the backend has kept is no error): the process that started the workload goes when
    `a` alone is printed, which is in no log yet; attached from {"out": 1, "err": 0}, and only then `E\\n` and `b\\n`: exactly those."""
    p = Pieces(port, *A_E_B, elsewhere=True)
    p.print()
    port.backend.again()
    s = port.stream("workload.attach", name=p.name, start=GOT_A)
    p.print(2)
    assert until(lambda: (s.bytes(), s.bytes("err")) == (b"b\n", b"E\n"), 15), f"RTM-16: {s.said} ({s.error})"
    p.end()
    all_from(s, p, GOT_A, "attached before the rest was printed")


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_a_piece_without_a_newline_printed_while_nobody_was_attached_does_not_wait_for_its_newline(port, terminal):
    """RTM-16 (ARCHITECTURE.md › An attachment on Docker): a prompt printed before anyone attached reaches the first attachment, and
    more of its line printed between two attachments the second, within 5 s, though no newline comes."""
    p = Pieces(port, ("out", "b'name> '"), ("out", "b'again> '"), terminal=terminal)
    p.print()
    first = port.stream("workload.attach", name=p.name)
    assert until(lambda: first.bytes() == b"name> ", PROMPT), f"RTM-16: before anyone attached: {first.said} ({first.error})"
    first.close()
    assert first.over.wait(10)
    p.print()
    start = {"out": len(b"name> ")}
    second = port.stream("workload.attach", name=p.name, start=start)
    assert until(lambda: second.bytes() == b"again> ", PROMPT), f"RTM-16: between two attachments: {second.said} ({second.error})"
    p.end()
    all_from(second, p, start, "between two attachments")


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_a_prompt_comes_at_once_again_after_a_restart_once_a_newline_was_printed(port, terminal):
    """RTM-16 (ARCHITECTURE.md's table; the 5 s are its, not RTM-16's): the process that started the workload goes while a prompt waits
    for its newline. That prompt may be held back until then, and is neither lost nor doubled; once lines were printed, a new prompt
    comes within 5 s. (Two lines, the second once the first has come: that the backend looked again before the first, nobody outside
    it can tell.) On pipes, the other output has a piece of a line of its own meanwhile."""
    other = "out" if terminal else "err"
    p = Pieces(port, ("out", "b'name> '"), (other, "b'half '"), ("out", "b'one\\n'"), ("out", "b'two\\n'"), ("out", "b'more> '"),
               (other, "b'whole\\n'"), terminal=terminal, elsewhere=True)
    p.print(2)
    port.backend.again()
    s = port.stream("workload.attach", name=p.name)
    for line in ("one", "two"):
        p.print()
        assert until(lambda: s.bytes() == p.printed("out"), 15), f"RTM-16: {line}: {s.bytes()!r}, not {p.printed('out')!r} ({s.error})"
    p.print()
    assert until(lambda: s.bytes() == p.printed("out"), PROMPT), f"RTM-16: no prompt after {PROMPT} s: {s.bytes()!r} ({s.error})"
    p.print()
    p.end()
    all_from(s, p, {}, "after a restart")


BUSY = """import os, time
i = 0
while not os.path.exists("/tmp/quiet"):
    os.write(1, b"%06d\\n" % i)
    i += 1
    time.sleep(0.002)
os.write(1, b"more> ")
while not os.path.exists("/tmp/end"):
    time.sleep(0.01)
"""


def test_RTM_16_a_prompt_comes_after_a_restart_though_lines_were_printed_all_the_while(port):
    """RTM-16 (ARCHITECTURE.md's table: 5 s again from the first newline on): the process that started the workload goes, and an
    attachment is made, while the workload prints a line every few ms; then it stops at a prompt: that comes within 5 s, and every
    line before it once."""
    name = port.run("busy", args=["-c", BUSY], elsewhere=True)
    port.backend.again()
    s = port.stream("workload.attach", name=name)
    assert until(lambda: s.bytes().count(b"\n") > 100, 15, 0.02), f"RTM-16: {len(s.bytes())} bytes ({s.error})"
    port.sh(name, "touch /tmp/quiet")
    assert until(lambda: s.bytes().endswith(b"more> "), PROMPT), f"RTM-16: no prompt after {PROMPT} s: …{s.bytes()[-30:]!r} ({s.error})"
    port.sh(name, "touch /tmp/end")
    assert s.over.wait(20) and s.said[-1] == {"exit": 0}, f"RTM-16: {s.said[-1:]} ({s.error})"
    got = s.bytes()
    want = b"".join(b"%06d\n" % i for i in range(got.count(b"\n"))) + b"more> "
    assert got == want, f"RTM-16: {len(got)} bytes, not {len(want)}, the first other one at {differs(got, want)}"


ENDS = """import os, sys, time
os.write(1, b"its last line\\nand words")
while not os.path.exists("/tmp/at"):
    time.sleep(0.01)
time.sleep(max(0, float(open("/tmp/at").read()) - time.time()))
"""


def test_RTM_16_a_workload_that_ends_just_as_it_is_attached_to_gives_all_it_printed(port):
    """RTM-16: workloads whose starter is gone, each attached to at another moment about its end, from a little before to 90 ms
    after: each attachment has all its workload printed, and its exit status. (On a real Docker no
    moment is sure to fall between the backend's look at the workload and at its output: what goes wrong there alone, this may miss.)"""
    names = [port.run(f"ends-{n}", args=["-c", ENDS], elsewhere=True) for n in range(6)]
    port.backend.again()
    for n, name in enumerate(names):
        end = time.time() + 0.4
        port.sh(name, f"echo {end} >/tmp/new && mv /tmp/new /tmp/at")
        time.sleep(max(0, end + n / 50 - 0.01 - time.time()))  # the moment this one is attached to
        s = port.stream("workload.attach", name=name)
        assert s.over.wait(20) and s.said and s.said[-1] == {"exit": 0}, f"RTM-16: {n}: {s.said[-1:]} ({s.error})"
        assert s.bytes() == b"its last line\nand words", f"RTM-16: attached to {n * 20 - 10} ms after its end: {s.said}"


PROMPT = 5  # seconds within which what a workload prints reaches whoever is attached, on a busy machine too: one that waits for a line's end never shows it

PROMPTS = """import sys
def say(text):
    sys.stdout.write(text)
    sys.stdout.flush()
say("ready\\n")
sys.stdin.readline()
say("name> ")
name = sys.stdin.readline().strip()
say("hello " + name + "> ")
sys.stdin.readline()
say("\\nend\\n")
sys.exit(4)
"""


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_a_prompt_without_a_lines_end_comes_at_once_and_no_byte_of_it_twice_or_never(port, terminal):
    """RTM-16: a program that prints a prompt, no line's end after it, and waits for input: whoever is attached has it within
    5 s, each time. Three attach while the first prompt's line has no end yet: from its first byte on, from within it, from byte 0:
    once the program has ended each has had exactly what was printed from its byte on, as an attachment made afterwards gives it.
    (How soon those three have that first prompt itself is not asked: it was printed before they came.)"""
    name = port.run("prompts", args=["-c", PROMPTS], input=True, terminal=terminal)
    first = port.stream("workload.attach", name=name)
    assert until(lambda: lines(first) == ["ready"], 30), f"{first.said} ({first.error})"
    first.send(**{"in": b"go\n"})
    assert until(lambda: first.bytes().endswith(b"name> "), PROMPT), f"RTM-16: no prompt after {PROMPT} s: {first.bytes()!r} ({first.error})"
    reached = len(first.bytes())
    starts = (reached, reached - 3, 0)
    late = [port.stream("workload.attach", name=name, start={"out": start}) for start in starts]
    first.send(**{"in": b"Ann\n"})
    assert until(lambda: first.bytes().endswith(b"hello Ann> "), PROMPT), f"RTM-16: no second prompt after {PROMPT} s: {first.bytes()!r} ({first.error})"
    first.send(**{"in": b"on\n"})
    assert first.over.wait(20) and first.said[-1] == {"exit": 4}, f"RTM-16: {first.said[-1:]} ({first.error})"
    after = port.stream("workload.attach", name=name)
    assert after.over.wait(20), after.error
    every = after.bytes()
    if not terminal:  # which echoes what it was sent, too
        assert every == b"ready\nname> hello Ann> \nend\n", f"RTM-16: {every!r}"
    assert first.bytes() == every, f"RTM-16: attached from the start: {first.bytes()!r}, not {every!r}"
    for start, s in zip(starts, late):
        assert s.over.wait(20) and s.said[-1] == {"exit": 4}, f"RTM-16: from byte {start}: {s.said[-1:]} ({s.error})"
        assert s.bytes() == every[start:], f"RTM-16: attached from byte {start}, in a line without its end: {s.bytes()!r}, not {every[start:]!r}"


@pytest.mark.parametrize("terminal", [False, True], ids=["pipes", "terminal"])
def test_RTM_16_attaching_while_a_workload_prints_loses_and_doubles_nothing(port, terminal):
    """RTM-16: a workload that prints small pieces for 6 s, most without a line's end: attached six times meanwhile, from byte 0
    and from the byte the last had reached, as a service that comes back does: each has had exactly what was printed from its byte on."""
    name = port.run("streams", terminal=terminal, args=["-c", "import sys, time\nfor i in range(1500):\n    sys.stdout.write('%05d' % i + ('\\n' if i % 7 == 0 else ' '))\n"
                                                              "    sys.stdout.flush()\n    time.sleep(0.004)\nprint('end')"])
    made = []
    for n in range(6):
        start = 0 if n % 2 == 0 else len(made[-1][1].bytes())  # made[-1]: one from byte 0
        made.append((start, port.stream("workload.attach", name=name, start={"out": start})))
        until(lambda s=made[-1][1]: s.bytes(), 5, 0.02)
        time.sleep(0.2)
    assert not made[0][1].over.is_set(), "the check itself: it had ended before the last attached"
    want = " ".join(f"{i:05d}" for i in range(1500)).split(" ")
    for start, s in made:
        assert s.over.wait(30) and s.said[-1] == {"exit": 0}, f"RTM-16: from byte {start}: {s.said[-1:]} ({s.error})"
    every = made[0][1].bytes()
    assert every.split() == [w.encode() for w in want] + [b"end"], f"RTM-16: from byte 0: {len(every)} bytes, of {len(want)} pieces {len(every.split()) - 1}"
    for start, s in made[1:]:
        got = s.bytes()
        assert got == every[start:], f"RTM-16: from byte {start}: {len(got)} bytes, not {len(every) - start}; the first other one at {differs(got, every[start:])}"


def test_RTM_16_RTM_03_an_attachment_takes_no_end_of_input(port):
    """RTM-16, RTM-03 (ARCHITECTURE.md › No end of input): `eof` is nothing an attachment can be sent: `refused`, naming it, and the
    workload's input is open still, for this attachment and for the next."""
    name = talking(port)
    first = port.stream("workload.attach", name=name)
    try:
        first.send(eof=True)
    except Exception as e:  # noqa: BLE001 - which it is, the assertions say
        err = running.refusal(e, "workload.attach's send")
        assert err["kind"] == "refused" and "eof" in err["message"], f"RTM-03: {err}"
    else:
        raise AssertionError("RTM-16: an attachment took `eof`")
    if first.over.is_set():  # whether a refused message ends the attachment is not said: its workload goes on in any case
        first = port.stream("workload.attach", name=name)
    first.send(**{"in": b"on\n"})
    assert until(lambda: "1 on" in lines(first), 15), f"RTM-16: its input was closed: {first.said} ({first.error})"
    first.close()
    second = port.stream("workload.attach", name=name)
    second.send(**{"in": b"again\n"})
    assert until(lambda: "2 again" in lines(second), 15), f"RTM-16: {second.said} ({second.error})"
    assert "end of input" not in lines(second)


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


# --- RTM-20: removing images -------------------------------------------------------------------------------------------

@pytest.fixture
def built(port):
    """`built(what, runs=False)`: an image as the sandbox's run builds its own (INST-136), one that a workload can be of with `runs`: its ID. Gone after the test."""
    made = []

    def go(what: str, runs: bool = False, ours: bool = True) -> str:
        name = port.named(what)
        recipe = f"FROM {port.backend.image if runs else 'scratch'}\nLABEL of-the-test={port.mark}-{what}\n"
        if ours:
            assert port.ok("image.build", name=name, recipe=recipe, labels={"claude-sandbox.inputs": "d1"})["exit"] == 0
        else:
            docker("build", "--quiet", "--tag", name, "-", input=recipe)
        made.append(docker("image", "inspect", "--format", "{{.Id}}", name).strip())
        return made[-1]
    yield go
    for cid in docker("ps", "--all", "--quiet", "--filter", f"label=claude-sandbox.contract={port.mark}", check=False).split():
        docker("rm", "--force", cid, check=False)
    for image in made:
        docker("rmi", "--force", image, check=False)


def is_there(image: str) -> bool:
    return bool(docker("image", "inspect", "--format", "{{.Id}}", image, check=False).strip())


def removal(said) -> tuple[list, dict]:
    """image.remove's answer, {removed, kept}: the IDs removed, and {id: reason} of those kept."""
    assert isinstance(said, dict) and set(said) == {"removed", "kept"}, f"RTM-20: {said}"
    assert all(set(k) == {"id", "reason"} and isinstance(k["reason"], str) and k["reason"].strip() for k in said["kept"]), f"RTM-20: {said['kept']}"
    kept = {k["id"]: k["reason"] for k in said["kept"]}
    assert len(kept) == len(said["kept"]), f"RTM-20: one image twice: {said['kept']}"
    return said["removed"], kept


def test_RTM_20_each_image_is_removed_by_itself_and_one_that_stays_is_answered_with_the_backends_reason(port, built):
    """RTM-20: of images asked for together, first two that Docker keeps, as an ended and a running workload are of them, then one that is free, one that was removed before and one more that is free: the free ones are removed and answered so; the two are there still and in `kept`, each with Docker's own message, which
    names the container; the one that was not there is in neither."""
    used = {state: built(state, runs=True) for state in ("ended", "running")}
    for state, image in used.items():
        port.run(state, image=image, command="sleep", args=["600" if state == "running" else "0"])
    assert until(lambda: port.ok("workload.inspect", name=port.named("ended"))["state"] == "ended", 20)
    one, absent, two = built("one"), built("absent"), built("two")
    docker("rmi", absent)
    removed, kept = removal(port.ok("image.remove", ids=[*used.values(), one, absent, two]))
    assert sorted(removed) == sorted([one, two]) and not is_there(one) and not is_there(two), f"RTM-20: removed {removed}, not {[one, two]}"
    assert set(kept) == set(used.values()) and all(map(is_there, used.values())), f"RTM-20: kept {kept}, not {used}"
    for state, image in used.items():
        container = port.ok("workload.inspect", name=port.named(state))["id"]
        assert "conflict" in kept[image] and container[:12] in kept[image], f"RTM-20: not Docker's reason why the image of the {state} workload stays: {kept[image]!r}"


def test_RTM_20_where_every_image_is_kept_or_gone_that_is_no_error(port, built):
    """RTM-20, RTM-04: asked for one image that a workload is of, by the first 12 digits of its ID: an answer and no error, `removed` empty, and `kept` with the ID as it was given; asked for one that is not there: both empty."""
    image = built("used", runs=True)
    port.run("used", image=image, command="sleep", args=["600"])
    short = image.removeprefix("sha256:")[:12]
    removed, kept = removal(port.ok("image.remove", ids=[short]))
    assert removed == [] and set(kept) == {short} and is_there(image), f"RTM-20: {removed}, {kept}"
    absent = built("absent")
    docker("rmi", absent)
    assert removal(port.ok("image.remove", ids=[absent])) == ([], {}), "RTM-20: an image that was not there"


def test_RTM_20_an_image_that_is_not_the_sandboxs_stays_and_is_answered_with_a_reason(port, built):
    """RTM-20, INST-136: an image that the user built by hand is not the port's to remove: it is there still, and in `kept` with a reason; the sandbox's own beside it is removed."""
    theirs, ours = built("by-hand", ours=False), built("ours")
    removed, kept = removal(port.ok("image.remove", ids=[theirs, ours]))
    assert removed == [ours] and set(kept) == {theirs} and is_there(theirs), f"RTM-20: {removed}, {kept}"


def test_RTM_01_inspect_answers_a_running_workload_with_no_exit_and_its_networks(port):
    """RTM-01: {id, name, image, state, exit, started, labels, networks, mounts}: `exit` none
    while it runs, its networks by the port's names, its mounts the places in it."""
    net, vol = port.network("net"), port.volume("vol")
    name = port.serve("one", net, mounts=[mounted(vol, "/data")])
    said = port.ok("workload.inspect", name=name)
    assert set(said) == {"id", "name", "image", "state", "exit", "started", "labels", "networks", "mounts"}, sorted(said)
    assert (said["name"], said["state"], said["exit"], said["mounts"]) == (name, "running", None, ["/data"]), said
    assert set(said["networks"]) == {net} and re.fullmatch(r"\d+(\.\d+){3}", said["networks"][net]), said["networks"]


OF_THE_HOST = {"a port of the host's": ({"ports": [{"port": 8000, "host_ip": "127.0.0.1"}]}, "ports"), "no port, but the field": ({"ports": []}, "ports"),
               "a directory of the host's": ({"mounts": [{"source": {"host_path": "/etc"}, "target": "/m", "readonly": True}]}, "mounts"),
               "a path in a volume's place": ({"mounts": [{"source": {"volume": "/etc"}, "target": "/m"}]}, "mounts")}


@pytest.mark.parametrize("what", OF_THE_HOST)
def test_RTM_19_a_workload_that_names_a_path_or_a_port_of_the_host_is_refused_by_the_field_and_none_is_started(port, what):
    """RTM-19, RTM-03: asked of the port itself, as a service asks it, not a run's code: `refused`, naming the field, and there is no such workload after it."""
    fields, named = OF_THE_HOST[what]
    name = port.named("of-the-host")
    port.made.append(("workload.remove", name))  # where it is started all the same
    err = port.error("workload.run", name=name, image=port.backend.image, labels=port.labels, command="python3", args=["/peer.py", "serve", "x", "8000"], **fields)
    assert err["kind"] == "refused" and named in err["message"], f"RTM-19: {what}: {err}"
    assert port.error("workload.inspect", name=name)["kind"] == "not_found", f"RTM-19: refused, and it is there: {what}"


def test_RTM_04_a_network_or_a_workload_that_is_not_there_is_not_found(port):
    """RTM-04, SEC-106: connecting to a network that is not there, a workload that is not there, or starting one on such a network."""
    net = port.network("net")
    one = port.serve("one")
    for fields in ({"network": port.named("none"), "name": one}, {"network": net, "name": port.named("none")}):
        assert port.error("network.connect", **fields)["kind"] == "not_found", fields
    err = port.error("workload.run", name=port.named("two"), image=port.backend.image, labels=port.labels, networks=[{"name": port.named("none")}])
    assert err["kind"] == "not_found", err
    assert [w["name"] for w in port.ok("workload.list", labels=port.labels)] == [one], "RTM-04: a workload was left"
