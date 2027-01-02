"""F's stand-in tokens service as an ext_authz HTTP endpoint. Envoy POSTs each request's metadata to /authz; this answers
200 with `authorization: Bearer <secret>` for the (x-caller, x-route) Envoy asserts, or 403 if it has no secret. It logs every
call. The secret map is read from /state/secrets.json on each call, so a change counts for the very next request.
MODE (env): normal | slow (sleep 10 s) | nonsense (200 but no authorization header) | down (refuse by not running)."""
import json, os, time
from aiohttp import web
MODE = os.environ.get("MODE", "normal")
def secrets():
    try: return json.load(open("/state/secrets.json"))
    except Exception: return {}
async def authz(r):
    caller = r.headers.get("x-caller", "-"); route = r.headers.get("x-route", "-")
    print(json.dumps({"t": round(time.time(),3), "caller": caller, "route": route, "method": r.headers.get("x-orig-method") or r.method,
                      "path": r.headers.get("x-orig-path") or r.path, "client_x_caller": r.headers.get("x-client-caller")}), flush=True)
    if MODE == "slow": time.sleep(10)
    sec = secrets().get(f"{caller}/{route}")
    if MODE == "nonsense":
        return web.Response(status=200, text="hello, no credential here")   # 200 but no authorization header
    if sec is None:
        return web.Response(status=403, text="no secret for this caller/route\n")
    return web.Response(status=200, headers={"authorization": "Bearer " + sec})
app = web.Application(); app.router.add_route("*", "/authz{p:.*}", authz)
if MODE != "down":
    web.run_app(app, host="0.0.0.0", port=7000, access_log=None)
