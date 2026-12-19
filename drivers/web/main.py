#!/usr/bin/env python3
"""Web UI to orchestrate sandboxes: a dashboard of the configured projects with their sessions and
whatever their enabled plugins have to show (each project's view, which the polling service keeps:
open pull requests with their CI and issues, say);
a chat page per session, each in its own tab; and what a
plugin serves itself (api.server: VS Code in the browser, say), on our origin under /plugins/<name>/<run id>/, one for each run.

Runs on the HOST, as you, next to run.sh — a session is `run.sh --project <name> --chat`: the agent behind its chat bridge (agents/<name>/chat.mjs). It is not this server's process: the sandbox's session daemon
holds it and keeps its conversation (the driver interface's `sessions`), so it outlives this server
and whatever else starts runs for you sees it too. Its events (src/services/sandbox/container/chat-wire.mjs)
go to the page as server-sent events, while prompts come back as
POSTs. The page is there from the first moment: what is typed while the sandbox still builds and
boots waits with the daemon and is handed to the agent the moment it is ready. There is no shell on this
machine: every session is a sandbox, and every session is a chat.

    drivers/web/main.py [--port 8787] [--bind 127.0.0.1 [--insecure-no-login]] [--allow-host NAME]... [--projects DIR]

There is no login: it listens on loopback only, unless --insecure-no-login. The way off loopback is
serve-oauth.py, which puts a Google sign-in in front of it.

DIR holds a <name>.json per project (default ~/.config/claude-sandbox/projects), its settings and
the repo it works on, and is re-read on every request. The projects' views come from the polling
service, whose projects directory is the host services' environment file's (INST-90), and which
serves no client of another (POLL-22): a DIR that is another one is refused here, at the start
(WEB-04, WEB-235). Sessions outlive this process: they are
the session daemon's, each under a holder of its own, and a server that starts takes up what the
daemon holds, running or ended, whoever started it — a restart cuts nothing off.
"""
import argparse
import ipaddress
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))  # the driver interface, which all of it goes through
from api.app import app
from api.common import Conf
from domain import plugins, sessions
from interfaces.driver.host import config as project_config, environment, get_logger, views
from front import Front



LOOPBACK = ("127.0.0.1", "::1", "localhost")  # a --bind on loopback (WEB-241, WEB-242)


def local_names(bind):
    """Names this machine answers to on `bind`, as a browser would put them in the Host header."""
    if bind in LOOPBACK:
        return {"127.0.0.1", "localhost", "[::1]"}
    names = {"127.0.0.1", "localhost", "[::1]", socket.gethostname(), f"{socket.gethostname()}.local"}
    if bind not in ("0.0.0.0", ""):
        return names | {bind}
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5).stdout
    except OSError:
        out = ""
    return names | {a for a in out.split() if ":" not in a}  # 0.0.0.0 is IPv4 only


def web_bind(bind):
    """The address the page listens on, as an address: a plugin publishing what a session serves
    (dev-server's demo container) publishes it there by default, so its links work from wherever the page was opened."""
    if bind and not re.fullmatch(r"[0-9.]+|.*:.*", bind):
        bind = socket.gethostbyname(bind)  # a name, e.g. a VPN's
    return bind or "0.0.0.0"


def loopback(bind):
    """Whether `bind` (an address or a name) listens on this machine alone."""
    try:
        return ipaddress.ip_address(web_bind(bind)).is_loopback
    except (ValueError, OSError):  # not an address, or a name that resolves to none
        return False


class Server:
    """This server on its port: serve_forever() runs it (uvicorn) until shutdown(), from another
    thread. Loopback by default: there is no login, so anyone who can reach the port can start
    sandboxes as you (main refuses anything else without --insecure-no-login). --bind 0.0.0.0 opens it to your network; the Host allowlist still names only
    this machine's own addresses (plus any --allow-host), so DNS rebinding stays blocked."""

    def __init__(self, port, projects_file, bind="127.0.0.1", allow_hosts=()):
        family = socket.AF_INET6 if ":" in (bind or "") else socket.AF_INET  # ::1, say
        self.sock = socket.create_server((bind or "0.0.0.0", port), family=family)
        self.server_address = self.sock.getsockname()[:2]
        self.hosts = local_names(bind) | set(allow_hosts)
        self.projects_file, self.bind = projects_file, bind
        c = Conf(self.hosts, bool(os.environ.get("SANDBOX_WEB_SUBDOMAINS")), projects_file, bind)  # serve-oauth.py's: it relays demos
        # A page's open event stream holds a shutdown up no longer than this.
        self.uvicorn = uvicorn.Server(uvicorn.Config(Front(app, c), log_level="warning", lifespan="off",
                                                     timeout_graceful_shutdown=1, ws="websockets-sansio"))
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
    parser.add_argument("--projects", type=Path, default=project_config.projects_dir(os.environ),
                        help="directory with a <name>.json per project: projects/ of the settings directory, "
                             "SANDBOX_SETTINGS_DIR (default: %(default)s)")
    args = parser.parse_args(argv)
    if not args.insecure_no_login and not loopback(args.bind):
        parser.error(f"--bind {args.bind!r} is off loopback, and there is no login: anyone who can reach it could "
                     "start sandboxes as you. Put a sign-in in front with drivers/web/serve-oauth.py, or, on a network "
                     "only you reach, add --insecure-no-login.")
    theirs = Path(views.identity(os.environ)["projects_dir"])  # the polling service's: the environment file's (INST-90)
    if args.projects.resolve() != theirs:
        parser.error(f"--projects {args.projects} is not the projects directory the polling service serves, {theirs} "
                     f"(projects/ of SANDBOX_SETTINGS_DIR in {environment.path()}, which ./install.sh writes): it would show no "
                     "project's pull requests, issues or branches (WEB-235). Leave --projects out, or set "
                     "SANDBOX_SETTINGS_DIR there and restart the host services.")
    return args


if __name__ == "__main__":
    environment.start("web UI server", get_logger("web UI server"))  # PATH and the sandbox's settings, from install.sh's file (INST-90)
    args = parse_args()
    # For every run.sh this starts.
    os.environ["SANDBOX_WEB_BIND"] = web_bind(args.bind)
    if args.bind and os.environ["SANDBOX_WEB_BIND"] != args.bind:
        os.environ["SANDBOX_WEB_NAME"] = args.bind  # a name resolved to its address: links may keep the name
    sessions.restore()
    threading.Thread(target=plugins.watch, args=(args.projects,), daemon=True).start()
    threading.Thread(target=plugins.status_watcher, daemon=True).start()
    server = serve(args.port, args.projects, args.bind, args.allow_host)
    print(f"Sandboxes: http://{'[::1]' if args.bind == '::1' else '127.0.0.1'}:{server.server_address[1]}"
          f"  (projects: {args.projects})", flush=True)
    if args.bind not in LOOPBACK:
        print("  also on: " + ", ".join(sorted(f"{h}:{server.server_address[1]}" for h in server.hosts
                                               if not h.startswith(("127.", "localhost", "[::1]")))),
              "  (no login: anyone who can reach it can start sandboxes as you)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:  # the sessions run on: they are the session daemon's, which the next server asks again
        for proc, path in plugins.servers.values():
            try:  # what it spawned may outlive it (the `code` CLI leaves its server running)
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            shutil.rmtree(os.path.dirname(os.path.dirname(path)), ignore_errors=True)
