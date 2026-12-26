"""Layer 4, the plugin interface, host side: what a plugin.py is handed. Its `register(api)` says what
the plugin does on the host and does nothing itself; what it registers is all the core takes of the
plugin (PLG-14):

    def register(api):
        api.on_start(start)              # the run's host stage, in priority order
        api.after_host_stages(settle)    # once every host stage is done, before the build
        api.on_exit(tidy)                # once the run's container is gone

        api.source("pulls", 60, pulls)   # its part of the project's view, every 2..3600 s (timeout=1..120, 30)
        api.events("pulls", changed)     # changed(previous, current) after each call of it that answers:
                                         # [{name, branch, fields}], the names its manifest's `events` declares
        api.action("close-pr", close_pr) # an item's on_delete, once the page's user said yes
        api.map(jq)                      # a jq filter over the items of the plugins of a lower priority
        api.command("changes", ["host/changes.py"])   # what the web UI runs for the plugin's page
        api.server(["host/vscode.py"])
        api.on_status(["host/notify.py"])
        api.provide_token("github-app", mint, gives)   # the token interface: tokens of a type, for others
        api.provide("forge.merge", merge)  # an operation its manifest's `operations` declares: its action of that name
        api.credential("github-token", 2400, minted)   # a timed credential: minted by the credentials service

    def start(run):                      # the run's context (Run): the host stage's helpers (PLG-21)
        run.pass_value("GH_HOST", run.config(".host", "github.com"))
        run.put_credential("vm-key", key)   # a file of /run/credentials, until removed (remove_credential)
        run.data.put("run", "items", text)  # an entry of the plugin's in the plugin data service (PLG-53)

    def minted(run):                     # a job of the credentials service's, for each run: the credential,
        return run.token("github-app")   # None for none (a JobRun: its env, config, token)

    def pulls(view):                     # the view's context (View): the project's, without a role
        token = view.token("github-app") # None: there is none, and a note says why
        kept = view.data.list("run")     # the plugin's entries of every run: {run: [key, …]}
        return {"run_items": [...], "notes": [...]}

    def mint(request):                   # a provider's: the token alone, None for none of that type here
        ...

    def close_pr(view, arg):             # arg is data; returns, or raises with what failed
        ...

A plugin.py is loaded (load) when a run starts, from the checkout's plugins alone (SEC-28); its
hooks run in the run's host stage, in the run's job, beside every other plugin.py of the
run and its agent.py (SEC-29): the driver interface has plugins_host_stage() run each in its
plugin's turn. What a hook raises, or a `run.die`, stops the run, the plugin named (PLG-16, PLG-22).

A source or an action is called only in the polling service's jobs, which the user's job executor runs (SEC-30:
an action in a process of its own, in_process, killed past its timeout), with the view's context (view_env); what a source returns is made its plugin's part of the view (part), for
the polling service's composer (PLG-23).

A plugin's credentials and tokens are the credentials service's (layer 3): `run.put_credential`
and `run.remove_credential` ask it, as the plugin of the run (`plugin:<name>@<run>`, with the
token its job was handed); a timed credential (`api.credential`) it mints itself, a job of the driver
interface's for each run (JobRun); and its token providers (provide_token) answer `run.token` and
`view.token` there, each mint a job too, in the configuration they are asked in: the run's, or the
project's without a role, only the enabled plugins' of it (PLG-33, PLG-34, CRED-11).

What a plugin keeps on the host is the plugin data service's (layer 3): `run.data` and `view.data`
(Data) put, get, list, remove, append to its entries and give their files' paths, as the plugin of
the run or as its polling job (`plugin:<name>`), each on the plugin's own entries alone (PLG-53).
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
from functools import cache, partial
from pathlib import Path

from common.host import Die, get_logger
from interfaces.service.host import agent as agent_service
from interfaces.service.host import credproxy, delegation
from interfaces.service.host.client import Error as ServiceError, own_token, token_of
from interfaces.service.host.credentials import DEFAULT_TIMEOUT, WHICH, Credentials, TokenError, wrong_declaration
from interfaces.service.host.helpers import Helpers, Refused, tell
from interfaces.service.host.plugin_data import PluginData
from interfaces.service.host.sandbox import held

from .plugins import PLUGIN_PY, Plugin


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a source's, an action's, a command's
SOURCE_SECONDS, SOURCE_TIMEOUT = (2, 3600), (1, 120)  # a source's interval and timeout: whole seconds (PLG-24, PLG-26)
TIMEOUT = 30  # seconds a source's call has unless it says otherwise (PLG-25), and an action's
DECLARED_AT_REGISTER = ("commands", "servers")  # a plugin's, by register(api) alone: never a source's
PART = ("lists", "run_items", "session_items", "live", "branches", "branches_error", "notes", "on_status")  # what a source returns
OPEN = "credentials.open"  # in a run's spec's state: what opens the run on the credentials service, where it is not yet
SERVICE_RUN = "credentials.run"  # in a run's spec's state: the run's id on the services (its RUN_ID and its key's digest)
DATA_OPEN = "plugin-data.open"  # in a run's spec's state: what opens the run on the plugin data service, where it is not yet


class Data:
    """A plugin's entries in the plugin data service (PLG-53, DATA-02, DATA-03), as the caller `open()`
    reaches it as (a PluginData): those of a run (scope "run") or the plugin's own ("plugin"). `run`
    names the run, the run's id on the services: a run's hooks leave it out (their own run), a
    source or an action (the plugin's polling job) names it for an entry of a run, but for `list` of
    the scope "run", which without it answers every run's: {run: [key, …]}. What the service refuses
    raises its error (.kind, .message)."""

    def __init__(self, open_):
        self._open = open_

    def put(self, scope: str, key: str, data: str, run: str | None = None) -> None:
        """`data` (text) kept under `key`, replacing an entry of that key in one step (DATA-02)."""
        self._open().put(scope, key, data, run)

    def get(self, scope: str, key: str, run: str | None = None) -> str | None:
        """The entry's data, None where there is none."""
        return self._open().get(scope, key, run)

    def list(self, scope: str, prefix: str | None = None, run: str | None = None):
        """The scope's keys, sorted; with `prefix`, those that start with it."""
        return self._open().list(scope, prefix, run)

    def remove(self, scope: str, key: str, run: str | None = None) -> None:
        """The entry gone; none there: nothing changes."""
        self._open().remove(scope, key, run)

    def append(self, scope: str, key: str, line: str, run: str | None = None) -> None:
        """`line` added at the entry's end, the entry made where there is none (a log, DATA-03)."""
        self._open().append(scope, key, line, run)

    def runs(self) -> dict:
        """{run: whether it is open} of each run the plugin has an entry of (DATA-13)."""
        return self._open().runs()


class Api:
    """What `register(api)` is handed: each registration in the order it was made."""

    def __init__(self, name: str, directory: Path | None = None, operations: dict | None = None,
                 events: dict | None = None):
        self.name = name
        self.dir = Path(directory) if directory is not None else None  # the plugin's own directory
        self.operations = dict(operations or {})  # what its manifest declares it provides (PLG-68)
        self.declared_events = dict(events or {})  # its manifest's `events`: {source: [name, …]} (PLG-68)
        self.event_fns: dict = {}  # source: its events function fn(previous, current) (PLG-69)
        self.starts: list = []
        self.afters: list = []
        self.exits: list = []
        self.sources: dict = {}   # name: Source
        self.actions: dict = {}   # name: fn(view, arg)
        self.filters: list = []   # ["map", jq filter], in their order (no tie: PLG-67)
        self.commands: dict = {}  # name: argv
        self.server_argv: list | None = None     # its server's argv
        self.on_status_argv: list | None = None  # its status command's argv
        self.providers: list = []  # [(type, mint, gives)]: the token types it provides
        self.provides: list = []   # the operations it provides (its manifest's), each an action of its name
        self.credentials: list = []  # [(name, interval, mint, timeout)]: its timed credentials (PLG-52)

    def on_start(self, fn):
        """`fn(run)` in the run's host stage, in the plugin's turn (priority, then name)."""
        self.starts.append(_function(self.name, "on_start", fn))
        return fn

    def after_host_stages(self, fn):
        """`fn(run)` once every host stage is done, before the image is built, in the order every
        such function was registered in, the agent's agent.py's too (PLG-19)."""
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
        `arg` is the item's, data to check. It succeeds by returning (what it returns, JSON, is the
        action's result: the orchestrator driver's operations answer with it, GH-26); what it raises is
        the message the page shows with the item (PLG-28)."""
        self._name("action", name, self.actions)
        self.actions[name] = _function(self.name, f"action '{name}'", fn)
        return fn

    def events(self, source: str, fn):
        """`fn(previous, current)` after each call of its source `source` that answers (PLG-69, POLL-40):
        the source's previous result and its new one, as it returned them; not called where there is no
        previous result (POLL-41); it returns a list of events, each {name, branch, fields}. A
        source its manifest's `events` does not declare, or that it does not register, is refused (PLG-57)."""
        if source not in self.declared_events:
            raise Die(f"Plugin '{self.name}': attaches an events function to the source {source!r}, for which its "
                      f"manifest's `events` declares no events.")
        if source in self.event_fns:
            raise Die(f"Plugin '{self.name}': attaches an events function to the source '{source}' twice.")
        self.event_fns[source] = _function(self.name, f"events of source '{source}'", fn)
        return fn

    def provide(self, name: str, fn):
        """`fn(view, arg)` provides the operation `name` its manifest's `operations` declares (PLG-55,
        PLG-56, PLG-68): registered as the plugin's action of that name, which the polling service runs
        when a driver asks for the operation on a project (the driver interface's views.provided,
        PLG-58). `arg` is the operation's argument, as data; it returns the operation's answer, or
        raises with what failed (PLG-62). An operation its manifest does not declare is refused (PLG-57)."""
        if name not in self.operations:
            raise Die(f"Plugin '{self.name}': provides the operation {name!r}, which its manifest's `operations` "
                      f"does not declare.")
        self.action(name, fn)
        self.provides.append(name)
        return fn

    def map(self, filter: str):
        """A jq filter rewriting each item of the plugins of a lower priority (PLG-30)."""
        self.filters.append(["map", _filter(self.name, "map", filter)])

    def command(self, name: str, argv):
        """A command run for a run, a job of its executor's (SBX-22), in an empty directory (MIR-07), when the plugin's
        page code asks (PLG-32), the run's id in WEB_RUN_ID; the JSON it prints is the answer. `argv`'s
        first, a path relative to the plugin's directory where it has a slash in it; a last `{arg}`
        stands for the page's argument, which a command without one is refused."""
        self._name("command", name, self.commands)
        self.commands[name] = self._argv(f"command '{name}'", argv)

    def server(self, argv):
        """The plugin's HTTP server for a run (PLG-32), a job of its executor's (SBX-23), which the web server asks for
        on the first request under /plugins/<plugin>/<run id>/ and passes every such request to, behind its own
        guard: run with the run's id in WEB_RUN_ID, its paths under WEB_BASE. On its standard input it finds {"port", "secret"}: it
        listens on that port, prints a line {"host", "port"}, where it is reached, once it accepts connections there, and answers each request
        without the secret in the header X-Claude-Sandbox-Page with 403, for every local user reaches it (SEC-113, SEC-114). Once the run is over it is stopped; what it is to keep for a resumed one it
        keeps in volumes of the plugin's (plugin_volume, SBX-37), which go as the run is deleted for good."""
        if self.server_argv is not None:
            raise Die(f"Plugin '{self.name}': declares a server twice.")
        self.server_argv = self._argv("server", argv)

    def on_status(self, argv):
        """What is run, on this machine, a job of the user's executor (POLL-44), each time a session of the project changes
        status as the page shows it (PLG-32), with {project, run_id, session, url, status, before}
        as JSON on stdin: `status` and `before` are starting, working, idle, question, or null once
        it ended."""
        if self.on_status_argv is not None:
            raise Die(f"Plugin '{self.name}': declares a status command twice.")
        self.on_status_argv = self._argv("on_status", argv)

    # --- the token interface ----------------------------------------------------------------------

    def provide_token(self, kind: str, mint, gives=None, answers=("repo",)):
        """Tokens of the authentication type `kind` for other plugins (PLG-33): `mint(request)`
        returns the token alone (a str), never what it is minted from (TOK-59), or {"token": it,
        "reuse": seconds} where the credentials service may answer later requests of the same
        configuration with it that long (CRED-12), or None where it gives none of that type in the
        request's configuration; what it raises is a failed mint (PLG-36). Each mint is a job of the
        credentials service's (CRED-11). `gives(request)`, optional, says without minting whether it would answer. The
        request (interfaces.service.host.credentials.Request): `type`, `which` ("repo", "all",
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

    # --- timed credentials ------------------------------------------------------------------------

    def credential(self, name: str, interval, mint, timeout=DEFAULT_TIMEOUT):
        """A timed credential (PLG-52): `mint(run)` (run: a JobRun, its configuration, environment and
        token) run by the credentials service as a job of its own for each run the plugin runs in, first
        once every host stage is done, then every `interval` seconds (60 to 86400), killed after
        `timeout` (1 to 120): what it returns (text) is /run/credentials/<name>, None none (CRED-06)."""
        self.credentials = declare_credential(f"Plugin '{self.name}'", self.credentials, name, interval, mint, timeout)
        return mint

    def _name(self, what: str, name, taken: dict) -> None:
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Die(f"Plugin '{self.name}': a {what}'s name is letters, digits, '.', '_' and '-', not {name!r}.")
        if name in taken:
            raise Die(f"Plugin '{self.name}': registers the {what} '{name}' twice.")

    def _argv(self, what: str, argv) -> list[str]:
        command = _command(argv, self.dir)
        if command is None:
            raise Die(f"Plugin '{self.name}': {what} takes a command as a list of strings, not {argv!r}.")
        return command

    def declarations(self) -> dict:
        """What the view carries of the plugin's to the web UI: its commands, its server and its
        status command, by the plugin's name."""
        return {"commands": {self.name: dict(self.commands)} if self.commands else {},
                "servers": {self.name: self.server_argv} if self.server_argv else {},
                "on_status": {self.name: self.on_status_argv} if self.on_status_argv else {}}


class Source:
    """A registered source: its name, interval and timeout (seconds) and function."""

    def __init__(self, name: str, seconds: int, timeout: int, fn):
        self.name, self.seconds, self.timeout, self.fn = name, seconds, timeout, fn


def declare_credential(who: str, declared: list, name, interval, mint, timeout) -> list:
    """`declared` with the timed credential `name`, held to CRED-04 and CRED-07: what is wrong raises,
    naming `who` and the credential (PLG-16)."""
    wrong = wrong_declaration(name, interval, timeout)
    if wrong:
        raise Die(f"{who}: {wrong}.")
    if not callable(mint):
        raise Die(f"{who}: timed credential '{name}' takes a function, not {mint!r}.")
    if any(n == name for n, *_ in declared):
        raise Die(f"{who}: declares the timed credential '{name}' twice.")
    return [*declared, (name, int(interval), mint, int(timeout))]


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
    api = Api(plugin.name, root / plugin.name, plugin.operations, plugin.events)
    try:
        spec = importlib.util.spec_from_file_location(f"sandbox_plugin_{re.sub(r'[^0-9A-Za-z_]', '_', plugin.name)}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        register = getattr(module, "register", None)
        if not callable(register):
            raise Die(f"Plugin '{plugin.name}': its {PLUGIN_PY} has no register(api).")
        register(api)
        for source in api.event_fns:
            if source not in api.sources:
                raise Die(f"Plugin '{plugin.name}': attaches an events function to the source '{source}', "
                          f"which it does not register.")
    except Die:
        raise
    except Exception as e:
        get_logger("plugins").debug(f"plugin {plugin.name}: register(api) failed", exc_info=True)  # LOG-06: the trace at debug
        raise Die(f"Plugin '{plugin.name}': register(api) failed: {e or 'it failed without saying why'}") from e
    return api


def plugins_host_stage(spec, enabled: list[Plugin], loaded: dict, root: Path, env: dict) -> None:
    """Each enabled plugin's host stage (`enabled`: the run's, in priority order, ties by name), in
    the run's spec `spec`: its plugin.py's (`loaded`: {name: its Api}) later hooks registered, then
    its on_start hooks run, all in this process (SEC-29), with the stage's environment `env`. Which
    entries each one added is the spec's to keep, for plugin_spec. A plugin without a plugin.py hands
    nothing, but has its turn all the same: a sibling still takes its container stages (plugin_siblings)."""
    for plugin in enabled:
        with spec.own(plugin.name, f"Plugin '{plugin.name}'"):
            if plugin.name in loaded:
                _host_stage(loaded[plugin.name], root / plugin.name, env, spec, enabled)


def providers_of(loaded: dict) -> list[dict]:
    """The token providers of a configuration's enabled plugin.py ones (`loaded`, in priority order),
    as the credentials service learns them (CRED-13): {plugin, type, answers, gives}."""
    return [{"plugin": name, "type": kind, "answers": list(answers), "gives": gives is not None}
            for name, api in loaded.items() for kind, _, gives, answers in api.providers]


def _host_stage(api: Api, directory: Path, env: dict, spec, enabled: list) -> None:
    """One plugin.py's turn in the host stage (it owns the spec meanwhile): its later hooks
    registered, in their order among everybody's, then its on_start ones."""
    run = Run(spec, api.name, directory, {**env, "PLUGIN_NAME": api.name, "PLUGIN_DIR": str(directory)}, enabled)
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
    the host stage's helpers (PLG-21). `env` is the stage's environment
    (what the core hands every stage, the plugin's own settings, this machine's), `name` and `dir`
    the plugin's. The pass_ helpers, sibling_pass, runtime, register_container, after_host_stages (`fn()`),
    on_exit (`fn()`) and die are the service client's (helpers.py); a later hook sees `env` as it is
    then. `put_credential`, `remove_credential`, `token` and `has_token` ask the credentials service,
    as the plugin of the run (`kind`: or the agent); `data` is its entries in the plugin data service."""

    def __init__(self, spec, name: str, directory: Path, env: dict, plugins=(), who: str = "", kind: str = "plugin"):
        super().__init__(spec, who or f"Plugin '{name}'", env)
        self.name = name
        self.dir = Path(directory)
        self.kind = kind
        self.plugins = list(plugins)  # the run's enabled plugins, in priority order

    # --- the credentials service, as the plugin (or the agent) of the run --------------------------

    def _identity(self) -> str:
        return f"{self.kind}:{self.name}@{self.spec.state.get(SERVICE_RUN) or self.env.get('RUN_ID', '')}"

    def identity(self) -> str:
        """The caller its hooks' helpers are on the services: `plugin:<name>@<run>` (or the agent's)."""
        return self._identity()

    def _credentials(self) -> Credentials:
        """The credentials service as this plugin of the run (SVC-25), the run opened on it first
        where it is not yet."""
        opener = self.spec.state.get(OPEN)
        if opener is not None:
            opener()
        try:
            return Credentials(token_of(self._identity(), self.env), self.env)
        except ServiceError as e:
            self.die(e.message)

    def _ask(self, what: str, fn):
        try:
            return fn(self._credentials())
        except TokenError:
            raise
        except ServiceError as e:
            raise ServiceError(e.kind, f"{what}: {e.message}") from None

    @property
    def data(self) -> Data:
        """The plugin's entries in the plugin data service, as the plugin of the run (PLG-53)."""
        return Data(self._plugin_data)

    def _plugin_data(self) -> PluginData:
        """The plugin data service as this plugin of the run (SVC-25), the run opened on it first
        where it is not yet."""
        opener = self.spec.state.get(DATA_OPEN)
        if opener is not None:
            opener()
        try:
            return PluginData(token_of(self._identity(), self.env), self.env)
        except ServiceError as e:
            self.die(e.message)

    def put_credential(self, name: str, data: str) -> None:
        """`data` (text) as /run/credentials/<name>, replacing one of that name in one step, in place
        once this returns (CRED-02). What the service refuses raises its error (.kind, .message):
        a bad name or data (CRED-04), another's credential (CRED-05)."""
        self._ask("put_credential", lambda c: c.put(name, data))

    def remove_credential(self, name: str) -> None:
        """/run/credentials/<name> gone; none there: nothing changes (CRED-03)."""
        self._ask("remove_credential", lambda c: c.remove(name))

    def token(self, kind: str, which: str = "repo") -> str | None:
        """A token of the authentication type `kind` for the run (`which`: "repo", "all",
        "granted", or "host": where its tokens are for), from a plugin enabled in the run that provides them: the token alone, None where
        none does (PLG-35). What a provider that fails said is raised (TokenError: its message all of
        it, its `reason` the first line, PLG-36), so a credential minted with it fails as its first
        mint or a refresh does."""
        if which not in WHICH:
            raise ValueError(f"a token is one of {', '.join(WHICH)}, not {which!r}")
        return self._ask("token", lambda c: c.token(kind, which))

    def has_token(self, kind: str) -> bool:
        """Whether a plugin enabled in the run gives tokens of type `kind`, minting nothing (GH-11)."""
        return self._ask("has_token", lambda c: c.has_token(kind))

    def token_fd(self) -> int:
        """The plugin's token for a process it starts (the gcp-vm broker), on a descriptor that
        process inherits (SVC-32: never on its command line): the read end of a pipe holding it,
        which the caller hands the process (pass_fds) and closes."""
        token = self._credentials().client.token
        opener = self.spec.state.get(DATA_OPEN)  # the process may keep entries with it too (the broker's items)
        if opener is not None:
            opener()
        r, w = os.pipe()
        os.write(w, token.encode())
        os.close(w)
        os.set_inheritable(r, True)
        return r

    def config(self, filter: str = ".", default=None):
        """A value of the plugin's own section of the run's configuration (`.plugins["<name>"]`),
        by a jq filter relative to it: any JSON value, `default` where it is null or missing
        (plugin_config, CFG-14)."""
        try:
            return plugin_config(self.env, self.name, filter, default)
        except ValueError as e:
            self.die(str(e))

    plugin_config = config

    # --- beside the sandbox ---------------------------------------------------------------------

    def start_process(self, name: str, command, files=(), serves: int | None = None) -> str:
        """A program that outlives the hook, in a container of its own, where it finds the environment of the run's job, its token as every program of a
        plugin's does, and a way out: `command`, a list, its first word a path in the plugin's own directory. `files` names variables of the
        environment: what the run's plan has at the path each holds, a file or a directory, the process finds there too, with what that names, and as it is renewed
        (USR-13); one that names nothing of the plan adds nothing. `serves`: the port at which it serves the agent, which reaches it at the plugin's name and has the
        secret `plugin-<the plugin's>` at /run/claude-sandbox, the process the same as `secret` there (SBX-39): it is to carry nothing out for who does not bring it
        (SEC-115). Its container's name, for runtime()'s workload.inspect and workload.log. Once the session ends it gets a SIGTERM, and has 30 s (SBX-38)."""
        argv = _command(command, self.dir)
        if argv is None:
            raise Refused(f"{self.who}: start_process takes a command as a list of strings, not {command!r}.")
        return self._service("start_process").start_process(name, argv, held([self.env.get(var) for var in files]), serves)

    def plugin_siblings(self) -> list[str]:
        """The enabled plugins that declare "sibling": true and whose host stage ran already."""
        remote = self.spec.remote(self)
        if remote is not None:  # the sandbox service's op (SBX-08)
            return tell(remote, "plugin_siblings")
        return [p.name for p in self.plugins if p.sibling and self.spec.staged(p.name)]

    def plugin_spec(self, *names: str) -> list[str]:
        """What those plugins' host stages hand a sibling: the entries they passed through
        sibling_pass, or, a plugin that never called it, those it handed the sandbox. Only a plugin
        whose host stage ran already (an enabled one of a lower priority)."""
        remote = self.spec.remote(self)
        if remote is not None:  # the sandbox service's op (SBX-08)
            return tell(remote, "plugin_spec", names=[str(n) for n in names])
        for name in names:
            if not self.spec.staged(name):
                raise Refused(f"{self.who} wants what '{name}' hands the sandbox, but '{name}' is not enabled or comes after it.")
        return self.spec.spec_of(*names)

    def agent_home_spec(self) -> list[str]:
        """What the agent's home stage handed the sandbox (the agent service's: its home, never its
        login), for a container of the run's beside it to take too, as plugin_spec gives a sibling
        plugin's (dev-server's demo with agentHome, DEV-66)."""
        return agent_service.agent_home_spec(self)

    def credential_proxy_serve(self, instance: str, routes) -> str:
        """The core credential proxy for these routes (a list, or its JSON): its directory."""
        return credproxy.credential_proxy_serve(self, instance, routes)

    def delegation_serve(self, max_sessions=None, roles=None) -> None:
        """The delegation contract for the run's agent (the delegation service's)."""
        delegation.delegation_serve(self, max_sessions, roles)

    def agent_auth_provide(self) -> None:
        """Says the plugin brings the agent's credentials: the agent's own host stage asks for none."""
        agent_service.agent_auth_provide(self)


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
    `token(type)` a token of the project's configuration without a role, which the credentials
    service answers for the polling job of the plugin (`plugin:<name>`) of project `project`; `data` the plugin's entries in the plugin data service."""

    def __init__(self, name: str, directory: Path, env: dict, project: str = ""):
        self.name = name
        self.dir = Path(directory)
        self.env = {k: v for k, v in env.items() if k not in RUN_ONLY} | {"PLUGIN_NAME": name, "PLUGIN_DIR": str(directory)}
        self.repo = self.env.get("REPO_URL") or ""
        self.notes: list[str] = []
        self.project = project

    @property
    def data(self) -> Data:
        """The plugin's entries in the plugin data service, as its polling job (`plugin:<name>`):
        those of every run, naming the run, and its own (PLG-53, DATA-05)."""
        return Data(lambda: PluginData(self._token(), self.env))

    def _token(self) -> str:
        """Its polling job's token (SVC-45)."""
        return token_of(f"plugin:{self.name}")

    def token(self, kind: str, which: str = "repo", note: bool = True) -> str | None:
        """A token of the authentication type `kind` for the project's configuration without a role,
        from a plugin enabled in it that provides them: the token alone. None where there is none
        (PLG-35) or its provider failed (PLG-36), and a note says why (its first line of complaint),
        unless `note` is false (another source of the plugin's says it)."""
        if which not in WHICH:
            raise ValueError(f"a token is one of {', '.join(WHICH)}, not {which!r}")
        try:
            said = Credentials(self._token(), self.env).answer(kind, which, self.project)
            token, why = said["token"], said.get("why") or ""
        except ServiceError as e:
            token, why = None, TokenError(self.name, e.message).reason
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
        """One line shown with the project: why there is nothing to list."""
        self.notes.append(str(text))


def view_env(api: Api, env: dict, project: str = "") -> View:
    return View(api.name, api.dir if api.dir is not None else Path(), env, project)


class JobRun:
    """The run's context a timed credential's mint is handed (CRED-06), in a job of the credentials
    service's: the run's configuration and environment (`env`, `config`), the plugin's (or agent's)
    `name` and `dir`, and the token interface as the plugin of the run (`token`, `has_token`)."""

    def __init__(self, name: str, directory: Path, env: dict, kind: str = "plugin"):
        self.name, self.dir, self.kind = name, Path(directory), kind
        self.env = {**env, "PLUGIN_NAME": name, "PLUGIN_DIR": str(directory)} if kind == "plugin" else dict(env)
        self.who = f"{kind.capitalize()} '{name}'"

    def _credentials(self) -> Credentials:
        own = own_token()  # the job's, of the plugin (or the agent) of this run (SVC-45)
        if own is None:  # else the driver's would be taken
            raise TokenError(self.name, "this process was handed no token")
        return Credentials(own, self.env)

    def token(self, kind: str, which: str = "repo") -> str | None:
        """As Run.token: the token, None where no provider answers; TokenError where it failed."""
        if which not in WHICH:
            raise ValueError(f"a token is one of {', '.join(WHICH)}, not {which!r}")
        return self._credentials().token(kind, which)

    def has_token(self, kind: str) -> bool:
        return self._credentials().has_token(kind)

    def config(self, filter: str = ".", default=None):
        try:
            return plugin_config(self.env, self.name, filter, default)
        except ValueError as e:
            raise Die(str(e)) from None

    plugin_config = config

    def die(self, message: str):
        raise Die(f"{self.who}: {message}")


def part(name: str, result, who: str, directory: Path | None = None, declares_on_status: bool = False) -> dict:
    """What a source of plugin `name` returned, made its part of the project's view, in the shape
    PLG-23 gives it: `lists` (sections, each {title, items}), `run_items`, `session_items` (each
    with its `run_id`), `live` (items each with its `run_id`, on that run's running session),
    `branches`, `branches_error`, `notes`, `on_status` (a command, as api.on_status takes it, relative to the
    plugin's `directory`: a status command that depends on the project's configuration, which
    register(api) never sees; left out, with a note, where the plugin `declares_on_status` with
    api.on_status: PLG-40). An item's `on_delete` is stamped with the plugin's name. What of those
    keys is not of its shape is left out, with a note naming `who`; any other key is kept as it was
    returned, for the clients that take it (PLG-23)."""
    out = {"lists": [], "run_items": [], "session_items": [], "live": [], "notes": []}
    if result is None:
        return out
    if not isinstance(result, dict):
        out["notes"].append(f"{who}: returned {type(result).__name__}, not its part of the view.")
        return out
    wrong = [k for k in result if k in DECLARED_AT_REGISTER]
    out.update({k: v for k, v in result.items() if k not in PART and k not in DECLARED_AT_REGISTER})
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
            command = _command(value, directory)
            if command is not None:
                out[key] = {name: command}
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


def _command(argv, directory: Path | None) -> list[str] | None:
    """A plugin's command, a relative path as its first word taken in the plugin's `directory`; None
    where `argv` is not a command (a non-empty list or tuple of strings)."""
    if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(a, str) for a in argv):
        return None
    argv = list(argv)
    if "/" in argv[0] and not os.path.isabs(argv[0]) and directory is not None:
        argv[0] = str(Path(directory) / argv[0])
    return argv


def _dicts(value) -> bool:
    return isinstance(value, list) and all(isinstance(i, dict) for i in value)


def _stamped(name: str, items: list) -> list:
    """The items, each `on_delete` stamped with the plugin that listed them."""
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
    prctl = _prctl()  # here, before the fork: the supervisor and the worker take no lock of another thread's (#310)
    began = time.monotonic()
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the supervisor, which coverage does not follow
        try:
            os.close(r)
            try:
                said = _supervise(fn, timeout, w, prctl)
            except BaseException as e:  # noqa: BLE001 - said, whatever it was
                said = json.dumps({"error": f"its supervisor failed: {_why(e)}"}).encode()
            while said:
                said = said[os.write(w, said):]
        finally:
            os._exit(0)
    os.close(w)
    return pid, r, began, timeout


def _supervise(fn, timeout: float, verdict: int, prctl) -> bytes:  # pragma: no cover - runs in the supervisor
    """In the supervisor: `fn()` in a worker of its own process group; its verdict, as JSON. What
    the call started is the supervisor's to kill, even where it left the call's process group or
    session (a child subreaper: an orphan of the call's becomes the supervisor's child), and none of
    it ever holds `verdict`, the pipe the supervisor answers on. `prctl` is _prctl()'s, resolved
    before the fork."""
    prctl(PR_SET_CHILD_SUBREAPER, 1)
    r, w = os.pipe()
    began = time.monotonic()
    pid = os.fork()
    if pid == 0:  # the worker
        try:
            os.close(verdict)  # first, so that nothing it starts holds the supervisor's answer open
            os.close(r)
            prctl(PR_SET_PDEATHSIG, signal.SIGKILL)  # its supervisor killed (GRACE): it goes too
            os.setpgid(0, 0)
            os.dup2(2, 1)  # stdout is its caller's answer
            # Streams of its own on stderr: another thread may have held sys.stderr's lock at the fork.
            sys.stdout = sys.stderr = open(2, "w", encoding=getattr(sys.stderr, "encoding", None) or "utf-8",
                                           errors="backslashreplace", buffering=1, closefd=False)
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
    chunks: list[bytes] = []
    try:
        # Its answer ends with a newline, not with the pipe's end: what it started may hold the pipe. Looked for in what
        # came last alone: an answer may be tens of MiB.
        while not chunks or b"\n" not in chunks[-1]:
            ready, _, _ = select.select([r], [], [], max(began + timeout - time.monotonic(), 0))
            if not ready:
                return json.dumps({"error": f"timed out after {timeout:g} s"}).encode()
            chunk = os.read(r, 1 << 16)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(r)
        _kill(pid)
        _kill_children()
    data = b"".join(chunks)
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


@cache
def _prctl():
    """`prctl(option, value)`: Linux's prctl(2), where there is one; elsewhere a call that does
    nothing. Resolved (ctypes imported, the C library's function looked up) in the process that
    forks a call's supervisor, before it does (#310): a fork copies the forking thread alone, so a
    lock another thread held then (an import's, the dynamic loader's) stays held in the child for
    good, and a supervisor that imported or loaded anything there could wait on it forever."""
    try:
        import ctypes
        fn = ctypes.CDLL(None).prctl
    except (OSError, AttributeError):
        return lambda option, value: None
    return lambda option, value: fn(option, value, 0, 0, 0)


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
