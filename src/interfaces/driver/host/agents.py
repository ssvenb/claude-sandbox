"""An agent's hooks on this machine, run for a driver: its sign-in (the link it prints, the code that
page ends on, its own follow-up), whether it is signed in, what it suggests for its settings, the
models its API lists for a project group, and what it drops of a run that is gone.

Each is something the agent declares (a command in its manifest: `signIn`, `signedIn`, `suggest`,
`models`; a hook its agent.py registers: after_sign_in, forget_run, which the agent interface's
hooks.py runs in a process of its own). A driver names the agent and gets the result; where the
agent is and how its hooks are laid out stay here, so a second driver (a bot, a scheduler) uses
the same code rather than a copy of it.

What fails is said as a HookFailed (a Die): the agent declares no such hook, its program is not
installed, it said no. NoSignIn is the one a driver may answer differently: there is no sign-in
under way to hand a code to.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from interfaces.agent.host import hooks
from interfaces.agent.host.agents import agent_root

from . import Die, config, get_logger, kept, plugin_data, scopes

log = get_logger("agents")

TIMEOUT = 60  # seconds a hook may take (a sign-in's link aside: it waits for its user)
_signing_in = {}  # agent → its sign-in command under way, waiting for its code
_lock = threading.Lock()


class HookFailed(Die):
    """An agent's hook could not do what it was asked: why, as its user should read it."""


class NoSignIn(HookFailed):
    """A code for a sign-in that is not under way (never started, finished, or started again)."""


def _manifest(name, env):
    """The agent's directory and manifest, None for no such agent."""
    if not isinstance(name, str) or not re.fullmatch(r"[\w-]+", name):
        return None
    path = agent_root() / name / "agent.json"
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return (path.parent, found) if isinstance(found, dict) else None


def _command(name, key, what, env):
    """The command an agent declares under `key`, its program found on this machine."""
    found = _manifest(name, env)
    command = found[1].get(key) if found else None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise HookFailed(f"agent {name!r} has no {what}")
    # Installers put CLIs in ~/.local/bin, which a service's PATH may lack.
    home = Path(env.get("HOME") or Path.home())
    exe = shutil.which(command[0], path=env.get("PATH")) or shutil.which(command[0], path=str(home / ".local/bin"))
    if not exe:
        raise HookFailed(f"{command[0]} is not installed on the server (not on its PATH, nor in ~/.local/bin)")
    return found[0], [exe, *command[1:]]


def signed_in(name: str, env=None) -> bool:
    """Whether the agent's CLI on this machine is signed in: its `signedIn` command exits 0."""
    env = dict(os.environ if env is None else env)
    _, command = _command(name, "signedIn", "sign-in check", env)
    try:
        return subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=TIMEOUT).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HookFailed(f"cannot check the sign-in: {e}") from None


def sign_in(name: str, env=None) -> str:
    """Starts the agent's sign-in (its `signIn` command), dropping one of it still under way, and
    gives the link it prints: the page to sign in at, which ends on a code for sign_in_code."""
    env = dict(os.environ if env is None else env)
    _, command = _command(name, "signIn", "sign-in", env)
    with _lock:
        if (old := _signing_in.pop(name, None)) and old.poll() is None:
            old.kill()
        try:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, env={**env, "BROWSER": "true"})
        except OSError as e:
            raise HookFailed(f"cannot run {command[0]}: {e}") from None
        _signing_in[name] = proc
        out = ""
        # shortcut: waits for as long as it prints no link and does not exit; add a timeout if one ever hangs.
        while line := proc.stdout.readline():  # the link may be wrapped in an OSC 8 hyperlink
            out += line
            if m := re.search(r"https?://[^\s\x07\x1b]+", line):
                return m[0]
        proc.wait()
        raise HookFailed(f"{' '.join(command)} gave no link:\n{out[-2000:]}")


def sign_in_code(name: str, code: str, env=None) -> str:
    """Hands the agent's sign-in under way the code its page showed: it signs in with it, then the
    agent's own follow-up runs (after_sign_in); or it says why not. Signed in, what failed of the
    follow-up ("" where nothing did), for the user to be warned of (WEB-277)."""
    if not isinstance(code, str) or not code.strip():
        raise HookFailed("no code")
    with _lock:
        proc = _signing_in.pop(name, None)
    if proc is None or proc.poll() is not None:
        raise NoSignIn("no sign-in under way: start it again")
    try:
        out, _ = proc.communicate(code.strip() + "\n", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise HookFailed("the sign-in did not finish") from None
    if proc.returncode:
        raise HookFailed(out.rsplit(">", 1)[-1].strip() or "the sign-in failed")
    return _after_sign_in(name, env)[1]


def after_sign_in(name: str, env=None) -> bool:
    """The agent's own follow-up to a sign-in, its agent.py's after_sign_in hooks (e.g. the new login
    for the runs still going), if it registered any. Whether they ran and succeeded; signed in all the
    same either way. One that failed is reported on stderr (the driver's log) as "<agent>: why"
    (AGT-81)."""
    return _after_sign_in(name, env)[0]


def _after_sign_in(name: str, env=None) -> tuple[bool, str]:
    """after_sign_in's: whether the hooks ran and succeeded, and what it reported of one that failed ("")."""
    env = dict(os.environ if env is None else env)
    found = _manifest(name, env)
    if found is None:
        return False, ""
    code, why = _hook(found[0], env, "after_sign_in")
    failed = ""
    if code not in (0, hooks.NONE):
        failed = f"{name}: the after-sign-in hook failed: " + (why.splitlines() or ["no reason given"])[-1]
        log.warning(f"agent {failed}; the sign-in stands")
    return code == 0, failed


def _hook(directory: Path, env: dict, hook: str, *args: str) -> tuple[int, str]:
    """One of the agent's hooks that run outside a run (hooks.py, in a process of its own, `env` its
    environment): its exit status (hooks.NONE: it has none), and why it failed."""
    try:
        done = subprocess.run([sys.executable, hooks.__file__, str(directory), hook, *args], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return done.returncode, done.stderr.strip()


def suggest(name: str, env=None) -> dict:
    """What the agent's `suggest` command prints, run in its directory with its settings of scope
    "system" (the machine's: its config directory, say) as their variables: {key: [name, ...] or why
    there are none}, which a settings form offers its lists' entries from (an item's `suggest`
    names the key)."""
    env = dict(os.environ if env is None else env)
    where, command = _command(name, "suggest", "suggestions", env)
    try:
        mine = (scopes.load_system(env).get("agents") or {}).get(name) or {}
    except Die:
        mine = {}
    owner = config.Owner(("agents", name), _manifest(name, env)[1])
    env.update({s["env"]: config.env_value(s, mine[s["key"]]) for s in owner.settings
                if s.get("env") and s.get("key") in mine and scopes.scope_of(owner, s["key"]) == "system"})
    try:
        done = subprocess.run(command, cwd=where, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HookFailed(f"cannot list suggestions: {e}") from None
    try:
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not all(
            isinstance(v, str) or (isinstance(v, list) and all(isinstance(n, str) for n in v)) for v in found.values()):
        raise HookFailed(f"{' '.join(command)} gave no suggestions:\n{(done.stdout + done.stderr)[-2000:]}")
    return found


def models(group: str, env=None) -> dict:
    """The models the API of a project group's agent lists, for a role's model there: its `models`
    command, run in its directory with the group's settings as their variables (the profile's token,
    the agent's config directory and mount), so it asks with the credential the group's runs use.
    Neither that nor anything of it comes back: {"agent", "models": [{id, name}]}, or {"agent",
    "error"} saying why there are none (no credential, no answer). An agent that takes no model, or a
    group there is not, is a HookFailed."""
    env = dict(os.environ if env is None else env)
    owners = config.declared(env)
    project = config.load_group_agent(env, group)
    if "model" not in config.agent_takes(env, project.agent):
        raise HookFailed(f"the {project.agent} agent takes no model")
    where, command = _command(project.agent, "models", "model list", env)
    run_env = config.without_settings(env, owners)
    config.apply_settings(run_env, project)
    run_env["SANDBOX_SETTINGS_DIR"] = str(scopes.settings_dir(env))  # AUTH-24
    try:
        done = subprocess.run(command, cwd=where, env=run_env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=TIMEOUT)
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"agent": project.agent, "error": f"cannot list the models: {e}"}
    rows = found.get("models") if isinstance(found, dict) else None
    if isinstance(rows, list):
        return {"agent": project.agent, "models": [{"id": r["id"], "name": str(r.get("name") or r["id"])} for r in rows
                                                   if isinstance(r, dict) and isinstance(r.get("id"), str)]}
    error = found.get("error") if isinstance(found, dict) else None
    return {"agent": project.agent, "error": error if isinstance(error, str) and error
            else f"{' '.join(command)} listed no models (exit status {done.returncode})"}


def forget_run(run_id: str, env=None) -> list[str]:
    """A run that is gone for good (its last session deleted): each agent's forget_run hooks, if its
    agent.py registered any, run with RUN_ID to delete what it keeps of the run on this machine (its
    copy of the agent's home, with the run's conversations). Every agent's, whichever ran it: one that
    did not keeps nothing. And what the services keep of it (its plugins' entries: forget_run, SVC-36)
    and, last, its record, so that a deletion cut short is taken up by the next sweep. What failed, as "<agent>: why"
    (AGT-81) or "<service>: why"."""
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{6}", run_id):
        raise HookFailed(f"not a run id: {run_id!r}")
    env = dict(os.environ if env is None else env)
    failed = plugin_data.forget(env, run_id)  # what the services keep of it (SVC-36, DATA-08)
    for manifest in sorted(agent_root().glob("*/agent.json")):
        name = manifest.parent.name
        if _manifest(name, env) is None:
            continue
        code, why = _hook(manifest.parent, env, "forget_run", run_id)
        if code not in (0, hooks.NONE):
            failed.append(f"{name}: " + ((why.splitlines() or ["could not drop the run's files"])[-1]))
    try:
        kept.remove_run(env, run_id)
    except Die as e:
        failed.append(f"sandbox service: {e}")
    return failed
