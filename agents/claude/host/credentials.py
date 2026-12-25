"""What authenticates Claude Code's requests, for the core credential proxy (src/services/credproxy/host/proxy.py):
a provider, loaded by the proxy on the HOST, so no login, token or MCP server's OAuth token of yours
enters the container. agent.py declares the routes (host/routes.py) that name it:

    {"provider": ".../agents/claude/host/credentials.py", "options": {"source": …}}

source "token"   a claude-token authentication (`claude setup-token`), by name (`credential`):
                 sent as it is, as your authentications have it at each request (the proxy hands it over).
source "login"   your Claude login, the `claudeAiOauth` of `credentials` (~/.claude/.credentials.json):
                 its access token, refreshed HERE when it is about to lapse, while the agent service has the
                 lock on the file's directory for this (core.login: AGS-13), and written back by it (AGS-08, AGS-09; this
                 opens no file itself), so your own Claude Code on this machine goes on with it.
                 Where there is no agent service to ask (the models list, the settings
                 form's suggestions: jobs of your own executor, which read the file), it is not refreshed, but used until it lapses: a
                 refresh there would lose the refresh token the server rotates.
source "mcp"     a remote MCP server of your Claude config (`config`, ~/.claude.json, its
                 mcpServers[`server`] at `url`): the headers configured for it, and the access token
                 your Claude Code keeps for it in `credentials` (`mcpOAuth`), refreshed here once it
                 lapsed, where its authorization server says how (written back as a login is).

The proxy runs it as a job of the run's (CPX-03), each answer's headers reused for what `reuse()`
says: until the token lapses, or a file it read changes (a new sign-in: AGT-13).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

# Claude Code's own: where its logins are refreshed, and as whom.
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
SCOPES = ["user:profile", "user:inference", "user:sessions:claude_code", "user:mcp_servers", "user:file_upload"]
# What every request of the claude agent's host side goes out as (AGT-90): Claude Code's own, one fixed
# version; Cloudflare refuses urllib's default (403, error 1010).
USER_AGENT = "claude-cli/2.1.351 (external, cli)"
# What a provider's job fails with where the login cannot be refreshed or read (AGT-91, CPX-06).
SIGN_IN_AGAIN = ("The Claude login could not be refreshed: sign in to Claude again, on the dashboard or on "
                 "this machine (`claude auth login`)")
# Renewed this long before it lapses, so a request in flight never rides an expiring token.
MARGIN = 300


def parsed(text: str | None) -> dict:
    """The JSON object a file holds, {} when there is none or it is not one."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def read(core, path: str) -> tuple[str | None, object]:
    """What a file of yours holds (None: there is none) and its version: of a run, whose code opens none, by the agent service (core.login),
    under its lock; else read here."""
    if through_the_service(core):
        with core.login(path) as held:
            return held.text, held.version
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read(), None
    except (OSError, ValueError):
        return None, None


def through_the_service(core) -> bool:
    """Whether the login file is the agent service's to read, lock and write here: in a run (AGS-13), and nowhere else."""
    return callable(getattr(core, "login", None))


def write_back(core, held, key: str, value: dict, entry: str | None) -> None:
    """What was refreshed, written into the login file under the lock `held` (AGS-08, AGS-13); where it cannot be, said, and the token used all the same."""
    try:
        held.put(key, value, entry)
    except Exception as e:  # noqa: BLE001 - the request goes on with the new token
        core.log(f"could not write the refreshed login back to {held.path}: {getattr(e, 'message', None) or e}")


def left(entry: dict, now: float) -> float | None:
    """Seconds until the entry's token is to be renewed (its MARGIN before it lapses), None where it
    does not say."""
    expires = entry.get("expiresAt")
    if not isinstance(expires, (int, float)) or isinstance(expires, bool):
        return None
    return max(expires / 1000 - MARGIN - now, 0)


def post(url: str, data: bytes, content_type: str, timeout: float) -> dict:
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": content_type, "Accept": "application/json",
                                          "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.load(resp)
    if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
        raise ValueError(f"{url} answered without an access token")
    return body


def lapsed(entry: dict, now: float) -> bool:
    expires = entry.get("expiresAt")
    return isinstance(expires, (int, float)) and not isinstance(expires, bool) and expires / 1000 <= now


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

    def reuse(self) -> dict:
        return {"seconds": 300}  # and only while the proxy finds the authentication as it was


class Login:
    """Your Claude login, refreshed here."""

    def __init__(self, options: dict, core):
        self.core = core
        self.path = options.get("credentials")
        if not isinstance(self.path, str) or not self.path:
            raise ValueError("source login names your Claude credentials file (credentials)")
        self._lock = threading.Lock()
        text, self.version = read(core, self.path)
        self.used = self.login(parsed(text))  # the login whose token was last sent, or is to be
        if self.used is None:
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
        if fresh(self.used, time.time()):
            return self.used["accessToken"]
        if not through_the_service(self.core):
            # No agent service to write a refreshed login back through (the models list, the settings
            # form's suggestions): not refreshed here, or the refresh token the server
            # rotates would be lost to your own Claude Code (AGT-12). The token, while it has not lapsed.
            return self.unrefreshed("a run's credential proxy, or Claude Code on this machine, refreshes it")
        with self._lock, self.core.login(self.path) as held:
            # Another provider, or your own Claude Code, may have refreshed it meanwhile.
            login, self.version = self.login(parsed(held.text)), held.version
            if login is None:
                raise RuntimeError(f"the Claude login in {self.path} is gone")
            self.used = login
            if fresh(login, time.time()):
                return login["accessToken"]
            if held.fixed:  # refreshed, it could not be kept: the refresh token the server rotates would be lost
                return self.unrefreshed(f"it is not refreshed, since {held.fixed}")
            scopes = login.get("scopes") if isinstance(login.get("scopes"), list) and login.get("scopes") else SCOPES
            body = post(TOKEN_URL, json.dumps({"grant_type": "refresh_token", "refresh_token": login["refreshToken"],
                                               "client_id": CLIENT_ID, "scope": " ".join(scopes)}).encode(),
                        "application/json", self.core.TIMEOUT)
            login = {**login, "accessToken": body["access_token"],
                     "refreshToken": body.get("refresh_token") or login["refreshToken"],
                     "expiresAt": int((time.time() + int(body.get("expires_in", 3600))) * 1000)}
            if isinstance(body.get("scope"), str) and body["scope"]:
                login["scopes"] = body["scope"].split()
            write_back(self.core, held, "claudeAiOauth", login, None)
            self.version = held.version
            self.core.log(f"refreshed the Claude login in {self.path}")
            self.used = login
            return login["accessToken"]

    def unrefreshed(self, why: str) -> str:
        """The token there is, while it has not lapsed."""
        if lapsed(self.used, time.time()):
            raise RuntimeError(f"the Claude login in {self.path} has lapsed: {why}")
        return self.used["accessToken"]

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def reuse(self) -> dict:
        """Until the token sent lapses (its MARGIN before), or the login file changes (AGT-13)."""
        seconds = left(self.used, time.time())
        return {"seconds": 300 if seconds is None else seconds, "files": {self.path: self.version}}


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
        self.used = {}  # the entry whose token was last sent
        self.versions = {}  # of the two files, as they were read

    def read(self, path: str) -> dict:
        text, self.versions[path] = read(self.core, path)
        return parsed(text)

    def configured(self) -> dict:
        """The headers your config gives the server, while it is still the server at that url."""
        servers = self.read(self.config).get("mcpServers")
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
        self.used = {}
        found = self.entry(self.read(self.credentials))
        if found is None:
            return None
        if fresh(found[1], time.time()) or not isinstance(found[1].get("refreshToken"), str) or not through_the_service(self.core):
            # (Without an agent service to write a refreshed token back through, not refreshed here: AGT-29.)
            self.used = found[1] if fresh(found[1], time.time()) else {"expiresAt": 0}
            return found[1]["accessToken"]
        with self._lock, self.core.login(self.credentials) as held:
            self.versions[self.credentials] = held.version
            found = self.entry(parsed(held.text))
            if found is None:
                return None
            key, entry = found
            if fresh(entry, time.time()) or held.fixed:
                self.used = entry if fresh(entry, time.time()) else {"expiresAt": 0}
                return entry["accessToken"]
            try:
                entry = self.refresh(entry)
            except Exception as e:  # the upstream answers the stale one with a 401, which says enough
                self.core.log(f"MCP server '{self.server}': could not refresh its token: {e}")
                self.used = {"expiresAt": 0}  # tried again with the next request
                return entry["accessToken"]
            write_back(self.core, held, "mcpOAuth", entry, key)
            self.versions[self.credentials] = held.version
            self.core.log(f"refreshed the token of MCP server '{self.server}'")
            self.used = entry
            return entry["accessToken"]

    def refresh(self, entry: dict) -> dict:
        state = entry.get("discoveryState") if isinstance(entry.get("discoveryState"), dict) else {}
        issuer = state.get("authorizationServerUrl") or self.url
        with urllib.request.urlopen(urllib.request.Request(metadata_url(issuer), headers={"User-Agent": USER_AGENT}),
                                    timeout=self.core.TIMEOUT) as resp:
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

    def reuse(self) -> dict:
        """Until the token sent lapses (its MARGIN before), or the login or the config file changes."""
        seconds = left(self.used, time.time())
        return {"seconds": 300 if seconds is None else seconds, "files": self.versions}


class ProvidedLogin:
    """The user's login as the credential proxy's provider has it: where, in its job, it cannot be read
    or refreshed, the job fails saying to sign in to Claude again (AGT-91); a check of the routes at the
    start says what Login says (AGT-85)."""

    def __init__(self, options: dict, core):
        if not getattr(core, "in_job", False):
            self.login = Login(options, core)
            return
        if not isinstance(options.get("credentials"), str) or not options["credentials"]:
            raise ValueError("source login names your Claude credentials file (credentials)")
        try:
            self.login = Login(options, core)
        except Exception:  # noqa: BLE001 - whatever it was, the user's remedy is the same
            raise RuntimeError(SIGN_IN_AGAIN) from None

    def headers(self) -> dict:
        try:
            return self.login.headers()
        except Exception:  # noqa: BLE001
            raise RuntimeError(SIGN_IN_AGAIN) from None

    def reuse(self) -> dict:
        return self.login.reuse()


SOURCES = {"token": Token, "login": ProvidedLogin, "mcp": McpServer}


def provider(options: dict, core):
    source = options.get("source")
    if source not in SOURCES:
        raise ValueError(f"options.source is one of {', '.join(SOURCES)}, not {source!r}")
    return SOURCES[source](options, core)
