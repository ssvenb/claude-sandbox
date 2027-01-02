#!/usr/bin/env python3
"""Writes the secret route's RDS file (routes.json) from stdin, by a rename (GATE-02). JSON only.
stdin: {"secret": "<value>"|null, "header":"authorization"|"x-api-key", "scheme":"Bearer "|"" , "allowMethods":[...], "allowPaths":[...]}
No valid secret -> the whole route answers 503 (UPX-34). The secret goes in request_headers_to_add (OVERWRITE), the client's own
Authorization and Host are removed/rewritten (GATE-09). Not the credential_injector (alpha)."""
import json, os, sys, tempfile
CONF = sys.argv[1]
def put(name, obj):
    fd, tmp = tempfile.mkstemp(dir=CONF, prefix="."+name+"."); 
    with os.fdopen(fd,"w") as f: json.dump(obj,f)
    os.chmod(tmp,0o644); os.rename(tmp, os.path.join(CONF,name))
def main():
    s = json.load(sys.stdin)
    hdr = s.get("header","authorization"); scheme = s.get("scheme","Bearer ")
    routes=[]
    # OVERWRITE replaces the client's own value of the secret header; the other credential-ish headers are stripped.
    # The secret header must NOT be in request_headers_to_remove: Envoy applies removes after adds, which would undo it.
    strip = [h for h in ("authorization", "x-api-key", "x-secret") if h != hdr]
    if s.get("secret"):
        common = {"request_headers_to_add":[{"header":{"key":hdr,"value":scheme+s["secret"]},"append_action":"OVERWRITE_IF_EXISTS_OR_ADD"}],
                  "request_headers_to_remove":strip}
        for p in s.get("allowPaths",["/"]):
            routes.append({"match":{"path_separated_prefix":p,
                "headers":[{"name":":method","string_match":{"safe_regex":{"regex":"|".join(s.get("allowMethods",["GET"]))}}}]},
                "route":{"cluster":"api","host_rewrite_literal":"api.internal","timeout":"0s"}, **common})
    # catch-all: 403 if there is a secret (method/path outside the lists), 503 if there is none (UPX-34)
    routes.append({"match":{"prefix":"/"}, "direct_response":{"status":(403 if s.get("secret") else 503),
        "body":{"inline_string":("forbidden\n" if s.get("secret") else "no credential\n")}}})
    put("routes.json", {"resources":[{"@type":"type.googleapis.com/envoy.config.route.v3.RouteConfiguration",
        "name":"secret","virtual_hosts":[{"name":"secret","domains":["demo.gateway"],
        "request_headers_to_remove":strip, "routes":routes}]}]})
main()
