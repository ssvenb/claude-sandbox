"""Layer 3, the credential proxy's typed wrappers on the service interface's client half (SVC-48): a
function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    proxy = CredentialProxy(token, env)    token: the caller's (a run's plugin's or agent's); None: the driver
    proxy.open_run(run, pid, env, job); proxy.close_run(run); proxy.forget_run(run)   the driver's
    proxy.serve(name, routes, env)         a route set of the caller's run (CPX-01): {dir, sandbox?, siblings?}
    proxy.stop(name)                       that route set no longer served
"""
from __future__ import annotations

from services.interface.client import Client, Error, sign  # noqa: F401  (sign: a caller's token)

SERVICE = "credproxy"  # its name, and its directory's (SVC-10)


class CredentialProxy:
    """The credential proxy, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = Client(SERVICE, token, env)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, pid: int, env: dict, job: list | None = None) -> dict:
        return self.client.call("open_run", run=run, pid=pid, env=env, job=None if job is None else list(job))

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    # --- a run's plugin's or agent's -----------------------------------------------------------

    def serve(self, name: str, routes: list, env: dict) -> dict:
        return self.client.call("serve", name=name, routes=list(routes), env=dict(env))

    def stop(self, name: str) -> None:
        self.client.call("stop", name=name)
