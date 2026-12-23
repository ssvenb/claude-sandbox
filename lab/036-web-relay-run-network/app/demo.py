# A run's demo: HTTP on 3000 ("demo says hello") and a WebSocket echo at /ws. No port published.
import socket
from aiohttp import web
async def index(req): return web.Response(text=f"demo says hello from {socket.gethostname()} path=/{req.match_info['p']}\n")
async def ws(req):
    w = web.WebSocketResponse(); await w.prepare(req)
    async for m in w: await w.send_str(f"echo:{m.data}")
    return w
app = web.Application(); app.add_routes([web.get("/ws", ws), web.get("/{p:.*}", index)])
web.run_app(app, host="0.0.0.0", port=3000, print=None)
