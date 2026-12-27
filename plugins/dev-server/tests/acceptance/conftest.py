"""Fixtures of these acceptance tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine."""
import re
import shlex
import sys
import time

import pytest

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401

ADDRESS = "198.18.7.9"  # the demo's on its outbound network, in the tests' stand-in Docker

# The tests' stand-in for `docker`, whose word on a container (`inspect`) says too which networks it is on and what its address there is, as Docker's does.
ON_NETWORKS = r'''
import json, subprocess, sys
stub, address, args = sys.argv[1], sys.argv[2], sys.argv[3:]
done = subprocess.run([sys.executable, stub, *args], stdout=subprocess.PIPE)
if args[0] != "inspect" or "--format" in args or done.returncode:
    sys.stdout.buffer.write(done.stdout)
    sys.exit(done.returncode)
found = json.loads(done.stdout)
for c in found:
    on = ((c.get("create") or {}).get("HostConfig") or {}).get("NetworkMode")
    if on not in (None, "", "none"):
        mine = address if c["Name"].startswith("/sandbox-demo-") else "198.18.7.8"
        c.setdefault("NetworkSettings", {})["Networks"] = {on: {"IPAddress": mine}}
print(json.dumps(found))
'''


@pytest.fixture
def docker(sb):
    """Docker with the run's own container (sandbox-abc123) running; it publishes a port where it is asked to, and gives a demo's container ADDRESS on its network."""
    fake = sb.docker()
    [stub] = re.findall(r'"([^"]+fake_docker\.py)"', (sb.bin / "docker").read_text())
    program = sb.tmp / "docker-on-networks.py"
    program.write_text(ON_NETWORKS)
    sb.stub("docker", f'exec {shlex.join([sys.executable, str(program), stub, ADDRESS])} "$@"\n')
    fake.running("sandbox-abc123")
    return fake


def until(done, what, seconds=20):
    for _ in range(int(seconds * 10)):
        if done():
            return
        time.sleep(0.1)
    raise AssertionError(f"{what} never happened")


def published(created: dict) -> dict:
    """What a container's definition publishes on the host."""
    host = created["HostConfig"]
    return {k: v for k, v in {"PortBindings": host.get("PortBindings"), "PublishAllPorts": host.get("PublishAllPorts")}.items() if v} | (
        {"NetworkMode": "host"} if host.get("NetworkMode") == "host" else {})
