#!/usr/bin/env python3
"""Layer 4, the service client: what a credential proxy's route's provider (`auth.provider`, an agent's or
a plugin's code: `provider(options, core)`) is given and run with. It says what authenticates a request,
in a job of the credential proxy's (CPX-03) or as a run checks its routes before they are served (UPX-08),
never in the proxy's daemon. `core` is this module:

    in_job                               whether this is a request's job, not a check at the run's start
    credential(name, usable, required)   an entry of the authentications file: as the credential proxy found it for this request (CPX-03), else
                                         as AUTH_FILE has it (the run's plan's, as the routes are checked)
    AUTH_FILE, credential_file(name), log(text), TIMEOUT, open(request, timeout=…)   (no redirect followed)
    login(path)                          a login file of the user's under its lock (AGS-13), Login below: the one way to one in a run, whose
                                         code opens none (USR-01); there where this process has a token of the run's, in a job or a check
    read_login(path)                     what it holds and its version, the lock let go again: (text or None, version)

    for_a_hook(fd)                       this module as a program that a hook starts has it, its token on a descriptor

    provider.py [--auth-file FILE] --check <routes.json>    the routes taken as the proxy would take them,
                                         their providers loaded here (credproxy.py's credential_proxy_serve)
    provider.py [--auth-file FILE] <routes.json> <dir>      the same, served by this process alone
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

if str(Path(__file__).resolve().parents[3]) not in sys.path:  # run as a script: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.credproxy.host import proxy  # noqa: E402
from services.credproxy.host.proxy import TIMEOUT, log  # noqa: E402,F401  a provider's too
from interfaces.service.host.client import TOKEN_VARIABLE, Error, own_token  # noqa: E402

AUTH_FILE = None  # the authentications file, once provide() or main() says which
in_job = False
GIVEN: dict | None = None  # the authentication a provider's job was handed: {entry, files, host_files}, for its options' `credential`
login = None  # as a process with a token of the run's has it (locked)
open = proxy._open  # how a provider asks the net: no redirect followed, so its credential goes nowhere else


def auth_file_in(env) -> str | None:
    """The authentication file of the settings directory a host stage is handed, its plan's (AUTH-24)."""
    return os.path.join(env["SANDBOX_SETTINGS_DIR"], "auth.json") if env.get("SANDBOX_SETTINGS_DIR") else None


def credential(name: str, usable: tuple = proxy.USABLE, required: dict | None = None, auth_file: str | None = None) -> dict:
    """The entry called `name` in the authentications file (`auth_file`, else AUTH_FILE), of one of the
    `usable` types, with the fields each `required`."""
    if GIVEN is not None:
        return proxy.usable_entry(name, GIVEN["entry"], usable, required)
    return proxy.credential(name, usable, required, auth_file or AUTH_FILE)


def credential_file(name: str, auth_file: str | None = None) -> str:
    """Where the entry `name`'s credentialFile is kept, in place or not."""
    return proxy.credential_file(name, auth_file or AUTH_FILE)


def load_provider(path: str, options: dict):
    """The provider at `path`, an agent's or a plugin's, handed this module as its `core`."""
    return proxy.load_provider(path, options, sys.modules[__name__])


def provide(path: str, options: dict, given: dict | None = None) -> dict:
    """A route's provider (an agent's or a plugin's code) run in this process, a job of the credential
    proxy's (CPX-03: the driver interface's, views.py job credential-provider), with the run's
    environment, the caller's token and the authentication its options name, `given`: {headers, reuse?, files?},
    `reuse` and `files` where the provider says how long its headers hold (its `reuse()`: {seconds,
    files}, `files` {path: version} or a list of paths) until a file it names changes (a new login, AGT-13)."""
    global AUTH_FILE, GIVEN, login, in_job
    AUTH_FILE, GIVEN, login, in_job = auth_file_in(os.environ), given, Login, True
    found = load_provider(path, options)
    answer = {"headers": {str(k): str(v) for k, v in dict(found.headers()).items()}}
    reuse = getattr(found, "reuse", None)
    said = reuse() if callable(reuse) else None
    if isinstance(said, dict):
        files = said.get("files") or {}
        answer["reuse"] = said.get("seconds")
        answer["files"] = {str(f): v for f, v in files.items()} if isinstance(files, dict) else [str(f) for f in files if f]
    return answer


class Login:
    """The user's login file `path` under its lock (AGS-13), held by the agent service for the caller this process's token names (the agent of the
    run), until close() or the end of a `with`: `.text`, what it holds (None: there is none), `.version`, and `.fixed`, why it is not to be
    written, None where it is. put(key, value, entry) writes `value` as its `key` (or as `key`'s `entry`), its other keys kept (AGS-08, AGS-09), and
    has its new `.version`. The service's Error where any of it cannot be."""

    def __init__(self, path: str):
        from interfaces.service.host.agent import AgentService  # noqa: PLC0415
        self.path, self.service = str(path), AgentService(own_token(), dict(os.environ))
        self.stream = self.service.login_lock(self.path)
        self.text, self.version, self.fixed = (self.stream.first.get(k) for k in ("file", "version", "fixed"))

    def put(self, key: str, value: dict, entry: str | None = None) -> None:
        self.version = self.service.agent_login_put(self.path, key, value, entry).get("version")

    def close(self) -> None:
        self.stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def read_login(path: str) -> tuple[str | None, object]:
    with Login(path) as found:
        return found.text, found.version


def for_a_hook(fd: int | None) -> None:
    """This module as a program a hook starts has it: its token, on the descriptor `fd` (run.token_fd()), None: it has none."""
    global AUTH_FILE, login
    AUTH_FILE = auth_file_in(os.environ)
    if fd is not None:
        with os.fdopen(fd) as f:
            os.environ[TOKEN_VARIABLE] = f.read()
        login = Login


def main() -> int:
    """proxy.py's, whose routes' providers are loaded in this process."""
    def loaded(path, options):
        global AUTH_FILE, login
        AUTH_FILE, login = proxy.AUTH_FILE, Login if own_token() is not None else None
        try:
            return load_provider(path, options)
        except Error as e:  # a service's: what is wrong with the route, as any other
            raise ValueError(e.message) from None
    return proxy.main(loaded)


if __name__ == "__main__":
    sys.exit(main())
