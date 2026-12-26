"""A run's jobs (jobs.py), each with the run's environment: the credentials service's (a timed credential's mint, a
token provider), the credential proxy's (a route's provider), and a plugin's page commands and servers for the
sandbox service (SBX-22..SBX-24)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from common.host import Die
from interfaces.agent.host import agents
from interfaces.plugin.host import api as plugin_api
from interfaces.plugin.host.plugins import discover, plugin_root
from interfaces.service.host import provider
from interfaces.service.host.credentials import Request

UNIX_PATH = 107  # bytes an AF_UNIX socket's address has room for


def _plugin(name: str):
    root = plugin_root()
    found = next((p for p in discover(root) if p.name == name and p.python), None)
    if found is None:
        raise Die(f"Plugin '{name}' has no plugin.py in this checkout.")
    return plugin_api.load(found, root), root / name


def _provider(name: str, kind: str):
    api, directory = _plugin(name)
    found = next(((mint, gives) for k, mint, gives, _ in api.providers if k == kind), None)
    if found is None:
        raise Die(f"Plugin '{name}' provides no {kind} tokens.")
    return found, directory


def request(name: str, directory: Path, kind: str, which: str, env: dict, without_role: bool) -> Request:
    """What a provider's mint is handed: the request in its configuration (`env`), the plugin's own
    environment and section of it."""
    own = {**env, "PLUGIN_NAME": name, "PLUGIN_DIR": str(directory)}

    def config(filter=".", default=None):
        try:
            return plugin_api.plugin_config(own, name, filter, default)
        except ValueError as e:
            raise Die(str(e)) from None
    return Request(kind, which, own, without_role, config)


def provided(answer):
    """A provider's answer as the credentials service takes it: {"token", "reuse"}, or None."""
    if answer is None or isinstance(answer, dict):
        return answer
    if isinstance(answer, bytes):
        answer = answer.decode(errors="replace")
    return {"token": answer if isinstance(answer, str) else str(answer)}


def mint(kind: str, name: str, credential: str):
    """A timed credential's mint for the run whose environment this job has (CRED-06): its text, or None."""
    env = dict(os.environ)
    if kind == "agent":
        agent = agents.resolve_agent({"AGENT": name})
        api, directory = agents.load(agent), agent.dir
    elif kind == "plugin":
        api, directory = _plugin(name)
    else:
        raise Die(f"no such owner of a credential: {kind}")
    fn = next((fn for n, _, fn, _ in api.credentials if n == credential), None)
    if fn is None:
        raise Die(f"{kind.capitalize()} '{name}' declares no timed credential '{credential}'.")
    value = fn(plugin_api.JobRun(name, directory, env, kind))
    if isinstance(value, bytes):
        value = value.decode()
    if value is not None and not isinstance(value, str):
        raise Die(f"{kind.capitalize()} '{name}': timed credential '{credential}' minted {type(value).__name__}, not text.")
    return value


def provide(plugin: str, kind: str, which: str):
    (fn, _), directory = _provider(plugin, kind)
    return provided(fn(request(plugin, directory, kind, which, dict(os.environ), without_role=False)))


def gives(plugin: str, kind: str) -> bool:
    (_, fn), directory = _provider(plugin, kind)
    return True if fn is None else bool(fn(request(plugin, directory, kind, "repo", dict(os.environ), without_role=False)))


def credential_provider(path: str, options: str) -> dict:
    """A route's provider (an agent's or a plugin's code), for the credential proxy (CPX-03): run in
    this job, with the run's environment and the caller's token (provider.provide: its headers and how
    long they hold); what it refreshed written back through the agent service (its core.login). On this job's input: the
    authentication its options name, if any, as it is now."""
    given = sys.stdin.read() if sys.stdin is not None else ""
    return provider.provide(path, json.loads(options), json.loads(given) if given.strip() else None)


# --- a plugin's page commands and servers -----------------------------------------------------------------

def _run_id() -> str:
    return os.environ.get("RUN_ID", "")


def page_command(plugin: str, name: str, *arg: str) -> dict:
    """{"ok": the JSON the command prints}, run where this job does, in an empty directory of its own, and told nothing of the run's
    mirror (MIR-07); {"not_found": why} where the plugin declared none of that name, or not with (or without) an argument (MIR-13)."""
    api, _ = _plugin(plugin)
    argv = api.commands.get(name)
    if argv is None:
        return {"not_found": f"the plugin {plugin} declares no page command {name}"}
    takes = argv[-1:] == ["{arg}"]
    if takes != bool(arg):
        return {"not_found": f"the page command {name} of the plugin {plugin} takes {'an' if takes else 'no'} argument"}
    done = subprocess.run([*(argv[:-1] if takes else argv), *arg], env={**os.environ, "WEB_RUN_ID": _run_id()},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise Die(done.stderr.strip() or f"the page command {name} exited with status {done.returncode}")
    try:
        return {"ok": json.loads(done.stdout)}
    except ValueError:
        raise Die(done.stderr.strip() or f"the page command {name} printed no JSON") from None


def page_server(plugin: str):
    """The plugin's page server, on the socket this job's input names ({"socket": path}), its pages under WEB_BASE. What a plugin serves may be a shell on your account (VS Code is): its socket is in a directory of 0700, and the only
    way in for a browser is the web UI server's relay. Where its path is longer than a socket's address may be (a long HOME), the server gets it
    through a descriptor of that directory, which it has open."""
    api, _ = _plugin(plugin)
    if not api.server_argv:
        raise Die(f"the plugin {plugin} declares no page server")
    path = json.load(sys.stdin)["socket"]
    if len(os.fsencode(path)) > UNIX_PATH:
        folder, name = os.path.split(path)
        fd = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.set_inheritable(fd, True)
        path = f"/proc/self/fd/{fd}/{name}"
    os.execvpe(api.server_argv[0], api.server_argv, {**os.environ, "WEB_RUN_ID": _run_id(), "WEB_SOCKET": path, "WEB_BASE": f"/plugins/{plugin}/{_run_id()}"})

