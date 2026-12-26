"""A run's host stage, as runs.py runs it, in this process: the driver
interface's Stage and stages (the agent's home hooks, the plugins' host stages, the agent's host hooks, what
they left for after), its exit hooks once it is done. What Sandbox.stage (and so Sandbox.staged,
Sandbox.plugin and Sandbox.agent) runs: the harness's Run of it, its stdout and stderr (this
process's and what its hooks start, fd and all), the spec and build args."""
from __future__ import annotations

import contextlib
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

from interfaces.agent.host import agents
from interfaces.driver.host import auth, config, stages
from interfaces.driver.host.credentials import RunCredentials, service_run
from interfaces.driver.host.holds import Hold
from interfaces.driver.host.run_job import Relay
from interfaces.driver.host.plugin_data import RunAgent, RunCredentialProxy, RunPluginData
from interfaces.plugin.host import api, plugins
from common.host import Die
from interfaces.driver.host.stage import Stage
from interfaces.service.host import agent as agent_service, credproxy, helpers
from interfaces.service.host.client import Error, hold
from interfaces.service.host.plugin_data import SERVICE as DATA
from interfaces.service.host.sandbox import RunSandbox
from services.interface import wire


def run(env: dict, *, plugin_names=(), home=False, host=False, during=None):
    """The host stage with `env`: the agent's home hooks (`home`), the named plugins' host stages in
    the order named, the agent's host hooks (`host`), what they left for after, then `during(stage)`
    (what the container would do meanwhile), then its exit hooks. A refusal is said as run.sh says it."""
    from support.harness import Run

    env = {"SANDBOX_HOST_NAME": socket.gethostname(), **env}  # the run's plan's (USR-10)
    root = plugins.plugin_root()  # the checkout's, or the test's (Sandbox.roots)
    found = {p.name: p for p in plugins.discover(root)}
    with captured() as (out, err):
        stage = Stage(env)
        credentials = None
        code, files = 0, {}
        try:
            try:
                enabled = [found[name] for name in plugin_names]
                agent = agents.resolve_agent(env)
                agent_api = agents.load(agent) if (home or host) else agents.AgentApi(agent.name, agent.dir)
                loaded = {p.name: api.load(p, root) for p in enabled if p.python}
                credentials = on_the_service(stage, agent_api if (home or host) else None, loaded)
                agent_run = stages.AgentRun(stage.spec, agent, dict(stage.env), enabled)
                if home:
                    agents.home_stage(agent_api, stage.spec, agent_run)
                api.plugins_host_stage(stage.spec, enabled, loaded, root, stage.env)
                if host:
                    agents.host_stage(agent_api, stage.spec, agent_run)
                stage.after_host_stages()
                files = handed(stage.spec.entries, env)
                minted(stage, credentials)
                if during is not None:
                    during(stage)
            finally:
                finished(stage, credentials)
        except Die as e:
            print(f"❌ {e}", file=sys.stderr, flush=True)
            code = 1
    return Run(code, out.text, err.text, list(stage.spec.entries), list(stage.spec.build), files=files)


def handed(entries: list, env: dict) -> dict:
    """What pass_files handed the sandbox, as its container finds it: {container directory: {name: bytes}}, read off the secrets the
    sandbox service keeps them in while the run is open."""
    found = {}
    for entry in entries:
        kind, _, rest = entry.partition(":")
        if kind == "secret":
            target, _, secret = rest.partition(":")
            folder = Path(env["HOME"]) / wire.STATE / "sessions/secrets" / secret.removeprefix("sandbox/")
            found[target] = {file.name: file.read_bytes() for file in sorted(folder.iterdir())}
    return found


def on_the_service(stage, agent_api, loaded: dict) -> RunCredentials:
    """The run on the credentials service, the plugin data service, the agent service, the credential
    proxy and the sandbox service, as runs.py has it (credentials.py's RunCredentials, plugin_data.py's
    RunPluginData, RunAgent and RunCredentialProxy: `.data`, `.agent`, `.credproxy` of what this returns; the sandbox service's run without a job: this
    process is the run's job), with its id on the services as runs.py names it (its RUN_ID and a
    digest of its project file, or of the directory it was started in); but opened on each only once a
    hook needs it (its put_credential, token, has_token; its run.data, its token_fd; what it says to or
    of the agent, the agent's home copy; its credential_proxy_serve; its plugin_volume): a stage that needs none runs without them,
    its spec without /run/credentials; and its timed credentials are not minted (a real run's are:
    runs.py, the acceptance tests). Where no daemon of a service answers in the stage's HOME (a unit
    test's), one is started there for the stage, as install.sh and systemd would have it answer
    (acceptance/services.py), and stopped with it."""
    run = service_run(stage.env["RUN_ID"], stage.env.get("PROJECT_CONFIG_FILE") or os.getcwd())
    credentials = RunCredentials(stage, agent_api, loaded, run)
    credentials.daemon = None
    data = credentials.data = RunPluginData(stage, run)
    data.daemon = None
    # What a run's plan names for the two (USR-17, CPX-09); every authentication there is, since no configuration's names are worked out here.
    try:
        chosen = agents.resolve_agent(stage.env).manifest
    except Die:
        chosen = {}  # none there is: no stage of one runs
    agent = credentials.agent = RunAgent(stage, run, config.user_files(stage.env, chosen))
    agent.daemon = None
    sandbox = credentials.sandbox = Opened(RunSandbox(None, stage.env), run, stage.env)
    sandbox.daemon = None
    proxy = credentials.credproxy = RunCredentialProxy(stage, run, {"entries": list(auth.load(stage.env))})
    proxy.daemon = None

    names = [f"plugin:{name}@{run}" for name in loaded] + [f"agent:{stage.env.get('AGENT') or 'claude'}@{run}"]

    def opening(service, name):
        def opener():
            if service.opened is None and service.daemon is None:
                service.daemon = ensure_daemon(stage.env, name)
            service.open()
            hold({who: signed(who, stage.env) for who in names})  # as the run's executor hands them its job (SVC-45)
        return opener
    open_agent = opening(agent, "agent")

    def open_both():  # a program a hook starts with its token (run.token_fd()) asks the agent service for the user's login (AGS-13)
        opening(credentials, "credentials")()
        open_agent()
    stage.spec.state[api.OPEN] = opening(credentials, "credentials") if agent_api is None else open_both
    stage.spec.state[api.DATA_OPEN] = opening(data, DATA)
    stage.spec.state[agent_service.OPEN] = open_agent
    stage.spec.state[credproxy.OPEN] = opening(proxy, "credproxy")
    open_sandbox = opening(sandbox, "sandbox")

    def sandbox_client(identity):
        open_sandbox()
        return RunSandbox(signed(identity, stage.env), stage.env)
    stage.spec.state[helpers.SANDBOX] = sandbox_client
    return credentials


def signed(identity: str, env: dict) -> str:
    """The token the services hand a caller (SVC-29), made with the test's service key."""
    return wire.sign(identity, wire.key_file(env).read_bytes())


class Opened:
    """A run opened on the sandbox service as runs.py opens it, but without its job (this process is
    the run's job): what runtime, register_container and start_process ask the service for."""

    def __init__(self, service, run: str, env: dict):
        self.service, self.run, self.env, self.opened, self.hold = service, run, env, None, None
        self.plugins = None  # as open_run takes them, for a stage whose spec is the service's (support/plugins.py's hosted)

    def open(self):
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, self.env, agent=self.env.get("AGENT"), plugins=self.plugins)
                self.relay = Relay()  # what the service says of its mirror, as a run's process hands it on (SBX-20)
                self.hold = Hold(self.service.client, self.run, self.relay.heard)
                self._ready()
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def _ready(self, within: float = 20.0) -> None:
        """Once a run of its id from before has ended with all it had, until when no hook of this one's runs (SBX-26)."""
        job, end = RunSandbox(signed(f"agent:{self.env.get('AGENT') or 'claude'}@{self.run}", self.env), self.env), time.monotonic() + within
        while True:
            try:
                job.client.call("go_wait", wait=0)
                return
            except Error as e:
                if e.kind != "refused" or time.monotonic() > end:
                    raise
            time.sleep(0.05)

    def close(self):
        if self.opened is not None:
            try:
                self.service.close_run(self.run)
            except Error:
                pass
            self.hold.finish()
            self.relay.stop()


# Each service: (its name on the wire, its directory, its folder in src/services).
SERVICES = {"credentials": ("credentials", "credentials", "credentials"), DATA: (DATA, DATA, None),
            "agent": ("agent", "agent", "agent"), "sandbox": ("sandbox", "sessions", "sandbox"),
            "credproxy": ("credproxy", "credproxy", "credproxy")}


def ensure_daemon(env: dict, name: str = "credentials"):
    """A daemon of the service `name` answering in `env`'s HOME: None where one does, else the one started."""
    from acceptance.services import Daemon, data_folder, prepare, user_executor
    from interfaces.service.host.client import Client, Error as ClientError
    service, directory, folder = SERVICES[name]
    try:
        Client(service, None, env, wait=0).hello()
        return None
    except ClientError:
        pass
    prepare(env["HOME"], env)
    daemon = Daemon(env["HOME"], {**os.environ, **env}, name=directory, folder=folder or data_folder()).start()
    if name in ("agent", "credproxy"):  # which have the user's executor read the user's files (USR-04)
        daemon.executor = user_executor(env["HOME"], {**os.environ, **env})
    return daemon


def minted(stage, credentials) -> None:
    """Once every host stage is done: /run/credentials mounted, where the run was opened."""
    if credentials is not None and credentials.opened is not None:
        stage.spec.entries.append(credentials.mount())


def finished(stage, credentials) -> None:
    try:
        stage.finish()
    finally:
        closed(credentials)


def closed(credentials) -> None:
    """The run closed on every service it was opened on (SVC-35), as runs.py closes it once its
    job's exit hooks ran, and the daemons started for it stopped."""
    if credentials is None or getattr(credentials, "closed", False):
        return  # once: a stage the test finished is closed on the services already, their daemons stopped
    credentials.closed = True
    for service in (getattr(credentials, "sandbox", None), credentials, getattr(credentials, "data", None),
                    getattr(credentials, "agent", None), getattr(credentials, "credproxy", None)):
        if service is None:
            continue
        service.close()
        if getattr(service, "daemon", None) is not None:
            if getattr(service.daemon, "executor", None) is not None:
                service.daemon.executor.stop()
            service.daemon.stop()
            service.daemon = None


class _Captured:
    def __init__(self):
        self.file = tempfile.TemporaryFile("a+", encoding="utf-8", errors="replace")
        self.text = ""


@contextlib.contextmanager
def captured():
    """What this process says on stdout and stderr, and what it starts says there too, into files
    of their own meanwhile: their text once the block is done."""
    out, err = _Captured(), _Captured()
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    saved = os.dup(1), os.dup(2)
    try:
        os.dup2(out.file.fileno(), 1)
        os.dup2(err.file.fileno(), 2)
        with contextlib.redirect_stdout(out.file), contextlib.redirect_stderr(err.file):
            yield out, err
    finally:
        for captured_, fd in ((out, 1), (err, 2)):
            captured_.file.flush()
            os.dup2(saved[fd - 1], fd)
            os.close(saved[fd - 1])
            captured_.file.seek(0)
            captured_.text = captured_.file.read()
            captured_.file.close()
