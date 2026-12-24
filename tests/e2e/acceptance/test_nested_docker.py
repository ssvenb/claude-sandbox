"""Acceptance tests of what the real image has to have for stage 4 (REQUIREMENTS.md): VIRT-10, names inside a container of the sandbox's own
Docker daemon, and SVC-86, a Python that speaks the services' wire. The image is booted as the sandbox's run boots it, its agent
stage a sleep, on a network of its own whose resolver is a loopback address, as every network of the sandbox's has it (127.0.0.11).

There is no Sysbox on CI's runners: the sandbox runs `--privileged` in its place, with a volume of its own at /var/lib/docker, which Sysbox
gives it. That is what Sysbox changes here; the resolver and the daemon are the image's.

CI's image job runs them: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT."""
import os
import secrets
import subprocess
import time

import pytest

from acceptance import real_docker

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
SETUP = "/usr/local/lib/sandbox/orchestration/container/agent-setup.sh"
ENTRYPOINT = "/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"


def docker(*args, **how) -> str:
    return real_docker.docker(*args, **how)


@pytest.fixture(scope="module")
def nested():
    """The sandbox, its own Docker daemon up, beside a container named `neighbour` on its network: `nested(*command)`
    runs one in it."""
    mark = secrets.token_hex(3)
    net, sandbox, neighbour = f"vt-{mark}", f"vt-{mark}-sandbox", f"vt-{mark}-neighbour"
    held = real_docker.Range()
    env = {"ENABLED_PLUGINS": "virtualization", "VIRTUALIZATION_DOCKER": "1", "RUN_ID": "abc123", "RUN_DATE": "20260102", "RESUME": "0",
           "AGENT": os.environ.get("SANDBOX_E2E_AGENT", "claude")}
    boot = f"printf '#!/bin/sh\\necho BOOTED\\nexec sleep 900\\n' >{SETUP} && chmod 755 {SETUP} && exec {ENTRYPOINT}"
    try:
        docker("network", "create", "--subnet", held.first(28), net)
        docker("run", "--detach", "--name", neighbour, "--network", net, "--network-alias", "neighbour", real_docker.image(),
               "python3", "/peer.py", "serve", "neighbour", "8000")
        docker("run", "--detach", "--privileged", "--name", sandbox, "--network", net, "--volume", "/var/lib/docker",
               *(a for k, v in env.items() for a in ("--env", f"{k}={v}")), "--entrypoint", "sh", BASE, "-c", boot)
        end = time.monotonic() + 120
        while "BOOTED" not in (said := docker("logs", sandbox)) and time.monotonic() < end:
            time.sleep(1)
        assert "BOOTED" in said, f"the sandbox did not boot:\n{said}"
        assert "nameserver 127." in docker("exec", sandbox, "cat", "/etc/resolv.conf"), "the check itself: its resolver is no loopback address"
        assert docker("exec", sandbox, "docker", "info", "--format", "{{.ServerVersion}}").strip(), f"VIRT-02: its Docker daemon does not answer:\n{said}"
        kept = subprocess.Popen(["docker", "save", real_docker.IMAGE], stdout=subprocess.PIPE)
        subprocess.run(["docker", "exec", "--interactive", sandbox, "docker", "load"], stdin=kept.stdout, check=True, capture_output=True, timeout=300)
        yield lambda *command: docker("exec", sandbox, *command, check=False)
    finally:
        docker("rm", "--force", "--volumes", sandbox, neighbour, check=False)
        docker("network", "rm", net, check=False)
        held.release()


INNER = ("docker", "run", "--rm")


@pytest.mark.parametrize("network", ["the default bridge", "a network of the agent's own"])
def test_VIRT_10_a_container_of_the_sandboxs_own_docker_resolves_what_the_sandbox_resolves(nested, network):
    """VIRT-10: the sandbox reaches its neighbour by name, which only the resolver of its own network knows, at a
    loopback address of the sandbox's; so does a container its own Docker daemon starts, on Docker's default bridge
    and on a network the agent made; and a name of the internet as well."""
    more = ()
    if network != "the default bridge":
        nested("docker", "network", "create", "agents-own")
        more = ("--network", "agents-own")
    resolve = ("python3", "-c", "import socket, sys; print(*(socket.gethostbyname(n) for n in sys.argv[1:]))")
    want = nested(*resolve, "neighbour").strip()
    assert want, "the check itself: the sandbox does not resolve its neighbour"
    assert nested(*INNER, *more, real_docker.IMAGE, *resolve, "neighbour").strip() == want, f"VIRT-10: not resolved on {network}"
    assert nested(*INNER, *more, real_docker.IMAGE, "python3", "/peer.py", "connect", "neighbour", "8000").strip() == "reached neighbour"
    assert nested(*INNER, *more, real_docker.IMAGE, *resolve, "github.com").strip(), f"VIRT-10: a name of the internet is not resolved on {network}"


def test_SVC_86_the_image_holds_a_python_that_speaks_the_services_wire():
    """SVC-86: the image's python3 is 3.13 or later, and its ssl has TLS 1.3 with external pre-shared keys."""
    said = docker("run", "--rm", "--entrypoint", "python3", BASE, "-I", "-c",
                  "import ssl, sys; print(sys.version_info[:2] >= (3, 13), ssl.HAS_PSK, ssl.HAS_TLSv1_3)")
    assert said.split() == ["True", "True", "True"], f"SVC-86: {said}"
