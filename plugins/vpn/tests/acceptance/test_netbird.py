"""Acceptance tests of REQUIREMENTS.md's Plugins › vpn › NetBird (NB-02..NB-06, NB-08..NB-14): a NetBird
service of `.plugins["vpn"].services`. The host stage (the vpn plugin's plugin.py) on the project's
configuration and the netbird-pat its `auth` names, against a stand-in management server (its REST API
under /api); what it hands the sandbox; its exit hooks as the run ends, fails or is interrupted; and the
container's stages (root-init.sh enrolling the peer with a stand-in `netbird`, agent-init.sh briefing
the agent) as the boot sources them, after that host stage.

The host stage needs /dev/net/tun (VPN-06): its tests run where the host has it (CI's runners)."""
import http.server
import json
import os
import signal
import threading

import pytest

PAT = "nbp_FakePersonalAccessToken0123456789"  # fake_netbird.py's
needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host (VPN-06)")


def posts(api):
    return [r for r in api.requests if r["method"] == "POST"]


# --- NB-02 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_02_the_peer_is_named_sandbox_RUN_ID_by_default(sb, api, nb_pat, services, make_netbird):
    """NB-02: no hostname: the run's peer, and so the key minted for it, is named sandbox-<RUN_ID>."""
    nb_pat(api)
    services(make_netbird())
    sb.plugin("vpn").ok()
    assert [p["body"]["name"] for p in posts(api)] == ["sandbox-abc123"], api.calls()


@needs_tun
def test_NB_02_the_peer_is_named_by_the_services_hostname(sb, api, nb_pat, services, make_netbird):
    """NB-02: the NetBird service's hostname set: the peer, and the key minted for it, take that name."""
    nb_pat(api)
    services(make_netbird(hostname="my-peer"))
    sb.plugin("vpn").ok()
    assert [p["body"]["name"] for p in posts(api)] == ["my-peer"], api.calls()


@needs_tun
def test_NB_02_the_container_enrols_as_its_own_peer_with_the_runs_key_under_its_name(sb, api, nb_pat, services,
                                                                                  make_netbird, hosted, booted):
    """NB-02: the container's root stage brings the NetBird client up with the setup key minted for the
    run and the peer's name (sandbox-<RUN_ID> by default)."""
    nb_pat(api)
    services(make_netbird())
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert boot.up is not None, f"netbird up never ran:\n{boot.run.out}\n{boot.run.err}"
    assert boot.up[boot.up.index("--setup-key") + 1] == "MINTED-KEY-k1"
    assert boot.up[boot.up.index("--hostname") + 1] == "sandbox-abc123"


@needs_tun
def test_NB_02_the_container_enrols_under_the_services_hostname(sb, api, nb_pat, services, make_netbird, hosted, booted):
    """NB-02: with the service's hostname, the container's peer takes that name."""
    nb_pat(api)
    services(make_netbird(hostname="my-peer"))
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert boot.up is not None, f"netbird up never ran:\n{boot.run.out}\n{boot.run.err}"
    assert boot.up[boot.up.index("--hostname") + 1] == "my-peer"


# --- NB-03 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_03_the_minted_key_is_single_use_ephemeral_and_joins_only_the_services_groups(sb, api, nb_pat, services,
                                                                                      make_netbird):
    """NB-03: one key minted for the run: single-use (one-off, usage limit 1), ephemeral, expiring after
    600 s by default, joining the IDs of the service's groups (named by name or ID) alone."""
    nb_pat(api)
    services(make_netbird(groups=["sandboxes", "g-ci"]))
    sb.plugin("vpn").ok()
    [post] = posts(api)
    body = post["body"]
    assert body["type"] == "one-off" and body["usage_limit"] == 1 and body["ephemeral"] is True, body
    assert body["expires_in"] == 600, body
    assert sorted(body["auto_groups"]) == ["g-ci", "g-sbx"], body


# --- NB-05 -----------------------------------------------------------------------------------------

@needs_tun
def test_NB_05_when_the_run_ends_its_key_and_every_peer_of_its_name_are_deleted(sb, api, nb_pat, services, make_netbird):
    """NB-05: the run ends: its setup key is deleted, and every peer named as the run's peer (two of
    them here), no other."""
    nb_pat(api)
    services(make_netbird())
    api.peers += [{"id": "p-run1", "name": "sandbox-abc123"}, {"id": "p-run2", "name": "sandbox-abc123"}]
    sb.plugin("vpn").ok()
    assert posts(api), "no setup key was minted"
    assert not api.keys
    assert [p["id"] for p in api.peers] == ["p-other"]
    assert {"DELETE /api/peers/p-run1", "DELETE /api/peers/p-run2"} <= set(api.calls())


@needs_tun
def test_NB_05_when_the_run_fails_its_key_and_peer_are_deleted(sb, api, nb_pat, services, make_netbird):
    """NB-05: the run fails after the host stage (a refusal meanwhile): the key and the peer go all the same."""
    from common.host import Die
    nb_pat(api)
    services(make_netbird())
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})

    def fails(stage):
        raise Die("the container failed")
    assert sb.plugin("vpn", during=fails).code != 0
    assert posts(api), "no setup key was minted"
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP], ids=lambda s: s.name)
def test_NB_05_when_the_run_is_interrupted_its_key_and_peer_are_deleted(sb, api, nb_pat, services, make_netbird, sig):
    """NB-05: the run's process gets SIGINT, SIGTERM or SIGHUP while the run is on (as a run takes
    them: runs.take_signals): the key and the peer go before it ends."""
    from interfaces.driver.host import runs
    nb_pat(api)
    services(make_netbird())
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    saved = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        runs.take_signals()
        with pytest.raises((SystemExit, KeyboardInterrupt)):
            sb.plugin("vpn", during=lambda stage: os.kill(os.getpid(), sig))
    finally:
        for s, handler in saved.items():
            signal.signal(s, handler)
    assert posts(api), "no setup key was minted"
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_05_a_failed_key_deletion_is_warned_and_the_peers_still_go(sb, api, nb_pat, services, make_netbird):
    """NB-05: the key's deletion fails: a warning naming it, the peers deleted all the same, the run
    not failed by it."""
    nb_pat(api)
    services(make_netbird())
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    api.fail["DELETE /api/setup-keys"] = 500
    run = sb.plugin("vpn").ok()
    assert "k1" in run.err and "setup key" in run.err, run.err
    assert [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_05_a_failed_peer_deletion_is_warned_and_the_next_peer_still_goes(sb, api, nb_pat, services, make_netbird):
    """NB-05: one peer's deletion fails: a warning naming it, the next peer deleted, the run not failed by it."""
    nb_pat(api)
    services(make_netbird())
    api.peers += [{"id": "p-run1", "name": "sandbox-abc123"}, {"id": "p-run2", "name": "sandbox-abc123"}]
    api.fail["DELETE /api/peers/p-run1"] = 500
    run = sb.plugin("vpn").ok()
    assert "p-run1" in run.err, run.err
    assert [p["id"] for p in api.peers] == ["p-other", "p-run1"]


# --- NB-08 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("groups", [None, [], "sandboxes", [""], [1], [["sandboxes"]], {"sandboxes": True}],
                         ids=["unset", "empty", "a string", "an empty name", "a number", "a list", "an object"])
def test_NB_08_a_pat_with_groups_that_are_not_a_list_of_names_stops_the_run_naming_the_setting(sb, api, nb_pat, services,
                                                                                             make_netbird, groups):
    """NB-08: a netbird-pat and the NetBird service's `groups` not a list of one or more group names or
    IDs: the run stops, the error naming the NetBird service's groups, and no key is minted."""
    nb_pat(api)
    entry = make_netbird()
    if groups is None:
        del entry["groups"]
    else:
        entry["groups"] = groups
    services(entry)
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "groups" in run.err and "netbird" in run.err.lower(), run.err
    assert not api.keys and not posts(api)


# --- NB-09 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("expiry", [59, 86401, 0, -600, 1.5, "600s", "ten"])
def test_NB_09_a_key_expiry_out_of_60_to_86400_stops_the_run_naming_keyExpiry(sb, api, nb_pat, services, make_netbird,
                                                                             expiry):
    """NB-09: a netbird-pat and the NetBird service's `keyExpiry` not a whole number from 60 to 86400:
    the run stops, the error naming the NetBird service's keyExpiry, and no key is minted."""
    nb_pat(api)
    services(make_netbird(keyExpiry=expiry))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "keyExpiry" in run.err and "netbird" in run.err.lower(), run.err
    assert not api.keys and not posts(api)


@needs_tun
@pytest.mark.parametrize("expiry", [60, 86400])
def test_NB_09_a_key_expiry_of_60_to_86400_is_the_keys(sb, api, nb_pat, services, make_netbird, expiry):
    """NB-09: its bounds are allowed, and the minted key expires after that many seconds."""
    nb_pat(api)
    services(make_netbird(keyExpiry=expiry))
    sb.plugin("vpn").ok()
    [post] = posts(api)
    assert post["body"]["expires_in"] == expiry


# --- NB-10 -----------------------------------------------------------------------------------------

@needs_tun
@pytest.mark.parametrize("failing, what", [
    ({"GET /api/groups": 500}, "groups"),
    ({"GET /api/groups": 401}, "groups"),
    ({"POST /api/setup-keys": 500}, "setup key"),
])
def test_NB_10_a_server_that_lists_no_groups_or_creates_no_key_stops_the_run_naming_it(sb, api, nb_pat, services,
                                                                                     make_netbird, failing, what):
    """NB-10: the management server does not list its groups, or creates no setup key: the run stops,
    the error naming the server and what failed."""
    nb_pat(api)
    services(make_netbird())
    api.fail.update(failing)
    run = sb.plugin("vpn")
    assert run.code != 0
    assert api.url in run.err and what in run.err, run.err
    assert api.requests, "the management server was never asked"


@needs_tun
def test_NB_10_a_group_the_server_does_not_have_stops_the_run_naming_it_and_the_server(sb, api, nb_pat, services,
                                                                                    make_netbird):
    """NB-10: a name or ID of `groups` the server has no group of: the run stops, naming it and the server."""
    nb_pat(api)
    services(make_netbird(groups=["sandboxes", "nowhere"]))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "nowhere" in run.err and api.url in run.err, run.err
    assert not api.keys


@needs_tun
def test_NB_10_a_server_that_answers_a_create_without_a_key_stops_the_run(sb, api, nb_pat, services, make_netbird):
    """NB-10: the server answers the create, but with no key in it: the run stops, naming the server."""
    nb_pat(api)
    services(make_netbird())
    api.raw["POST /api/setup-keys"] = b"{}"
    run = sb.plugin("vpn")
    assert run.code != 0
    assert api.url in run.err and "setup key" in run.err, run.err


# --- NB-04, NB-11 ----------------------------------------------------------------------------------

@needs_tun
def test_NB_04_NB_11_the_pat_goes_to_the_management_servers_rest_api_alone(sb, api, nb_pat, services, make_netbird):
    """NB-11: every request with the PAT goes to <managementUrl>/api; NB-04: the container is handed
    none of it."""
    nb_pat(api)
    services(make_netbird())
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = sb.plugin("vpn").ok()
    assert posts(api), "no setup key was minted"
    assert all(r["path"].startswith("/api/") for r in api.requests), api.calls()
    assert PAT not in "".join(run.spec) and PAT not in run.out + run.err
    assert PAT not in " ".join(run.build_args)


@needs_tun
def test_NB_11_the_pat_follows_no_redirect(sb, api, nb_pat, services, make_netbird):
    """NB-11: the management server answers with a redirect elsewhere: not followed (the PAT goes
    nowhere else), the run stops."""
    asked = []

    class Redirect(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            asked.append(self.path)
            self.send_response(302)
            self.send_header("Location", api.url + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_POST = do_DELETE = do_GET
    redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=redirector.serve_forever, daemon=True).start()
    try:
        nb_pat(api, managementUrl=f"http://127.0.0.1:{redirector.server_address[1]}")
        services(make_netbird())
        run = sb.plugin("vpn")
    finally:
        redirector.shutdown()
    assert asked, "the management server was never asked"
    assert run.code != 0
    assert not api.requests, api.calls()


# --- NB-06, NB-14 ----------------------------------------------------------------------------------

@needs_tun
def test_NB_06_a_netbird_setup_key_stops_the_run_saying_to_use_a_netbird_pat(sb, services, make_netbird):
    """NB-06, SEC-09: the NetBird service's auth names a netbird-setup-key (a key the user made): the
    run stops, saying it would enter the container and to use a netbird-pat; the key is handed to no one."""
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps({"nb": {"type": "netbird-setup-key", "key": "USER-MADE-KEY"}}))
    path.chmod(0o600)
    services(make_netbird())
    run = sb.plugin("vpn")
    run.dies("netbird-pat")
    assert "container" in run.err, run.err
    assert not any("USER-MADE-KEY" in e for e in run.spec)


@needs_tun
def test_NB_14_SEC_10_the_minted_setup_key_is_a_file_of_its_own_in_run_credentials_never_a_variable(
        sb, api, nb_pat, services, make_netbird, hosted):
    """NB-14, SEC-10: the setup key minted from the netbird-pat reaches the container only as a file
    of its own in /run/credentials (mounted read-only), never as a variable."""
    from support.plugins import credentials_of
    nb_pat(api)
    services(make_netbird())
    stage = hosted("vpn")
    minted = [f"MINTED-KEY-{key_id}" for key_id in api.keys]
    assert len(minted) == 1, minted
    entries = stage.spec.entries
    assert not any(e.startswith("env:") and minted[0] in e for e in entries), \
        "NB-14: the setup key is handed over in a variable"
    files = [n for n, v in credentials_of(stage).items() if v.strip() == minted[0]]
    assert len(files) == 1, f"NB-14: no file of /run/credentials holds the setup key alone: {credentials_of(stage)}"
    assert any(e.startswith("mount:ro:/run/credentials:") for e in entries)


# --- NB-12, NB-13 ----------------------------------------------------------------------------------

@needs_tun
def test_NB_12_a_failed_enrolment_goes_on_without_the_mesh_and_briefs_the_agent(sb, api, nb_pat, services, make_netbird,
                                                                              hosted, booted):
    """NB-12: `netbird up` fails: the boot goes on, and the agent is briefed that the mesh's hosts are
    not reachable."""
    nb_pat(api)
    services(make_netbird())
    boot = booted(hosted("vpn"), nb_up_fails=True)
    boot.run.ok()
    assert boot.up is not None, "netbird up never ran"
    assert "BOOT-GOES-ON" in boot.run.out
    assert "not reachable" in boot.run.prompt.lower(), boot.run.prompt


@needs_tun
def test_NB_13_an_enrolled_peer_briefs_the_agent_on_its_name_and_the_meshs_hosts(sb, api, nb_pat, services, make_netbird,
                                                                                hosted, booted):
    """NB-13: enrolled: the agent is briefed on its peer name, and that the mesh's hosts are reachable
    by their NetBird names as far as NetBird's access policies allow."""
    nb_pat(api)
    services(make_netbird())
    boot = booted(hosted("vpn"))
    boot.run.ok()
    brief = boot.run.prompt
    assert "sandbox-abc123" in brief, brief
    assert "reachable by their NetBird name" in brief, brief
    assert "access polic" in brief, brief
    assert "not reachable" not in brief.lower()


# --- NB-14, CRED-02 --------------------------------------------------------------------------------

@needs_tun
def test_NB_14_CRED_02_the_setup_key_is_put_with_the_credentials_service(sb, api, nb_pat, services, make_netbird, hosted):
    """NB-14, CRED-02: the minted setup key is put with the credentials service: the /run/credentials
    mounted read-only is the run's credentials directory under $HOME/.local/state/claude-sandbox/credentials,
    and the key's file there is its owner's alone (mode 0600)."""
    import os
    from pathlib import Path
    nb_pat(api)
    services(make_netbird())
    stage = hosted("vpn")
    minted = [f"MINTED-KEY-{key_id}" for key_id in api.keys]
    assert len(minted) == 1, minted
    root = (Path(os.environ["HOME"]) / ".local/state/claude-sandbox/credentials").resolve()
    mounts = [Path(e.rsplit(":", 1)[1]) for e in stage.spec.entries if e.startswith("mount:ro:/run/credentials:")]
    assert mounts, f"NB-14: no /run/credentials is mounted read-only: {stage.spec.entries}"
    served = [m for m in mounts if m.resolve().is_relative_to(root)]
    assert served, f"CRED-02: /run/credentials is not the credentials service's directory under {root}: {mounts}"
    files = [f for m in served for f in m.iterdir() if f.read_text().strip() == minted[0]]
    assert len(files) == 1, f"CRED-02: the credentials service's directory holds no file of the setup key alone: {served}"
    assert files[0].stat().st_mode & 0o777 == 0o600, f"CRED-02: {files[0]} is not mode 0600"
