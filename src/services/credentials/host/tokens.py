"""Layer 3, the credentials service: the token interface's words (PLG-33). It relates a plugin that
mints tokens of an authentication type (a provider) to one that needs them (a consumer), without
either naming the other; the credentials service's daemon answers each request (daemon.py), running
each provider's mint as a job (CRED-11).

A provider's `mint(request)` is handed a Request: the configuration the request is made in (`env`,
`config`, `without_role`), the core's REPO_URL (`repo`) and `which` ("repo": the repo's token; "all":
every repo of the App, read-only plus issues; "granted": what the repo's token is granted, for a
briefing; "host": the host its tokens are for, github.com or a GitHub Enterprise Server's, minting
nothing). It returns the token alone (a str of one line), never the authentication it is minted from
(TOK-59), or {"token": the token, "reuse": seconds} where the service may answer later requests of
the same type and `which` in the same configuration with it for that long (CRED-12, at most
REUSE_MAX); None where it gives none of that type in that configuration; what it raises is a failed
mint. A provider says which of WHICH it answers (`answers`, "repo" alone unless it says more): it is
never asked anything else, and its answer to "host" must be a host name, never a token, for that
answer may go where a token never does (the github plugin hands it the container as is).
`gives(request)` says, minting nothing, whether it would answer; without one, it would.

No provider answering is no failure (PLG-35): the answer is None, and why. A provider that fails
raises TokenError where it was asked, its `reason` the provider's first line of complaint (PLG-36).
"""
from __future__ import annotations

import re

WHICH = ("repo", "all", "granted", "host")
TOKENS = ("repo", "all", "granted")  # what is a token: the rest ("host") is not, and says none
REUSE_MAX = 3300  # seconds a provider's answer may be reused for, at most (CRED-12)
# A host name (github.com, a GitHub Enterprise Server's, with a port): dotted labels, the last of
# letters alone, or localhost. A token is no such thing (ghs_…, ya29.…: digits in its last part).
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
HOSTNAME = re.compile(rf"(?:localhost|(?:{_LABEL}\.)+[A-Za-z]{{2,63}})(?::[0-9]{{1,5}})?")


class TokenError(Exception):
    """A provider could not mint: `reason` is its first line of complaint (PLG-36), the message all of it."""

    def __init__(self, who: str, complaint: str):
        complaint = (complaint or "").strip() or "it failed"
        super().__init__(complaint)
        self.who = who
        self.reason = next(line.strip() for line in complaint.splitlines() if line.strip())


class Request:
    """What a provider's mint is handed: the request's `type` and `which`, and the configuration it
    is made in: `env` (its environment, as the provider's own hooks have it), `config(filter,
    default)` (the provider's own section of it), `repo` (the core's REPO_URL), and `without_role`
    (True: the project's configuration without a role, the view's; False: a run's)."""

    def __init__(self, kind: str, which: str, env: dict, without_role: bool, config=None):
        self.type, self.which = kind, which
        self.env = env
        self.repo = env.get("REPO_URL") or ""
        self.without_role = without_role
        self._config = config

    def config(self, filter: str = ".", default=None):
        return self._config(filter, default) if self._config is not None else default


def answer(who: str, kind: str, which: str, said) -> tuple[str | None, int]:
    """A provider's answer (`said`, as its mint returned it) checked: (the token, or None where it
    gives none; the seconds it may be reused for, 0 for none). ValueError where it is no token."""
    reuse = 0
    if isinstance(said, dict):
        reuse = said.get("reuse") or 0
        if isinstance(reuse, bool) or not isinstance(reuse, (int, float)) or reuse < 0:
            raise ValueError(f"{who} answered a {kind} token request with a reuse time that is not a number of seconds.")
        said = said.get("token")
    if said is None:
        return None, 0
    if isinstance(said, bytes):
        said = said.decode(errors="replace")
    token = said.strip() if isinstance(said, str) else ""
    if not token or "\n" in token:  # a token alone (TOK-59), never what holds it
        raise ValueError(f"{who} answered a {kind} token request with what is not a token.")
    if which == "host" and not HOSTNAME.fullmatch(token):  # never a token where a host name goes
        raise ValueError(f"{who} answered a {kind} host request with what is not a host name.")
    return token, int(min(reuse, REUSE_MAX))


def why(kind: str, without_role: bool) -> str:
    """Why there is no token of type `kind` (PLG-35)."""
    where = "the project without a role" if without_role else "the run"
    return f"no plugin enabled for {where} provides {kind} tokens"
