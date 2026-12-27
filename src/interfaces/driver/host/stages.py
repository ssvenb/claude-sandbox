"""Layer 5, the driver interface, host side: the host stages of a run, in order, in the run's job: one
process for the run, which its job executor starts (JOB-02, SBX-01, SEC-29), on the command this module's
`job` is (views.py job stage RUN). It is what puts the layers together on YOUR machine: the agent
interface's and the plugin interface's stages (layer 4), whose hooks hand the sandbox what the run
gets through the service client's helpers, each an op of the sandbox service.

    host_stages(stage, agent, agent_api, enabled, loaded, root)
        the agent's home hooks (agent.py's on_home), the plugins' host stages in priority order (each
        plugin.py's on_start hooks), the agent's host hooks (its on_start), then what they left for
        after every host stage (after_host_stages)

    job(run)            the run's job itself (`stage RUN`): its hooks, each with a `run` whose helpers
                        reach the services as its plugin or agent of the run (SBX-02), with the token its
                        executor handed this process for it on a descriptor (SVC-45); its host stages
                        said done to the service; then, told the run is over, its exit hooks (PLG-20, PLG-41)

The run's process's side of it is run_job.py. The stage's environment (stage.env) carries what runs.py resolved: RUN_ID, RUN_DATE, AGENT, the
project's settings already applied, and what the stages alone are handed (runs.environ).
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

from common.host import Die
from interfaces.agent.host import agents
from interfaces.plugin.host import api as plugin_api
from interfaces.plugin.host.plugins import discover, plugin_root
from interfaces.service.host import agent as agent_service
from interfaces.service.host.client import Error, Unreachable, hold, token_of
from interfaces.service.host.helpers import RemoteSpec
from interfaces.service.host.sandbox import RunSandbox

from . import credentials
from .run_job import AWAY, WAIT
from .stage import Stage

TOKENS_FD = "SANDBOX_SERVICE_TOKENS_FD"  # where the job finds the descriptor its tokens are on (executor.py)


class AgentRun(plugin_api.Run):
    """What the agent's run hooks are handed (AGT-77): a plugin.py's run, the agent's name and
    directory its own, plus agent_auth_provided."""

    def __init__(self, spec, agent, env: dict, plugins=()):
        super().__init__(spec, agent.name, agent.dir, env, plugins, who=f"Agent '{agent.name}'", kind="agent")

    def agent_auth_provided(self) -> bool:
        """Whether a plugin of the run brings the agent's credentials (its agent_auth_provide): the
        agent then needs none of its own."""
        return agent_service.agent_auth_provided(self)

    # --- the run's home copy, the agent service's (AGS-02..AGS-04) -----------------------------------

    def agent_home(self) -> str:
        """The run's home copy (made where there is none): a volume, for the agent to mount (pass_volume, AGS-02)."""
        return agent_service.service(self).agent_home()

    def agent_home_copy(self, source, target: str, exclude=()) -> None:
        """A path of the user's (`source`) copied into the copy at `target` as `cp -a` does, leaving out
        the names `exclude` lists, replacing what `target` held."""
        agent_service.service(self).agent_home_copy(str(source), target, list(exclude))

    def agent_home_put(self, path: str, data: str) -> None:
        """A file of `data` at `path` in the copy, replacing what was there."""
        agent_service.service(self).agent_home_put(path, data)

    def agent_home_remove(self, path: str) -> None:
        """What `path` names in the copy gone; nothing there: nothing changes."""
        agent_service.service(self).agent_home_remove(path)

    def agent_home_prune(self, keep) -> None:
        """All but the names `keep` lists gone from the copy."""
        agent_service.service(self).agent_home_prune(list(keep))


def host_stages(stage, agent, agent_api, enabled: list, loaded: dict, root: Path) -> None:
    """The run's host stages, in order: the agent's home, each enabled plugin's (`enabled`, in priority
    order; `loaded`: their plugin.py ones' Api), the agent's host, then what they left for after.
    The agent's host stage comes last, so a plugin bringing credentials of its own (the agent
    service's agent_auth_provide) is already accounted for."""
    env = stage.env
    run = AgentRun(stage.spec, agent, dict(env), enabled)
    agents.home_stage(agent_api, stage.spec, run)
    plugin_api.plugins_host_stage(stage.spec, enabled, loaded, root, env)
    agents.host_stage(agent_api, stage.spec, run)
    stage.after_host_stages()


# --- the run's job ---------------------------------------------------------------------------------

def _take_signals() -> None:
    """A SIGHUP, SIGINT or SIGTERM ends what the job does and brings it to its exit hooks (PLG-41). A process that a hook forked has the same
    handler, and gets such a signal once the job has ended (JOB-11): it is not the job, and ends at once, with none of the run's code run in it."""
    mine = os.getpid()

    def take(signum, _frame):
        if os.getpid() != mine:
            os._exit(128 + signum)
        raise KeyboardInterrupt if signum == signal.SIGINT else SystemExit(128 + signum)
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, take)


def job(run_id: str) -> int:
    """The run's job (SBX-01) of `run_id`, the run's id on the services: the run's environment as its own, the tokens
    of the run's agent (the job's own calls) and of its plugins on a descriptor. Its hooks run here, one after the
    other; its exit hooks once the run is over."""
    hold(taken_tokens())
    for stream in (sys.stdout, sys.stderr):  # what a hook prints is there as it prints it
        stream.reconfigure(write_through=True)
    sys.stdout, sys.stderr = Tolerant(sys.stdout, 1), Tolerant(sys.stderr, 2)
    env = dict(os.environ)
    agent_token = token_of(f"agent:{env.get('AGENT', '')}@{run_id}")
    own = RunSandbox(agent_token, env)

    def connect(identity):
        return own if identity is None else RunSandbox(token_of(identity), env)
    stage = Stage(env, RemoteSpec(connect))
    stage.spec.state[plugin_api.SERVICE_RUN] = run_id
    _take_signals()
    threading.Thread(target=_told_to_end, args=(own,), daemon=True, name="exit").start()
    try:
        try:  # the run's code, loaded here alone (SEC-28): what it declares for the credentials service said first
            agent = agents.resolve_agent(env)
            agent_api = agents.load(agent)
            root = plugin_root()
            found = {p.name: p for p in discover(root)}
            enabled = [found[name] for name in env.get("ENABLED_PLUGINS", "").split() if name in found]
            loaded = {p.name: plugin_api.load(p, root) for p in enabled if p.python}
            declared = credentials.declarations(agent_api, loaded)
            credentials.check_declarations(declared)
        except Die as e:
            _tell(own.declared, error=str(e))
            return 1
        _tell(own.declared, credentials=declared, providers=plugin_api.providers_of(loaded))
        if not _wait_to_go(own):  # the run is over before its hooks ran
            return 1
        try:
            host_stages(stage, agent, agent_api, enabled, loaded, root)
            if version := agents.resolve_version(agent, env):  # asked from here: the run's own container has no way out (NET-04)
                _tell(own.pass_build_arg, name="AGENT_VERSION", value=version)
        except Die as e:
            _staged(own, str(e))
            return 1
        _staged(own, None)
        threading.Event().wait()  # until the run is over: a signal (SIGTERM, from _told_to_end) ends the wait
        return 0
    finally:
        stage.finish()


class Tolerant:
    """A standard stream of the run's job whose reader may be gone (its executor killed): what
    is written then goes nowhere (its descriptor made /dev/null, for what the hooks start too) rather
    than failing the hook that says it."""

    def __init__(self, stream, fd: int):
        self.stream, self.fd = stream, fd

    def write(self, text):
        try:
            return self.stream.write(text)
        except OSError:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, self.fd)
            os.close(null)
            return len(text)

    def flush(self):
        try:
            self.stream.flush()
        except OSError:
            pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


def taken_tokens() -> dict:
    """The tokens this job was handed (SVC-32), {identity: token}: the descriptor read and closed, and its name gone from
    the environment, before anything of the run's code runs."""
    fd = int(os.environ.pop(TOKENS_FD))
    with os.fdopen(fd, "rb") as f:
        return json.loads(f.read())


def _staged(own: RunSandbox, error: str | None) -> None:
    _tell(own.staged, error=error)


def _tell(op, **args) -> None:
    """The job's word to the service, said again to the next daemon where the service restarts
    meanwhile (SVC-38); the run over already, or the service gone for good: its process hears of it
    its own way."""
    away = None
    while True:
        try:
            op(**args)
            return
        except Unreachable:
            away = away or time.monotonic()
            if time.monotonic() - away > AWAY:
                return
            time.sleep(1)
        except Error:
            return


def _wait_to_go(own: RunSandbox) -> bool:
    """Until the run's process has opened the run on the services its hooks call (go): True; False
    where the run is over first (no longer open on the service). A service that is away (a restart of its container) is
    waited for (SBX-21)."""
    while True:
        try:
            if own.go_wait(WAIT):
                return True
        except Unreachable:
            time.sleep(1)
        except Error:
            return False


def _told_to_end(own: RunSandbox) -> None:
    """Until the run is over (the service answers exit_wait, or that the run is not open there), then SIGTERM to
    this process, which ends whatever its hooks do and runs its exit hooks (PLG-41). While the service does not
    answer the job goes on: it alone knows (SBX-21)."""
    while True:
        try:
            if own.exit_wait(WAIT):
                break
        except Unreachable:
            time.sleep(1)
        except Error as e:
            if e.kind in ("refused", "not_found"):
                break
            time.sleep(1)
    os.kill(os.getpid(), signal.SIGTERM)
