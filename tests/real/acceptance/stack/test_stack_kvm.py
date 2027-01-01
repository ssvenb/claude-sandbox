"""The KVM broker of the virtualization plugin, in runs on the services' stack (kvm_host.py), as far as it goes without KVM: REQUIREMENTS.md › Plugins › virtualization: VIRT-05, VIRT-07, VIRT-09, VIRT-12 to VIRT-19, VIRT-21, VIRT-23, VIRT-24, VIRT-26 to VIRT-29, VIRT-40; › The sandbox service: SBX-13;
› The runs' networks: NET-03; SECURITY.md: SEC-148 to SEC-153, SEC-155. All of it is real but the device: the host's /dev/kvm opens and is no KVM, so QEMU ends as it starts, and a VM is "coming up" while its image is streamed slowly. Several runs, and how a VM ends: test_stack_kvm_runs.py; VMs that boot: test_stack_kvm_vm.py.

Not here: an image that is not whole after 30 minutes (VIRT-27), one that takes more than 30 s of CPU time or 2 GiB to be looked at (SEC-153; lab/060 did it with a stand-in for qemu-img)."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import STATE, UID, Up, answering, kept
from real.acceptance.stack import kvm_host
from real.acceptance.stack.kvm_host import MARK, Rules, addresses, agent, asked, background, broker, coming_up, kvm, mounts, project, released, settings, shared, small, state, status, url, vm, vms, volume
from real.acceptance.stack.stack_runs import container, ended, names, token_of
from real.acceptance.stack.test_stack_runs import everywhere, members

PROJECT = "vms"
IMAGE = "claude-sandbox-kvm"
BUILT = 900  # seconds a run may take whose start builds the VM's image


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = kvm_host.made(kvm=False)
    try:
        settings(h)
        project(h, PROJECT, **small(h))
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up and a device that opens; after the test no session of its is left."""
    up = Up(host)
    if host.installed.status == 0:
        assert not (why := kvm_host.device(host, "opens")), why
    yield up
    if up.looked and host.installed.status == 0:
        answering(host)
        host.runs.end()


def started(stack, name: str = PROJECT):
    return stack.h.runs.start(project=name).up(BUILT)


def stopped(stack, name: str, within: float = BUILT) -> str:
    """What a run says that is stopped before it has an agent."""
    s = stack.h.runs.start(project=name)
    assert s.over(within)["exit"] not in (0, None), "the run was not stopped"
    said = s.said()
    assert "the agent runs" not in said, f"the agent was started: {said[-2500:]}"
    assert stack.until(lambda: not left(stack, s), 90), f"SBX-33, SBX-38: there is left {left(stack, s)}"
    return said


def left(stack, s) -> list[str]:
    return [*ended(stack, s), *(n for n in names(stack) if n.startswith(f"claude-sandbox-plugin-{s.id}-")), *(c["Name"] for c in vms(stack, s))]


# --- a run that does not start ----------------------------------------------------------------------------------------------------------------

def test_VIRT_13_a_device_that_the_vms_container_cannot_open_stops_the_run_naming_it_its_group_and_the_reason(host):
    """VIRT-13: the host has /dev/kvm, but whoever is not root may not open it, a member of its group neither: the run is stopped with a message that names /dev/kvm, its group's ID and the system's reason. The first test of the file: a sandbox under Sysbox has such a device only until another is asked for."""
    up = Up(host)
    assert up.installed.status == 0
    if why := kvm_host.device(host, "denied"):
        pytest.skip(why)
    said = stopped(up, PROJECT)
    assert "/dev/kvm" in said and re.search(rf"\b{kvm_host.device_group(host)}\b", said) and re.search("permission denied|operation not permitted", said, re.I), f"VIRT-13: {said[-2500:]}"


def test_VIRT_14_a_docker_broker_of_before_SEC_148_stops_the_run_naming_install_host(stack):
    """VIRT-14: the VM's container forwards packets, as one that an earlier Docker broker makes: the run is stopped with a message that names `sudo ./install-host.sh`."""
    with Rules(stack.h, "forwards"):
        said = stopped(stack, PROJECT)
    assert "sudo ./install-host.sh" in said, f"VIRT-14: {said[-2500:]}"


@pytest.mark.parametrize("rule", ["exits", "silent"])
def test_VIRT_15_a_kvm_broker_that_ends_or_serves_nobody_stops_the_run_with_its_last_20_lines(stack, rule):
    """VIRT-15: the broker's program prints 30 lines and exits, or goes on and serves nobody for 30 s: the run is stopped, and its message holds the last 20 of the lines, not the one before them."""
    with Rules(stack.h, rule):
        said = stopped(stack, PROJECT)
    shown = [int(n) for n in dict.fromkeys(re.findall(r"line (?:<|\\u003c|&lt;)(\d+)", said))]
    assert shown == list(range(11, 31)), f"VIRT-15: of the broker's 30 lines it shows {shown}: {said[-2500:]}"


# The one that nobody has is an image that no build of this host has had: one that Docker has by its SHA-256 already needs no fetch, and can be built.
WRONG = {"nobody has it": (lambda h: {"image": url(h, "gone", "blank.qcow2"), "imageSha256": h.sums["blank.qcow2"]}, r"404|not found"),
         "another SHA-256": (lambda h: {"image": url(h, "image", "good.qcow2"), "imageSha256": "0" * 64}, r"sha-?256|checksum|digest"),
         "no SHA-256": (lambda h: {"image": url(h, "image", "good.qcow2")}, r"imageSha256"),
         "a backing file": (lambda h: {"image": url(h, "image", "backing.qcow2"), "imageSha256": h.sums["backing.qcow2"]}, r"backing"),
         "larger than its disk": (lambda h: {"image": url(h, "image", "virtual.qcow2"), "imageSha256": h.sums["virtual.qcow2"]}, r"diskGb|virtual size")}


@pytest.mark.parametrize("why", WRONG)
def test_VIRT_18_SEC_153_a_projects_image_that_cannot_be_had_stops_the_run_naming_the_cause(stack, why):
    """VIRT-18, SEC-153: the project's image is not at its URL, has another SHA-256 than `imageSha256`, has none set for it, names a backing file, or has a virtual size over `diskGb`: the run is stopped with a message that names that cause."""
    its, named = WRONG[why]
    project(stack.h, "wrong", diskGb=2, imageGb=1, **its(stack.h))
    said = stopped(stack, "wrong")
    assert re.search(named, re.sub(r"[\w-]+\.qcow2", "", said), re.I), f"VIRT-18: {why}: {said[-2500:]}"


# --- what a run has -----------------------------------------------------------------------------------------------------------------------------

def test_VIRT_05_VIRT_12_VIRT_17_a_run_has_one_broker_and_no_device_and_the_image_was_built_before(stack):
    """VIRT-12, VIRT-05, VIRT-17, SEC-155: a run with `kvm` on has one KVM broker in a container of its own, and before `kvm up` no container with the device; the agent's container has no device of the host's and no feature of one, and the broker's none either; the image `claude-sandbox-kvm` was there before the agent's container, and holds QEMU. A second run of
    the project builds none."""
    s = started(stack)
    its, a = container(stack, broker(stack, s)), container(stack, s.agent)
    assert its["State"]["Running"] and not vms(stack), f"VIRT-12: {its['State']}, {[c['Name'] for c in vms(stack)]}"
    for c in (its, a):
        assert not c["HostConfig"]["Devices"] and not c["HostConfig"]["Privileged"] and not c["HostConfig"]["GroupAdd"], f"VIRT-05: {c['Name']}: {c['HostConfig']['Devices']}, {c['HostConfig']['GroupAdd']}"
    assert agent(stack, s, "ls /dev/kvm").status != 0, "VIRT-05: the agent's container has /dev/kvm"

    def built():
        return json.loads(stack.sh(f"docker image inspect $(docker images --quiet --no-trunc --filter 'reference={IMAGE}*' | sort -u)"))
    images = built()
    assert images and all(stack.sh(f"date -d {i['Created']} +%s.%N") < stack.sh(f"date -d {a['Created']} +%s.%N") for i in images), f"VIRT-17: {[i['Created'] for i in images]}, the agent's container {a['Created']}"
    assert stack.run(f"docker run --rm --entrypoint sh {images[0]['Id']} -c 'command -v qemu-system-x86_64 || ls /usr/bin/qemu-system-*'").status == 0, "VIRT-07, VIRT-17: there is no QEMU in it"
    more = started(stack)
    assert broker(stack, more) != broker(stack, s) and {i["Id"] for i in built()} == {i["Id"] for i in images}, "VIRT-17: the image was built again"


def test_VIRT_09_the_agent_is_briefed_on_its_vm_by_the_runs_settings(stack):
    """VIRT-09, VIRT-16, VIRT-36: the briefing says how the VM is started and reached, its CPUs, memory and disk as this run's settings have them, how it boots an image of the agent's and what that has to have, that KVM is neither in the sandbox nor in the VM, when the VM ends and what prevents it, and that the host's VMs are limited."""
    s = started(stack)
    said = agent(stack, s, "cat /tmp/prompt").said
    for what in ("kvm up", "ssh kvm", "scp", "rsync -e ssh", "kvm down", "--image", "qcow2", "BIOS", "cloud-init", "SSH server", "/dev/kvm", "nohup", "tmux"):
        assert what.lower() in said.lower(), f"VIRT-09: it says nothing of `{what}`: {said}"
    for what, its in (("CPUs", r"\b2 (v?CPUs?)\b"), ("memory", r"\b2 Gi?B\b"), ("the disk", r"\b2 Gi?B\b[^.]*disk|disk[^.]*\b2 Gi?B\b"), ("idleMinutes", r"\b5 minutes\b"), ("the limit", r"\blimit")):
        assert re.search(its, said, re.I), f"VIRT-09: it does not say {what}: {said}"


# --- a VM that is coming up ------------------------------------------------------------------------------------------------------------------------

def test_SEC_149_SEC_150_SEC_148_NET_03_the_vms_container_has_the_device_a_volume_and_nothing_else(stack):
    """SEC-149, SEC-150, SEC-148, NET-03, SBX-13: while a VM is coming up its container runs as the user's uid with the group of the host's /dev/kvm, has no capability and none to be had, that device alone, one mount, which it writes to, and no token; it is on two networks, one that leads nowhere with the KVM broker's container alone, and its way
    out alone; it listens at its address on the first, and at no other but its loopback's; it forwards nothing."""
    s = started(stack)
    up, c, _ = coming_up(stack, s)
    how, group = c["HostConfig"], kvm_host.device_group(stack)
    assert c["Config"]["User"] == f"{UID}:{group}" and not how["Privileged"] and not how["GroupAdd"], f"SEC-149: {c['Config']['User']}, {how['GroupAdd']}"
    assert how["CapDrop"] == ["ALL"] and not how["CapAdd"] and any(o.startswith("no-new-privileges") and not o.endswith("false") for o in how["SecurityOpt"]), f"SEC-149: {how['CapDrop']}, {how['CapAdd']}, {how['SecurityOpt']}"
    assert [d["PathOnHost"] for d in how["Devices"]] == ["/dev/kvm"] and how["Runtime"] != "sysbox-runc", f"SEC-149: {how['Devices']}, {how['Runtime']}"
    assert len(mounts(c)) == 1 and mounts(c)[0]["RW"], f"SEC-149: {c['Mounts']}"
    name = c["Name"].lstrip("/")
    status = dict(line.split(":", 1) for line in stack.sh(f"docker exec {name} cat /proc/1/status").splitlines())
    assert {status[k].strip() for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")} == {"0" * 16} and status["NoNewPrivs"].strip() == "1", f"SEC-149: {status}"
    assert not token_of(json.dumps(c)) and not token_of(everywhere(stack, name)), "SEC-149: it has a token"
    its = broker(stack, s)
    inner = shared(stack, c, s)
    outer = set(addresses(c)) - {inner}
    assert members(stack, inner) == {name, its} and len(outer) == 1 and members(stack, *outer) == {name}, f"NET-03, SEC-149: {({n: members(stack, n) for n in addresses(c)})}"
    internal = {n: json.loads(stack.docker("network", "inspect", n))[0]["Internal"] for n in addresses(c)}
    assert internal == {inner: True, **dict.fromkeys(outer, False)}, f"NET-03, NET-04: {internal}"
    listens = {line.split()[3].rpartition(":")[0].strip("[]") for line in stack.sh(f"nsenter -t {c['State']['Pid']} -n ss --no-header --listening --tcp --numeric").splitlines()}
    at = addresses(c)[inner]
    assert at in listens and all(where == at or where.startswith("127.") or where == "::1" for where in listens), f"SEC-150: it listens at {listens}; the broker reaches it at {at}"
    flags = stack.sh(f"docker exec {name} sh -c 'cat /proc/sys/net/ipv4/ip_forward /proc/sys/net/ipv4/conf/all/rp_filter'").split()
    assert flags == ["0", "1"], f"SEC-148: {flags}"
    assert up.status() is None, f"the check itself: {up.said()}"


KNOCKS = r"""
import socket, sys
at, port = sys.argv[1], int(sys.argv[2])
for first in (b"\n", b"0" * 64 + b"\n", b'{"secret": "' + b"0" * 64 + b'"}\n', b'{"op": "down"}\n', b"\0" * 64):
    with socket.create_connection((at, port), 10) as s:
        s.settimeout(20)
        try:
            s.sendall(first)
            said = b""
            while part := s.recv(4096):
                said += part
        except ConnectionError:
            pass
        except TimeoutError:
            print("goes on after", first)
"""


def test_SEC_151_a_connection_that_does_not_bring_the_secret_first_is_ended_and_does_nothing(stack):
    """SEC-151: from the VM's container itself, from which the guest's connections come, whoever connects to the program there and brings another secret first, none, or a request, is disconnected; the VM goes on coming up."""
    s = started(stack)
    up, c, _ = coming_up(stack, s)
    at = addresses(c)[shared(stack, c, s)]
    enter = f"nsenter -t {c['State']['Pid']} -n"
    ports = {line.split()[3].rpartition(":")[2] for line in stack.sh(f"{enter} ss --no-header --listening --tcp --numeric").splitlines() if at in line.split()[3]}
    assert ports, "the check itself: it listens nowhere"
    for port in ports:
        said = stack.sh(f"{enter} python3 -I - {at} {port}", input=KNOCKS)
        assert not said, f"SEC-151: port {port}: {said}"
    assert up.status() is None and state(stack, s) == "coming up" and vm(stack, s)["Id"] == c["Id"], f"SEC-151: the VM is not coming up any more: {up.said()}"


def test_VIRT_21_SEC_155_the_agents_own_container_fetches_the_url_and_the_broker_keeps_nothing_of_it(stack):
    """VIRT-21, SEC-155, SEC-152: the image's URL is asked for once and from the agent's container alone; while the first half is with the VM's container, the KVM broker's has nothing of it in a file. Once it is whole `kvm up` prints the SHA-256 of what arrived. So it does with a file in the agent's container, and with that SHA-256 given."""
    s = started(stack)
    up, c, where = coming_up(stack, s)
    asks = [a["from"] for a in asked(stack) if a["path"] in where]
    assert len(asks) == 1 and asks[0] in addresses(container(stack, s.agent)).values(), f"SEC-155: {where} was asked for by {asks}; the agent is at {addresses(container(stack, s.agent))}, the broker at {addresses(container(stack, broker(stack, s)))}"
    pid = container(stack, broker(stack, s))["State"]["Pid"]
    found = stack.run(f"grep -rlsaF {MARK} /proc/{pid}/root/tmp /proc/{pid}/root/run /proc/{pid}/root/dev/shm; grep -rlaF {MARK} {kept(STATE)}/plugin-data").said.split()
    assert not found, f"SEC-155: the broker keeps the image in {found}"
    assert stack.run(f"grep -laF {MARK} {shlex.quote(volume(stack, s)[0])}").status == 0, "the check itself: the VM's container has not the first half"
    released(stack, where)
    up.ends(120)
    digest = stack.h.sums["good.qcow2"]
    assert digest in up.said(), f"VIRT-21: {up.said()}"
    fetched = agent(stack, s, f"python3 -c \"import urllib.request as u; u.urlretrieve('{url(stack, 'image', 'good.qcow2')}', '/tmp/own.qcow2')\"")
    assert fetched.status == 0, fetched.said
    said = kvm(stack, s, f"up --image /tmp/own.qcow2 --sha256 {digest}").said
    assert digest in said, f"VIRT-21: of a file: {said}"


def test_VIRT_23_while_an_image_is_streamed_kvm_up_says_so_every_30_s(stack):
    """VIRT-23: within 70 s of a slow stream `kvm up` has printed two lines or more that say that it streams the image, and for how many seconds, each at most 30 s after the one before."""
    s = started(stack)
    up, _, _ = coming_up(stack, s)
    stack.until(lambda: False, 70)
    lines = [line for line in up.said().splitlines() if re.search("stream|image", line, re.I) and re.search(r"\d+ ?s\b", line)]
    seconds = [int(re.search(r"(\d+) ?s\b", line)[1]) for line in lines]
    assert up.status() is None and len(seconds) >= 2, f"VIRT-23: {up.said()}"
    assert all(0 <= b - a <= 31 for a, b in zip([0, *seconds], seconds)), f"VIRT-23: said after {seconds} s"


def test_VIRT_24_VIRT_28_VIRT_29_there_is_one_vm_at_a_time_and_kvm_down_ends_one_that_comes_up(stack):
    """VIRT-24, VIRT-28, VIRT-29, VIRT-40: while a VM is coming up `kvm status` says so, with the seconds, and that there is one of the host's 2; `kvm up` with an image exits 1 and says to run `kvm down` first; without one it waits for the start under way. `kvm down` exits 0 within 30 s, the VM's container gone, both `kvm up` exit 1 and say that `kvm down` ended the start, nothing of the disk
    is left, and `kvm status` says that there is none, and that the last one ended by `kvm down`. With no VM `kvm down` exits 0."""
    s = started(stack)
    before = status(stack, s)
    assert before == {**before, "vm": None, "last": None} and before["host"] == {**before["host"], "vms": 0, "hostVms": 2}, f"VIRT-29: {before}"
    assert kvm(stack, s, "down").status == 0, "VIRT-28: with no VM"
    up, c, _ = coming_up(stack, s)
    said = status(stack, s)
    assert said["vm"]["state"] == "coming up" and (said["host"]["vms"], said["host"]["hostVms"]) == (1, 2), f"VIRT-29: {said}"
    assert stack.until(lambda: status(stack, s)["vm"]["seconds"] > said["vm"]["seconds"], 10), f"VIRT-29: the seconds do not grow: {said}"
    second = kvm(stack, s, f"up --image {url(stack, 'image', 'good.qcow2')}")
    assert second.status == 1 and "kvm down" in second.said, f"VIRT-24: {second.status}: {second.said}"
    waits = background(stack, s, "up")
    assert not stack.until(lambda: waits.status() is not None, 5) and [v["Id"] for v in vms(stack, s)] == [c["Id"]], f"VIRT-24: {waits.said()}"
    down = kvm(stack, s, "down", timeout=30)
    assert down.status == 0 and not vms(stack, s) and c["Name"].lstrip("/") not in names(stack), f"VIRT-28: {down.said}: {names(stack)}"
    for one in (up, waits):
        assert one.ends(30) == 1 and "kvm down" in one.said(), f"VIRT-24, VIRT-28: {one.status()}: {one.said()}"
    assert not volume(stack, s), f"VIRT-40: {volume(stack, s)}"
    assert state(stack, s) is None and "kvm down" in kvm_host.why(stack, s), f"VIRT-29: {status(stack, s)}"


# --- images that are refused ---------------------------------------------------------------------------------------------------------------------------

REFUSED = {"backing.qcow2": r"backing", "data-file.qcow2": r"data[ -]?file", "snapshot.qcow2": r"snapshot", "virtual.qcow2": r"virtual size|diskGb", "no-qcow2.img": r"qcow2", "large.qcow2": r"imageGb|larger|too large"}


def test_VIRT_26_SEC_152_SEC_153_an_image_that_a_check_refuses_is_removed_and_named(stack):
    """VIRT-26, SEC-152, SEC-153: an image with a backing file, with an external data file, with a snapshot, with a virtual size over `diskGb`, one that is no qcow2, one larger than `imageGb`, and one whose SHA-256 is not that of `--sha256`: `kvm up` exits 1 and names the check, nothing of the image is left, no VM is there, and the next image is taken."""
    s = started(stack)
    for name, named in {**REFUSED, "good.qcow2": r"sha-?256"}.items():
        more = f" --sha256 {'0' * 64}" if name == "good.qcow2" else ""
        up = background(stack, s, f"up --image {url(stack, 'image', name)}{more}")
        assert up.ends(120) == 1 and re.search(named, up.said().replace(name, ""), re.I), f"VIRT-26: {name}: {up.status()}: {up.said()}"
        assert stack.until(lambda: not vms(stack, s), 30) and state(stack, s) is None, f"VIRT-26: {name}: there is a VM"
        assert not volume(stack, s, 1024), f"VIRT-26: {name}: left: {volume(stack, s, 1024)}"
    coming_up(stack, s)  # whose image is found where the others were looked for


CUT_OFF = {"nobody has it": ("gone", 60, r"404|not found"), "it breaks off": ("cut", 60, r"\w"), "it brings no byte for 60 s": ("stall", 120, r"\b60 ?s|no byte|stall|timed? ?out")}


@pytest.mark.parametrize("why", CUT_OFF)
def test_VIRT_27_an_image_that_does_not_come_whole_starts_no_vm_and_leaves_nothing(stack, why):
    """VIRT-27: the image's URL answers 404, its connection breaks off half way, or brings nothing for 60 s: `kvm up` exits 1 with the cause, no VM is there, and nothing of the image."""
    how, within, named = CUT_OFF[why]
    s = started(stack)
    up = background(stack, s, f"up --image {url(stack, how, 'good.qcow2')}")
    assert up.ends(within) == 1 and re.search(named, up.said(), re.I) and "Traceback" not in up.said(), f"VIRT-27: {why}: {up.status()}: {up.said()}"
    assert stack.until(lambda: not vms(stack, s), 30) and state(stack, s) is None, f"VIRT-27: {why}: there is a VM"
    assert not volume(stack, s, 1024), f"VIRT-27: {why}: left: {volume(stack, s, 1024)}"


def test_VIRT_27_a_file_that_is_not_there_and_a_kvm_up_that_is_killed_start_no_vm(stack):
    """VIRT-27: `kvm up` with a file that nobody has exits 1 and names it; one that is killed before the image is whole leaves no VM, nothing of the image, and the run free to start another."""
    s = started(stack)
    done = kvm(stack, s, "up --image /tmp/nobody-has-it.qcow2")
    assert done.status == 1 and "nobody-has-it.qcow2" in done.said and "Traceback" not in done.said and not vms(stack, s), f"VIRT-27: {done.status}: {done.said}"
    up, _, _ = coming_up(stack, s)
    up.kill()
    assert stack.until(lambda: not vms(stack, s), 60) and state(stack, s) is None, "VIRT-27: the VM of a `kvm up` that was killed is there"
    assert not volume(stack, s, 1024), f"VIRT-27: left: {volume(stack, s, 1024)}"
    coming_up(stack, s)
