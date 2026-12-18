"""What authenticates Copilot CLI's requests, for the core credential proxy
(src/services/credproxy/host/proxy.py): a provider, loaded by the proxy on the HOST, so no GitHub token
of yours enters the container. host/routes.py names it in Copilot's routes:

    {"provider": ".../agents/copilot/host/credentials.py", "options": {"source": …}}

source "token"   a copilot-token authentication, by name (`credential`): a fine-grained PAT with
                 "Copilot Requests", or a Copilot/gh OAuth token; read from your authentications on
                 every request.
source "login"   the login `copilot login` keeps in its config.json (`config`, ~/.copilot/config.json):
                 the token of the last account logged in, which Copilot CLI writes there when it
                 stores tokens as plain text (no system keychain, or `storeTokenPlaintext`). Read on
                 every request, so a new `copilot login` takes effect at once.

Either is sent as Copilot CLI sends it, `Authorization: Bearer <token>`, to GitHub's
/copilot_internal API and to the Copilot API alike.
"""
from __future__ import annotations

import json
import re

# Where Copilot CLI keeps plain-text tokens, by "<host>:<login>": the current spelling and the older.
TOKEN_KEYS = ("copilotTokens", "copilot_tokens")
USER_KEYS = ("lastLoggedInUser", "last_logged_in_user")


def read_config(path: str) -> dict:
    """config.json as Copilot CLI reads it: JSON, maybe with // comment lines. {} without one."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return {}
    for attempt in (text, re.sub(r"(?m)^\s*//.*$", "", text)):
        try:
            data = json.loads(attempt)
        except ValueError:
            continue
        return data if isinstance(data, dict) else {}
    return {}


def login_token(config: dict) -> str | None:
    """The token of the last account logged in, else the only one there is."""
    tokens = {}
    for key in TOKEN_KEYS:
        found = config.get(key)
        if isinstance(found, dict):
            tokens.update({k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str) and v})
    user = next((config[k] for k in USER_KEYS if isinstance(config.get(k), dict)), None)
    if user and isinstance(user.get("host"), str) and isinstance(user.get("login"), str):
        token = tokens.get(f"{user['host']}:{user['login']}")
        if token:
            return token
    values = set(tokens.values())
    return values.pop() if len(values) == 1 else None


class Token:
    """A copilot-token authentication, by name."""

    def __init__(self, options: dict, core):
        self.core = core
        self.name = options.get("credential")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("source token names a copilot-token authentication (credential)")
        self.token()  # a missing or wrong entry stops the start, not the agent's first request

    def token(self) -> str:
        return str(self.core.credential(self.name, ("copilot-token",), {"copilot-token": ["token"]})["token"])

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def reuse(self) -> dict:
        """The credential proxy reuses it (CPX-03) until your authentications file changes."""
        return {"seconds": 300, "files": [self.core.AUTH_FILE] if self.core.AUTH_FILE else []}


class Login:
    """The login of your Copilot CLI, from its config.json."""

    def __init__(self, options: dict, core):
        self.core = core
        self.path = options.get("config")
        if not isinstance(self.path, str) or not self.path:
            raise ValueError("source login names your Copilot CLI config.json (config)")
        if login_token(read_config(self.path)) is None:
            raise ValueError(f"there is no Copilot login stored as plain text in {self.path}: sign in with "
                             "`copilot login` on this machine (with \"storeTokenPlaintext\": true in that file "
                             "where a system keychain would take it), or pick a copilot-token authentication "
                             "as the copilot agent's GitHub token")

    def token(self) -> str:
        token = login_token(read_config(self.path))
        if token is None:
            raise RuntimeError(f"the Copilot login in {self.path} is gone")
        return token

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def reuse(self) -> dict:
        """The credential proxy reuses it (CPX-03) until the config file changes (a new login)."""
        return {"seconds": 300, "files": [self.path]}


SOURCES = {"token": Token, "login": Login}


def provider(options: dict, core):
    source = options.get("source")
    if source not in SOURCES:
        raise ValueError(f"options.source is one of {', '.join(SOURCES)}, not {source!r}")
    return SOURCES[source](options, core)
