"""Layer 4, the agent interface, host side: which agent runs, and its host side. An agent is a
directory under agents/ packaging one CLI coding agent; exactly one runs per container, and $AGENT
picks it.

    agent.json     manifest, read here before anything else
    agent.py       its host side, in Python: register(api) says what it does (AGT-74), as a plugin's
                   plugin.py does; home.sh, host.sh, after-sign-in.sh and forget-run.sh are refused
                   (AGT-83)
    host/*.py      the host helpers its agent.py uses (routes.py, credentials.py)
    install.sh     root, at image build — installs the CLI (only the selected agent's runs)
    agent-init.sh  sourced in the container as 'node' — seeds the agent's own config
    launch.sh      sourced in the container as 'node' — execs the agent with $AGENT_PROMPT

An agent.py:

    def register(api):
        api.on_home(home)                # the run's host stage, before every plugin's (AGT-75)
        api.on_start(start)              # the run's host stage, after every plugin's (AGT-76)
        api.after_host_stages(settle)    # as a plugin.py's: once every host stage is done
        api.on_exit(tidy)                # as a plugin.py's: once the run's container is gone
        api.after_sign_in(signed_in)     # fn(): after a sign-in of the agent on the dashboard (AGT-78)
        api.forget_run(forget)           # fn(run_id): once a run is deleted for good (AGT-79)
        api.credential(name, interval, mint, timeout)   # a timed credential, as a plugin.py's (PLG-52)

The run's hooks are handed `run`, the one a plugin.py's are, plus `agent_auth_provided()` (AGT-77):
whoever composes the run makes it (the driver interface). They use the sandbox service's stage
helpers and the services (layer 3): the credential proxy for the model's API, the agent service for
what plugins say to it. An agent never calls a plugin. after_sign_in and forget_run run in a job
of the agent service's, under the user's job executor (AGS-11, AGS-12), its environment os.environ.
"""
from __future__ import annotations

import importlib.util
import json
import re
import urllib.request
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from common.host import SANDBOX, Die, get_logger, say, warn
from interfaces.service.host import agent as agent_service
from interfaces.service.host.credentials import DEFAULT_TIMEOUT, wrong_declaration
from interfaces.service.host.helpers import Refused

log = get_logger("agents")
AGENT_PY = "agent.py"  # its host side
BASH_HOST_SIDE = ("home.sh", "host.sh", "after-sign-in.sh", "forget-run.sh")  # what is refused in its place (AGT-83)


@dataclass
class Agent:
    name: str
    dir: Path
    manifest: dict


ROOT = SANDBOX / "agents"  # SEC-28: the checkout's own agents, and no variable names another place


def agent_root() -> Path:
    return ROOT


def resolve_agent(env: dict) -> Agent:
    name = env.get("AGENT", "")  # set for every run: the group's, else the one the sandbox takes by itself (SET-48)
    root = agent_root()
    # Refused naming the agents shipped, whatever the name is (SET-69).
    available = " ".join(sorted(p.parent.name for p in root.glob("*/agent.json")))
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise Die(f"Invalid AGENT '{name}' (expected lowercase letters, digits and dashes). Available: {available}")
    path = root / name / "agent.json"
    if not path.is_file():
        raise Die(f"Unknown agent '{name}'. Available: {available}")
    try:
        manifest = json.loads(path.read_text())
    except (ValueError, UnicodeDecodeError):
        raise Die(f"Malformed manifest: {path}") from None
    return Agent(name, root / name, manifest if isinstance(manifest, dict) else {})


def latest_version(package: str) -> str:
    """The npm registry's latest release of a package; "" when it cannot be reached. Asked directly:
    the host need not have npm installed."""
    try:
        with urllib.request.urlopen(f"https://registry.npmjs.org/{package}/latest", timeout=10) as r:
            return str(json.load(r).get("version") or "").strip()
    except Exception:  # noqa: BLE001 — no answer, for whatever reason, keeps the image's version
        return ""


def resolve_version(agent: Agent, env: dict) -> str:
    """The `AGENT_VERSION` build arg. It is the cache key of the install layer, so resolving the
    latest release here is what makes a new upstream version rebuild that one layer (the
    in-container auto-updater is off, so without this the agent would freeze on an old release).
    Set, it pins explicitly; a failed registry lookup leaves it empty, which reuses the image
    as-is rather than failing the run."""
    package = agent.manifest.get("npmPackage")
    if not package:
        return env.get("AGENT_VERSION", "")
    if env.get("AGENT_VERSION"):
        say(f"📌 {package}@{env['AGENT_VERSION']} (pinned)")
        return env["AGENT_VERSION"]
    version = latest_version(package)
    if version:
        say(f"📌 {package}@{version} (latest)")
    else:
        warn(agent.name, f"could not reach the npm registry for {package}: keeping the version already in the image.")
    return version


# --- its host side: agent.py -----------------------------------------------------------------------

class AgentApi:
    """What an agent.py's `register(api)` is handed: each registration in the order it was made."""

    def __init__(self, name: str, directory: Path):
        self.name = name
        self.dir = Path(directory)
        self.homes: list = []
        self.starts: list = []
        self.afters: list = []
        self.exits: list = []
        self.sign_ins: list = []
        self.forgets: list = []
        self.credentials: list = []  # [(name, interval, mint, timeout)]: its timed credentials (PLG-52)

    def on_home(self, fn):
        """`fn(run)` in the run's host stage, before every plugin's host stage (AGT-75): the agent's
        home (its config, never its login), which a container beside the sandbox may take too."""
        self.homes.append(self._function("on_home", fn))
        return fn

    def on_start(self, fn):
        """`fn(run)` in the run's host stage, once every plugin's host stage is done (AGT-76): a
        plugin that brings the agent's credentials has had its say (run.agent_auth_provided())."""
        self.starts.append(self._function("on_start", fn))
        return fn

    def after_host_stages(self, fn):
        """`fn(run)` once every host stage is done, in the order every such function was registered
        in (PLG-19)."""
        self.afters.append(self._function("after_host_stages", fn))
        return fn

    def on_exit(self, fn):
        """`fn(run)` once the run's container is gone, however the run ended (PLG-20)."""
        self.exits.append(self._function("on_exit", fn))
        return fn

    def after_sign_in(self, fn):
        """`fn()` once a sign-in of the agent on the dashboard has succeeded (AGT-78): e.g. the new
        login for the runs still going."""
        self.sign_ins.append(self._function("after_sign_in", fn))
        return fn

    def forget_run(self, fn):
        """`fn(run_id)` once a run is gone for good (its last session deleted, AGT-79): what the agent
        keeps of it on this machine goes too."""
        self.forgets.append(self._function("forget_run", fn))
        return fn

    def credential(self, name: str, interval, mint, timeout=DEFAULT_TIMEOUT):
        """A timed credential, as a plugin.py's `api.credential` (PLG-52, CRED-06): `mint(run)` run by
        the credentials service as a job of the agent's for each run, its answer /run/credentials/<name>."""
        wrong = wrong_declaration(name, interval, timeout)
        if wrong:
            raise Die(f"Agent '{self.name}': {wrong}.")
        self._function(f"timed credential '{name}'", mint)
        if any(n == name for n, *_ in self.credentials):
            raise Die(f"Agent '{self.name}': declares the timed credential '{name}' twice.")
        self.credentials.append((name, int(interval), mint, int(timeout)))
        return mint

    def _function(self, what: str, fn):
        if not callable(fn):
            raise Die(f"Agent '{self.name}': {what} takes a function, not {fn!r}.")
        return fn


def refuse_bash(agent: Agent) -> None:
    """Refuses an agent with a bash host side, which the sandbox never runs (AGT-83)."""
    for name in BASH_HOST_SIDE:
        if (agent.dir / name).exists():
            raise Die(f"Agent '{agent.name}' has a {name} (agents/{agent.name}/{name}), which the sandbox does not run: "
                      f"an agent's host side is its {AGENT_PY}.")


def load(agent: Agent) -> AgentApi:
    """Imports the agent's agent.py and has its `register(api)` say what it does (AGT-74); an agent
    without one has no host hooks. What fails stops the run, the agent and the exception's message
    named (AGT-80); an agent with a bash host side is refused (AGT-83)."""
    refuse_bash(agent)
    api = AgentApi(agent.name, agent.dir)
    path = agent.dir / AGENT_PY
    if not path.is_file():
        return api
    try:
        spec = importlib.util.spec_from_file_location(f"sandbox_agent_{re.sub(r'[^0-9A-Za-z_]', '_', agent.name)}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        register = getattr(module, "register", None)
        if not callable(register):
            raise Die(f"Agent '{agent.name}': its {AGENT_PY} has no register(api).")
        register(api)
    except Die:
        raise
    except Exception as e:
        log.debug(f"agent {agent.name}: register(api) failed", exc_info=True)  # LOG-06: the trace at debug
        raise Die(f"Agent '{agent.name}': register(api) failed: {e or 'it failed without saying why'}") from e
    return api


def home_stage(api: AgentApi, spec, run) -> None:
    """The agent's home stage, in the run's spec `spec`, before every plugin's: its later hooks
    registered (in their order among everybody's), then its on_home hooks run with `run`. What they
    handed the sandbox (its home, never its login) is handed the agent service too, for a container
    beside the sandbox to take (agent_home_spec). An agent hands the run's other containers nothing
    itself (no sibling_pass)."""
    start = len(spec.entries)
    with spec.own(api.name, _who(api), siblings=False):
        for fn in api.afters:
            run.after_host_stages(partial(fn, run))
        for fn in api.exits:
            run.on_exit(partial(fn, run))
        for fn in api.homes:
            _call(api, fn, run)
    agent_service.agent_home_handed(run, spec.entries[start:])


def host_stage(api: AgentApi, spec, run) -> None:
    """The agent's host stage, once every plugin's is done: its on_start hooks run with `run`."""
    with spec.own(api.name, _who(api), siblings=False):
        for fn in api.starts:
            _call(api, fn, run)


def _who(api: AgentApi) -> str:
    return f"Agent '{api.name}'"


def _call(api: AgentApi, fn, *args) -> None:
    """A hook of the agent's: what it raises stops the run, the agent named (AGT-80)."""
    try:
        fn(*args)
    except Refused:
        raise
    except Exception as e:
        raise Refused(f"{_who(api)}: {e or type(e).__name__}") from e
