"""Acceptance tests of what the demo's container is handed (REQUIREMENTS.md › Plugins › dev-server, DEV-66, DEV-103; › Services › The sandbox
service, SBX-36, SBX-42; ARCHITECTURE.md's table "what today's plugins and agents mount in containers of their own"), in a run end to end: the shipped
plugins and claude in the run's job, a stand-in docker, whose containers' binds say what was mounted. The rest of dev-server is test_dev_server.py's."""
import json
import os
import signal
import subprocess
from pathlib import Path

import pytest

from support.harness import FakeDocker, load

from acceptance.services import ADDRESSES, addresses, manifest, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

cred = load("src/services/tests/acceptance/conftest.py").cred  # a run of a checkout of the test's own

DEMO = {"enabled": True, "command": "npm run dev -- --host 0.0.0.0 --port 5173", "port": 5173}
STATE, SHARE = ".local/state/claude-sandbox", ".local/share/claude-sandbox"


@pytest.fixture
def demo_binds(cred):  # noqa: F811  the fixture, by name
    """`demo_binds(plugins, home_mount=False)`: a run whose role has a demo, with those plugins' settings: once its container and the demo's
    are started, the demo's binds, {target: (source, whether read-only)}, its environment in `.env`; the run is over after the test."""
    procs, hold = [], cred.sb.tmp / "hold"

    def go(plugins: dict, home_mount=False) -> dict:
        config = {"demo": True, "plugins": plugins, "agents": {"claude": {"homeMount": home_mount, "auth": "tok"}}}
        docker = FakeDocker(cred.sb.tmp / "fake-docker")
        proc = cred(config=config, popen=True, HOLD=str(hold))
        procs.append(proc)

        def demo():
            return next((b for b in docker.created() if b["name"] == f"sandbox-demo-{cred.sb.env['RUN_ID']}"), None)
        until(lambda: demo() or proc.poll() is not None, 90, 0.2)
        body = demo()
        if body is None:
            hold.touch()
            raise AssertionError(f"DEV-74: no demo was started:\n{proc.communicate(timeout=60)}")
        binds = [b.split(":") for b in body["HostConfig"].get("Binds") or []]
        assert len({b[1] for b in binds}) == len(binds), f"two mounts at one place: {binds}"
        go.env = dict(e.split("=", 1) for e in body["Env"])
        return {b[1]: (b[0], b[2:] == ["ro"]) for b in binds}
    yield go
    hold.touch()
    for proc in procs:
        try:
            proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=30)


def mirror(cred) -> str:  # noqa: F811
    [found] = (cred.sb.home / ".agent-workspaces").glob(f"*-{cred.sb.env['RUN_ID']}")
    return str(found)


def test_SBX_42_a_demo_alone_mounts_the_runs_mirror_and_nothing_else(cred, demo_binds):  # noqa: F811
    """SBX-42, DEV-66 (`agentHome` off, its default): dev-server alone, in a run whose agent has a home copy: the mirror, writable, at /workspace. SBX-36: it takes no route, so it has no token and no service's address."""
    (cred.sb.home / ".claude").mkdir()
    binds = demo_binds({"dev-server": DEMO}, home_mount=True)
    assert binds == {"/workspace": (mirror(cred), False)}, f"SBX-42, SBX-36: {binds}"
    assert ADDRESSES not in demo_binds.env, f"SBX-36: {demo_binds.env[ADDRESSES]}"


def test_DEV_66_DEV_103_SBX_42_the_demo_mounts_the_mirror_what_the_siblings_pass_and_the_home_copy_and_no_more(cred, demo_binds):  # noqa: F811
    """SBX-42: with data-mounts, ca-certs, upstream-proxy and `agentHome`: exactly the mirror, writable, at /workspace; the project's data at /data, read-only
    though the run's own is writable (DEV-103); ca-certs' certificates, read-only; which of upstream-proxy's routes is at which port, read-only, a file and no socket (UPX-03); since it takes routes, the token
    of a container beside the sandbox, read-only at /run/claude-sandbox, and the credential proxy's address alone (SBX-36); and
    the run's copy of the agent's home at ~/.claude (DEV-66), never the user's own and with no login in it."""
    sb = cred.sb
    (sb.home / ".claude").mkdir()
    (sb.home / ".claude/settings.json").write_text(json.dumps({"theme": "dark"}))
    (sb.home / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "the-users-login"}}))
    certs = sb.tmp / "certs"
    certs.mkdir()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=Probe CA", "-days", "1", "-keyout", sb.tmp / "ca.key",
                    "-out", certs / "probe.crt"], check=True, capture_output=True)
    binds = demo_binds({"dev-server": {**DEMO, "agentHome": True}, "data-mounts": {"enabled": True}, "ca-certs": {"enabled": True, "dir": str(certs)},
                        "upstream-proxy": {"routes": [{"name": "one", "port": 47811, "upstream": "http://192.0.2.1:9"}, {"name": "agents", "port": 47812, "upstream": "http://192.0.2.1:9", "containers": "sandbox"}]}},
                       home_mount=True)
    copy = sb.home / f"{STATE}/agent/homes/claude/{sb.env['RUN_ID']}"
    routes, given, handed = (binds.pop(at, None) for at in ("/run/credential-proxy/upstream-proxy", "/opt/ca-certs", "/run/claude-sandbox"))
    assert binds == {"/workspace": (mirror(cred), False), "/data": (str(sb.home / f"{SHARE}/data/project"), True), "/home/node/.claude": (str(copy), False)}, \
        f"SBX-42: {binds}"
    assert routes and routes[1] and [p.name for p in Path(routes[0]).iterdir()] == ["routes"], f"UPX-03: beside the file that says which route is at which port: {sorted(p.name for p in Path(routes[0]).iterdir())}"
    assert (Path(routes[0]) / "routes").read_text().split()[:2] == ["47811", "one"], f"UPX-11: {(Path(routes[0]) / 'routes').read_text()}"
    assert handed and handed[1] and [p.name for p in Path(handed[0]).iterdir()] == ["token"], f"SBX-36: {handed}"
    identity, _, digits = (Path(handed[0]) / "token").read_text().strip().rpartition(".")
    assert identity.startswith(f"sibling@{sb.env['RUN_ID']}") and len(digits) == 64, f"SBX-36: the token of {identity}"
    port = manifest("credproxy", cred.copy.root)["port"]
    assert addresses(demo_binds.env.get(ADDRESSES, "")) == {"credproxy": ("credproxy", port)}, f"SBX-36, SVC-71: {demo_binds.env.get(ADDRESSES)}"
    assert digits not in json.dumps(demo_binds.env), "SBX-36: the token is in the container's environment"
    assert given and given[1] and [p.name for p in Path(given[0]).iterdir()] == ["probe.crt"], f"CA-02: {given}"  # whether by a path or a secret
    assert (copy / "settings.json").exists() and not (copy / ".credentials.json").exists(), "DEV-66: a login, or not the user's settings"
