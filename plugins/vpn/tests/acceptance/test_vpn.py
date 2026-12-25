"""Acceptance tests of REQUIREMENTS.md's Plugins › vpn (VPN-01..VPN-07): the services of
`.plugins["vpn"].services`, each connected on its own; what the plugin refuses; the tun device; and that
a project file's `.plugins["netbird"]` is neither read nor migrated. See test_netbird.py and
test_anyconnect.py for the stand-ins.

The host stage needs a host with /dev/net/tun (VPN-06): its tests run where this one has it (CI's runners), but for
VPN-06's, whose runtime port says what the test has it say (acceptance/broker_stub.py)."""
import json
import os

import pytest
from support.harness import REPO

needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host (VPN-06)")


# --- VPN-01 ----------------------------------------------------------------------------------------

def test_VPN_01_the_vpn_plugin_is_available_for_any_agent_and_enabled_by_its_settings():
    """VPN-01, PLG-05: the vpn plugin is shipped, names no agent it requires, and has no switch: its
    services enable it (enabledBy settings)."""
    manifest = REPO / "plugins/vpn/plugin.json"
    assert manifest.exists(), "no vpn plugin (plugins/vpn/plugin.json)"
    data = json.loads(manifest.read_text())
    assert not data.get("requiredAgent"), data.get("requiredAgent")
    assert data.get("enabledBy") == "settings", data.get("enabledBy")
    assert "services" in [s.get("key") for s in data.get("settings") or []], data.get("settings")


@needs_tun
def test_VPN_01_a_run_whose_project_lists_a_service_runs_the_vpn_plugin(sb, api, nb_pat, make_netbird, driven):
    """VPN-01: a run of a project whose .plugins["vpn"].services lists a service: the vpn plugin runs
    (ENABLED_PLUGINS), with no switch."""
    nb_pat(api)
    done = driven({"plugins": {"vpn": {"services": [make_netbird()]}}})
    assert done.returncode == 0, done.said
    assert "vpn" in done.plugins, done.plugins


def test_VPN_01_PLG_43_a_switch_on_the_vpn_plugin_aborts_the_run(sb, driven):
    """VPN-01, PLG-43: the vpn plugin has no switch: `enabled: true` aborts the run, saying so."""
    done = driven({"plugins": {"vpn": {"enabled": True}}})
    assert done.returncode != 0 and done.created is None, done.said
    assert "vpn" in done.said and "no switch" in done.said, done.said


# --- VPN-02 ----------------------------------------------------------------------------------------

@needs_tun
def test_VPN_02_a_netbird_service_that_fails_to_enrol_leaves_the_anyconnect_service_connected(
        sb, api, nb_pat, ac, ac_pass, services, make_netbird, make_anyconnect, hosted, booted):
    """VPN-02: both services listed; NetBird's enrolment fails (NB-12): the AnyConnect service connects
    all the same, its networks routed through its tunnel, and the boot goes on."""
    nb_pat(api)
    ac_pass()
    services(make_netbird(), make_anyconnect(ac, routes=["10.99.0.0/16"]))
    boot = booted(hosted("vpn"), nb_up_fails=True)
    boot.run.ok()
    assert boot.up is not None, "netbird up never ran"
    assert ac.connects, f"the AnyConnect service never connected:\n{boot.run.out}\n{boot.run.err}"
    assert "10.99.0.0/16" in boot.routes(), boot.ip
    assert "BOOT-GOES-ON" in boot.run.out


@needs_tun
def test_VPN_02_an_anyconnect_service_that_fails_to_connect_leaves_the_netbird_peer_enrolled(
        sb, api, nb_pat, ac, ac_pass, services, make_netbird, make_anyconnect, hosted, booted):
    """VPN-02: both services listed; the AnyConnect service fails to connect (AC-14, its session ended
    meanwhile): the NetBird peer enrols all the same, and the agent is briefed on it."""
    nb_pat(api)
    ac_pass()
    services(make_netbird(), make_anyconnect(ac, routes=["10.99.0.0/16"]))
    stage = hosted("vpn")
    for session in ac.sessions.values():
        session["alive"] = False
    boot = booted(stage)
    boot.run.ok()
    assert boot.calls(), "the container never ran openconnect"
    assert boot.up is not None, "netbird up never ran"
    assert "BOOT-GOES-ON" in boot.run.out
    assert "sandbox-abc123" in boot.run.prompt and "reachable by their NetBird name" in boot.run.prompt, boot.run.prompt


@needs_tun
def test_VPN_02_both_services_listed_each_connects(sb, api, nb_pat, ac, ac_pass, services, make_netbird, make_anyconnect,
                                                   hosted, booted):
    """VPN-02: both services listed, both work: the peer enrols with its minted key and the AnyConnect
    tunnel connects on the host's session."""
    nb_pat(api)
    ac_pass()
    services(make_netbird(), make_anyconnect(ac, routes=["10.99.0.0/16"]))
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert boot.up is not None and boot.up[boot.up.index("--setup-key") + 1] == "MINTED-KEY-k1", boot.up
    assert ac.connects == list(ac.sessions), (ac.connects, boot.run.out, boot.run.err)


# --- VPN-03 ----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("kinds, named", [
    (["wireguard"], "wireguard"),
    (["netbird", "openvpn"], "openvpn"),
    (["netbird", "netbird"], "netbird"),
    (["anyconnect", "anyconnect"], "anyconnect"),
], ids=["an unknown type", "an unknown type after a good one", "two netbird", "two anyconnect"])
def test_VPN_03_an_unknown_or_repeated_type_stops_the_run_naming_it(sb, api, nb_pat, ac, ac_pass, services,
                                                                   make_netbird, make_anyconnect, kinds, named):
    """VPN-03: a service whose `type` is neither netbird nor anyconnect, or the same as an earlier
    entry's: the run stops, naming the entry and its type; nothing minted, no login."""
    nb_pat(api)
    ac_pass()
    entries = []
    for kind in kinds:
        entry = make_netbird() if kind == "netbird" else make_anyconnect(ac) if kind == "anyconnect" else {"type": kind}
        entries.append(entry)
    services(*entries)
    run = sb.plugin("vpn")
    assert run.code != 0
    assert named in run.err and "type" in run.err, run.err
    assert not api.keys and not ac.logins


# --- VPN-04 ----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("kind, auth", [
    ("netbird", "thm"), ("anyconnect", "nb"), ("netbird", "nobody"), ("anyconnect", "nobody"),
], ids=["netbird on an anyconnect-password", "anyconnect on a netbird-pat", "netbird on no authentication",
        "anyconnect on no authentication"])
def test_VPN_04_an_auth_of_no_entry_or_of_a_type_the_service_does_not_take_stops_the_run(
        sb, api, nb_pat, ac, ac_pass, services, make_netbird, make_anyconnect, kind, auth):
    """VPN-04: a service's `auth` names no authentication, or one of a type its service does not take:
    the run stops, naming the service's type and the authentication."""
    nb_pat(api)
    ac_pass()
    entry = make_netbird(auth=auth) if kind == "netbird" else make_anyconnect(ac, auth=auth)
    services(entry)
    run = sb.plugin("vpn")
    assert run.code != 0
    assert kind in run.err.lower() and auth in run.err, run.err
    assert not api.keys and not ac.logins


# --- VPN-05 ----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("kind", ["netbird", "anyconnect"])
def test_VPN_05_the_container_gets_net_admin_and_the_tun_device(sb, api, nb_pat, ac, ac_pass, services, make_netbird,
                                                               make_anyconnect, kind):
    """VPN-05: either service listed: the container gets /dev/net/tun and NET_ADMIN (the sandbox's
    `tun` feature)."""
    nb_pat(api)
    ac_pass()
    services(make_netbird() if kind == "netbird" else make_anyconnect(ac))
    run = sb.plugin("vpn").ok()
    assert "tun" in run.features, run.spec


# --- VPN-06 ----------------------------------------------------------------------------------------

KINDS = pytest.mark.parametrize("kind", ["netbird", "anyconnect"])


@KINDS
def test_VPN_06_with_no_tun_device_by_the_runtimes_answer_the_run_stops_naming_it(sb, api, nb_pat, ac, ac_pass, services,
                                                                                 make_netbird, make_anyconnect, broker, kind):
    """VPN-06: the runtime port answers that the host has no /dev/net/tun (the feature `tun`, RTM-05): the run stops, the error naming /dev/net/tun, also
    where the machine its hooks run on has one; nothing is minted and no login made for a run that does not start."""
    broker(tun=False)
    nb_pat(api)
    ac_pass()
    services(make_netbird() if kind == "netbird" else make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "/dev/net/tun" in run.err, run.err
    assert not api.requests and not ac.logins


@KINDS
def test_VPN_06_with_a_tun_device_by_the_runtimes_answer_the_run_goes_on(sb, api, nb_pat, ac, ac_pass, services,
                                                                        make_netbird, make_anyconnect, broker, kind):
    """VPN-06 (its other side), VPN-05: the runtime port answers that the host has one: the run goes on with the feature `tun`, also where the machine its
    hooks run on has none."""
    asked = broker(tun=True)
    nb_pat(api)
    ac_pass()
    services(make_netbird() if kind == "netbird" else make_anyconnect(ac))
    run = sb.plugin("vpn").ok()
    assert "tun" in run.features, run.spec
    assert "host.info" in asked.asked, "RTM-05: the runtime port was not asked"


# --- VPN-07 ----------------------------------------------------------------------------------------

@needs_tun
def test_VPN_07_a_netbird_section_alone_enables_no_service_and_is_not_migrated(sb, api, nb_pat, driven):
    """VPN-07: a project file with the old .plugins["netbird"] (switched on, auth, groups) and no vpn services: no
    NetBird service is connected (no vpn plugin runs, the management server is never asked), and the
    project file gets no .plugins["vpn"]."""
    nb_pat(api)
    done = driven({"plugins": {"netbird": {"enabled": True, "auth": "nb", "groups": ["sandboxes"]}}})
    project = json.loads((sb.tmp / "project.json").read_text())
    assert not api.requests, api.calls()
    assert "vpn" not in (project.get("plugins") or {}), project
    assert "Plugin 'netbird'" not in done.said, done.said
    if done.created is not None:
        assert "vpn" not in done.plugins and "netbird" not in done.plugins, done.plugins


@needs_tun
def test_VPN_07_beside_vpn_services_a_netbird_section_is_not_read(sb, api, nb_pat, ac, ac_pass, services,
                                                                 make_anyconnect):
    """VPN-07: an AnyConnect service listed and the old .plugins["netbird"] beside it: the vpn plugin
    connects the AnyConnect service alone, asking the NetBird server nothing, and writes nothing of the
    netbird section to .plugins["vpn"]."""
    nb_pat(api)
    ac_pass()
    sb.config({"plugins": {"vpn": {"services": [make_anyconnect(ac)]},
                           "netbird": {"enabled": True, "auth": "nb", "groups": ["sandboxes"]}}})
    before = (sb.tmp / "project.json").read_text()
    run = sb.plugin("vpn")
    assert ac.logins, f"the AnyConnect service was not logged in to:\n{run.err}"
    assert not api.requests, api.calls()
    assert (sb.tmp / "project.json").read_text() == before
