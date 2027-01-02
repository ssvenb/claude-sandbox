"""C's upstream: TLS on 443 (TLS=cert,key). Logs to its own stdout the method/path/headers it received (the experiment reads this),
returns a benign body that never reflects a header (so nothing the client gets can carry the secret). /stream streams; ?quiet=S is S
seconds of silence after the headers; /redirect answers 302."""
import asyncio, json, os, ssl, sys, time
from aiohttp import web
def log(d): print(json.dumps({"t": round(time.time(),3), **d}), flush=True)
async def handler(r):
    log({"method": r.method, "path": r.raw_path, "host": r.headers.get("host"),
         "authorization": r.headers.get("authorization"), "x-api-key": r.headers.get("x-api-key"),
         "x-secret": r.headers.get("x-secret"), "x-caller": r.headers.get("x-caller")})
    if r.path == "/redirect": raise web.HTTPFound("https://other.invalid/next")
    if r.path.endswith("/stream") or r.query.get("stream"):
        a = web.StreamResponse(headers={"content-type":"text/plain"}); await a.prepare(r)
        q = r.query
        if "quiet" in q: await asyncio.sleep(float(q["quiet"]))
        for i in range(int(q.get("n","1000000"))):
            await a.write(f"line {i}\n".encode()); await asyncio.sleep(float(q.get("every","0.5")))
        return a
    n=0
    async for c in r.content.iter_chunked(1<<16): n+=len(c)
    return web.Response(text=f"ok {r.method} {r.path} bytes={n}\n")
async def main():
    app=web.Application(client_max_size=1<<40); app.router.add_route("*","/{p:.*}",handler)
    run=web.AppRunner(app,access_log=None,keepalive_timeout=1200); await run.setup()
    ctx=ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); ctx.load_cert_chain(*os.environ["TLS"].split(","))
    await web.TCPSite(run,"0.0.0.0",443,ssl_context=ctx).start()
    print("ready",file=sys.stderr,flush=True); await asyncio.Event().wait()
asyncio.run(main())
