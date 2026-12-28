"""A session's demo for the tests of how it is reached (REQUIREMENTS.md › Web UI › Demo servers behind sign-in, WEB-330 to WEB-332; › Plugins, DEV-59): what a
plugin lists of it, and what serves in its container's place.

    item(run_id, port)              the live item of a run's demo that listens on `port`, as the plugin that starts one lists it (DEV-59)
    names({run_id: address}, …)     the environment of a web UI server to which each run's demo's container is known by its name, as Docker's resolver has it on the network that the two share (WEB-249, DEV-59): with
                                    a dot at its end and without; `beside` {name: address} what else a name leads to. A name that is not among them leads nowhere (names/sitecustomize.py)
    taken(ports, env)               `env` with, in the process that has it alone, each of these ports taken by another program: binding one fails as it does then; vacant(address, port) whether one is free on this machine
    Demo(says)                      a demo's server, at `.address` (a loopback address that nothing else of the sandbox's uses, so that 127.0.0.1 does not lead to it) and `.port`: answers each
                                    GET with a page whose text holds JSON, {"says", "path", "host", "cookie", "origin"}, what the request had; echoes each message of a WebSocket as `<says>: <message>`
    asked(port, host, …)            a GET through a server at that port, with that Host: (status, text); `demos_answer(text)` the JSON of a Demo's page, None where the page is not one
    echoed(port, host, …)           what a WebSocket through that server answers to a message; a refused handshake's status where it is not opened
    listening(pid)                  the (address, port) of each TCP socket over IPv4 a process listens on, as the kernel lists them
    own_address()                   this machine's address towards the internet, which no container's network takes away meanwhile; None: it has none off loopback"""
from __future__ import annotations

import atexit
import html
import http.client
import json
import logging
import os
import re
import shutil
import socket
import tempfile
import threading
from pathlib import Path

from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.http11 import Response
from websockets.sync.client import connect
from websockets.sync.server import serve



HERE = Path(__file__).resolve().parent
ADDRESS = "127.0.0.2"  # a demo's server's
NOBODY = "127.0.0.9"
QUIET = logging.getLogger("a test's demo")
QUIET.addHandler(logging.NullHandler())
QUIET.propagate = False


# --- what a plugin lists ------------------------------------------------------------------------------------------------------------------------------------

def item(run_id: str, port: int) -> dict:
    """The live item of a run's demo that listens on `port`, as the plugin that starts one lists it (DEV-59), by which the web UI server finds it."""
    return {"run_id": run_id, "ref": "demo", "demo": True, "port": port, "container": container(run_id), "title": "The run's demo"}


def container(run_id: str) -> str:
    """What the demo's container of that run is called (DEV-54)."""
    return f"sandbox-demo-{run_id}"


def names(runs: dict, beside: dict | None = None) -> dict:
    led = {name: address for run_id, address in runs.items() for name in (container(run_id), f"{container(run_id)}.")} | (beside or {})
    return {"PYTHONPATH": os.pathsep.join(filter(None, [str(HERE / "names"), os.environ.get("PYTHONPATH")])), "FAKE_CONTAINER_NAMES": ",".join(f"{name}={address}" for name, address in led.items())}


# In a process of its own: other programs of this machine, a test beside this one among them, have these ports as ever.
TAKEN = """
import errno, os, socket
bind = socket.socket.bind
def refused(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and address[1] in %r:
        raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
    return bind(self, address)
socket.socket.bind = refused
"""


def taken(ports, env: dict) -> dict:
    folder = Path(tempfile.mkdtemp(prefix="taken-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    (folder / "sitecustomize.py").write_text(TAKEN % (tuple(ports),))
    return {**env, "PYTHONPATH": os.pathsep.join([env["PYTHONPATH"], str(folder)])}


def vacant(address: str, port: int) -> bool:
    try:
        socket.create_server((address, port)).close()
        return True
    except OSError:
        return False


# --- a demo's server -----------------------------------------------------------------------------------------------------------------------------------------------------

class Demo:
    def __init__(self, says: str = "the demo", address: str = ADDRESS, port: int = 0):
        self.says, self.address = says, address
        self.server = serve(self._echo, address, port, process_request=self._page, logger=QUIET)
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
