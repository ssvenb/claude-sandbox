# The browser stand-in: GET http://127.0.0.1:8787/demo/x?to=DEMO and a WebSocket round trip on /ws?to=DEMO.
import asyncio, sys, aiohttp
async def main(demo):
    async with aiohttp.ClientSession() as s:
        async with s.get(f"http://127.0.0.1:8787/demo/page?to={demo}") as r:
            print("HTTP", r.status, r.headers.get("X-Relayed-From"), (await r.text()).strip())
        async with s.ws_connect(f"http://127.0.0.1:8787/ws?to={demo}") as w:
            await w.send_str("ping-1"); print("WS", (await w.receive()).data)
            await w.send_str("ping-2"); print("WS", (await w.receive()).data)
asyncio.run(main(sys.argv[1]))
