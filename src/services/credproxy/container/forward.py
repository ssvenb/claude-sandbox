#!/usr/bin/env python3
"""The container half of the credential proxy (src/services/credproxy/host/proxy.py), started by
src/services/credproxy/container/credential-proxy.sh.

Usage: forward.py --log FILE <port>=<route set>/<route> [<port>=<route set>/<route>]...

Ordinary HTTP clients need a port, and know nothing of a service's sealed connections, so each route has a loopback port
here, and each connection there a tunnel of its own to the credential proxy (CPX-08), which is found and proves itself as every
service does (connection.py), by the container's own token at /run/claude-sandbox (SBX-36). Runs as the agent, like everything in the
container: the credential stays in the host proxy, and what a route may reach is the host
proxy's to decide (a route's allowMethods/allowPaths), not this bridge's. Binds before detaching, so a
port that cannot be bound fails the container's start; a proxy that is away does not.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import selectors
import socket
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the sandbox's own code, laid out here as in its checkout
from services.interface import wire  # noqa: E402
from services.interface.connection import greet  # noqa: E402

SERVICE = "credproxy"  # its name (SVC-71)
TIMEOUT = 600  # seconds it has to answer whether there is such a route (SVC-81)
LOOPBACK = "127.0.0.1"
COMPONENT = "credential proxy"
DEBUG = os.environ.get("CLAUDE_SANDBOX_LOG") == "debug"  # LOG-12: debug lines only then


def diagnose(level: str, msg: str) -> None:
    """A diagnostic line as the host's are written outside the journal (LOG-10, LOG-14):
    `TIMESTAMP LEVEL COMPONENT: MESSAGE`, each line of the message so (LOG-11)."""
    if level == "DEBUG" and not DEBUG:
        return
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    sys.stdout.write("".join(f"{stamp} {level} {COMPONENT}: {line}\n" for line in msg.split("\n")))
    sys.stdout.flush()


class Failing:
    """Which ports' connections cannot be carried, and why: said once for each reason, and once more as they are again (LOG-34..LOG-36)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ports: dict[int, tuple[str, float]] = {}  # the last reason, and since when there is one

    def failed(self, port: int, why: str) -> None:
        with self.lock:
            last, since = self.ports.get(port, (None, time.time()))
            diagnose("DEBUG" if last == why else "WARNING", why)
            self.ports[port] = (why, since)

    def succeeded(self, port: int, name: str) -> None:
        with self.lock:
            if port in self.ports:
                took = round(time.time() - self.ports.pop(port)[1])
                diagnose("INFO", f"127.0.0.1:{port}: the route {name} reached again after failing for {took} s")


def opened(routes: str, name: str):
    """A tunnel to the route `name` of the route set `routes`: on a connection of its own, made with this container's token (CPX-07)."""
    token = Path(os.environ.get(wire.HANDED) or wire.AT, "token").read_text().strip()
    conn = greet(SERVICE, token, timeout=TIMEOUT)
    try:
        return conn.tunnel("tunnel", {"name": routes, "route": name})
    except BaseException:
        conn.close()
        raise


def bridge(client: socket.socket, tunnel) -> None:
    """The bytes of each to the other, unchanged, and the end of each, until both have ended or either is gone (SVC-87)."""
    broken = threading.Event()

    def pump(source, sink, end) -> None:
        try:
            while data := source.recv(1 << 16):
                sink.sendall(data)
            end()
        except OSError:  # one of them went: the other thread, wherever it waits, hears of it
            broken.set()
            tunnel.hang_up()
            with contextlib.suppress(OSError):
                client.shutdown(socket.SHUT_RD)

    other = threading.Thread(target=pump, args=(tunnel, client, lambda: client.shutdown(socket.SHUT_WR)), daemon=True)
    other.start()
    pump(client, tunnel, tunnel.end)
    other.join()
    if broken.is_set():  # reset, not ended: what it got may be cut, and a client that reads to the end would take it for whole
        with contextlib.suppress(OSError):
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    client.close()
    tunnel.close()


def carry(client: socket.socket, port: int, routes: str, name: str, failing: Failing) -> None:
    try:
        tunnel = opened(routes, name)
    except (wire.Error, OSError) as e:
        failing.failed(port, f"127.0.0.1:{port}: the route {name} cannot be reached: {e}; the connection is closed")
        client.close()
        return
    failing.succeeded(port, name)
    bridge(client, tunnel)


def serve(listeners: dict[socket.socket, tuple[int, str, str]]) -> None:
    sel = selectors.DefaultSelector()
    failing = Failing()
    for lsock in listeners:
        sel.register(lsock, selectors.EVENT_READ)
    while True:
        for key, _ in sel.select():
            try:
                client, _ = key.fileobj.accept()
            except OSError:
                continue
            threading.Thread(target=carry, args=(client, *listeners[key.fileobj], failing), daemon=True).start()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("routes", nargs="+", metavar="PORT=SET/ROUTE")
    args = ap.parse_args()

    listeners: dict[socket.socket, tuple[int, str, str]] = {}
    for route in args.routes:
        port, _, route = route.partition("=")
        port, (routes, _, name) = int(port), route.partition("/")
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # REUSEADDR only gets past TIME_WAIT leftovers; on Linux it never lets a second listener
        # share the port. REUSEPORT would, and is deliberately not set.
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            lsock.bind((LOOPBACK, port))
        except OSError as e:
            print(f"credential-proxy: cannot listen on 127.0.0.1:{port}: {e.strerror}. Something else "
                  "in this container already holds the port — give this route another one.",
                  file=sys.stderr)
            return 1
        lsock.listen(128)
        listeners[lsock] = (port, routes, name)

    if os.fork():
        return 0
    os.setsid()
    out = os.open(args.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    os.dup2(out, 1)
    os.dup2(out, 2)
    serve(listeners)
    return 0


if __name__ == "__main__":
    sys.exit(main())
