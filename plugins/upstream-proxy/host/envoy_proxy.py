#!/usr/bin/env python3
"""PROTOTYPE: upstream-proxy's routes served by Envoy instead of proxy.py's own HTTP handler.

Usage: envoy_proxy.py [--auth-file FILE] <routes.json> <socket-dir>   (proxy.py's command line)

What Envoy does here: listen on each route's unix socket, normalize the path and enforce the
method/path allowlists (RBAC), forward to the upstream over verified
TLS without following redirects, and inject the credential (credential_injector) from a file it
watches. A Lua filter caps the request body, strips the client's own credentials, and does the localUrl <-> upstream rewrite
in headers and text bodies, which Envoy has no built-in filter for.

What stays in Python, in this process: checking the routes and resolving their credentials, both
borrowed from proxy.py. An api-key is read from auth.json, an oauth2-client's or a
gcp-service-account's token minted (impersonation and access boundaries included). The resulting
header value is written to the route's secret file every REFRESH seconds, and Envoy picks up the
change by itself. This process then supervises Envoy: it stops it when it is stopped, and exits
when it exits.

Set ENVOY_BIN to the envoy binary if it is not on PATH.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import importlib.util
import json
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.parse



def _load_proxy():
    """proxy.py next to this file, by path: "import proxy" could find another module of that name."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "proxy.py")
    spec = importlib.util.spec_from_file_location("upstream_proxy_py", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


proxy = _load_proxy()  # the routes' validation and credentials, shared with the Python proxy

# seconds between re-reading auth.json / renewing minted tokens
REFRESH = float(os.environ.get("UPSTREAM_PROXY_REFRESH") or 30)
# Lua's body() holds a whole body in memory, up to the connection's buffer limit.
MIN_BUFFER = 32 * 1024 * 1024


def log(msg: str) -> None:
    print(f"[upstream-proxy] {msg}", file=sys.stderr, flush=True)


def _any(type_url: str, **fields) -> dict:
    return {"@type": f"type.googleapis.com/{type_url}", **fields}


def _lua_string(s: str) -> str:
    out = json.dumps(s)
    if "\\u" in out:  # JSON's \uXXXX is not a Lua escape; a URL never needs one
        raise ValueError(f"cannot embed {s!r} in the Lua filter")
    return out


def lua_source(route: proxy._Route) -> str:
    """The Lua filter: cap the request body, drop the client's credentials, and rewrite
    localUrl <-> upstream in headers and text bodies."""
    def pairs(ps):
        return "{" + ", ".join(f"{{{_lua_string(a.decode())}, {_lua_string(b.decode())}}}" for a, b in ps) + "}"
    markers = "{" + ", ".join(_lua_string(m) for m in proxy.REWRITABLE_TYPES) + "}"
    return f"""
local OUT = {pairs(route._out_pairs)}
local IN = {pairs(route._in_pairs)}
local MARKERS = {markers}
local MAX_BODY = {route.max_body}
local STRIP = {{["authorization"] = true, ["api-key"] = true, ["x-api-key"] = true, ["accept-encoding"] = true}}

local function replace(s, from, to)
  local out, i = {{}}, 1
  while true do
    local a, b = string.find(s, from, i, true)
    if not a then break end
    out[#out + 1] = s:sub(i, a - 1)
    out[#out + 1] = to
    i = b + 1
  end
  out[#out + 1] = s:sub(i)
  return table.concat(out)
end

local function swap(s, swaps)
  for _, p in ipairs(swaps) do s = replace(s, p[1], p[2]) end
  return s
end

local function rewritable(ct)
  if not ct then return false end
  ct = string.lower(ct:gsub(";.*$", "")):match("^%s*(.-)%s*$")
  if ct == "" then return false end
  for _, m in ipairs(MARKERS) do
    if string.find(ct, m, 1, true) then return true end
  end
  return false
end

local function rewrite(handle, swaps, strip, skip)
  local hs = handle:headers()
  local drop, change = {{}}, {{}}
  for k, v in pairs(hs) do
    if strip[k] then
      drop[#drop + 1] = k
    elseif #swaps > 0 and k:sub(1, 1) ~= ":" and not skip[k] then
      local n = swap(v, swaps)
      if n ~= v then change[k] = n end
    end
  end
  for _, k in ipairs(drop) do hs:remove(k) end
  for k, v in pairs(change) do hs:replace(k, v) end
  if #swaps > 0 and rewritable(hs:get("content-type")) then
    local body = handle:body()
    if body and body:length() > 0 then
      local s = body:getBytes(0, body:length())
      local n = swap(s, swaps)
      if n ~= s then body:setBytes(n) end
    end
  end
end

local function too_large(handle)
  handle:respond({{[":status"] = "413", ["content-type"] = "application/json"}},
                 '{{"error": "request body too large"}}')
end

local function on_request(handle)
  local hs = handle:headers()
  local length = tonumber(hs:get("content-length") or "")
  if length and length > MAX_BODY then return too_large(handle) end
  if not length and hs:get("transfer-encoding") then  -- chunked: count it
    local body = handle:body()
    if body and body:length() > MAX_BODY then return too_large(handle) end
  end
  rewrite(handle, OUT, STRIP, {{["content-length"] = true, ["content-type"] = true}})
end

local function on_response(handle)
  rewrite(handle, IN, {{["content-encoding"] = true}}, {{["content-length"] = true, ["content-type"] = true}})
end

-- Envoy logs a script error and carries on with the request as it is: fail closed instead, or a bug
-- here would forward the client's own credentials and the dummy URLs.
local function guarded(fn, handle)
  local ok, err = pcall(fn, handle)
  if not ok then
    handle:logErr(tostring(err))
    handle:respond({{[":status"] = "500", ["content-type"] = "application/json"}},
                   '{{"error": "sandbox proxy error"}}')
  end
end

function envoy_on_request(handle) guarded(on_request, handle) end
function envoy_on_response(handle) guarded(on_response, handle) end
"""


def _path_regex(prefix: str) -> str:
    """proxy.py's whole-segment prefix match as an RE2 regex on the (normalized) path."""
    body = re.escape(prefix)
    return f"^{body}.*$" if prefix.endswith("/") else f"^{body}(/.*)?$"


def rbac(route: proxy._Route) -> dict | None:
    rules = []
    if route.methods is not None:
        rules.append({"or_rules": {"rules": [{"header": {"name": ":method", "string_match": {"exact": m}}}
                                             for m in sorted(route.methods)]}})
    if route.paths != ("/",):
        rules.append({"or_rules": {"rules": [{"url_path": {"path": {"safe_regex": {"regex": _path_regex(p)}}}}
                                             for p in route.paths]}})
    if not rules:
        return None
    return {"name": "envoy.filters.http.rbac", "typed_config": _any(
        "envoy.extensions.filters.http.rbac.v3.RBAC",
        rules={"action": "ALLOW", "policies": {"route": {
            "permissions": [{"and_rules": {"rules": rules}}], "principals": [{"any": True}]}}})}


def credential_header(route: proxy._Route) -> str | None:
    """The header the route's credential goes in; None without a credential."""
    if not route.injector.name:
        return None
    if route.injector.kind() == "api-key" and route.injector.spec.get("header"):
        return route.injector.spec["header"]
    return "Authorization"


def secret_file(secret_dir: str, route: proxy._Route) -> str:
    return os.path.join(secret_dir, f"{route.name}.json")


def write_secret(secret_dir: str, route: proxy._Route) -> None:
    """The route's current header value, swapped in atomically: Envoy watches the directory."""
    header = credential_header(route)
    value = route.injector.headers()[header]
    doc = {"resources": [_any("envoy.extensions.transport_sockets.tls.v3.Secret", name=route.name,
                              generic_secret={"secret": {"inline_string": value}})]}
    path = secret_file(secret_dir, route)
    with contextlib.suppress(FileNotFoundError), open(path, encoding="utf-8") as fh:
        if json.load(fh) == doc:
            return
    fd, tmp = tempfile.mkstemp(dir=secret_dir, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    os.replace(tmp, path)


def http_filters(route: proxy._Route, secret_dir: str) -> list[dict]:
    filters = []
    if (r := rbac(route)) is not None:
        filters.append(r)
    # No buffer filter for the body cap: its limit covers the whole stream, so an Envoy reply longer
    # than maxBodyBytes (its own 413 included) turned into a 500. The Lua filter checks the length.
    filters.append({"name": "envoy.filters.http.lua", "typed_config": _any(
        "envoy.extensions.filters.http.lua.v3.Lua", default_source_code={"inline_string": lua_source(route)})})
    if (header := credential_header(route)) is not None:
        filters.append({"name": "envoy.filters.http.credential_injector", "typed_config": _any(
            "envoy.extensions.filters.http.credential_injector.v3.CredentialInjector",
            overwrite=True,
            credential={"name": "envoy.http.injected_credentials.generic", "typed_config": _any(
                "envoy.extensions.http.injected_credentials.generic.v3.Generic",
                header=header,
                credential={"name": route.name, "sds_config": {"path_config_source": {
                    "path": secret_file(secret_dir, route), "watched_directory": {"path": secret_dir}}}})})})
    filters.append({"name": "envoy.filters.http.router",
                    "typed_config": _any("envoy.extensions.filters.http.router.v3.Router", suppress_envoy_headers=True)})
    return filters


def _ca_file() -> str:
    paths = ssl.get_default_verify_paths()
    for candidate in (paths.cafile, paths.openssl_cafile, "/etc/ssl/certs/ca-certificates.crt",
                      "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem"):
        if candidate and os.path.isfile(candidate):
            return candidate
    raise ValueError("no CA bundle found to verify upstreams against")


def bootstrap(routes: list[proxy._Route], sock_dir: str, secret_dir: str) -> dict:
    listeners, clusters = [], []
    for route in routes:
        up = urllib.parse.urlsplit(route.upstream)
        tls = up.scheme == "https"
        port = up.port or (443 if tls else 80)
        buffer = max(route.max_body, MIN_BUFFER)
        action = {"cluster": route.name, "host_rewrite_literal": up.netloc, "timeout": f"{proxy.TIMEOUT}s"}
        # What Envoy adds about itself. Removed by the router, after routing: x-forwarded-proto removed
        # in Lua clears the route cache, and the request then matches no route (404 NR).
        route_headers = {"request_headers_to_remove": ["x-envoy-original-host", "x-request-id", "x-forwarded-proto"]}
        if up.path:  # an upstream with a base path: proxy.py forwards to upstream + path
            action["regex_rewrite"] = {"pattern": {"regex": "^(.*)$"}, "substitution": up.path + r"\1"}
        hcm = _any(
            "envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
            stat_prefix=route.name,
            normalize_path=True,
            merge_slashes=True,
            path_with_escaped_slashes_action="REJECT_REQUEST",
            generate_request_id=False,
            server_header_transformation="PASS_THROUGH",
            access_log=[{"name": "envoy.access_loggers.stderr", "typed_config": _any(
                "envoy.extensions.access_loggers.stream.v3.StderrAccessLog",
                log_format={"text_format_source": {"inline_string":
                    f"[upstream-proxy] {route.name}: %REQ(:METHOD)% %REQ(X-ENVOY-ORIGINAL-PATH?:PATH)% "
                    "%RESPONSE_CODE% %RESPONSE_FLAGS%\n"}})}],
            route_config={"virtual_hosts": [{"name": route.name, "domains": ["*"], "routes": [
                {"match": {"prefix": "/"}, "route": action, **route_headers}]}]},
            http_filters=http_filters(route, secret_dir),
        )
        listeners.append({
            "name": route.name,
            "address": {"pipe": {"path": os.path.join(sock_dir, f"{route.name}.sock"), "mode": 0o666}},
            "per_connection_buffer_limit_bytes": buffer,
            "filter_chains": [{"filters": [{"name": "envoy.filters.network.http_connection_manager",
                                            "typed_config": hcm}]}],
        })
        cluster = {
            "name": route.name,
            "type": "LOGICAL_DNS",
            "dns_lookup_family": "V4_PREFERRED",
            "connect_timeout": "10s",
            "per_connection_buffer_limit_bytes": buffer,
            "load_assignment": {"cluster_name": route.name, "endpoints": [{"lb_endpoints": [
                {"endpoint": {"address": {"socket_address": {"address": up.hostname, "port_value": port}}}}]}]},
        }
        if tls:
            cluster["transport_socket"] = {"name": "envoy.transport_sockets.tls", "typed_config": _any(
                "envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext",
                sni=up.hostname,
                common_tls_context={"validation_context": {
                    "trusted_ca": {"filename": _ca_file()},
                    "match_typed_subject_alt_names": [{"san_type": "DNS", "matcher": {"exact": up.hostname}}]}})}
        clusters.append(cluster)
    return {"node": {"id": "upstream-proxy", "cluster": "upstream-proxy"},
            "static_resources": {"listeners": listeners, "clusters": clusters}}


def refresh(routes: list[proxy._Route], secret_dir: str, stop: threading.Event) -> None:
    """Keep every route's secret file current. A failure keeps the last good value in Envoy."""
    while not stop.wait(REFRESH):
        for route in routes:
            if credential_header(route) is None:
                continue
            try:
                write_secret(secret_dir, route)
            except Exception as e:  # noqa: BLE001 - logged; Envoy goes on with the last value
                log(f"{route.name}: credential refresh failed, keeping the last one: {e}")


def _die_with_parent() -> None:
    """Linux: Envoy gets SIGTERM if this supervisor dies, even by SIGKILL, so it is never orphaned."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth-file", metavar="FILE")
    parser.add_argument("routes_file")
    parser.add_argument("sock_dir")
    args = parser.parse_args()
    proxy.AUTH_FILE = args.auth_file

    with contextlib.suppress(OSError):
        os.setsid()

    envoy = shutil.which(os.environ.get("ENVOY_BIN") or "envoy")
    if not envoy:
        log("envoy not found: install it or set ENVOY_BIN")
        return 1

    with open(args.routes_file, encoding="utf-8") as fh:
        raw = json.load(fh)
    secret_dir = tempfile.mkdtemp(prefix="upstream-proxy-envoy-")  # 0700: holds the live credentials
    try:
        routes = []
        for cfg in raw:
            try:
                routes.append(proxy._Route(cfg))
            except (ValueError, RuntimeError) as e:
                log(f"route '{cfg.get('name')}': {e}")
                return 1
        for route in routes:
            path = os.path.join(args.sock_dir, f"{route.name}.sock")
            if len(path.encode()) > 100:
                log(f"socket path too long ({len(path)} bytes): {path}")
                return 1
            if os.path.exists(path):
                os.unlink(path)
            if credential_header(route) is not None:
                try:
                    write_secret(secret_dir, route)
                except Exception as e:  # noqa: BLE001 - at startup a credential problem stops the run
                    log(f"route '{route.name}': {e}")
                    return 1
        config = os.path.join(secret_dir, "envoy.json")
        with open(config, "w", encoding="utf-8") as fh:
            json.dump(bootstrap(routes, args.sock_dir, secret_dir), fh)
        for route in routes:
            log(f"{route.name} → {route.upstream} via envoy")

        proc = subprocess.Popen([envoy, "-c", config, "--disable-hot-restart", "-l", "warning",
                                 "--log-format", "[envoy] %v"], stdin=subprocess.DEVNULL,
                                preexec_fn=_die_with_parent if sys.platform == "linux" else None)
        stop = threading.Event()

        def terminate(*_):
            stop.set()
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, terminate)
        threading.Thread(target=refresh, args=(routes, secret_dir, stop), daemon=True).start()
        code = proc.wait()
        stopped = stop.is_set()  # asked to stop, rather than Envoy dying on its own
        stop.set()
        return 0 if stopped else (code or 1)
    finally:
        shutil.rmtree(secret_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
