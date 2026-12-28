"""Layer 4, the sandbox service's typed wrappers on the service interface's client half (SVC-47,
SVC-48): how the driver interface (layer 5) reaches the sessions and a run's spec, and how a run's job
calls back. No client starts the service's daemon: it is in its container (INST-142, SVC-08).

    c = Client()                 the sandbox service at its address (SVC-71), as the driver
    c.start(args=…, env=…, …)    {"session": summary, "new": whether it is}
    c.list(), c.get(id), c.snapshot(id), c.prompt(id, …), c.tell(id, command), c.side(id, …),
    c.stop(id), c.remove(id)
    c.run_plugins(run)           the plugins an open run (its id on the services) started with,
                                 None where none is open
    for message in c.attach(id): …     the snapshot first ({"ok": …}), then {"event": …}; of a
                                       terminal session {"o": base64}, and the stream takes send()
    for message in c.watch(): …        every summary first ({"ok": […]}), then {"session"|"gone": …}

    r = RunSandbox(token, env)   a run on it: the driver's (no token: open_run, hold_run, host_stages, run_container, close_run; a
                                 plugin's page_command and page_server: SBX-22..SBX-24) or
                                 a run's job's (turn, staged, exit_wait; each helper of its hooks:
                                 helpers.py), or a plugin's own process's (runtime, register_container, start_process)

    s = Settings(env)            what the user has entered but the authentications (USR-19): s.read(what), s.save(what, value), s.remove(what); what each is:
                                 driver/host/settings.py. Error where refused
    Entering(token, env).entered()   the same for the stack's executor (USR-04): {held: {name: what it holds}, versions: {name: its version}}
    k = Records(env)             what the driver interface keeps (SBX-17..SBX-19): k.get(collection, key),
                                 k.list(collection), k.put(collection, key, value, *expect),
                                 k.remove(collection, key, *expect), k.sweep(). Error where refused

A refusal of a Client's is the sessions' own exception: NotFound, Conflict, ValueError; anything else Failed.
"""
from __future__ import annotations

import base64
import os

from services.interface.wire import ADDRESSES, HANDED, SESSION, handed  # noqa: F401  what a process of a run's own containers is told of itself, and handed
from services.sandbox.host.planned import FURTHER, PLACE, held, laid_out  # noqa: F401  where in a plan what is renewed lies; its files, in a container that was handed them
from services.sandbox.host.sessions import (EFFORT, MODEL, RUN_ID, Conflict, NotFound,  # noqa: F401  what a driver
                                            pictures)  # hears a refusal as, and checks a first message with

from . import client as interface
from .client import TOKEN_VARIABLE, Error, own_token

SERVICE = "sandbox"  # its name (SVC-71)
BUILD = 3600.0  # seconds an image's build may take, a page server's among them
STARTED = 30.0  # seconds the service has to take a run's process's asking for its container
PAGE = 60.0  # seconds a page command may take: its own 20 (SBX-22), and its executor's 10 to be there


class Failed(Exception):
    """The daemon could not be reached, or what it was asked failed."""


def _error(e: Error) -> Exception:
    """The service's error as the sessions' own exception (NotFound, Conflict, ValueError) or Failed."""
    kind = {"not_found": NotFound, "conflict": Conflict, "bad_request": ValueError}.get(e.kind, Failed)
    return kind(e.message)


class Stream:
    """What an op that goes on says (attach, watch), message by message, until it ends or is closed:
    the snapshot as {"ok": …}, then each event as the session's own message ({"event": …}, {"o": …},
    {"session": …}, {"gone": …}), then {"end": true}."""

    def __init__(self, stream: interface.Stream):
        self.stream = stream

    def send(self, message) -> bool:
        """A line of this client's own, for a stream that takes them (a terminal session's: what was
        typed, the terminal's size). Whether it went: not to a daemon that is gone."""
        return self.stream.send(message)

    def __iter__(self):
        for message in self.stream:
            if isinstance(message, dict) and "event" in message and isinstance(message["event"], dict):
                yield message["event"]
            elif isinstance(message, dict) and "error" in message:
                return
            else:
                yield message

    def close(self) -> None:
        self.stream.close()


class Client:
    """The sandbox service as the driver, at its address in `env`: its sessions (SBX-07)."""

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.service = interface.Client(SERVICE, None, self.env)

    def call(self, op, **args):
        try:
            return self.service.call(op, **args)
        except Error as e:
            raise _error(e) from None

    def stream(self, op, **args) -> Stream:
        try:
            return Stream(self.service.stream(op, **args))
        except Error as e:
            raise _error(e) from None

    # --- what it is asked --------------------------------------------------------------------------

    def start(self, *, args=None, env=None, directory=None, run_id="", info=None, prompt=None, title="", size=None, effort=None, **session):
        """The run that run.sh's arguments `args` ask for, started with the environment `env` (in `directory`, where that tells which run it is), which the service has
        worked out by the stack's executor (USR-02): ValueError with why where there can be none. `session`: the tests' alone, for a session that is
        no run: its `argv`, and its ui, key, meta, model and locks."""
        try:
            return self.service.call("start", args=None if args is None else [str(a) for a in args], env=env, directory=directory, run_id=run_id,
                                     info=info or {}, prompt=prompt, title=title, size=list(size) if size is not None else None, effort=effort, **session)
        except Error as e:
            raise (ValueError(e.message) if e.kind == "refused" else _error(e)) from None

    def list(self):
        return self.call("list")

    def get(self, sid):
        return self.call("get", id=sid)

    def snapshot(self, sid):
        return self.call("snapshot", id=sid)

    def prompt(self, sid, text, images=None, files=None, nonce=None):
        return self.call("prompt", id=sid, text=text, images=images, files=files, nonce=nonce)

    def tell(self, sid, command):
        if not isinstance(command, dict):
            raise ValueError("a command is an object with its type")
        return self.call("tell", id=sid, command=command)

    def side(self, sid, side, text, close=False):
        return self.call("side", id=sid, side=None if side is None else str(side), text=text, close=close)["id"]

    def stop(self, sid):
        return self.call("stop", id=sid)

    def remove(self, sid):
        return self.call("remove", id=sid)

    def log(self, sid) -> list[dict]:
        """SBX-60: [{container, log}], the end of the log of each of the run's own containers."""
        return self.call("log", id=sid)

    def attach(self, sid, **from_):
        """A session's conversation and what follows. Of a terminal's, `most` bytes of what it
        printed last come first (all of it with most=None), or what it printed from its byte
        `since` on, and the stream takes send()."""
        if "most" in from_ and from_["most"] is None:
            from_["most"] = -1  # all of it
        return self.stream("attach", id=sid, **from_)

    def watch(self):
        return self.stream("watch")

    def run_plugins(self, run: str) -> list[str] | None:
        """The plugins the open run `run` (its id on the services) started with, its role's
        included: what its open_run's environment said (ENABLED_PLUGINS), as the service answers it
        while the run is open. None where no such run is open."""
        return self.call("run_plugins", run=run) if run else None


class Settings:
    """The settings as the sandbox service keeps them and has the stack's executor check them (USR-19), as the driver."""

    def __init__(self, env=None):
        self.client = interface.Client(SERVICE, None, env)

    def settings(self, **what):
        return self.client.call("settings", **what)

    def read(self, what: str):
        return self.settings(read=what)

    def save(self, what: str, value: dict) -> None:
        self.settings(save=what, value=value)

    def remove(self, what: str) -> None:
        self.settings(remove=what)


class Entering:
    """What the user has entered as the sandbox service keeps it, for the stack's executor (USR-04), whose `token` it is."""

    def __init__(self, token: str, env=None, wait: float | None = None):
        self.client = interface.Client(SERVICE, token, env, wait)

    def entered(self) -> dict:
        return self.client.call("entered")

    def changes(self, names: list):
        """`.first`: {name: its version} of these; then {"changed", "version"} each time one is another."""
        return self.client.stream("changes", names=names)


class Records:
    """The records the sandbox service keeps for the driver interface (SBX-17), of the HOME of `env`: a record is
    {"value", "version"}; `expect` a version it must still have, or None: that there is none yet (SBX-18)."""

    def __init__(self, env=None):
        self.client = interface.Client(SERVICE, None, env)

    def records(self, op: str, collection: str, **fields):
        return self.client.call("records", op=op, args={"collection": collection, **fields})

    @staticmethod
    def _expecting(expect) -> dict:
        return {"expect": expect[0]} if expect else {}

    def get(self, collection: str, key: str) -> dict | None:
        return self.records("record.get", collection, key=[key])

    def list(self, collection: str) -> list:
        """Each {"key": [key], "value", "version"}, or {"key", "error"} for one that cannot be read."""
        return self.records("record.list", collection)

    def put(self, collection: str, key: str, value, *expect) -> str:
        """Its new version."""
        return self.records("record.put", collection, key=[key], value=value, **self._expecting(expect))

    def remove(self, collection: str, key: str, *expect) -> bool:
        return self.records("record.remove", collection, key=[key], **self._expecting(expect))

    def sweep(self) -> interface.Stream:
        """The sweep of the kept runs held until the stream is closed (SBX-19); Error of the kind conflict
        while another holds it."""
        return self.client.stream("sweep")


class RunSandbox:
    """A run on the sandbox service, as the caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = interface.Client(SERVICE, token, env)

    def call(self, op: str, /, **args):
        return self.client.call(op, **args)

    @classmethod
    def own(cls, env=None) -> "RunSandbox":
        """As the plugin of the run whose token this process was handed (SVC-32, SVC-67): a program a
        plugin's hook started, a page command or a server of a plugin."""
        env = dict(os.environ if env is None else env)
        token = own_token(env)
        if token is None:
            raise Error("refused", f"no service token in {TOKEN_VARIABLE}: this program is a plugin's, run for a run")
        return cls(token, env)

    # --- the driver's -------------------------------------------------------------------------------

    def open_run(self, run: str, env: dict, plugins: list | None = None, agent: str | None = None,
                 executor: list | None = None, session: str | None = None) -> dict:
        """Opens the run (SVC-34) of the session `session`, its job executor started where `executor` names the driver interface's
        command, and the run's job under it (JOB-02, SBX-01): {"dir": its directory}."""
        return self.client.call("open_run", run=run, env=env, plugins=plugins, agent=agent, executor=executor, session=session)

    def hand_plan(self, plan: dict) -> str:
        """The files of the plan of a run whose process no session has: the id to open the run with, as a session's."""
        return self.client.call("hand_plan", plan=plan)["session"]

    def declarations(self, run: str, wait: int = 30) -> dict | None:
        """What the run's job's plugins and agent declare once loaded ({credentials, providers}), None until then."""
        return self.client.call("declarations", run=run, wait=wait)

    def go(self, run: str) -> None:
        """The run's job's hooks may run now."""
        self.client.call("go", run=run)

    def host_stages(self, run: str, wait: int = 30) -> bool | None:
        """Whether its job's host stages are done, None until then; Error with why where one stopped the run."""
        return self.client.call("host_stages", run=run, wait=wait)

    def run_container(self, run: str, tty: bool, size=None, start: dict | None = None, known: dict | None = None) -> interface.Stream:
        """Asked for the run's container (SBX-03), as often as a daemon went meanwhile: its image built, its container started, what it prints
        from the bytes `start` on, and what the stream is sent handed to it (SBX-10; services/sandbox/host/sandbox.py's Carried); `known`: {projects,
        groups} there are (INST-136)."""
        return interface.Client(SERVICE, self.client.token, self.client.env, wait=0, timeout=STARTED).stream(
            "run_container", run=run, tty=tty, size=list(size) if size else None, start=start, known=known)

    def close_run(self, run: str, why: str | None = None) -> None:
        """The run over (SVC-35): answered once its job's on_exit hooks have run (SBX-04). `why`: its
        start was abandoned, and why, which the service logs (LOG-18)."""
        self.client.call("close_run", run=run, **({"why": why} if why else {}))

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    def page_command(self, run: str, plugin: str, name: str, arg: str | None = None):
        """The JSON the plugin's page command `name` prints for the run (SBX-22), `arg` in place of a last `{arg}`."""
        return interface.Client(SERVICE, self.client.token, self.client.env, timeout=PAGE).call(
            "page_command", run=run, plugin=plugin, name=name, arg=arg)

    def page_server(self, run: str, plugin: str) -> dict:
        """Where the plugin's page server for the run is reached ({"host", "port", "secret"}), started where it does not run (SBX-23)."""
        return interface.Client(SERVICE, self.client.token, self.client.env, timeout=BUILD).call("page_server", run=run, plugin=plugin)

    def runtime_ready(self) -> bool:
        """Whether what runs the containers answers (after a boot it may take a while)."""
        return bool(self.client.call("runtime_ready"))

    def remove_container(self, container: str) -> bool:
        """The run's container `container` removed, running or not: whether there was one."""
        return bool(self.client.call("remove_container", container=container))

    # --- a run's plugins' and agent's: what their hooks hand the sandbox (SBX-08) -------------------------

    def pass_env(self, values: dict) -> None:
        self.client.call("pass_env", values=values)

    def pass_value(self, name: str, value: str) -> None:
        self.client.call("pass_value", name=name, value=value)

    def pass_volume(self, volume: str, container_dir: str, read_only: bool = False) -> None:
        self.client.call("pass_volume", volume=volume, container_dir=container_dir, read_only=read_only)

    def pass_files(self, container_dir: str, files: dict) -> str:
        """`files` {name: base64} (PLG-70): the secret they are in."""
        return self.client.call("pass_files", container_dir=container_dir, files=files)

    def plugin_volume(self, name: str) -> str:
        return self.client.call("plugin_volume", name=name)

    def pass_feature(self, name: str) -> None:
        self.client.call("pass_feature", name=name)

    def pass_build_arg(self, name: str, value: str) -> None:
        self.client.call("pass_build_arg", name=name, value=value)

    def pass_data_dir(self, container_dir: str, read_only: bool = False) -> dict:
        return self.client.call("pass_data_dir", container_dir=container_dir, read_only=read_only)

    def sibling_pass(self, helper: str | None = None, args: list | None = None):
        """Of pass_files: the secret they are in; else nothing."""
        return self.client.call("sibling_pass", helper=helper, args=args)

    def runtime(self, op: str, args: dict | None = None):
        """Operation `op` of the runtime port with the fields `args` (SBX-11): its answer."""
        client = self.client if op != "image.build" else interface.Client(SERVICE, self.client.token, self.client.env, timeout=BUILD)
        return client.call("runtime", op=op, args=dict(args or {}))

    def register_container(self, spec: dict) -> str:
        """A container started and tied to the run's session (SBX-13), `outbound` in it: with a way out (NET-04), `served`: reached by
        the web UI (NET-03): its name."""
        return self.client.call("register_container", spec=dict(spec))

    def start_process(self, name: str, command: list, files: dict | None = None, serves: int | None = None) -> str:
        """The program `command` in a container of its own (SBX-38), handed `files` of the run's plan, {path in it: bytes}: the container's name."""
        return self.client.call("start_process", name=name, command=list(command), serves=serves,
                                files={path: base64.b64encode(data).decode() for path, data in (files or {}).items()})

    # --- the run's job's -----------------------------------------------------------------------------

    def turn(self, owner: str | None = None, label: str | None = None, siblings: bool | None = None) -> None:
        self.client.call("turn", owner=owner, label=label, siblings=siblings)

    def declared(self, credentials: list | None = None, providers: list | None = None, error: str | None = None) -> None:
        self.client.call("declared", credentials=credentials, providers=providers, error=error)

    def go_wait(self, wait: int = 30) -> bool:
        return bool(self.client.call("go_wait", wait=wait))

    def staged(self, error: str | None = None) -> None:
        self.client.call("staged", error=error)

    def exit_wait(self, wait: int = 30) -> bool:
        return bool(self.client.call("exit_wait", wait=wait))

    def plugin_siblings(self) -> list:
        return self.client.call("plugin_siblings")

    def plugin_spec(self, names: list) -> list:
        return self.client.call("plugin_spec", names=list(names))

    def workspace_mirror(self) -> str:
        """The run's mirror, a volume (MIR-08), made and mounted at /workspace for the first that asks."""
        return self.client.call("workspace_mirror")


# --- an agent's code without a run ----------------------------------------------------------------------------------

def agent_command(command: list, env: dict, login: dict, build: bool = False, environ=None) -> interface.Stream:
    """The command `command` of the agent whose token this process was handed, in a container of its own from that agent's image (SBX-57), built first where there is
    none and `build` says so (SBX-58): a stream of {"build"} and {"out"}, base64, last {"exit", "login"?}; it takes {"in": base64}. `env`: the proxies' variables;
    `login`: {path, data?}, where below the container's home the login file belongs, and what it holds."""
    return interface.Client(SERVICE, own_token(environ), environ).stream("agent_command", command=command, env=env, login=login, build=build)


# --- the sweep (SBX-55) -----------------------------------------------------------------------------------------------

def sweep_now(env=None) -> interface.Stream:
    """A sweep of the kept runs asked of the sweep's container: {"line"} each as it says it, last {"exit"}."""
    return interface.Client(SERVICE, None, env).stream("sweep_now")


def sweep_requests(env=None) -> interface.Stream:
    """The sweep's container's: {"sweep": id} for each that somebody asks for."""
    return interface.Client(SERVICE, None, env, wait=0).stream("sweep_requests")


def sweep_said(id: str, line: str | None = None, exit: int | None = None, env=None) -> None:
    interface.Client(SERVICE, None, env).call("sweep_said", id=id, line=line, exit=exit)
