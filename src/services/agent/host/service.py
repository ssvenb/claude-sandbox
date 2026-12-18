"""Layer 3, the agent service, host side: how plugins and the agent reach each other on YOUR machine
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

The container's half (../container/agent-service.sh) carries the rest: the briefing, the managed
settings, the launch command, who the agent is.
"""
from __future__ import annotations

from .client import AgentService, sign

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
