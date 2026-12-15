"""Acceptance tests of REQUIREMENTS.md's Plugins › netbird (NB-02, NB-05..NB-14): the host
stage (plugin.py) on the project's configuration and the authentication NB_AUTH names, against a
stand-in management server (its REST API under /api); what it hands the sandbox; its exit hooks as
the run ends, fails or is interrupted; and the container stages (root-init.sh enrolling the peer with
a stand-in `netbird`, agent-init.sh briefing the agent) as the boot sources them.

The host stage needs /dev/net/tun (NB-07): its tests run where the host has it (CI's runners), and
NB-07's where it has not."""
import http.server
import os
import signal
import threading

import pytest
from support.harness import load

PAT = load("plugins/netbird/tests/fake_netbird.py").PAT
needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host (NB-07)")
SETTING = '.plugins["netbird"]'


def configured(sb, **netbird):
    sb.config({"plugins": {"netbird": {"auth": "nb", **netbird}}})


# --- NB-02 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_02_the_peer_is_named_sandbox_RUN_ID_by_default_with_the_tun_device(sb, api, nb_pat):
    """NB-02: no hostname: the run's peer is sandbox-<RUN_ID>, and the container gets the tun device
    (/dev/net/tun and NET_ADMIN: the sandbox's `tun` feature)."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    run = sb.plugin("netbird").ok()
    assert run.env["NB_HOSTNAME"] == "sandbox-abc123"
    assert "tun" in run.features


@needs_tun
def test_NB_02_the_peer_is_named_by_its_hostname_setting(sb, api, nb_pat):
    """NB-02: hostname (NB_HOSTNAME) set: the peer takes that name, and so does the key minted for it."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"], hostname="my-peer")
    run = sb.plugin("netbird").ok()
    assert run.env["NB_HOSTNAME"] == "my-peer"
    post = next(r for r in api.requests if r["method"] == "POST")
    assert post["body"]["name"] == "my-peer"


def test_NB_02_the_container_enrols_as_its_own_peer_under_its_name(booted):
    """NB-02: the root stage brings the client up with the run's setup key and the peer's name."""
    stage, up = booted(NB_HOSTNAME="sandbox-abc123")
    stage.ok()
    assert up is not None, "netbird up never ran"
    assert up[up.index("--setup-key") + 1] == "MINTED-KEY-k1"
    assert up[up.index("--hostname") + 1] == "sandbox-abc123"


def test_NB_02_with_no_hostname_handed_the_container_names_it_sandbox_RUN_ID(booted):
    """NB-02: the default, sandbox-<RUN_ID>, in the container too."""
    stage, up = booted(NB_HOSTNAME=None, RUN_ID="0a1b2c")
    stage.ok()
    assert up[up.index("--hostname") + 1] == "sandbox-0a1b2c"


# --- NB-05 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_05_when_the_run_ends_its_key_and_every_peer_of_its_name_are_deleted(sb, api, nb_pat):
    """NB-05: the run ends: its setup key is deleted, and every peer named as the run's peer (two of
    them here), no other."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers += [{"id": "p-run1", "name": "sandbox-abc123"}, {"id": "p-run2", "name": "sandbox-abc123"}]
    sb.plugin("netbird").ok()
    assert not api.keys
    assert [p["id"] for p in api.peers] == ["p-other"]
    assert {"DELETE /api/peers/p-run1", "DELETE /api/peers/p-run2"} <= set(api.calls())


@needs_tun
def test_NB_05_when_the_run_fails_its_key_and_peer_are_deleted(sb, api, nb_pat):
    """NB-05: the run fails after the host stage (a refusal meanwhile): the key and the peer go all the same."""
    from common.host import Die
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})

    def fails(stage):
        raise Die("the container failed")
    assert sb.plugin("netbird", during=fails).code != 0
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP], ids=lambda s: s.name)
def test_NB_05_when_the_run_is_interrupted_its_key_and_peer_are_deleted(sb, api, nb_pat, sig):
    """NB-05: the run's process gets SIGINT, SIGTERM or SIGHUP while the run is on (as a run takes
    them: runs.take_signals): the key and the peer go before it ends."""
    from interfaces.driver.host import runs
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    saved = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        runs.take_signals()
        with pytest.raises((SystemExit, KeyboardInterrupt)):
            sb.plugin("netbird", during=lambda stage: os.kill(os.getpid(), sig))
    finally:
        for s, handler in saved.items():
            signal.signal(s, handler)
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_05_a_failed_key_deletion_is_warned_and_the_peers_still_go(sb, api, nb_pat):
    """NB-05: the key's deletion fails: a warning naming it, the peers deleted all the same, the run
    not failed by it."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    api.fail["DELETE /api/setup-keys"] = 500
    run = sb.plugin("netbird").ok()
    assert "k1" in run.err and "setup key" in run.err, run.err
    assert [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_05_a_failed_peer_deletion_is_warned_and_the_next_peer_still_goes(sb, api, nb_pat):
    """NB-05: one peer's deletion fails: a warning naming it, the next peer deleted, the run not failed by it."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers += [{"id": "p-run1", "name": "sandbox-abc123"}, {"id": "p-run2", "name": "sandbox-abc123"}]
    api.fail["DELETE /api/peers/p-run1"] = 500
    run = sb.plugin("netbird").ok()
    assert "p-run1" in run.err, run.err
    assert [p["id"] for p in api.peers] == ["p-other", "p-run1"]


# --- NB-07 -----------------------------------------------------------------------------------------

@pytest.mark.skipif(os.path.exists("/dev/net/tun"), reason="this host has /dev/net/tun")
def test_NB_07_with_no_tun_device_on_the_host_the_run_stops_naming_it(sb, api, nb_pat):
    """NB-07: the host has no /dev/net/tun: the run stops, the error naming /dev/net/tun."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    run = sb.plugin("netbird")
    assert run.code != 0
    assert "/dev/net/tun" in run.err, run.err
    assert not api.requests  # nothing minted for a run that does not start


# --- NB-08 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("groups", [None, [], "sandboxes", [""], [1], [["sandboxes"]], {"sandboxes": True}],
                         ids=["unset", "empty", "a string", "an empty name", "a number", "a list", "an object"])
def test_NB_08_a_pat_with_groups_that_are_not_a_list_of_names_stops_the_run_naming_the_setting(sb, api, nb_pat, groups):
    """NB-08: a netbird-pat and `groups` not a list of one or more group names or IDs: the run stops,
    the error naming .plugins["netbird"].groups, and no key is minted."""
    nb_pat(api)
    configured(sb, **({} if groups is None else {"groups": groups}))
    run = sb.plugin("netbird")
    assert run.code != 0
    assert f"{SETTING}.groups" in run.err, run.err
    assert not api.keys


# --- NB-09 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("expiry", [59, 86401, 0, -600, 1.5, "600s", "ten"])
def test_NB_09_a_key_expiry_out_of_60_to_86400_stops_the_run_naming_NB_KEY_EXPIRY(sb, api, nb_pat, expiry):
    """NB-09: a netbird-pat and `keyExpiry` not a whole number from 60 to 86400: the run stops, the
    error naming NB_KEY_EXPIRY, and no key is minted."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"], keyExpiry=expiry)
    run = sb.plugin("netbird")
    assert run.code != 0
    assert "NB_KEY_EXPIRY" in run.err, run.err
    assert not api.keys


@needs_tun
@pytest.mark.parametrize("expiry", [60, 86400])
def test_NB_09_a_key_expiry_of_60_to_86400_is_the_keys(sb, api, nb_pat, expiry):
    """NB-09: its bounds are allowed, and the minted key expires after that many seconds."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"], keyExpiry=expiry)
    sb.plugin("netbird").ok()
    post = next(r for r in api.requests if r["method"] == "POST")
    assert post["body"]["expires_in"] == expiry


# --- NB-10 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("failing, what", [
    ({"GET /api/groups": 500}, "groups"),
    ({"GET /api/groups": 401}, "groups"),
    ({"POST /api/setup-keys": 500}, "setup key"),
])
def test_NB_10_a_server_that_lists_no_groups_or_creates_no_key_stops_the_run_naming_it(sb, api, nb_pat, failing, what):
    """NB-10: the management server does not list its groups, or creates no setup key: the run stops,
    the error naming the server and what failed."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.fail.update(failing)
    run = sb.plugin("netbird")
    assert run.code != 0
    assert api.url in run.err and what in run.err, run.err


@needs_tun
def test_NB_10_a_group_the_server_does_not_have_stops_the_run_naming_it_and_the_server(sb, api, nb_pat):
    """NB-10: a name or ID of `groups` the server has no group of: the run stops, naming it and the server."""
    nb_pat(api)
    configured(sb, groups=["sandboxes", "nowhere"])
    run = sb.plugin("netbird")
    assert run.code != 0
    assert "nowhere" in run.err and api.url in run.err, run.err
    assert not api.keys


@needs_tun
def test_NB_10_a_server_that_answers_a_create_without_a_key_stops_the_run(sb, api, nb_pat):
    """NB-10: the server answers the create, but with no key in it: the run stops, naming the server."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.raw["POST /api/setup-keys"] = b"{}"
    run = sb.plugin("netbird")
    assert run.code != 0
    assert api.url in run.err and "setup key" in run.err, run.err


# --- NB-11 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_11_the_pat_goes_to_the_management_servers_rest_api_alone(sb, api, nb_pat):
    """NB-11: every request with the PAT goes to <managementUrl>/api; the container is handed none of it."""
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = sb.plugin("netbird").ok()
    assert api.requests
    assert all(r["path"].startswith("/api/") for r in api.requests), api.calls()
    assert PAT not in "".join(run.spec) and PAT not in run.out + run.err


@needs_tun
def test_NB_11_the_pat_follows_no_redirect(sb, api, nb_pat):
    """NB-11: the management server answers with a redirect elsewhere: not followed (the PAT goes
    nowhere else), the run stops."""
    class Redirect(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", api.url + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_POST = do_DELETE = do_GET
    redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=redirector.serve_forever, daemon=True).start()
    try:
        auth = f"http://127.0.0.1:{redirector.server_address[1]}"
        nb_pat(api, managementUrl=auth)
        configured(sb, groups=["sandboxes"])
        run = sb.plugin("netbird")
    finally:
        redirector.shutdown()
    assert run.code != 0
    assert not api.requests, api.calls()


# --- NB-12 -----------------------------------------------------------------------------------------

def test_NB_12_a_failed_enrolment_goes_on_without_the_mesh_and_briefs_the_agent(booted):
    """NB-12: `netbird up` fails: the boot goes on, and the agent is briefed that the mesh's hosts are
    not reachable."""
    stage, up = booted(up_fails=True, NB_HOSTNAME="sandbox-abc123")
    stage.ok()
    assert up is not None, "netbird up never ran"
    assert "BOOT-GOES-ON" in stage.out
    assert "NOT reachable" in stage.prompt or "not reachable" in stage.prompt, stage.prompt


# --- NB-13 -----------------------------------------------------------------------------------------

def test_NB_13_an_enrolled_peer_briefs_the_agent_on_its_name_and_the_meshs_hosts(booted):
    """NB-13: enrolled: the agent is briefed on its peer name, and that the mesh's hosts are reachable
    by their NetBird names as far as NetBird's access policies allow."""
    stage, _ = booted(NB_HOSTNAME="sandbox-abc123")
    stage.ok()
    brief = stage.prompt
    assert "sandbox-abc123" in brief, brief
    assert "reachable by their NetBird name" in brief, brief
    assert "access polic" in brief, brief
    assert "NOT reachable" not in brief


# --- NB-06, NB-14 ----------------------------------------------------------------------------------

@needs_tun
def test_NB_06_a_netbird_setup_key_stops_the_run_saying_to_use_a_netbird_pat(sb):
    """NB-06, SEC-09: auth names a netbird-setup-key (a key the user made): the run stops, saying it
    would enter the container and to use a netbird-pat; the key is handed to no one."""
    import json
    (sb.tmp / "auth.json").write_text(json.dumps({"nb": {"type": "netbird-setup-key", "key": "USER-MADE-KEY"}}))
    (sb.tmp / "auth.json").chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)
    configured(sb)
    run = sb.plugin("netbird")
    run.dies("netbird-pat")
    assert "container" in run.err, run.err
    assert not any("USER-MADE-KEY" in e for e in run.spec)


@needs_tun
def test_NB_14_SEC_10_the_minted_setup_key_is_a_file_of_its_own_in_run_credentials_never_a_variable(sb, api, nb_pat, hosted):
    """NB-14, SEC-10: the setup key minted from the netbird-pat reaches the container only as a file
    of its own in /run/credentials (mounted read-only), never as NB_SETUP_KEY or any variable."""
    from support.plugins import credentials_of
    nb_pat(api)
    configured(sb, groups=["sandboxes"])
    stage = hosted("netbird")
    minted = [f"MINTED-KEY-{key_id}" for key_id in api.keys]
    assert len(minted) == 1, minted
    entries = stage.spec.entries
    assert not any(e.startswith("env:") and minted[0] in e for e in entries), \
        "NB-14: the setup key is handed over in a variable"
    files = [n for n, v in credentials_of(stage).items() if v.strip() == minted[0]]
    assert len(files) == 1, f"NB-14: no file of /run/credentials holds the setup key alone: {credentials_of(stage)}"
    assert any(e.startswith("mount:ro:/run/credentials:") for e in entries)
