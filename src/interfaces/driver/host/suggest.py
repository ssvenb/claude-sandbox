"""A plugin's `suggest`, run for a driver: what the plugin offers a control of its settings (a role's
GitHub permissions, say), worked out on this machine with what never leaves it.

A plugin declares it in its manifest (`"suggest": "<its program, relative to its directory>"`). It is
run in the plugin's directory with JSON on stdin, {group, repos, value}: the project group the
settings are made for, the repo of each of its projects (REPO_URL, as a run of it would have it),
and the value the control holds (unsaved, maybe). Where that value is an entry of a {kind, auth}
setting (token-auth's tokens), its authentication fills the kind's variables, as for a run. What it
prints, a JSON object, is the answer; what kept it from answering it says in it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

from interfaces.plugin.host.plugins import plugin_root

from . import Die, auth, catalog, config, scopes

TIMEOUT = 60


class SuggestFailed(Die):
    """The plugin has no `suggest`, or it said nothing a page can read."""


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


def suggest(name: str, group: str, value, env=None) -> dict:
    env = dict(os.environ if env is None else env)
    manifest = dict(catalog.plugins(env)).get(name) if isinstance(name, str) and re.fullmatch(r"[\w-]+", name) else None
    program = (manifest or {}).get("suggest")
    if not isinstance(program, str) or ".." in program.split("/"):
        raise SuggestFailed(f"plugin {name!r} suggests nothing")
    owner = config.Owner(("plugins", name), manifest)
    run_env = config.without_settings(env, catalog.owners(env))
    run_env["SANDBOX_SETTINGS_DIR"] = str(scopes.settings_dir(env))  # AUTH-24: auth.json's directory, absolute
    answer = {}
    if isinstance(value, dict):
        for spec in owner.settings:
            kind = config.kinds_of(spec).get(value.get("kind"))
            if kind and isinstance(value.get("auth"), str) and value["auth"]:
                run_env[kind["env"]] = value["auth"]
        try:
            auth.apply_auth(run_env, [(name, owner.settings)])
        except Die as e:
            answer["error"] = str(e)
    asked = {"group": group, "repos": _repos(env, group) if isinstance(group, str) else [], "value": value}
    try:
        done = subprocess.run([str(plugin_root() / name / program)], cwd=plugin_root() / name, env=run_env,
                              input=json.dumps(asked), capture_output=True, text=True, timeout=TIMEOUT)
        found = json.loads(done.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise SuggestFailed(f"plugin {name!r} suggested nothing: {e}") from None
    if not isinstance(found, dict):
        raise SuggestFailed(f"plugin {name!r} suggested nothing: {(done.stdout + done.stderr)[-2000:]}")
    if answer.get("error"):  # what kept its authentication from being filled comes first
        found["error"] = "; ".join(filter(None, [answer["error"], found.get("error")]))
    return found
