#!/usr/bin/env python3
"""F's files: one HTTP listener, a filter chain per cable (caller), each HCM running ext_authz then router. The secret is
NOT in any file here; ext_authz fetches it from the tokens service and Envoy copies it to the upstream. Method/path are
checked by the route table; ext_authz is disabled on the catch-all 403 route, so the service is not asked for a denied request."""
import json, os, sys, tempfile
CONF=sys.argv[1]; CALLERS=json.loads(sys.argv[2]); ROUTE="demo"
AM=["GET","POST"]; AP=["/v1/data","/v1/items"]
def put(n,o):
    fd,t=tempfile.mkstemp(dir=CONF,prefix="."+n+".");
    with os.fdopen(fd,"w") as f: json.dump(o,f)
    os.chmod(t,0o644); os.rename(t,os.path.join(CONF,n))
def extauthz(caller):
    return {"name":"envoy.filters.http.ext_authz","typed_config":{
        "@type":"type.googleapis.com/envoy.extensions.filters.http.ext_authz.v3.ExtAuthz",
        "transport_api_version":"V3","failure_mode_allow":False,"status_on_error":{"code":503},"clear_route_cache":True,
        "http_service":{"server_uri":{"uri":"tokens:7000","cluster":"tokens","timeout":"2s"},"path_prefix":"/authz",
            "authorization_request":{"headers_to_add":[{"key":"x-caller","value":caller},{"key":"x-route","value":ROUTE}]},
            "authorization_response":{"allowed_upstream_headers":{"patterns":[{"exact":"authorization"}]}}}}}
def hcm(caller):
    return {"name":"envoy.filters.network.http_connection_manager","typed_config":{
        "@type":"type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
        "stat_prefix":caller,"use_remote_address":True,"internal_address_config":{"unix_sockets":False},
        "normalize_path":True,"merge_slashes":True,"path_with_escaped_slashes_action":"REJECT_REQUEST",
        "stream_idle_timeout":"700s","upgrade_configs":[{"upgrade_type":"websocket"}],
        "http_filters":[extauthz(caller),{"name":"envoy.filters.http.router","typed_config":{
            "@type":"type.googleapis.com/envoy.extensions.filters.http.router.v3.Router","suppress_envoy_headers":True}}],
        "rds":{"route_config_name":caller,"config_source":{"path_config_source":{"path":f"/etc/envoy/conf/routes-{caller}.json"}}}}}
chains=[]
for caller,sub in CALLERS.items():
    chains.append({"name":caller,"filter_chain_match":{"direct_source_prefix_ranges":[{"address_prefix":sub,"prefix_len":28}]},"filters":[hcm(caller)]})
    mm=[{"name":":method","string_match":{"safe_regex":{"regex":"|".join(AM)}}}]
    # 1) allowed method+path AND the secret is present (ext_authz added it) -> upstream.
    routes=[{"match":{"path_separated_prefix":p,"headers":mm+[{"name":"authorization","present_match":True}]},
             "route":{"cluster":"api","host_rewrite_literal":"api.internal","timeout":"0s"}} for p in AP]
    # 2) allowed method+path but no secret yet: ext_authz runs here (clear_route_cache re-routes to (1) once it adds the header).
    #    If the service allowed the request without giving a secret (nonsense), routing stays here -> 503, never sent on bare.
    routes += [{"match":{"path_separated_prefix":p,"headers":mm},
                "direct_response":{"status":503,"body":{"inline_string":"no credential\n"}}} for p in AP]
    # 3) catch-all: method/path outside the lists -> 403, ext_authz disabled so the service is not asked.
    routes.append({"match":{"prefix":"/"},"direct_response":{"status":403,"body":{"inline_string":"forbidden\n"}},
        "typed_per_filter_config":{"envoy.filters.http.ext_authz":{
            "@type":"type.googleapis.com/envoy.extensions.filters.http.ext_authz.v3.ExtAuthzPerRoute","disabled":True}}})
    put(f"routes-{caller}.json",{"resources":[{"@type":"type.googleapis.com/envoy.config.route.v3.RouteConfiguration",
        "name":caller,"virtual_hosts":[{"name":caller,"domains":["demo.gateway"],
        "request_headers_to_remove":["x-api-key","x-secret","x-client-caller"],"routes":routes}]}]})
put("listeners.json",{"resources":[{"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"http",
    "address":{"socket_address":{"address":"0.0.0.0","port_value":80}},"filter_chains":chains}]})
