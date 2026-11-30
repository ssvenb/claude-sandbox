"""plugins/netbird: the tun device, its setup key, its briefing."""
import os

import pytest
from support.harness import stage


@pytest.mark.parametrize("enrolled, phrase", [("1", "NetBird peer named sandbox-abc123"),
                                              ("0", "failed to join its NetBird mesh")])
def test_netbird_briefing(sb, enrolled, phrase):
    assert phrase in stage(sb, "netbird", NB_ENROLLED=enrolled, NB_PEER_NAME="sandbox-abc123").prompt


# --- netbird: host devices ------------------------------------------------------------

@pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host")
def test_netbird_gets_a_tun_device_and_its_setup_key(sb):
    run = sb.plugin("netbird", NB_SETUP_KEY="setup-key", NB_HOSTNAME="peer").ok()
    assert run.features == ["tun"]  # the broker's tun: the device and NET_ADMIN, in the container's own netns
    assert run.env == {"NB_SETUP_KEY": "setup-key", "NB_HOSTNAME": "peer"}


@pytest.mark.skipif(os.path.exists("/dev/net/tun"), reason="this host has /dev/net/tun")
def test_netbird_needs_a_tun_device(sb):
    sb.plugin("netbird", NB_SETUP_KEY="k").dies("needs /dev/net/tun")
