#!/usr/bin/env python3
"""The models Anthropic's API lists, for a role's model (agent.json "models"): run on the HOST by
the driver interface, with the project group's settings as their variables, it prints

    {"models": [{"id": "claude-opus-…", "name": "Claude Opus …"}, ...]}

or, where they cannot be listed, {"error": "why"}. They are asked with the credential the group's
runs use: the claude-token CLAUDE_AUTH names (the group's profile's), else your Claude login in
CLAUDE_HOME_DIR (~/.claude) while CLAUDE_HOME_MOUNT is on. Only Anthropic's /v1/models sees it;
nothing of it is printed.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes  # noqa: E402

# What Claude Code sends with an OAuth token (a login's, a claude-token's), which the API asks for.
OAUTH_BETA = "oauth-2025-04-20"
PAGES = 20
ON, OFF = ("1", "true", "yes", "on"), ("0", "false", "no", "off")  # agent.py's


def token(env: dict, core=None) -> str:
    """The credential the group's runs use. ValueError says why there is none."""
    if core is None:
        core = routes.load_core()
        core.AUTH_FILE = core.auth_file_in(env)
    credentials = routes.load_credentials()
    if env.get("CLAUDE_AUTH"):
        return credentials.Token({"credential": env["CLAUDE_AUTH"]}, core).token()
    mount = env.get("CLAUDE_HOME_MOUNT") or "1"  # read as agent.py's _home_mount reads it (WEB-188)
    if mount not in ON + OFF:
        raise ValueError(f"CLAUDE_HOME_MOUNT must be 0 or 1 (got: {mount})")
    if mount in ON:
        claude_dir = Path(env.get("CLAUDE_HOME_DIR") or Path(env.get("HOME") or Path.home()) / ".claude").expanduser()
        return credentials.Login({"credentials": str(claude_dir / ".credentials.json")}, core).token()
    raise ValueError("no credential to list them with: pick a claude-token as the OAuth token of the group's"
                     " profile, or switch Mount ~/.claude on and sign in to Claude on this machine")


def fetch(url: str, bearer: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {bearer}", "anthropic-version": "2023-06-01",
                                               "anthropic-beta": OAUTH_BETA, "Accept": "application/json",
                                               "User-Agent": routes.load_credentials().USER_AGENT})
    # The credential proxy's opener: a 3xx comes back as an HTTPError, its Location never asked (WEB-188).
    with routes.load_core()._open(req, timeout=routes.TIMEOUT) as resp:
        body = json.load(resp)
    if not isinstance(body, dict):
        raise ValueError(f"{url} answered no object")
    return body


def listed(bearer: str, get=fetch) -> list[dict]:
    """Every model the API lists, page after page: {id, name} each."""
    found, after = [], None
    for _ in range(PAGES):
        body = get(f"{routes.API}/v1/models?limit=1000" + (f"&after_id={urllib.parse.quote(after)}" if after else ""), bearer)
        rows = [m for m in body.get("data") or [] if isinstance(m, dict) and isinstance(m.get("id"), str)]
        found += [{"id": m["id"], "name": str(m.get("display_name") or m["id"])} for m in rows]
        if not body.get("has_more") or not rows:
            break
        after = body.get("last_id") or rows[-1]["id"]
    return found


def main(env=None, get=fetch) -> dict:
    env = dict(os.environ if env is None else env)
    try:
        return {"models": listed(token(env), get)}
    except Exception as e:  # noqa: BLE001 — said as it is: no credential, no answer, an error
        return {"error": f"could not list Anthropic's models: {e}"}


if __name__ == "__main__":
    print(json.dumps(main()))
