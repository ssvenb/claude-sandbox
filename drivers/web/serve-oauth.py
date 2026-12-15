#!/usr/bin/env python3
"""The web UI behind oauth2-proxy (https://oauth2-proxy.github.io): Google sign-in, one email domain only.

    serve-oauth.py --host NAME [--port 4180] [--domain levatioai.com] [-- oauth2-proxy flag...]

NAME is the name the page is opened by (the OAuth client's redirect URI is https://NAME/oauth2/callback),
and *.NAME must reach the proxy too (DNS and the TLS certificate): the sessions' demo servers.
oauth2-proxy reads its secrets from the environment: OAUTH2_PROXY_CLIENT_ID, OAUTH2_PROXY_CLIENT_SECRET,
OAUTH2_PROXY_COOKIE_SECRET (any other flag as OAUTH2_PROXY_<FLAG> too, or after --, but for those it sets itself: LOCKED).
The server itself (serve.sh, beside this file) listens on 127.0.0.1:${SANDBOX_WEB_UPSTREAM_PORT:-8786}
only: nothing but the proxy may reach it. Standard library only: it starts the server, which runs in
the checkout's uv environment.
"""
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECRETS = ("OAUTH2_PROXY_CLIENT_ID", "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET")
# What this script sets and nothing may override (SEC-77): oauth2-proxy's flag and its variable each.
# The provider, email domains, upstreams, cookie name and domain, redirect URL, HTTP address, and the
# ways a request gets through without sign-in.
LOCKED = {
    "--provider": "OAUTH2_PROXY_PROVIDER", "--email-domain": "OAUTH2_PROXY_EMAIL_DOMAINS",
    "--upstream": "OAUTH2_PROXY_UPSTREAMS", "--cookie-name": "OAUTH2_PROXY_COOKIE_NAME",
    "--cookie-domain": "OAUTH2_PROXY_COOKIE_DOMAINS", "--redirect-url": "OAUTH2_PROXY_REDIRECT_URL",
    "--http-address": "OAUTH2_PROXY_HTTP_ADDRESS", "--skip-auth-regex": "OAUTH2_PROXY_SKIP_AUTH_REGEX",
    "--skip-auth-route": "OAUTH2_PROXY_SKIP_AUTH_ROUTES", "--skip-auth-preflight": "OAUTH2_PROXY_SKIP_AUTH_PREFLIGHT",
    "--trusted-ip": "OAUTH2_PROXY_TRUSTED_IPS", "--skip-jwt-bearer-tokens": "OAUTH2_PROXY_SKIP_JWT_BEARER_TOKENS",
    "--authenticated-emails-file": "OAUTH2_PROXY_AUTHENTICATED_EMAILS_FILE",
}


def usage(message: str) -> int:
    print(f"serve-oauth.py: {message}", file=sys.stderr)
    return 2


def parse(argv: list[str]):
    """{host, port, domain} and oauth2-proxy's own flags (those after --); a str: what is wrong."""
    opts, rest = {"host": "", "port": "4180", "domain": "levatioai.com"}, []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            rest = argv[i + 1:]
            break
        if arg in ("--host", "--port", "--domain"):
            if i + 1 >= len(argv):
                return f"{arg} needs a value"
            opts[arg[2:]] = argv[i + 1]
            i += 2
            continue
        return f"unknown argument {arg} (oauth2-proxy's own flags go after --)"
    if not opts["host"]:
        return "--host NAME is required"
    return opts, rest


def overridden(rest: list[str], environ) -> str:
    """The first of oauth2-proxy's flags after -- or its variables that SEC-77 refuses; "" if none."""
    for arg in rest:
        if arg == "--http-address=":  # empty: turns the plain-HTTP listener off, which widens nothing
            continue
        if arg.split("=", 1)[0] in LOCKED:
            return arg.split("=", 1)[0]
    return next((name for name in LOCKED.values() if name in environ), "")


def main(argv: list[str]) -> int:
    parsed = parse(argv)
    if isinstance(parsed, str):
        return usage(parsed)
    opts, rest = parsed
    locked = overridden(rest, os.environ)
    if locked:
        return usage(f"{locked} may not be overridden: this script sets it")
    if not shutil.which("oauth2-proxy"):
        print("❌ oauth2-proxy is required: https://github.com/oauth2-proxy/oauth2-proxy/releases", file=sys.stderr)
        return 1
    for name in SECRETS:
        if not os.environ.get(name):
            return usage(f"{name} is not set")
    host, upstream = opts["host"], os.environ.get("SANDBOX_WEB_UPSTREAM_PORT") or "8786"

    # The sessions' demo servers are subdomains of NAME, <RUN_ID>-<port>.NAME, which the server relays
    # to them (plugins/dev-server): the sign-in's cookie is the whole domain's, its callback NAME's alone.
    # The cookie keeps the name the server takes it out by before a demo would see it.
    env = {**os.environ, "SANDBOX_WEB_SUBDOMAINS": "1"}
    children = []
    # Told to go (INT, TERM): both go, and so does this, at once.
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(0))
    try:
        children.append(subprocess.Popen([str(HERE / "serve.sh"), "--port", upstream, "--bind", "127.0.0.1",
                                          "--allow-host", host], env=env))
        # The Host header passes through, so the server's Host and Origin checks see NAME.
        children.append(subprocess.Popen(["oauth2-proxy", "--provider=google", f"--email-domain={opts['domain']}",
                                          "--skip-provider-button", f"--cookie-domain=.{host}",
                                          f"--redirect-url=https://{host}/oauth2/callback",
                                          f"--http-address=0.0.0.0:{opts['port']}",
                                          f"--upstream=http://127.0.0.1:{upstream}/", *rest,
                                          "--cookie-name=_oauth2_proxy"], env=env))
        # Either one ending ends both, so a supervisor (systemd's Restart=) sees it and starts them
        # again. A system unit run as a user (User=) gets no systemd scope for its sessions: give it
        # KillMode=process, or a restart stops them.
        while True:
            pid, status = os.waitpid(-1, 0)
            if any(child.pid == pid for child in children):
                code = os.waitstatus_to_exitcode(status)
                return code if code >= 0 else 128 - code
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
