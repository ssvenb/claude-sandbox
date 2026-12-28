"""What a real Docker makes of the container of a run's own process (sandbox_api.OWN_KINDS: SEC-107, SEC-110), without a broker, as this user's own docker: what a stand-in does not say. Through root's broker, with the runs' image and their
logs: tests/real/acceptance/stack/test_stack_broker.py."""
import json
import os
import secrets
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "src"))
from acceptance import real_docker  # noqa: E402
from orchestration.host import docker  # noqa: E402
from orchestration.host.docker import api  # noqa: E402

PROBE = """if True:
    import json, os
    def writes(at):
        try:
            with open(at + "/.probe", "w"):
                return True
        except OSError:
            return False
    flag = lambda f: open("/proc/sys/net/ipv4/" + f).read().strip()
    print(json.dumps({"writes": [at for at in ("/", "/tmp", "/new", "/new/place", "/run", "/home") if writes(at)], "there": os.listdir("/new/place"), "forward": flag("ip_forward"),
                      "filter": {n: flag("conf/" + n + "/rp_filter") for n in os.listdir("/proc/sys/net/ipv4/conf") if n.startswith("eth")}}))"""


@pytest.fixture
def local():
    """`.op` of LocalDocker, with a network range of the test's own; what the test makes, named with `.mark`, is gone after it."""
    real_docker.needed()
    held = real_docker.Range()
    found = docker.LocalDocker({**os.environ, api.RANGE_VARIABLE: held.cidr})
    found.mark = f"claude-sandbox-own-{secrets.token_hex(3)}"
    yield found
    for cid in real_docker.docker("ps", "--all", "--quiet", "--filter", f"name={found.mark}").split():
        real_docker.docker("rm", "--force", cid)
    for n in found.op("network.list", {}):
        if n["name"].startswith(found.mark):
            found.op("network.remove", {"network": n["name"]})
    held.release()


@pytest.mark.parametrize("kind", api.OWN_KINDS)
def test_SEC_110_SEC_107_it_writes_to_tmp_and_its_mounts_alone_and_filters_on_a_network_it_is_put_on_later(local, tmp_path, kind):
    """A mount's place that the image has not is made, though the root is read-only; and what it does with packets holds for a network it is connected to while it runs, as a run's are."""
    nets = [f"{local.mark}-{n}" for n in range(2)]
    for net in nets:
        local.op("network.create", {"name": net})
    (tmp_path / "mine").write_text("")
    cid = local.op("sandbox.create", {"name": local.mark, "image": real_docker.image(), "labels": {api.KIND: kind}, "user": f"{os.getuid()}:{os.getgid()}", "drop_capabilities": True, "init": True,
                                      "networks": [{"name": nets[0]}], "mounts": [{"source": str(tmp_path), "target": "/new/place"}], "entrypoint": "sleep", "command": ["600"]})["id"]
    local.op("sandbox.start", {"id": cid})
    assert (local.engine_socket(), cid) not in api.RECORDERS, "nobody attaches to it"
    local.op("network.connect", {"network": nets[1], "id": cid})
    done = json.loads(real_docker.docker("exec", cid, "python3", "-I", "-c", PROBE))
    assert done["writes"] == ["/tmp", "/new/place"] and "mine" in done["there"], done
    assert done["forward"] == "0" and list(done["filter"].values()) == ["1", "1"], done
