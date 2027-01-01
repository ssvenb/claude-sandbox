"""The VMs of several runs beside each other, and how they end, in runs on the services' stack (kvm_host.py), as far as it goes without KVM: REQUIREMENTS.md › Plugins › virtualization: VIRT-16, VIRT-20, VIRT-25, VIRT-29, VIRT-30, VIRT-32, VIRT-37 to VIRT-41; LOG-45. The host's /dev/kvm opens and is no KVM, so QEMU ends as it starts, and a VM
is "coming up" while its image is streamed slowly. What a run and one such VM have: test_stack_kvm.py, whose fixtures these are; VMs that boot: test_stack_kvm_vm.py.

Not here: the sandbox service being away as the session ends (VIRT-37: SBX-15's own tests)."""
import re
import shlex

from acceptance.stack_host import STATE, kept
from real.acceptance.stack.kvm_host import agent, asked, background, broker, coming_up, kvm, logged, released, settings, state, status, url, vms, volume, why
from real.acceptance.stack.test_stack_kvm import host, stack, started  # noqa: F401  the fixtures


def test_VIRT_25_VIRT_16_the_hosts_limit_holds_for_all_runs_as_each_began(stack):  # noqa: F811
    """VIRT-25, VIRT-16, VIRT-41, VIRT-29: with `hostVms` 2 and two runs' VMs coming up, a third run's `kvm up --image` exits 3 and says that the limit of 2 is reached and that it may be run again later, before its image is asked for, also once the setting was made 5, which is not that run's; a run that starts with 5 has a VM. Once one of the first two runs has closed, the third has a place, and nothing
    that the plugin keeps names the VM of the closed one."""
    a, b, c = started(stack), started(stack), started(stack)
    coming_up(stack, a), coming_up(stack, b)
    where = url(stack, "slow", "good.qcow2")
    try:
        settings(stack.h, hostVms=5)
        said = kvm(stack, c, f"up --image {where}")
        assert said.status == 3 and re.search("limit", said.said, re.I) and re.search(r"\b2\b", said.said) and re.search("again|later", said.said, re.I), f"VIRT-25: {said.status}: {said.said}"
        its = status(stack, c)["host"]
        assert (its["vms"], its["hostVms"]) == (2, 2), f"VIRT-29, VIRT-16: {its}"
        assert not [x for x in asked(stack) if x["path"] in where] and not vms(stack, c), "VIRT-25: the image was asked for, or a VM's container started"
        coming_up(stack, started(stack))
    finally:
        settings(stack.h)
    stack.h.runs.end()
    a, b, c = started(stack), started(stack), started(stack)
    coming_up(stack, a), coming_up(stack, b)
    assert kvm(stack, c, "up").status == 3, "the check itself: there is a place"
    a.stop()
    a.over()
    assert stack.until(lambda: not vms(stack, a), 60)
    up = {}

    def has_a_place():
        up["it"] = background(stack, c, f"up --image {url(stack, 'slow', 'good.qcow2')}")
        return stack.until(lambda: vms(stack, c) or up["it"].status() is not None, 60) and vms(stack, c)
    assert stack.until(has_a_place, 60, 2), f"VIRT-41: a run that has closed counts still: {up['it'].said()}"
    kept_of_it = stack.run(f"find {kept(STATE)}/plugin-data -path '*virtualization*' -path '*vms*' -path '*{a.run}*'; grep -rlaF {a.run} {kept(STATE)}/plugin-data | grep -a virtualization | grep -a vms").said.split()
    assert not kept_of_it, f"VIRT-41: {kept_of_it}"


def test_VIRT_25_of_runs_that_ask_at_the_same_moment_no_more_than_the_limit_get_a_vm(stack):  # noqa: F811
    """VIRT-25: five runs ask at once, three times, with a limit of 2: at no moment are there more than two VMs' containers, and each `kvm up` that got none exits 3, which all five may. Once nobody has a VM, one that asks alone gets one."""
    runs = [started(stack) for _ in range(5)]
    for turn in range(3):
        ups = {s.run: background(stack, s, f"up --image {url(stack, 'slow', 'good.qcow2')}") for s in runs}
        most, end = 0, 0
        while end < 30:
            there = len(vms(stack))
            most = max(most, there)
            refused = [up for up in ups.values() if up.status() is not None]
            if len(refused) + there >= len(runs):
                break
            end += 1
        assert most <= 2, f"VIRT-25: turn {turn}: {most} VMs at once"
        assert {up.status() for up in ups.values() if up.status() is not None} <= {3}, f"VIRT-25: {[(up.status(), up.said()) for up in ups.values()]}"
        for s in runs:
            assert kvm(stack, s, "down").status == 0
    coming_up(stack, runs[0])


# --- a VM's end -----------------------------------------------------------------------------------------------------------------------------------------------

def of_qemu(said: str) -> None:
    """VIRT-39: that QEMU ended, its exit status, 1, and what it says on its standard error of a device that is no KVM."""
    assert re.search(r"qemu\b[^\n]*\b(ended|exited)", said, re.I) and re.search(r"(status|exit\w*)\D{0,12}1\b", said, re.I) and "failed to initialize kvm" in said and "Traceback" not in said, f"VIRT-39: {said}"


def test_VIRT_39_VIRT_20_LOG_45_a_qemu_that_fails_is_the_runs_vm_no_more_and_status_says_how_it_ended(stack):  # noqa: F811
    """VIRT-39, VIRT-29, LOG-45: QEMU ends as it starts, the device being no KVM: `kvm up` exits 1 and says that QEMU ended, with its exit status and its error, no VM is the run's within 10 s, and `kvm status` keeps when it ended and the same; so does each of two `kvm up` that wait for one VM, an image of the agent's; the next `kvm up` starts a new one, in a container of its own. The broker's log has a line of each start and each end, with the run's ID, that the image was the
    project's, or the agent's, and why it ended."""
    s = started(stack)
    since = stack.sh("date +%s.%N").strip()
    for _ in range(2):
        up = kvm(stack, s, "up")
        assert up.status == 1, f"VIRT-39: {up.status}: {up.said}"
        of_qemu(up.said)
        assert stack.until(lambda: not vms(stack, s) and state(stack, s) is None, 10), f"VIRT-39: {status(stack, s)}"
    of_qemu(why(stack, s))
    of = '{{.Actor.ID}} {{index .Actor.Attributes "claude-sandbox.run"}}'
    made = stack.sh(f"docker events --since {since} --until \"$(date +%s.%N)\" --filter event=start --format {shlex.quote(of)}").splitlines()
    assert len({line.split()[0] for line in made if line.split()[1:] and line.split()[1].startswith(s.run)}) == 2, f"VIRT-39: {made}"
    lines = [line for line in logged(stack, s) if "project" in line]
    assert len(lines) == 4 and all(" INFO " in line for line in lines) and ["QEMU" in line for line in lines] == [False, True] * 2, f"LOG-45: not one info line of each start and each end: {logged(stack, s)}"
    up, _, where = coming_up(stack, s)
    waits = background(stack, s, "up")
    assert not stack.until(lambda: waits.status() is not None, 5), f"VIRT-24: {waits.said()}"
    released(stack, where)
    for one in (up, waits):
        assert one.ends(120) == 1, f"VIRT-39: {one.said()}"
        of_qemu(one.said())

    def of_the_agents() -> list[str]:
        return [line for line in logged(stack, s) if "agent" in line and "project" not in line and " INFO " in line]
    assert stack.until(lambda: len(of_the_agents()) >= 2, 10) and ["QEMU" in line for line in of_the_agents()] == [False, True], f"LOG-45: of the agent's image: {logged(stack, s)}"


def test_VIRT_37_the_sessions_end_takes_the_vms_container_along_within_10_s(stack):  # noqa: F811
    """VIRT-37, SBX-14, VIRT-40: two runs with a VM coming up are stopped, the KVM broker of one killed just before: within 10 s of its end neither has a VM's container; once the run is deleted for good, nothing of the disk is left."""
    for killed in (False, True):
        s = started(stack)
        coming_up(stack, s)
        if killed:
            stack.docker("kill", broker(stack, s))
        s.stop()
        s.over()
        assert stack.until(lambda: not vms(stack, s), 10, 0.2), f"VIRT-37: the broker {'killed' if killed else 'as it was'}: {[v['Name'] for v in vms(stack, s)]}"
        stack.h.runs.end()
        assert stack.until(lambda: not volume(stack, s, 1), 60), f"VIRT-40, SBX-37: {volume(stack, s, 1)}"


def test_VIRT_38_VIRT_30_VIRT_32_a_kvm_broker_that_ends_takes_its_vm_along_and_frees_its_place(stack):  # noqa: F811
    """VIRT-38, VIRT-30, VIRT-32: with two VMs of a limit of 2 coming up the KVM broker of one run is killed, the run going on: its VM's container has ended within 30 s, and within 60 s a third run has the place. In the run without a broker `kvm status` exits 1 with the address and what brings another, and `ssh kvm` fails and says that the broker does not answer."""
    a, b, c = started(stack), started(stack), started(stack)
    coming_up(stack, a), coming_up(stack, b)
    assert kvm(stack, c, "up").status == 3, "the check itself: there is a place"
    stack.docker("kill", broker(stack, a))
    killed = float(stack.sh("date +%s"))
    assert stack.until(lambda: not vms(stack, a), 30, 0.5), "VIRT-38: the VM's container goes on"
    assert stack.until(lambda: kvm(stack, c, "up").status != 3, 60 - (float(stack.sh("date +%s")) - killed), 1), "VIRT-38: its VM counts still"
    assert a.get()["exit"] is None, "the check itself: the run is over"
    said = kvm(stack, a, "status")
    assert said.status == 1 and re.search(r"\bvirtualization:\d+\b", said.said) and "session" in said.said, f"VIRT-30: {said.status}: {said.said}"
    said = agent(stack, a, "ssh kvm true")
    assert said.status != 0 and "broker" in said.said and "answer" in said.said, f"VIRT-32: {said.status}: {said.said}"


def test_VIRT_32_ssh_kvm_without_a_vm_says_to_run_kvm_up(stack):  # noqa: F811
    """VIRT-32: with no VM, and with one that is coming up: `ssh kvm` fails and says so, for no VM with `kvm up`."""
    s = started(stack)
    said = agent(stack, s, "ssh kvm true")
    assert said.status != 0 and "kvm up" in said.said, f"VIRT-32: {said.status}: {said.said}"
    coming_up(stack, s)
    said = agent(stack, s, "ssh kvm true", timeout=90)
    assert said.status != 0 and re.search("coming up|not up|no VM", said.said, re.I), f"VIRT-32: {said.status}: {said.said}"


def test_VIRT_40_what_a_killed_vm_left_goes_as_the_next_one_starts(stack):  # noqa: F811
    """VIRT-40: the VM's container is killed as its image is streamed, which leaves the image in the volume: as the next VM of the run starts, that is removed first."""
    s = started(stack)
    up, c, _ = coming_up(stack, s)
    stack.docker("kill", c["Name"].lstrip("/"))
    assert up.ends(60) == 1, f"VIRT-27: {up.said()}"
    coming_up(stack, s)
    size = sum(int(stack.sh(f"stat -c %s {shlex.quote(f)}")) for f in volume(stack, s, 1024))
    whole = int(stack.sh("stat -c %s /root/images/good.qcow2"))
    assert size < whole, f"VIRT-40: beside the half of {whole} bytes there is more: {volume(stack, s, 1024)}, {size} bytes"
