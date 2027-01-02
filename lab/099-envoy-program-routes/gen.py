#!/usr/bin/env python3
import json,os,sys,tempfile
CONF=sys.argv[1]; SIDE=sys.argv[2]  # sidecar address on the sidecar cable
def put(n,o):
    fd,t=tempfile.mkstemp(dir=CONF,prefix="."+n+".")
    with os.fdopen(fd,"w") as f: json.dump(o,f)
    os.chmod(t,0o644); os.rename(t,os.path.join(CONF,n))
def tcp(stat,cluster):
    return {"filters":[{"name":"envoy.filters.network.tcp_proxy","typed_config":{
        "@type":"type.googleapis.com/envoy.extensions.filters.network.tcp_proxy.v3.TcpProxy","stat_prefix":stat,"cluster":cluster}}]}
def cluster(name,port):
    return {"@type":"type.googleapis.com/envoy.config.cluster.v3.Cluster","name":name,"type":"STRICT_DNS","connect_timeout":"3s",
      "load_assignment":{"cluster_name":name,"endpoints":[{"lb_endpoints":[{"endpoint":{"address":{"socket_address":{"address":SIDE,"port_value":port}}}}]}]}}
# :443 listener routes by SNI (tls_inspector, no decryption); one filter chain per host -> a distinct sidecar port.
l443={"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"https",
  "address":{"socket_address":{"address":"0.0.0.0","port_value":443}},
  "listener_filters":[{"name":"envoy.filters.listener.tls_inspector","typed_config":{"@type":"type.googleapis.com/envoy.extensions.filters.listener.tls_inspector.v3.TlsInspector"}}],
  "filter_chains":[{"filter_chain_match":{"server_names":["web1.internal"]},**tcp("web1","web1")},
                   {"filter_chain_match":{"server_names":["web2.internal"]},**tcp("web2","web2")}]}
l5432={"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"psql",
  "address":{"socket_address":{"address":"0.0.0.0","port_value":5432}},"filter_chains":[tcp("db","db")]}
l22={"@type":"type.googleapis.com/envoy.config.listener.v3.Listener","name":"ssh",
  "address":{"socket_address":{"address":"0.0.0.0","port_value":22}},"filter_chains":[tcp("ssh","ssh")]}
put("listeners.json",{"resources":[l443,l5432,l22]})
put("clusters.json",{"resources":[cluster("web1",4431),cluster("web2",4432),cluster("db",5432),cluster("ssh",22)]})
