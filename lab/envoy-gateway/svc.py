"""A stand-in service: says what it saw. NAME, PORT (80), SAY (a text in each answer), TCP=port:text (raw listener: says the
text, then echoes), TLS=cert,key. Everything it is asked goes to its log as a JSON line."""
import asyncio, json, os, ssl, sys, time
from aiohttp import web, WSMsgType

NAME, SAY = os.environ.get("NAME", "svc"), os.environ.get("SAY", "")

def seen(r):
    d = {"service": NAME, "say": SAY, "method": r.method, "path": r.raw_path, "host": r.headers.get("host"), "peer": r.remote,
         "headers": [[k, v] for k, v in r.headers.items()]}
    print(json.dumps({"t": round(time.time(), 3), **d}), flush=True)
    return d

async def any_(r):
    d = seen(r)
    n = 0
    async for c in r.content.iter_chunked(1 << 16):
        n += len(c)
    return web.json_response({**d, "body": n})

async def stream(r):
    """?n= lines, one each ?every= seconds; ?quiet= seconds of silence after the first."""
    seen(r)
    a = web.StreamResponse(headers={"content-type": "text/event-stream"}); await a.prepare(r)
    q = r.query
    for i in range(int(q.get("n", "1000000"))):
        await a.write(f"data: {i} {NAME} {SAY}\n\n".encode())
        await asyncio.sleep(float(q.get("quiet", 0)) if i == 0 and "quiet" in q else float(q.get("every", "1")))
    return a

async def ws(r):
    seen(r)
    w = web.WebSocketResponse(max_msg_size=0); await w.prepare(r)
    await w.send_str(f"hello {NAME} {SAY}")
    async for m in w:
        if m.type == WSMsgType.TEXT: await w.send_str(m.data)
        elif m.type == WSMsgType.BINARY: await w.send_bytes(m.data)
    return w

async def redirect(r):
    seen(r); raise web.HTTPFound("https://elsewhere.invalid/there")

async def raw(text, rd, wr):
    try:
        print(json.dumps({"t": round(time.time(), 3), "service": NAME, "raw": wr.get_extra_info("peername")[0]}), flush=True)
        wr.write(text.encode() + b"\n")
        while b := await rd.read(1 << 16):
            wr.write(b); await wr.drain()
    except (ConnectionError, OSError): pass
    finally: wr.close()

async def main():
    app = web.Application(client_max_size=1 << 40)
    for p, h in (("/stream", stream), ("/ws", ws), ("/redirect", redirect), ("/{p:.*}", any_)): app.router.add_route("*", p, h)
    run = web.AppRunner(app, access_log=None, keepalive_timeout=3600); await run.setup()
    ctx = None
    if os.environ.get("TLS"):
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); ctx.load_cert_chain(*os.environ["TLS"].split(","))
    await web.TCPSite(run, "0.0.0.0", int(os.environ.get("PORT", "80")), ssl_context=ctx, backlog=4096).start()
    for spec in filter(None, os.environ.get("TCP", "").split(";")):
        port, text = spec.split(":", 1)
        await asyncio.start_server(lambda a, b, t=text: raw(t, a, b), "0.0.0.0", int(port), backlog=4096)
    print("ready", file=sys.stderr, flush=True)
    await asyncio.Event().wait()
asyncio.run(main())
