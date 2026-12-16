"""Layer 5, the driver interface, host side: the host stages of a run, in order, in the run's own
process (the sandbox service's Stage). It is what puts the layers together on YOUR machine: the agent
interface's and the plugin interface's stages (layer 4), whose hooks hand the sandbox what the run
gets through the sandbox service's stage helpers (layer 3).

    host_stages(stage, agent, agent_api, enabled, loaded, root)
        the mirrors of runs that are over removed (MIR-11), the agent's home hooks (agent.py's
        on_home), the plugins' host stages in priority order (each plugin.py's on_start hooks), the
        agent's host hooks (its on_start), then what they left for after every host stage
        (after_host_stages)

Each hook's `run` reaches the credentials service as its plugin or agent of the run (put_credential,
token, …): the run is opened there first (credentials.py's RunCredentials, which the stage's spec
names under api.OPEN), and its timed credentials minted once every host stage is done.

The stage's environment (stage.env) carries what runs.py resolved: RUN_ID, RUN_DATE, AGENT, the
project's settings already applied, and what the stages alone are handed (STAGE_ONLY), which what
the run starts later is not (stage_env_after).
"""
from __future__ import annotations

import json
from pathlib import Path

from interfaces.agent.host import agents
from interfaces.plugin.host import api as plugin_api, mirror
from services.agent.host import service as agent_service
from services.sandbox.host import client as session_client

# What runs.py hands the host stages alone, and none of what the run starts after them.
STAGE_ONLY = ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "WORKSPACE_MIRRORS")


class AgentRun(plugin_api.Run):
    """What the agent's run hooks are handed (AGT-77): a plugin.py's run, the agent's name and
    directory its own, plus agent_auth_provided."""

    def __init__(self, spec, agent, env: dict, plugins=()):
        super().__init__(spec, agent.name, agent.dir, env, plugins, who=f"Agent '{agent.name}'", kind="agent")

    def agent_auth_provided(self) -> bool:
        """Whether a plugin of the run brings the agent's credentials (its agent_auth_provide): the
        agent then needs none of its own."""
        return agent_service.agent_auth_provided(self)


def host_stages(stage, agent, agent_api, enabled: list, loaded: dict, root: Path) -> None:
    """The run's host stages, in order: the agent's home, each enabled plugin's (`enabled`, in priority
    order; `loaded`: their plugin.py ones' Api), the agent's host, then what they left for after.
    The agent's host stage comes last, so a plugin bringing credentials of its own (the agent
    service's agent_auth_provide) is already accounted for."""
    env = stage.env
    run = AgentRun(stage.spec, agent, dict(env), enabled)
    running = running_runs()
    if running is not None:  # mirrors left by runs that are over, before any hook (MIR-11)
        mirror.sweep(run, running)
    agents.home_stage(agent_api, stage.spec, run)
    plugin_api.plugins_host_stage(stage.spec, enabled, loaded, root, env)
    run.env["WORKSPACE_MIRROR"] = mirror.current(run)  # a plugin may have made it meanwhile
    agents.host_stage(agent_api, stage.spec, run)
    stage.after_host_stages()


def running_runs(folder=None) -> set[str] | None:
    """The run ids of the sessions running in the session daemon (its folder `folder`, by default
    this user's), or None where it cannot tell which: then nothing is swept (MIR-11)."""
    held = session_client.Client(folder, spawn=False)
    try:
        held._dial().close()
    except OSError:
        return kept_runs(held.dir)
    try:
        return {s["run_id"] for s in held.list() if s.get("exit") is None}
    except (session_client.Failed, OSError, KeyError, TypeError):
        return None


def kept_runs(folder: Path) -> set[str] | None:
    """While no daemon answers: a session's process is its holder's and runs on, so every session
    kept in `folder` that has not ended (no exit file, no exit saved) counts as running; None where
    a session's folder cannot be read."""
    running = set()
    try:
        for meta in folder.glob("*/meta.json"):
            state = meta.parent / "state.json"
            saved = json.loads(state.read_text()) if state.exists() else {}
            if not (meta.parent / "exit").exists() and saved.get("exit") is None:
                running.add(json.loads(meta.read_text())["run_id"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return running


def stage_env_after(env: dict) -> dict:
    """The stage's environment without what the stages alone are handed: what the run goes on with."""
    return {k: v for k, v in env.items() if k not in STAGE_ONLY}
