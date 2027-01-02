#!/usr/bin/env python3
"""G's Envoy files. One plain-HTTP listener on :80; a vhost per GitHub host, each a cluster that originates TLS to the real
host (SNI + system CA). The token is read from $CONF/state/token (may be empty = inject nothing) and written as
request_headers_to_add: Basic for github.com/codeload (git smart-HTTP), Bearer for api.github.com. CDN hosts get no token.
Writes listeners.json by a rename (GATE-02)."""
import base64, json, os, sys, tempfile
CONF=sys.argv[1]
def put(n,o):
    fd,t=tempfile.mkstemp(dir=CONF,prefix="."+n+".")
    with os.fdopen(fd,"w") as f: json.dump(o,f)
    os.chmod(t,0o644); os.rename(t,os.path.join(CONF,n))
try: TOKEN=open(os.path.join(CONF,"state","token")).read().strip()
except OSError: TOKEN=""
# host -> (cluster, auth scheme or None)
HOSTS=[("github.com","basic"),("api.github.com","bearer"),("codeload.github.com","basic"),
       ("objects.githubusercontent.com",None),("release-assets.githubusercontent.com",None),("uploads.github.com","bearer"),("lfs.github.com","basic")]
def cluster(host):
    return {"@type":"type.googleapis.com/envoy.config.cluster.v3.Cluster",
      "name":host,"type":"STRICT_DNS","connect_timeout":"5s","dns_lookup_family":"V4_ONLY",
      "load_assignment":{"cluster_name":host,"endpoints":[{"lb_endpoints":[{"endpoint":{"address":{"socket_address":{"address":host,"port_value":443}}}}]}]},
      "transport_socket":{"name":"envoy.transport_sockets.tls","typed_config":{
        "@type":"type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext","sni":host,
        "common_tls_context":{"validation_context":{"trusted_ca":{"filename":"/etc/ssl/certs/ca-certificates.crt"}}}}}}
def vhost(host,scheme):
    add=[]
    if scheme and TOKEN:
        val={"basic":"Basic "+base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode(),"bearer":"Bearer "+TOKEN}[scheme]
        add=[{"header":{"key":"authorization","value":val},"append_action":"OVERWRITE_IF_EXISTS_OR_ADD"}]
    return {"name":host,"domains":[host],"request_headers_to_add":add,
            "routes":[{"match":{"prefix":"/"},"route":{"cluster":host,"host_rewrite_literal":host,"timeout":"0s"}}]}
vhosts=[vhost(h,s) for h,s in HOSTS]
vhosts.append({"name":"deny","domains":["*"],"routes":[{"match":{"prefix":"/"},"direct_response":{"status":403,"body":{"inline_string":"no route\n"}}}]})
hcm={"name":"envoy.filters.network.http_connection_manager","typed_config":{
  "@type":"type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
  "stat_prefix":"gh","use_remote_address":True,"internal_address_config":{"unix_sockets":False},
  "normalize_path":True,"merge_slashes":True,"stream_idle_timeout":"700s",
  "http_filters":[{"name":"envoy.filters.http.router","typed_config":{"@type":"type.googleapis.com/envoy.extensions.filters.http.router.v3.Router","suppress_envoy_headers":True}}],
  "route_config":{"name":"gh","virtual_hosts":vhosts}}}
put("listeners.json",{"resources":[{"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"http",
  "address":{"socket_address":{"address":"0.0.0.0","port_value":80}},"filter_chains":[{"filters":[hcm]}]}]})
put("clusters.json",{"resources":[cluster(h) for h,_ in HOSTS]})
