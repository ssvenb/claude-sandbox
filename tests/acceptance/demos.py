"""A session's demo for the tests of how it is reached (REQUIREMENTS.md › Web UI › Demo servers behind sign-in, WEB-330 to WEB-332; › Plugins › dev-server, DEV-59): what the dev-server
plugin lists of it, and what serves in its container's place.

    listed(run_id, port, address)   the entries the plugin keeps for a run whose demo listens on `port` and whose container has `address` on its outbound network: {key: text}, as its own hook
                                    puts them in the plugin data service (DATA-09); `items(entries, run)` what its source makes of them, the project's `live` items. The hook runs in this
                                    process, handed a stand-in for the run's helpers (Run): so no test names a field of the item, which is the plugin's and the web UI's own matter
    Demo(says)                      a demo's server, at `.address` (a loopback address that nothing else of the sandbox's uses, so that 127.0.0.1 does not lead to it) and `.port`: answers each
                                    GET with a page whose text holds JSON, {"says", "path", "host", "cookie", "origin"}, what the request had; echoes each message of a WebSocket as `<says>: <message>`
    asked(port, host, …)            a GET through a server at that port, with that Host: (status, text); `demos_answer(text)` the JSON of a Demo's page, None where the page is not one
    echoed(port, host, …)           what a WebSocket through that server answers to a message; a refused handshake's status where it is not opened
    listening(pid)                  the (address, port) of each TCP socket over IPv4 a process listens on, as the kernel lists them
    own_address()                   this machine's address towards the internet, which no container's network takes away meanwhile; None: it has none off loopback"""
from __future__ import annotations

import html
import http.client
import json
import logging
import os
import re
import socket
import threading
import types
from pathlib import Path

from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.http11 import Response
from websockets.sync.client import connect
from websockets.sync.server import serve

from interfaces.plugin.host.api import Api, plugin_config
from support.harness import REPO, load

from acceptance.services import until

PLUGIN = REPO / "plugins/dev-server"
QUIET = logging.getLogger("a test's demo")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False


# --- what the dev-server plugin lists ------------------------------------------------------------------------------------------------------------------------------------

class Entries:
    """The run's entries in the plugin data service, as a hook writes them and, `run` named, a source reads them."""

    def __init__(self, kept: dict | None = None, run: str = ""):
        self.kept, self.run = dict(kept or {}), run

    def put(self, scope, key, data, run=None):
        self.kept[key] = data

    def append(self, scope, key, line, run=None):
        self.kept[key] = self.kept.get(key, "") + line + "\n"

    def get(self, scope, key, run=None):
        return self.kept.get(key)

    def remove(self, scope, key, run=None):
        self.kept.pop(key, None)

    def list(self, scope, prefix=None, run=None):
        keys = sorted(k for k in self.kept if k.startswith(prefix or ""))
        return keys if run or not self.run else {self.run: keys}

    def runs(self):
        return {self.run: True}


class Run:
    """What the plugin's hook is handed of a run, its containers as the runtime port answers them (ARCHITECTURE.md › The runtime port)."""

    def __init__(self, run_id: str, port: int, address: str):
        config = {"plugins": {"dev-server": {"command": f"serve --port {port}", "port": port}}}
        self.address, self.data, self.registered = address, Entries(), []
        self.env = {**os.environ, "RUN_ID": run_id, "SANDBOX_ROLE": "coder", "SANDBOX_DEMO": "1", "PROJECT_CONFIG_JSON": json.dumps(config)}
        self.name, self.dir, self.who = "dev-server", PLUGIN, "Plugin 'dev-server'"

    def config(self, filter=".", default=None):
        return plugin_config(self.env, "dev-server", filter, default)

    plugin_config = config

    def die(self, message):
        raise AssertionError(f"dev-server refuses the run: {message}")

    def pass_value(self, *_):
        pass

    def plugin_siblings(self):
        return []

    def plugin_spec(self, *_):
        return []

    def agent_home_spec(self):
        return []

    def workspace_mirror(self):
        return "mirror"

    def register_container(self, spec):
        self.registered.append(spec)
        return spec["name"]

    def runtime(self, op, args=None):
        assert op == "workload.inspect", f"the check itself: dev-server asks for {op}, which the stand-in does not answer"
        beside = args["name"] in [s["name"] for s in self.registered]
        return {"id": "c" * 64, "name": args["name"], "image": "sha256:" + "a" * 64, "state": "running", "exit": None, "started": "2026-12-01T00:00:00Z", "labels": {},
                "networks": {"0a1b2c3d-demo-out": self.address} if beside else {"0a1b2c3d-agent-out": "198.18.255.1"}, "mounts": [], "ports": []}

    def on_exit(self, fn):
        pass


def registered() -> Api:
    api = Api("dev-server", PLUGIN)
    load("plugins/dev-server/plugin.py").register(api)
    return api


def items(entries: dict, run: str) -> list[dict]:
    """The `live` items the plugin's sources make of a run's entries; `run` its id on the services."""
    view = types.SimpleNamespace(data=Entries(entries, run), env=dict(os.environ), config=lambda filter=".", default=None: default, note=lambda text: None, project="proj", name="dev-server", dir=PLUGIN)
    return [item for source in registered().sources.values() for item in (source.fn(view) or {}).get("live", [])]


def listed(run_id: str, port: int, address: str) -> dict:
    run = Run(run_id, port, address)
    for hook in registered().starts:
        hook(run)
    assert until(lambda: items(run.data.kept, run_id), 60, 0.05), f"DEV-59: the plugin lists no demo: it kept {run.data.kept}"
    return dict(run.data.kept)


# --- a demo's server -----------------------------------------------------------------------------------------------------------------------------------------------------

class Demo:
    def __init__(self, says: str = "the demo", address: str = "127.0.0.2"):
        self.says, self.address = says, address
        self.server = serve(self._echo, address, 0, process_request=self._page, logger=QUIET)
        self.port = self.server.socket.getsockname()[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _page(self, _, request):
        h = request.headers
        if (h.get("Upgrade") or "").lower() == "websocket":
            return None
        said = json.dumps({"says": self.says, "path": request.path, "host": h.get("Host"), "cookie": h.get("Cookie"), "origin": h.get("Origin")})
        body = f"<!doctype html><title>{self.says}</title><pre>{html.escape(said, quote=False)}</pre>".encode()
        return Response(200, "OK", Headers({"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(body)), "Connection": "close"}), body)

    def _echo(self, connection):
        try:
            for message in connection:
                connection.send(f"{self.says}: {message}")
        except ConnectionClosed:
            pass

    def close(self):
        self.server.shutdown()


def demos_answer(text: str) -> dict | None:
    found = re.search(r"<pre>(\{.*\})</pre>", text, re.S)
    said = json.loads(html.unescape(found[1])) if found else {}  # a browser shows a server's bare JSON, an error's say, in a <pre> too
    return said if "says" in said else None


# --- asked through a server ----------------------------------------------------------------------------------------------------------------------------------------------

def asked(port: int, host: str, path: str = "/", address: str = "127.0.0.1", **headers) -> tuple[int, str]:
    c = http.client.HTTPConnection(address, port, timeout=60)
    try:
        c.request("GET", path, headers={"Host": host, **headers})
        r = c.getresponse()
        return r.status, r.read().decode(errors="replace")
    finally:
        c.close()


def echoed(port: int, host: str, message: str = "hello", address: str = "127.0.0.1", origin: str | None = None) -> str | int:
    """`host` with its port, where it has one."""
    with socket.create_connection((address, port), timeout=60) as sock:
        try:
            with connect(f"ws://{host}/", sock=sock, origin=origin or f"http://{host}", open_timeout=60, close_timeout=5) as ws:
                ws.send(message)
                return ws.recv(timeout=60)
        except InvalidStatus as e:
            return e.response.status_code


# --- where a process listens ----------------------------------------------------------------------------------------------------------------------------------------------

def listening(pid: int) -> set[tuple[str, int]]:
    held = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            held.add(os.readlink(fd))
        except OSError:
            continue  # closed meanwhile
    found = set()
    for line in Path(f"/proc/{pid}/net/tcp").read_text().splitlines()[1:]:
        words = line.split()
        if words[3] == "0A" and f"socket:[{words[9]}]" in held:  # LISTEN
            address, _, port = words[1].partition(":")
            found.add((socket.inet_ntoa(bytes.fromhex(address)[::-1]), int(port, 16)))
    return found


def own_address() -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # nothing is sent: the kernel picks the way out
            found = s.getsockname()[0]
        except OSError:
            return None
    return None if found.startswith("127.") else found
