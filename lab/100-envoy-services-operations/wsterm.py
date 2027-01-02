"""A WebSocket 'terminal': opens ws://GW/term, sends lines, reads echoes (a shell-like back-and-forth)."""
import sys,asyncio,aiohttp
async def main():
    gw=sys.argv[1]
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(f"http://{gw}/ws",headers={"Host":"svc"}) as w:
            hello=await w.receive(); 
            for cmd in ["echo hi","ls","exit"]:
                await w.send_str(cmd); r=await w.receive()
                print(f"sent {cmd!r} got {r.data!r}")
            print("WS terminal OK")
asyncio.run(main())
