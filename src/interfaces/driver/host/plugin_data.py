"""Layer 5, the driver interface's side of the plugin data service (REQUIREMENTS.md › Services › The
plugin data service): a run opened on it, and a run deleted for good on every service.

    service = RunPluginData(stage, run)
    service.open()          the run opened on the service (open_run, SVC-34): its plugins' entries of
                            the run reachable from then, as `plugin:<name>@<run>` (DATA-05)
    service.close()         the run over (close_run, SVC-35): its entries kept (DATA-08)

    service = RunAgent(stage, run)     the same on the agent service: what a plugin says for the
                            agent and the agent for a plugin (AGS-01), its home copy kept past it (AGS-06)
    service = RunCredentialProxy(stage, run, job)   the same on the credential proxy: the run's route
                            sets (CPX-01), its providers run with the job command `job` (CPX-03)

    handed(env, plugin, run_id)   what a page command or a server of `plugin`, run for the run, finds the
                            services with: its token (SVC-67)
    forget(env, run_id)     the run deleted for good (its last session gone): forget_run (SVC-36) on
                            the credentials service, the plugin data service, the agent service, the
                            sandbox service and the credential proxy, for each id on the services a run of that RUN_ID was
                            opened with (config.service_runs)
"""
from __future__ import annotations

import os

from common.host import Die, warn
from interfaces.service.host.agent import AgentService
from interfaces.service.host.client import TOKEN_VARIABLE, Error, sign
from interfaces.service.host.credentials import Credentials
from interfaces.service.host.credproxy import CredentialProxy
from interfaces.service.host.plugin_data import PluginData
from interfaces.service.host.sandbox import RunSandbox

from . import config


class RunPluginData:
    """The run (its stage's environment `stage.env`) on the plugin data service, as the driver: `run`
    its id on the services (credentials.service_run), which its plugins' identities name."""
    SERVICE = "PluginData"  # its client's class, by its name in this module

    def __init__(self, stage, run: str):
        self.env, self.run = dict(stage.env), run
        self.opened: dict | None = None
        self.service = globals()[self.SERVICE](None, self.env)

    def open(self) -> dict:
        """open_run, once (SVC-34); a service that does not answer stops the run (SVC-09)."""
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, os.getpid(), self.env)
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def close(self) -> None:
        """close_run (SVC-35): the run's entries stay; where the service cannot be reached, it notices
        the run's process ending itself (SVC-34)."""
        if self.opened is None:
            return
        try:
            self.service.close_run(self.run)
        except Error as e:
            warn("sandbox", f"closing the run on a service failed: {e.message}; it closes the run itself once the run's process ends")


class RunAgent(RunPluginData):
    """The run on the agent service, as the driver (AGS-01): its home copy kept past it (AGS-06)."""
    SERVICE = "AgentService"


class RunCredentialProxy(RunPluginData):
    """The run on the credential proxy, as the driver (CPX-01): its plugins' and agent's route sets
    served from then until it closes; `job` the command its providers' jobs run (SVC-41, CPX-03)."""
    SERVICE = "CredentialProxy"

    def __init__(self, stage, run: str, job: list):
        super().__init__(stage, run)
        self.job = list(job)

    def open(self) -> dict:
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, os.getpid(), self.env, self.job)
            except Error as e:
                raise Die(e.message) from None
        return self.opened


SERVICES = (("credentials service", Credentials), ("plugin data service", PluginData), ("agent service", AgentService),
            ("sandbox service", RunSandbox), ("credential proxy", CredentialProxy))


def ready(env: dict, run: str, job: list) -> None:
    """SVC-08, SVC-09, SVC-49: every service the run needs answers and takes the run's open_run, each
    asked in turn (its hello alone) before any is opened: the credentials service, the plugin data
    service, the agent service, the credential proxy, the sandbox service (whose job loads the run's
    code first). Die with
    the first that does not, naming it and its unit, before anything of the run is done."""
    args = {"run": run, "pid": os.getpid(), "env": dict(env), "job": list(job)}
    for service, more in ((Credentials, {"credentials": [], "providers": []}), (PluginData, {}), (AgentService, {}),
                          (CredentialProxy, {}), (RunSandbox, {"plugins": [], "agent": "a"})):
        client = service(None, env).client
        try:
            client.check(client.hello(), "open_run", {**args, **more})
        except Error as e:
            raise Die(e.message) from None


def forget(env: dict, run_id: str) -> list[str]:
    """SVC-36: each service told that the run of `run_id` is deleted for good, with each id it was
    opened with there. What failed, as "<service>: why"."""
    failed = []
    service_runs = config.service_runs(env, run_id)
    for service_run in service_runs:
        for name, service in SERVICES:
            try:
                service(None, env).forget_run(service_run)
            except Error as e:
                failed.append(f"{name}: {e.message}")
    return failed


def handed(env: dict, plugin: str, run_id: str) -> dict:
    """SVC-67: the variable that hands a page command or a server of `plugin`, which the web UI server runs
    for the run `run_id`, the token of `plugin:<plugin>@<run>` (SVC-32), the run's id on the services as it
    was last opened with there; {} for a run that never was, or without a service key: it then
    reaches no service."""
    ids = config.service_runs(env, run_id)
    try:
        return {TOKEN_VARIABLE: sign(f"plugin:{plugin}@{ids[-1]}", env)} if ids else {}
    except Error:
        return {}
