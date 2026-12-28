"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot

TOOLS = ["/usr/local/bin/netbird", "openconnect", "dnsmasq", "ip"]  # on the agent's PATH, or there


def test_NB_14_netbird_enrols_with_the_setup_key_in_run_credentials(image):
    b = boot(image, "vpn", "cat /var/log/netbird-up.args", VPN_SERVICES="netbird", NB_MANAGEMENT_URL="https://nb.example")
    assert not any("e2e-setup-key" in v for v in b.env.values())
    # Its resolver beside the plugin's dnsmasq, which answers names without a dot from Docker's (NET-02): said only once that one runs.
    assert b.out.strip() == ("up --setup-key e2e-setup-key --hostname sandbox-abc123 --dns-resolver-address 127.0.0.2:5053 "
                             "--management-url https://nb.example")
    assert b.env["NB_ENROLLED"] == "1" and "NetBird peer named sandbox-abc123" in b.briefing


def test_a_failed_netbird_enrolment_still_boots(image):
    b = boot(image, "vpn", VPN_SERVICES="netbird", E2E_NETBIRD_FAIL=1)
    assert b.env["NB_ENROLLED"] == "0" and "failed to join its NetBird mesh" in b.briefing


def test_an_anyconnect_service_that_cannot_connect_still_boots(image):
    """AC-14 in the image: no session to connect on (none in /run/credentials), the boot goes on and
    the agent is told what is not reachable."""
    b = boot(image, "vpn", VPN_SERVICES="anyconnect", VPN_AC_SERVER="vpn.example", VPN_AC_ROUTES="10.99.0.0/16",
             VPN_AC_DOMAINS="corp.example")
    assert b.env["VPN_AC_CONNECTED"] == "0"
    assert "failed to connect to the AnyConnect VPN at vpn.example" in b.briefing and "10.99.0.0/16" in b.briefing


def test_openconnects_script_runs_as_the_image_ships_it(image):
    """openconnect runs the --script the AnyConnect root stage passes with `/bin/sh -c`: under the
    image's permissions (a plugin's files 444 but bin/'s) it must still run (exit 0, not 126)."""
    probe = r"""cmd=$(sed -n 's/.*--script "\([^"]*\)".*/\1/p' /opt/plugins/vpn/container/anyconnect-root.sh)
PLUGIN_DIR=/opt/plugins/vpn
eval "cmd=\"$cmd\""
echo "cmd=$cmd"
/bin/sh -c "$cmd" >/dev/null 2>&1; echo "exit=$?"
"""
    out = boot(image, "", probe).out
    assert "exit=0" in out and "cmd=/bin/sh /opt/plugins/vpn/container/anyconnect-script.sh" in out, out
