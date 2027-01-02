#!/usr/bin/env python3
"""E: per-cable caller identity + per-operation (path) allow/deny, a WebSocket op, an upload op, and a raw TCP listener.
One HTTP listener with a filter chain per cable (caller). Allowed ops are routes to the svc cluster; anything else -> 403."""
import json,os,sys,tempfile
CONF=sys.argv[1]; CALLERS=json.loads(sys.argv[2]); OPS=["/v1/run","/v1/status","/ws","/upload"]
def put(n,o):
    fd,t=tempfile.mkstemp(dir=CONF,prefix="."+n+".")
    with os.fdopen(fd,"w") as f: json.dump(o,f)
    os.chmod(t,0o644); os.rename(t,os.path.join(CONF,n))
def hcm(caller):
    routes=[{"match":{"path_separated_prefix":p},"route":{"cluster":"svc","timeout":"0s"}} for p in OPS]
    routes.append({"match":{"prefix":"/"},"direct_response":{"status":403,"body":{"inline_string":"op not allowed\n"}}})
    return {"name":"envoy.filters.network.http_connection_manager","typed_config":{
      "@type":"type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
      "stat_prefix":caller,"use_remote_address":True,"internal_address_config":{"unix_sockets":False},
      "normalize_path":True,"merge_slashes":True,"stream_idle_timeout":"700s","upgrade_configs":[{"upgrade_type":"websocket"}],
      "http_filters":[{"name":"envoy.filters.http.router","typed_config":{"@type":"type.googleapis.com/envoy.extensions.filters.http.router.v3.Router","suppress_envoy_headers":True}}],
      "route_config":{"name":caller,"virtual_hosts":[{"name":caller,"domains":["*"],
        "request_headers_to_add":[{"header":{"key":"x-caller","value":caller},"append_action":"OVERWRITE_IF_EXISTS_OR_ADD"}],
        "routes":routes}]}}}
chains=[{"name":c,"filter_chain_match":{"direct_source_prefix_ranges":[{"address_prefix":sub,"prefix_len":28}]},"filters":[hcm(c)]} for c,sub in CALLERS.items()]
L=[{"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"http","address":{"socket_address":{"address":"0.0.0.0","port_value":80}},"filter_chains":chains},
   {"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"raw","address":{"socket_address":{"address":"0.0.0.0","port_value":9000}},
    "filter_chains":[{"filters":[{"name":"envoy.filters.network.tcp_proxy","typed_config":{"@type":"type.googleapis.com/envoy.extensions.filters.network.tcp_proxy.v3.TcpProxy","stat_prefix":"raw","cluster":"svcraw"}}]}]}]
C=[{"@type":"type.googleapis.com/envoy.config.cluster.v3.Cluster","name":n,"type":"STRICT_DNS","connect_timeout":"3s",
    "load_assignment":{"cluster_name":n,"endpoints":[{"lb_endpoints":[{"endpoint":{"address":{"socket_address":{"address":"svc","port_value":port}}}}]}]}} for n,port in [("svc",80),("svcraw",9000)]]
put("listeners.json",{"resources":L}); put("clusters.json",{"resources":C})
