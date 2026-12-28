"""Layer 4, the credentials service's typed wrappers on the service interface's client half (SVC-48):
a function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = Credentials(token)        token: the caller's (a run's plugin's or agent's, a polling
                                        job's); None: the driver
    service.put("vm-key", text); service.remove("vm-key")
    service.token("github-app", "repo")             the token, or None; TokenError where its provider failed
    service.read(), save(entries), save_file(entry, field, data), remove_file(entry, field)      the authentications (USR-19), the driver's
    service.google(…)                               the sandbox's own identity (AUTH-37 to AUTH-46), the driver's
    service.entered(), service.authentication(name, mint), service.changes(names)   the authentications, for the stack's executor (USR-04)
"""
from __future__ import annotations

import base64
import sys

from common.host import say
from services.credentials.host.limits import DEFAULT_TIMEOUT, wrong_declaration  # noqa: F401  what an interface checks
from services.credentials.host.tokens import WHICH, Request, TokenError  # noqa: F401  the token interface's words

from .client import Client, Error, own_token  # noqa: F401  what a caller takes with it


class Credentials:
    """The credentials service, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None, wait: float | None = None):
        self.client = Client("credentials", token, env, wait)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, env: dict, credentials: list | None = None, providers: list | None = None) -> dict:
        """Opens the run (SVC-34, CRED-01): {"dir", "credentials": its credentials directory, "log"}."""
        return self.client.call("open_run", run=run, env=env, credentials=credentials, providers=providers)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    def mint(self, run: str) -> dict:
        """The run's timed credentials minted for the first time: {"credentials", "log"}."""
        return self.client.call("mint", run=run)

    def settings(self, **what):
        return self.client.call("settings", **what)

    def read(self) -> dict:
        """{config: {entry: its fields, a secret masked}, files: {entry: {field: {kind, size, modified}}}}."""
        return self.settings(read="auth")

    def save(self, entries: dict) -> None:
        self.settings(save="auth", value=entries)

    def save_file(self, entry: str, field: str, data: bytes) -> None:
        self.settings(file=[entry, field], data=base64.b64encode(data).decode())

    def remove_file(self, entry: str, field: str) -> None:
        self.settings(remove=f"file:{entry}/{field}")

    def google(self, **what) -> dict:
        """What there is of it, once what is asked is done: {provider: name}, {new_key: true}; or what a check came to: {check: entry}, {go_over: entry}."""
        return self.client.call("google", **what)

    # --- the stack's executor's --------------------------------------------------------------------

    def entered(self) -> dict:
        """{entries, files: {entry: {field: {kind, size, modified}}}, versions: {auth:<entry>: its version}}."""
        return self.client.call("entered")

    def authentication(self, name: str, mint: bool = False) -> dict:
        """{entry, files: {field without File: base64}, version, google?: {provider, token}, or {why} where nothing is signed for one that is to be minted with
        and has no file of its own}."""
        return self.client.call("authentication", name=name, mint=mint)

    def changes(self, names: list):
        """`.first`: {name: its version} of these; then {"changed", "version"} each time one is another."""
        return self.client.stream("changes", names=names)

    # --- a run's plugin's or agent's ------------------------------------------------------------

    def put(self, name: str, data: str) -> None:
        self.client.call("put", name=name, data=data)

    def remove(self, name: str) -> None:
        self.client.call("remove", name=name)

    def answer(self, kind: str, which: str = "repo", project: str | None = None) -> dict:
        """The token op's answer: {"token": the token or None, "why": why there is none, "said": what
        the providers' jobs wrote to their stderr (a warning), where they wrote anything}."""
        return self.client.call("token", type=kind, which=which, project=project)

    def token(self, kind: str, which: str = "repo", project: str | None = None) -> str | None:
        """A token of type `kind`, None where no provider answers (PLG-35); TokenError where the
        provider failed (PLG-36), its reason the provider's first line of complaint."""
        try:
            said = self.answer(kind, which, project)
        except Error as e:
            if e.kind in ("failed", "timeout", "too_large"):
                raise TokenError(f"the {kind} provider", e.message) from e
            raise
        if said.get("said"):  # the provider's warning, as it wrote it, for whoever watches
            say(said["said"].rstrip("\n"), file=sys.stderr)
        return said["token"]

    def has_token(self, kind: str) -> bool:
        return bool(self.client.call("has_token", type=kind))
