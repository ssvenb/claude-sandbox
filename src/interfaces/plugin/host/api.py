"""Layer 4, the plugin interface, host side: what a plugin.py is handed. Its `register(api)` says what
the plugin does on the host and does nothing itself; what it registers is all the core takes of the
plugin (PLG-14):

    def register(api):
        api.on_start(start)              # the run's host stage, in priority order (host.sh's place)
        api.after_host_stages(settle)    # once every host stage is done, before the build
        api.on_exit(tidy)                # once the run's container is gone

        api.source("pulls", 60, pulls)   # its part of the project's view, every 2..3600 s (timeout=1..120, 30)
        api.action("close-pr", close_pr) # an item's on_delete, once the page's user said yes
        api.tie(jq)                      # jq filters over the items of the plugins of a lower priority
        api.map(jq)
        api.command("changes", ["host/changes.py"])   # web_command, web_server, web_on_status alike
        api.server(["host/vscode.py"])
        api.on_status(["host/notify.py"])
        api.provide_token("github-app", mint, gives)   # the token interface: tokens of a type, for others

    def start(run):                      # the run's context (Run): every helper a host.sh has
        run.pass_value("GH_HOST", run.config(".host", "github.com"))
        if run.has_token("github-app"):  # an enabled plugin provides them (PLG-35: else none, no failure)
            run.register_credential("github-token", 2400, lambda: run.token("github-app", "repo"))

    def pulls(view):                     # the view's context (View): the project's, without a role
        token = view.token("github-app") # None: there is none, and a note says why
        return {"run_items": [...], "notes": [...]}

    def mint(request):                   # a provider's: the token alone, None for none of that type here
        ...

    def close_pr(view, arg):             # arg is data; returns, or raises with what failed
        ...

A plugin.py is loaded (load) when a run starts, from the checkout's plugins alone (SEC-28); its
hooks run in the run's host stage, in the run's own process, beside every other plugin.py of the
run (SEC-29): the driver interface hands the host stage the callbacks host_callbacks() makes, and
plugins.sh's plugins_host_stage asks for each in its plugin's turn. What a hook raises, or a
`run.die`, stops the run, the plugin named (PLG-16, PLG-22).

A source or an action is called (call_source, call_action) in a process of its own, killed past
its timeout, with the view's context; what a source returns is made its plugin's part of the view
(part), in the shape web.sh's calls build, for the polling service's composer (PLG-23).

A plugin's token providers (provide_token) answer `run.token` and `view.token` through the
credentials service's token interface (tokens.py), in the configuration they are asked in: the
run's (host_callbacks) or the project's without a role (tokens_of(..., without_role=True)), only
the enabled plugins' of it (PLG-33, PLG-34).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

from common.host import Die
from services.credentials.host import credentials
from services.credentials.host.tokens import WHICH, Request, TokenError, Tokens
from services.sandbox.host.spec import Helpers, Refused

from .plugins import PLUGIN_PY, Plugin


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a source's, an action's, a command's
SOURCE_SECONDS, SOURCE_TIMEOUT = (2, 3600), (1, 120)  # a source's interval and timeout: whole seconds (PLG-24, PLG-26)
TIMEOUT = 30  # seconds a source's call has unless it says otherwise (PLG-25), and an action's
PART = ("lists", "run_items", "session_items", "live", "branches", "branches_error", "notes", "on_status")  # what a source returns


class Api:
    """What `register(api)` is handed: each registration in the order it was made."""

    def __init__(self, name: str, directory: Path | None = None):
        self.name = name
        self.dir = Path(directory) if directory is not None else None  # the plugin's own directory
        self.starts: list = []
        self.afters: list = []
        self.exits: list = []
        self.sources: dict = {}   # name: Source
        self.actions: dict = {}   # name: fn(view, arg)
        self.filters: list = []   # ["tie" | "map", jq filter], in their order
        self.commands: dict = {}  # name: argv
        self.server_argv: list | None = None     # its server's argv (web_server)
        self.on_status_argv: list | None = None  # its status command's argv (web_on_status)
        self.providers: list = []  # [(type, mint, gives)]: the token types it provides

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

    # --- the project's view ----------------------------------------------------------------------

    def source(self, name: str, seconds, fn, timeout=TIMEOUT):
        """`fn(view)` every `seconds` (a whole number from 2 to 3600), killed after `timeout` (1 to
        120): what it returns is the plugin's part of the project's view (PLG-23..PLG-26)."""
        self._name("source", name, self.sources)
        _function(self.name, f"source '{name}'", fn)
        for what, value, (low, high) in (("interval", seconds, SOURCE_SECONDS), ("timeout", timeout, SOURCE_TIMEOUT)):
            if not _whole(value, low, high):
                raise Die(f"Plugin '{self.name}': source '{name}': its {what} is {value!r}, "
                          f"not a whole number of seconds from {low} to {high}.")
        self.sources[name] = Source(name, int(seconds), int(timeout), fn)
        return fn

    def action(self, name: str, fn):
        """`fn(view, arg)` when the page's user agrees to an item's `on_delete` naming it (PLG-27):
        `arg` is the item's, data to check. It succeeds by returning; what it raises is the message
        the page shows with the item (PLG-28)."""
        self._name("action", name, self.actions)
        self.actions[name] = _function(self.name, f"action '{name}'", fn)
        return fn

    def tie(self, filter: str):
        """A jq filter naming, for each item and branch of the plugins of a lower priority, the run
        it is that run's (a RUN_ID; null or "" leaves it be): web_tie_items (PLG-29)."""
        self.filters.append(["tie", _filter(self.name, "tie", filter)])

    def map(self, filter: str):
        """A jq filter rewriting each item of the plugins of a lower priority: web_map_items (PLG-30)."""
        self.filters.append(["map", _filter(self.name, "map", filter)])

    def command(self, name: str, argv):
        """A command the web server runs in a run's checkout when the plugin's page code asks, as
        web_command declares one (PLG-32): `argv`'s first, a path relative to the plugin's directory
        where it has a slash in it; a last `{arg}` stands for the page's argument."""
        self._name("command", name, self.commands)
        self.commands[name] = self._argv(f"command '{name}'", argv)

    def server(self, argv):
        """The plugin's HTTP server for a run, as web_server declares it (PLG-32)."""
        if self.server_argv is not None:
            raise Die(f"Plugin '{self.name}': declares a server twice.")
        self.server_argv = self._argv("server", argv)

    def on_status(self, argv):
        """What the web server runs each time a session of the project changes status, as
        web_on_status declares it (PLG-32)."""
        if self.on_status_argv is not None:
            raise Die(f"Plugin '{self.name}': declares a status command twice.")
        self.on_status_argv = self._argv("on_status", argv)

    # --- the token interface ----------------------------------------------------------------------

    def provide_token(self, kind: str, mint, gives=None, answers=("repo",)):
        """Tokens of the authentication type `kind` for other plugins (PLG-33): `mint(request)`
        returns the token alone (a str), never what it is minted from (TOK-59), or None where it
        gives none of that type in the request's configuration; what it raises is a failed mint
        (PLG-36). `gives(request)`, optional, says without minting whether it would answer. The
        request (services.credentials.host.tokens.Request): `type`, `which` ("repo", "all",
        "granted", "host"), `repo`, `env`, `config(filter, default)` (the plugin's own section) and
        `without_role` (the project's view, not a run). `answers`: which of those it answers, "repo"
        alone unless it says more; it is asked nothing else, and its "host" must be a host name."""
        if not isinstance(kind, str) or not NAME.fullmatch(kind):
            raise Die(f"Plugin '{self.name}': a token's type is letters, digits, '.', '_' and '-', not {kind!r}.")
        if any(k == kind for k, *_ in self.providers):
            raise Die(f"Plugin '{self.name}': provides {kind} tokens twice.")
        _function(self.name, f"provide_token '{kind}'", mint)
        if gives is not None:
            _function(self.name, f"provide_token '{kind}' gives", gives)
        if isinstance(answers, str) or not isinstance(answers, (list, tuple)) or not answers \
                or not set(answers) <= set(WHICH):
            raise Die(f"Plugin '{self.name}': provide_token '{kind}' answers some of {', '.join(WHICH)}, not {answers!r}.")
        self.providers.append((kind, mint, gives, tuple(answers)))
        return mint

    def _name(self, what: str, name, taken: dict) -> None:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Die(f"Plugin '{self.name}': a {what}'s name is letters, digits, '.', '_' and '-', not {name!r}.")
        if name in taken:
            raise Die(f"Plugin '{self.name}': registers the {what} '{name}' twice.")

    def _argv(self, what: str, argv) -> list[str]:
        if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)) or not argv \
                or not all(isinstance(a, str) for a in argv):
            raise Die(f"Plugin '{self.name}': {what} takes a command as a list of strings, not {argv!r}.")
        argv = list(argv)
        if "/" in argv[0] and not os.path.isabs(argv[0]) and self.dir is not None:
            argv[0] = str(self.dir / argv[0])
        return argv

    def declarations(self) -> dict:
        """What the view carries of the plugin's to the web UI, as web.sh's calls declare it: its
        commands, its server and its status command, by the plugin's name, and how often its
        project wants describing (the shortest of its sources' intervals)."""
        out = {"commands": {self.name: dict(self.commands)} if self.commands else {},
               "servers": {self.name: self.server_argv} if self.server_argv else {},
               "on_status": {self.name: self.on_status_argv} if self.on_status_argv else {}}
        if self.sources:
            out["poll"] = min(s.seconds for s in self.sources.values())
        return out


class Source:
    """A registered source: its name, interval and timeout (seconds) and function."""

    def __init__(self, name: str, seconds: int, timeout: int, fn):
        self.name, self.seconds, self.timeout, self.fn = name, seconds, timeout, fn


def _function(name: str, what: str, fn):
    if not callable(fn):
        raise Die(f"Plugin '{name}': {what} takes a function, not {fn!r}.")
    return fn


def _whole(value, low: int, high: int) -> bool:
    """Whether `value` is a whole number from low to high (60 or 60.0; not True, not 60.5)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return float(value).is_integer() and low <= value <= high


def _filter(name: str, what: str, filter) -> str:
    if not isinstance(filter, str) or not filter.strip():
        raise Die(f"Plugin '{name}': {what} takes a jq filter, not {filter!r}.")
    return filter


def load(plugin: Plugin, root: Path) -> Api:
    """Imports the plugin's plugin.py and has its `register(api)` say what it does. What fails stops
    the run, the plugin and the exception's message named (PLG-16)."""
    path = root / plugin.name / PLUGIN_PY
    api = Api(plugin.name, root / plugin.name)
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
    (`loaded`: {name: its Api}, the run's enabled ones in priority order), its host stage, with the
    stage's environment `env`; their token providers answer the run's requests."""
    tokens = tokens_of(loaded, root, env, without_role=False)
    return {f"host:{name}": partial(_host_stage, api, root / name, env, tokens) for name, api in loaded.items()}


def tokens_of(loaded: dict, root: Path, env: dict, without_role: bool) -> Tokens:
    """The token interface of one configuration (its environment `env`): the providers of its
    enabled plugin.py ones (`loaded`, in priority order), each handed its own environment and section."""
    tokens = Tokens(without_role)
    for name, api in loaded.items():
        own = {k: v for k, v in env.items() if not (without_role and k in RUN_ONLY)}
        own.update(PLUGIN_NAME=name, PLUGIN_DIR=str(root / name))

        def request_of(kind, which, own=own, name=name):
            def config(filter=".", default=None):
                try:
                    return plugin_config(own, name, filter, default)
                except ValueError as e:
                    raise Die(str(e)) from None
            return Request(kind, which, dict(own), without_role, config)
        for kind, mint, gives, answers in api.providers:
            tokens.provide(f"Plugin '{name}'", kind, mint, request_of, gives, answers)
    return tokens


def _host_stage(api: Api, directory: Path, env: dict, tokens: Tokens, stage) -> None:
    """One plugin.py's turn in the host stage (the stage has it as the spec's owner meanwhile): its
    later hooks registered with the stage, in their order among everybody's, then its on_start ones."""
    mirror = stage.get("WORKSPACE_MIRROR")
    run = Run(stage, api.name, directory, {**env, "PLUGIN_NAME": api.name, "PLUGIN_DIR": str(directory),
                                           "WORKSPACE_MIRRORS": "".join(stage.get("WORKSPACE_MIRRORS")),
                                           "WORKSPACE_MIRROR": "".join(mirror)}, tokens)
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
    then. `token` and `has_token` ask the token interface, in the run's configuration."""

    def __init__(self, stage, name: str, directory: Path, env: dict, tokens: Tokens):
        super().__init__(stage, f"Plugin '{name}'", env)
        self.name = name
        self.dir = Path(directory)
        self.tokens = _tokens(tokens, without_role=False)

    def token(self, kind: str, which: str = "repo") -> str | None:
        """A token of the authentication type `kind` for the run (`which`: "repo", "all",
        "granted", or "host": where its tokens are for), from a plugin enabled in the run that provides them: the token alone, None where
        none does (PLG-35). What a provider that fails said is raised (TokenError: its message all of
        it, its `reason` the first line, PLG-36), so a credential minted with it fails as its first
        mint or a refresh does."""
        return self.tokens.token(kind, which)

    def has_token(self, kind: str) -> bool:
        """Whether a plugin enabled in the run gives tokens of type `kind`, minting nothing: what
        to ask before registering a credential minted from one (GH-11)."""
        return self.tokens.gives(kind)

    def config(self, filter: str = ".", default=None):
        """A value of the plugin's own section of the run's configuration (`.plugins["<name>"]`),
        by a jq filter relative to it: any JSON value, `default` where it is null or missing
        (plugin_config, CFG-14)."""
        try:
            return plugin_config(self.env, self.name, filter, default)
        except ValueError as e:
            self.die(str(e))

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

    def agent_home_spec(self) -> list[str]:
        """What the agent's home stage handed the sandbox (the agent service's AGENT_HOME_SPEC: its
        home, never its login), for a container of the run's beside it to take too, as plugin_spec
        gives a sibling plugin's (dev-server's demo with agentHome, DEV-66)."""
        return self.stage.get("AGENT_HOME_SPEC")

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


def plugin_config(env: dict, name: str, filter: str = ".", default=None):
    """A value of plugin `name`'s own section of the configuration in `env` (PROJECT_CONFIG_JSON:
    `.plugins["<name>"]`), by a jq filter relative to it: any JSON value, `default` where it is null
    or missing (CFG-14). ValueError where jq refuses the filter."""
    text = env.get("PROJECT_CONFIG_JSON") or ""
    if not text:
        return default
    done = subprocess.run(["jq", "-c", "--arg", "p", name, f"(.plugins[$p] // {{}}) | ({filter})"],
                          input=text, capture_output=True, text=True, check=False)
    if done.returncode:
        raise ValueError(f"plugin_config '{filter}': {done.stderr.strip()}")
    lines = done.stdout.splitlines()
    value = json.loads(lines[0]) if lines else None
    return default if value is None else value


# --- the project's view: sources and actions ------------------------------------------------------

RUN_ONLY = ("RUN_ID", "RUN_DATE", "RESUME")  # a run's, which a view has none of


class View:
    """The view's context, handed to a plugin.py's sources and actions: the project's configuration
    without a role. `env` is as a run's hooks have it, without a run (no RUN_ID); `repo` the core's
    REPO_URL; `name` and `dir` the plugin's; `note(text)` one line shown with the project;
    `token(type)` a token of the project's configuration without a role."""

    def __init__(self, name: str, directory: Path, env: dict, tokens: Tokens):
        self.name = name
        self.dir = Path(directory)
        self.env = {k: v for k, v in env.items() if k not in RUN_ONLY} | {"PLUGIN_NAME": name, "PLUGIN_DIR": str(directory)}
        self.repo = self.env.get("REPO_URL") or ""
        self.notes: list[str] = []
        self.tokens = _tokens(tokens, without_role=True)

    def token(self, kind: str, which: str = "repo", note: bool = True) -> str | None:
        """A token of the authentication type `kind` for the project's configuration without a role,
        from a plugin enabled in it that provides them: the token alone. None where there is none
        (PLG-35) or its provider failed (PLG-36), and a note says why (its first line of complaint),
        unless `note` is false (another source of the plugin's says it)."""
        try:
            token = self.tokens.token(kind, which)
            why = self.tokens.why(kind)
        except TokenError as e:
            token, why = None, e.reason
        if token is None and note:
            self.note(f"Plugin '{self.name}': no {kind} token for the project: {why}")
        return token

    def config(self, filter: str = ".", default=None):
        """A value of the plugin's own section of the project's configuration (plugin_config, CFG-14)."""
        try:
            return plugin_config(self.env, self.name, filter, default)
        except ValueError as e:
            raise Die(str(e)) from None

    plugin_config = config

    def note(self, text) -> None:
        """One line shown with the project: why there is nothing to list (web_note)."""
        self.notes.append(str(text))


def _tokens(tokens, without_role: bool) -> Tokens:
    """The token interface a context is handed: one of the configuration it is made in, never a
    stand-in that would answer "no token" for want of it (PLG-34)."""
    if not isinstance(tokens, Tokens):
        raise TypeError(f"a plugin's context takes the token interface of its configuration (tokens_of), not {tokens!r}")
    if tokens.without_role != without_role:
        raise ValueError("a run's context takes a run's token interface, a view's one without a role (tokens_of)")
    return tokens


def view_env(api: Api, env: dict, tokens: Tokens) -> View:
    return View(api.name, api.dir if api.dir is not None else Path(), env, tokens)


class SourceCall:
    """One call of a plugin.py's source, started at once in a process of its own and killed after
    the source's timeout, with the view's context over `env`; part() is what it gave: its part of
    the view. What failed is a note on it, naming the plugin, the source and why. `tokens`: the
    token interface of the project's configuration without a role (tokens_of)."""

    def __init__(self, api: Api, name: str, env: dict, tokens: Tokens):
        tokens = _tokens(tokens, without_role=True)
        source = api.sources[name]
        self.name = api.name
        self.dir = api.dir
        self.declares_on_status = api.on_status_argv is not None
        self.who = f"Plugin '{api.name}': source '{name}'"

        def call():
            view = view_env(api, env, tokens)
            return {"result": source.fn(view), "notes": view.notes}
        self._started = _start(call, source.timeout)

    def part(self) -> dict:
        try:
            said = _wait(self._started) or {}
        except Exception as e:
            return {**part(self.name, None, self.who), "notes": [f"{self.who}: {_why(e)}"]}
        out = part(self.name, said.get("result"), self.who, self.dir, self.declares_on_status)
        out["notes"] = [*map(str, said.get("notes") or []), *out["notes"]]
        return out


def call_action(api: Api, name: str, env: dict, arg: str, tokens: Tokens) -> None:
    """The plugin's action `name` with `arg`, in a process of its own killed after TIMEOUT: returns
    where it did it; Die with its message where it raised, or it has no such action (PLG-27, PLG-28)."""
    tokens = _tokens(tokens, without_role=True)
    fn = api.actions.get(name)
    if fn is None:
        raise Die(f"Plugin '{api.name}' has no action '{name}'.")

    def call():
        fn(view_env(api, env, tokens), arg)
    try:
        in_process(call, TIMEOUT)
    except Exception as e:
        raise Die(str(e) or type(e).__name__) from None


def part(name: str, result, who: str, directory: Path | None = None, declares_on_status: bool = False) -> dict:
    """What a source of plugin `name` returned, made its part of the project's view, in the shape
    web.sh's calls build (PLG-23): `lists` (sections, each {title, items}: web_list), `run_items`
    (web_run_items), `session_items` (each with its `run_id`: web_session_item), `live` (items each
    with its `run_id`, on that run's running session), `branches` (web_branches), `branches_error`
    (web_branches_failed), `notes` (web_note), `on_status` (a command, as api.on_status takes it,
    relative to the plugin's `directory`: a status command that depends on the project's
    configuration, which register(api) never sees, as a web.sh's web_on_status did; left out, with
    a note, where the plugin `declares_on_status` with api.on_status: PLG-40). An item's
    `on_delete` is stamped with the plugin's name, as web.sh's are. What is not of that shape is
    left out, with a note naming `who`."""
    out = {"lists": [], "run_items": [], "session_items": [], "live": [], "notes": []}
    if result is None:
        return out
    if not isinstance(result, dict):
        out["notes"].append(f"{who}: returned {type(result).__name__}, not its part of the view.")
        return out
    wrong = [k for k in result if k not in PART]
    for key in PART:
        value = result.get(key)
        if value is None:
            continue
        if key == "branches_error":
            if isinstance(value, str):
                out[key] = value
            else:
                wrong.append(key)
        elif key == "on_status" and declares_on_status:
            out["notes"].append(f"{who}: returned a status command (on_status), but its plugin declares one with "
                                "api.on_status: the declared one stands, the source's is left out.")
        elif key == "on_status":
            if isinstance(value, list) and value and all(isinstance(a, str) for a in value):
                argv = list(value)
                if "/" in argv[0] and not os.path.isabs(argv[0]) and directory is not None:
                    argv[0] = str(Path(directory) / argv[0])
                out[key] = {name: argv}
            else:
                wrong.append(key)
        elif key == "notes":
            if isinstance(value, list) and all(isinstance(n, str) for n in value):
                out[key] += value
            else:
                wrong.append(key)
        elif key == "lists":
            if isinstance(value, list) and all(isinstance(s, dict) and isinstance(s.get("title"), str)
                                               and _dicts(s.get("items")) for s in value):
                out[key] = [{**s, "items": _stamped(name, s["items"])} for s in value]
            else:
                wrong.append(key)
        elif _dicts(value):
            out[key] = _stamped(name, value) if key != "live" else list(value)
        else:
            wrong.append(key)
    if wrong:
        out["notes"].append(f"{who}: left out what is not its part of the view: {', '.join(sorted(wrong))}.")
    return out


def _dicts(value) -> bool:
    return isinstance(value, list) and all(isinstance(i, dict) for i in value)


def _stamped(name: str, items: list) -> list:
    """The items, each `on_delete` stamped with the plugin that listed them (as web.sh's _web_items)."""
    return [{**i, "on_delete": {**i["on_delete"], "plugin": name}} if isinstance(i.get("on_delete"), dict) else i
            for i in items]


def in_process(fn, timeout: float):
    """`fn()` in a process of its own (forked, in a process group of its own), killed with whatever
    it started once `timeout` seconds are up: what it returned, which must be JSON. What it raised,
    or its being killed, is raised here (an Exception with why). What it prints goes to stderr."""
    return _wait(_start(fn, timeout))


GRACE = 5  # seconds past a call's deadline its supervisor has to say how it went, before it is killed too
PROGRESS = 5  # seconds each further part of a verdict it began to say may take (it writes as it is read)


def _start(fn, timeout: float) -> tuple[int, int, float, float]:
    """`fn()` started at once under a supervisor of its own, which holds it to `timeout` however
    late its answer is collected: it reads what the call says as it comes (a large answer never
    blocks it), kills it and every process it started at its deadline, and keeps the verdict (what
    it returned, what it raised, or that it timed out) for _wait(). (The supervisor's pid, the pipe
    the verdict comes on, when it started, the timeout.)"""
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    began = time.monotonic()
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the supervisor, which coverage does not follow
        try:
            os.close(r)
            try:
                said = _supervise(fn, timeout, w)
            except BaseException as e:  # noqa: BLE001 - said, whatever it was
                said = json.dumps({"error": f"its supervisor failed: {_why(e)}"}).encode()
            while said:
                said = said[os.write(w, said):]
        finally:
            os._exit(0)
    os.close(w)
    return pid, r, began, timeout


def _supervise(fn, timeout: float, verdict: int) -> bytes:  # pragma: no cover - runs in the supervisor
    """In the supervisor: `fn()` in a worker of its own process group; its verdict, as JSON. What
    the call started is the supervisor's to kill, even where it left the call's process group or
    session (a child subreaper: an orphan of the call's becomes the supervisor's child), and none of
    it ever holds `verdict`, the pipe the supervisor answers on."""
    _prctl(PR_SET_CHILD_SUBREAPER, 1)
    r, w = os.pipe()
    began = time.monotonic()
    pid = os.fork()
    if pid == 0:  # the worker
        try:
            os.close(verdict)  # first, so that nothing it starts holds the supervisor's answer open
            os.close(r)
            _prctl(PR_SET_PDEATHSIG, signal.SIGKILL)  # its supervisor killed (GRACE): it goes too
            os.setpgid(0, 0)
            os.dup2(2, 1)  # stdout is its caller's answer
            sys.stdout = sys.stderr
            try:
                said = json.dumps({"ok": fn()})
            except BaseException as e:  # noqa: BLE001 - whatever it was, its caller says it
                if isinstance(e, TypeError) and "JSON serializable" in str(e):
                    e = TypeError(f"returned what is not JSON ({e})")
                said = json.dumps({"error": _why(e)})
            data = said.encode() + b"\n"  # the end of its answer: JSON as dumped holds no newline
            while data:
                data = data[os.write(w, data):]
        finally:
            for stream in (sys.stdout, sys.stderr):
                try:
                    stream.flush()
                except Exception:  # noqa: BLE001
                    pass
            os._exit(0)
    os.close(w)
    try:
        os.setpgid(pid, pid)  # here too: a kill before the worker got to it still reaches its group
    except OSError:
        pass
    data = b""
    try:
        # Its answer ends with a newline, not with the pipe's end: what it started may hold the pipe.
        while b"\n" not in data:
            ready, _, _ = select.select([r], [], [], max(began + timeout - time.monotonic(), 0))
            if not ready:
                return json.dumps({"error": f"timed out after {timeout:g} s"}).encode()
            chunk = os.read(r, 1 << 16)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(r)
        _kill(pid)
        _kill_children()
    answer = data.split(b"\n", 1)[0]
    return answer if b"\n" in data else json.dumps({"error": "ended without an answer"}).encode()


def _wait(started: tuple[int, int, float, float]):
    """What a call _start() started came to, its supervisor's verdict, however long after the
    call's deadline it is asked for: a verdict begun (decided) is read in full, each part within
    PROGRESS seconds. A supervisor that has not begun to say it GRACE seconds after the deadline, or
    after this began to wait where that is later, is killed, and the call with it."""
    pid, r, began, timeout = started
    cap = max(began + timeout, time.monotonic()) + GRACE
    chunks = []
    try:
        while True:
            if chunks:  # begun: the rest is on its way, however late this asked
                cap = time.monotonic() + PROGRESS
            ready, _, _ = select.select([r], [], [], max(cap - time.monotonic(), 0))
            if not ready:
                raise TimeoutError(f"timed out after {timeout:g} s, and its supervisor did not say so")
            chunk = os.read(r, 1 << 16)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(r)
        _kill(pid)  # once, before it is reaped: gone already, or killed now
    try:
        said = json.loads(b"".join(chunks))
    except ValueError:
        raise RuntimeError("ended without an answer") from None
    if "error" in said:
        raise RuntimeError(said["error"])
    return said.get("ok")


def _why(e: BaseException) -> str:
    """What an exception says, or its kind where it says nothing (KeyboardInterrupt())."""
    return str(e) or type(e).__name__


PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36  # Linux's prctl(2)


def _prctl(option: int, value: int) -> None:  # pragma: no cover - runs in the supervisor and the worker
    """Linux's prctl(2), where there is one; elsewhere nothing."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(option, value, 0, 0, 0)
    except (OSError, AttributeError):
        pass


def _kill_children() -> None:  # pragma: no cover - runs in the supervisor
    """Kills every child of this process, and theirs as each becomes this one's (a subreaper's),
    until none is left; reaps them."""
    for _ in range(100):
        alive = []
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = stat.read_text().rsplit(")", 1)[1].split()
            except (OSError, IndexError):
                continue
            if fields[1] == str(os.getpid()) and fields[0] != "Z":
                alive.append(int(stat.parent.name))
        for child in alive:
            for kill in (os.killpg, os.kill):
                try:
                    kill(child, signal.SIGKILL)
                except OSError:
                    pass
        while True:
            try:
                if os.waitpid(-1, os.WNOHANG)[0] == 0:
                    break
            except ChildProcessError:
                break
        if not alive:
            return
        time.sleep(0.01)


def _kill(pid: int) -> None:
    """The process and what it started (its group), killed if still there, and reaped."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
