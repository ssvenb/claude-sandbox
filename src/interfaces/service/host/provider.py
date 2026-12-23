#!/usr/bin/env python3
"""Layer 4, the service client: what a credential proxy's route's provider (`auth.provider`, an agent's or
a plugin's code: `provider(options, core)`) is given and run with. It says what authenticates a request,
in a job of the credential proxy's (CPX-03) or as a run checks its routes before they are served (UPX-08),
never in the proxy's daemon. `core` is this module:

    credential(name, usable, required)   an entry of the authentications file (AUTH_FILE)
    AUTH_FILE, credential_file(name), log(text), TIMEOUT, open(request, timeout=…)   (no redirect followed)
    put_login(path, key, value, entry, lock)   a login it refreshed, written by the agent service (AGS-08),
                                         as the caller this job's token names: there in a job alone (CPX-03)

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
from services.credproxy.host.proxy import TIMEOUT, auth_file_in, log  # noqa: E402,F401  a provider's too

AUTH_FILE = None  # the authentications file, once provide() or main() says which
put_login = None  # as a provider's job has it (login_put)
open = proxy._open  # how a provider asks the net: no redirect followed, so its credential goes nowhere else


def credential(name: str, usable: tuple = proxy.USABLE, required: dict | None = None, auth_file: str | None = None) -> dict:
    """The entry called `name` in the authentications file (`auth_file`, else AUTH_FILE), of one of the
    `usable` types, with the fields each `required`."""
    return proxy.credential(name, usable, required, auth_file or AUTH_FILE)


def credential_file(name: str, auth_file: str | None = None) -> str:
    """Where the entry `name`'s credentialFile is kept, in place or not."""
    return proxy.credential_file(name, auth_file or AUTH_FILE)


def load_provider(path: str, options: dict):
    """The provider at `path`, an agent's or a plugin's, handed this module as its `core`."""
    return proxy.load_provider(path, options, sys.modules[__name__])


def provide(path: str, options: dict) -> dict:
    """A route's provider (an agent's or a plugin's code) run in this process, a job of the credential
    proxy's (CPX-03: the driver interface's, views.py job credential-provider), with the run's
    environment and the caller's token: {headers, reuse?, files?},
    `reuse` and `files` where the provider says how long its headers hold (its `reuse()`: {seconds,
    files}) until a file it names changes (a new login, AGT-13)."""
    global AUTH_FILE, put_login
    AUTH_FILE, put_login = auth_file_in(os.environ), login_put
    given = load_provider(path, options)
    answer = {"headers": {str(k): str(v) for k, v in dict(given.headers()).items()}}
    reuse = getattr(given, "reuse", None)
    said = reuse() if callable(reuse) else None
    if isinstance(said, dict):
        answer["reuse"] = said.get("seconds")
        answer["files"] = [str(f) for f in said.get("files") or [] if f]
    return answer


def login_put(path: str, key: str, value: dict, entry: str | None = None, lock: int | None = None) -> None:
    """For a provider that refreshed the user's login (AGT-12, AGT-29), its `core.put_login`: `value`
    written as `key` (or as `key`'s `entry`) of the login file `path`, its other keys kept, by the
    agent service (AGS-08, AGS-09), as the caller this job's token names (the agent of the run).
    `lock`: the descriptor of the file's directory whose lock the provider holds, handed over so that
    the service writes under that same lock. Raises the service's Error where it could not."""
    from interfaces.service.host.agent import AgentService  # noqa: PLC0415
    from interfaces.service.host.client import own_token  # noqa: PLC0415

    AgentService(own_token(), dict(os.environ)).agent_login_put(path, key, value, entry, lock)


def main() -> int:
    """proxy.py's, whose routes' providers are loaded in this process."""
    def loaded(path, options):
        global AUTH_FILE
        AUTH_FILE = proxy.AUTH_FILE
        return load_provider(path, options)
    return proxy.main(loaded)


if __name__ == "__main__":
    sys.exit(main())
