"""One request, or a WebSocket, to another server and its answer back: a plugin's for a run, or a run's demo, in its container."""
import asyncio

import httpx
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import WebSocketException

PAGE = "X-Claude-Sandbox-Page"  # the header a plugin's server for a run has its secret in (SEC-114)
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"}


def _target(scope):
    path = scope.get("raw_path") or scope["path"].encode()
    return (path + (b"?" + scope["query_string"] if scope.get("query_string") else b"")).decode("latin-1")


async def relay(scope, receive, send, open_socket, secret=None, drop_cookies=False):
    """One request (or a WebSocket) to another server, and its answer back: a plugin's, which answers those alone that carry its
    `secret` (SEC-114), or a run's demo. Its headers go as they came, Host too, but for those of this hop alone and one of the secret's name."""
    headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]
               if k.decode("latin-1").lower() not in HOP]
    if secret is not None:
        headers = [(k, v) for k, v in headers if k.lower() != PAGE.lower()] + [(PAGE, secret)]
    if drop_cookies:  # our sign-in's: what is a run's would sign in as you with them
        kept = "; ".join(c.strip() for k, v in headers if k.lower() == "cookie" for c in v.split(";")
                         if c.strip() and not c.strip().startswith(AUTH_COOKIE))
        headers = [(k, v) for k, v in headers if k.lower() != "cookie"] + ([("Cookie", kept)] if kept else [])
    host = next((v for k, v in headers if k.lower() == "host"), "upstream")
    if scope["type"] == "websocket":
        return await _relay_ws(scope, receive, send, open_socket, host, headers)
    async def upload():  # passed on as it comes, never held whole
        while True:
            m = await receive()
            if m["type"] == "http.disconnect":
                return
            if m.get("body"):
                yield m["body"]
            if not m.get("more_body"):
                return
    # A request without a body (a GET) goes without one, not as an empty chunked stream; one sent
    # chunked goes on chunked (httpx's), one with a Content-Length with that.
    sent = {k.decode("latin-1").lower() for k, _ in scope["headers"]}
    body = upload() if sent & {"content-length", "transfer-encoding"} else b""
    try:
        h, p = await run_in_threadpool(open_socket)
    except (ValueError, OSError) as e:
        return await JSONResponse({"error": str(e)}, 502)(scope, receive, send)
    async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(), timeout=None) as client:
        try:
            resp = await client.send(client.build_request(scope["method"], f"http://{h}:{p}{_target(scope)}", headers=headers,
                                                          content=body), stream=True)
        except httpx.HTTPError as e:
            return await JSONResponse({"error": str(e) or type(e).__name__}, 502)(scope, receive, send)
        try:
            await send({"type": "http.response.start", "status": resp.status_code,
                        "headers": [(k, v) for k, v in resp.headers.raw if k.decode("latin-1").lower() not in HOP]})
            async for chunk in resp.aiter_raw():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await resp.aclose()


async def _relay_ws(scope, receive, send, open_socket, host, headers):
    await receive()  # websocket.connect
    # The browser's Host in the URI, its other headers added: the server sees what the browser sent.
    extra = [(k, v) for k, v in headers if k.lower() != "host" and not k.lower().startswith("sec-websocket")]
    try:
        sock = await run_in_threadpool(open_socket, True)
        up = await ws_connect(f"ws://{host}{_target(scope)}", sock=sock, additional_headers=extra,
                              subprotocols=scope.get("subprotocols") or None, max_size=None, ping_interval=None,
                              user_agent_header=None, compression=None)
    except (ValueError, OSError, WebSocketException) as e:
        return await JSONResponse({"error": str(e) or type(e).__name__}, 502)(scope, receive, send)  # the handshake's answer
    async with up:
        await send({"type": "websocket.accept", "subprotocol": up.subprotocol})

        async def down():
            try:
                async for m in up:
                    await send({"type": "websocket.send", **({"bytes": m} if isinstance(m, bytes) else {"text": m})})
            except WebSocketException:
                pass
            await send({"type": "websocket.close", "code": up.close_code or 1000})

        async def upward():
            while (m := await receive())["type"] != "websocket.disconnect":
                await up.send(m["bytes"] if m.get("bytes") is not None else m["text"])
            await up.close()

        tasks = [asyncio.ensure_future(down()), asyncio.ensure_future(upward())]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()


AUTH_COOKIE = "_oauth2_proxy"  # the sign-in's (and its _N, _csrf parts): never for a demo or a plugin's server (WEB-22)
