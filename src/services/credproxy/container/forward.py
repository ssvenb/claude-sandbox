#!/usr/bin/env python3
"""The container half of the credential proxy (src/services/credproxy/host/proxy.py), started by
src/services/credproxy/container/credential-proxy.sh.

Usage: forward.py --log FILE <port>=<socket> [<port>=<socket>]...

Ordinary HTTP clients need a TCP port, the host proxy listens on a unix socket, so each
bind-mounted socket is bridged to a loopback port. Runs as the agent, like everything in the
container: the credential stays in the host proxy, and what a route may reach is the host
proxy's to decide (a route's allowMethods/allowPaths), not this bridge's. Binds before detaching, so a
port that cannot be bound fails the container's start.
"""

from __future__ import annotations

import argparse
import os
import selectors
import socket
import sys
import threading
import time
from datetime import datetime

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


def pump(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def bridge(client: socket.socket, upstream: socket.socket) -> None:
    other = threading.Thread(target=pump, args=(upstream, client), daemon=True)
    other.start()
    pump(client, upstream)
    other.join()
    client.close()
    upstream.close()


def serve(listeners: dict[socket.socket, tuple[int, str]]) -> None:
    sel = selectors.DefaultSelector()
    failing: dict[int, tuple[str, float]] = {}  # a port's last reason its socket could not be reached, since when (LOG-34..LOG-36)
    for lsock in listeners:
        sel.register(lsock, selectors.EVENT_READ)
    while True:
        for key, _ in sel.select():
            port, sock_path = listeners[key.fileobj]
            try:
                client, _ = key.fileobj.accept()
            except OSError:
                continue
            upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                upstream.connect(sock_path)
            except OSError as e:
                why = f"127.0.0.1:{port}: the host's socket {sock_path} cannot be reached: {e.strerror or e}; the connection is closed"
                last, since = failing.get(port, (None, time.time()))
                diagnose("DEBUG" if last == why else "WARNING", why)
                failing[port] = (why, since)
                upstream.close()
                client.close()
                continue
            if port in failing:
                took = round(time.time() - failing.pop(port)[1])
                diagnose("INFO", f"127.0.0.1:{port}: the host's socket {sock_path} reached again after failing for {took} s")
            threading.Thread(target=bridge, args=(client, upstream), daemon=True).start()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("routes", nargs="+", metavar="PORT=SOCKET")
    args = ap.parse_args()

    listeners: dict[socket.socket, tuple[int, str]] = {}
    for route in args.routes:
        port_s, _, sock_path = route.partition("=")
        port = int(port_s)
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
        listeners[lsock] = (port, sock_path)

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
