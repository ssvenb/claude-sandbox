"""Layer 4, the agent service's typed wrappers on the service interface's client half (SVC-48): a
function per op of its daemon (daemon.py), each taking the op's args and returning its result, or
raising the service's Error (.kind, .message). The standard library alone.

    service = AgentService(token, env)     token: the caller's (a run's plugin's or agent's); None: the driver
    service.open_run(run, env); service.close_run(run); service.forget_run(run)   the driver's, and what it asks of
    service.signed_in(agent), sign_in(agent), sign_in_code(agent, code), suggest(agent), models(agent, group)
                                           the agents' commands on this machine (AGS-11)
    service.agent_auth_provide(); service.agent_auth_provided()
    service.agent_home_handed(entries); service.agent_home_spec()
    service.agent_home()
    service.agent_home_put(path, data); service.agent_home_remove(path); service.agent_home_prune(keep)
    service.agent_login()                  the login that is kept of the agent whose code asks (AGS-08): {login: its text, None for none, version}
    service.login_lock()                   the same with its lock, for as long as the stream it answers is open (AGS-13)
    service.agent_login_put(login)         another in its place, under that lock

A run's hooks and this service: how plugins and the agent reach each other on YOUR machine
without either knowing the other, and where an agent keeps its files. A plugin never reads an
agent's files or variables, and an agent's agent.py never reads a plugin's: what one has for the other
goes through the agent service's daemon (daemon.py), each call as the hook's plugin or agent of the
run (`helpers.identity()`, with the token its job was handed).

    the agent says (the agent interface, for it)       a plugin reads
    agent_home_handed(helpers, entries)                agent_home_spec(helpers): the agent's home (its
                                                       config, never its login), for a container
                                                       beside the sandbox
    a plugin says                                      the agent reads
    agent_auth_provide(helpers)                        agent_auth_provided(helpers): the plugin brings
                                                       the agent's credentials, it needs none of its own

    service(helpers)        the agent service as the hook's caller: its home copy's ops (agent_home,
                            agent_home_put, agent_home_remove, agent_home_prune), and the agent's login's

Where the run is not opened on the service yet (a stage of a process of its own, a test's), the
spec's state names what opens it (OPEN), as for the credentials service.

The container's half (src/services/agent/container/agent-service.sh) carries the rest: the briefing, the managed
settings, the launch command, who the agent is.
"""
from __future__ import annotations

from .client import Client, Error, Stream, token_of  # noqa: F401  what a caller tells a refusal by

SERVICE = "agent"  # its name (SVC-71)


class AgentService:
    """The agent service, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None, wait: float | None = None):
        self.client = Client(SERVICE, token, env, wait)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, env: dict) -> dict:
        return self.client.call("open_run", run=run, env=env)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> list:
        """The run deleted for good (SVC-36): its home copy gone (AGS-05), every agent's forget-run hooks run (AGS-12):
        what failed of them, as "<agent>: why"."""
        return self.client.call("forget_run", run=run) or []

    def signed_in(self, agent: str) -> bool:
        return bool(self.client.call("signed_in", agent=agent))

    def sign_in(self, agent: str) -> Stream:
        """{"building": text} as the agent's image is built first, where there is none, then {"link": what its sign-in prints}, the last; where that shows a code itself
        {"link", "code"} and, once it is through, {"signed_in": what failed of the agent's follow-up}, an event each."""
        return self.client.stream("sign_in", agent=agent)

    def sign_in_code(self, agent: str, code: str) -> str:
        """The code that page ended on: signed in, what failed of the agent's follow-up ("": nothing)."""
        return self.client.call("sign_in_code", agent=agent, code=code)

    def suggest(self, agent: str) -> dict:
        return self.client.call("suggest", agent=agent)

    def models(self, agent: str, group: str) -> dict:
        return self.client.call("models", agent=agent, group=group)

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

    def agent_home_put(self, path: str, data: str) -> None:
        self.client.call("agent_home_put", path=str(path), data=data)

    def agent_home_remove(self, path: str) -> None:
        self.client.call("agent_home_remove", path=str(path))

    def agent_home_prune(self, keep) -> None:
        self.client.call("agent_home_prune", keep=[str(k) for k in keep])

    def agent_login(self) -> dict:
        return self.client.call("agent_login")

    def login_lock(self) -> Stream:
        """`.first`: {"login", "version"} as it is under the lock."""
        return self.client.stream("login_lock")

    def agent_login_put(self, login: str) -> dict:
        """{"version": the new one's}; refused without its lock."""
        return self.client.call("agent_login_put", login=login)

    def login_changes(self, names: list) -> Stream:
        """`.first`: {name: its version} of the agent's own login, `login:<agent>`; then {"changed", "version"} each time it is another."""
        return self.client.stream("login_changes", names=names)


# --- what a run's hook says to it and asks of it ---------------------------------------------------------

OPEN = "agent.open"  # in a run's spec's state: what opens the run on the agent service, where it is not yet


def service(helpers) -> AgentService:
    """The agent service as the hook's plugin or agent of the run (SVC-25)."""
    opener = helpers.spec.state.get(OPEN)
    if opener is not None:
        opener()
    return AgentService(token_of(helpers.identity(), helpers.env), helpers.env)


def agent_home_handed(helpers, entries) -> None:
    """The agent's home as it was handed the sandbox (spec entries: mounts, env)."""
    service(helpers).agent_home_handed(list(entries))


def agent_home_spec(helpers) -> list[str]:
    """What the agent's home stage handed the sandbox, for a plugin that starts a container of the
    run's own beside it (a demo that takes the agent's home)."""
    return list(service(helpers).agent_home_spec())


def agent_auth_provide(helpers) -> None:
    """A plugin's host stage says it brings the agent's credentials (a proxy that authenticates the
    agent's requests): the agent's own host stage then asks for none."""
    service(helpers).agent_auth_provide()


def agent_auth_provided(helpers) -> bool:
    """Whether a plugin of the run said so; or AGENT_AUTH_PROVIDED=1 in the stage's environment."""
    return helpers.env.get("AGENT_AUTH_PROVIDED") == "1" or service(helpers).agent_auth_provided()
