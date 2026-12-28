#!/usr/bin/env python3
"""The claude agent's routes through the core credential proxy, and the MCP servers its run is
configured with: run by agent.py on the HOST, it prints

    {"routes": [...], "mcpServers": {...}}

routes       for credential_proxy_serve: Anthropic's API, unless a plugin brings the credentials, and
             claude.ai's MCP proxy for the connectors allowed. Each names host/credentials.py, which
             the proxy loads: what authenticates them stays here.
mcpServers   what agent-init.sh writes into the run's ~/.claude.json: the connectors allowed alone, each
             pointed at its route's loopback port, with the session headers Claude Code sends its own
             (one id per start).

    routes.py --port N [--token NAME] [--provided] [--mcp JSON] [--token-fd FD]
    routes.py --suggest

Claude Code runs on the claude-token NAME, else on the login of the dashboard's sign-in, where the
agent service keeps one (AGS-08), else on what a plugin brings (--provided); with none of these it is
refused (SET-04).

--suggest, the server's (agent.json "suggest") for the settings form, prints what the "mcp" setting
may name instead: {"connectors": [...]}, or a message saying why they are not there.

--mcp is the claude agent's "mcp" setting (a role sets it per project group): {"connectors":
[claude.ai connector, by name or id, ...]}. Unset, or empty: none. A connector is looked up with the
login of the dashboard's sign-in; a claude-token cannot list them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The checkout's src/: common.host, and the credential proxy's core this loads (a script of its own).
sys.path.insert(0, str(HERE.parents[2] / "src"))
from common.host import Die, refuse  # noqa: E402
from interfaces.service.host.client import Error  # noqa: E402

PROVIDER = str(HERE / "credentials.py")
API = "https://api.anthropic.com"
MCP_PROXY = "https://mcp-proxy.anthropic.com"
CONNECTORS_BETA = "mcp-servers-2025-12-04"
TIMEOUT = 30
# What Claude Code sends its own claude.ai connectors with, the bearer aside: the proxy answers 400
# to a request without them. Both carry its session id.
SESSION_HEADERS = ("X-Mcp-Client-Session-Id", "X-Claude-Code-Session-Id")
# Anthropic's API as Claude Code calls it on ANTHROPIC_BASE_URL: its messages (and token counts), the
# models it may pick. Nothing else of the account the login is good for.
API_PATHS = ["/v1/messages", "/v1/models"]
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class Refused(Exception):
    """What is wrong with the setting, said as it is."""


def parse_mcp(text: str) -> list[str]:
    """The connectors the setting names, each once (AGT-86)."""
    if not text.strip():
        return []
    try:
        mcp = json.loads(text)
    except ValueError:
        raise Refused("the claude agent's mcp setting must be JSON: {\"connectors\": [...]}") from None
    if not isinstance(mcp, dict) or set(mcp) - {"connectors"}:
        raise Refused("the claude agent's mcp setting holds only connectors")
    names = mcp.get("connectors") or []
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        raise Refused("the claude agent's mcp.connectors must be a list of names")
    return list(dict.fromkeys(names))


def route(name: str, port: int, upstream: str, auth: dict, paths: list[str], **extra) -> dict:
    """A route of the agent's own: the sandbox's alone, streamed, never rewritten (a conversation
    that quotes a URL is not the proxy's to edit), and not in the agent's briefing."""
    return {"name": name, "port": port, "upstream": upstream, "containers": "sandbox", "allowPaths": paths,
            "auth": {"provider": PROVIDER, "options": auth}, "rewriteUrls": False, "stream": True,
            "brief": False, **extra}


def local(port: int, path: str = "") -> str:
    return f"http://127.0.0.1:{port}{path}"


def list_connectors(token: str) -> list[dict]:
    """Your claude.ai connectors, as Claude Code lists them."""
    found, page = [], None
    for _ in range(20):
        url = f"{API}/v1/mcp_servers?limit=1000" + (f"&page={urllib.parse.quote(page)}" if page else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "anthropic-version": "2023-06-01",
                                                   "anthropic-beta": CONNECTORS_BETA, "Accept": "application/json",
                                                   "User-Agent": load_credentials().USER_AGENT})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = json.load(resp)
        found += [c for c in body.get("data") or [] if isinstance(c, dict)]
        page = body.get("next_page")
        if not page:
            break
    return found


def connector_name(display: str) -> str:
    """The name the run's config gives a connector: claude.ai's, as Claude Code's tool names spell it."""
    return "claude_ai_" + (re.sub(r"[^A-Za-z0-9]+", "_", display).strip("_") or "connector")


def connectors(wanted: list[str], login, port: int) -> tuple[list[dict], dict]:
    if not wanted:
        return [], {}
    if login is None:
        raise Refused("claude.ai connectors need your Claude login, which a claude-token does not replace: sign in to Claude on the dashboard")
    try:
        listed = list_connectors(login.token())
    except Exception as e:
        raise Refused(f"could not list your claude.ai connectors: {e}") from None
    servers, paths = {}, []
    session = str(uuid.uuid4())
    for name in wanted:
        match = [c for c in listed if name in (c.get("id"), c.get("display_name"), c.get("name"))]
        if not match:
            names = sorted(str(c.get("display_name") or c.get("id")) for c in listed)
            raise Refused(f"no claude.ai connector '{name}' (yours: {', '.join(names) or 'none'})")
        found = match[0]
        if not isinstance(found.get("id"), str) or not ID.fullmatch(found["id"]):
            raise Refused(f"claude.ai connector '{name}' has no usable id")
        path = f"/v1/mcp/{found['id']}"
        if path in paths:  # by its name and by its id
            continue
        paths.append(path)
        called = connector_name(str(found.get("display_name") or found.get("name") or found["id"]))
        if called in servers:
            raise Refused(f"two of the claude.ai connectors that the claude agent's mcp setting names would both be called {called}: name one of them")
        servers[called] = \
            {"type": "http", "url": local(port, path), "headers": dict.fromkeys(SESSION_HEADERS, session)}
    return [route("claude-connectors", port, MCP_PROXY, {"source": "login"}, paths)], servers


def plan(args, core=None) -> dict:
    core, wanted = core or load_core(), parse_mcp(args.mcp or "")
    login, routes = None, []
    there = core.kept is not None and core.kept()["login"] is not None
    if there and (wanted or not args.token):  # one with no token in it stops the start (AGT-85)
        try:
            login = load_credentials().Login({}, core)
        except ValueError as e:
            raise Refused(str(e)) from None
    if args.token or login:
        auth = {"source": "token", "credential": args.token} if args.token else {"source": "login"}
        routes.append(route("anthropic", args.port, API, auth, API_PATHS, allowMethods=["GET", "POST"],
                            containerEnv={"ANTHROPIC_BASE_URL": local(args.port)},
                            credentialEnv=["CLAUDE_CODE_OAUTH_TOKEN"]))
    elif not args.provided:
        raise Refused("Claude Code needs credentials: sign in to Claude on the dashboard, or pick a claude-token authentication (from `claude setup-token`) as the OAuth token of the claude agent's profile")
    more, servers = connectors(wanted, login, args.port + 1)
    return {"routes": routes + more, "mcpServers": servers}


def suggest(core=None) -> dict:
    """What the "mcp" setting may name: your claude.ai connectors, by the name claude.ai shows; where they cannot be listed, why not."""
    try:
        login = load_credentials().Login({}, core or load_core())
        return {"connectors": sorted({str(c.get("display_name") or c.get("name") or c.get("id")) for c in list_connectors(login.token())})}
    except ValueError:
        return {"connectors": "no Claude login to list your connectors with: sign in to Claude on the dashboard"}
    except Exception as e:  # noqa: BLE001 — said as it is, like plan's
        return {"connectors": f"could not list your claude.ai connectors: {getattr(e, 'message', None) or e}"}


def load_module(path: Path, name: str):
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_core(token_fd: int | None = None):
    from interfaces.service.host import provider as core  # noqa: PLC0415 - what a credential proxy's provider is given
    core.for_a_hook(token_fd)
    return core


def load_credentials():
    return load_module(HERE / "credentials.py", "claude_credentials")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suggest", action="store_true", help="print what the mcp setting may name instead")
    ap.add_argument("--port", type=int, help="Anthropic's; the connectors' the next")
    ap.add_argument("--token", help="the claude-token authentication Claude Code runs with")
    ap.add_argument("--provided", action="store_true", help="a plugin brings Claude Code's credentials")
    ap.add_argument("--mcp", default="")
    ap.add_argument("--token-fd", type=int, help="the descriptor the run's agent's token is on, by which the login is asked for")
    args = ap.parse_args(argv)
    if args.suggest:
        print(json.dumps(suggest()))
        return 0
    if args.port is None:
        ap.error("--port is required")
    try:
        print(json.dumps(plan(args, load_core(args.token_fd)), separators=(",", ":")))
    except Refused as e:
        return refuse(Die(str(e)), "claude")
    except Error as e:
        return refuse(Die(e.message), "claude")
    return 0


if __name__ == "__main__":
    sys.exit(main())
