"""Where the vpn plugin has a service's authentication from (REQUIREMENTS.md › Authentications: AUTH-01, AUTH-19), in a run as a session starts it."""
import json
import os
import subprocess
import sys

import pytest
from support.harness import FakeDocker, load

from acceptance.authed import BASE
from acceptance.entered import of_the_project
from acceptance.services import agents_creates


@pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host (VPN-06)")
def test_AUTH_19_AUTH_01_the_vpn_plugin_reads_its_entry_from_what_the_credentials_service_keeps(sb, authed):
    """AUTH-19: a vpn service's auth has no fills, so the vpn plugin reads the entry itself, from the
    authentication file of the run's plan, which has it from the credentials service (AUTH-01, USR-03), not from a file that
    SANDBOX_AUTH_FILE names nor from one in the user's home (USR-01): the netbird-pat that was entered is the one asked to mint the run's setup key (NB-03), which
    reaches the container as a file in /run/credentials, never a variable (NB-14)."""
    fake = load("plugins/vpn/tests/acceptance/fake_netbird.py")
    here, home, elsewhere = fake.NetBird(), fake.NetBird(), fake.NetBird()
    try:
        def pat(server):
            return {"nb": {"type": "netbird-pat", "key": fake.PAT, "managementUrl": server.url}}
        authed.auth(pat(here))
        (sb.home / ".config/claude-sandbox").unlink()
        authed.auth(pat(home), at=sb.home / ".config/claude-sandbox/auth.json")
        decoy = authed.auth(pat(elsewhere), at=sb.tmp / "elsewhere/auth.json")
        sb.config({**BASE, "plugins": {"vpn": {"services": [{"type": "netbird", "auth": "nb", "groups": ["sandboxes"]}]}}})
        done = subprocess.run([sys.executable, str(authed.checkout / "src/interfaces/driver/host/__main__.py"), *of_the_project([])], cwd=sb.cwd,
                              env=sb._env({"SANDBOX_AUTH_FILE": str(decoy)}), capture_output=True, text=True, timeout=120)
        said = f"exit {done.returncode}:\n{done.stdout}{done.stderr}"
        creates = [c[2] for c in agents_creates(FakeDocker(sb.tmp / "fake-docker").calls())]
        assert creates, said
        assert not home.requests and not elsewhere.requests, "the vpn plugin read another authentication file"
        # The run's setup key, minted with the PAT that was entered (and deleted at its end, NB-05).
        assert here.calls().count("POST /api/setup-keys") == 1, (here.calls(), said)
        minted = ["MINTED-KEY-k1"]
        env = dict(e.split("=", 1) for e in creates[-1]["Env"])
        assert "NB_SETUP_KEY" not in env, "NB-14: the setup key is handed over as NB_SETUP_KEY"
        assert not [k for k, v in env.items() if minted[0] in v], "NB-14: a variable holds the setup key"
        assert "/run/credentials" in json.dumps(creates[-1]), "NB-14: /run/credentials is not mounted"
    finally:
        for server in (here, home, elsewhere):
            server.shutdown()
