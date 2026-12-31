#!/usr/bin/env python3
"""Web UI to orchestrate sandboxes: a dashboard of the configured projects with their sessions and
whatever their enabled plugins have to show (each project's view, which the polling service keeps:
open pull requests with their CI and issues, say);
a chat page per session, each in its own tab; and what a
plugin serves itself (api.server: an editor in the browser, say), on our origin under /plugins/<name>/<run id>/, one for each run.

Runs as you, in a container of the stack, `web`, behind the web server, which hands out the pages and passes everything else on (server/nginx.conf); from a checkout (serve.sh)
it stands alone and hands them out itself (WEB-343). A session is `run.sh --project <name> --chat`: the agent behind its chat bridge (agents/<name>/chat.mjs). It is not this server's process: the sandbox's session daemon
holds it and keeps its conversation (the driver interface's `sessions`), so it outlives this server
and whatever else starts runs for you sees it too. Its events (src/services/sandbox/container/chat-wire.mjs)
go to the page over a WebSocket, while prompts come back as
POSTs. The page is there from the first moment: what is typed while the sandbox still builds and
boots waits with the daemon and is handed to the agent the moment it is ready. There is no shell on this
machine: every session is a sandbox, and every session is a chat.

    drivers/web/main.py [--port 8787] [--bind 127.0.0.1 [--insecure-no-login]] [--allow-host NAME]... [--behind NETWORK] [--installed-with FLAGS [--from-archive USER]]

There is no login: it listens on loopback only, unless --insecure-no-login. The way off loopback is
./install.sh --sign-in, which puts a Google sign-in in front of it. In the stack (--behind, the block of addresses of the network it shares with the web server) --bind and --port
say where the web server is published, for the names it accepts and the links it makes; it listens on that network's interface alone, at PORT (SEC-127).

The settings (the projects, the project groups, the roles, the authentications) are asked for on every request of the sandbox and the credentials service,
which keep them (USR-19). The projects' views come from the polling
service. Sessions outlive this process: they are
the session daemon's, each under a holder of its own, and a server that starts takes up what the
daemon holds, running or ended, whoever started it — a restart cuts nothing off.
"""
import argparse
import ipaddress
import json
import os
import re
import socket
import struct
import sys
import time
import threading
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))  # the driver interface, which all of it goes through
from api.app import app
from api.common import Conf
from domain import demos, plugins, sessions, system
from interfaces.driver.host import environment, get_logger, say
from front import Front

log = get_logger("web UI server")
PING = 10  # seconds between the pings on an open WebSocket, which no proxy may take for idle: less than WEB-347's 15
PORT = 8787  # where the web server looks for it (server/nginx.conf)
SERVICES = ("sandbox", "poll")  # what it asks all the time, and is ready once connected to (STK-06)
LOOPBACK = ("127.0.0.1", "::1", "localhost")  # a --bind on loopback (WEB-242)


def local_names(bind):
    """Names this machine answers to on `bind`, as a browser would put them in the Host header."""
    if bind in LOOPBACK:
        return {"127.0.0.1", "localhost", "[::1]"}
    host = os.environ.get("SANDBOX_HOST_NAME") or socket.gethostname()  # the host's, which a container's own is not (INST-88)
    return {"127.0.0.1", "localhost", "[::1]", host, f"{host}.local", f"[{bind}]" if ":" in bind else bind or "0.0.0.0"}  # 0.0.0.0: any IPv4 address (front.py's listed)


def web_bind(bind):
    """The address the page listens on, as an address: what every run is told (SET-32), and where a demo has its port (WEB-331)."""
    if bind and not re.fullmatch(r"[0-9.]+|.*:.*", bind):
        bind = socket.gethostbyname(bind)  # a name, e.g. a VPN's
    return bind or "0.0.0.0"


def loopback(bind):
    """Whether `bind` (an address or a name) listens on this machine alone."""
    try:
        return ipaddress.ip_address(web_bind(bind)).is_loopback
    except (ValueError, OSError):  # not an address, or a name that resolves to none
        return False


def interface(network):
    """The name of this container's interface on that network, by the routes the kernel has; waited for, since it is put there as the container starts."""
    block = ipaddress.ip_network(network)
    wanted = [f"{struct.unpack('=I', a.packed)[0]:08X}" for a in (block.network_address, block.netmask)]
    for _ in range(100):
        with open("/proc/net/route") as f:
            for line in f:
                name, to, _, _, _, _, _, mask, *_ = line.split()
                if [to, mask] == wanted:
                    return name
        time.sleep(0.1)
    raise OSError(f"this container is not on the network {network}, by which the web server reaches the web UI")


def listener(address, port, device=None):
    """A socket that listens there; with `device` on that interface alone, whatever address of this container's is asked for: an address is no bar, since who shares another network with
    it could route to it (SEC-127)."""
    s = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if device:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode())
        s.bind(("0.0.0.0" if device else address, port))
        s.listen(128)
        return s
    except BaseException:
        s.close()
        raise


class Server:
    """This server on its port: serve_forever() runs it (uvicorn) until shutdown(), from another
    thread. Loopback by default: there is no login, so anyone who can reach the port can start
    sandboxes as you (main refuses anything else without --insecure-no-login). --bind 0.0.0.0 opens it to your network; the Host allowlist still names only
    this machine's own addresses (plus any --allow-host), so DNS rebinding stays blocked."""

    def __init__(self, port, bind="127.0.0.1", allow_hosts=(), device=None):
        self.sock = listener(web_bind(bind), PORT if device else port, device)
        self.server_address = self.sock.getsockname()[:2]
        self.hosts = local_names(bind) | set(allow_hosts)
        # Where this server is a run's demo itself, <RUN_ID>-<port>, its own names behind another's relay, which passes the Host on (WEB-25).
        demo = os.environ.get("SANDBOX_DEMO_NAME")
        own = {f"{demo}.{h}" for h in self.hosts if not h.startswith(".")} if demo else set()
        c = Conf(self.hosts | own, bool(os.environ.get("SANDBOX_WEB_SUBDOMAINS")), pages=not device)  # set behind the sign-in (SET-34)
        # A page's open WebSocket holds a shutdown up no longer than the timeout. A ping that stays unanswered ends none: its
        # answer waits behind a long snapshot on a slow line, and the page would begin anew with that for ever.
        self.uvicorn = uvicorn.Server(uvicorn.Config(Front(app, c), log_level="warning", lifespan="off",
                                                     timeout_graceful_shutdown=1, ws="websockets-sansio",
                                                     ws_ping_interval=PING, ws_ping_timeout=None))
        self.done = threading.Event()

    def serve_forever(self):
        try:
            self.uvicorn.run(sockets=[self.sock])
        finally:
            self.done.set()

    def shutdown(self):
        self.uvicorn.should_exit = True
        self.done.wait(10)

    def server_close(self):
        self.sock.close()


serve = Server


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--bind", default="127.0.0.1",
                        help="address to listen on; 0.0.0.0 for every interface (default: %(default)s)")
    parser.add_argument("--insecure-no-login", action="store_true",
                        help="allow a --bind off loopback, without a login: anyone who can reach it can start sandboxes as you")
    parser.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                        help="another name the page may be opened by, e.g. a VPN's DNS name; .DOMAIN for any under it (repeatable)")
    parser.add_argument("--behind", metavar="NETWORK", help=argparse.SUPPRESS)  # the stack's
    parser.add_argument("--installed-with", type=json.loads, default=[], metavar="FLAGS", help=argparse.SUPPRESS)  # [[flag, value]] of ./install.sh's (WEB-335)
    parser.add_argument("--from-archive", default="", metavar="USER", help=argparse.SUPPRESS)  # whose stack it is, where that is a release's and not a clone's
    args = parser.parse_args(argv)
    if not args.insecure_no_login and not loopback(args.bind):
        parser.error(f"--bind {args.bind!r} is off loopback, and there is no login: anyone who can reach it could "
                     "start sandboxes as you. Put a sign-in in front with ./install.sh --sign-in, or, on a network "
                     "only you reach, add --insecure-no-login.")
    return args


if __name__ == "__main__":
    environment.start(log)  # PATH and the sandbox's settings, from install.sh's file (INST-90)
    args = parse_args()
    # For every run.sh this starts.
    os.environ["SANDBOX_WEB_BIND"] = web_bind(args.bind)
    if args.bind and os.environ["SANDBOX_WEB_BIND"] != args.bind:
        os.environ["SANDBOX_WEB_NAME"] = args.bind  # a name resolved to its address: links may keep the name
    elif args.behind and not loopback(args.bind) and args.allow_host and not args.allow_host[0].startswith("."):
        os.environ["SANDBOX_WEB_NAME"] = args.allow_host[0]  # the stack says the address, since this container could not look the name up, and first the name that led to it
    system.installed_with(args.installed_with, args.from_archive)
    sessions.restore()
    threading.Thread(target=plugins.watch, daemon=True).start()
    threading.Thread(target=plugins.status_watcher, daemon=True).start()
    try:
        device = interface(args.behind) if args.behind else None
        server = serve(args.port, args.bind, args.allow_host, device)
    except OSError as e:
        log.error(f"cannot start: it cannot listen: {e}")  # LOG-17
        sys.exit(1)
    if not loopback(args.bind):
        threading.Thread(target=demos.keep_ports, args=(lambda port: listener(web_bind(args.bind), port, device),), daemon=True).start()
    if device:
        environment.keep_ready(SERVICES)
        log.info(f"serves the web server ({args.behind}, {device}, port {PORT})")
    else:
        say(f"Sandboxes: http://{'[::1]' if args.bind == '::1' else '127.0.0.1'}:{server.server_address[1]}")
        if args.bind not in LOOPBACK:
            say("  also on: " + ", ".join(sorted(f"{h}:{server.server_address[1]}" for h in server.hosts
                                                   if not h.startswith(("127.", "localhost", "[::1]")))),
                  "  (no login: anyone who can reach it can start sandboxes as you)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass  # the sessions run on, and their plugins' servers: the next server asks the services for them again
