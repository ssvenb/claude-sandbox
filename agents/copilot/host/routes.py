#!/usr/bin/env python3
"""The copilot agent's routes through the core credential proxy: run by agent.py on the HOST, it
prints the JSON array credential_proxy_serve takes.

    routes.py --port N [--token NAME] [--provided] [--token-fd FD]

Copilot runs on the copilot-token NAME, else on the login of the dashboard's sign-in, where the agent
service keeps one (AGS-08), else on what a plugin brings (--provided): no route then. With none of
these it is refused (SET-10).

github        GitHub's API, its /copilot_internal endpoints alone (the account, its Copilot plan and
              endpoints, managed settings), at port N: COPILOT_DEBUG_GITHUB_API_URL in the container.
copilot-api   the Copilot API (models, chat, its GitHub MCP server), at port N+1: COPILOT_API_URL.
              Its upstream is the one GitHub names for the account (/copilot_internal/user's
              endpoints.api), asked here with the token; https://api.githubcopilot.com when it
              cannot be.

Both add the token (host/credentials.py) outside the container; the container's COPILOT_GITHUB_TOKEN is
the placeholder. Copilot CLI sends every request of either to those two URLs (checked with 1.0.120).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The checkout's src/: common.host, and the credential proxy's core this loads (a script of its own).
sys.path.insert(0, str(HERE.parents[2] / "src"))
from common.host import Die, refuse, warn  # noqa: E402
from interfaces.service.host.client import Error  # noqa: E402

PROVIDER = str(HERE / "credentials.py")
GITHUB_API = "https://api.github.com"
DEFAULT_CAPI = "https://api.githubcopilot.com"
TIMEOUT = 20


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_core(token_fd: int | None = None):
    from interfaces.service.host import provider as core  # noqa: PLC0415 - what a credential proxy's provider is given
    core.for_a_hook(token_fd)
    return core


def copilot_api(token: str) -> str:
    """The Copilot API GitHub names for the account, else the default one."""
    req = urllib.request.Request(f"{GITHUB_API}/copilot_internal/user",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            url = (json.load(resp).get("endpoints") or {}).get("api")
    except Exception as e:  # offline, a token GitHub refuses: the proxy says so on the first request
        warn("copilot", f"could not ask GitHub for the account's Copilot API ({e}); using {DEFAULT_CAPI}")
        return DEFAULT_CAPI
    parts = urllib.parse.urlsplit(url) if isinstance(url, str) else None
    # Only a Copilot API of GitHub's gets the token.
    if parts is None or parts.scheme != "https" or not parts.netloc.endswith(".githubcopilot.com"):
        return DEFAULT_CAPI
    return f"https://{parts.netloc}"


def route(name: str, port: int, upstream: str, auth: dict, **extra) -> dict:
    """A route of the agent's own: the sandbox's alone, streamed, never rewritten, not in its briefing."""
    return {"name": name, "port": port, "upstream": upstream, "containers": "sandbox",
            "auth": {"provider": PROVIDER, "options": auth}, "rewriteUrls": False, "stream": True,
            "brief": False, **extra}


def plan(port: int, auth: dict, token: str) -> list[dict]:
    local = "http://127.0.0.1:{}"
    return [
        route("github-api", port, GITHUB_API, auth, allowPaths=["/copilot_internal/"], allowMethods=["GET", "POST"],
              containerEnv={"COPILOT_DEBUG_GITHUB_API_URL": local.format(port)},
              credentialEnv=["COPILOT_GITHUB_TOKEN"]),
        route("copilot-api", port + 1, copilot_api(token), auth,
              containerEnv={"COPILOT_API_URL": local.format(port + 1)}),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token", help="the copilot-token authentication Copilot runs with")
    ap.add_argument("--provided", action="store_true", help="a plugin brings Copilot's credentials")
    ap.add_argument("--token-fd", type=int, help="the descriptor the run's agent's token is on, by which the login is asked for")
    args = ap.parse_args(argv)
    auth = {"source": "token", "credential": args.token} if args.token else {"source": "login"}
    try:
        core = load_core(args.token_fd)
        if not args.token and args.provided and (core.kept is None or core.kept()["login"] is None):
            print("[]")
            return 0
        token = load_module(HERE / "credentials.py", "copilot_credentials").provider(auth, core).token()
    except ValueError as e:
        return refuse(Die(str(e)), "copilot")
    except Error as e:
        return refuse(Die(e.message), "copilot")
    print(json.dumps(plan(args.port, auth, token), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
