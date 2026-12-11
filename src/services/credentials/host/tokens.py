"""Layer 3, the credentials service, host side: the token interface. It relates a plugin that mints
tokens of an authentication type (a provider) to one that needs them (a consumer), without either
naming the other (PLG-33):

    tokens = Tokens(without_role=False)            # one configuration's: a run's, or a view's
    tokens.provide("Plugin 'token-auth'", "github-app", mint, request_of, gives)
    tokens.token("github-app", "repo")             # the token, or None: there is none

A provider is registered only for a configuration its plugin is enabled in (whoever builds the
Tokens hands it the enabled plugins' providers alone), so only such a provider answers (PLG-34).
`mint(request)` is handed a Request: the configuration the request is made in (`env`, `config`,
`without_role`), the core's REPO_URL (`repo`) and `which` ("repo": the repo's token; "all": every
repo of the App, read-only plus issues; "granted": what the repo's token is granted, for a briefing;
"host": the host its tokens are for, github.com or a GitHub Enterprise Server's, minting nothing).
It returns the token alone (a str of one line), never the authentication it is minted from
(TOK-59); None where it gives none of that type in that configuration; what it raises is a failed
mint. A provider says which of WHICH it answers (`answers`, "repo" alone unless it says more): it is
never asked anything else, and its answer to "host" must be a host name, never a token, for that
answer may go where a token never does (the github plugin hands it the container as is). `gives(request)` says, minting nothing, whether it would answer (a run's consumer asks before
it registers what it mints, GH-11); without one, it would.

No provider answering is no failure (PLG-35): the answer is None, and `why(kind)` says why. A
provider that fails raises TokenError, its `reason` the provider's first line of complaint (PLG-36),
its message all of it (TOK-11: the run stops with what the minter said).
"""
from __future__ import annotations

import re

WHICH = ("repo", "all", "granted", "host")
TOKENS = ("repo", "all", "granted")  # what is a token: the rest ("host") is not, and says none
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


class Tokens:
    """The token providers of one configuration's enabled plugins, by type, in the order they were
    handed (the plugins' priority): the first that answers is the answer."""

    def __init__(self, without_role: bool):
        self.without_role = without_role
        self.providers: dict[str, list] = {}  # kind: [(who, mint, request_of, gives)]

    def provide(self, who: str, kind: str, mint, request_of, gives=None, answers=("repo",)) -> None:
        """`mint` answers requests for tokens of type `kind`, those of `answers` (of WHICH) alone;
        `request_of(kind, which)` makes the Request it is handed (its own environment and section);
        `gives(request)`, where there is one, says without minting whether it would answer."""
        answers = tuple(answers)
        if not answers or not set(answers) <= set(WHICH):
            raise ValueError(f"{who}: a provider answers some of {', '.join(WHICH)}, not {answers!r}")
        self.providers.setdefault(kind, []).append((who, mint, request_of, gives, answers))

    def gives(self, kind: str) -> bool:
        """Whether an enabled provider would answer for type `kind`, minting nothing."""
        for _, _, request_of, gives, answers in self.providers.get(kind, []):
            if "repo" in answers and (gives is None or gives(request_of(kind, "repo"))):
                return True
        return False

    def token(self, kind: str, which: str = "repo") -> str | None:
        """The token of type `kind` (`which` of WHICH), from the first enabled provider that answers;
        None where none does (PLG-35). TokenError where one failed (PLG-36)."""
        if which not in WHICH:
            raise ValueError(f"a token is one of {', '.join(WHICH)}, not {which!r}")
        for who, mint, request_of, _, answers in self.providers.get(kind, []):
            if which not in answers:
                continue  # never asked what it does not answer: none of it here
            try:
                answer = mint(request_of(kind, which))
            except TokenError:
                raise
            except Exception as e:  # noqa: BLE001 - whatever it was, its complaint is the reason
                raise TokenError(who, str(e) or type(e).__name__) from e
            if answer is None:
                continue  # it gives none of that type in this configuration
            if isinstance(answer, bytes):
                answer = answer.decode(errors="replace")
            token = answer.strip() if isinstance(answer, str) else ""
            if not token or "\n" in token:  # a token alone (TOK-59), never what holds it
                raise TokenError(who, f"{who} answered a {kind} token request with what is not a token.")
            if which == "host" and not HOSTNAME.fullmatch(token):  # never a token where a host name goes
                raise TokenError(who, f"{who} answered a {kind} host request with what is not a host name.")
            return token
        return None

    def why(self, kind: str) -> str:
        """Why there is no token of type `kind` (PLG-35)."""
        where = "the project without a role" if self.without_role else "the run"
        return f"no plugin enabled for {where} provides {kind} tokens"
