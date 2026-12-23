"""Layer 4, the credentials service's typed wrappers on the service interface's client half (SVC-48):
a function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = Credentials(token)        token: the caller's (a run's plugin's or agent's, a polling
                                        job's); None: the driver
    service.put("vm-key", text); service.remove("vm-key")
    service.token("github-app", "repo")             the token, or None; TokenError where its provider failed
"""
from __future__ import annotations

import sys

from common.host import say
from services.credentials.host.limits import DEFAULT_TIMEOUT, wrong_declaration  # noqa: F401  what an interface checks
from services.credentials.host.tokens import WHICH, Request, TokenError  # noqa: F401  the token interface's words

from .client import Client, Error, own_token, sign  # noqa: F401  (sign: a caller's token)


class Credentials:
    """The credentials service, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = Client("credentials", token, env)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, pid: int, env: dict, job: list | None = None, credentials: list | None = None,
                 providers: list | None = None) -> dict:
        """Opens the run (SVC-34, CRED-01): {"dir", "credentials": its credentials directory, "log"}."""
        return self.client.call("open_run", run=run, pid=pid, env=env, job=job, credentials=credentials,
                                providers=providers)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    def mint(self, run: str) -> dict:
        """The run's timed credentials minted for the first time (TOK-09): {"credentials", "log"}."""
        return self.client.call("mint", run=run)

    # --- a run's plugin's or agent's ------------------------------------------------------------

    def put(self, name: str, data: str) -> None:
        self.client.call("put", name=name, data=data)

    def remove(self, name: str) -> None:
        self.client.call("remove", name=name)

    def answer(self, kind: str, which: str = "repo", project: str | None = None, job: list | None = None) -> dict:
        """The token op's answer: {"token": the token or None, "why": why there is none, "said": what
        the providers' jobs wrote to their stderr (a warning), where they wrote anything}."""
        return self.client.call("token", type=kind, which=which, project=project, job=job)

    def token(self, kind: str, which: str = "repo", project: str | None = None, job: list | None = None) -> str | None:
        """A token of type `kind`, None where no provider answers (PLG-35); TokenError where the
        provider failed (PLG-36), its reason the provider's first line of complaint."""
        try:
            said = self.answer(kind, which, project, job)
        except Error as e:
            if e.kind in ("failed", "timeout", "too_large"):
                raise TokenError(f"the {kind} provider", e.message) from e
            raise
        if said.get("said"):  # the provider's warning, as it wrote it, for whoever watches (TOK-12)
            say(said["said"].rstrip("\n"), file=sys.stderr)
        return said["token"]

    def has_token(self, kind: str) -> bool:
        return bool(self.client.call("has_token", type=kind))
