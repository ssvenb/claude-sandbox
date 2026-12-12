"""Layer 3, the agent service, host side: how plugins and the agent reach each other on YOUR machine
without either knowing the other. A plugin never reads an agent's files or variables, and an agent's
agent.py never reads a plugin's: what one has for the other goes through here, kept in the run's
spec's state (the sandbox service's spec.py) by the hook's helpers.

    the agent says (the agent interface, for it)       a plugin reads
    agent_home_handed(helpers, entries)                agent_home_spec(helpers): the agent's home (its
                                                       config, never its login), for a container
                                                       beside the sandbox
    a plugin says                                      the agent reads
    agent_auth_provide(helpers)                        agent_auth_provided(helpers): the plugin brings
                                                       the agent's credentials, it needs none of its own

The container's half (../container/agent-service.sh) carries the rest: the briefing, the managed
settings, the launch command, who the agent is.
"""
from __future__ import annotations

HOME, AUTH = "agent-home", "agent-auth"  # what the run's spec's state keeps of it


def agent_home_handed(helpers, entries) -> None:
    """The agent's home as it was handed the sandbox (spec entries: mounts, env)."""
    helpers.spec.state[HOME] = list(entries)


def agent_home_spec(helpers) -> list[str]:
    """What the agent's home stage handed the sandbox, for a plugin that starts a container of the
    run's own beside it (dev-server's demo, with .agentHome true)."""
    return list(helpers.spec.state.get(HOME, []))


def agent_auth_provide(helpers) -> None:
    """A plugin's host stage says it brings the agent's credentials (a proxy that authenticates the
    agent's requests): the agent's own host stage then asks for none."""
    helpers.spec.state[AUTH] = True


def agent_auth_provided(helpers) -> bool:
    """Whether a plugin of the run said so; or AGENT_AUTH_PROVIDED=1 in the stage's environment."""
    return bool(helpers.spec.state.get(AUTH)) or helpers.env.get("AGENT_AUTH_PROVIDED") == "1"
