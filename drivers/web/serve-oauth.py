#!/usr/bin/env python3
"""The web UI behind oauth2-proxy (https://oauth2-proxy.github.io): Google sign-in, one email domain only.

    serve-oauth.py --host NAME [--port 4180] [--domain levatioai.com] [--tls-cert FILE --tls-key FILE]
                   [-- oauth2-proxy flag...]

NAME is the name the page is opened by (the OAuth client's redirect URI is https://NAME/oauth2/callback),
and *.NAME must reach the proxy too (DNS and the TLS certificate): the sessions' demo servers.
oauth2-proxy reads its secrets from the environment: OAUTH2_PROXY_CLIENT_ID, OAUTH2_PROXY_CLIENT_SECRET,
OAUTH2_PROXY_COOKIE_SECRET. Only the flags of ALLOWED go on to it, after -- or as their OAUTH2_PROXY_<FLAG>
variables (SEC-77): anything else is refused. With --tls-cert and --tls-key it serves HTTPS alone (WEB-276).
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

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))  # the driver interface: what it says with
from interfaces.driver.host import Die, refuse, say  # noqa: E402

HERE = Path(__file__).resolve().parent
SECRETS = ("OAUTH2_PROXY_CLIENT_ID", "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET")
# What may go on to oauth2-proxy (SEC-77), an allowlist: `--NAME=VALUE` of these, `--NAME` alone of
# the switches, and each one's variable. Nothing here changes who may sign in, or where.
SWITCHES = ("reverse-proxy", "request-logging", "auth-logging", "standard-logging", "silence-ping-logging")
ALLOWED = ("cookie-expire", "cookie-refresh", "prompt", "banner", "footer") + SWITCHES


def variable(flag: str) -> str:
    return "OAUTH2_PROXY_" + flag.upper().replace("-", "_")


def usage(message: str) -> int:
    say(f"serve-oauth.py: {message}", file=sys.stderr)
    return 2


def parse(argv: list[str]):
    """{host, port, domain, tls-cert, tls-key} and oauth2-proxy's own flags (those after --); a str: what is wrong."""
    opts, rest = {"host": "", "port": "4180", "domain": "levatioai.com", "tls-cert": "", "tls-key": ""}, []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            rest = argv[i + 1:]
            break
        if arg in ("--host", "--port", "--domain", "--tls-cert", "--tls-key"):
            if i + 1 >= len(argv):
                return f"{arg} needs a value"
            opts[arg[2:]] = argv[i + 1]
            i += 2
            continue
        return f"unknown argument {arg} (oauth2-proxy's own flags go after --)"
    if not opts["host"]:
        return "--host NAME is required"
    if bool(opts["tls-cert"]) != bool(opts["tls-key"]):
        return "--tls-cert FILE and --tls-key FILE go together: give both or neither"
    return opts, rest


def refused(rest: list[str], environ) -> str:
    """The first of oauth2-proxy's flags after -- or of its variables that SEC-77 does not allow; "" if none."""
    for arg in rest:
        name, eq, _ = arg.partition("=")
        flag = name[2:] if name.startswith("--") else ""
        if not (flag in ALLOWED and eq or flag in SWITCHES and not eq):
            return name or arg
    allowed = {*SECRETS, *map(variable, ALLOWED)}
    return next((name for name in environ if name.startswith("OAUTH2_PROXY_") and name not in allowed), "")


def main(argv: list[str]) -> int:
    parsed = parse(argv)
    if isinstance(parsed, str):
        return usage(parsed)
    opts, rest = parsed
    bad = refused(rest, os.environ)
    if bad:
        return usage(f"{bad} is not let through to oauth2-proxy: only --NAME=VALUE of {', '.join(ALLOWED)}, "
                     f"--NAME alone of the last five, and their OAUTH2_PROXY_NAME variables are (SEC-77)")
    if not shutil.which("oauth2-proxy"):
        return refuse(Die("oauth2-proxy is required: https://github.com/oauth2-proxy/oauth2-proxy/releases"), "serve-oauth.py")
    for name in SECRETS:
        if not os.environ.get(name):
            return usage(f"{name} is not set")
    host, upstream = opts["host"], os.environ.get("SANDBOX_WEB_UPSTREAM_PORT") or "8786"

    # The sessions' demo servers are subdomains of NAME, <RUN_ID>-<port>.NAME, which the server relays
    # to them (plugins/dev-server): the sign-in's cookie is the whole domain's, its callback NAME's alone.
    # The cookie keeps the name the server takes it out by before a demo would see it.
    env = {**os.environ, "SANDBOX_WEB_SUBDOMAINS": "1"}
    # HTTPS alone with the certificate given (WEB-276): no plain-HTTP listener beside it.
    listen = ([f"--https-address=0.0.0.0:{opts['port']}", f"--tls-cert-file={opts['tls-cert']}",
               f"--tls-key-file={opts['tls-key']}", "--http-address="] if opts["tls-cert"]
              else [f"--http-address=0.0.0.0:{opts['port']}"])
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
                                          *listen,
                                          f"--upstream=http://127.0.0.1:{upstream}/",
                                          # Longer than the server waits for a plugin server's first start (WEB-300).
                                          "--upstream-timeout=200s", *rest,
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
