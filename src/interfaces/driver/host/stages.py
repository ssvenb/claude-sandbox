"""Layer 5, the driver interface, host side: the host stages of a run, in order, in the run's job: one
process for the run that the sandbox service starts (SBX-01, SEC-29), on the command this module's
`job` is (views.py job stage RUN PID). It is what puts the layers together on YOUR machine: the agent
interface's and the plugin interface's stages (layer 4), whose hooks hand the sandbox what the run
gets through the service client's helpers, each an op of the sandbox service.

    host_stages(stage, agent, agent_api, enabled, loaded, root)
        the agent's home hooks (agent.py's on_home), the plugins' host stages in priority order (each
        plugin.py's on_start hooks), the agent's host hooks (its on_start), then what they left for
        after every host stage (after_host_stages)

    staged = RunJob(env, run, enabled, agent, job)    the run's process's side (runs.py)
    staged.open()       the run opened on the sandbox service, its job started there, with this
                        process's standard output and error as its own
    staged.container()  once its host stages are done: the command that builds the run's image and starts
                        its container (SBX-03), and what they handed it ({command, entries, build});
                        Die with why where one stopped the run
    staged.close()      the run over: its job runs its exit hooks and ends (SBX-04), then this returns

    job(argv)           the run's job itself (`stage RUN PID`): its hooks, each with a `run` whose helpers
                        reach the services as its plugin or agent of the run (SBX-02); its host stages
                        said done to the service; then, told the run is over (its process gone, its
                        close_run, a signal), its exit hooks (PLG-20, PLG-41)

Before them, in the run's process, the mirrors of runs that are over are removed (sweep, MIR-11).

The stage's environment (stage.env) carries what runs.py resolved: RUN_ID, RUN_DATE, AGENT, the
project's settings already applied, and what the stages alone are handed (STAGE_ONLY), which what
the run starts later is not (stage_env_after).
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

from common.host import Die, say, warn
from interfaces.agent.host import agents
from interfaces.plugin.host import api as plugin_api, mirror
from interfaces.plugin.host.plugins import discover, plugin_root

from . import credentials
from .stage import Stage, signals_deferred
from interfaces.service.host import agent as agent_service
from interfaces.service.host import sandbox as session_client
from interfaces.service.host.client import RUN_ID, TOKEN_VARIABLE, Error, Unreachable, sign
from interfaces.service.host.helpers import SANDBOX, Helpers, HookSpec, RemoteSpec
from interfaces.service.host.sandbox import RunSandbox

COMPONENT = "sandbox"  # a run's own (runs.COMPONENT)

# What runs.py hands the host stages alone, and none of what the run starts after them.
STAGE_ONLY = ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "WORKSPACE_MIRRORS")
WAIT = 30  # seconds a call of the run's process (stage) or of its job (exit_wait) waits at most
SWEEP_WAIT = 2  # seconds the sweep waits for the sandbox service: where it does not answer, its folders say (kept_runs)
AWAY = 60  # seconds the run's process waits for a sandbox service that went (a restart) to answer again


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
        """The run's home copy (made where there is none): its path, for the agent to mount (pass_mount)."""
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
    run.env["WORKSPACE_MIRROR"] = mirror.current(run)  # a plugin may have made it meanwhile
    agents.host_stage(agent_api, stage.spec, run)
    stage.after_host_stages()


def sweep(env: dict, identity: str) -> None:
    """MIR-11: before the run's host stages, the mirrors of runs that are over removed, as a run's
    own is removed (the sessions the sandbox service holds say which still run), the runtime asked as
    `identity`, the run's agent."""
    running = running_runs(env=env)
    if running is not None:
        spec = HookSpec()
        spec.state[SANDBOX] = lambda _: RunSandbox(sign(identity, env), env)
        mirror.sweep(Helpers(spec, "The sandbox", dict(env)), running)


def running_runs(folder=None, env=None) -> set[str] | None:
    """The run ids of the sessions running in the session daemon (its folder `folder`, by default
    this user's), or None where it cannot tell which: then nothing is swept (MIR-11)."""
    held = session_client.Client(folder, env=env)
    held.service.wait = SWEEP_WAIT
    try:
        return {s["run_id"] for s in held.list() if s.get("exit") is None}
    except session_client.Failed as e:
        return kept_runs(held.dir) if "does not answer" in str(e) else None
    except (OSError, KeyError, TypeError, ValueError):
        return None


def kept_runs(folder: Path) -> set[str] | None:
    """While no daemon answers: a session's process is its holder's and runs on, so every session
    kept in `folder` that has not ended (no exit file, no exit saved) counts as running; None where
    a session's folder cannot be read."""
    running = set()
    try:
        for meta in folder.glob("*/meta.json"):
            state = meta.parent / "state.json"
            saved = json.loads(state.read_text()) if state.exists() else {}
            if not (meta.parent / "exit").exists() and saved.get("exit") is None:
                running.add(json.loads(meta.read_text())["run_id"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return running


def stage_env_after(env: dict) -> dict:
    """The stage's environment without what the stages alone are handed: what the run goes on with."""
    return {k: v for k, v in env.items() if k not in STAGE_ONLY}


# --- the run's process's side ----------------------------------------------------------------------

class RunJob:
    """The run on the sandbox service, as the driver (its process, runs.py): `env` the stage's
    environment, `run` its id on the services, `enabled` its plugins, `agent` its agent, `job` the
    driver interface's job command the service runs its job with (views.JOB)."""

    def __init__(self, env: dict, run: str, enabled: list, agent, job: list[str]):
        self.env, self.run, self.job = dict(env), run, list(job)
        self.plugins = [{"name": p.name, "sibling": bool(p.sibling)} for p in enabled]
        self.agent = agent.name
        self.service = RunSandbox(None, self.env)
        self.opened = None

    def open(self) -> dict:
        """open_run (SVC-34): the run's job started (SBX-01), what it prints relayed to this process's
        own output (Relay); a service that does not answer stops the run (SVC-09)."""
        if self.opened is None:
            self.relays = [Relay(1), Relay(2)]
            try:
                self.opened = self.service.open_run(self.run, os.getpid(), self.env, self.job, self.plugins, self.agent,
                                                    fds=[r.write for r in self.relays])
            except Error as e:
                raise Die(e.message) from None
            finally:
                for r in self.relays:
                    r.started()
        return self.opened

    def declarations(self) -> dict:
        """What the run's agent.py and plugin.py ones declare for the credentials service, once the run's
        job has loaded them ({credentials, providers}: CRED-13): this process loads none (SEC-28: the
        run's code runs in its job alone). Die with why one could not be loaded (AGT-80, PLG-16, CRED-08)."""
        return self._waiting(self.service.declarations)

    def go(self) -> None:
        """The run open on the services its hooks call: the job's hooks may run now."""
        try:
            self.service.go(self.run)
        except Error as e:
            raise Die(e.message) from None

    def container(self) -> dict:
        """Asks for the run's container once its host stages are done (SBX-03): {command, entries, build},
        the container program's command and what the run's hooks handed the sandbox. Die with what stopped them."""
        return self._waiting(self.service.container)

    def _waiting(self, ask) -> dict:
        """`ask(run, wait)`'s answer once it has one; Die with what the service failed with."""
        away = None
        while True:
            try:
                said = ask(self.run, WAIT)
                away = None
            except Unreachable as e:
                away = away or time.monotonic()  # the service restarts: its job and the run went on (SVC-38)
                if time.monotonic() - away > AWAY:
                    raise Die(e.message) from None
                continue
            except Error as e:
                raise Die(e.message) from None
            if said is not None:
                return said

    def close(self, why: str | None = None) -> None:
        """close_run (SVC-35): answered once the job's exit hooks ran (SBX-04); what it printed is
        relayed to the last. `why`: the run's start was abandoned, and why (LOG-18)."""
        if self.opened is None:
            for r in getattr(self, "relays", ()):  # an open that failed: its relays end too
                r.stop()
            return
        try:
            with signals_deferred():  # a signal meanwhile (a stop after a hang-up) waits for the exit hooks (PLG-42)
                try:
                    self.service.close_run(self.run, why)
                except Error as e:
                    warn(COMPONENT, e.message)
        finally:
            for r in self.relays:
                r.stop()


class Relay:
    """What the run's job writes to its standard output or error (`fd`), relayed to this process's:
    a pipe whose write end goes to the job, read here as it comes. Not this process's own output
    itself: a process a hook started (a server of a plugin's) would hold that open past the run."""

    def __init__(self, fd: int):
        self.fd = fd
        self.read, self.write = os.pipe()
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._copy, daemon=True, name=f"relay {fd}")

    def started(self) -> None:
        """The write end is the job's now (or nobody's): this process's copy closed, the copying begun."""
        os.close(self.write)
        self.thread.start()

    def _copy(self) -> None:
        import select
        try:
            while True:
                ready, _, _ = select.select([self.read], [], [], 0.2)
                if not ready:
                    if self.done.is_set():
                        return
                    continue
                data = os.read(self.read, 1 << 16)
                if not data:
                    return
                try:
                    os.write(self.fd, data)
                except OSError:
                    pass
        finally:
            os.close(self.read)

    def stop(self) -> None:
        """The run is over: what is there still relayed, then no more."""
        self.done.set()
        self.thread.join(5)


# --- the run's job ---------------------------------------------------------------------------------

def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def job(argv: list[str]) -> int:
    """The run's job (SBX-01): `RUN PID`, the run's id on the services and its process; the run's
    environment as its own, the agent's token in it (the job's own calls), each plugin's signed under
    the service key. Its hooks run here, one after the other; its exit hooks once the run is over."""
    if len(argv) != 2 or not RUN_ID.fullmatch(argv[0]) or not argv[1].isdigit():
        say("usage: views.py job stage RUN PID", file=sys.stderr)
        return 2
    run_id, pid = argv[0], int(argv[1])
    token = os.environ.pop(TOKEN_VARIABLE, None)  # the job's own: none of its hooks inherits it
    for stream in (sys.stdout, sys.stderr):  # the run's output, which may go before the job does (its process killed)
        stream.reconfigure(write_through=True)
    sys.stdout, sys.stderr = Tolerant(sys.stdout, 1), Tolerant(sys.stderr, 2)
    env = dict(os.environ)
    own = RunSandbox(token, env)

    def connect(identity):
        return own if identity is None else RunSandbox(sign(identity, env), env)
    stage = Stage(env, RemoteSpec(connect))
    stage.spec.state[plugin_api.SERVICE_RUN] = run_id
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, _terminate)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    threading.Thread(target=_told_to_end, args=(own, pid), daemon=True, name="exit").start()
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
        if not _wait_to_go(own, pid):  # the run is over before its hooks ran
            return 1
        try:
            host_stages(stage, agent, agent_api, enabled, loaded, root)
        except Die as e:
            _staged(own, str(e))
            return 1
        except BaseException:
            _staged(own, "the run's host stages were stopped")
            raise
        _staged(own, None)
        threading.Event().wait()  # until the run is over: a signal (SIGTERM, from _told_to_end) ends the wait
        return 0
    finally:
        stage.finish()


class Tolerant:
    """A standard stream of the run's job whose reader may be gone (the run's process killed): what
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


def _wait_to_go(own: RunSandbox, pid: int) -> bool:
    """Until the run's process has opened the run on the services its hooks call (go): True; False
    where the run is over first (no longer open on the service, its process gone). A restart of the
    service's unit meanwhile (the call hung up on, the service away a while) is waited out (SVC-38)."""
    while True:
        try:
            if own.go_wait(WAIT):
                return True
        except Unreachable:
            if not _alive(pid):
                return False
            time.sleep(1)
        except Error:
            return False


def _told_to_end(own: RunSandbox, pid: int) -> None:
    """Until the run is over (its close_run, its process gone: the service answers exit_wait; the
    run no longer open there; its process gone while the service does not answer), then SIGTERM to
    this process, which ends whatever its hooks do and runs its exit hooks (PLG-41)."""
    while True:
        try:
            if own.exit_wait(WAIT):
                break
        except Error as e:
            if e.kind in ("refused", "not_found") or not _alive(pid):
                break
            time.sleep(1)
    os.kill(os.getpid(), signal.SIGTERM)


def _alive(pid: int) -> bool:
    """Whether process `pid` runs (a zombie does not)."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, IndexError):
        return False
