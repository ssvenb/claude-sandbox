"""plugins/virtualization: Docker under Sysbox and the host's KVM, what the build and the boot get."""
import os

import pytest
from support.harness import REPO, load, stage


def test_virtualization_off_builds_in_neither(sb):
    run = sb.plugin("virtualization").ok()
    assert run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "0"} and run.spec == []


def test_virtualization_tells_the_agent_about_kvm_only_with_it_on(sb):
    assert "KVM is available" not in stage(sb, "virtualization").prompt
    assert "KVM is available" in stage(sb, "virtualization", VIRTUALIZATION_KVM="1").prompt


def test_virtualization_is_the_projects_setting(sb):
    """Docker and KVM are what the project needs: its file says, not a role."""
    sb.docker(runtimes="sysbox-runc")
    path = sb.config({"plugins": {"virtualization": {"enabled": True, "docker": True}}})
    assert __import__("json").loads(path.read_text())["plugins"]["virtualization"] == {"enabled": True, "docker": True}
    assert sb.plugin("virtualization").ok().env == {"VIRTUALIZATION_DOCKER": "1"}


def test_virtualization_docker_runs_the_sandbox_under_sysbox_without_the_host_socket(sb):
    sb.docker(runtimes="io.containerd.runc.v2 runc sysbox-runc")
    run = sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").ok()
    assert run.spec == ["env:VIRTUALIZATION_DOCKER=1", "feature:sysbox"]  # never the host's socket
    assert run.builds == {"VIRTUALIZATION_DOCKER": "1", "VIRTUALIZATION_KVM": "0"} and run.env == {"VIRTUALIZATION_DOCKER": "1"}


@pytest.mark.parametrize("fails", [False, True])
def test_virtualization_docker_needs_sysbox(sb, fails):
    sb.docker(runtimes="io.containerd.runc.v2 runc", info_fails=fails)
    sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").dies("needs the Sysbox runtime")


def test_virtualization_docker_off_asks_nothing_of_the_host(sb):
    sb.stub("docker", "exit 1")  # no Sysbox, and it does not matter
    assert "feature:sysbox" not in sb.plugin("virtualization", VIRTUALIZATION_DOCKER="0").ok().spec


@pytest.mark.skipif(not os.path.exists("/dev/kvm"), reason="no /dev/kvm on this host")
def test_virtualization_kvm_passes_the_device(sb):
    run = sb.plugin("virtualization", VIRTUALIZATION_KVM="1").ok()
    assert "feature:kvm" in run.spec and run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "1"}
    assert run.env["KVM_DEVICE_GID"] == str(os.stat("/dev/kvm").st_gid)


@pytest.mark.skipif(os.path.exists("/dev/kvm"), reason="this host has /dev/kvm")
def test_virtualization_kvm_needs_the_device(sb):
    sb.plugin("virtualization", VIRTUALIZATION_KVM="1").dies("/dev/kvm not found")


def test_virtualization_kvm_off_passes_no_device(sb):
    run = sb.plugin("virtualization").ok()
    assert "feature:kvm" not in run.spec and "KVM_DEVICE_GID" not in run.env


# --- plugin.py's start, with a device of its own (/dev/kvm or not, on any host) -------------------

virtualization = load("plugins/virtualization/plugin.py")


class Run:
    """A stand-in for the run's context: what start() hands the sandbox and the build, in order."""

    def __init__(self, info=None, **env):
        self.env, self.spec, self.builds, self._info = env, [], {}, info

    def pass_build_arg(self, name, value):
        self.builds[name] = value

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def runtime(self, op):
        assert op == "runtime.info"
        if isinstance(self._info, Exception):
            raise self._info
        return self._info

    def die(self, message):
        raise RuntimeError(message)


def test_kvm_hands_over_a_character_device_and_its_group(monkeypatch):
    monkeypatch.setattr(virtualization, "KVM", "/dev/null")  # a character device every host has
    run = Run(VIRTUALIZATION_KVM="1")
    virtualization.start(run)
    assert run.spec == ["env:VIRTUALIZATION_KVM=1", "feature:kvm", f"env:KVM_DEVICE_GID={os.stat('/dev/null').st_gid}"]
    assert run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "1"}


@pytest.mark.parametrize("device", ["none", "file"])
def test_kvm_refuses_what_is_not_a_character_device(monkeypatch, tmp_path, device):
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(virtualization, "KVM", str(tmp_path / device))
    with pytest.raises(RuntimeError, match="not found — virtualisation off in firmware"):
        virtualization.start(Run(VIRTUALIZATION_KVM="1"))


@pytest.mark.parametrize("info, ok", [({"nested_containers": True}, True), ({"nested_containers": False}, False),
                                      (RuntimeError("no Docker"), False)])
def test_docker_needs_the_host_to_list_sysbox(info, ok):
    run = Run(info, VIRTUALIZATION_DOCKER="1")
    if ok:
        virtualization.start(run)
        assert run.spec == ["env:VIRTUALIZATION_DOCKER=1", "feature:sysbox"]
    else:
        with pytest.raises(RuntimeError, match="needs the Sysbox runtime"):
            virtualization.start(run)


def test_a_switch_set_but_not_1_is_off():
    run = Run(VIRTUALIZATION_DOCKER="", VIRTUALIZATION_KVM="0")
    virtualization.start(run)
    assert run.spec == [] and run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "0"}


@pytest.mark.parametrize("ip, dnsmasq, starts", [(0, 0, True), (1, 0, False), (0, 2, False)])
def test_a_resolver_that_does_not_start_is_warned_of_once_and_the_daemon_started_all_the_same(sb, ip, dnsmasq, starts):
    """VIRT-10, VIRT-11: with it, the daemon hands its containers its address; without it, it has them as it would."""
    log = sb.tmp / "dockerd.log"
    script = (REPO / "plugins/virtualization/root-init.sh").read_text()
    script = script.replace(">/var/log/dockerd.log", f">{log}").replace("[ -x /usr/bin/dockerd ]", "true")
    (sb.tmp / "root-init.sh").write_text(script)
    sb.stub("ip", f"echo ip says why; exit {ip}\n")
    sb.stub("dnsmasq", f"echo dnsmasq says why >&2; exit {dnsmasq}\n")
    sb.stub("dockerd", f'echo "$*" >"{sb.tmp}/dockerd.argv"\nexec sleep 3\n')
    sb.stub("docker", f'[ -s "{sb.tmp}/dockerd.argv" ] || [ -e "{sb.tmp}/dockerd.argv" ]\n')
    run = sb.sh(f'. {sb.tmp}/root-init.sh\necho "the boot goes on"', VIRTUALIZATION_DOCKER="1").ok()
    assert run.out.splitlines()[-1] == "the boot goes on"
    warned = [line for line in run.err.splitlines() if line.strip()]
    assert len(warned) == (0 if starts else 1), run.err
    assert starts or "may not resolve the names the sandbox resolves" in warned[0]
    argv = (sb.tmp / "dockerd.argv").read_text().split()
    assert argv == (["--dns", "192.0.2.53", "--dns-opt", "timeout:5"] if starts else [])
