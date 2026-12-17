"""Layer 3, the plugin data service's typed wrappers on the service interface's client half (SVC-48):
a function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = PluginData(token)         token: the caller's (a run's plugin's, a polling job's);
                                        None: the driver
    service.put("run", "items", text)   an entry of the run (scope "run") or the plugin's own ("plugin")
    service.get("run", "items")         its data, None where there is none
    service.list("run", "logs/")        the scope's keys (with a prefix: those that start with it); a
                                        polling job's of the scope "run" without a run: {run: [key, …]}
    service.remove("run", "items"); service.append("run", "broker.log", line); service.path("run", key)

Every op but the driver's takes `run`, the run's id on the services: a run's plugin may leave it out
(its own run), a polling job names it for an entry of a run (DATA-05).
"""
from __future__ import annotations

import re

from services.interface.client import Client, Error, own_token, sign  # noqa: F401  (sign: a caller's token)

SERVICE = "plugin-data"  # its name, and its directory's (SVC-10)
SCOPES = ("run", "plugin")  # DATA-01
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")  # DATA-06: 1 to 200 of these, not starting with . - or /
ENTRY_MAX = 16 * 1024 * 1024  # bytes an entry holds, at most (DATA-07)


def key_ok(key) -> bool:
    """DATA-06: 1 to 200 letters, digits, '_', '.', '-' and '/', not starting with '.', '-' or '/',
    holding no '..' and no '//'."""
    return (isinstance(key, str) and key.isascii() and KEY.fullmatch(key) is not None
            and ".." not in key and "//" not in key)


class PluginData:
    """The plugin data service, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = Client(SERVICE, token, env)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, pid: int, env: dict) -> dict:
        """Opens the run (SVC-34): {"dir": its directory}."""
        return self.client.call("open_run", run=run, pid=pid, env=env)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        """The run deleted for good (SVC-36): its entries gone."""
        self.client.call("forget_run", run=run)

    # --- a plugin's (DATA-02..DATA-05) ----------------------------------------------------------

    def put(self, scope: str, key: str, data: str, run: str | None = None) -> None:
        self.client.call("put", scope=scope, key=key, data=data, run=run)

    def get(self, scope: str, key: str, run: str | None = None) -> str | None:
        return self.client.call("get", scope=scope, key=key, run=run)

    def list(self, scope: str, prefix: str | None = None, run: str | None = None):
        return self.client.call("list", scope=scope, prefix=prefix, run=run)

    def remove(self, scope: str, key: str, run: str | None = None) -> None:
        self.client.call("remove", scope=scope, key=key, run=run)

    def append(self, scope: str, key: str, line: str, run: str | None = None) -> None:
        self.client.call("append", scope=scope, key=key, line=line, run=run)

    def path(self, scope: str, key: str, run: str | None = None) -> str | None:
        return self.client.call("path", scope=scope, key=key, run=run)
