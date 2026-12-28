"""upstream-proxy: the credential a route names, how the host proxy authenticates with it, and where
it goes — and goes not (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-04, UPX-37, UPX-08, UPX-09,
UPX-36, UPX-13, UPX-14, UPX-15, UPX-23, UPX-29, UPX-34; SECURITY.md: UPX-07)."""
import json
import os
import time

import jwt
import pytest
from support.harness import REPO
from acceptance import entered
from acceptance.google_stub import PROVIDER

SA = "reader@p.iam.gserviceaccount.com"


def authorization(seen):
    return seen.headers.get("authorization")


# --- api-key (UPX-04) --------------------------------------------------------------------------

def test_upx_04_an_api_key_goes_as_a_bearer_token_without_a_header(proxy_sb, upx, net):
    """UPX-04: an api-key route without auth.header: Authorization: Bearer <key>."""
    proxy_sb.auth({"openai": {"type": "api-key", "key": "sk-1 2"}})
    upx.serve(proxy_sb, upx.route(auth={"credential": "openai"}), asks=[{"target": "/v1/models"}])[0].ok()
    [seen] = net.to("upstream.test")
    assert authorization(seen) == "Bearer sk-1 2"


@pytest.mark.parametrize("header", ["x-api-key", "X-Custom-Key"])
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
              during=lambda stage: (time.sleep(3), upx.ask(upx.door(stage), target="/v1")),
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

@pytest.mark.parametrize("entries, credential", [
    ({}, "nobody"),                                                          # the file lacks it
    ({"gh": {"type": "github-app", "appId": "1"}}, "gh"),                    # another type
    ({"tok": {"type": "an-agent-token", "token": "t"}}, "tok"),
    ({"k": {"type": "api-key"}}, "k"),                                       # a required field missing
    ({"k": {"type": "api-key", "key": ""}}, "k"),
    ({"o": {"type": "oauth2-client", "tokenUrl": "http://oauth.test/token", "clientId": "c"}}, "o"),
    ({"o": {"type": "oauth2-client", "clientId": "c", "clientSecret": "s"}}, "o"),
    ({"g": {"type": "gcp-service-account", "project": "p"}}, "g"),
], ids=["missing-entry", "github-app", "an-agent-token", "no-key", "empty-key", "no-clientSecret", "no-tokenUrl", "no-serviceAccount"])
def test_upx_08_a_credential_the_run_cannot_use_stops_it(proxy_sb, upx, google, entries, credential):
    """UPX-08: a route's auth.credential naming an entry the authentication file lacks, of another type, or without a
    field its type requires, a gcp-service-account's serviceAccount among them: the run stops with
    an error message naming the entry before its container starts (the host stage fails)."""
    proxy_sb.lay(entries)
    proxy_sb.config(upx.config(upx.route(auth={"credential": credential})))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err and credential in run.err, f"UPX-08: the run went on, or does not say which: {run.out}{run.err}"
    if credential == "g":
        assert "serviceAccount" in run.err, f"UPX-08: {run.err}"


def serves_first(upx, seen: list):
    """`during` the first run: its route is one the credential proxy serves the sandbox (CPX-07); for unserved(), into `seen`."""
    def during(stage):
        assert "ok" in (said := upx.door(stage).ask()), f"CPX-01: the first run's route is not served: {said}"
        seen.append(upx.door(stage))
    return during


def unserved(first) -> None:
    """The run that was stopped has no route served: the project's runs here are of one id on the services, whose route was served to the first."""
    said = first.ask()
    assert said.get("error", {}).get("kind") in ("refused", "not_found"), f"UPX-08, UPX-23: the credential proxy serves routes of the run it stopped: {said}"


def test_upx_08_a_later_run_with_the_same_routes_checks_the_credential_too(proxy_sb, upx):
    """UPX-08 (CPX-01, UPX-24): a run with the same routes as one served before checks the credential
    for itself: one it cannot use stops it, before the credential proxy serves its routes."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}})
    first = upx.route(auth={"credential": "k"})
    seen = []
    upx.serve(proxy_sb, first, during=serves_first(upx, seen))[0].ok()
    proxy_sb.auth({})
    proxy_sb.config(upx.config(first))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, f"the later run went on:\n{run.out}"
    unserved(seen[0])


def test_upx_29_a_changed_api_key_takes_effect_with_the_next_request(proxy_sb, upx, net):
    """UPX-29: the credential is taken from the authentication file as it is then, for each request."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "old"}})

    def rotate(stage):
        proxy_sb.auth({"k": {"type": "api-key", "key": "new"}})
        upx.ask(upx.door(stage), target="/v1")
    upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), asks=[{"target": "/v1"}], during=rotate)[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == ["Bearer old", "Bearer new"]


@pytest.mark.parametrize("breaks", ["entry", "token-url"])
def test_upx_34_a_credential_the_proxy_cannot_get_is_a_502_and_nothing_relayed(proxy_sb, upx, net, breaks):
    """UPX-34: a credential the proxy cannot read, or a token it cannot obtain, for a request it would
    relay: 502, and the request goes nowhere."""
    token_url = TokenUrl(net, expires_in=61)
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}, "o": oauth_entry()})
    answers = []

    def broken(stage):
        if breaks == "entry":
            proxy_sb.auth({"o": oauth_entry()})
        else:
            token_url.status = 500
        name = "oauth" if breaks == "token-url" else "api"
        answers.append(upx.ask(upx.door(stage, name), target="/v1"))
    routes = [upx.route(auth={"credential": "k"}), upx.route(name="oauth", port=18081, auth={"credential": "o"})]
    if breaks == "token-url":  # no token kept from before: the route's first request needs one
        routes = [upx.route(name="oauth", port=18081, auth={"credential": "o"}), upx.route(auth={"credential": "k"})]
    upx.serve(proxy_sb, *routes, during=broken)[0].ok()
    assert answers[0].status == 502
    assert net.to("upstream.test") == []


def test_upx_07_no_credential_or_token_enters_the_container_or_the_runs_environment(proxy_sb, upx, net, google, credentials_service):
    """UPX-07: the proxy takes each credential from the stack's executor and keeps it, and every token it mints, in its own memory: none of them in what the
    container is handed, in the run's environment, on a command line or in an environment of any process, or in what the proxy and the stack's executor say."""
    from acceptance.services import Processes, holds
    key, client = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    TokenUrl(net)
    proxy_sb.auth({"k": {"type": "api-key", "key": key}, "o": {**oauth_entry(), "clientSecret": client},
                   "g": {"type": "gcp-service-account", "serviceAccount": SA}})
    proxy_sb.credential("g", login())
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

def key_of(account: str) -> dict:
    """A key file of the service account `account`."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return {"type": "service_account", "project_id": "p", "private_key_id": "1", "client_email": account, "token_uri": "https://oauth2.googleapis.com/token",
            "private_key": key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}


def login() -> dict:
    return {"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "uploaded"}


def with_login(sb, **entry) -> None:
    """The entry `gcs`, of the service account SA, with an uploaded login file."""
    sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA, **entry}})
    sb.credential("gcs", login())


BY_LOGIN = f"ya29.sa-{SA}-by-ya29.user-uploaded"


@pytest.mark.parametrize("credential, token", [(login(), BY_LOGIN), (key_of("another@p.iam.gserviceaccount.com"), f"ya29.sa-{SA}-by-ya29.key-another@p.iam.gserviceaccount.com"),
                                               (key_of(SA), f"ya29.key-{SA}")], ids=["a login", "another account's key", "the account's own key"])
def test_upx_13_a_gcp_route_sends_a_token_minted_with_the_entrys_credential_file(proxy_sb, upx, net, google, credential, token):
    """UPX-13: the host proxy mints the token itself, with the entry's credentialFile, by having it act as the entry's serviceAccount, or directly where it is that account's own, and sends it as
    Authorization: Bearer. The login of this machine's user is not used."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}})
    proxy_sb.credential("gcs", credential)
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/storage/v1/b"}])[0].ok()
    assert [authorization(s) for s in net.to("upstream.test")] == [f"Bearer {token}"]
    if token == f"ya29.key-{SA}":
        assert not google.calls("iamcredentials.googleapis.com"), "UPX-13: the account was made to act as itself"


def registered(sb) -> dict:
    """The sandbox is registered with Google: what it shows of its own identity."""
    return entered.ok(entered.google(sb.home, provider=PROVIDER), "AUTH-38")


def test_upx_13_a_gcp_route_on_the_sandboxs_own_identity_exchanges_the_entrys_signed_token(proxy_sb, upx, net, google):
    """UPX-13, USR-04, USR-12: an entry without a credentialFile, once a provider is registered: the proxy exchanges the token signed for that entry for one that then acts as the entry's service account."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}, "nobodys": {"type": "gcp-service-account", "serviceAccount": SA}})
    state = registered(proxy_sb)
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/storage/v1/b"}])[0].ok()
    exchanged = google.calls("sts.googleapis.com")
    signed = {s.form["subject_token"] for s in exchanged}
    assert signed, "UPX-13: no signed token was exchanged"
    for token in signed:
        got = jwt.decode(token, options={"verify_signature": False})
        assert (got["sub"], got["iss"]) == ("gcs", state["issuer"]), f"USR-12: {got}"
    assert {s.form["audience"] for s in exchanged} == {f"//iam.googleapis.com/{PROVIDER}"}
    [sent] = [authorization(s) for s in net.to("upstream.test")]
    assert sent in {f"Bearer ya29.sa-{SA}-by-ya29.wif-{t}" for t in signed}, f"UPX-13: {sent}"


def _mints(google):
    return len(google.calls("oauth2.googleapis.com"))


def test_upx_13_a_gcp_token_is_kept_while_more_than_10_minutes_are_left(proxy_sb, upx, net, google):
    """UPX-13: a token of an hour serves every request: none mints another."""
    with_login(proxy_sb)
    counts = []
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}],
              during=lambda stage: (counts.append(_mints(google)),
                                    [upx.ask(upx.door(stage), target="/b") for _ in range(2)],
                                    counts.append(_mints(google))))[0].ok()
    assert counts[0] == counts[1] >= 1
    assert len({authorization(s) for s in net.to("upstream.test")}) == 1


def test_upx_13_a_gcp_token_is_renewed_10_minutes_before_it_expires(proxy_sb, upx, net, google):
    """UPX-13: a token of 602 seconds is renewed 10 minutes before it expires: a request 3 seconds
    later goes with a new one."""
    google.lifetime = 602
    with_login(proxy_sb)
    counts = []

    def later(stage):
        counts.append(_mints(google))
        time.sleep(3)
        upx.ask(upx.door(stage), target="/b")
        counts.append(_mints(google))
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}], during=later)[0].ok()
    assert counts[1] > counts[0], "the request 3 s later rode the token that had 2 s before its renewal"


def test_upx_14_the_service_account_is_acted_as_by_the_identity_the_proxy_mints_with(proxy_sb, upx, net, google):
    """UPX-14: the identity that needs a role on the serviceAccount is the one the host proxy mints with: it is the one asking IAM for the account's token."""
    with_login(proxy_sb)
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}), asks=[{"target": "/b"}])[0].ok()
    asked = [s for s in google.calls("iamcredentials.googleapis.com") if s.path.endswith(":generateAccessToken")]
    assert asked and {s.path for s in asked} == {f"/v1/projects/-/serviceAccounts/{SA}:generateAccessToken"}
    assert {authorization(s) for s in asked} == {"Bearer ya29.user-uploaded"}


BOUNDARY = {"accessBoundaryRules": [{"availableResource": "//storage.googleapis.com/projects/_/buckets/b",
                                     "availablePermissions": ["inRole:roles/storage.objectViewer"]}]}


def test_upx_15_an_access_boundary_downscopes_each_token_at_sts(proxy_sb, upx, net, google):
    """UPX-15: auth.accessBoundary: each token minted is exchanged at sts.googleapis.com for one
    downscoped by that boundary, which is the one sent."""
    with_login(proxy_sb)
    upx.serve(proxy_sb, upx.route(auth={"credential": "gcs", "accessBoundary": BOUNDARY}), asks=[{"target": "/b"}])[0].ok()
    minted = BY_LOGIN
    exchanges = google.calls("sts.googleapis.com")
    assert exchanges and {s.form["subject_token"] for s in exchanges} == {minted}
    assert all(json.loads(s.form["options"]) == {"accessBoundary": BOUNDARY} for s in exchanges)
    assert [authorization(s) for s in net.to("upstream.test")] == [f"Bearer ya29.down-{minted}"]


REFUSED = [("oauth2.googleapis.com", {}), ("iamcredentials.googleapis.com", {}), ("sts.googleapis.com", {"accessBoundary": BOUNDARY})]


@pytest.mark.parametrize("refused, route_auth", REFUSED, ids=["the credential has ended", "no grant", "boundary refused"])
def test_upx_23_a_gcp_token_that_cannot_be_minted_stops_the_run(proxy_sb, upx, net, google, refused, route_auth):
    """UPX-23: a credential that is refused or has ended, a missing grant of UPX-14, a refused access-boundary
    exchange: the run stops with an error message before its container starts."""
    google.refuse[refused] = 400 if refused != "iamcredentials.googleapis.com" else 403
    with_login(proxy_sb)
    proxy_sb.config(upx.config(upx.route(auth={"credential": "gcs", **route_auth})))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, run.out


def test_upx_23_a_route_on_an_identity_that_google_refuses_stops_the_run(proxy_sb, upx, net, google):
    """UPX-23: the exchange of the sandbox's own signed token refused: the run stops, and not for want of the user's own login."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}})
    registered(proxy_sb)
    google.refuse["sts.googleapis.com"] = 400
    proxy_sb.config(upx.config(upx.route(auth={"credential": "gcs"})))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err and not google.calls("oauth2.googleapis.com"), run.out


def test_upx_23_usr_14_an_entry_with_no_credential_at_all_stops_the_run_and_the_users_login_is_not_used(proxy_sb, upx, net, google):
    """UPX-23, USR-14: nothing is uploaded and no provider registered: the run stops; the Google login of this machine's user, which the run's environment names, is not looked at."""
    proxy_sb.auth({"gcs": {"type": "gcp-service-account", "serviceAccount": SA}})
    proxy_sb.config(upx.config(upx.route(auth={"credential": "gcs"})))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "gcs" in run.err, f"USR-14: the run went on:\n{run.out}"
    assert not google.calls("oauth2.googleapis.com") and not google.calls("iamcredentials.googleapis.com"), "USR-14: the user's own login was used"


@pytest.mark.parametrize("refused, route_auth", REFUSED, ids=["the credential has ended", "no grant", "boundary refused"])
def test_upx_23_a_later_run_with_the_same_routes_checks_the_gcp_credential_too(proxy_sb, upx, net, google, refused, route_auth):
    """UPX-23 (CPX-01, UPX-24): a run with the same routes as one served before mints for itself: a
    token that cannot be minted stops it, before the credential proxy serves its routes."""
    with_login(proxy_sb)
    first = upx.route(auth={"credential": "gcs", **route_auth})
    seen = []
    upx.serve(proxy_sb, first, during=serves_first(upx, seen))[0].ok()
    google.refuse[refused] = 403 if refused == "iamcredentials.googleapis.com" else 400
    proxy_sb.config(upx.config(first))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err, f"the later run went on:\n{run.out}"
    unserved(seen[0])


def test_upx_42_AUTH_16_a_google_authentication_names_its_service_account():
    """UPX-42, AUTH-16: the type gcp-service-account requires `serviceAccount`; `project` and `credentialFile` are optional."""
    declared = json.loads((REPO / "plugins/upstream-proxy/plugin.json").read_text())["authTypes"]["gcp-service-account"]
    assert declared["required"] == ["serviceAccount"] and set(declared["optional"]) == {"project", "credentialFile"} and declared["secrets"] == [], f"UPX-42: {declared}"


def test_upx_13_no_gcp_credential_is_needed_by_the_container(proxy_sb, upx, net, google):
    """UPX-13 with UPX-07: the container is handed no Google credential of any kind for a gcp route,
    only the file that says which route is at which port (and what the route's own containerEnv says)."""
    with_login(proxy_sb)
    run, _ = upx.serve(proxy_sb, upx.route(auth={"credential": "gcs"}))
    run.ok()
    assert run.env == {}
    assert run.mounts == [] and not [e for e in run.spec if e.startswith("volume:")], f"UPX-13: more than the routes: {run.spec}"
    assert {at: {name: data.split() for name, data in files.items()} for at, files in run.files.items()} == {upx.MOUNT: {"routes": [b"18080", b"api", b"1"]}}, f"UPX-13: {run.files}"
