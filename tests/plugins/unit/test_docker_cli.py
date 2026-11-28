"""plugins/docker-cli: the sandbox under Sysbox, without the host's socket."""
import pytest

# --- docker-cli, kvm, netbird: host devices and sockets ---------------------------

def test_docker_cli_runs_the_sandbox_under_sysbox_without_the_host_socket(sb):
    sb.stub("docker", "echo 'io.containerd.runc.v2 runc sysbox-runc '")
    run = sb.plugin("docker-cli").ok()
    assert run.args == ["--runtime=sysbox-runc"]


@pytest.mark.parametrize("docker", ["echo 'io.containerd.runc.v2 runc '", "exit 1"])
def test_docker_cli_needs_sysbox(sb, docker):
    sb.stub("docker", docker)
    sb.plugin("docker-cli").dies("needs the Sysbox runtime")
