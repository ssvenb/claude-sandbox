"""A plugin's page commands and page servers for a run, asked for by a driver with their names alone: the sandbox
service has the run's job executor run them (SBX-22..SBX-25), and no driver starts any (SVC-83).

    command(run_id, plugin, name, arg)   the JSON the command prints; Failed where there is none
    server(run_id, plugin)               where the plugin's server for the run listens, started where it does not run
    forget(run_id, plugins)              the run's last session deleted: what each plugin's server kept of it removed;
                                         what failed, as "<plugin>: why"
"""
from __future__ import annotations

import os

from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox

from . import Die, config


class Failed(Exception):
    """There is no answer: why."""


def _of_run(op: str, run_id: str, *args, env=None):
    """`op` of the run of that RUN_ID, under its id on the services as it was last opened there."""
    env = dict(os.environ if env is None else env)
    try:
        ids = config.service_runs(env, run_id)
        if not ids:
            raise Failed(f"run {run_id} was never open on the services")
        return getattr(RunSandbox(None, env), op)(ids[-1], *args)
    except (Error, Die) as e:
        raise Failed(str(e)) from None


def command(run_id: str, plugin: str, name: str, arg: str | None = None, env=None):
    return _of_run("page_command", run_id, plugin, name, arg, env=env)


def server(run_id: str, plugin: str, env=None) -> str:
    """The path of the unix socket it listens on."""
    return _of_run("page_server", run_id, plugin, env=env)["unix"]


def forget(run_id: str, plugins: list, env=None) -> list[str]:
    if not plugins:
        return []
    try:
        return RunSandbox(None, dict(os.environ if env is None else env)).page_forget(run_id, plugins)
    except Error as e:
        return [f"the plugins' pages: {e.message}"]
