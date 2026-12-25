"""Acceptance tests of REQUIREMENTS.md's Plugins › virtualization (VIRT-03, VIRT-06, VIRT-08, VIRT-09, VIRT-11):
its host stage (what it refuses, what it hands the sandbox) with the host's Docker a fake one
(tests/stubs/fake_docker.py), or a broker that says what its host has (acceptance/broker_stub.py), and its root and agent stages as the boot sources them, with dockerd,
docker, sleep and the account tools (getent, groupadd, usermod, id) stand-ins of the test's on PATH
and the daemon's log in the test's directory."""
import os

import pytest
from support.harness import REPO, stage

LOG = "/var/log/dockerd.log"


@pytest.fixture
def root_stage(sb):
    """`root_stage(**env)`: root-init.sh, sourced as the boot does, then a line of the boot after it;
    the daemon's output goes to the test's dockerd.log, not /var/log's."""
    def run(**env):
        script = (REPO / "plugins/virtualization/root-init.sh").read_text()
        script = script.replace(f">{LOG}", f">{sb.tmp}/dockerd.log").replace("[ -x /usr/bin/dockerd ]", "command -v dockerd >/dev/null")
        copy = sb.tmp / "root-init.sh"
        copy.write_text(script)
        return sb.sh(f'. {copy}\necho "the boot goes on"', **env)
    return run


# --- VIRT-03 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("runtimes, fails", [("io.containerd.runc.v2 runc", False), ("sysbox-runc", True)])
def test_VIRT_03_docker_without_sysbox_or_an_answer_stops_the_run(sb, runtimes, fails):
    """VIRT-03: docker on, the host's Docker lists no sysbox-runc, or does not answer: the run stops,
    saying Docker needs the Sysbox runtime."""
    sb.docker(runtimes=runtimes, info_fails=fails)
    sb.config({"plugins": {"virtualization": {"enabled": True, "docker": True}}})
    sb.plugin("virtualization").dies("Docker needs the Sysbox runtime")


def test_VIRT_03_docker_with_sysbox_goes_on(sb):
    """VIRT-03: the host's Docker lists sysbox-runc: the run goes on, the sandbox under Sysbox."""
    sb.docker(runtimes="runc sysbox-runc")
    sb.config({"plugins": {"virtualization": {"enabled": True, "docker": True}}})
    assert "sysbox" in sb.plugin("virtualization").ok().features


# --- VIRT-06 ---------------------------------------------------------------------------------------

def test_VIRT_06_kvm_without_the_device_by_the_runtimes_answer_stops_the_run_naming_it(sb, broker):
    """VIRT-06: kvm on, and the runtime port answers that the host has no character device /dev/kvm (RTM-05): the run stops, naming
    /dev/kvm, also where the machine its hooks run on has one."""
    broker(kvm=False)
    sb.config({"plugins": {"virtualization": {"enabled": True, "kvm": True}}})
    sb.plugin("virtualization").dies("/dev/kvm")


@pytest.mark.parametrize("group", [4242, 0], ids=["a-group", "root's-group"])
def test_VIRT_06_VIRT_09_kvm_with_the_device_by_the_runtimes_answer_passes_it_with_its_group(sb, broker, group):
    """VIRT-06, VIRT-09 (VIRT-05): the runtime port answers that the host has /dev/kvm, of the group 4242 (or 0, which is no `false`): passed through,
    with that group ID, also where the machine the hooks run on has no such device, or one of another group."""
    asked = broker(kvm=group)
    sb.config({"plugins": {"virtualization": {"enabled": True, "kvm": True}}})
    run = sb.plugin("virtualization").ok()
    assert "kvm" in run.features and run.env["KVM_DEVICE_GID"] == str(group), run.env
    assert "host.info" in asked.asked, "RTM-05: the runtime port was not asked"


def test_VIRT_06_a_runtime_that_does_not_answer_stops_a_run_with_kvm(sb):
    """VIRT-06 (its other side): kvm on, and the runtime port cannot say what its host has: the run does not go on as if there were a device."""
    sb.docker(info_fails=True)
    sb.config({"plugins": {"virtualization": {"enabled": True, "kvm": True}}})
    assert sb.plugin("virtualization").code != 0


# --- VIRT-08 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("dockerd", ["exit 1", "exec sleep-for-real 10"])
def test_VIRT_08_a_daemon_that_exits_or_does_not_answer_is_warned_of_and_the_boot_goes_on(sb, root_stage, dockerd):
    """VIRT-08: docker on, the sandbox's own daemon exits, or does not answer in 30 s: a warning naming
    /var/log/dockerd.log, and the boot goes on. (`sleep` is a stand-in that waits no time, so the
    30 s pass at once.)"""
    real_sleep = next(p for p in ("/bin/sleep", "/usr/bin/sleep") if os.path.exists(p))
    sb.stub("sleep-for-real", f'exec {real_sleep} "$@"\n')
    sb.stub("sleep", "exit 0\n")
    sb.stub("dockerd", dockerd + "\n")
    sb.stub("docker", "exit 1\n")  # no answer
    run = root_stage(VIRTUALIZATION_DOCKER="1")
    run.ok()
    assert LOG in run.err, run.err
    assert run.out.splitlines()[-1] == "the boot goes on"


def test_VIRT_08_a_daemon_that_answers_is_not_warned_of(sb, root_stage):
    """VIRT-08, VIRT-11: the daemon answers, and the resolver for its containers starts (`ip` and `dnsmasq` are
    stand-ins that succeed, as root's do in the sandbox): no warning, of the one or the other."""
    sb.stub("ip", "exit 0\n")
    sb.stub("dnsmasq", "exit 0\n")
    sb.stub("sleep", "exit 0\n")
    sb.stub("dockerd", "exec sleep-for-real 5\n")
    real_sleep = next(p for p in ("/bin/sleep", "/usr/bin/sleep") if os.path.exists(p))
    sb.stub("sleep-for-real", f'exec {real_sleep} "$@"\n')
    sb.stub("docker", "exit 0\n")
    run = root_stage(VIRTUALIZATION_DOCKER="1").ok()
    assert LOG not in run.err and "⚠️" not in run.err, run.err


# --- VIRT-11 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("fails", [{"ip": "exit 2"}, {"dnsmasq": "exit 2"}, {"dnsmasq": 'echo "dnsmasq: not found" >&2; exit 127'}],
                         ids=["ip fails", "dnsmasq fails", "dnsmasq is missing"])
def test_VIRT_11_a_resolver_that_does_not_start_is_warned_of_once_and_the_daemon_started_all_the_same(sb, root_stage, fails):
    """VIRT-11, VIRT-02: docker on, `ip` or `dnsmasq` fails, or the shell finds no dnsmasq (status 127): exactly one
    warning, that the containers of the sandbox's own Docker may not resolve the names the sandbox does; dockerd
    started, and answering; the boot goes on. (`docker` answers once dockerd was started, and not before.)"""
    real_sleep = next(p for p in ("/bin/sleep", "/usr/bin/sleep") if os.path.exists(p))
    started = sb.tmp / "dockerd-started"
    for tool in ("ip", "dnsmasq"):
        sb.stub(tool, fails.get(tool, "exit 0") + "\n")
    sb.stub("dockerd", f'echo started >>"{started}"\nexec {real_sleep} 5\n')
    sb.stub("docker", f'for i in $(seq 200); do [ ! -e "{started}" ] || exit 0; {real_sleep} 0.05; done\nexit 1\n')
    run = root_stage(VIRTUALIZATION_DOCKER="1").ok()
    warnings = [line for line in run.err.splitlines() if "⚠️" in line]
    assert len(warnings) == 1, f"VIRT-11: not one warning: {run.err}"
    said = warnings[0].lower()
    assert "containers" in said and "docker" in said and "names" in said, f"VIRT-11: it does not say what may not resolve: {warnings[0]}"
    assert started.read_text() == "started\n", "VIRT-11: dockerd was not started once"
    assert run.out.splitlines()[-1] == "the boot goes on", run.out + run.err


# --- VIRT-09 ---------------------------------------------------------------------------------------

@pytest.fixture
def accounts(sb):
    """Stand-ins for the account tools: no group of the gid yet, node in none; what groupadd and
    usermod were asked, a line each."""
    log = sb.tmp / "accounts.log"
    sb.stub("getent", "exit 2\n")
    sb.stub("id", "echo node\n")
    sb.stub("groupadd", f'echo "groupadd $*" >>{log}\n')
    sb.stub("usermod", f'echo "usermod $*" >>{log}\n')
    return log


def test_VIRT_09_the_agent_user_joins_a_group_of_the_devices_gid(sb, root_stage, accounts):
    """VIRT-09: kvm on, the device's group ID 4242 on the host: the agent user (node) becomes a member
    of a group of that ID, so it can open /dev/kvm."""
    root_stage(VIRTUALIZATION_KVM="1", KVM_DEVICE_GID="4242").ok()
    lines = accounts.read_text().splitlines()
    [made] = [line for line in lines if line.startswith("groupadd")]
    assert made.split()[1:3] == ["-g", "4242"]
    group = made.split()[-1]
    assert [line for line in lines if line.startswith("usermod")] == [f"usermod -aG {group} node"]


def test_VIRT_09_an_existing_group_of_the_gid_is_joined(sb, root_stage, accounts):
    """VIRT-09: the image has a group of that ID already (kvm): node joins it, none is made."""
    sb.stub("getent", 'echo "kvm:x:4242:"\n')
    root_stage(VIRTUALIZATION_KVM="1", KVM_DEVICE_GID="4242").ok()
    assert accounts.read_text().splitlines() == ["usermod -aG kvm node"]


def test_VIRT_09_the_agent_is_briefed_on_kvm_and_qemu(sb):
    """VIRT-09: kvm on: the briefing says KVM and QEMU are there; off, it says nothing of them."""
    on = stage(sb, "virtualization", VIRTUALIZATION_KVM="1").prompt
    assert "KVM" in on and "QEMU" in on
    assert "KVM" not in stage(sb, "virtualization").prompt
