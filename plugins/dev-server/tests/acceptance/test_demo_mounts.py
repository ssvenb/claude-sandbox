"""Acceptance tests of what the demo's container mounts (REQUIREMENTS.md › Plugins › dev-server, DEV-66, DEV-103; › Services › The sandbox
service, SBX-42; ARCHITECTURE.md's table "what today's plugins and agents mount in containers of their own"), in a run end to end: the shipped
plugins and claude in the run's job, a stand-in docker, whose containers' binds say what was mounted. The rest of dev-server is test_dev_server.py's."""
import json
import os
import signal
import subprocess
from pathlib import Path

import pytest

from support.harness import FakeDocker, load

from acceptance.services import until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

cred = load("src/services/tests/acceptance/conftest.py").cred  # a run of a checkout of the test's own

DEMO = {"enabled": True, "command": "npm run dev -- --host 0.0.0.0 --port 5173", "port": 5173}
STATE, SHARE = ".local/state/claude-sandbox", ".local/share/claude-sandbox"


@pytest.fixture
def demo_binds(cred):  # noqa: F811  the fixture, by name
    """`demo_binds(plugins, home_mount=False)`: a run whose role has a demo, with those plugins' settings: once its container and the demo's
    are started, the demo's binds, {target: (source, whether read-only)}; the run is over after the test."""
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
    """SBX-42, DEV-66 (`agentHome` off, its default): dev-server alone, in a run whose agent has a home copy: the mirror, writable, at /workspace."""
    (cred.sb.home / ".claude").mkdir()
    binds = demo_binds({"dev-server": DEMO}, home_mount=True)
    assert binds == {"/workspace": (mirror(cred), False)}, f"SBX-42: {binds}"


def test_DEV_66_DEV_103_SBX_42_the_demo_mounts_the_mirror_what_the_siblings_pass_and_the_home_copy_and_no_more(cred, demo_binds):  # noqa: F811
    """SBX-42: with data-mounts, ca-certs, upstream-proxy and `agentHome`: exactly the mirror, writable, at /workspace; the project's data at /data, read-only
    though the run's own is writable (DEV-103); ca-certs' certificates, read-only; upstream-proxy's sockets, read-only; and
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
                        "upstream-proxy": {"routes": [{"name": "one", "port": 47811, "upstream": "http://192.0.2.1:9"}]}},
                       home_mount=True)
    copy = sb.home / f"{STATE}/agent/homes/claude/{sb.env['RUN_ID']}"
    sockets, given = binds.pop("/run/credential-proxy/upstream-proxy", None), binds.pop("/opt/ca-certs", None)
    assert binds == {"/workspace": (mirror(cred), False), "/data": (str(sb.home / f"{SHARE}/data/project"), True), "/home/node/.claude": (str(copy), False)}, \
        f"SBX-42: {binds}"
    assert sockets and sockets[1], f"UPX-03: {sockets}"
    assert given and given[1] and [p.name for p in Path(given[0]).iterdir()] == ["probe.crt"], f"CA-02: {given}"  # whether by a path or a secret
    assert (copy / "settings.json").exists() and not (copy / ".credentials.json").exists(), "DEV-66: a login, or not the user's settings"
