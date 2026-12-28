"""The agent service's jobs (jobs.py): an agent's commands, which its manifest declares (`suggest` and `models`, run here; `signedIn` and
`signIn`, which only a container of the agent's own image has the program for: AGS-11, AGS-16), and its hooks that run outside a run (after_sign_in, forget_run: AGS-12); and what a
plugin's manifest declares as `suggest`, for the polling service (POLL-45). Each works out what it reads of the
configuration itself, in the stack's executor's environment. The agent's login it has of the agent service, as the agent (AGS-08)."""
from __future__ import annotations

import base64
import codecs
import json
import os
import re
import shutil
import subprocess
import sys

from common.host import Die, get_logger
from interfaces.agent.host import agents as agent_interface
from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root

from interfaces.service.host.agent import AgentService
from interfaces.service.host.client import Stream, own_token
from interfaces.service.host.sandbox import agent_command

from . import auth, catalog, config, entered, plan, scopes

PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY")  # what an agent's container is handed of this process's environment, in their lower-case names too
LINK = re.compile(r"(https?://[^\s\x07\x1b]+)[\s\x07\x1b]")
SHOWN = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")  # the code that a sign-in shows, to be typed in at its page (a device's: RFC 8628)
STYLED = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # a terminal's colours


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
    """The agent's directory, and the command it declares under `key`, its program found here."""
    found = _manifest(name)
    command = found[1].get(key) if found else None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise Die(f"agent {name!r} has no {what}")
    exe = shutil.which(command[0])
    if not exe:
        raise Die(f"{command[0]} is not on the PATH here")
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


def _place(name: str, manifest: dict) -> str:
    """AGT-92: where the agent's program has its login, below the home of a container of the agent's image."""
    place = manifest.get("login")
    if not (isinstance(place, str) and place):
        raise Die(f"agent {name!r} declares no login file (login), so nobody can sign in to it here")
    return place


def _of_this_machine(name: str, manifest: dict, env: dict) -> dict:
    """The agent's settings of scope "system" as their variables."""
    mine = (scopes.load_system(env).get("agents") or {}).get(name) or {}
    owner = config.Owner(("agents", name), manifest)
    return {s["env"]: config.env_value(s, mine[s["key"]]) for s in owner.settings if s.get("env") and s.get("key") in mine and scopes.scope_of(owner, s["key"]) == "system"}


def _service():
    """The agent service, as this job's agent (AGS-08)."""
    return AgentService(own_token(), dict(os.environ))


def _in_a_container(name: str, key: str, what: str, place: str, data: bytes | None = None, build: bool = False) -> Stream:
    """AGS-16: the command that the agent's manifest declares under `key` run by the sandbox service in a container of the agent's own image, and nowhere else."""
    found = _manifest(name)
    command = found[1].get(key) if found else None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise Die(f"agent {name!r} has no {what}")
    return agent_command(command, {k: v for k, v in os.environ.items() if k.upper() in PROXIES},
                         {"path": place, **({} if data is None else {"data": base64.b64encode(data).decode()})}, build)


def _said(stream: Stream):
    """What the sandbox service says of it, one event after the other; Die where it could not be run, or went."""
    for one in stream:
        if "event" in one:
            yield one["event"]
            if "exit" in one["event"]:
                return
        elif "error" in one:
            raise Die(one["error"]["message"])
    raise Die("the sandbox service went before the agent's command had ended")


def signed_in(name: str) -> bool:
    """AGS-16, AGS-17: whether the agent's program takes the login that is kept: its `signedIn` command ends with 0. Without a login, and of an agent that declares no such
    command, no container is asked for."""
    found = _manifest(name)
    if found is None:
        raise Die(f"there is no agent {name!r}")
    place, login = _place(name, found[1]), _service().agent_login()["login"]
    if login is None or "signedIn" not in found[1]:
        return login is not None
    with _in_a_container(name, "signedIn", "sign-in check", place, login.encode("utf-8", "surrogateescape")) as stream:
        return next(e["exit"] for e in _said(stream) if "exit" in e) == 0


def sign_in(name: str) -> int:
    """The agent's sign-in, its `signIn` command, in a container of its own (AGS-16). On this job's output, a JSON value a line: {"building": text} as an image
    is built for it first (SBX-58), an empty text once it is there, {"link": the link it prints}; then, once the code the page behind it ends on has come, a line on this job's input, and the login it left is
    kept (USR-23), what failed of the agent's own follow-up (its after_sign_in hooks; "": nothing). Where the manifest says that it shows a code itself (`signInCode`), {"link", "code"}, and
    no line is waited for: it ends once the user has typed that in at the page. A sign-in that fails: its complaint, exit status 1."""
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    found = _manifest(name)
    if found is None:
        raise Die(f"there is no agent {name!r}")
    shows = found[1].get("signInCode") == "shown"
    with _in_a_container(name, "signIn", "sign-in", _place(name, found[1]), build=True) as stream:
        events, said, seen = _said(stream), "", None
        built = codecs.getincrementaldecoder("utf-8")("replace")
        printed = codecs.getincrementaldecoder("utf-8")("replace")
        for event in events:
            if "build" in event:
                text = built.decode(base64.b64decode(event["build"]))
                if text or not event["build"]:  # an empty one of the service's own says that the image is there; one of half a character says nothing
                    out.write(json.dumps({"building": text}) + "\n")
            elif "out" in event:
                said += printed.decode(base64.b64decode(event["out"]))
                if seen := _shown(said, shows):
                    break
            else:
                raise Die(f"{' '.join(found[1]['signIn'])} gave no {'link and code' if shows else 'link'}: {said[-2000:].strip()}")
        out.write(json.dumps(seen) + "\n")
        if not shows:
            code = sys.stdin.readline().strip()
            if not code:
                raise Die("no code")
            stream.send({"in": base64.b64encode(f"{code}\n".encode()).decode()})
        said = ""
        for event in events:
            if "out" in event:
                said += printed.decode(base64.b64decode(event["out"]))
        if event["exit"]:
            raise Die(said.rsplit(">", 1)[-1].strip() or "the sign-in failed")
        if "login" not in event:
            raise Die(f"the sign-in left no login: {said[-2000:].strip()}")
        signed = base64.b64decode(event["login"]).decode("utf-8", "surrogateescape")
    service = _service()
    with service.login_lock():  # one that is being refreshed meanwhile is not written over it
        service.agent_login_put(signed)
    try:
        _hooks(name, "sign_ins")
        failed = ""
    except Die as e:  # signed in all the same (AGT-81)
        failed = f"{name}: the after-sign-in hook failed: {(str(e).splitlines() or ['no reason given'])[-1]}"
    out.write(json.dumps(failed) + "\n")
    return 0


def _shown(said: str, shows: bool) -> dict | None:
    """What a sign-in has printed of where to sign in, once all of it is there; the link may be wrapped in an OSC 8 hyperlink, and is whole once something follows it."""
    link = LINK.search(said)
    if link and not shows:
        return {"link": link[1]}
    code = SHOWN.search(STYLED.sub("", LINK.sub(" ", said)) + " ")
    return {"link": link[1], "code": code[1]} if link and code else None


def suggest(name: str) -> dict:
    """What the agent's `suggest` command prints, run in its directory with its settings of scope
    "system" (the machine's) as their variables: {key: [name, ...] or why
    there are none}, which a settings form offers its lists' entries from (an item's `suggest`
    names the key)."""
    env = dict(os.environ)
    where, command = _command(name, "suggest", "suggestions")
    env.update(_of_this_machine(name, _manifest(name)[1], env))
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
    command, run in its directory with the group's settings as their variables (the profile's token), so it asks with the credential the group's runs use.
    Neither that nor anything of it comes back: {"agent", "models": [{id, name}]}, or {"agent",
    "error"} saying why there are none (settings that are wrong, no credential, no answer). Die for an agent that takes no model, or a
    group there is not."""
    env = dict(os.environ)
    owners = config.declared(env)
    if group not in scopes.groups(scopes.load_system(env)):
        raise Die(f"No project group '{group}' in {scopes.SYSTEM}.")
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
    run_env["SANDBOX_SETTINGS_DIR"] = str(entered.settings_dir())  # AUTH-24
    entered.laid_out(env, *plan.names(run_env, project, [o for o in owners if o.where == ("agents", name)]))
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
    for name in entered.of(env).projects:
        if config.project_group(env, name) != group:
            continue
        mine = {**env, "PROJECT_CONFIG_FILE": config.project_file(name)}
        try:
            config.apply_settings(mine, config.load_project(mine, group=None))
        except Die:
            continue
        if mine.get("REPO_URL", "").strip():
            found.append(mine["REPO_URL"].strip())
    return found


def _named(env: dict, run_env: dict, group: str, owner) -> tuple[set, set]:
    """The authentications that the plugin (`owner`) is asked about: those that the project group's settings name for it, and the value's (in `run_env`); and which to mint with."""
    found, minted = set(), set()
    try:
        project = config.load_group_agent(env, group)
        of_group = config.without_settings(env, config.declared(env))
        config.apply_settings(of_group, project)
    except Die:  # settings that are wrong: the program says what it makes of the value alone
        project, of_group = config.Project("", config={}), {}
    for its in (of_group, run_env):
        names, mint = plan.names(its, project, [owner])
        found, minted = found | set(names), minted | mint
    return found, minted


def plugin_suggest(name: str, group: str) -> dict:
    """What the plugin's `suggest` offers a control of its settings (a role's GitHub permissions, say), the value the
    control holds (unsaved, maybe) on this job's input, as JSON.

    A plugin declares it in its manifest (`"suggest": "<its program, relative to its directory>"`). It is
    run in the plugin's directory with JSON on stdin, {group, repos, value}: the project group the
    settings are made for, the repo of each of its projects (REPO_URL, as a run of it would have it),
    and the value. Where that value is an entry of a {kind, auth} setting (a list that declares `kinds`), its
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
    run_env["SANDBOX_SETTINGS_DIR"] = str(entered.settings_dir())  # AUTH-24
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
    entered.laid_out(env, *_named(env, run_env, group, owner))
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
