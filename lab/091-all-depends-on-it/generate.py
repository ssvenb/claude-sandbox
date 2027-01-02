#!/usr/bin/env python3
"""The gateway's configuration made from what is running: {"services": {name: address}, "containers": [{"address", "kind", "run"}]}. The rules are here, once; each container is data."""
import json
OPS = {"open_run": ["driver"], "list": ["driver"], "events": ["driver"], "jobs": ["executor"], "token": ["executor"], "tunnel": ["agent", "demo"]}   # from each service's own declaration
OFFERS = {"agent": [22, 8000], "demo": [8000], "broker": [8000]}                                                    # the ports that a kind of container offers
MAY = {"executor": ["agent:22", "agent:8000", "demo:8000"], "broker": ["agent:22", "agent:8000"], "agent": ["broker:8000", "demo:8000"], "webserver": ["demo:8000"]}
NORMAL = ["decodeUnreserved", "rejectEscapedSlash", "mergeSlash", "dotSegment"]
def config(state):
    q = json.dumps
    table = "{" + ",\n ".join(f'{q(c["address"])}: {q({"kind": c["kind"], "run": c["run"]})}' for c in state["containers"]) + "}[source.address]"
    op = 'request.path.split("/")[size(request.path.split("/")) - 1]'
    ops = [{"allow": f"metadata.me.kind in {q(OPS)}[{op}]"}, {"require": 'metadata.me.run == "" || request.path.startsWith("/runs/" + metadata.me.run + "/")'}]
    within = [{"allow": f'(request.host.split(".")[0] + ":" + request.headers["x-port"]) in {q(MAY)}[metadata.me.kind]'},
              {"require": 'metadata.me.run == "" || request.host.split(":")[0].split(".")[1] == metadata.me.run'}]
    routes = [{"name": s, "hostnames": [s], "policies": {"authorization": {"rules": ops}}, "backends": [{"host": a}]} for s, a in state["services"].items()]
    routes += [{"name": f"{c['kind']}-{c['run']}-{p}", "hostnames": [f"{c['kind']}.{c['run']}"], "matches": [{"headers": [{"name": "x-port", "value": {"exact": str(p)}}]}],
                "policies": {"authorization": {"rules": within}}, "backends": [{"host": f"{c['address']}:{p}"}]} for c in state["containers"] for p in OFFERS.get(c["kind"], [])]
    return {"config": {"statsAddr": "127.0.0.1:15020", "readinessAddr": "127.0.0.1:15021", "connectionTerminationDeadline": state.get("deadline", "30s"), "connectionMinTerminationDeadline": state.get("minimum", "0s")},
            "frontendPolicies": {"http": {"normalize": NORMAL}},
            "gateways": {"default": {"port": 80, "frontendPolicies": {"connect": {"mode": "route"}}, "transformations": {"request": {
                "metadata": {"me": table}, "set": {"x-caller": 'metadata.me.kind + (metadata.me.run == "" ? "" : "@" + metadata.me.run)', "x-port": 'request.host.contains(":") ? request.host.split(":")[1] : "80"'}}}}},
            "routes": routes}
