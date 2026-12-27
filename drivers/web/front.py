"""What comes before the API: a demo's name relayed to it, the guard, a plugin's server for a run under
/plugins/<name>/<run id>/, and what a page loads."""
import ipaddress
import re
import socket

from domain import demos, plugins, state
from fastapi.responses import FileResponse, JSONResponse
from infra import paths
from interfaces.driver.host import get_logger
from proxy import relay
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

log = get_logger("web UI server")


def guard(c, headers):
    """This server drives agents on your machine. Any web page you visit can aim requests at
    localhost, so only our own page gets through: the Host check stops DNS rebinding, the Origin
    check stops cross-site requests. Any port: a proxy (a sandbox's published port) may put this
    server on another, and the name is what rebinding forges."""
    host = headers.get("host", "")
    origin = headers.get("origin")
    # https too: behind a TLS proxy (the sign-in's, WEB-276) the page is https://<Host>, the same site.
    if allowed(c.hosts, without_port(host)) and origin in (None, f"http://{host}", f"https://{host}"):
        state.page_origin = origin or f"{headers.get('x-forwarded-proto', 'http')}://{host}"
        return True
    return False


class Front:
    """What comes before the API, as ASGI: a demo's name, <RUN_ID>-<port>.<a name of ours>, relayed to it (behind
    whatever sign-in is in front of us, not our guard: the page is the sandbox's, on an origin of its own),
    then our guard, a plugin's server for a run under /plugins/<name>/<run id>/, and what a page loads."""

    def __init__(self, app, c):
        self.app, self.c = app, c

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        scope["sandbox"] = self.c
        h = Headers(scope=scope)
        name = without_port(h.get("host", ""))
        # A name listed whole is ours first: this server's own as a run's demo itself (main.py, WEB-25).
        if not listed(self.c.hosts, name) and (sub := PORT_HOST.fullmatch(name)) and allowed(self.c.hosts, sub[3]):
            where = demos.live().get((sub[1], int(sub[2])))

            def open_port(ws=False):
                if where is None:
                    raise ValueError(f"no live session's demo has port {sub[2]} of run {sub[1]}")
                return socket.create_connection(where, timeout=10) if ws else where
            # Under a listed `.domain` (WEB-122) no demo is relayed (WEB-330): a live one's is the guard's to refuse.
            if where is None or listed(self.c.hosts, sub[3]):
                return await relay(scope, receive, send, open_port, drop_cookies=self.c.subdomains)
        if not guard(self.c, h):
            log.debug(f"forbidden: Host={h.get('host')!r} Origin={h.get('origin')!r} {scope.get('method', 'WS')} {scope['path']}")
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"error": "forbidden"}, 403)(scope, receive, send)
        if m := re.match(r"/plugins/([\w-]+)(?:/|$)", scope["path"]):  # a run's, started on first use
            try:
                if not (run := re.match(r"/plugins/[\w-]+/([0-9a-f]{6})(?:/|$)", scope["path"])):
                    raise ValueError("a plugin's server is a run's: /plugins/<plugin>/<run id>/")
                server = await run_in_threadpool(plugins.plugin_server, m[1], run[1])
            except plugins.NotReady as e:  # its part of the view has not come yet: a moment later it may have
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1013})
                return await JSONResponse({"error": str(e)}, 503, headers={"Retry-After": "5"})(scope, receive, send)
            except (ValueError, OSError) as e:
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1011})
                return await JSONResponse({"error": str(e)}, 502)(scope, receive, send)
            where = server["host"], server["port"]
            return await relay(scope, receive, send, lambda ws=False: socket.create_connection(where, timeout=10) if ws else where, secret=server["secret"], drop_cookies=self.c.subdomains)
        if self.c.pages and scope["type"] == "http" and scope["method"] in ("GET", "HEAD") and (asset := static(scope["path"])):
            return await FileResponse(asset, media_type=STATIC[asset.suffix])(scope, receive, send)
        await self.app(scope, receive, send)


def without_port(host):
    """A Host header's name: what is before its port, an IPv6 address in its brackets ([::1])."""
    return re.sub(r":[^:\]]*$", "", host)


def listed(hosts, name):
    """A name of ours as it stands: with 0.0.0.0 among them any IPv4 address, which no name server can make lead elsewhere (WEB-242)."""
    return name in hosts or "0.0.0.0" in hosts and ipv4(name)


def ipv4(name):
    try:
        return bool(ipaddress.IPv4Address(name))
    except ValueError:
        return False


def allowed(hosts, name):
    """A name of ours: listed, or under a listed `.domain` and none of a demo's form (WEB-122)."""
    return listed(hosts, name) or not PORT_HOST.fullmatch(name) and any(h.startswith(".") and name.endswith(h) for h in hosts)


STATIC = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".map": "application/json",
          ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
          ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".txt": "text/plain; charset=utf-8"}


def static(path):
    """The built file under web/dist that a URL path names, or None: only what a build puts
    there for a page to load (scripts, styles, fonts, pictures; not index.html, which is the
    pages'), and nothing outside it (no `..`, no symlink out of it)."""
    if not path.startswith("/") or "\\" in path or "\0" in path:
        return None
    root = paths.DIST.resolve()
    file = (root / path.lstrip("/")).resolve()
    if file.suffix not in STATIC or not file.is_relative_to(root) or not file.is_file():
        return None
    return file


PORT_HOST = re.compile(r"([0-9a-f]{6})-([1-9][0-9]{0,4})\.(.+)")  # <RUN_ID>-<port>.<this server's name>
