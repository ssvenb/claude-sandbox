"""What authenticates Claude Code's requests, for the core credential proxy (src/services/credproxy/host/proxy.py):
a provider, loaded by the proxy on the HOST, so no login and no token of yours
enters the container. agent.py declares the routes (host/routes.py) that name it:

    {"provider": ".../agents/claude/host/credentials.py", "options": {"source": …}}

source "token"   a claude-token authentication (`claude setup-token`), by name (`credential`):
                 sent as it is, as your authentications have it at each request (the proxy hands it over).
source "login"   the Claude login of the dashboard's sign-in, which the agent service keeps (AGS-08): the
                 access token of its `claudeAiOauth`, refreshed HERE when it is about to lapse, while the
                 agent service has the lock on it for this (core.login: AGS-13), and kept by it again. No
                 file of yours is opened.

The proxy runs it as a job of the run's (CPX-03), each answer's headers reused for what `reuse()`
says: until the token lapses, or the login that is kept is another (a new sign-in: AGT-13).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request

# Claude Code's own: where its logins are refreshed, and as whom.
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
SCOPES = ["user:profile", "user:inference", "user:sessions:claude_code", "user:mcp_servers", "user:file_upload"]
# What every request of the claude agent's host side goes out as (AGT-90): Claude Code's own, one fixed
# version; Cloudflare refuses urllib's default (403, error 1010).
USER_AGENT = "claude-cli/2.1.351 (external, cli)"
# What a provider's job fails with where the login cannot be refreshed or read (AGT-91, CPX-06).
SIGN_IN_AGAIN = "The Claude login could not be refreshed: sign in to Claude again on the dashboard"
KEPT = "login:claude"  # what the credential proxy follows it by (CPX-03)
# Renewed this long before it lapses, so a request in flight never rides an expiring token.
MARGIN = 300


def parsed(text: str | None) -> dict:
    """The JSON object a file holds, {} when there is none or it is not one."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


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
    """The Claude login that the agent service keeps, refreshed here."""

    def __init__(self, options: dict, core):
        self.core = core
        self._lock = threading.Lock()
        found = core.kept() if core.kept else {"login": None, "version": None}
        self.used, self.version = self.login(parsed(found["login"])), found["version"]  # the login whose token was last sent, or is to be
        if self.used is None:
            raise ValueError("there is no Claude login to run on: sign in to Claude on the dashboard, or pick a claude-token "
                             "authentication as the OAuth token of the claude agent's profile")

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
        with self._lock, self.core.login() as held:
            data = parsed(held.text)
            login, self.version = self.login(data), held.version  # another provider may have refreshed it meanwhile
            if login is None:
                raise RuntimeError("the Claude login is gone")
            self.used = login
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
            self.used = login
            try:
                held.put(json.dumps({**data, "claudeAiOauth": login}))
                self.version = held.version
                self.core.log("refreshed the Claude login")
            except Exception as e:  # noqa: BLE001 - said, and the request goes on with the new token
                self.core.log(f"could not have the refreshed Claude login kept: {getattr(e, 'message', None) or e}")
            return login["accessToken"]

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token()}"}

    def reuse(self) -> dict:
        """Until the token sent lapses (its MARGIN before), or another login is kept (AGT-13)."""
        seconds = left(self.used, time.time())
        return {"seconds": 300 if seconds is None else seconds, "files": {KEPT: self.version}}


class ProvidedLogin:
    """The login as the credential proxy's provider has it: where, in its job, there is none or it cannot be
    refreshed, the job fails saying to sign in to Claude again (AGT-91); a check of the routes at the
    start says what Login says (AGT-85)."""

    def __init__(self, options: dict, core):
        if not getattr(core, "in_job", False):
            self.login = Login(options, core)
            return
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


SOURCES = {"token": Token, "login": ProvidedLogin}


def provider(options: dict, core):
    source = options.get("source")
    if source not in SOURCES:
        raise ValueError(f"options.source is one of {', '.join(SOURCES)}, not {source!r}")
    return SOURCES[source](options, core)
