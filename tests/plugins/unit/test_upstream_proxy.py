"""plugins/upstream-proxy in parts: its container stage, host/proxy.py's routes and credentials,
bin/forward.py's bridge and command line."""
import datetime
import io
import json
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import google.auth.exceptions
import google.auth.impersonated_credentials
import pytest
from support.harness import load, stage


def test_upstream_proxy_lists_the_proxied_endpoints(sb):
    assert stage(sb, "upstream-proxy").prompt == ""
    prompt = stage(sb, "upstream-proxy", UPSTREAM_PROXY_PORTS="api:8081 gcs:8083").prompt
    assert "- `api` at http://127.0.0.1:8081\n- `gcs` at http://127.0.0.1:8083\n" in prompt
    assert "placeholder keys" in prompt


proxy = load("plugins/upstream-proxy/host/proxy.py")


# --- units ---------------------------------------------------------------------------------

@pytest.mark.parametrize("ctype, rewritable", [
    ("application/json", True), ("application/json; charset=utf-8", True),
    ("application/problem+json", True), ("text/html", True), ("application/atom+xml", True),
    ("application/x-www-form-urlencoded", True), ("Application/JSON", True),
    ("application/octet-stream", False), ("image/png", False), ("", False),
])
def test_rewritable_content_types(ctype, rewritable):
    assert proxy._rewritable(ctype) is rewritable


@pytest.fixture
def auth(tmp_path, monkeypatch):
    """Writes the authentications file the proxy reads (--auth-file), readable by its owner alone."""
    file = tmp_path / "auth.json"

    def write(entries, mode=0o600):
        file.write_text(json.dumps(entries))
        file.chmod(mode)
    monkeypatch.setattr(proxy, "AUTH_FILE", str(file))
    write.file = file
    return write


@pytest.mark.parametrize("spec, headers", [
    ({}, {}),
    ({"header": "x-api-key"}, {}),  # no credential named: no authentication
    ({"credential": "openai"}, {"Authorization": "Bearer sk-1"}),
    ({"credential": "openai", "header": "x-api-key"}, {"x-api-key": "sk-1"}),
])
def test_an_api_key_is_sent_as_a_bearer_token_or_in_the_header_named(auth, spec, headers):
    auth({"openai": {"type": "api-key", "key": "sk-1"}})
    assert proxy._Injector(spec).headers() == headers


def test_a_credential_is_read_on_every_use_from_a_file_only_its_owner_can_read(auth, monkeypatch):
    auth({"openai": {"type": "api-key", "key": "sk-1"}, "coder": {"type": "github-app", "appId": "1"},
          "half": {"type": "oauth2-client", "tokenUrl": "https://idp/token", "clientId": "i"}})
    inj = proxy._Injector({"credential": "openai"})
    assert inj.headers() == {"Authorization": "Bearer sk-1"}
    auth({"openai": {"type": "api-key", "key": "sk-2"}, "coder": {"type": "github-app"},
          "half": {"type": "oauth2-client", "tokenUrl": "https://idp/token", "clientId": "i"}})
    assert inj.headers() == {"Authorization": "Bearer sk-2"}  # rotated: no restart
    for name, message in (("nobody", "has no authentication of that name"),
                          ("coder", "is a github-app; a route takes an api-key, oauth2-client, gcp-service-account"),
                          ("half", "lacks clientSecret")):
        with pytest.raises(ValueError, match=f"auth.credential '{name}'.*{re.escape(message)}"):
            proxy._Injector({"credential": name}).headers()
    auth({"openai": {"type": "api-key", "key": "sk-2"}}, 0o644)
    with pytest.raises(ValueError, match="readable by you alone"):
        inj.headers()
    monkeypatch.setattr(proxy, "AUTH_FILE", None)
    with pytest.raises(ValueError, match="needs the authentications file"):
        inj.headers()


def fake_urlopen(monkeypatch, body):
    calls = []

    def urlopen(req, *a, **k):
        calls.append(req)
        return io.BytesIO(json.dumps(body).encode())
    monkeypatch.setattr(proxy.urllib.request, "urlopen", urlopen)
    return calls


def test_oauth2_token_is_fetched_once_and_cached(auth, monkeypatch):
    auth({"idp": {"type": "oauth2-client", "tokenUrl": "https://idp/token", "audience": "https://api",
                  "clientId": "cid", "clientSecret": "csec"}})
    calls = fake_urlopen(monkeypatch, {"access_token": "minted", "expires_in": 3600})
    inj = proxy._Injector({"credential": "idp"})
    assert inj.headers() == {"Authorization": "Bearer minted"}
    assert inj.headers() == {"Authorization": "Bearer minted"}
    [req] = calls
    assert (req.full_url, req.get_method()) == ("https://idp/token", "POST")
    assert json.loads(req.data) == {"grant_type": "client_credentials", "client_id": "cid",
                                    "client_secret": "csec", "audience": "https://api"}


def test_oauth2_token_renews_a_minute_before_expiry(auth, monkeypatch):
    auth({"idp": {"type": "oauth2-client", "tokenUrl": "https://idp/token", "clientId": "i", "clientSecret": "s"}})
    fake_urlopen(monkeypatch, {"access_token": "t", "expires_in": 600})
    inj = proxy._Injector({"credential": "idp"})
    inj.headers()
    assert 535 < inj._expires - time.time() <= 540


class FakeCreds:
    """google-auth credentials: the host's login, or one impersonating target_principal."""
    def __init__(self, log, target_principal=None, **kw):
        self.log, self.who, self.token, self.expiry = log, target_principal, None, None

    def refresh(self, request):
        self.log.append(self.who)
        self.token = "host-token"
        self.expiry = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=1)


@pytest.fixture
def gcloud(monkeypatch):
    """The host's application default credentials, faked; the accounts tokens were minted for."""
    log = []
    monkeypatch.setattr(google.auth, "default", lambda scopes: (FakeCreds(log), None))
    monkeypatch.setattr(google.auth.impersonated_credentials, "Credentials",
                        lambda source_credentials, **kw: FakeCreds(log, **kw))
    return log


def test_gcp_token_impersonates_the_service_account(gcloud, auth):
    auth({"gcs": {"type": "gcp-service-account", "serviceAccount": "reader@p.iam.gserviceaccount.com"}})
    inj = proxy._Injector({"credential": "gcs"})
    assert inj.headers() == {"Authorization": "Bearer host-token"}
    assert inj.headers() == {"Authorization": "Bearer host-token"}
    assert gcloud == ["reader@p.iam.gserviceaccount.com"]  # minted once, for the service account


def test_gcp_access_boundary_downscopes_through_sts(gcloud, auth, monkeypatch):
    auth({"me": {"type": "gcp-service-account"}})  # no serviceAccount: the host's own account
    calls = fake_urlopen(monkeypatch, {"access_token": "downscoped", "expires_in": 1800})
    boundary = {"accessBoundaryRules": [{"availableResource": "//storage.googleapis.com/projects/_/buckets/b"}]}
    inj = proxy._Injector({"credential": "me", "accessBoundary": boundary})
    assert inj.headers() == {"Authorization": "Bearer downscoped"}
    [req] = calls
    assert req.full_url == "https://sts.googleapis.com/v1/token"
    form = dict(urllib.parse.parse_qsl(req.data.decode()))
    assert form["subject_token"] == "host-token"
    assert json.loads(form["options"]) == {"accessBoundary": boundary}
    assert 1195 < inj._expires - time.time() <= 1200


def test_gcp_route_fails_at_startup_without_a_host_login(auth, monkeypatch):
    auth({"gcs": {"type": "gcp-service-account"}})

    def no_login(scopes):
        raise google.auth.exceptions.DefaultCredentialsError("please log in")
    monkeypatch.setattr(google.auth, "default", no_login)
    with pytest.raises(RuntimeError, match="application-default login.*please log in"):
        proxy._Route({"name": "gcs", "upstream": "https://storage.googleapis.com", "auth": {"credential": "gcs"}})


def route(**cfg):
    return proxy._Route({"name": "r", "upstream": "https://api.example.com", **cfg})


@pytest.mark.parametrize("cfg, message", [
    ({"upstream": "api.example.com"}, "absolute http"),
    ({"allowMethods": []}, "allowMethods is empty"),
    ({"allowPaths": []}, "allowPaths is empty"),
    ({"auth": {"type": "bearer", "valueEnv": "DEEPSEEK_API_KEY"}}, r"auth.type, auth.valueEnv is not read"),
])
def test_route_validation(cfg, message):
    with pytest.raises(ValueError, match=message):
        route(**cfg)


def test_route_upstream_expands_host_variables(monkeypatch):
    monkeypatch.setenv("API_URL", "https://real.example.com/")
    assert route(upstream="${API_URL}").upstream == "https://real.example.com"


def test_route_allowlists():
    r = route(allowMethods=["get", "POST"], allowPaths=["/v1/", "/health"])
    assert r.permits("GET", "/v1/items") and r.permits("post", "/health")
    assert not r.permits("DELETE", "/v1/items")
    assert not r.permits("GET", "/v2/items")
    assert route().permits("PURGE", "/anything")


@pytest.mark.parametrize("path, ok", [
    ("/v1/items", True), ("/v1/", True), ("/v1", False), ("/v1/a%20b", True), ("/v%31/items", True),
    ("/models", True), ("/models/x", True), ("/modelsX", False), ("/models%2Fx", False),
    ("/v1/../admin", False), ("/v1/%2e%2e/admin", False), ("/v1/%252e%252e/admin", False),
    ("/v1/..;/admin", False), ("/v1/..%5cadmin", False), ("/v1/./items", False), ("/v1%2F..%2Fadmin", False),
])
def test_route_paths_match_whole_decoded_segments_and_refuse_dot_segments(path, ok):
    assert route(allowPaths=["/v1/", "/models"]).permits("GET", path) is ok


def test_route_rewrites_local_url_both_ways():
    r = route(port=8081)
    assert r.local_url == "http://127.0.0.1:8081" and r.rewrites
    out = r.to_upstream(b'{"cb": "http://127.0.0.1:8081/hook", "host": "127.0.0.1:8081"}')
    assert out == b'{"cb": "https://api.example.com/hook", "host": "api.example.com"}'
    assert r.to_local(out) == b'{"cb": "http://127.0.0.1:8081/hook", "host": "127.0.0.1:8081"}'


@pytest.mark.parametrize("cfg, local_url, rewrites", [
    ({"localUrl": "http://api.sandbox/"}, "http://api.sandbox", True),
    ({"port": 8081, "rewriteUrls": False}, "http://127.0.0.1:8081", False),
    ({}, "", False),
])
def test_route_local_url_options(cfg, local_url, rewrites):
    r = route(**cfg)
    assert (r.local_url, r.rewrites) == (local_url, rewrites)


forward = load("plugins/upstream-proxy/bin/forward.py")


def test_bridge_relays_both_ways_and_closes():
    client, client_far = socket.socketpair()
    upstream, upstream_far = socket.socketpair()
    t = threading.Thread(target=forward.bridge, args=(client_far, upstream_far))
    t.start()
    client.sendall(b"request")
    assert upstream.recv(100) == b"request"
    upstream.sendall(b"response")
    upstream.shutdown(socket.SHUT_WR)
    assert client.recv(100) == b"response"
    client.shutdown(socket.SHUT_WR)
    t.join(5)
    assert not t.is_alive()


@pytest.mark.parametrize("argv", [["--log", "x"], ["1=s"]], ids=["no routes", "no log"])
def test_needs_a_log_and_routes(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["forward.py", *argv])
    with pytest.raises(SystemExit) as exc:
        forward.main()
    assert exc.value.code == 2
