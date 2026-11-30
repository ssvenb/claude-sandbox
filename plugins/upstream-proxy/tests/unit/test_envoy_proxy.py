"""plugins/upstream-proxy/host/envoy_proxy.py, the Envoy prototype, in parts: the Envoy config it
generates from the routes, the credential files Envoy reads, and its command line. How it behaves
running, next to proxy.py, is in ../integration/test_upstream_proxy.py."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
from support.harness import load

envoy_proxy = load("plugins/upstream-proxy/host/envoy_proxy.py")
proxy = envoy_proxy.proxy
ENVOY = shutil.which(os.environ.get("ENVOY_BIN") or "envoy")


@pytest.fixture
def auth(tmp_path, monkeypatch):
    file = tmp_path / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "real-key"}}))
    file.chmod(0o600)
    monkeypatch.setattr(proxy, "AUTH_FILE", str(file))
    return file


def route(**cfg):
    return proxy._Route({"name": "r", "upstream": "https://api.example.com", **cfg})


def hcm(config, i=0):
    return config["static_resources"]["listeners"][i]["filter_chains"][0]["filters"][0]["typed_config"]


def filters(config, i=0):
    return {f["name"].rsplit(".", 1)[1]: f["typed_config"] for f in hcm(config, i)["http_filters"]}


@pytest.mark.parametrize("prefix, path, ok", [
    ("/v1/", "/v1/x", True), ("/v1/", "/v1", False), ("/v1/models", "/v1/models", True),
    ("/v1/models", "/v1/models/a", True), ("/v1/models", "/v1/modelsX", False), ("/a.b", "/aXb", False),
])
def test_path_prefixes_match_whole_segments_as_proxy_py_does(prefix, path, ok):
    assert bool(re.match(envoy_proxy._path_regex(prefix), path)) == ok
    assert route(allowPaths=[prefix]).permits("GET", path) == ok


def test_rbac_only_where_a_route_restricts_something():
    assert envoy_proxy.rbac(route()) is None
    rules = envoy_proxy.rbac(route(allowMethods=["get", "POST"], allowPaths=["/v1/"]))["typed_config"]["rules"]
    [perm] = rules["policies"]["route"]["permissions"]
    methods, paths = perm["and_rules"]["rules"]
    assert [r["header"]["string_match"]["exact"] for r in methods["or_rules"]["rules"]] == ["GET", "POST"]
    assert [r["url_path"]["path"]["safe_regex"]["regex"] for r in paths["or_rules"]["rules"]] == ["^/v1/.*$"]


def test_credential_header_follows_the_credential(auth):
    assert envoy_proxy.credential_header(route()) is None
    assert envoy_proxy.credential_header(route(auth={"credential": "api"})) == "Authorization"
    assert envoy_proxy.credential_header(route(auth={"credential": "api", "header": "x-api-key"})) == "x-api-key"


def test_the_secret_file_holds_the_header_value_and_is_replaced_only_on_change(auth, tmp_path):
    r = route(auth={"credential": "api"})
    envoy_proxy.write_secret(str(tmp_path), r)
    path = tmp_path / "r.json"
    [res] = json.loads(path.read_text())["resources"]
    assert res["name"] == "r" and res["generic_secret"]["secret"]["inline_string"] == "Bearer real-key"
    inode = path.stat().st_ino
    envoy_proxy.write_secret(str(tmp_path), r)
    assert path.stat().st_ino == inode  # unchanged: not rewritten, so Envoy reloads nothing
    auth.write_text(json.dumps({"api": {"type": "api-key", "key": "rotated"}}))
    envoy_proxy.write_secret(str(tmp_path), r)
    assert path.stat().st_ino != inode and "rotated" in path.read_text()
    assert sorted(os.listdir(tmp_path)) == ["auth.json", "r.json"]  # no temp file left behind


def test_bootstrap_listens_on_each_routes_socket_and_verifies_tls(auth, tmp_path):
    routes = [route(auth={"credential": "api"}, maxBodyBytes=5),
              proxy._Route({"name": "plain", "upstream": "http://10.0.0.1:8080/base/"})]
    config = envoy_proxy.bootstrap(routes, "/socks", str(tmp_path))
    listeners, clusters = config["static_resources"]["listeners"], config["static_resources"]["clusters"]
    assert [lst["address"]["pipe"] for lst in listeners] == [{"path": "/socks/r.sock", "mode": 0o666},
                                                             {"path": "/socks/plain.sock", "mode": 0o666}]
    tls = clusters[0]["transport_socket"]["typed_config"]
    assert tls["sni"] == "api.example.com"
    assert tls["common_tls_context"]["validation_context"]["match_typed_subject_alt_names"][0]["matcher"] == \
        {"exact": "api.example.com"}
    assert "transport_socket" not in clusters[1]
    assert clusters[1]["load_assignment"]["endpoints"][0]["lb_endpoints"][0]["endpoint"]["address"] == \
        {"socket_address": {"address": "10.0.0.1", "port_value": 8080}}
    m = hcm(config)
    assert (m["normalize_path"], m["merge_slashes"], m["path_with_escaped_slashes_action"]) == \
        (True, True, "REJECT_REQUEST")
    [entry] = m["route_config"]["virtual_hosts"][0]["routes"]
    assert entry["route"]["host_rewrite_literal"] == "api.example.com"
    assert "x-forwarded-proto" in entry["request_headers_to_remove"]
    assert hcm(config, 1)["route_config"]["virtual_hosts"][0]["routes"][0]["route"]["regex_rewrite"][
        "substitution"] == r"/base\1"
    assert list(filters(config)) == ["lua", "credential_injector", "router"]
    assert list(filters(config, 1)) == ["lua", "router"]  # no credential, no injector
    injector = filters(config)["credential_injector"]
    assert injector["overwrite"] is True
    assert injector["credential"]["typed_config"]["credential"]["sds_config"]["path_config_source"] == {
        "path": str(tmp_path / "r.json"), "watched_directory": {"path": str(tmp_path)}}
    lua = filters(config)["lua"]["default_source_code"]["inline_string"]
    assert "local MAX_BODY = 5" in lua and "pcall" in lua


def test_lua_embeds_the_rewrite_pairs_and_refuses_what_it_cannot_quote():
    lua = envoy_proxy.lua_source(route(port=8081))
    assert 'local OUT = {{"http://127.0.0.1:8081", "https://api.example.com"}' in lua
    assert "local IN = {}" in envoy_proxy.lua_source(route(port=8081, rewriteUrls=False))
    with pytest.raises(ValueError, match="cannot embed"):
        envoy_proxy._lua_string("http://exämple")


@pytest.mark.skipif(not ENVOY, reason="envoy is not installed (set ENVOY_BIN)")
def test_envoy_accepts_the_generated_config(auth, tmp_path):
    routes = [route(auth={"credential": "api"}, allowMethods=["GET"], allowPaths=["/v1/"], port=8081),
              proxy._Route({"name": "plain", "upstream": "http://127.0.0.1:9/base"})]
    envoy_proxy.write_secret(str(tmp_path), routes[0])
    (tmp_path / "envoy.json").write_text(json.dumps(envoy_proxy.bootstrap(routes, str(tmp_path), str(tmp_path))))
    done = subprocess.run([ENVOY, "--mode", "validate", "-c", tmp_path / "envoy.json", "--disable-hot-restart"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_without_envoy_it_says_so(tmp_path, monkeypatch, capsys):
    (tmp_path / "routes.json").write_text("[]")
    monkeypatch.setenv("ENVOY_BIN", "/nonexistent/envoy")
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(sys, "argv", ["envoy_proxy.py", str(tmp_path / "routes.json"), str(tmp_path)])
    monkeypatch.setattr(envoy_proxy.os, "setsid", lambda: None)
    assert envoy_proxy.main() == 1
    assert "envoy not found" in capsys.readouterr().err


def test_a_bad_route_fails_the_start_saying_what_is_wrong(tmp_path, monkeypatch, capsys):
    (tmp_path / "routes.json").write_text(json.dumps([{"name": "api", "upstream": "x"}]))
    monkeypatch.setenv("ENVOY_BIN", sys.executable)  # never started: the route fails first
    monkeypatch.setattr(sys, "argv", ["envoy_proxy.py", str(tmp_path / "routes.json"), str(tmp_path)])
    monkeypatch.setattr(envoy_proxy.os, "setsid", lambda: None)
    assert envoy_proxy.main() == 1
    assert "route 'api': route 'api': upstream must be an absolute http(s) URL" in capsys.readouterr().err
