"""plugins/vpn's NetBird service (netbird.py): its settings, the setup key minted with a netbird-pat
and its teardown, what start() hands the container; the briefing and the root stage."""
import http.server
import json
import os
import re
import socketserver
import threading

import pytest
from support.harness import load, stage

fake = load("plugins/vpn/tests/acceptance/fake_netbird.py")
nb = load("plugins/vpn/netbird.py")
vpn = load("plugins/vpn/plugin.py")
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


def mint(sb, groups, expiry=300):
    """The run's key minted as start() mints it, with the PAT of the authentication "nb": (Api, id, key)."""
    _, entries = vpn.read_auth(sb.env)
    netbird = nb.Api(entries["nb"]["managementUrl"], entries["nb"]["key"], "nb")
    return (netbird, *nb.mint_setup_key(netbird, groups, expiry, "sandbox-abc123"))


class Died(Exception):
    pass


class Run:
    """A stand-in for the run's context, start()'s: what it is handed (spec), the credentials it puts
    with the credentials service (credentials: {name: data}), the exit hooks it registers (exits),
    its refusal (Died)."""

    def __init__(self, env, config):
        self.env, self._config, self.spec, self.exits, self.credentials = env, config, [], [], {}

    def config(self, filter=".", default=None):
        value = self._config.get(filter.lstrip("."))
        return default if value is None else value

    def die(self, message):
        raise Died(message)

    def runtime(self, op):
        assert op == "runtime.info"
        return {"tun": True}

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def on_exit(self, fn):
        self.exits.append(fn)

    def put_credential(self, name, data):
        self.spec.append(f"credential:{name}")
        self.credentials[name] = data


@pytest.fixture
def started(sb):
    """The vpn plugin's start(run) with one NetBird service (`service`, its auth "nb") and `env`, its
    host with a tun device: its Run."""
    def run(service, **env):
        r = Run({**sb.env, **env}, {"services": [{"type": "netbird", "auth": "nb", **service}]})
        vpn.start(r)
        return r
    return run


# --- the service's settings -------------------------------------------------------------------

@pytest.mark.parametrize("service, message", [
    ({}, "needs groups"),
    ({"groups": []}, "needs groups"),
    ({"groups": ["ci", ""]}, "needs groups"),
    ({"groups": "ci"}, "needs groups"),
    ({"groups": ["ci"], "keyExpiry": 59}, "keyExpiry .* from 60 to 86400, not 59"),
    ({"groups": ["ci"], "keyExpiry": 86401}, "keyExpiry .* not 86401"),
    ({"groups": ["ci"], "keyExpiry": "600"}, "keyExpiry .* not \"600\""),
    ({"groups": ["ci"], "keyExpiry": True}, "keyExpiry .* not true"),
    ({"groups": ["ci"], "keyExpiry": 1.5}, "keyExpiry .* not 1.5"),
    ({"groups": ["ci"], "hostname": 7}, "hostname .* not 7"),
])
def test_check_refuses_settings_that_would_make_a_wider_or_wrong_key(sb, service, message):
    """NB-08, NB-09: the groups and the key's lifetime, checked before anything is asked."""
    with pytest.raises(ValueError, match=message):
        nb.check(Run(sb.env, {}), service, "nb", {"type": "netbird-pat", "key": PAT})


def test_check_takes_the_defaults(sb):
    """NB-02, NB-03: no keyExpiry is 600 s, no hostname sandbox-<RUN_ID>."""
    checked = nb.check(Run(sb.env, {}), {"groups": ["ci"]}, "nb", {"type": "netbird-pat", "key": PAT, "managementUrl": "u"})
    assert {k: checked[k] for k in ("expiry", "peer", "groups", "managementUrl")} == {
        "expiry": 600, "peer": "sandbox-abc123", "groups": ["ci"], "managementUrl": "u"}


def test_check_needs_a_run_id_without_a_hostname(sb):
    env = {k: v for k, v in sb.env.items() if k != "RUN_ID"}
    with pytest.raises(ValueError, match="RUN_ID"):
        nb.check(Run(env, {}), {"groups": ["ci"]}, "nb", {"type": "netbird-pat", "key": PAT})


@pytest.mark.parametrize("entry, message", [
    ({"type": "netbird-setup-key", "key": "k"}, "would enter the container.*Use a netbird-pat"),
    ({"type": "netbird-pat"}, "lacks key"),
])
def test_check_refuses_a_setup_key_or_a_pat_without_its_key(sb, entry, message):
    with pytest.raises(ValueError, match=message):
        nb.check(Run(sb.env, {}), {"groups": ["ci"]}, "nb", entry)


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
    assert "⚠️  vpn: netbird: could not" in err and "HTTP Error 500" in err and PAT not in err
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
    run = started({"groups": ["sandboxes"], "keyExpiry": 120})
    assert run.spec == ["feature:tun", "credential:netbird-setup-key", f"env:NB_MANAGEMENT_URL={api.url}/",
                        "env:NB_HOSTNAME=sandbox-abc123", "env:VPN_SERVICES=netbird"]
    assert PAT not in "".join(run.spec) and PAT not in json.dumps(run.env)
    assert api.requests[1]["body"]["expires_in"] == 120
    [exit_hook] = run.exits
    exit_hook()
    assert api.calls()[-3:] == ["DELETE /api/setup-keys/k1", "GET /api/peers", "DELETE /api/peers/p-run"]


def test_a_pats_key_lives_600_seconds_by_default_and_the_peer_takes_its_name(sb, api, started):
    pat(sb, api)
    run = started({"groups": ["ci"], "hostname": "peer"})
    assert api.requests[1]["body"] == {"name": "peer", "type": "one-off", "expires_in": 600, "auto_groups": ["g-ci"],
                                       "usage_limit": 1, "ephemeral": True}
    assert "env:NB_HOSTNAME=peer" in run.spec


def test_NB_14_the_minted_key_is_a_credential_of_its_own_never_a_variable(sb, api, started):
    """NB-14, CRED-02: /run/credentials/netbird-setup-key holds the minted key alone, put with the
    credentials service; no variable holds it."""
    pat(sb, api)
    run = started({"groups": ["sandboxes"]})
    assert run.credentials == {"netbird-setup-key": "MINTED-KEY-k1"}
    assert not any("MINTED-KEY-k1" in e for e in run.spec)


def test_NB_06_a_setup_key_is_refused_saying_to_use_a_netbird_pat_and_nothing_asked(sb, api, started):
    """NB-06: a key the user made would enter the container (SEC-09): the run stops, handing it to no one."""
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "setup-key"}})
    with pytest.raises(Died, match="container.*Use a netbird-pat"):
        started({"hostname": "peer"})
    assert not api.requests


@pytest.mark.parametrize("groups, message", [([], "needs groups"), (["nope"], "no group nope")])
def test_start_refuses_a_wider_key(sb, api, started, groups, message):
    pat(sb, api)
    with pytest.raises(Died, match=message):
        started({"groups": groups})
    assert not api.keys


# --- the host stage ---------------------------------------------------------------------------

needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host")


@needs_tun
def test_a_pat_hands_the_container_only_the_minted_key_and_cleans_up_on_exit(sb, api):
    pat(sb, api)
    sb.config({"plugins": {"vpn": {"services": [{"type": "netbird", "auth": "nb", "groups": ["sandboxes"], "keyExpiry": 120}]}}})
    api.peers.append({"id": "p-run", "name": "sandbox-abc123"})
    run = sb.plugin("vpn").ok()
    assert run.features == ["tun"]
    assert run.env == {"NB_MANAGEMENT_URL": api.url + "/", "NB_HOSTNAME": "sandbox-abc123", "VPN_SERVICES": "netbird"}
    assert PAT not in "".join(run.spec) and PAT not in run.out + run.err
    assert api.requests[1]["body"]["expires_in"] == 120
    # The stage ended, so its exit hooks ran.
    assert api.calls()[-3:] == ["DELETE /api/setup-keys/k1", "GET /api/peers", "DELETE /api/peers/p-run"]
    assert not api.keys and [p["id"] for p in api.peers] == ["p-other"]


@needs_tun
def test_NB_06_a_setup_key_stops_the_host_stage(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-setup-key", "key": "setup-key"}})
    sb.config({"plugins": {"vpn": {"services": [{"type": "netbird", "auth": "nb", "hostname": "peer"}]}}})
    run = sb.plugin("vpn")
    run.dies("netbird-pat")
    assert not api.requests


@needs_tun
def test_a_refused_pat_stops_the_run_naming_the_plugin(sb, api):
    auth_file(sb, {"nb": {"type": "netbird-pat", "key": "nbp_wrong", "managementUrl": api.url}})
    sb.config({"plugins": {"vpn": {"services": [{"type": "netbird", "auth": "nb", "groups": ["ci"]}]}}})
    sb.plugin("vpn").dies("Plugin 'vpn': could not list the groups")


# --- the briefing -----------------------------------------------------------------------------

@pytest.mark.parametrize("enrolled, phrase", [("1", "NetBird peer named sandbox-abc123"),
                                              ("0", "failed to join its NetBird mesh")])
def test_netbird_briefing(sb, enrolled, phrase):
    assert phrase in stage(sb, "vpn", VPN_SERVICES="netbird", NB_ENROLLED=enrolled, NB_PEER_NAME="sandbox-abc123").prompt


def test_no_netbird_service_no_netbird_briefing(sb):
    assert "NetBird" not in stage(sb, "vpn", VPN_SERVICES="", NB_ENROLLED="1", NB_PEER_NAME="p").prompt


# --- the root stage -----------------------------------------------------------------------------

@pytest.fixture
def root_stage(sb, short_tmp):
    """`root_stage(resolv, **env)`: netbird-root.sh run with a resolv.conf that says `resolv`, its programs stood in for: (the words of `netbird up`, what the
    dnsmasq it starts was told, what it said)."""
    import socket
    from support.harness import REPO
    creds, resolv_conf, conf, argv, sock_path = sb.tmp / "credentials", sb.tmp / "resolv.conf", sb.tmp / "dns.conf", sb.tmp / "up.argv", short_tmp / "nb.sock"
    creds.mkdir()
    (creds / "netbird-setup-key").write_text("KEY-FROM-FILE")
    script = (REPO / "plugins/vpn/container/netbird-root.sh").read_text()
    for path, instead in (("/run/credentials", creds), ("/var/run/netbird.sock", sock_path), ("/var/log/netbird.log", sb.tmp / "nb.log"),
                          ("/etc/dnsmasq-netbird.conf", conf), ("/etc/resolv.conf", resolv_conf)):
        assert path in script
        script = script.replace(path, str(instead))
    (sb.tmp / "root-init.sh").write_text(script)
    sb.stub("netbird", f'[ "$1" = up ] && printf "%s\\n" "$@" >"{argv}"\nexit 0\n')
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(sock_path))

    def run(resolv="nameserver 127.0.0.11\n", dnsmasq=0, **env):
        sb.stub("dnsmasq", f"exit {dnsmasq}\n")
        resolv_conf.write_text(resolv)
        said = sb.sh(f". {sb.tmp / 'root-init.sh'}", NB_HOSTNAME="peer", **env).ok()
        return argv.read_text().splitlines(), conf.read_text().splitlines(), said
    yield run
    sock.close()


def test_NB_14_the_root_stage_enrols_with_the_key_in_run_credentials_not_a_variable(root_stage):
    """NB-14: root-init.sh takes the setup key from /run/credentials/netbird-setup-key; a
    NB_SETUP_KEY in its environment is not used."""
    up, _, _ = root_stage(NB_SETUP_KEY="KEY-FROM-VARIABLE")
    assert up[up.index("--setup-key") + 1] == "KEY-FROM-FILE"


def test_NET_02_names_without_a_dot_go_to_the_containers_own_resolvers_and_every_other_to_netbirds(root_stage):
    """An account's DNS server for every name would hide the services': a dnsmasq is asked in the place of NetBird's resolver, which listens beside it."""
    up, told, _ = root_stage("# Docker's\nnameserver 127.0.0.11\n  nameserver\t10.0.0.2 # another\nsearch corp.example\noptions ndots:0\n")
    assert up[up.index("--dns-resolver-address") + 1] == "127.0.0.2:5053"
    assert told == ["listen-address=127.0.0.2", "bind-interfaces", "no-resolv", "no-hosts", "server=127.0.0.2#5053", "server=//127.0.0.11", "server=//10.0.0.2"]


def test_without_that_dnsmasq_netbird_keeps_its_own_resolver_and_it_is_said(root_stage):
    up, _, said = root_stage(dnsmasq=1)
    assert "--dns-resolver-address" not in up and "may not be found by their names" in said.err


def test_NET_02_the_containers_own_networks_are_looked_up_before_whatever_a_vpn_routes(sb):
    """Each network the container is on, in a table asked first; where that fails it is said, and the boot goes on."""
    from support.harness import REPO
    asked = sb.tmp / "asked"
    stage = f'set -e; . "{REPO}/plugins/vpn/root-init.sh"; echo BOOTED'
    routes = '10.213.0.0/28 dev eth0 src 10.213.0.2 \n10.213.0.16/28 dev eth1 src 10.213.0.18 \n'
    sb.stub("ip", f'echo "$*" >>"{asked}"\n[ "$3" != show ] || printf "{routes}"\n[ "$2$3" != "${{FAILS:-}}" ]\n')
    assert "BOOTED" in sb.sh(stage, VPN_SERVICES="none-of-the-two").ok().out
    assert asked.read_text().splitlines() == [
        "-4 route show proto kernel scope link", "-4 route replace 10.213.0.0/28 dev eth0 src 10.213.0.2 table 4213",
        "-4 route replace 10.213.0.16/28 dev eth1 src 10.213.0.18 table 4213", "-4 rule add priority 90 lookup 4213"]
    for fails in ("routereplace", "ruleadd"):
        said = sb.sh(stage, VPN_SERVICES="none-of-the-two", FAILS=fails).ok()
        assert "BOOTED" in said.out and "could not be kept out of the VPN's routes" in said.err
    asked.unlink()
    sb.sh(stage, VPN_SERVICES="").ok()
    assert not asked.exists()  # no VPN: nothing is changed
