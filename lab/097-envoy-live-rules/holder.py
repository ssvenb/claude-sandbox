"""Holds three connections through the gateway and reports every open/close with a timestamp, so a drop is visible.
Args: GW (the gateway's address on this cable), TAG. Opens: a WebSocket (ws://hub/ws), a streamed GET /stream, a raw TCP to :5432.
Prints one JSON line per event: {tag, t, ev: open|close|beat, what, detail}."""
import asyncio, json, os, socket, sys, time
import aiohttp

GW, TAG = sys.argv[1], sys.argv[2]
def ev(what, kind, detail=""): print(json.dumps({"tag": TAG, "t": round(time.time(), 3), "ev": kind, "what": what, "detail": str(detail)[:60]}), flush=True)

async def first_open(fn):
    """Retry the initial open for up to ~10 s (a cable/rule may arrive a moment after the client). Once open, no reconnect: a later drop is reported."""
    for _ in range(50):
        r = await fn()
        if r: return
        await asyncio.sleep(0.2)

async def ws(sess, st):
    async def once():
        try:
            w = await sess.ws_connect(f"http://{GW}/ws", headers={"Host": "hub"}, heartbeat=5)
        except Exception:
            return False
        st["ws"] = "open"; ev("ws", "open")
        try:
            async for m in w:
                if m.type == aiohttp.WSMsgType.TEXT: st["ws_rx"] += 1
        except Exception as e: ev("ws", "close", type(e).__name__)
        finally: st["ws"] = "closed"; ev("ws", "close", "ended")
        return True
    await first_open(once)

async def stream(sess, st):
    async def once():
        try:
            r = await sess.get(f"http://{GW}/stream?every=0.5", headers={"Host": "hub"}, timeout=aiohttp.ClientTimeout(total=None))
        except Exception:
            return False
        if r.status != 200:
            r.close(); return False
        st["stream"] = f"open {r.status}"; ev("stream", "open", r.status)
        try:
            async for _ in r.content: st["stream_rx"] += 1
        except Exception as e: ev("stream", "close", type(e).__name__)
        finally: st["stream"] = "closed"; ev("stream", "close", "ended")
        return True
    await first_open(once)

async def raw(st):
    async def once():
        try:
            r, w = await asyncio.open_connection(GW, 5432)
        except Exception:
            return False
        try:  # the raw listener may accept then reset if no chain yet; one read tells us
            w.write(b"ping\n"); await w.drain()
            d = await asyncio.wait_for(r.read(4096), 3)
            if not d: w.close(); return False
        except Exception:
            w.close(); return False
        st["raw"] = "open"; ev("raw", "open"); st["raw_rx"] += 1
        try:
            while True:
                await asyncio.sleep(0.5); w.write(b"ping\n"); await w.drain()
                d = await asyncio.wait_for(r.read(4096), 10)
                if not d: break
                st["raw_rx"] += 1
        except Exception as e: ev("raw", "close", type(e).__name__)
        finally: st["raw"] = "closed"; ev("raw", "close", "ended")
        return True
    await first_open(once)

async def beat(st):
    while True:
        await asyncio.sleep(1)
        print(json.dumps({"tag": TAG, "t": round(time.time(), 3), "ev": "beat", **{k: st[k] for k in st}}), flush=True)

async def main():
    st = {"ws": "-", "stream": "-", "raw": "-", "ws_rx": 0, "stream_rx": 0, "raw_rx": 0}
    async with aiohttp.ClientSession() as sess:
        await asyncio.gather(ws(sess, st), stream(sess, st), raw(st), beat(st))

asyncio.run(main())
