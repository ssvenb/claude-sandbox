"""The Docker broker publishes no port of a container's (REQUIREMENTS.md › Runtime port: RTM-19; ARCHITECTURE.md › The Docker broker: `ports` is gone from `sandbox.create`, `sandbox.inspect` and `sandbox.list`), for step 6 of part 4.4 of stage 4: asked on its socket, past the
runtime port and the sandbox service, over a real Docker."""
import json
import os

import pytest

from acceptance import real_docker


@pytest.mark.parametrize("ports", [[{"container": 8000, "host_ip": "127.0.0.1"}], [{"container": 8000, "host_ip": "0.0.0.0", "host_port": 18000}], []], ids=["one", "one that anybody reaches", "none"])
def test_RTM_19_the_broker_makes_no_container_that_names_ports(broker, ports):
    """RTM-19: a request for a container with the field `ports`, one that names none too: refused, naming the field, and no container is there."""
    name = broker.name("ports")
    said = broker.ask("sandbox.create", name=name, image=real_docker.image(), entrypoint="python3", command=["/peer.py", "serve", "x", "8000"], labels=broker.labels, ports=ports)
    assert said.get("refused") is True and "ports" in said["error"], f"RTM-19: {ports}: {said}"
    assert real_docker.container(name) is None, "RTM-19: refused, and it is there"


def test_RTM_19_the_broker_says_of_no_container_which_port_it_publishes(broker):
    """RTM-19: a container of the caller's that somebody published a port of by Docker itself: neither `sandbox.inspect` nor `sandbox.list` has a word of it."""
    name = broker.name("published")
    label = [x for k, v in {**broker.labels, "claude-sandbox.owner": str(os.getuid())}.items() for x in ("--label", f"{k}={v}")]
    real_docker.docker("run", "--detach", "--name", name, *label, "--publish", "127.0.0.1::8000", "--entrypoint", "python3", real_docker.image(), "/peer.py", "serve", "x", "8000")
    [bound] = real_docker.container(name)["NetworkSettings"]["Ports"]["8000/tcp"]
    its = broker.ok("sandbox.inspect", id=name)
    [listed] = [c for c in broker.ok("sandbox.list", labels=broker.labels) if c["name"] == name]
    for op, said in (("sandbox.inspect", its), ("sandbox.list", listed)):
        assert "ports" not in said and bound["HostPort"] not in json.dumps({k: v for k, v in said.items() if k not in ("id", "image", "started")}), f"RTM-19: {op}: {said}"
