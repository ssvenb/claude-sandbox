"""The agent service's jobs (jobs.py): an agent's commands on this machine, which its manifest declares (`signedIn`,
`signIn`, `suggest`, `models`: AGS-11), and its hooks that run outside a run (after_sign_in, forget_run: AGS-12); and what a
plugin's manifest declares as `suggest`, for the polling service (POLL-45). Each works out what it reads of the
configuration itself, in the user's executor's environment."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common.host import Die, get_logger
from interfaces.agent.host import agents as agent_interface
from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root

from . import auth, catalog, config, scopes


# --- an agent's -------------------------------------------------------------------------------------------

def _manifest(name: str):
    """The agent's directory and manifest, None for no such agent."""
    path = agent_root() / name / "agent.json"
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return (path.parent, found) if isinstance(found, dict) else None


def _command(name: str, key: str, what: str):
    """The agent's directory, and the command it declares under `key`, its program found on this machine."""
    found = _manifest(name)
    command = found[1].get(key) if found else None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise Die(f"agent {name!r} has no {what}")
    # Installers put CLIs in ~/.local/bin, which a service's PATH may lack.
    exe = shutil.which(command[0]) or shutil.which(command[0], path=str(Path.home() / ".local/bin"))
    if not exe:
        raise Die(f"{command[0]} is not installed on the server (not on its PATH, nor in ~/.local/bin)")
    return found[0], [exe, *command[1:]]


def agents() -> list[str]:
    """The agents there are, by name."""
    return [m.parent.name for m in sorted(agent_root().glob("*/agent.json")) if _manifest(m.parent.name)]


def _hooks(name: str, which: str, *args: str) -> None:
    """The hooks the agent's agent.py registered as `which`, run in this process: Die with what the first that fails said."""
    found = _manifest(name)
    if found is None:
        raise Die(f"there is no agent {name!r}")
    api = agent_interface.load(agent_interface.Agent(name, found[0], found[1]))
    for fn in getattr(api, which):
        try:
            fn(*args)
        except Exception as e:
            get_logger("agents").debug(f"agent {name}: its {which} hook failed", exc_info=True)  # LOG-06: the trace at debug
            raise Die(str(e) or "its hook failed without saying why") from e


def forget(name: str, run_id: str) -> None:
    """AGT-79: what the agent keeps of a run that is deleted for good, gone."""
    _hooks(name, "forgets", run_id)


def signed_in(name: str) -> bool:
    """Whether the agent's CLI on this machine is signed in: its `signedIn` command exits 0."""
    _, command = _command(name, "signedIn", "sign-in check")
    return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def sign_in(name: str) -> int:
    """The agent's sign-in (its `signIn` command): the link it prints, a JSON text on this job's output; then, once the code
    the page behind it ends on has come, a line on this job's input, what failed of the agent's own follow-up (its
    after_sign_in hooks; "": nothing), another. A sign-in that fails: its complaint, exit status 1."""
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    _, command = _command(name, "signIn", "sign-in")
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                env={**os.environ, "BROWSER": "true"})
    except OSError as e:
        raise Die(f"cannot run {command[0]}: {e}") from None
    said = ""
    while line := proc.stdout.readline():  # the link may be wrapped in an OSC 8 hyperlink
        said += line
        if link := re.search(r"https?://[^\s\x07\x1b]+", line):
            break
    else:
        proc.wait()
        raise Die(f"{' '.join(command)} gave no link: {said[-2000:].strip()}")
    out.write(json.dumps(link[0]) + "\n")
    code = sys.stdin.readline().strip()
    if not code:
        raise Die("no code")
    said, _ = proc.communicate(code + "\n")
    if proc.returncode:
        raise Die(said.rsplit(">", 1)[-1].strip() or "the sign-in failed")
    try:
        _hooks(name, "sign_ins")
        failed = ""
    except Die as e:  # signed in all the same (AGT-81)
        failed = f"{name}: the after-sign-in hook failed: {(str(e).splitlines() or ['no reason given'])[-1]}"
    out.write(json.dumps(failed) + "\n")
    return 0


def suggest(name: str) -> dict:
    """What the agent's `suggest` command prints, run in its directory with its settings of scope
    "system" (the machine's: its config directory, say) as their variables: {key: [name, ...] or why
    there are none}, which a settings form offers its lists' entries from (an item's `suggest`
    names the key)."""
    env = dict(os.environ)
    where, command = _command(name, "suggest", "suggestions")
    try:
        mine = (scopes.load_system(env).get("agents") or {}).get(name) or {}
    except Die:
        mine = {}
    owner = config.Owner(("agents", name), _manifest(name)[1])
    env.update({s["env"]: config.env_value(s, mine[s["key"]]) for s in owner.settings
                if s.get("env") and s.get("key") in mine and scopes.scope_of(owner, s["key"]) == "system"})
    done = subprocess.run(command, cwd=where, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    try:
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not all(
            isinstance(v, str) or (isinstance(v, list) and all(isinstance(n, str) for n in v)) for v in found.values()):
        raise Die(f"{' '.join(command)} gave no suggestions: {(done.stdout + done.stderr)[-2000:].strip()}")
    return found


def models(name: str, group: str) -> dict:
    """The models the API of a project group's agent (`name`) lists, for a role's model there: its `models`
    command, run in its directory with the group's settings as their variables (the profile's token,
    the agent's config directory and mount), so it asks with the credential the group's runs use.
    Neither that nor anything of it comes back: {"agent", "models": [{id, name}]}, or {"agent",
    "error"} saying why there are none (settings that are wrong, no credential, no answer). Die for an agent that takes no model, or a
    group there is not."""
    env = dict(os.environ)
    owners = config.declared(env)
    if group not in scopes.groups(scopes.load_system(env)):
        raise Die(f"No project group '{group}' in {scopes.system_file(env)}.")
    try:
        project = config.load_group_agent(env, group)
    except Die as e:  # the group's settings, its profile: what keeps the models from being listed
        return {"agent": name, "error": str(e)}
    if project.agent != name:
        raise Die(f"the agent of the project group {group} is {project.agent}, not {name}")
    if "model" not in config.agent_takes(env, name):
        raise Die(f"the {name} agent takes no model")
    where, command = _command(name, "models", "model list")
    run_env = config.without_settings(env, owners)
    config.apply_settings(run_env, project)
    run_env["SANDBOX_SETTINGS_DIR"] = str(scopes.settings_dir(env))  # AUTH-24
    try:
        done = subprocess.run(command, cwd=where, env=run_env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        found = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, ValueError) as e:
        return {"agent": name, "error": f"cannot list the models: {e}"}
    rows = found.get("models") if isinstance(found, dict) else None
    if isinstance(rows, list):
        return {"agent": name, "models": [{"id": r["id"], "name": str(r.get("name") or r["id"])} for r in rows
                                          if isinstance(r, dict) and isinstance(r.get("id"), str)]}
    error = found.get("error") if isinstance(found, dict) else None
    return {"agent": name, "error": error if isinstance(error, str) and error
            else f"{' '.join(command)} listed no models (exit status {done.returncode})"}


# --- a plugin's suggest ----------------------------------------------------------------------------------

def _repos(env: dict, group: str) -> list[str]:
    """The repo of each project of the group, as a run of it would have it."""
    found = []
    directory = config.projects_dir(env)
    for name in config.project_names(directory):
        if config.project_group(env, name) != group:
            continue
        mine = {**env, "PROJECT_CONFIG_FILE": str(directory / f"{name}.json")}
        try:
            config.apply_settings(mine, config.load_project(mine, group=None))
        except Die:
            continue
        if mine.get("REPO_URL", "").strip():
            found.append(mine["REPO_URL"].strip())
    return found


def plugin_suggest(name: str, group: str) -> dict:
    """What the plugin's `suggest` offers a control of its settings (a role's GitHub permissions, say), the value the
    control holds (unsaved, maybe) on this job's input, as JSON.

    A plugin declares it in its manifest (`"suggest": "<its program, relative to its directory>"`). It is
    run in the plugin's directory with JSON on stdin, {group, repos, value}: the project group the
    settings are made for, the repo of each of its projects (REPO_URL, as a run of it would have it),
    and the value. Where that value is an entry of a {kind, auth} setting (token-auth's tokens), its
    authentication fills the kind's variables, as for a run. What it prints, a JSON object, is the
    answer; what kept it from answering it says in it."""
    value = json.load(sys.stdin)
    env = dict(os.environ)
    manifest = dict(catalog.plugins(env)).get(name)
    program = (manifest or {}).get("suggest")
    if not isinstance(program, str) or ".." in program.split("/"):
        raise Die(f"plugin {name!r} suggests nothing")
    owner = config.Owner(("plugins", name), manifest)
    run_env = config.without_settings(env, catalog.owners(env))
    run_env["SANDBOX_SETTINGS_DIR"] = str(scopes.settings_dir(env))  # AUTH-24: auth.json's directory, absolute
    failed = None
    if isinstance(value, dict):
        for spec in owner.settings:
            kind = config.kinds_of(spec).get(value.get("kind"))
            if kind and isinstance(value.get("auth"), str) and value["auth"]:
                run_env[kind["env"]] = value["auth"]
        try:
            auth.apply_auth(run_env, [(name, owner.settings)])
        except Die as e:
            failed = str(e)
    asked = {"group": group, "repos": _repos(env, group), "value": value}
    try:
        done = subprocess.run([str(plugin_root() / name / program)], cwd=plugin_root() / name, env=run_env,
                              input=json.dumps(asked), capture_output=True, text=True)
        found = json.loads(done.stdout)
    except (OSError, ValueError) as e:
        raise Die(f"plugin {name!r} suggested nothing: {e}") from None
    if not isinstance(found, dict):
        raise Die(f"plugin {name!r} suggested nothing: {(done.stdout + done.stderr)[-2000:]}")
    if failed:  # what kept its authentication from being filled comes first
        found["error"] = "; ".join(filter(None, [failed, found.get("error")]))
    return found
