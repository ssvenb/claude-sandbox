"""Layer 4, the agent service's typed wrappers on the service interface's client half (SVC-48): a
function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = AgentService(token, env)     token: the caller's (a run's plugin's or agent's); None: the driver
    service.open_run(run, pid, env); service.close_run(run); service.forget_run(run)   the driver's
    service.agent_auth_provide(); service.agent_auth_provided()
    service.agent_home_handed(entries); service.agent_home_spec()
    service.agent_home(); service.agent_home_copy(source, target, exclude)
    service.agent_home_put(path, data); service.agent_home_remove(path); service.agent_home_prune(keep)
    service.agent_login_put(path, key, value, entry, lock)   the user's login file, refreshed (AGS-08)

A run's hooks and this service: how plugins and the agent reach each other on YOUR machine
without either knowing the other, and where an agent keeps its files. A plugin never reads an
agent's files or variables, and an agent's agent.py never reads a plugin's: what one has for the other
goes through the agent service's daemon (daemon.py), each call as the hook's plugin or agent of the
run (`helpers.identity()`, its token under the user's service key).

    the agent says (the agent interface, for it)       a plugin reads
    agent_home_handed(helpers, entries)                agent_home_spec(helpers): the agent's home (its
                                                       config, never its login), for a container
                                                       beside the sandbox
    a plugin says                                      the agent reads
    agent_auth_provide(helpers)                        agent_auth_provided(helpers): the plugin brings
                                                       the agent's credentials, it needs none of its own

    service(helpers)        the agent service as the hook's caller: its home copy's ops (agent_home,
                            agent_home_copy, agent_home_put, agent_home_remove, agent_home_prune)

Where the run is not opened on the service yet (a stage of a process of its own, a test's), the
spec's state names what opens it (OPEN), as for the credentials service.

The container's half (src/services/agent/container/agent-service.sh) carries the rest: the briefing, the managed
settings, the launch command, who the agent is.
"""
from __future__ import annotations

import os

from .client import Client, Error, sign  # noqa: F401  (sign: a caller's token)

SERVICE = "agent"  # its name, and its directory's (SVC-10)


class AgentService:
    """The agent service, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = Client(SERVICE, token, env)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, pid: int, env: dict) -> dict:
        return self.client.call("open_run", run=run, pid=pid, env=env)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        """The run deleted for good (SVC-36): its home copy gone (AGS-05)."""
        self.client.call("forget_run", run=run)

    # --- a run's plugins' and agent's (AGS-01..AGS-04) -----------------------------------------------

    def agent_auth_provide(self) -> None:
        self.client.call("agent_auth_provide")

    def agent_auth_provided(self) -> bool:
        return bool(self.client.call("agent_auth_provided"))

    def agent_home_handed(self, entries: list) -> None:
        self.client.call("agent_home_handed", entries=[str(e) for e in entries])

    def agent_home_spec(self) -> list:
        return self.client.call("agent_home_spec")

    def agent_home(self) -> str:
        return self.client.call("agent_home")

    def agent_home_copy(self, source: str, target: str, exclude=()) -> None:
        self.client.call("agent_home_copy", source=str(source), target=str(target), exclude=[str(e) for e in exclude])

    def agent_home_put(self, path: str, data: str) -> None:
        self.client.call("agent_home_put", path=str(path), data=data)

    def agent_home_remove(self, path: str) -> None:
        self.client.call("agent_home_remove", path=str(path))

    def agent_home_prune(self, keep) -> None:
        self.client.call("agent_home_prune", keep=[str(k) for k in keep])

    def agent_login_put(self, path: str, key: str, value: dict, entry: str | None = None, lock: int | None = None) -> None:
        """AGS-08: `lock`, the login file's directory's descriptor whose lock the caller holds, handed with it."""
        _, fds = self.client.exchange("agent_login_put", {"path": str(path), "key": key, "value": value, "entry": entry},
                                      [] if lock is None else [lock])
        for fd in fds:
            os.close(fd)


# --- what a run's hook says to it and asks of it ---------------------------------------------------------

OPEN = "agent.open"  # in a run's spec's state: what opens the run on the agent service, where it is not yet


def service(helpers) -> AgentService:
    """The agent service as the hook's plugin or agent of the run (SVC-25)."""
    opener = helpers.spec.state.get(OPEN)
    if opener is not None:
        opener()
    return AgentService(sign(helpers.identity(), helpers.env), helpers.env)


def agent_home_handed(helpers, entries) -> None:
    """The agent's home as it was handed the sandbox (spec entries: mounts, env)."""
    service(helpers).agent_home_handed(list(entries))


def agent_home_spec(helpers) -> list[str]:
    """What the agent's home stage handed the sandbox, for a plugin that starts a container of the
    run's own beside it (dev-server's demo, with .agentHome true)."""
    return list(service(helpers).agent_home_spec())


def agent_auth_provide(helpers) -> None:
    """A plugin's host stage says it brings the agent's credentials (a proxy that authenticates the
    agent's requests): the agent's own host stage then asks for none."""
    service(helpers).agent_auth_provide()


def agent_auth_provided(helpers) -> bool:
    """Whether a plugin of the run said so; or AGENT_AUTH_PROVIDED=1 in the stage's environment."""
    return helpers.env.get("AGENT_AUTH_PROVIDED") == "1" or service(helpers).agent_auth_provided()
