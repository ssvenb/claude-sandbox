"""SVC-68, RTM-06: `tests/unit/test_architecture.py` fails on code that breaks the layers' rules
(ARCHITECTURE.md, rules 7, 8, 10, 28 and 36), naming the file and what it uses, and on host code that
reaches past the runtime port, naming the file and the line.

Read through the check itself, as test_service_files.py reads SVC-51: a copy of this checkout
(architecture.py) with stand-ins, and the check run on it. Two copies, made once for the module:
- BREAKING: every stand-in below with its breaking line;
- BENIGN: the same stand-ins with a harmless one in its place (same files, same line numbers), and what
  RTM-06 does not check: a comment, a docstring and test code that name all of it.
The check passes on BENIGN, so what it fails on in BREAKING is those lines."""
from __future__ import annotations

import pytest

from acceptance import architecture as arch

HARMLESS = "target.exists()"

# SVC-68: {id: (the stand-in's file, its breaking line, what the check must name it uses)}
LAYERS = {
    # layer 5 uses layer 4 alone
    "driver-interface-uses-a-service": ("src/interfaces/driver/host/stand_in_a.py", "from services.poll.host import daemon", "services/poll"),
    "driver-interface-uses-the-wire": ("src/interfaces/driver/host/stand_in_b.py", "from services.interface import wire", "services/interface"),
    "driver-interface-uses-the-runtime-port": ("src/interfaces/driver/host/stand_in_c.py", "from orchestration.host import runtime", "orchestration"),
    "driver-interface-names-a-services-file": ("src/interfaces/driver/host/stand_in_d.py", 'print("src/services/sandbox/host/sandbox.py")', "services/sandbox"),
    # a service uses no other, and nothing above it
    "service-uses-another": ("src/services/poll/host/stand_in_a.py", "from services.sandbox.host import spec", "services/sandbox"),
    "service-uses-the-service-client": ("src/services/poll/host/stand_in_b.py", "from interfaces.service.host import client", "interfaces/service"),
    "service-uses-the-plugin-interface": ("src/services/credentials/host/stand_in.py", "from interfaces.plugin.host import api", "interfaces/plugin"),
    "service-uses-the-broker": ("src/services/sandbox/host/stand_in.py", "import sandbox_api", "broker"),
    # the service client uses layer 3 alone
    "service-client-uses-the-driver-interface": ("src/interfaces/service/host/stand_in.py", "from interfaces.driver.host import runs", "interfaces/driver"),
    # layer 2 uses layer 1 alone
    "runtime-port-uses-a-service": ("src/orchestration/host/stand_in.py", "from services.interface import wire", "services/interface"),
    # a driver uses the driver interface alone
    "driver-uses-a-service": ("drivers/web/infra/stand_in_a.py", "from services.sandbox.host import daemon", "services/sandbox"),
    "driver-uses-the-service-client": ("drivers/web/infra/stand_in_b.py", "from interfaces.service.host import client", "interfaces/service"),
    "driver-uses-the-plugin-interface": ("drivers/orchestrator/stand_in.py", "from interfaces.plugin.host import api", "interfaces/plugin"),
    # a plugin or an agent uses its interface and what that may use
    "plugin-uses-a-service": ("plugins/svc68-a/host/reach.py", "from services.sandbox.host import docker", "services/sandbox"),
    "plugin-uses-the-driver-interface": ("plugins/svc68-b/host/reach.py", "from interfaces.driver.host import sessions", "interfaces/driver"),
    "plugin-uses-another-plugin": ("plugins/svc68-c/host/reach.py", 'print("plugins/github/plugin.py")', "plugins/github"),
    "agent-uses-a-service": ("agents/svc68-agent/host/reach.py", "from services.credentials.host import daemon", "services/credentials"),
}

# RTM-06: {id: (the stand-in's file, its breaking line)}
PAST_THE_PORT = {
    # host code outside layer 3 that uses the port
    "plugin-uses-the-port": ("plugins/rtm06-a/host/reach.py", "from orchestration.host import runtime"),
    "driver-interface-uses-the-port": ("src/interfaces/driver/host/stand_in_e.py", "import orchestration.host"),
    # host code outside the Docker adapter and layer 1 that uses the broker
    "service-beside-the-port-uses-the-broker": ("src/services/agent/host/stand_in.py", "import sandbox_api"),
    "layer-2-beside-the-adapter-uses-the-broker": ("src/orchestration/host/stand_in_b.py", "import sandbox_api"),
    # the broker's own names for what the port names otherwise
    "service-names-sandbox.create": ("src/services/sandbox/host/stand_in_b.py", 'print("sandbox.create")'),
    "plugin-names-sandbox.inspect": ("plugins/rtm06-b/host/reach.py", 'print("sandbox.inspect")'),
    "agent-names-sandbox.exec": ("agents/rtm06-agent/host/reach.py", 'print("sandbox.exec")'),
    "driver-interface-names-host.info": ("src/interfaces/driver/host/stand_in_f.py", 'print("host.info")'),
    # the docker command
    "plugin-starts-docker": ("plugins/rtm06-c/host/reach.py", 'subprocess.run(["docker", "ps"], check=False)'),
    "plugin-starts-docker-by-path": ("plugins/rtm06-d/host/reach.py", 'subprocess.Popen(["/usr/bin/docker", "ps"]).wait()'),
    "service-starts-docker-in-a-shell": ("src/services/sandbox/host/stand_in_c.py", 'os.system("docker ps")'),
    "driver-execs-docker": ("drivers/web/infra/stand_in_c.py", 'os.execvp("docker", ["docker", "ps"])'),
}

# What RTM-06 does not check: comments, docstrings, test code; and the broker's names the port shares.
UNCHECKED = '''"""Asks for `sandbox.create`, as `docker run` does (host.info too)."""


def main():
    """sandbox.exec, or: docker exec."""
    # sandbox.create, then docker start
    return "image.list", "image.build", "image.remove"
'''
TEST_CODE = '''import subprocess


def test_x():
    subprocess.run(["docker", "ps"], check=False)
    assert "sandbox.create"
'''


assert not set(LAYERS) & set(PAST_THE_PORT)


def build(root, breaking: bool) -> dict[str, arch.Placed]:
    """The stand-ins in the copy at `root`: {id: where its line is}."""
    placed = {}
    for key, (rel, line, *_) in {**LAYERS, **PAST_THE_PORT}.items():
        kind, name, *_ = rel.split("/")
        if kind == "plugins":
            arch.plugin(root, name, "pass")
        elif kind == "agents":
            arch.agent(root, name, "pass")
        placed[key] = arch.module(root, rel, line if breaking else HARMLESS)
    arch.module(root, "plugins/rtm06-unchecked/host/reach.py", "pass")
    arch.plugin(root, "rtm06-unchecked", "pass")
    arch.write(root / "plugins/rtm06-unchecked/host/reach.py", UNCHECKED)
    arch.write(root / "plugins/rtm06-unchecked/tests/unit/test_reach.py", TEST_CODE)
    return placed


@pytest.fixture(scope="module")
def benign(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("benign"))
    build(root, breaking=False)
    return arch.run_check(root)


@pytest.fixture(scope="module")
def breaking(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("breaking"))
    return build(root, breaking=True), arch.run_check(root)


def test_SVC_68_RTM_06_the_check_passes_on_code_that_breaks_no_rule_and_on_what_it_does_not_check(benign):
    """SVC-68, RTM-06: the stand-ins without their lines, and comments, docstrings and test code naming the
    broker's operations and docker, pass the check."""
    assert benign.code == 0, benign.out[-6000:]


@pytest.mark.parametrize("key", LAYERS)
def test_SVC_68_code_that_uses_a_layer_it_may_not_fails_the_check_naming_the_file_and_what_it_uses(key, breaking):
    """SVC-68: a layer that uses one neither its own nor the one below it, a service another service or a layer
    above it, a driver anything but the driver interface, a plugin or an agent more than its interface and
    what that may use: the check fails, one line of it naming the file and what it uses."""
    rel, line, used = LAYERS[key]
    _, verdict = breaking
    assert verdict.code != 0, f"SVC-68: the check passes, though {rel} has `{line}`"
    assert [said for said in verdict.out.splitlines() if rel in said and used in said.replace(rel, "")], \
        f"SVC-68: no line of the check names {rel} and {used}:\n" + "\n".join(s for s in verdict.out.splitlines() if rel in s)[-3000:]


@pytest.mark.parametrize("key", PAST_THE_PORT)
def test_RTM_06_host_code_that_reaches_past_the_port_fails_the_check_naming_the_file_and_the_line(key, breaking):
    """RTM-06: host code outside layer 3 that uses the port; outside its Docker adapter and layer 1 that uses
    the broker, names one of the broker's operations the port calls otherwise, or starts `docker`: the
    check fails, naming the file and the line."""
    placed, verdict = breaking
    where = placed[key]
    assert verdict.code != 0, f"RTM-06: the check passes, though {where.path}:{where.line} has `{PAST_THE_PORT[key][1]}`"
    assert verdict.names(where.path, where.line), (
        f"RTM-06: the check does not name {where.path}:{where.line} (`{PAST_THE_PORT[key][1]}`):\n"
        + "\n".join(s for s in verdict.out.splitlines() if where.path in s)[-3000:])
