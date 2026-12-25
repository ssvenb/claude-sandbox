"""src/services/credproxy, the core credential proxy, in parts: its container stage (src/services/credproxy/container/credential-proxy.sh),
proxy.py's routes, credentials, providers, request handler and command line (the upstream faked),
forward.py's bridge and command line."""
import base64
import datetime
import http.client
import io
import json
import os
import re
import socket
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request

import google.auth.exceptions
import google.auth.impersonated_credentials
import pytest
from support.harness import REPO, load


# The forwarder, and what it leaves for the agent's briefing handed on as the agent interface does.
FORWARD_STAGE = (f". {REPO}/src/services/credproxy/container/credential-proxy.sh\ncredential_proxy_forward\n"
                 '[ -z "$CREDENTIAL_PROXY_BRIEFING" ] || agent_brief "$CREDENTIAL_PROXY_BRIEFING"')


@pytest.fixture
def mounted(sb):
    """The container's /run/credential-proxy: an upstream-proxy instance with an api socket and its
    routes file, and a forward.py that records its arguments (and fails with FAIL set)."""
    root = sb.tmp / "run"
    inst = root / "upstream-proxy"
    inst.mkdir(parents=True)
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(inst / "api.sock"))
    fwd = sb.tmp / "forward.py"
    fwd.write_text(f'#!/bin/sh\necho "$*" >"{sb.tmp}/forwarded"\nexit ${{FAIL:-0}}\n')
    fwd.chmod(0o755)

    def run(routes: str, **env):
        (inst / "routes").write_text(routes)
        return sb.sh(FORWARD_STAGE, CREDENTIAL_PROXY_ROOT=root, CREDENTIAL_PROXY_FORWARD=fwd, **env)
    yield types.SimpleNamespace(root=root, inst=inst, run=run, forwarded=sb.tmp / "forwarded")
    sock.close()


def test_the_forwarder_without_a_mount_does_nothing(sb):
    run = sb.sh(FORWARD_STAGE, CREDENTIAL_PROXY_ROOT=sb.tmp / "absent").ok()
    assert run.prompt == "" and run.out == ""


def test_the_forwarder_forwards_each_routes_port_to_its_socket_and_lists_them(sb, mounted):
    run = mounted.run("8081 api 1\n8082 gone 1\n").ok()
    assert mounted.forwarded.read_text() == f"--log {sb.home}/.cache/credential-proxy.log 8081={mounted.inst}/api.sock\n"
    assert f"{mounted.inst}/gone.sock is missing, skipping gone" in run.err
    assert "🔌 credential-proxy: 127.0.0.1:8081 → api" in run.out
    assert "- `api` at http://127.0.0.1:8081\n" in run.prompt and "gone" not in run.prompt
    assert "placeholder keys" in run.prompt


def test_the_forwarder_keeps_a_route_out_of_the_briefing_that_says_so(sb, mounted):
    """The agent's own route (its model's API) is forwarded, but not the agent's to call."""
    run = mounted.run("8081 api 0\n").ok()
    assert mounted.forwarded.read_text().endswith("8081=" + f"{mounted.inst}/api.sock\n")
    assert run.prompt == ""


def test_the_forwarder_starts_nothing_without_a_socket_and_fails_the_boot_when_it_cannot(sb, mounted):
    mounted.run("8082 gone 1\n").ok()
    assert not mounted.forwarded.exists()
    run = mounted.run("8081 api 1\n", FAIL="1")
    assert run.code != 0 and mounted.forwarded.exists()  # a port it cannot bind fails the start


proxy = load("src/services/credproxy/host/proxy.py")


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


@pytest.mark.parametrize("expires_in, kept", [(600, 540), (62, 2), (30, -30)])
def test_oauth2_token_renews_a_minute_before_expiry(auth, monkeypatch, expires_in, kept):
    """UPX-37: a minute before it expires, however short-lived (one of a minute or less: each request)."""
    auth({"idp": {"type": "oauth2-client", "tokenUrl": "https://idp/token", "clientId": "i", "clientSecret": "s"}})
    fake_urlopen(monkeypatch, {"access_token": "t", "expires_in": expires_in})
    inj = proxy._Injector({"credential": "idp"})
    inj.headers()
    assert kept - 5 < inj._expires - time.time() <= kept


class FakeCreds:
    """google-auth credentials: the host's login, or one impersonating target_principal."""
    lifetime = 3600

    def __init__(self, log, target_principal=None, **kw):
        self.log, self.who, self.token, self.expiry = log, target_principal, None, None

    def refresh(self, request):
        self.log.append(self.who)
        self.token = "host-token"
        self.expiry = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
                       + datetime.timedelta(seconds=self.lifetime))


@pytest.fixture
def gcloud(monkeypatch):
    """The host's application default credentials, faked; the accounts tokens were minted for (a
    credential file's: file:<its path>)."""
    log = []
    monkeypatch.setattr(google.auth, "default", lambda scopes: (FakeCreds(log), None))
    monkeypatch.setattr(google.auth, "load_credentials_from_file",
                        lambda file, scopes: (FakeCreds(log.append(f"file:{file}") or log), None))
    monkeypatch.setattr(google.auth.impersonated_credentials, "Credentials",
                        lambda source_credentials, **kw: FakeCreds(log, **kw))
    return log


def test_gcp_token_impersonates_the_service_account(gcloud, auth):
    auth({"gcs": {"type": "gcp-service-account", "serviceAccount": "reader@p.iam.gserviceaccount.com"}})
    inj = proxy._Injector({"credential": "gcs"})
    assert inj.headers() == {"Authorization": "Bearer host-token"}
    assert inj.headers() == {"Authorization": "Bearer host-token"}
    assert gcloud == ["reader@p.iam.gserviceaccount.com"]  # minted once, for the service account


@pytest.mark.parametrize("in_place", [True, False])
def test_gcp_token_is_minted_with_the_entrys_credential_file_where_it_is_in_place(gcloud, auth, in_place):
    """UPX-13: the entry's credentialFile (auth-files/<entry>/credential), else your login."""
    auth({"gcs": {"type": "gcp-service-account", "serviceAccount": "reader@p.iam.gserviceaccount.com"}})
    file = auth.file.parent / "auth-files/gcs/credential"
    if in_place:
        file.parent.mkdir(parents=True)
        file.write_text("{}")
    proxy._Injector({"credential": "gcs"}).headers()
    assert gcloud == ([f"file:{file}"] if in_place else []) + ["reader@p.iam.gserviceaccount.com"]


@pytest.mark.parametrize("lifetime, kept", [(3600, 3000), (602, 2), (300, -300)])
def test_gcp_token_is_renewed_10_minutes_before_it_expires(gcloud, auth, monkeypatch, lifetime, kept):
    """UPX-13: however short-lived."""
    monkeypatch.setattr(FakeCreds, "lifetime", lifetime)
    auth({"me": {"type": "gcp-service-account"}})
    inj = proxy._Injector({"credential": "me"})
    inj.headers()
    assert kept - 5 < inj._expires - time.time() <= kept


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


@pytest.mark.parametrize("files, host_files, held", [
    ({"credential": "OWN"}, {"GOOGLE_APPLICATION_CREDENTIALS": "ADC"}, "OWN"), ({}, {"GOOGLE_APPLICATION_CREDENTIALS": "ADC"}, "ADC"), ({}, {}, None)])
def test_USR_11_a_gcp_token_is_minted_of_what_comes_with_the_entry_and_no_file_is_looked_for(gcloud, monkeypatch, files, host_files, held):
    """The credential proxy's daemon opens none of the user's: the entry's own credential, else the host file handed with it, else the machine's."""
    import google.auth.compute_engine
    used = []

    def of(what):
        return lambda *a, **k: used.append(what(*a)) or FakeCreds(gcloud)
    monkeypatch.setattr(google.auth, "load_credentials_from_dict", lambda info, scopes: (of(lambda i: i["is"])(info), None))
    monkeypatch.setattr(google.auth.compute_engine, "Credentials", lambda scopes: of(lambda: None)())
    for looked in ("default", "load_credentials_from_file"):
        monkeypatch.setattr(google.auth, looked, lambda *a, **k: pytest.fail("a file is looked for"))
    monkeypatch.setattr(proxy, "credential_file", lambda *a: pytest.fail("a file is looked for"))

    def base(found):
        return {k: base64.b64encode(json.dumps({"is": v}).encode()).decode() for k, v in found.items()}
    given = {"entry": {"type": "gcp-service-account"}, "files": base(files), "host_files": base(host_files)}
    injector = proxy._Injector({"credential": "sa"}, given=lambda name: given)
    assert injector.headers() == {"Authorization": "Bearer host-token"} and used == [held]
    injector.headers()
    assert used == [held]  # reused while it is as it was
    given = {**given, "entry": {"type": "gcp-service-account", "note": "changed"}}
    injector.headers()
    assert used == [held, held]


def test_a_credentials_file_that_is_none_is_said_without_what_it_holds():
    given = {"entry": {"type": "gcp-service-account"}, "files": {"credential": base64.b64encode(b"hunter2").decode()}, "host_files": {}}
    with pytest.raises(RuntimeError, match="the credentials file is not JSON") as why:
        proxy._Injector({"credential": "sa"}, given=lambda name: given).headers()
    assert "hunter2" not in str(why.value) and why.value.__cause__ is None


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
    ({"upstream": "http:///v1"}, "with a host"),
    ({"allowMethods": []}, "allowMethods is empty"),
    ({"allowPaths": []}, "allowPaths is empty"),
    ({"auth": {"type": "bearer", "valueEnv": "DEEPSEEK_API_KEY"}}, r"auth.type, auth.valueEnv is not a key auth reads"),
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



# --- redirects -----------------------------------------------------------------------------

def test_no_redirect_is_followed_not_even_on_the_upstreams_own_host():
    handler = proxy._NoRedirect()
    req = urllib.request.Request("https://dev.example.com/x", headers={"Authorization": "Bearer real-key"})
    for location in ("https://prod.example.com/x", "https://dev.example.com/y"):
        assert handler.redirect_request(req, None, 302, "Found", {}, location) is None
    assert any(isinstance(h, proxy._NoRedirect) for h in proxy._open.__self__.handlers)


# --- the request handler, in front of a faked upstream --------------------------------------

class Upstream:
    """proxy._open, faked: records each request; answers with .reply (status, headers, body),
    or raises .error. Its URL is https://api.example.com."""
    def __init__(self):
        self.seen, self.error = [], None
        self.reply = (200, {"Content-Type": "application/json"}, b"{}")

    def __call__(self, req, timeout=None):
        self.seen.append(req)
        if self.error:
            raise self.error
        status, headers, body = self.reply
        msg = http.client.HTTPMessage()
        for k, v in headers.items():
            msg[k] = v
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "", msg, io.BytesIO(body))
        resp = io.BytesIO(body)
        resp.status, resp.headers = status, msg
        return resp

    def headers(self, i=0):
        """What the i-th request sent, by lowercase name."""
        return {k.lower(): v for k, v in self.seen[i].header_items()}


def unix_request(path, method, url, body=None, headers=None):
    conn = http.client.HTTPConnection("localhost", timeout=10)
    conn.sock = socket.socket(socket.AF_UNIX)
    conn.sock.settimeout(10)
    conn.sock.connect(str(path))
    conn.request(method, url, body=body, headers=headers or {})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp, data


@pytest.fixture
def served(short_tmp, monkeypatch, auth):
    """A route's handler on a unix socket, its upstream an Upstream; call it with the route's
    config, then .request(method, path, body, headers) through it."""
    upstream = Upstream()
    monkeypatch.setattr(proxy, "_open", upstream)
    auth({"api": {"type": "api-key", "key": "real-key"}})
    servers = []

    def serve(**cfg):
        path = short_tmp / f"r{len(servers)}.sock"
        server = proxy._UnixServer(str(path), proxy._handler_for(route(**cfg)))
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        upstream.request = lambda *a, **k: unix_request(path, *a, **k)
        return upstream
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_clients_credentials_and_host_are_dropped_and_the_routes_injected(served):
    up = served(auth={"credential": "api"})
    up.request("GET", "/v1/x?q=1", headers={"Authorization": "Bearer placeholder", "X-Api-Key": "p",
                                             "Api-Key": "p", "Accept-Encoding": "gzip", "X-Trace": "kept"})
    [req] = up.seen
    assert (req.get_method(), req.full_url) == ("GET", "https://api.example.com/v1/x?q=1")
    sent = up.headers()
    assert sent["authorization"] == "Bearer real-key" and sent["x-trace"] == "kept"
    assert not {"x-api-key", "api-key", "accept-encoding", "host"} & set(sent)


def test_a_route_without_a_credential_sends_no_authorization(served):
    up = served()
    up.request("POST", "/chat", body=b"{}", headers={"Authorization": "Bearer sk-via-proxy"})
    assert "authorization" not in up.headers()


def test_urls_are_rewritten_in_text_bodies_and_headers_both_ways(served):
    up = served(port=8081)
    up.reply = (200, {"Content-Type": "application/json", "Location": "https://api.example.com/next",
                      "Content-Encoding": "identity", "X-Up": "1"}, b'{"self": "https://api.example.com/x"}')
    body = b'{"cb": "http://127.0.0.1:8081/hook"}'
    resp, data = up.request("POST", "/x", body=body, headers={
        "content-type": "application/json", "Referer": "http://127.0.0.1:8081/page"})  # node's lowercase names
    assert up.seen[0].data == b'{"cb": "https://api.example.com/hook"}'
    assert up.headers()["content-length"] == str(len(up.seen[0].data))
    assert up.headers()["referer"] == "https://api.example.com/page"
    assert data == b'{"self": "http://127.0.0.1:8081/x"}'
    assert resp.getheader("Location") == "http://127.0.0.1:8081/next" and resp.getheader("X-Up") == "1"
    assert resp.getheader("Content-Encoding") is None
    assert int(resp.getheader("Content-Length")) == len(data)


def test_binary_bodies_pass_byte_for_byte(served):
    up = served(port=8081)
    up.reply = (200, {"Content-Type": "image/png"}, b"https://api.example.com")
    _, data = up.request("PUT", "/blob", body=b"http://127.0.0.1:8081",
                         headers={"Content-Type": "application/octet-stream"})
    assert up.seen[0].data == b"http://127.0.0.1:8081" and data == b"https://api.example.com"


def test_what_the_allowlists_refuse_never_reaches_the_upstream(served):
    up = served(allowMethods=["GET"], allowPaths=["/v1/"])
    assert up.request("GET", "/v1/x")[0].status == 200
    for method, path in (("DELETE", "/v1/x"), ("GET", "/admin"), ("GET", "/v1/../admin")):
        resp, data = up.request(method, path)
        assert resp.status == 403 and "is not permitted by the sandbox proxy" in json.loads(data)["error"]
    assert len(up.seen) == 1


def test_any_method_is_relayed_without_an_allowlist(served):
    up = served()
    assert up.request("PURGE", "/x")[0].status == 200
    assert up.seen[0].get_method() == "PURGE"


@pytest.mark.parametrize("target", ["@evil.test/x", ".evil.test/x", ":80@evil.test/x", "v1/x", "http://evil.test/v1/x", "*"])
def test_a_target_not_starting_with_a_slash_is_refused_and_goes_nowhere(served, target):
    """UPX-20: upstream + target would name another host (https://api.example.com@evil.test/x)."""
    up = served(auth={"credential": "api"}, allowPaths=["", "v1", "/"])
    resp, _ = up.request("GET", target)
    assert resp.status == 400 and up.seen == []


@pytest.mark.parametrize("target", ["//evil.test/x", "/x@evil.test", "/v1/x?u=http://evil.test/"])
def test_a_target_starting_with_a_slash_goes_to_the_upstreams_host(served, target):
    up = served(auth={"credential": "api"})
    assert up.request("GET", target)[0].status == 200
    assert urllib.parse.urlsplit(up.seen[0].full_url).netloc == "api.example.com"


def test_a_body_over_the_cap_is_refused(served, short_tmp):
    up = served(maxBodyBytes=10)
    assert raw(short_tmp / "r0.sock", b"POST /x HTTP/1.1\r\nHost: h\r\nContent-Length: 11\r\n\r\n" + b"x" * 11) \
        .startswith(b"HTTP/1.1 413")
    assert up.request("POST", "/x", body=b"x" * 10)[0].status == 200
    assert len(up.seen) == 1


def test_a_chunked_body_is_read_whole_and_refused_over_the_cap(served, short_tmp):
    """UPX-33: however the body is framed."""
    up = served(maxBodyBytes=10)
    assert raw_chunked(short_tmp / "r0.sock", b"6\r\nxxxxxx\r\n5\r\nxxxxx\r\n0\r\n\r\n").startswith(b"HTTP/1.1 413")
    # http.client sends an iterable body chunked
    assert up.request("POST", "/x", body=iter([b"x" * 6, b"y" * 4]))[0].status == 200
    [req] = up.seen
    assert req.data == b"xxxxxxyyyy" and up.headers()["content-length"] == "10"
    assert "transfer-encoding" not in up.headers()


def raw(path, request: bytes):
    """`request` sent in one write, the connection then half-closed; the answer's status line. All
    of it is sent before the proxy answers: one it refuses on its head alone (413) does not read the
    rest, and a client still sending once it has answered and gone fails (EPIPE) to read the answer."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(path))
        sock.sendall(request)
        sock.shutdown(socket.SHUT_WR)
        return recv_all(sock).split(b"\r\n", 1)[0]


def raw_chunked(path, chunks: bytes):
    """A chunked POST whose body is `chunks` as they are (raw())."""
    return raw(path, b"POST /x HTTP/1.1\r\nHost: h\r\nTransfer-Encoding: chunked\r\n\r\n" + chunks)


@pytest.mark.parametrize("chunks", [
    b"-1\r\n" + b"x" * 100,               # a sign: read(-1) would read to the end, past the cap
    b"+5\r\nxxxxx\r\n0\r\n\r\n", b"0x5\r\nxxxxx\r\n0\r\n\r\n", b"zz\r\n", b" \r\n",
    b"a\r\nxxxxx",                         # ends inside a chunk
    b"5\r\nxxxxx\r\n",                    # ends before the last chunk
    b"5\r\nxxxxxyy0\r\n\r\n",            # a chunk not followed by its CRLF
], ids=["negative", "plus", "0x", "not-hex", "empty", "short-chunk", "no-last-chunk", "no-crlf"])
def test_a_chunked_body_framed_wrong_or_cut_short_is_a_400_and_goes_nowhere(served, short_tmp, chunks):
    """UPX-33: only a whole body, of hex chunk sizes, is relayed, and only within maxBodyBytes."""
    up = served(maxBodyBytes=10)
    assert raw_chunked(short_tmp / "r0.sock", chunks) == b"HTTP/1.1 400 Bad Request"
    assert up.seen == []


def test_a_whole_chunked_body_with_extensions_and_trailers_is_relayed(served, short_tmp):
    up = served(maxBodyBytes=10)
    assert raw_chunked(short_tmp / "r0.sock", b"5;x=1\r\nxxxxx\r\nA\r\nyyyyy\r\n0\r\nT: 1\r\n\r\n").startswith(b"HTTP/1.1 413")
    assert raw_chunked(short_tmp / "r0.sock", b"5;x=1\r\nxxxxx\r\n0\r\nT: 1\r\n\r\n") == b"HTTP/1.1 200 OK"
    assert [r.data for r in up.seen] == [b"xxxxx"]


@pytest.mark.parametrize("sent", [b"", b"x" * 5, b"x" * 9])
def test_a_body_cut_short_of_its_content_length_is_a_400_and_goes_nowhere(served, short_tmp, sent):
    """UPX-40 (#379): the client stops before the length it gave: nothing of it is relayed."""
    up = served(maxBodyBytes=100)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(short_tmp / "r0.sock"))
        sock.sendall(b"POST /x HTTP/1.1\r\nHost: h\r\nContent-Length: 10\r\n\r\n" + sent)
        sock.shutdown(socket.SHUT_WR)
        assert recv_all(sock).split(b"\r\n", 1)[0] == b"HTTP/1.1 400 Bad Request"
    assert up.seen == []


def test_a_redirect_not_followed_passes_through_its_location_rewritten(served):
    up = served(port=8081)
    up.reply = (302, {"Location": "https://api.example.com/next"}, b"")
    resp, _ = up.request("GET", "/x")
    assert (resp.status, resp.getheader("Location")) == (302, "http://127.0.0.1:8081/next")


def test_upstream_errors_pass_through_verbatim(served):
    up = served()
    up.reply = (429, {"Content-Type": "application/json", "Retry-After": "5"}, b'{"error": "slow down"}')
    resp, data = up.request("GET", "/x")
    assert (resp.status, resp.getheader("Retry-After"), data) == (429, "5", b'{"error": "slow down"}')


def test_an_unreachable_upstream_is_a_502(served):
    up = served()
    up.error = urllib.error.URLError("connection refused")
    resp, data = up.request("GET", "/x")
    assert resp.status == 502 and "could not reach the upstream" in json.loads(data)["error"]


def test_a_credential_gone_since_the_start_is_a_502_and_asks_nothing_upstream(served, auth):
    up = served(auth={"credential": "api"})
    auth({})  # taken out of auth.json while the proxy runs
    resp, data = up.request("GET", "/x")
    assert resp.status == 502 and "could not obtain upstream credentials" in json.loads(data)["error"]
    assert up.seen == []



# --- what the proxy logs (LOG-30, LOG-34..LOG-36, SEC-86..SEC-88) --------------------------------------

def test_a_request_is_logged_at_debug_alone_without_its_query_headers_or_body(served, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    up = served(auth={"credential": "api"})
    up.request("POST", "/v1/x?sig=QSECRET#FSECRET", body=b'{"p": "BSECRET"}', headers={"Authorization": "Bearer HSECRET"})
    said = capsys.readouterr().err
    assert " DEBUG credential proxy: " in said and "/v1/x" in said, said
    assert not [w for w in ("QSECRET", "FSECRET", "BSECRET", "HSECRET", "real-key") if w in said], said
    assert not [line for line in said.splitlines() if " DEBUG " not in line], said
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG")
    up.request("GET", "/v1/y")
    assert capsys.readouterr().err == ""  # debug off: nothing of a request that succeeds


def test_an_unreachable_upstream_is_warned_once_per_reason_and_its_recovery_said(served, monkeypatch, capsys):
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG", raising=False)
    up = served()
    up.error = urllib.error.URLError("connection refused")
    up.request("GET", "/x")
    up.request("GET", "/x")
    warned = [line for line in capsys.readouterr().err.splitlines() if " WARNING " in line]
    assert len(warned) == 1 and "connection refused" in warned[0] and "route " in warned[0], warned
    up.error = None
    up.request("GET", "/x")
    [back] = capsys.readouterr().err.splitlines()
    assert " INFO credential proxy: " in back and "after failing for" in back, back


# --- proxy.py's command line ---------------------------------------------------------------

def run_proxy(monkeypatch, tmp, routes, while_up=None, auth_file=None):
    """proxy.py's main() in-process: while_up() runs once its sockets are served, instead of parking."""
    (tmp / "routes.json").write_text(json.dumps(routes))
    argv = ["proxy.py", *(["--auth-file", str(auth_file)] if auth_file else []), str(tmp / "routes.json"), str(tmp)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(proxy.os, "setsid", lambda: None)

    class Parked(threading.Event):
        def wait(self, timeout=None):
            if sys._getframe(1).f_code is not proxy.main.__code__:  # the threads' own events
                return super().wait(timeout)
            (while_up or (lambda: None))()
            raise KeyboardInterrupt
    monkeypatch.setattr(proxy.threading, "Event", Parked)
    return proxy.main()


@pytest.mark.parametrize("entries, code", [({"k": {"type": "api-key", "key": "x"}}, 0), ({"k": {"type": "api-key"}}, 1)])
def test_check_takes_the_routes_as_a_start_would_and_serves_nothing(monkeypatch, short_tmp, auth, capsys, entries, code):
    """--check: what a run sharing a running proxy asks of it (UPX-08, UPX-23)."""
    auth(entries)
    (short_tmp / "routes.json").write_text(json.dumps([{"name": "api", "upstream": "https://a.example",
                                                         "auth": {"credential": "k"}}]))
    monkeypatch.setattr(sys, "argv", ["proxy.py", "--auth-file", str(auth.file), "--check", str(short_tmp / "routes.json")])
    monkeypatch.setattr(proxy.os, "setsid", lambda: pytest.fail("a check does not detach"))
    assert proxy.main() == code
    assert ("lacks key" in capsys.readouterr().err) is bool(code)
    assert sorted(p.name for p in short_tmp.iterdir()) == ["routes.json"]


def test_each_route_is_served_on_its_own_socket_that_root_can_reach(monkeypatch, short_tmp, auth):
    up = Upstream()
    monkeypatch.setattr(proxy, "_open", up)
    auth({"api": {"type": "api-key", "key": "real-key"}})
    (short_tmp / "sandbox").mkdir()
    (short_tmp / "sandbox/other.sock").write_text("a stale one")
    asked = []

    def while_up():
        for name in ("api", "other"):
            assert oct((short_tmp / f"sandbox/{name}.sock").stat().st_mode & 0o777) == "0o666"
            asked.append(unix_request(short_tmp / f"sandbox/{name}.sock", "GET", "/x")[0].status)
    routes = [{"name": "api", "upstream": "https://a.example", "auth": {"credential": "api"}},
              {"name": "other", "upstream": "https://b.example"}]
    assert run_proxy(monkeypatch, short_tmp, routes, while_up, auth_file=auth.file) == 0
    assert asked == [200, 200]
    assert [r.full_url for r in up.seen] == ["https://a.example/x", "https://b.example/x"]
    assert up.headers(0)["authorization"] == "Bearer real-key" and "authorization" not in up.headers(1)


def test_a_socket_whose_path_is_past_af_unixs_108_bytes_is_served(monkeypatch, short_tmp):
    """Bound through its directory's descriptor: a socket directory deep in HOME serves all the same."""
    up = Upstream()
    monkeypatch.setattr(proxy, "_open", up)
    deep = short_tmp / ("d" * 120)
    deep.mkdir()
    asked = []

    def while_up():
        sock = deep / "sandbox" / ("n" * 64 + ".sock")
        assert len(str(sock).encode()) > 108 and sock.is_socket()
        folder = os.open(sock.parent, os.O_PATH | os.O_DIRECTORY)
        try:
            asked.append(unix_request(f"/proc/self/fd/{folder}/{sock.name}", "GET", "/x")[0].status)
        finally:
            os.close(folder)
    assert run_proxy(monkeypatch, deep, [{"name": "n" * 64, "upstream": "https://a.example"}], while_up) == 0
    assert asked == [200]


def test_a_routes_containers_decide_which_socket_directories_serve_it(monkeypatch, short_tmp):
    """sandbox/ is mounted into the sandbox, siblings/ into the containers beside it: a route is
    served only in the directories of the containers it is for (both by default)."""
    monkeypatch.setattr(proxy, "_open", Upstream())
    found = {}

    def while_up():
        for d in ("sandbox", "siblings"):
            found[d] = sorted(p.name for p in (short_tmp / d).iterdir())
            assert oct((short_tmp / d).stat().st_mode & 0o777) == "0o755"
            found[d + "/routes"] = (short_tmp / d / "routes").read_text()
            assert oct((short_tmp / d / "routes").stat().st_mode & 0o777) == "0o644"
        assert unix_request(short_tmp / "siblings/demo.sock", "GET", "/x")[0].status == 200
    routes = [{"name": "both", "upstream": "https://a.example", "port": 8081},
              {"name": "agent", "upstream": "https://a.example", "containers": "sandbox", "port": 8082, "brief": False},
              {"name": "demo", "upstream": "https://a.example", "containers": "siblings", "port": 8082},
              {"name": "portless", "upstream": "https://a.example", "containers": "sandbox"}]
    assert run_proxy(monkeypatch, short_tmp, routes, while_up) == 0
    assert found == {"sandbox": ["agent.sock", "both.sock", "portless.sock", "routes"],
                     "siblings": ["both.sock", "demo.sock", "routes"],
                     # what the container's forwarder bridges: "<port> <name> <brief>", a route of a port each
                     "sandbox/routes": "8081 both 1\n8082 agent 0\n", "siblings/routes": "8081 both 1\n8082 demo 1\n"}


@pytest.mark.parametrize("routes, message", [
    ([{"name": "api", "upstream": "http://x", "containers": "demo"}],
     "route 'api': containers is sandbox, siblings or both, not 'demo'"),
    ([{"name": "api", "upstream": "http://x", "allowMethods": []}], "route 'api': route 'api': allowMethods is empty"),
    ([{"name": "x" * 65, "upstream": "http://x"}], "a name takes 1 to 64 letters"),
    ([{"name": "a b", "upstream": "http://x"}], "route 'a b': a name takes 1 to 64 letters"),
    ([{"name": "api", "upstream": "http://x", "port": "eighty"}], "route 'api': port must be a number"),
    ([{"name": "api", "upstream": "http://x", "auth": {"credential": "nobody"}}],
     "route 'api': auth.credential 'nobody' needs the authentications file"),
])
def test_a_bad_route_fails_the_start_saying_what_is_wrong(monkeypatch, capsys, short_tmp, routes, message):
    assert run_proxy(monkeypatch, short_tmp, routes) == 1
    assert message in capsys.readouterr().err

forward = load("src/services/credproxy/container/forward.py")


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


def unix_echo(path):
    """The host proxy's socket, stood in for by an echo server."""
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(path))
    srv.listen()

    def loop():
        while True:
            conn, _ = srv.accept()
            with conn:
                while data := conn.recv(1024):
                    conn.sendall(data)
    threading.Thread(target=loop, daemon=True).start()
    return srv


def recv_all(sock):
    chunks = []
    while data := sock.recv(4096):
        chunks.append(data)
    return b"".join(chunks)


def start_serve(sock_path):
    lsock = socket.socket()
    lsock.bind(("127.0.0.1", 0))
    lsock.listen()
    port = lsock.getsockname()[1]
    threading.Thread(target=forward.serve, args=({lsock: (port, str(sock_path))},), daemon=True).start()
    return port


def test_connections_to_a_port_are_bridged_to_its_socket(short_tmp):
    unix_echo(short_tmp / "r.sock")
    port = start_serve(short_tmp / "r.sock")
    for _ in range(2):  # one after another, each its own bridge
        with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
            c.sendall(b"ping")
            c.shutdown(socket.SHUT_WR)
            assert recv_all(c) == b"ping"


def test_without_the_host_socket_a_connection_is_dropped(short_tmp, capsys):
    port = start_serve(short_tmp / "absent.sock")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
        assert recv_all(c) == b""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
        assert recv_all(c) == b""
    said = capsys.readouterr().out.splitlines()
    # LOG-14, LOG-34: warned once in LOG-10's format, the same failure again at debug alone (off here)
    assert len(said) == 1, said
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d WARNING credential proxy: 127\.0\.0\.1:\d+: ", said[0]), said
    assert f"127.0.0.1:{port}: the host's socket {short_tmp}/absent.sock" in said[0]


def test_a_taken_port_fails_the_start(monkeypatch, capsys, short_tmp):
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    monkeypatch.setattr(sys, "argv", ["forward.py", "--log", str(short_tmp / "log"), f"{port}=/x.sock"])
    assert forward.main() == 1
    assert f"cannot listen on 127.0.0.1:{port}" in capsys.readouterr().err
    taken.close()


@pytest.fixture
def forked(monkeypatch, short_tmp):
    """forward.py's main() with its fork faked: .child says which side it plays; what it served, and
    onto which of its stdio it put which file, are recorded."""
    did = types.SimpleNamespace(child=False, served=None, dups={})
    monkeypatch.setattr(forward.os, "fork", lambda: 0 if did.child else 4242)
    monkeypatch.setattr(forward.os, "setsid", lambda: None)
    monkeypatch.setattr(forward.os, "dup2", lambda fd, to: did.dups.__setitem__(to, os.readlink(f"/proc/self/fd/{fd}")))
    monkeypatch.setattr(forward, "serve", lambda listeners: setattr(did, "served", listeners))
    ports = []
    for _ in range(2):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            ports.append(s.getsockname()[1])
    log = short_tmp / "forward.log"
    monkeypatch.setattr(sys, "argv", ["forward.py", "--log", str(log), f"{ports[0]}=/run/a.sock", f"{ports[1]}=/run/b.sock"])
    did.ports, did.log = ports, log
    yield did
    for lsock in did.served or ():
        lsock.close()


def test_every_port_is_bound_before_it_detaches(forked):
    assert forward.main() == 0  # the parent, the container's start, goes on
    assert forked.served is None and not forked.log.exists()


def test_the_detached_child_serves_every_route_with_its_output_in_the_log(forked):
    forked.child = True
    assert forward.main() == 0
    assert sorted((lsock.getsockname(), route) for lsock, route in forked.served.items()) == [
        (("127.0.0.1", p), (p, s)) for p, s in sorted(zip(forked.ports, ["/run/a.sock", "/run/b.sock"]))]
    assert forked.dups == {0: os.devnull, 1: str(forked.log), 2: str(forked.log)}
    assert forked.log.stat().st_mode & 0o777 == 0o600


# --- providers: an agent's or a plugin's code saying what authenticates a request ------------

PROVIDER = '''
calls = []

class Headers:
    def __init__(self, options, core):
        if options.get("fail"):
            raise ValueError("no login here")
        self.options, self.core = options, core

    def headers(self):
        calls.append(1)
        return {"Authorization": f"Bearer {self.options['token']}-{len(calls)}"}

def provider(options, core):
    return Headers(options, core)
'''


@pytest.fixture
def providers(tmp_path, monkeypatch):
    """A directory providers may be loaded from (as agents/ and plugins/ are), with one in it."""
    root = tmp_path / "agents"
    (root / "a/host").mkdir(parents=True)
    (root / "a/host/p.py").write_text(PROVIDER)
    monkeypatch.setattr(proxy, "PROVIDER_ROOTS", (f"{root}/",))
    return root


def test_the_providers_may_be_loaded_from_the_agents_and_the_plugins_alone():
    assert proxy.PROVIDER_ROOTS == (f"{REPO}/agents/", f"{REPO}/plugins/")


def test_a_provider_says_the_headers_of_every_request(providers, served):
    up = served(auth={"provider": str(providers / "a/host/p.py"), "options": {"token": "t"}})
    up.request("GET", "/x", headers={"Authorization": "Bearer placeholder"})
    up.request("GET", "/x")
    assert [up.headers(i)["authorization"] for i in (0, 1)] == ["Bearer t-1", "Bearer t-2"]
    assert route(auth={"provider": str(providers / "a/host/p.py"), "options": {"token": "t"}}).injector.kind() == "provider"


@pytest.mark.parametrize("auth, message", [
    ({"provider": "/etc/passwd"}, "is not a provider of an agent's or a plugin's"),
    ({"provider": "{root}/../outside.py"}, "is not a provider of an agent's or a plugin's"),
    ({"provider": "{root}/a/host/link.py"}, "is not a provider of an agent's or a plugin's"),
    ({"provider": "{root}/a/host/none.py"}, "has no provider(options, core)"),
    ({"provider": "{root}/a/host/p.py", "options": ["x"]}, "auth.options must be an object"),
    ({"provider": "{root}/a/host/p.py", "credential": "api"}, "a credential or a provider, not both"),
    ({"provider": "{root}/a/host/p.py", "options": {"fail": True}}, "no login here"),
    ({"provider": 7}, "is not a provider"),
])
def test_a_provider_that_cannot_be_is_refused_at_the_start(providers, auth, message):
    (providers.parent / "outside.py").write_text(PROVIDER)
    (providers / "a/host/link.py").symlink_to(providers.parent / "outside.py")  # out of the roots, by a link
    (providers / "a/host/none.py").write_text("x = 1\n")
    auth = {k: v.replace("{root}", str(providers)) if isinstance(v, str) else v for k, v in auth.items()}
    with pytest.raises(ValueError, match=re.escape(message)):
        route(auth=auth)


def test_a_provider_names_the_types_and_fields_of_credential_it_takes(auth):
    auth({"t": {"type": "claude-token", "token": "oat"}, "empty": {"type": "claude-token"}})
    assert proxy.credential("t", ("claude-token",), {"claude-token": ["token"]})["token"] == "oat"
    with pytest.raises(ValueError, match="a route takes an api-key"):
        proxy.credential("t")
    with pytest.raises(ValueError, match="lacks token"):
        proxy.credential("empty", ("claude-token",), {"claude-token": ["token"]})


# --- streamed answers ----------------------------------------------------------------------

def test_a_streaming_route_relays_the_answer_chunked_and_unrewritten(served):
    up = served(stream=True, port=8080)
    up.reply = (200, {"Content-Type": "text/event-stream", "Content-Length": "99", "Location": "https://api.example.com/n"},
                b"event: a\ndata: https://api.example.com\n\n" * 3)
    resp, data = up.request("POST", "/v1/messages", body=b'{"say": "http://127.0.0.1:8080"}',
                            headers={"Content-Type": "application/json"})
    assert resp.status == 200 and resp.getheader("Transfer-Encoding") == "chunked"
    assert resp.getheader("Content-Length") is None and resp.getheader("Location") == "https://api.example.com/n"
    assert data == b"event: a\ndata: https://api.example.com\n\n" * 3
    # rewriteUrls still says what goes out: a streaming route of the agent's own turns it off
    assert up.seen[0].data == b'{"say": "https://api.example.com"}'


@pytest.mark.parametrize("method, status", [("HEAD", 200), ("GET", 204)])
def test_a_streaming_route_sends_no_body_where_there_is_none(served, method, status):
    up = served(stream=True)
    up.reply = (status, {"Content-Type": "application/json"}, b"")
    resp, data = up.request(method, "/x")
    assert (resp.status, data, resp.getheader("Content-Length")) == (status, b"", "0")


def test_a_streaming_routes_error_passes_through_whole(served):
    up = served(stream=True)
    up.reply = (429, {"Content-Type": "application/json"}, b'{"error": "slow down"}')
    resp, data = up.request("GET", "/x")
    assert (resp.status, data) == (429, b'{"error": "slow down"}')


def test_a_streaming_route_waits_longer_on_its_upstream(served):
    timeouts = []
    up = served(stream=True)
    plain = proxy._open

    def recording(req, timeout=None):
        timeouts.append(timeout)
        return plain(req, timeout=timeout)
    proxy._open = recording
    try:
        up.request("GET", "/x")
    finally:
        proxy._open = plain
    assert timeouts == [proxy.STREAM_TIMEOUT]
