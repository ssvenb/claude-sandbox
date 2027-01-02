#!/usr/bin/env python3
"""The gateway's rules for the routes of the credential proxy, in the form that credential_proxy_serve takes them today. generate.py RUNS.json DIR → DIR/config.yaml, and each secret in a file of its own, $SECRETS/<run>/…
A container calls http://credproxy/<route>/<path> in place of http://127.0.0.1:<port>/<path>."""
import json, os, re, sys, urllib.parse
q = json.dumps
def secret(folder, run, name, text):
    os.makedirs(f"{folder}/{run}", exist_ok=True); open(f"{folder}/{run}/{name}", "w").write(text); return {"file": f"/secrets/{run}/{name}"}
def auth(folder, run, route, entries):
    spec = route.get("auth") or {}
    if spec.get("accessBoundary"): raise SystemExit(f"route {route['name']}: accessBoundary has no counterpart in the gateway, and without it the route would get the account's whole token (UPX-15)")
    if "provider" in spec: return {"key": {"value": {"file": f"/secrets/{run}/{route['name']}.minted"}}}     # a provider's job writes it: ours
    if not spec: return None
    e, where = entries[spec["credential"]], {"location": {"header": {"name": spec["header"]}}} if spec.get("header") else {}
    if e["type"] == "api-key": return {"key": {"value": secret(folder, run, spec["credential"], e["key"]), **where}}
    if e["type"] == "gcp-service-account": return {"gcp": {"type": "accessToken", "credential": secret(folder, run, spec["credential"], q(e["adc"]))}}
    u = urllib.parse.urlsplit(e["tokenUrl"])
    return {"oauthClientCredentials": {"host": f"{u.hostname}:{u.port or 443}", "path": u.path, "policies": {"backendTLS": {}}, "audiences": [e["audience"]] if e.get("audience") else [],
            "clientAuth": {"clientId": e["clientId"], "clientSecret": secret(folder, run, spec["credential"], e["clientSecret"]), "method": "clientSecretPost"}}}
def routes(folder, run, plan):
    for r in plan["routes"]:
        u, here = urllib.parse.urlsplit(r["upstream"]), f"/{r['name']}"; kinds = {"sandbox": ["agent"], "siblings": ["demo"]}.get(r.get("containers"), ["agent", "demo"])
        rules = [{"require": f"metadata.me.kind in {q(kinds)}"}, {"require": '!url.decode(url.decode(request.path)).matches("(^|[/\\\\\\\\])[.][.]?([/;\\\\\\\\]|$)")'}]      # no dot segment, however often it is encoded
        if r.get("allowMethods"): rules.append({"require": f"request.method in {q(r['allowMethods'])}"})
        if r.get("allowPaths"): rules.append({"require": " || ".join(f'(request.path + "/").startsWith({q(here + p.rstrip("/") + "/")})' + (f" && request.path != {q(here + p.rstrip('/'))}" if p.endswith("/") else "") for p in r["allowPaths"])})
        p = {"authorization": {"rules": rules}, "urlRewrite": {"path": {"prefix": u.path or "/"}, "authority": {"full": u.netloc}}, "buffer": {"request": {"maxBytes": r.get("maxBodyBytes", 8 << 20), "failureMode": "failClosed"}},
             "transformations": {"request": {"remove": ["authorization", "x-api-key", "api-key", "x-caller", "x-run"] + ([] if not r.get("rewriteUrls", True) else ["accept-encoding"])}}}
        if r.get("rewriteUrls", True):       # the upstream's address never reaches the container: `localUrl` in its place, both ways
            local, up = f"http://credproxy{here}", r["upstream"]; text = '["json", "text/", "xml", "javascript", "urlencoded"].exists(t, t in {}.headers["content-type"])'.replace("t in {}.headers", "{}.headers").replace('["content-type"])', '["content-type"].contains(t))')
            swap = lambda of, a, b: f"default({text.format(of)}, false) ? string({of}.body).regexReplaceAll({q(re.escape(a))}, {q(b)}) : {of}.body"
            p["transformations"]["request"]["body"] = swap("request", local, up)
            p["transformations"]["response"] = {"set": {"location": f'response.headers["location"].regexReplaceAll({q(re.escape(up))}, {q(local)})'}, "body": swap("response", up, local)}
        if (a := auth(os.environ["SECRETS"], run, r, plan["entries"])): p["backendAuth"] = a
        yield {"name": f"{run}-{r['name']}", "hostnames": ["credproxy"], "matches": [{"path": {"pathPrefix": here}, "headers": [{"name": "x-run", "value": {"exact": run}}]}], "policies": p,
               "backends": [{"host": f"{u.hostname}:{u.port or (443 if u.scheme == 'https' else 80)}", "policies": {"backendTLS": {}} if u.scheme == "https" else {}}]}
def config(folder, runs, callers):
    return {"config": {"statsAddr": "127.0.0.1:15020", "readinessAddr": "127.0.0.1:15021"}, "frontendPolicies": {"http": {"normalize": ["decodeUnreserved", "rejectEscapedSlash", "mergeSlash", "dotSegment"], "maxBufferSize": 16 << 20}},
            "gateways": {"default": {"port": 80, "transformations": {"request": {"metadata": {"me": q(callers) + "[source.address]"}, "set": {"x-run": "metadata.me.run"}}}}},
            "routes": [r for run, plan in runs.items() for r in routes(folder, run, plan)]}
if __name__ == "__main__":
    net = os.environ["NET"]; callers = {f"{net}.{o}.10": {"kind": k, "run": r} for o, k, r in ((1, "agent", "a"), (2, "demo", "a"), (3, "agent", "b"), (4, "agent", "c"))}
    runs = json.load(open(sys.argv[1])); tmp = f"{sys.argv[2]}/.new"; open(tmp, "w").write(q(config(sys.argv[2], runs, callers), indent=1)); os.chmod(tmp, 0o644); os.rename(tmp, f"{sys.argv[2]}/{sys.argv[3] if len(sys.argv) > 3 else 'config.yaml'}")
