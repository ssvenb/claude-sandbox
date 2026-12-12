"""What authenticates Claude Code's requests, for the core credential proxy (src/services/credproxy/host/proxy.py):
a provider, loaded by the proxy on the HOST, so no login, token or MCP server's OAuth token of yours
enters the container. agent.py declares the routes (host/routes.py) that name it:

    {"provider": ".../agents/claude/host/credentials.py", "options": {"source": …}}

source "token"   a claude-token authentication (`claude setup-token`), by name (`credential`):
                 sent as it is, read from your authentications on every request.
source "login"   your Claude login, the `claudeAiOauth` of `credentials` (~/.claude/.credentials.json):
                 its access token, refreshed HERE, under a lock on its directory, when it is about to
                 lapse, and written back, so your own Claude Code on this machine goes on with it.
source "mcp"     a remote MCP server of your Claude config (`config`, ~/.claude.json, its
                 mcpServers[`server`] at `url`): the headers configured for it, and the access token
                 your Claude Code keeps for it in `credentials` (`mcpOAuth`), refreshed here once it
                 lapsed, where its authorization server says how.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import threading
import time
import urllib.parse
import urllib.request

# Claude Code's own: where its logins are refreshed, and as whom.
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
SCOPES = ["user:profile", "user:inference", "user:sessions:claude_code", "user:mcp_servers", "user:file_upload"]
# Renewed this long before it lapses, so a request in flight never rides an expiring token.
MARGIN = 300


def read_json(path: str) -> dict:
    """The file's JSON object, {} when there is none or it is not one."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: str, data: dict) -> None:
    """Replaced at once, readable by you alone, as Claude Code keeps it."""
    tmp = f"{path}.sandbox.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp)
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)


@contextlib.contextmanager
def locked(path: str):
    """The file's directory locked (flock): one refresh at a time among the proxies of this machine.
    The directory, not the file, which a refresh replaces."""
    fd = os.open(os.path.dirname(os.path.abspath(path)) or ".", os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def post(url: str, data: bytes, content_type: str, timeout: float) -> dict:
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": content_type, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.load(resp)
    if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
        raise ValueError(f"{url} answered without an access token")
    return body


def fresh(entry: dict, now: float) -> bool:
    expires = entry.get("expiresAt")
    if not isinstance(expires, (int, float)) or isinstance(expires, bool):
        return True  # it does not say: as good as Claude Code takes it to be
    return expires / 1000 - MARGIN > now


class Token:
    """A claude-token authentication, by name."""

    def __init__(self, options: dict, core):
        self.core = core
        self.name = options.get("credential")
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("source token names a claude-token authentication (credential)")
        self.token()  # a missing or wrong entry stops the start, not the agent's first request

    def token(self) -> str:
        entry = self.core.credential(self.name, ("claude-token",), {"claude-token": ["token"]})
        return str(entry["token"])

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}


class Login:
    """Your Claude login, refreshed here."""

    def __init__(self, options: dict, core):
        self.core = core
        self.path = options.get("credentials")
        if not isinstance(self.path, str) or not self.path:
            raise ValueError("source login names your Claude credentials file (credentials)")
        self._lock = threading.Lock()
        if self.login(read_json(self.path)) is None:
            raise ValueError(f"there is no Claude login in {self.path}: sign in to Claude on this machine "
                             "(`claude auth login`, or the dashboard's Sign in), or pick a claude-token "
                             "authentication as the claude agent's OAuth token")

    @staticmethod
    def login(data: dict) -> dict | None:
        found = data.get("claudeAiOauth")
        if isinstance(found, dict) and isinstance(found.get("accessToken"), str) \
                and isinstance(found.get("refreshToken"), str):
            return found
        return None

    def token(self) -> str:
        login = self.login(read_json(self.path))
        if login is None:
            raise RuntimeError(f"the Claude login in {self.path} is gone")
        if fresh(login, time.time()):
            return login["accessToken"]
        with self._lock, locked(self.path):
            # Another proxy, or your own Claude Code, may have refreshed it while this one waited.
            data = read_json(self.path)
            login = self.login(data)
            if login is None:
                raise RuntimeError(f"the Claude login in {self.path} is gone")
            if fresh(login, time.time()):
                return login["accessToken"]
            scopes = login.get("scopes") if isinstance(login.get("scopes"), list) and login.get("scopes") else SCOPES
            body = post(TOKEN_URL, json.dumps({"grant_type": "refresh_token", "refresh_token": login["refreshToken"],
                                               "client_id": CLIENT_ID, "scope": " ".join(scopes)}).encode(),
                        "application/json", self.core.TIMEOUT)
            login = {**login, "accessToken": body["access_token"],
                     "refreshToken": body.get("refresh_token") or login["refreshToken"],
                     "expiresAt": int((time.time() + int(body.get("expires_in", 3600))) * 1000)}
            if isinstance(body.get("scope"), str) and body["scope"]:
                login["scopes"] = body["scope"].split()
            write_json(self.path, {**read_json(self.path), "claudeAiOauth": login})
            self.core.log(f"refreshed the Claude login in {self.path}")
            return login["accessToken"]

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}


def metadata_url(issuer: str) -> str:
    """RFC 8414: the authorization server's metadata, the well-known part before the issuer's path."""
    parts = urllib.parse.urlsplit(issuer)
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}/.well-known/oauth-authorization-server{path}"


class McpServer:
    """A remote MCP server of your Claude config: its headers and its OAuth token."""

    def __init__(self, options: dict, core):
        self.core = core
        self.credentials, self.config = options.get("credentials"), options.get("config")
        self.server, self.url = options.get("server"), options.get("url")
        if not all(isinstance(v, str) and v for v in (self.credentials, self.config, self.server, self.url)):
            raise ValueError("source mcp names the credentials, the config, the server and its url")
        self._lock = threading.Lock()

    def configured(self) -> dict:
        """The headers your config gives the server, while it is still the server at that url."""
        servers = read_json(self.config).get("mcpServers")
        found = servers.get(self.server) if isinstance(servers, dict) else None
        if not isinstance(found, dict) or found.get("url") != self.url:
            raise RuntimeError(f"MCP server '{self.server}' at {self.url} is gone from {self.config}")
        headers = found.get("headers")
        return {str(k): str(v) for k, v in headers.items()} if isinstance(headers, dict) else {}

    def entry(self, data: dict) -> tuple[str, dict] | None:
        """Its mcpOAuth entry: the one Claude Code keeps for this server name at this url."""
        tokens = data.get("mcpOAuth")
        if not isinstance(tokens, dict):
            return None
        for key, found in tokens.items():
            if isinstance(found, dict) and found.get("serverName") == self.server \
                    and found.get("serverUrl") == self.url and isinstance(found.get("accessToken"), str):
                return key, found
        return None

    def token(self) -> str | None:
        found = self.entry(read_json(self.credentials))
        if found is None:
            return None
        if fresh(found[1], time.time()) or not isinstance(found[1].get("refreshToken"), str):
            return found[1]["accessToken"]
        with self._lock, locked(self.credentials):
            data = read_json(self.credentials)
            found = self.entry(data)
            if found is None:
                return None
            key, entry = found
            if fresh(entry, time.time()):
                return entry["accessToken"]
            try:
                entry = self.refresh(entry)
            except Exception as e:  # the upstream answers the stale one with a 401, which says enough
                self.core.log(f"MCP server '{self.server}': could not refresh its token: {e}")
                return entry["accessToken"]
            data = read_json(self.credentials)
            tokens = data.get("mcpOAuth") if isinstance(data.get("mcpOAuth"), dict) else {}
            write_json(self.credentials, {**data, "mcpOAuth": {**tokens, key: entry}})
            self.core.log(f"refreshed the token of MCP server '{self.server}'")
            return entry["accessToken"]

    def refresh(self, entry: dict) -> dict:
        state = entry.get("discoveryState") if isinstance(entry.get("discoveryState"), dict) else {}
        issuer = state.get("authorizationServerUrl") or self.url
        with urllib.request.urlopen(metadata_url(issuer), timeout=self.core.TIMEOUT) as resp:
            endpoint = json.load(resp).get("token_endpoint")
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError(f"{issuer} names no https token endpoint")
        form = {"grant_type": "refresh_token", "refresh_token": entry["refreshToken"]}
        for field, key in (("clientId", "client_id"), ("clientSecret", "client_secret")):
            if isinstance(entry.get(field), str):
                form[key] = entry[field]
        body = post(endpoint, urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded",
                    self.core.TIMEOUT)
        return {**entry, "accessToken": body["access_token"],
                "refreshToken": body.get("refresh_token") or entry["refreshToken"],
                "expiresAt": int((time.time() + int(body.get("expires_in", 3600))) * 1000)}

    def headers(self) -> dict:
        headers = self.configured()
        token = self.token()
        if token is not None:
            headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
            headers["Authorization"] = f"Bearer {token}"
        return headers


SOURCES = {"token": Token, "login": Login, "mcp": McpServer}


def provider(options: dict, core):
    source = options.get("source")
    if source not in SOURCES:
        raise ValueError(f"options.source is one of {', '.join(SOURCES)}, not {source!r}")
    return SOURCES[source](options, core)
