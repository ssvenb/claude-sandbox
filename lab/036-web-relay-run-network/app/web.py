# Web server stand-in: relays HTTP (/demo/...) and a WebSocket (/ws) to a demo given by address
# (?to=IP:PORT), over whatever network the container shares with it. Listens on 8787:
#   BIND=any    -> 0.0.0.0 (the losing alternative)
#   BIND=front  -> one listener bound (SO_BINDTODEVICE) to the interface holding an address in
#                  FRONT_SUBNET (the front network), found at start.
import ipaddress, os, socket, aiohttp
from aiohttp import web

def front_dev():
    net = ipaddress.ip_network(os.environ["FRONT_SUBNET"])
    for _, dev in socket.if_nameindex():
        for line in os.popen(f"ip -o -4 addr show dev {dev}").read().splitlines():
            if ipaddress.ip_interface(line.split()[3]).ip in net:
                return dev
    raise SystemExit("no front interface")

async def demo(req):
    to = req.query["to"]
    async with aiohttp.ClientSession() as s:
        async with s.get(f"http://{to}/{req.match_info['path']}") as r:
            return web.Response(status=r.status, body=await r.read(), headers={"X-Relayed-From": to})

async def ws(req):
    to = req.query["to"]
    client = web.WebSocketResponse(); await client.prepare(req)
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(f"http://{to}/ws") as up:
            async for m in client:
                await up.send_str(m.data); r = await up.receive()
                await client.send_str(f"relayed[{r.data}]")
    return client

app = web.Application(); app.add_routes([web.get("/demo/{path:.*}", demo), web.get("/ws", ws)])
sock = socket.socket(); sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
mode = os.environ.get("BIND", "any")
if mode == "front":
    dev = front_dev(); sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    print("listening on 0.0.0.0:8787 bound to", dev, flush=True)
else:
    print("listening on 0.0.0.0:8787 (any interface)", flush=True)
sock.bind(("0.0.0.0", 8787)); sock.listen(128)
web.run_app(app, sock=sock, print=None)
