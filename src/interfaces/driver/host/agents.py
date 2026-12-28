"""An agent on this machine, asked for by a driver: its sign-in (the link it prints, the code that
page ends on, its own follow-up), whether it is signed in, what it suggests for its settings, the
models its API lists for a project group, and what is dropped of a run that is gone.

Each is something the agent declares (a command in its manifest: `signIn`, `signedIn`, `suggest`,
`models`; a hook its agent.py registers: after_sign_in, forget_run), which the agent service has the stack's
executor run (AGS-11, AGS-12): no driver runs any of it (SVC-83). A driver names the agent and gets the result.

What fails is said as a HookFailed (a Die): the agent declares no such hook, its program is not
installed, it said no, the service does not answer. NoSignIn is the one a driver may answer differently: there is no
sign-in under way to hand a code to.
"""
from __future__ import annotations

import os
import re

from interfaces.service.host.agent import AgentService
from interfaces.service.host.client import Error

from . import Die, catalog, config, get_logger, kept, plugin_data, settings

log = get_logger("agents")


class HookFailed(Die):
    """An agent's hook could not do what it was asked: why, as its user should read it."""


class NoSignIn(HookFailed):
    """A code for a sign-in that is not under way (never started, finished, or started again)."""


def _asked(env, op: str, *args):
    try:
        return getattr(AgentService(None, dict(os.environ if env is None else env)), op)(*args)
    except Error as e:
        raise (NoSignIn if e.kind == "conflict" else HookFailed)(e.message) from None


def sign_ins(env=None) -> list[dict]:
    """Each agent that has a sign-in: {name, code: whether that has a code `asked` for or `shown` (AGT-92), used: whether a project group runs it with no `auth` in its profile (WEB-47)}."""
    env = dict(os.environ if env is None else env)
    system, used = settings.read("system", env) or {}, set()
    for group, agent in settings.groups(env).items():
        named = (settings.read(f"group:{group}", env) or {}).get("agentProfile")
        its = next((p for p in config.profiles_of(system, agent) if isinstance(p, dict) and p.get("name") == named), {})
        if not its.get("auth"):
            used.add(agent)
    return [{"name": name, "code": "shown" if m.get("signInCode") == "shown" else "asked", "used": name in used} for name, m in catalog.agents(env) if m.get("signIn")]


def signed_in(name: str, env=None) -> bool:
    """Whether the agent's program takes the login that the agent service keeps: its `signedIn` command, in a container of the agent's image, exits 0. False without a login (AGS-17)."""
    return _asked(env, "signed_in", name)


def sign_in(name: str, env=None):
    """Starts the agent's sign-in (its `signIn` command, in a container of its image), dropping one of it still under way: {"building": text} each as that image is built
    first, where there is none, last {"link": what it prints}: the page to sign in at, which ends on a code for sign_in_code. Of a sign-in that shows a code itself {"link", "code"}, and
    last, once that was typed in there, {"signed_in": what failed of the agent's own follow-up}."""
    with _asked(env, "sign_in", name) as stream:
        for said in stream:
            if "error" in said:
                raise HookFailed(said["error"]["message"])
            if "event" in said:
                yield said["event"]
                if "signed_in" in said["event"] or "link" in said["event"] and "code" not in said["event"]:
                    return
    raise HookFailed("the agent service went before the sign-in was through: start it again")


def sign_in_code(name: str, code: str, env=None) -> str:
    """Hands the agent's sign-in under way the code its page showed: it signs in with it, then the
    agent's own follow-up runs (after_sign_in); or it says why not. Signed in, what failed of the
    follow-up ("" where nothing did), for the user to be warned of."""
    if not isinstance(code, str) or not code.strip():
        raise HookFailed("no code")
    failed = _asked(env, "sign_in_code", name, code)
    if failed:
        log.warning(f"agent {failed}; the sign-in stands")
    return failed


def suggest(name: str, env=None) -> dict:
    """What the agent's `suggest` command offers its settings form: {key: [name, ...] or why there are none}."""
    return _asked(env, "suggest", name)


def models(group: str, env=None) -> dict:
    """The models the API of a project group's agent lists, for a role's model there: {"agent", "models": [{id, name}]},
    or {"agent", "error"} saying why there are none. An agent that takes no model, or a group there is not, is a HookFailed."""
    agent = settings.groups(env).get(group)
    if agent is None:
        raise HookFailed(f"No project group '{group}'.")
    return _asked(env, "models", agent, group)


def forget_run(run_id: str, env=None) -> list[str]:
    """A run that is gone for good (its last session deleted): what the services keep of it (its plugins' entries, the
    copy of the agent's home with the run's conversations: forget_run, SVC-36), with each agent's forget_run hooks run (AGS-12),
    and, last, its record, so that a deletion cut short is taken up by the next sweep. What failed, as "<agent>: why"
    (AGT-81) or "<service>: why"."""
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{6}", run_id):
        raise HookFailed(f"not a run id: {run_id!r}")
    env = dict(os.environ if env is None else env)
    failed = plugin_data.forget(env, run_id)
    try:
        kept.remove_run(env, run_id)
    except Die as e:
        failed.append(f"sandbox service: {e}")
    return failed
