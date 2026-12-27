"""Layer 5, the driver interface's side of the plugin data service (REQUIREMENTS.md › Services › The
plugin data service): a run opened on it, and a run deleted for good on every service.

    service = RunPluginData(stage, run)
    service.open()          the run opened on the service (open_run, SVC-34): its plugins' entries of
                            the run reachable from then, as `plugin:<name>@<run>` (DATA-05)
    service.close()         the run over (close_run, SVC-35): its entries kept (DATA-08)

    service = RunAgent(stage, run)     the same on the agent service: what a plugin says for the
                            agent and the agent for a plugin (AGS-01), its home copy kept past it (AGS-06)
    service = RunCredentialProxy(stage, run)   the same on the credential proxy: the run's route sets (CPX-01)

Each is held open from its open to its close (SVC-76, holds.py).

    forget(env, run_id)     the run deleted for good (its last session gone): forget_run (SVC-36) on
                            the credentials service, the plugin data service, the agent service, the
                            sandbox service and the credential proxy, for each id on the services a run of that RUN_ID was
                            opened with (config.service_runs)
"""
from __future__ import annotations

from common.host import Die, warn
from interfaces.service.host.agent import AgentService
from interfaces.service.host.client import Error
from interfaces.service.host.credentials import Credentials
from interfaces.service.host.credproxy import CredentialProxy
from interfaces.service.host.plugin_data import PluginData
from interfaces.service.host.sandbox import RunSandbox

from . import config
from .holds import Hold
from .run_job import EXECUTOR


class RunPluginData:
    """The run (its stage's environment `stage.env`) on the plugin data service, as the driver: `run`
    its id on the services (credentials.service_run), which its plugins' identities name."""
    SERVICE = "PluginData"  # its client's class, by its name in this module

    def __init__(self, stage, run: str):
        self.env, self.run = dict(stage.env), run
        self.opened: dict | None = None
        self.hold: Hold | None = None
        self.more: dict = {}  # what the service needs of the run besides
        self.service = globals()[self.SERVICE](None, self.env)

    def open(self) -> dict:
        """open_run, once (SVC-34), and the run held from then on; a service that does not answer stops the run (SVC-09)."""
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, self.env, **self.more)
                self.hold = Hold(self.service.client, self.run)
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def close(self) -> None:
        """close_run (SVC-35): the run's entries stay; where the service cannot be reached, it closes the run
        once nothing holds it any more (SVC-34)."""
        if self.opened is None:
            return
        if self.hold is not None:
            self.hold.closing()
        try:
            self.service.close_run(self.run)
        except Error as e:
            warn("sandbox", f"closing the run on a service failed: {e.message}; it closes the run itself once the run's process ends")
        if self.hold is not None:
            self.hold.finish()


class RunAgent(RunPluginData):
    """The run on the agent service, as the driver (AGS-01): its home copy kept past it (AGS-06)."""
    SERVICE = "AgentService"

    def __init__(self, stage, run: str, files: list | None = None):
        """`files`: what of the user's the run's agent declares (USR-17), as the run's plan names it."""
        super().__init__(stage, run)
        self.more = {"agent_files": files} if files is not None else {}


class RunCredentialProxy(RunPluginData):
    """The run on the credential proxy, as the driver (CPX-01): its plugins' and agent's route sets
    served from then until it closes."""
    SERVICE = "CredentialProxy"

    def __init__(self, stage, run: str, user: dict | None = None):
        """`user`: the user's own places, as the run's plan names them, for the entries its routes name (UPX-29), and which those are (CPX-09)."""
        super().__init__(stage, run)
        self.more = {"user": user} if user is not None else {}


SERVICES = (("credentials service", Credentials), ("plugin data service", PluginData), ("agent service", AgentService),
            ("sandbox service", RunSandbox), ("credential proxy", CredentialProxy))


def ready(env: dict, run: str) -> None:
    """SVC-08, SVC-09, SVC-49: every service the run needs answers and takes the run's open_run, each
    asked in turn (its hello alone) before any is opened: the credentials service, the plugin data
    service, the agent service, the credential proxy, the sandbox service (whose job loads the run's
    code first). Die with
    the first that does not, naming it and where to look, before a hook of the run runs."""
    args = {"run": run, "env": dict(env)}
    for service, more in ((Credentials, {"credentials": [], "providers": []}), (PluginData, {}), (AgentService, {}),
                          (CredentialProxy, {}), (RunSandbox, {"plugins": [], "agent": "a", "executor": EXECUTOR})):
        client = service(None, env).client
        try:
            client.check(client.hello(), "open_run", {**args, **more})
        except Error as e:
            raise Die(e.message) from None


def forget(env: dict, run_id: str) -> list[str]:
    """SVC-36: each service told that the run of `run_id` is deleted for good, with each id it was
    opened with there; the agent service, which has the agents' forget-run hooks run (AGS-12), of one that was never
    open on it too. What failed, as "<service>: why", or "<agent>: why" (AGT-81)."""
    failed = []
    ids = config.service_runs(env, run_id)
    for service_run in ids or [run_id]:
        for name, service in SERVICES if ids else [s for s in SERVICES if s[1] is AgentService]:
            try:
                failed += service(None, env).forget_run(service_run) or []
            except Error as e:
                failed.append(f"{name}: {e.message}")
    return failed
