#!/usr/bin/env python3
"""The claude agent's routes through the core credential proxy, and the MCP servers its run is
configured with: run by agent.py on the HOST, it prints

    {"routes": [...], "mcpServers": {...}}

routes       for credential_proxy_serve: Anthropic's API (with --token or --login), claude.ai's MCP
             proxy for the connectors allowed, one per remote MCP server allowed. Each names
             host/credentials.py, which the proxy loads: what authenticates them stays here.
mcpServers   what agent-init.sh writes into the run's ~/.claude.json: the allowed ones alone, each
             remote one (a connector too) pointed at its route's loopback port; a connector with
             the session headers Claude Code sends its own (one id per start).

    routes.py --first-port N --dir ~/.claude --home ~ [--token NAME | --login] [--mcp JSON] [--token-fd FD]
    routes.py --suggest [--dir ~/.claude] [--home ~]

--suggest, the server's (agent.json "suggest") for the settings form, prints what the "mcp" setting
may name instead: {"connectors": [...], "servers": [...]}, either one a message saying why it is
not there. --dir defaults to CLAUDE_HOME_DIR, else ~/.claude; --home to ~.

--mcp is the claude agent's "mcp" setting (a role sets it per project group):
{"connectors": [claude.ai connector, by name or id, ...], "servers": [MCP server of your Claude
config, by name, ...]}. Unset, or empty: none. A connector is looked up with your Claude login in
--dir (`claude auth login`; a claude-token cannot list them); a server in your Claude config, the
.claude.json in --dir or else in --home, whose user-scope mcpServers `claude mcp add` writes. Of a run (--token-fd) both are the
agent service's to read (AGS-13): the run's code opens no file of yours.
"""
from __future__ import annotations

import argparse
import json
import os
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
    """What is wrong with the setting or your config, said as it is."""


def config_file(claude_dir: Path, home: Path, core) -> tuple[Path, dict]:
    """Your Claude config and what it holds: in the config directory when it has one, else ~/.claude.json."""
    credentials = load_credentials()
    path = claude_dir / ".claude.json"
    text, _ = credentials.read(core, str(path))
    if text is None:
        path = home / ".claude.json"
        text, _ = credentials.read(core, str(path))
    return path, credentials.parsed(text)


def parse_mcp(text: str) -> tuple[list[str], list[str]]:
    if not text.strip():
        return [], []
    try:
        mcp = json.loads(text)
    except ValueError:
        raise Refused("the claude agent's mcp setting must be JSON: {\"connectors\": [...], \"servers\": [...]}") from None
    if not isinstance(mcp, dict) or set(mcp) - {"connectors", "servers"}:
        raise Refused("the claude agent's mcp setting holds only connectors and servers")
    out = []
    for key in ("connectors", "servers"):
        names = mcp.get(key) or []
        if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
            raise Refused(f"the claude agent's mcp.{key} must be a list of names")
        out.append(list(dict.fromkeys(names)))
    return out[0], out[1]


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


def connectors(wanted: list[str], login, port: int, credentials: str) -> tuple[list[dict], dict]:
    if not wanted:
        return [], {}
    if login is None:
        raise Refused(f"connectors need your Claude login in {credentials} (`claude auth login`) to be listed")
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
        paths.append(path)
        servers[connector_name(str(found.get("display_name") or found.get("name") or found["id"]))] = \
            {"type": "http", "url": local(port, path), "headers": dict.fromkeys(SESSION_HEADERS, session)}
    return [route("claude-connectors", port, MCP_PROXY, {"source": "login", "credentials": credentials}, paths)], servers


def configured_servers(config: dict) -> dict:
    """The MCP servers of your Claude config, by name: {} without any."""
    configured = config.get("mcpServers") or {}
    return configured if isinstance(configured, dict) else {}


def servers(wanted: list[str], claude_dir: Path, home: Path, credentials: str, port: int, core) -> tuple[list[dict], dict]:
    if not wanted:
        return [], {}
    config, held = config_file(claude_dir, home, core)
    configured = configured_servers(held)
    routes, out = [], {}
    for name in wanted:
        found = configured.get(name)
        if not isinstance(found, dict):
            raise Refused(f"no MCP server '{name}' in {config} (there: {', '.join(sorted(configured)) or 'none'})")
        kind = found.get("type") or ("stdio" if "command" in found else "")
        if kind == "stdio":
            # It runs in the container, as configured: what its env holds, the agent has.
            out[name] = {k: v for k, v in found.items() if k in ("type", "command", "args", "env")}
            continue
        url = found.get("url")
        parts = urllib.parse.urlsplit(url) if isinstance(url, str) else None
        if kind not in ("http", "sse") or parts is None or parts.scheme not in ("http", "https") or not parts.netloc:
            raise Refused(f"MCP server '{name}' in {config} is neither stdio nor an http or sse server with a URL")
        # An http server is its path; an sse one names the path it takes messages on itself.
        allowed = [parts.path or "/"] if kind == "http" else ["/"]
        name_ok = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-.") or "server"
        routes.append(route(f"mcp-{name_ok}", port, f"{parts.scheme}://{parts.netloc}",
                            {"source": "mcp", "credentials": credentials, "config": str(config), "server": name,
                             "url": url}, allowed))
        out[name] = {"type": kind, "url": local(port, urllib.parse.urlunsplit(("", "", parts.path, parts.query, "")))}
        port += 1
    return routes, out


def plan(args, core=None) -> dict:
    claude_dir, home = Path(args.dir).expanduser(), Path(args.home).expanduser()
    credentials = str(claude_dir / ".credentials.json")
    wanted_connectors, wanted_servers = parse_mcp(args.mcp or "")
    routes, mcp = [], {}
    login, core = None, core or load_core()
    if wanted_connectors:
        try:
            login = load_credentials().Login({"credentials": credentials}, core)
        except ValueError:
            login = None
    if args.token or args.login:
        auth = {"source": "token", "credential": args.token} if args.token \
            else {"source": "login", "credentials": credentials}
        routes.append(route("anthropic", args.first_port, API, auth, API_PATHS, allowMethods=["GET", "POST"],
                            containerEnv={"ANTHROPIC_BASE_URL": local(args.first_port)},
                            credentialEnv=["CLAUDE_CODE_OAUTH_TOKEN"]))
    more, found = connectors(wanted_connectors, login, args.first_port + 1, credentials)
    routes += more
    mcp.update(found)
    more, found = servers(wanted_servers, claude_dir, home, credentials, args.first_port + 2, core)
    routes += more
    clash = set(mcp) & set(found)
    if clash:
        raise Refused(f"a connector and an MCP server are both called {', '.join(sorted(clash))}")
    mcp.update(found)
    return {"routes": routes, "mcpServers": mcp}


def suggest(claude_dir: Path, home: Path, core=None) -> dict:
    """What the "mcp" setting may name: your claude.ai connectors, by the name claude.ai shows, and
    your Claude config's MCP servers; for either that cannot be listed, why not."""
    out, core = {}, core or load_core()
    credentials = str(claude_dir / ".credentials.json")
    try:
        login = load_credentials().Login({"credentials": credentials}, core)
        out["connectors"] = sorted({str(c.get("display_name") or c.get("name") or c.get("id"))
                                    for c in list_connectors(login.token())})
    except ValueError:
        out["connectors"] = (f"no Claude login in {credentials} to list your connectors with: sign in to Claude "
                             "on this machine (`claude auth login`, or the dashboard's Sign in)")
    except Exception as e:  # noqa: BLE001 — said as it is, like plan's
        out["connectors"] = f"could not list your claude.ai connectors: {e}"
    out["servers"] = sorted(configured_servers(config_file(claude_dir, home, core)[1]))
    return out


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
    ap.add_argument("--first-port", type=int, help="Anthropic's; the connectors' the next, the servers' after")
    ap.add_argument("--dir", default=os.environ.get("CLAUDE_HOME_DIR") or "~/.claude", help="your Claude config directory")
    ap.add_argument("--home", default="~")
    who = ap.add_mutually_exclusive_group()
    who.add_argument("--token", help="the claude-token authentication Claude Code runs with")
    who.add_argument("--login", action="store_true", help="Claude Code runs with your login in --dir")
    ap.add_argument("--mcp", default="")
    ap.add_argument("--token-fd", type=int, help="the descriptor the run's agent's token is on, by which your login and config are asked for")
    args = ap.parse_args(argv)
    if args.suggest:
        print(json.dumps(suggest(Path(args.dir).expanduser(), Path(args.home).expanduser())))
        return 0
    if args.first_port is None:
        ap.error("--first-port is required")
    try:
        print(json.dumps(plan(args, load_core(args.token_fd)), separators=(",", ":")))
    except Refused as e:
        return refuse(Die(str(e)), "claude")
    except Error as e:
        return refuse(Die(e.message), "claude")
    return 0


if __name__ == "__main__":
    sys.exit(main())
