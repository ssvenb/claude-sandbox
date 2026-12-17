"""Layer 3, the credentials service's typed wrappers on the service interface's client half (SVC-48):
a function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = Credentials(token)        token: the caller's (a run's plugin's or agent's, a polling
                                        job's); None: the driver
    service.put("vm-key", text); service.remove("vm-key")
    service.token("github-app", "repo")             the token, or None; TokenError where its provider failed
"""
from __future__ import annotations

import re
import sys

from services.interface.client import Client, Error, own_token, sign  # noqa: F401  (sign: a caller's token)

from .tokens import TokenError

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")  # CRED-04: 1 to 64 of these, not starting with . or -
DATA_MAX = 64 * 1024  # bytes of a credential's data, at most (CRED-04)
INTERVAL, TIMEOUT = (60, 86400), (1, 120)  # a timed credential's, whole seconds (CRED-07)
DEFAULT_TIMEOUT = 30


def whole(value, low: int, high: int) -> bool:
    """Whether `value` is a whole number from low to high (60 or 60.0; not True, not 60.5, not "60")."""
    return not isinstance(value, bool) and isinstance(value, (int, float)) and float(value).is_integer() and low <= value <= high


def name_ok(name) -> bool:
    return isinstance(name, str) and name.isascii() and NAME.fullmatch(name) is not None


def wrong_declaration(name, interval, timeout) -> str | None:
    """What is wrong with a timed credential's declaration (CRED-07), None where nothing is."""
    if not name_ok(name):
        return f"timed credential {name!r}: its name is 1 to 64 letters, digits, '_', '.' and '-', not starting with '.' or '-'"
    for what, value, (low, high) in (("interval", interval, INTERVAL), ("timeout", timeout, TIMEOUT)):
        if not whole(value, low, high):
            return f"timed credential '{name}': its {what} is {value!r}, not a whole number of seconds from {low} to {high}"
    return None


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
        if said.get("said"):  # the provider's warning, for whoever watches (TOK-12)
            sys.stderr.write(said["said"] if said["said"].endswith("\n") else said["said"] + "\n")
            sys.stderr.flush()
        return said["token"]

    def has_token(self, kind: str) -> bool:
        return bool(self.client.call("has_token", type=kind))
