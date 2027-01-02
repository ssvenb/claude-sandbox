#!/usr/bin/env python3
"""Writes Envoy's files for 097 from a state on standard input, each file by a rename (GATE-02). JSON, never YAML.
State: {"cables": {"<name>": {"subnet": "10.x.y.0", "http": true|false, "raw": true|false}}, "bad": "listeners"|null}
One HTTP listener on :80 and one raw listener on :5432, a filter chain per cable matched by its subnet; an RDS file per cable.
Clusters: hub (HTTP) and hub-raw (TCP). A cable with http=false gets a route that answers 403 locally; raw=false gets no raw chain."""
import json, os, sys, tempfile

CONF = sys.argv[1]          # where files are written (the host path)
CPATH = "/etc/envoy/conf"   # where Envoy sees them; what goes INTO the configs

def put(name, obj):
    fd, tmp = tempfile.mkstemp(dir=CONF, prefix="." + name + ".")
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f)
    os.chmod(tmp, 0o644); os.rename(tmp, os.path.join(CONF, name))

def hcm(cable):
    return {"name": "envoy.filters.network.http_connection_manager", "typed_config": {
        "@type": "type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
        "stat_prefix": cable, "use_remote_address": True, "internal_address_config": {"unix_sockets": False},
        "upgrade_configs": [{"upgrade_type": "websocket"}],
        "normalize_path": True, "merge_slashes": True, "path_with_escaped_slashes_action": "REJECT_REQUEST",
        "rds": {"route_config_name": cable, "config_source": {"path_config_source": {"path": f"{CPATH}/routes-{cable}.json"}}},
        "http_filters": [{"name": "envoy.filters.http.router", "typed_config": {"@type": "type.googleapis.com/envoy.extensions.filters.http.router.v3.Router"}}]}}

def chain(cable, subnet, filt):
    return {"name": cable, "filter_chain_match": {"direct_source_prefix_ranges": [{"address_prefix": subnet, "prefix_len": 28}]}, "filters": [filt]}

def main():
    state = json.load(sys.stdin); cables = state["cables"]
    http_chains, raw_chains = [], []
    for c, v in cables.items():
        http_chains.append(chain(c, v["subnet"], hcm(c)))
        if v.get("raw"):
            raw_chains.append(chain(c, v["subnet"], {"name": "envoy.filters.network.tcp_proxy", "typed_config": {
                "@type": "type.googleapis.com/envoy.extensions.filters.network.tcp_proxy.v3.TcpProxy", "stat_prefix": c, "cluster": "hub-raw"}}))
        # RDS for this cable: allow -> hub; deny -> a local 403
        if v.get("http"):
            route = {"match": {"prefix": "/"}, "route": {"cluster": "hub", "timeout": "0s"}}
        else:
            route = {"match": {"prefix": "/"}, "direct_response": {"status": 403, "body": {"inline_string": "denied\n"}}}
        put(f"routes-{c}.json", {"resources": [{"@type": "type.googleapis.com/envoy.config.route.v3.RouteConfiguration",
            "name": c, "request_headers_to_add": [{"header": {"key": "x-caller", "value": c}, "append_action": "OVERWRITE_IF_EXISTS_OR_ADD"}],
            "virtual_hosts": [{"name": c, "domains": ["*"], "routes": [route]}]}]})
    listeners = {"resources": [
        {"@type": "type.googleapis.com/envoy.config.listener.v3.Listener", "name": "http",
         "address": {"socket_address": {"address": "0.0.0.0", "port_value": 80}}, "filter_chains": http_chains},
        {"@type": "type.googleapis.com/envoy.config.listener.v3.Listener", "name": "raw",
         "address": {"socket_address": {"address": "0.0.0.0", "port_value": 5432}}, "filter_chains": raw_chains}]}
    if state.get("bad") == "listeners":
        with open(os.path.join(CONF, ".listeners.json.tmp"), "w") as f: f.write("{ this is not valid json ::: ")
        os.replace(os.path.join(CONF, ".listeners.json.tmp"), os.path.join(CONF, "listeners.json"))
    else:
        put("listeners.json", listeners)

main()
