"""upstream-proxy: the credential a route names, how the host proxy authenticates with it, and where
it goes — and goes not (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-04, UPX-37, UPX-08, UPX-09,
UPX-36, UPX-13, UPX-14, UPX-15, UPX-23, UPX-29, UPX-34; SECURITY.md: UPX-07)."""
import json
import os
import time

import pytest
from acceptance.services import settings_of

SA = "reader@p.iam.gserviceaccount.com"


def auth_file(sb) -> str:
    """The run's authentication file: auth.json in its settings directory (SET-31)."""
    return os.path.join(sb.env["SANDBOX_SETTINGS_DIR"], "auth.json")


def authorization(seen):
    return seen.headers.get("authorization")


# --- api-key (UPX-04) --------------------------------------------------------------------------

def test_upx_04_an_api_key_goes_as_a_bearer_token_without_a_header(proxy_sb, upx, net):
    """UPX-04: an api-key route without auth.header: Authorization: Bearer <key>."""
    proxy_sb.auth({"openai": {"type": "api-key", "key": "sk-1 2"}})
    upx.serve(proxy_sb, upx.route(auth={"credential": "openai"}), asks=[{"target": "/v1/models"}])[0].ok()
    [seen] = net.to("upstream.test")
    assert authorization(seen) == "Bearer sk-1 2"


@pytest.mark.parametrize("header", ["x-api-key", "api-key", "X-Custom-Key"])
def test_upx_04_an_api_key_goes_as_it_is_in_the_header_named(proxy_sb, upx, net, header):
    """UPX-04: an api-key route with auth.header: the key, as it is, in that header, and no
    Authorization."""
    proxy_sb.auth({"anthropic": {"type": "api-key", "key": "sk-ant-1"}})
    upx.serve(proxy_sb, upx.route(auth={"credential": "anthropic", "header": header}), asks=[{"target": "/v1"}])[0].ok()
    [seen] = net.to("upstream.test")
    assert seen.headers.get(header.lower()) == "sk-ant-1"
    assert "authorization" not in seen.headers


# --- oauth2-client (UPX-37) --------------------------------------------------------------------

class TokenUrl:
    """An OAuth 2 token endpoint at http://oauth.test/token: tok-1, tok-2, … each `expires_in`
    seconds; `status` other than 200 refuses."""

    def __init__(self, net, expires_in=3600):
        self.asked, self.expires_in, self.status = [], expires_in, 200
        net.hosts["oauth.test"] = self

    def __call__(self, seen):
        try:
            fields = json.loads(seen.body)
        except ValueError:
            fields = seen.form
        self.asked.append(fields)
        if self.status != 200:
            return self.status, {"Content-Type": "application/json"}, {"error": "server_error"}
        return 200, {"Content-Type": "application/json"}, {
            "access_token": f"tok-{len(self.asked)}", "token_type": "Bearer", "expires_in": self.expires_in}


def oauth_entry(**extra):
    return {"type": "oauth2-client", "tokenUrl": "http://oauth.test/token", "clientId": "cid",
            "clientSecret": "csecret", **extra}


@pytest.mark.parametrize("audience", ["https://api.example", None])
def test_upx_37_an_oauth2_client_sends_a_client_credentials_token(proxy_sb, upx, net, audience):
    """UPX-37: Authorization: Bearer <token>, a client-credentials token from the entry's tokenUrl,
    with its audience where set."""
    token_url = TokenUrl(net)
    proxy_sb.auth({"svc": oauth_entry(**({"audience": audience} if audience else {}))})
    upx.serve(proxy_sb, upx.route(auth={"credential": "svc"}), asks=[{"target": "/v1"}])[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == ["Bearer tok-1"]
    [fields] = token_url.asked
    assert (fields.get("grant_type"), fields.get("client_id"), fields.get("client_secret")) == (
        "client_credentials", "cid", "csecret")
    assert fields.get("audience") == audience


def test_upx_37_an_oauth2_token_is_kept_until_a_minute_before_it_expires(proxy_sb, upx, net):
    """UPX-37: one token for every request while more than a minute of it is left."""
    token_url = TokenUrl(net, expires_in=3600)
    proxy_sb.auth({"svc": oauth_entry()})
    upx.serve(proxy_sb, upx.route(auth={"credential": "svc"}), asks=[{"target": "/v1"}] * 3)[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == ["Bearer tok-1"] * 3
    assert len(token_url.asked) == 1


def test_upx_37_an_oauth2_token_is_renewed_a_minute_before_it_expires(proxy_sb, upx, net):
    """UPX-37: a token of 62 seconds is kept 2 seconds, a minute before it expires; a request after
    that goes with a new one."""
    TokenUrl(net, expires_in=62)
    proxy_sb.auth({"svc": oauth_entry()})
    upx.serve(proxy_sb, upx.route(auth={"credential": "svc"}),
              during=lambda stage: (time.sleep(3), upx.ask(upx.mounted(stage) / "api.sock", target="/v1")),
              asks=[{"target": "/v1"}])[0].ok()
    tokens = [authorization(s) for s in net.to("upstream.test")]
    assert len(tokens) == 2 and tokens[1] != tokens[0], (
        f"the second request, 3 s after the first, rode the token that had 62 s: {tokens}")


# --- no credential, the agent's own headers (UPX-09, UPX-36) -----------------------------------

AGENTS_OWN = {"Authorization": "Bearer agents-own", "api-key": "agents-own", "x-api-key": "agents-own",
              "Host": "evil.test", "X-Kept": "1"}


def test_upx_09_a_route_without_a_credential_adds_none(proxy_sb, upx, net):
    """UPX-09: no auth.credential: the request goes without a credential."""
    upx.serve(proxy_sb, upx.route(), asks=[{"target": "/v1"}])[0].ok()
    [seen] = net.to("upstream.test")
    assert not {"authorization", "api-key", "x-api-key", "proxy-authorization"} & set(seen.headers)


@pytest.mark.parametrize("auth", [None, {"credential": "k"}, {"credential": "k", "header": "x-api-key"},
                                  {"credential": "k", "header": "X-Other"}], ids=["none", "bearer", "x-api-key", "other"])
def test_upx_36_the_requests_own_credentials_and_host_are_not_relayed(proxy_sb, upx, net, auth):
    """UPX-36: the request's own Authorization, api-key, x-api-key and Host are not relayed; its other
    headers are."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "the-key"}})
    upx.serve(proxy_sb, upx.route(**({"auth": auth} if auth else {})), asks=[{"target": "/v1", "headers": AGENTS_OWN}])[0].ok()
    [seen] = net.to("upstream.test")
    assert "agents-own" not in json.dumps(seen.headers)
    assert seen.headers["host"] == "upstream.test" and seen.headers.get("x-kept") == "1"


# --- the authentication file (UPX-08, UPX-29, UPX-34, UPX-07) ----------------------------------

@pytest.mark.parametrize("entries, mode, credential", [
    ({}, 0o600, "nobody"),                                                          # the file lacks it
    ({"gh": {"type": "github-app", "appId": "1"}}, 0o600, "gh"),                    # another type
    ({"tok": {"type": "claude-token", "token": "t"}}, 0o600, "tok"),
    ({"k": {"type": "api-key"}}, 0o600, "k"),                                       # a required field missing
    ({"k": {"type": "api-key", "key": ""}}, 0o600, "k"),
    ({"o": {"type": "oauth2-client", "tokenUrl": "http://oauth.test/token", "clientId": "c"}}, 0o600, "o"),
    ({"o": {"type": "oauth2-client", "clientId": "c", "clientSecret": "s"}}, 0o600, "o"),
    ({"k": {"type": "api-key", "key": "x"}}, 0o640, "k"),                           # others may read it
    ({"k": {"type": "api-key", "key": "x"}}, 0o604, "k"),
    ({"k": {"type": "api-key", "key": "x"}}, 0o610, "k"),
    ({"k": {"type": "api-key", "key": "x"}}, 0o602, "k"),
    (None, None, "k"),                                                              # no file at all
], ids=["missing-entry", "github-app", "claude-token", "no-key", "empty-key", "no-clientSecret", "no-tokenUrl",
        "group-read", "other-read", "group-exec", "other-write", "no-file"])
def test_upx_08_a_credential_the_run_cannot_use_stops_it(proxy_sb, upx, entries, mode, credential):
    """UPX-08: a route's auth.credential naming an entry the file lacks, of another type, without a
    field its type requires, or a file missing or open to its group or others: the run stops with
    an error message before its container starts (the host stage fails)."""
    if entries is None:
        os.unlink(auth_file(proxy_sb))
    else:
        proxy_sb.auth(entries, mode)
    proxy_sb.config(upx.config(upx.route(auth={"credential": credential})))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, run.out


def route_sets(sb) -> list[str]:
    """The route sockets the credential proxy serves in HOME (its directory, CPX-01), every run's."""
    import glob
    found = glob.glob(f"{sb.env['HOME']}/.local/state/claude-sandbox/credproxy/**/*.sock", recursive=True)
    return [f for f in found if os.path.basename(f) != "daemon.sock"]  # the service's own socket aside (SVC-10)


def served_first(stage):
    """The first run, while it lasts: its routes are a route set the credential proxy serves in HOME
    (CPX-01), mounted at the plugin's place in the container."""
    sources = [e.split(":", 3)[3] for e in stage.spec.entries
               if e.startswith("mount:") and e.split(":", 3)[2] == "/run/credential-proxy/upstream-proxy"]
    assert sources and "/.local/state/claude-sandbox/credproxy/" in sources[0], \
        f"CPX-01: the first run's routes are no route set of the credential proxy's: {stage.spec.entries}"


@pytest.mark.parametrize("breaks", ["chmod", "entry", "type", "field"])
def test_upx_08_a_later_run_with_the_same_routes_checks_the_credential_too(proxy_sb, upx, breaks):
    """UPX-08 (CPX-01, UPX-24): a run with the same routes as one served before checks the credential
    for itself: one it cannot use stops it, before the credential proxy serves its routes."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}})
    first = upx.route(auth={"credential": "k"})
    upx.serve(proxy_sb, first, during=served_first)[0].ok()
    if breaks == "chmod":
        os.chmod(auth_file(proxy_sb), 0o644)
    else:
        proxy_sb.auth({"entry": {}, "type": {"k": {"type": "github-app", "appId": "1"}},
                       "field": {"k": {"type": "api-key"}}}[breaks])
    proxy_sb.config(upx.config(first))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, f"the later run went on:\n{run.out}"
    assert route_sets(proxy_sb) == [], f"UPX-08: the credential proxy serves routes of the run it stopped: {route_sets(proxy_sb)}"


def test_upx_29_a_changed_api_key_takes_effect_with_the_next_request(proxy_sb, upx, net):
    """UPX-29: the credential is taken from the authentication file as it is then, for each request."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "old"}})

    def rotate(stage):
        proxy_sb.auth({"k": {"type": "api-key", "key": "new"}})
        upx.ask(upx.mounted(stage) / "api.sock", target="/v1")
    upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), asks=[{"target": "/v1"}], during=rotate)[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == ["Bearer old", "Bearer new"]


@pytest.mark.parametrize("breaks", ["chmod", "entry", "file", "token-url"])
def test_upx_34_a_credential_the_proxy_cannot_get_is_a_502_and_nothing_relayed(proxy_sb, upx, net, breaks):
    """UPX-34: a credential the proxy cannot read, or a token it cannot obtain, for a request it would
    relay: 502, and the request goes nowhere."""
    token_url = TokenUrl(net, expires_in=61)
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}, "o": oauth_entry()})
    answers = []

    def broken(stage):
        if breaks == "chmod":
            os.chmod(auth_file(proxy_sb), 0o644)
        elif breaks == "entry":
            proxy_sb.auth({"o": oauth_entry()})
        elif breaks == "file":
            os.unlink(auth_file(proxy_sb))
        else:
            token_url.status = 500
        name = "oauth" if breaks == "token-url" else "api"
        answers.append(upx.ask(upx.mounted(stage) / f"{name}.sock", target="/v1"))
    routes = [upx.route(auth={"credential": "k"}), upx.route(name="oauth", port=18081, auth={"credential": "o"})]
    if breaks == "token-url":  # no token kept from before: the route's first request needs one
        routes = [upx.route(name="oauth", port=18081, auth={"credential": "o"}), upx.route(auth={"credential": "k"})]
    upx.serve(proxy_sb, *routes, during=broken)[0].ok()
    assert answers[0].status == 502
    assert net.to("upstream.test") == []


def test_upx_07_no_credential_or_token_enters_the_container_or_the_runs_environment(proxy_sb, upx, net, google, credentials_service):
    """UPX-07: the proxy takes each credential from the user's executor and keeps it, and every token it mints, in its own memory: none of them in what the
    container is handed, in the run's environment, on a command line or in an environment of any process, or in what the proxy and the user's executor say."""
    from acceptance.services import Processes, holds
    key, client = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    TokenUrl(net)
    proxy_sb.auth({"k": {"type": "api-key", "key": key}, "o": {**oauth_entry(), "clientSecret": client},
                   "g": {"type": "gcp-service-account", "serviceAccount": SA}})
    seen_env = {}
    with Processes() as seen:
        run, answers = upx.serve(proxy_sb, upx.route(auth={"credential": "k"}),
                                 upx.route(name="oauth", port=18081, auth={"credential": "o"}, credentialEnv=["O_KEY"]),
                                 upx.route(name="gcs", port=18082, auth={"credential": "g"}, credentialEnv=["G_KEY"]),
                                 asks=[{"route": r, "target": "/v1"} for r in ("api", "oauth", "gcs")], during=lambda stage: seen_env.update(stage.env))
    run.ok()
    assert [a.status for a in answers] == [200, 200, 200]
    handed = json.dumps([run.spec, repr(run.files), run.out, seen_env])
    assert not [s for s in (key, client, "tok-1", "ya29.") if s in handed]
    said = "".join(p.said() for p in credentials_service.processes)
    everywhere = "\n".join([*seen.lines, *seen.environs, said])
    assert not [s for s in (key, client) if holds(everywhere, s)] and "ya29." not in said and "tok-1" not in said
    assert run.env.get("O_KEY") == run.env.get("G_KEY") == "proxied-on-the-host"


# --- gcp-service-account (UPX-13, UPX-14, UPX-15, UPX-23) --------------------------------------

def wif_file(sb, name: str, subject: str = "wif-subject"):
    """The entry's credentialFile, in place: a workload identity federation config (a file-sourced
    subject token, exchanged at sts.googleapis.com), where the authentication file keeps its
    entries' files (auth-files/<entry>/credential)."""
    directory = settings_of(sb) / "auth-files" / name
    directory.mkdir(parents=True)
    (sb.tmp / "subject-token").write_text(subject)
    (directory / "credential").write_text(json.dumps({
        "type": "external_account", "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/p/providers/x",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "token_url": "https://sts.googleapis.com/v1/token",
        "credential_source": {"file": str(sb.tmp / "subject-token")}}))
    (directory / "credential").chmod(0o600)


@pytest.mark.parametrize("entry, credential_file, token", [
    ({}, False, "ya29.user-adc"),                                  # your own account, your login
    ({"serviceAccount": SA}, False, f"ya29.sa-{SA}-by-ya29.user-adc"),
    ({}, True, "ya29.wif-wif-subject"),                            # the entry's credentialFile instead
    ({"serviceAccount": SA}, True, f"ya29.sa-{SA}-by-ya29.wif-wif-subject"),
], ids=["adc", "adc-impersonating", "credential-file", "credential-file-impersonating"])
def test_upx_13_a_gcp_route_sends_a_token_minted_on_the_host(proxy_sb, upx, net, google, entry, credential_file, token):
    """UPX-13: the host proxy mints the token itself, with the entry's credentialFile where it is in
    place and the application default credentials otherwise, impersonating the entry's
    serviceAccount where it names one, and sends it as Authorization: Bearer."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", **entry}})
    if credential_file:
        wif_file(proxy_sb, "gcs")
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/storage/v1/b"}])[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == [f"Bearer {token}"]


def _mints(google):
    return len(google.calls("oauth2.googleapis.com"))


def test_upx_13_a_gcp_token_is_kept_while_more_than_10_minutes_are_left(proxy_sb, upx, net, google):
    """UPX-13: a token of an hour serves every request: none mints another."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account"}})
    counts = []
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}],
              during=lambda stage: (counts.append(_mints(google)),
                                    [upx.ask(upx.mounted(stage) / "api.sock", target="/b") for _ in range(2)],
                                    counts.append(_mints(google))))[0].ok()
    assert counts[0] == counts[1] >= 1
    assert len({authorization(s) for s in net.to("upstream.test")}) == 1


def test_upx_13_a_gcp_token_is_renewed_10_minutes_before_it_expires(proxy_sb, upx, net, google):
    """UPX-13: a token of 602 seconds is renewed 10 minutes before it expires: a request 3 seconds
    later goes with a new one."""
    google.lifetime = 602
    proxy_sb.auth({"gcs": {"type": "gcp-service-account"}})
    counts = []

    def later(stage):
        counts.append(_mints(google))
        time.sleep(3)
        upx.ask(upx.mounted(stage) / "api.sock", target="/b")
        counts.append(_mints(google))
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}], during=later)[0].ok()
    assert counts[1] > counts[0], "the request 3 s later rode the token that had 2 s before its renewal"


@pytest.mark.parametrize("credential_file", [False, True], ids=["adc", "credential-file"])
def test_upx_14_the_service_account_is_impersonated_by_the_identity_the_proxy_mints_with(
        proxy_sb, upx, net, google, credential_file):
    """UPX-14: the identity that needs roles/iam.serviceAccountTokenCreator on the serviceAccount is
    the one the host proxy mints with: it is the one asking IAM for the account's token."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}})
    if credential_file:
        wif_file(proxy_sb, "gcs")
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}])[0].ok()
    asked = [s for s in google.calls("iamcredentials.googleapis.com") if s.path.endswith(":generateAccessToken")]
    assert asked and {s.path for s in asked} == {f"/v1/projects/-/serviceAccounts/{SA}:generateAccessToken"}
    caller = "ya29.wif-wif-subject" if credential_file else "ya29.user-adc"
    assert {authorization(s) for s in asked} == {f"Bearer {caller}"}


BOUNDARY = {"accessBoundaryRules": [{"availableResource": "//storage.googleapis.com/projects/_/buckets/b",
                                     "availablePermissions": ["inRole:roles/storage.objectViewer"]}]}


@pytest.mark.parametrize("entry", [{}, {"serviceAccount": SA}], ids=["own-account", "impersonating"])
def test_upx_15_an_access_boundary_downscopes_each_token_at_sts(proxy_sb, upx, net, google, entry):
    """UPX-15: auth.accessBoundary: each token minted is exchanged at sts.googleapis.com for one
    downscoped by that boundary, which is the one sent."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", **entry}})
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs", "accessBoundary": BOUNDARY}), asks=[{"target": "/b"}])[0].ok()
    minted = f"ya29.sa-{SA}-by-ya29.user-adc" if entry else "ya29.user-adc"
    exchanges = google.calls("sts.googleapis.com")
    assert exchanges and {s.form["subject_token"] for s in exchanges} == {minted}
    assert all(json.loads(s.form["options"]) == {"accessBoundary": BOUNDARY} for s in exchanges)
    assert [authorization(s) for s in net.to("upstream.test")] == [f"Bearer ya29.down-{minted}"]


@pytest.mark.parametrize("refused, route_auth, entry", [
    ("oauth2.googleapis.com", {}, {}),                                      # the login expired
    ("no-login", {}, {}),                                                   # no login at all
    ("iamcredentials.googleapis.com", {}, {"serviceAccount": SA}),          # no tokenCreator grant
    ("sts.googleapis.com", {"accessBoundary": BOUNDARY}, {}),               # the boundary refused
], ids=["login-expired", "no-login", "no-grant", "boundary-refused"])
def test_upx_23_a_gcp_token_that_cannot_be_minted_stops_the_run(proxy_sb, upx, net, google, refused, route_auth, entry):
    """UPX-23: a missing or expired login, a missing tokenCreator grant, a refused access-boundary
    exchange: the run stops with an error message before its container starts."""
    env = {}
    if refused == "no-login":
        env = {"GOOGLE_APPLICATION_CREDENTIALS": str(proxy_sb.tmp / "absent.json"), "GCE_METADATA_HOST": "127.0.0.1:9",
               "GCE_METADATA_IP": "127.0.0.1:9", "NO_GCE_CHECK": "True"}
    else:
        google.refuse[refused] = 400 if refused != "iamcredentials.googleapis.com" else 403
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", **entry}})
    proxy_sb.config(upx.config(upx.route(auth={"credential": "gcs", **route_auth})))
    run = proxy_sb.plugin("upstream-proxy", **env)
    assert run.code != 0 and "❌" in run.err, run.out


@pytest.mark.parametrize("refused, route_auth, entry", [
    ("oauth2.googleapis.com", {}, {}),
    ("iamcredentials.googleapis.com", {}, {"serviceAccount": SA}),
    ("sts.googleapis.com", {"accessBoundary": BOUNDARY}, {}),
], ids=["login-expired", "no-grant", "boundary-refused"])
def test_upx_23_a_later_run_with_the_same_routes_checks_the_gcp_login_too(
        proxy_sb, upx, net, google, refused, route_auth, entry):
    """UPX-23 (CPX-01, UPX-24): a run with the same routes as one served before mints for itself: a
    token that cannot be minted stops it, before the credential proxy serves its routes."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", **entry}})
    first = upx.route(auth={"credential": "gcs", **route_auth})
    upx.serve(proxy_sb, first, during=served_first)[0].ok()
    google.refuse[refused] = 403 if refused == "iamcredentials.googleapis.com" else 400
    proxy_sb.config(upx.config(first))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, f"the later run went on:\n{run.out}"
    assert route_sets(proxy_sb) == [], f"UPX-23: the credential proxy serves routes of the run it stopped: {route_sets(proxy_sb)}"


def test_upx_13_no_gcp_credential_is_needed_by_the_container(proxy_sb, upx, net, google):
    """UPX-13 with UPX-07: the container is handed no Google credential of any kind for a gcp route,
    only the socket (and what the route's own containerEnv says)."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}})
    run, _ = upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}))
    run.ok()
    assert run.env == {}
    assert [m.split(":")[1] for m in run.mounts] == [upx.MOUNT]
    assert run.files == {} and not [e for e in run.spec if e.startswith(("secret:", "volume:"))], f"UPX-13: more than the socket: {run.spec}"
