"""plugins/netbird: the tun device, the authentication NB_AUTH names, the setup key minted with a
netbird-pat and its teardown (plugin.py), the briefing."""
import http.server
import json
import os
import re
import socketserver
import threading

import pytest
from support.harness import load, stage

fake = load("plugins/netbird/tests/fake_netbird.py")
nb = load("plugins/netbird/plugin.py")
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
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)
    return str(path)


def pat(sb, api, **more):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": api.url + "/", **more}})


def mint(sb, groups, expiry="300"):
    """The run's key minted as start() mints it, with the PAT of the authentication "nb": (Api, id, key)."""
    _, key, url = nb.read_auth({**sb.env, "NB_AUTH": "nb"})
    netbird = nb.Api(url, key, "nb")
    return (netbird, *nb.mint_setup_key(netbird, groups, expiry, "sandbox-abc123"))


class Died(Exception):
    pass


class Run:
    """A stand-in for the run's context, start()'s: what it is handed (spec), the credentials it
    registers (credentials: {name: (interval, mint)}), the exit hooks it registers (exits), its
    refusal (Died)."""

    def __init__(self, env, config):
        self.env, self._config, self.spec, self.exits, self.credentials = env, config, [], [], {}

    def config(self, filter=".", default=None):
        value = self._config.get(filter.lstrip("."))
        return default if value is None else value

    def die(self, message):
        raise Died(message)

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def on_exit(self, fn):
        self.exits.append(fn)

    def register_credential(self, name, interval, mint):
        self.spec.append(f"credential:{name}")
        self.credentials[name] = (interval, mint)


@pytest.fixture
def started(sb, monkeypatch, tmp_path):
    """start(run) with `config` (netbird's section) and `env`, a tun device there (TUN): its Run."""
    tun = tmp_path / "tun"
    tun.write_text("")
    monkeypatch.setattr(nb, "TUN", str(tun))

    def run(config, **env):
        r = Run({**sb.env, "NB_AUTH": "nb", **env}, config)
        nb.start(r)
        return r
    return run


# --- the authentication ---------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["netbird-pat", "netbird-setup-key"])
def test_reads_either_type(sb, kind):
    auth_file(sb, {"nb": {"type": kind, "key": "k-1", "managementUrl": "https://nb.example"}})
    assert nb.read_auth({**sb.env, "NB_AUTH": "nb"}) == (kind, "k-1", "https://nb.example")


def test_AUTH_19_reads_the_entry_from_auth_json_in_the_settings_directory_not_SANDBOX_AUTH_FILE(sb):
    """AUTH-02, AUTH-19: the file is auth.json in SANDBOX_SETTINGS_DIR; no other variable names it."""
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "from-the-settings-dir"}})
    decoy = sb.tmp / "decoy.json"
    decoy.write_text(json.dumps({"nb": {"type": "netbird-setup-key", "key": "decoy"}}))
    decoy.chmod(0o600)
    assert nb.read_auth({**sb.env, "NB_AUTH": "nb", "SANDBOX_AUTH_FILE": str(decoy)})[1] == "from-the-settings-dir"


@pytest.mark.parametrize("entries, message", [
    ({}, "no authentication 'nb'"),
    ({"nb": {"type": "api-key", "key": "x"}}, "is a api-key, not a netbird-pat or a netbird-setup-key"),
    ({"nb": {"key": "x"}}, "is a entry without a type, not a netbird-pat"),
    ({"nb": {"type": "netbird-pat"}}, "lacks key"),
])
def test_refuses_a_wrong_entry(sb, entries, message):
    auth_file(sb, entries)
    with pytest.raises(ValueError, match=message):
        nb.read_auth({**sb.env, "NB_AUTH": "nb"})


def test_refuses_an_auth_file_others_can_read(sb):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT}}, mode=0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        nb.read_auth({**sb.env, "NB_AUTH": "nb"})


@pytest.mark.parametrize("text, message", [(None, "there are no authentications at"), ("{", "are not valid JSON"),
                                           ("[]", "are not valid JSON")])
def test_refuses_a_missing_or_broken_auth_file(sb, text, message):
    path = sb.tmp / "auth.json"
    if text is not None:
        path.write_text(text)
        path.chmod(0o600)
    with pytest.raises(ValueError, match=message):
        nb.read_auth({**sb.env, "SANDBOX_SETTINGS_DIR": str(path.parent), "NB_AUTH": "nb"})


def test_refuses_without_a_settings_dir_rather_than_falling_back_to_home(sb, tmp_path):
    home = tmp_path / "home"
    (home / ".config/claude-sandbox").mkdir(parents=True)
    fallback = home / ".config/claude-sandbox/auth.json"
    fallback.write_text(json.dumps({"nb": {"type": "netbird-pat", "key": PAT}}))
    fallback.chmod(0o600)
    env = {k: v for k, v in sb.env.items() if k != "SANDBOX_SETTINGS_DIR"}
    with pytest.raises(ValueError, match="SANDBOX_SETTINGS_DIR is not set"):
        nb.read_auth({**env, "HOME": str(home), "NB_AUTH": "nb"})


# --- a netbird-pat: the key it mints ----------------------------------------------------------

def test_mints_a_single_use_ephemeral_short_lived_key_for_the_groups(sb, api):
    pat(sb, api)
    _, key_id, key = mint(sb, ["sandboxes", "g-ci"])
    assert (key_id, key) == ("k1", "MINTED-KEY-k1")
    post = next(r for r in api.requests if r["method"] == "POST")
    assert post["path"] == "/api/setup-keys"
    assert {**post["body"], "auto_groups": sorted(post["body"]["auto_groups"])} == {
        "name": "sandbox-abc123", "type": "one-off", "expires_in": 300, "auto_groups": ["g-ci", "g-sbx"],
        "usage_limit": 1, "ephemeral": True}
    assert {r["auth"] for r in api.requests} == {f"Token {PAT}"}


@pytest.mark.parametrize("groups, expiry, message", [
    ([], "300", "needs .plugins\\[\"netbird\"\\].groups"),
    (["ci", ""], "300", "needs .plugins\\[\"netbird\"\\].groups"),
    ("ci", "300", "needs .plugins\\[\"netbird\"\\].groups"),
    (["sandboxes", "nope"], "300", "no group nope"),
    (["ci"], "0", "NB_KEY_EXPIRY must be 60 to 86400"),
    (["ci"], "86401", "NB_KEY_EXPIRY must be 60 to 86400"),
    (["ci"], "5m", "NB_KEY_EXPIRY must be 60 to 86400"),
])
def test_refuses_what_would_make_a_wider_key(sb, api, groups, expiry, message):
    pat(sb, api)
    with pytest.raises(ValueError, match=message):
        mint(sb, groups, expiry)
    assert not api.keys


@pytest.mark.parametrize("group", [{"name": "noid"}, {"name": "noid", "id": None}, {"name": "noid", "id": ""}])
def test_refuses_a_group_without_an_id(sb, api, group):
    """A group the setting names, listed without an id (missing, null or empty): refused naming it,
    not a KeyError nor a key whose auto_groups hold a null."""
    pat(sb, api)
    api.groups.append(group)
    with pytest.raises(ValueError, match=f"the group noid at {api.url}/api has no id"):
        mint(sb, ["sandboxes", "noid"])
    assert not api.keys


def test_a_too_deeply_nested_answer_fails_the_run_with_the_usual_message(sb, api):
    pat(sb, api)
    api.raw["GET /api/groups"] = b"[" * 100000
    with pytest.raises(ValueError, match="could not list the groups at .*: GET /groups: its answer is not JSON"):
        mint(sb, ["ci"])


def test_a_refused_pat_fails_the_run(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "nbp_wrong", "managementUrl": api.url}})
    with pytest.raises(ValueError, match="could not list the groups at .* \\(is the netbird-pat 'nb' valid\\?\\): "
                                         "GET /groups: HTTP Error 401: Unauthorized") as e:
        mint(sb, ["ci"])
    assert "nbp_wrong" not in str(e.value)


def test_a_failed_create_fails_the_run(sb, api):
    pat(sb, api)
    api.fail["POST /api/setup-keys"] = 500
    with pytest.raises(ValueError, match="could not create a setup key at .*: POST /setup-keys: HTTP Error 500") as e:
        mint(sb, ["ci"])
    assert PAT not in str(e.value)


def test_refuses_a_pat_that_could_break_out_of_its_header(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": 'x"\nurl = "http://evil', "managementUrl": api.url}})
    with pytest.raises(ValueError, match="characters no NetBird token has"):
        mint(sb, ["ci"])
    assert not api.requests


def test_the_pat_follows_no_redirect(sb, api):
    """The PAT goes to the management server alone, never where it redirects to."""
    class Moved(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", api.url + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    mover = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Moved)
    threading.Thread(target=mover.serve_forever, daemon=True).start()
    try:
        auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": f"http://127.0.0.1:{mover.server_port}"}})
        with pytest.raises(ValueError, match="could not list the groups"):
            mint(sb, ["ci"])
    finally:
        mover.shutdown()
    assert not api.requests


# --- a netbird-pat: the teardown --------------------------------------------------------------

def test_teardown_deletes_the_key_and_the_runs_peer_only(sb, api):
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    netbird, key_id, _ = mint(sb, ["ci"])
    nb.teardown(netbird, key_id, "sandbox-abc123")
    assert not api.keys
    assert api.peers == [{"id": "p-other", "name": "laptop"}]
    listed = next(r for r in api.requests if r["method"] == "GET" and r["path"] == "/api/peers")
    assert listed["query"] == {"name": ["sandbox-abc123"]}


@pytest.mark.parametrize("failing", ["DELETE /api/setup-keys", "GET /api/peers", "DELETE /api/peers"])
def test_teardown_logs_what_fails_and_still_succeeds(sb, api, capsys, failing):
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    api.fail[failing] = 500
    netbird, key_id, _ = mint(sb, ["ci"])
    nb.teardown(netbird, key_id, "sandbox-abc123")  # raises nothing
    err = capsys.readouterr().err
    assert "⚠️  netbird: could not" in err and "HTTP Error 500" in err and PAT not in err
    # what did not fail was still done
    assert bool(api.keys) == (failing == "DELETE /api/setup-keys")


def test_teardown_goes_on_to_the_peer_when_an_answer_breaks_off(sb, api, capsys):
    """NB-05: a body that ends early (http.client's IncompleteRead, which urllib lets through) is a
    failed call like any, and the run's peer is still deleted."""
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    netbird, key_id, _ = mint(sb, ["ci"])
    api.truncate.append("DELETE /api/setup-keys")
    nb.teardown(netbird, key_id, "sandbox-abc123")
    assert f"could not delete setup key {key_id} at {api.url}/api (DELETE /setup-keys/k1: IncompleteRead" in capsys.readouterr().err
    assert api.calls()[-2:] == ["GET /api/peers", "DELETE /api/peers/p-run"]
    assert api.peers == [{"id": "p-other", "name": "laptop"}]


def test_teardown_goes_on_to_the_peer_when_an_answer_is_too_deeply_nested(sb, api, capsys):
    """NB-05: an answer too deeply nested to parse is a failed call like any, not a RecursionError
    that skips the peer."""
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    netbird, key_id, _ = mint(sb, ["ci"])
    api.raw["DELETE /api/setup-keys"] = b"[" * 100000
    nb.teardown(netbird, key_id, "sandbox-abc123")
    assert "(DELETE /setup-keys/k1: its answer is not JSON)" in capsys.readouterr().err
    assert api.peers == [{"id": "p-other", "name": "laptop"}]


def test_teardown_takes_a_peers_object_by_its_values(sb, api, capsys):
    """/peers answered as an object: its values are the peers (as the bash took them); still only
    the run's, by its exact name and with an id."""
    pat(sb, api)
    netbird, key_id, _ = mint(sb, ["ci"])
    api.raw["GET /api/peers"] = json.dumps({
        "a": {"id": "p-run", "name": "sandbox-abc123"}, "b": {"id": "p-other", "name": "laptop"},
        "c": {"id": "p-near", "name": "sandbox-abc1234"}, "d": {"name": "sandbox-abc123"}, "e": "p-x"}).encode()
    nb.teardown(netbird, key_id, "sandbox-abc123")
    assert "⚠️" not in capsys.readouterr().err
    assert [c for c in api.calls() if c.startswith("DELETE /api/peers")] == ["DELETE /api/peers/p-run"]


def test_teardown_warns_of_a_peers_answer_neither_list_nor_object(sb, api, capsys):
    pat(sb, api)
    netbird, key_id, _ = mint(sb, ["ci"])
    api.raw["GET /api/peers"] = b'"sandbox-abc123"'
    nb.teardown(netbird, key_id, "sandbox-abc123")
    assert "(GET /peers: its answer is not a list of peers)" in capsys.readouterr().err
    assert not [c for c in api.calls() if c.startswith("DELETE /api/peers")]


def test_teardown_with_a_bad_port_warns_of_each_step_and_ends(capsys):
    """http.client's InvalidURL, which urllib lets through: said, and the hook still ends well."""
    nb.teardown(nb.Api("http://127.0.0.1:abc", PAT, "nb"), "k1", "sandbox-abc123")
    err = capsys.readouterr().err
    assert "could not delete setup key k1 at http://127.0.0.1:abc/api (DELETE /setup-keys/k1: InvalidURL: nonnumeric port: 'abc')" in err
    assert "could not list the peers at http://127.0.0.1:abc/api to delete sandbox-abc123 (GET /peers" in err


@pytest.mark.parametrize("url, why", [("http://127.0.0.1:abc", "nonnumeric port: 'abc'"),
                                      ("nb.example", "unknown url type"), ("broken", "IncompleteRead"),
                                      ("not http", "BadStatusLine: garbage"), ("not json", "its answer is not JSON"),
                                      ("not a list", "its answer is not a list of groups")])
def test_a_failed_call_at_startup_gives_the_usual_message_with_why(sb, api, url, why):
    """Whatever the call failed of, the run stops with "could not list the groups at …" and why."""
    servers = []
    if url == "broken":
        api.truncate.append("GET /api/groups")
        url = api.url
    elif url in ("not http", "not json", "not a list"):
        answer = {"not http": b"garbage\r\n\r\n", "not json": b"HTTP/1.0 200 OK\r\n\r\n{",
                  "not a list": b'HTTP/1.0 200 OK\r\n\r\n{"id": "g"}'}[url]

        class Raw(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(65536)
                self.request.sendall(answer)
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Raw)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        url = f"http://127.0.0.1:{server.server_address[1]}"
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": url}})
    try:
        with pytest.raises(ValueError, match=f"could not list the groups at .*: GET /groups: .*{re.escape(why)}") as e:
            mint(sb, ["ci"])
    finally:
        for server in servers:
            server.shutdown()
    assert PAT not in str(e.value)


# --- start(): what the container is handed ----------------------------------------------------

def test_a_pat_hands_the_container_only_the_minted_key_and_tears_down_on_exit(sb, api, started):
    """NB-03..NB-05: the PAT stays in this process, handed to nothing."""
    pat(sb, api)
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = started({"groups": ["sandboxes"]}, NB_KEY_EXPIRY="120")
    assert run.spec == ["feature:tun", "credential:netbird-setup-key", f"env:NB_MANAGEMENT_URL={api.url}/",
                        "env:NB_HOSTNAME=sandbox-abc123"]
    assert PAT not in "".join(run.spec) and PAT not in json.dumps(run.env)
    assert api.requests[1]["body"]["expires_in"] == 120
    [exit_hook] = run.exits
    exit_hook()
    assert api.calls()[-3:] == ["DELETE /api/setup-keys/k1", "GET /api/peers", "DELETE /api/peers/p-run"]


def test_a_pats_key_lives_600_seconds_by_default_and_the_peer_takes_its_name(sb, api, started):
    pat(sb, api)
    run = started({"groups": ["ci"]}, NB_HOSTNAME="peer")
    assert api.requests[1]["body"] == {"name": "peer", "type": "one-off", "expires_in": 600, "auto_groups": ["g-ci"],
                                       "usage_limit": 1, "ephemeral": True}
    assert run.spec[-1] == "env:NB_HOSTNAME=peer"


def test_NB_14_the_minted_key_is_a_credential_of_its_own_never_a_variable(sb, api, started):
    """NB-14: /run/credentials/netbird-setup-key holds the minted key alone; no variable holds it."""
    pat(sb, api)
    run = started({"groups": ["sandboxes"]})
    interval, mint = run.credentials["netbird-setup-key"]
    assert mint() == "MINTED-KEY-k1" and interval >= 60
    assert not any("MINTED-KEY-k1" in e for e in run.spec)


def test_NB_06_a_setup_key_is_refused_saying_to_use_a_netbird_pat_and_nothing_asked(sb, api, started):
    """NB-06: a key the user made would enter the container (SEC-09): the run stops, handing it to no one."""
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "setup-key"}})
    run = Run({**sb.env, "NB_AUTH": "nb", "NB_HOSTNAME": "peer"}, {})
    with pytest.raises(Died, match="container.*Use a netbird-pat"):
        nb.start(run)
    assert not any("setup-key" in e and e.startswith("env:") for e in run.spec)
    assert not run.credentials and not run.exits and not api.requests


@pytest.mark.parametrize("groups, message", [([], "needs .plugins"), (["nope"], "no group nope")])
def test_start_refuses_a_wider_key(sb, api, started, groups, message):
    pat(sb, api)
    with pytest.raises(Died, match=message):
        started({"groups": groups})
    assert not api.keys


def test_start_refuses_a_wrong_authentication(sb, started):
    auth_file(sb, {"nb": {"type": "api-key", "key": "x"}})
    with pytest.raises(Died, match="is a api-key"):
        started({})


def test_start_needs_a_tun_device(sb, monkeypatch, tmp_path):
    monkeypatch.setattr(nb, "TUN", str(tmp_path / "none"))
    with pytest.raises(Died, match="needs .*/none on the host"):
        nb.start(Run({**sb.env, "NB_AUTH": "nb"}, {}))


# --- the host stage ---------------------------------------------------------------------------

needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host")


@needs_tun
def test_a_pat_hands_the_container_only_the_minted_key_and_cleans_up_on_exit(sb, api):
    pat(sb, api)
    sb.config({"plugins": {"netbird": {"auth": "nb", "groups": ["sandboxes"], "keyExpiry": 120}}})
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = sb.plugin("netbird").ok()
    assert run.features == ["tun"]
    assert run.env == {"NB_MANAGEMENT_URL": api.url + "/", "NB_HOSTNAME": "sandbox-abc123"}
    assert PAT not in "".join(run.spec) and PAT not in run.out + run.err
    assert api.requests[1]["body"]["expires_in"] == 120
    # The stage ended, so its exit hooks ran.
    assert api.calls()[-3:] == ["DELETE /api/setup-keys/k1", "GET /api/peers", "DELETE /api/peers/p-run"]
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_06_a_setup_key_stops_the_host_stage(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "setup-key"}})
    sb.config({"plugins": {"netbird": {"auth": "nb", "hostname": "peer"}}})
    run = sb.plugin("netbird")
    run.dies("netbird-pat")
    assert not api.requests


@needs_tun
def test_a_refused_pat_stops_the_run_naming_the_plugin(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "nbp_wrong", "managementUrl": api.url}})
    sb.config({"plugins": {"netbird": {"auth": "nb", "groups": ["ci"]}}})
    sb.plugin("netbird").dies("Plugin 'netbird': could not list the groups")


@pytest.mark.skipif(os.path.exists("/dev/net/tun"), reason="this host has /dev/net/tun")
def test_netbird_needs_a_tun_device(sb):
    sb.plugin("netbird", NB_AUTH="nb").dies("needs /dev/net/tun")


# --- the briefing -----------------------------------------------------------------------------

@pytest.mark.parametrize("enrolled, phrase", [("1", "NetBird peer named sandbox-abc123"),
                                              ("0", "failed to join its NetBird mesh")])
def test_netbird_briefing(sb, enrolled, phrase):
    assert phrase in stage(sb, "netbird", NB_ENROLLED=enrolled, NB_PEER_NAME="sandbox-abc123").prompt


# --- root-init.sh -----------------------------------------------------------------------------

def test_NB_14_the_root_stage_enrols_with_the_key_in_run_credentials_not_a_variable(sb, short_tmp):
    """NB-14: root-init.sh takes the setup key from /run/credentials/netbird-setup-key; a
    NB_SETUP_KEY in its environment is not used."""
    import socket
    from support.harness import REPO
    creds = sb.tmp / "credentials"
    creds.mkdir()
    (creds / "netbird-setup-key").write_text("KEY-FROM-FILE")
    sock_path = short_tmp / "nb.sock"
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(sock_path))
    argv = sb.tmp / "up.argv"
    sb.stub("netbird", f'[ "$1" = up ] && printf "%s\\n" "$@" >"{argv}"\nexit 0\n')
    script = (REPO / "plugins/netbird/root-init.sh").read_text().replace("/run/credentials", str(creds)) \
        .replace("/var/run/netbird.sock", str(sock_path)).replace("/var/log/netbird.log", str(sb.tmp / "nb.log"))
    copy = sb.tmp / "root-init.sh"
    copy.write_text(script)
    try:
        sb.sh(f". {copy}", NB_SETUP_KEY="KEY-FROM-VARIABLE", NB_HOSTNAME="peer").ok()
    finally:
        sock.close()
    up = argv.read_text().splitlines()
    assert up[up.index("--setup-key") + 1] == "KEY-FROM-FILE"
