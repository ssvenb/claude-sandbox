"""Fixtures of netbird's acceptance tests: a stand-in NetBird management server (the plugin's
tests/fake_netbird.py: its REST API under /api, every request kept), the authentications of auth.json
that name it, and the plugin's container stages (root-init.sh, then agent-init.sh) as the boot sources
them, the container's paths swapped for the test's own and `netbird` a stand-in on PATH.

    api        the stand-in server: .url, .requests, .calls(), .groups, .peers, .keys, .fail
    nb_pat     nb_pat(api, **entry): the authentication "nb", a netbird-pat of the server's PAT at it
    booted     booted(up_fails=False, **env): the root stage then the agent stage; (Run, netbird's argv
               of its `up`, or None)
"""
import json

import pytest
from support.harness import REPO, load

fake = load("plugins/netbird/tests/fake_netbird.py")
PAT = fake.PAT


@pytest.fixture
def api():
    server = fake.NetBird()
    yield server
    server.shutdown()


def auth_file(sb, entries: dict) -> None:
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)


@pytest.fixture
def nb_pat(sb):
    def make(server, **entry):
        auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": server.url, **entry}})
    return make


@pytest.fixture
def booted(sb, short_tmp):
    def run(up_fails=False, **env):
        import socket
        sock_path = short_tmp / "nb.sock"
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(sock_path))  # the client's daemon is up: its socket is there
        argv = sb.tmp / "netbird-up.argv"
        sb.stub("netbird", f"""case "$1" in
  service) exit 0 ;;
  up) printf '%s\\n' "$@" >"{argv}"; exit {1 if up_fails else 0} ;;
esac
exit 0
""")
        script = (REPO / "plugins/netbird/root-init.sh").read_text()
        creds = sb.tmp / "run-credentials"  # NB-14: the key is a file in /run/credentials, never a variable
        creds.mkdir(exist_ok=True)
        (creds / "netbird-setup-key").write_text("MINTED-KEY-k1\n")
        script = script.replace("/run/credentials", str(creds))
        script = script.replace("/var/run/netbird.sock", str(sock_path)).replace("/var/log/netbird.log", str(sb.tmp / "netbird.log"))
        copy = sb.tmp / "netbird-root-init.sh"
        copy.write_text(script)
        try:
            stage = sb.sh(f". {copy}\n. {REPO}/plugins/netbird/agent-init.sh\necho BOOT-GOES-ON",
                          PLUGIN_DIR=REPO / "plugins/netbird", **env)
        finally:
            sock.close()
        return stage, (argv.read_text().splitlines() if argv.exists() else None)
    return run
