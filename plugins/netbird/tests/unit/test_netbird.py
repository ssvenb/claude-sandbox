"""plugins/netbird: the tun device, the authentication NB_AUTH names, the setup key minted with a
netbird-pat and its teardown, the briefing."""
import json
import os
import shutil

import pytest
from support.harness import load, stage

fake = load("plugins/netbird/tests/fake_netbird.py")
PAT = fake.PAT


@pytest.fixture
def api():
    server = fake.NetBird()
    yield server
    server.shutdown()


def auth_file(sb, entries: dict, mode: int = 0o600) -> str:
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(mode)
    sb.env["SANDBOX_AUTH_FILE"] = str(path)
    return str(path)


def functions(sb, snippet: str, **env):
    """host/setup-key.sh's functions, in a host stage's shell."""
    return sb.bash(f". plugins/netbird/host/setup-key.sh\n{snippet}", **env)


def pat(sb, api, **more):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": api.url + "/", **more}})


MINT = """netbird_read_auth
netbird_mint_setup_key "$GROUPS" "$EXPIRY" sandbox-abc123
echo "id=$NB_SETUP_KEY_ID key=$_nb_setup_key"
"""


# --- the authentication ---------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["netbird-pat", "netbird-setup-key"])
def test_reads_either_type(sb, kind):
    auth_file(sb, {"nb": {"type": kind, "key": "k-1", "managementUrl": "https://nb.example"}})
    run = functions(sb, 'netbird_read_auth; echo "$NB_AUTH_TYPE $_nb_key $_nb_management_url"', NB_AUTH="nb").ok()
    assert run.out.strip() == f"{kind} k-1 https://nb.example"


@pytest.mark.parametrize("entries, message", [
    ({}, "no authentication 'nb'"),
    ({"nb": {"type": "api-key", "key": "x"}}, "is a api-key, not a netbird-pat or a netbird-setup-key"),
    ({"nb": {"type": "netbird-pat"}}, "lacks key"),
])
def test_refuses_a_wrong_entry(sb, entries, message):
    auth_file(sb, entries)
    functions(sb, "netbird_read_auth", NB_AUTH="nb").dies(message)


def test_refuses_an_auth_file_others_can_read(sb):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT}}, mode=0o644)
    functions(sb, "netbird_read_auth", NB_AUTH="nb").dies("chmod 600")


# --- a netbird-pat: the key it mints ----------------------------------------------------------

def test_mints_a_single_use_ephemeral_short_lived_key_for_the_groups(sb, api):
    pat(sb, api)
    run = functions(sb, MINT, NB_AUTH="nb", GROUPS='["sandboxes", "g-ci"]', EXPIRY="300").ok()
    assert run.out.strip() == "id=k1 key=MINTED-KEY-k1"
    post = next(r for r in api.requests if r["method"] == "POST")
    assert post["path"] == "/api/setup-keys"
    assert {**post["body"], "auto_groups": sorted(post["body"]["auto_groups"])} == {
        "name": "sandbox-abc123", "type": "one-off", "expires_in": 300, "auto_groups": ["g-ci", "g-sbx"],
        "usage_limit": 1, "ephemeral": True}
    assert {r["auth"] for r in api.requests} == {f"Token {PAT}"}


def test_the_pat_is_neither_on_a_command_line_nor_exported(sb, api):
    pat(sb, api)
    log = sb.tmp / "curl-args"
    sb.stub("curl", f'printf "%s\\n" "$*" >>"{log}"\nexec "{shutil.which("curl")}" "$@"\n')
    run = functions(sb, MINT + "env", NB_AUTH="nb", GROUPS='["ci"]', EXPIRY="300").ok()
    assert "/api/setup-keys" in log.read_text() and PAT not in log.read_text()
    assert PAT not in run.out


@pytest.mark.parametrize("groups, expiry, message", [
    ("[]", "300", "needs .plugins[\"netbird\"].groups"),
    ('["sandboxes", "nope"]', "300", "no group nope"),
    ('["ci"]', "0", "NB_KEY_EXPIRY must be 60 to 86400"),
    ('["ci"]', "5m", "NB_KEY_EXPIRY must be 60 to 86400"),
])
def test_refuses_what_would_make_a_wider_key(sb, api, groups, expiry, message):
    pat(sb, api)
    functions(sb, MINT, NB_AUTH="nb", GROUPS=groups, EXPIRY=expiry).dies(message)
    assert not api.keys


def test_a_refused_pat_fails_the_run(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "nbp_wrong", "managementUrl": api.url}})
    functions(sb, MINT, NB_AUTH="nb", GROUPS='["ci"]', EXPIRY="300").dies("could not list the groups")


def test_refuses_a_pat_that_could_break_out_of_the_curl_config(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": 'x"\nurl = "http://evil', "managementUrl": api.url}})
    functions(sb, MINT, NB_AUTH="nb", GROUPS='["ci"]', EXPIRY="300").dies("characters no NetBird token has")
    assert not api.requests


# --- a netbird-pat: the teardown --------------------------------------------------------------

def test_teardown_deletes_the_key_and_the_runs_peer_only(sb, api):
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    functions(sb, MINT + "NB_PEER_NAME=sandbox-abc123 netbird_teardown", NB_AUTH="nb", GROUPS='["ci"]', EXPIRY="300").ok()
    assert not api.keys
    assert api.peers == [{"id": "p-other", "name": "laptop"}]
    listed = next(r for r in api.requests if r["method"] == "GET" and r["path"] == "/api/peers")
    assert listed["query"] == {"name": ["sandbox-abc123"]}


@pytest.mark.parametrize("failing", ["DELETE /api/setup-keys", "GET /api/peers", "DELETE /api/peers"])
def test_teardown_logs_what_fails_and_still_succeeds(sb, api, failing):
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    api.fail[failing] = 500
    run = functions(sb, MINT + "NB_PEER_NAME=sandbox-abc123 netbird_teardown; echo after", NB_AUTH="nb",
                    GROUPS='["ci"]', EXPIRY="300").ok()
    assert "⚠️  netbird: could not" in run.err and run.out.endswith("after\n")
    # what did not fail was still done
    assert bool(api.keys) == (failing == "DELETE /api/setup-keys")


# --- host.sh ----------------------------------------------------------------------------------

needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host")


@needs_tun
def test_a_pat_hands_the_container_only_the_minted_key_and_cleans_up_on_exit(sb, api):
    pat(sb, api)
    sb.config({"plugins": {"netbird": {"auth": "nb", "groups": ["sandboxes"], "keyExpiry": 120}}})
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = sb.plugin("netbird").ok()
    assert run.features == ["tun"]
    assert run.env == {"NB_SETUP_KEY": "MINTED-KEY-k1", "NB_MANAGEMENT_URL": api.url + "/",
                       "NB_HOSTNAME": "sandbox-abc123"}
    assert PAT not in "".join(run.spec)
    assert api.requests[1]["body"]["expires_in"] == 120
    # The stage's shell ended, so its exit hooks ran.
    assert api.calls()[-3:] == ["DELETE /api/setup-keys/k1", "GET /api/peers", "DELETE /api/peers/p-run"]
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_a_setup_key_is_handed_over_as_is(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "setup-key"}})
    sb.config({"plugins": {"netbird": {"auth": "nb", "hostname": "peer"}}})
    run = sb.plugin("netbird").ok()
    assert run.features == ["tun"]  # the broker's tun: the device and NET_ADMIN, in the container's own netns
    assert run.env == {"NB_SETUP_KEY": "setup-key", "NB_HOSTNAME": "peer"}
    assert not api.requests


@pytest.mark.skipif(os.path.exists("/dev/net/tun"), reason="this host has /dev/net/tun")
def test_netbird_needs_a_tun_device(sb):
    sb.plugin("netbird", NB_AUTH="nb").dies("needs /dev/net/tun")


# --- the briefing -----------------------------------------------------------------------------

@pytest.mark.parametrize("enrolled, phrase", [("1", "NetBird peer named sandbox-abc123"),
                                              ("0", "failed to join its NetBird mesh")])
def test_netbird_briefing(sb, enrolled, phrase):
    assert phrase in stage(sb, "netbird", NB_ENROLLED=enrolled, NB_PEER_NAME="sandbox-abc123").prompt
