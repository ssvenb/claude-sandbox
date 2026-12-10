"""Layer 4, the plugin interface, host side: what a plugin.py is handed. Its `register(api)` says what
the plugin does on the host and does nothing itself; what it registers is all the core takes of the
plugin (PLG-14):

    def register(api):
        api.on_start(start)              # the run's host stage, in priority order (host.sh's place)
        api.after_host_stages(settle)    # once every host stage is done, before the build
        api.on_exit(tidy)                # once the run's container is gone

    def start(run):                      # the run's context (Run): every helper a host.sh has
        run.pass_value("GH_HOST", run.config(".host", "github.com"))

A plugin.py is loaded (load) when a run starts, from the checkout's plugins alone (SEC-28); its
hooks run in the run's host stage, in the run's own process, beside every other plugin.py of the
run (SEC-29): the driver interface hands the host stage the callbacks host_callbacks() makes, and
plugins.sh's plugins_host_stage asks for each in its plugin's turn. What a hook raises, or a
`run.die`, stops the run, the plugin named (PLG-16, PLG-22).
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from functools import partial
from pathlib import Path

from common.host import Die
from services.credentials.host import credentials
from services.sandbox.host.spec import Helpers, Refused

from .plugins import PLUGIN_PY, Plugin


class Api:
    """What `register(api)` is handed: each registration in the order it was made."""

    def __init__(self, name: str):
        self.name = name
        self.starts: list = []
        self.afters: list = []
        self.exits: list = []

    def on_start(self, fn):
        """`fn(run)` in the run's host stage, in the plugin's turn (priority, then name)."""
        self.starts.append(_function(self.name, "on_start", fn))
        return fn

    def after_host_stages(self, fn):
        """`fn(run)` once every host stage is done, before the image is built, in the order every
        such function was registered in, a host.sh's too (PLG-19)."""
        self.afters.append(_function(self.name, "after_host_stages", fn))
        return fn

    def on_exit(self, fn):
        """`fn(run)` once the run's container is gone, however the run ended (PLG-20)."""
        self.exits.append(_function(self.name, "on_exit", fn))
        return fn


def _function(name: str, what: str, fn):
    if not callable(fn):
        raise Die(f"Plugin '{name}': {what} takes a function, not {fn!r}.")
    return fn


def load(plugin: Plugin, root: Path) -> Api:
    """Imports the plugin's plugin.py and has its `register(api)` say what it does. What fails stops
    the run, the plugin and the exception's message named (PLG-16)."""
    path = root / plugin.name / PLUGIN_PY
    api = Api(plugin.name)
    try:
        spec = importlib.util.spec_from_file_location(f"sandbox_plugin_{re.sub(r'[^0-9A-Za-z_]', '_', plugin.name)}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        register = getattr(module, "register", None)
        if not callable(register):
            raise Die(f"Plugin '{plugin.name}': its {PLUGIN_PY} has no register(api).")
        register(api)
    except Die:
        raise
    except Exception as e:
        raise Die(f"Plugin '{plugin.name}': register(api) failed: {e or type(e).__name__}") from e
    return api


def host_callbacks(loaded: dict, root: Path, env: dict) -> dict:
    """What a run's host stage asks for (plugins.sh's "host:<plugin>"): for each plugin.py loaded
    (`loaded`: {name: its Api}), its host stage, with the stage's environment `env`."""
    return {f"host:{name}": partial(_host_stage, api, root / name, env) for name, api in loaded.items()}


def _host_stage(api: Api, directory: Path, env: dict, stage) -> None:
    """One plugin.py's turn in the host stage (the stage has it as the spec's owner meanwhile): its
    later hooks registered with the stage, in their order among everybody's, then its on_start ones."""
    mirror = stage.get("WORKSPACE_MIRROR")
    run = Run(stage, api.name, directory, {**env, "PLUGIN_NAME": api.name, "PLUGIN_DIR": str(directory),
                                           "WORKSPACE_MIRRORS": "".join(stage.get("WORKSPACE_MIRRORS")),
                                           "WORKSPACE_MIRROR": "".join(mirror)})
    for fn in api.afters:
        run.after_host_stages(partial(fn, run))
    for fn in api.exits:
        run.on_exit(partial(fn, run))
    for fn in api.starts:
        try:
            fn(run)
        except Refused:
            raise
        except Exception as e:
            raise Refused(f"{run.who}: {e or type(e).__name__}") from e


class Run(Helpers):
    """The run's context, handed to a plugin.py's on_start, after_host_stages and on_exit hooks:
    every helper a host.sh has, with the same effect (PLG-21). `env` is the stage's environment
    (what the core hands every stage, the plugin's own settings, this machine's), `name` and `dir`
    the plugin's. The pass_ helpers, sibling_pass, sandbox_docker, after_host_stages (`fn()`),
    on_exit (`fn()`) and die are the sandbox service's (spec.py); a later hook sees `env` as it is
    then."""

    def __init__(self, stage, name: str, directory: Path, env: dict):
        super().__init__(stage, f"Plugin '{name}'", env)
        self.name = name
        self.dir = Path(directory)

    def config(self, filter: str = ".", default=None):
        """A value of the plugin's own section of the run's configuration (`.plugins["<name>"]`),
        by a jq filter relative to it: any JSON value, `default` where it is null or missing
        (plugin_config, CFG-14)."""
        text = self.env.get("PROJECT_CONFIG_JSON") or ""
        if not text:
            return default
        done = subprocess.run(["jq", "-c", "--arg", "p", self.name, f"(.plugins[$p] // {{}}) | ({filter})"],
                              input=text, capture_output=True, text=True, check=False)
        if done.returncode:
            self.die(f"plugin_config '{filter}': {done.stderr.strip()}")
        lines = done.stdout.splitlines()
        value = json.loads(lines[0]) if lines else None
        return default if value is None else value

    plugin_config = config

    # --- later in the run: what changed since the plugin's turn --------------------------------

    def after_host_stages(self, fn) -> None:
        super().after_host_stages(self._current(fn))

    def on_exit(self, fn) -> None:
        super().on_exit(self._current(fn))

    def _current(self, fn):
        """`fn`, with what of `env` a later stage may have changed (WORKSPACE_MIRROR: the mirror a
        later plugin asked for) as it is when `fn` runs, not as it was in the plugin's turn."""
        def current():
            try:
                self.env["WORKSPACE_MIRROR"] = "".join(self.stage.get("WORKSPACE_MIRROR"))
            except Die:  # the stage is gone (killed, or let go): the last value this side knew
                pass
            fn()
        return current

    def plugin_siblings(self) -> list[str]:
        """The enabled plugins that declare "sibling": true and whose host stage ran already."""
        return self.stage.out("plugin_siblings")

    def plugin_spec(self, *names: str) -> list[str]:
        """What those plugins' host stages hand a sibling (each must have run already)."""
        self.stage.call("plugin_spec", *names)
        return self.stage.get("PLUGIN_SPEC")

    def workspace_mirror(self) -> str:
        """The run's mirror of /workspace on this machine, made (and mounted) by the first that asks:
        its path, in env["WORKSPACE_MIRROR"] too."""
        self.stage.call("workspace_mirror")
        self.env["WORKSPACE_MIRROR"] = "".join(self.stage.get("WORKSPACE_MIRROR"))
        return self.env["WORKSPACE_MIRROR"]

    def register_credential(self, name: str, interval: int, mint) -> None:
        """`mint()` minted into /run/credentials/<name> once every host stage is done, and every
        `interval` seconds after (the credentials service's)."""
        credentials.register_credential(self, name, interval, mint)

    def credential_proxy_serve(self, instance: str, routes) -> str:
        """The core credential proxy for these routes (a list, or its JSON): its directory."""
        self.stage.call("credential_proxy_serve", instance, routes if isinstance(routes, str) else json.dumps(routes))
        return "".join(self.stage.get("CREDENTIAL_PROXY_DIR"))

    def delegation_serve(self, max_sessions=None, roles=None, how_to_start=None) -> None:
        """The delegation contract for the run's agent (the delegation service's)."""
        args = []
        if max_sessions is not None:
            args += ["--max-sessions", max_sessions]
        if roles is not None:
            args += ["--roles", roles if isinstance(roles, str) else ",".join(roles)]
        if how_to_start is not None:
            args += ["--how-to-start", how_to_start]
        self.stage.call("delegation_serve", *args)

    def agent_auth_provide(self) -> None:
        """Says the plugin brings the agent's credentials: the agent's own host stage asks for none."""
        self.stage.call("agent_auth_provide")
