"""Layer 5, the driver interface's side of the credentials service (REQUIREMENTS.md › Services › The
credentials service): a run opened on it, and held open there. The jobs it has for the run are run_jobs.py's.

    service = RunCredentials(stage, agent_api, loaded)     (or declared={credentials, providers}:
                            what the run's job learnt of them, the run's process loading none)
    service.open()          the run opened on the service (open_run): the timed credentials its plugins
                            and agent declare and its token providers (CRED-13); its credentials
                            directory, which the run's container gets at /run/credentials (CRED-01)
    service.mint()          once every host stage is done: the first mints (TOK-09, TOK-11)
    service.close()         the run over (close_run, SVC-35)
"""
from __future__ import annotations

import hashlib
import sys

from common.host import Die, say, warn
from interfaces.plugin.host import api as plugin_api
from interfaces.service.host.credentials import Credentials, Error

from .holds import Hold

TARGET = "/run/credentials"
JOURNAL = "journalctl --user -u claude-sandbox-credentials.service"  # where its refreshes are logged (TOK-17, TOK-74)


def declarations(agent_api, loaded: dict) -> list[dict]:
    """The timed credentials the run's plugins (`loaded`, in priority order) and its agent declare
    in their register(api) (PLG-52), as the credentials service takes them."""
    found = [{"owner": f"plugin:{name}", "name": n, "interval": interval, "timeout": timeout}
             for name, api in loaded.items() for n, interval, _, timeout in api.credentials]
    if agent_api is not None:
        found += [{"owner": f"agent:{agent_api.name}", "name": n, "interval": interval, "timeout": timeout}
                  for n, interval, _, timeout in agent_api.credentials]
    return found


def owner_label(owner: str) -> str:
    kind, _, name = owner.partition(":")
    return f"{kind.capitalize()} '{name}'"


def check_declarations(declared: list[dict]) -> None:
    """CRED-08: no two of a run's plugins, or a plugin and the agent, declare one credential."""
    seen: dict = {}
    for d in declared:
        if d["name"] in seen:
            raise Die(f"{owner_label(seen[d['name']])} and {owner_label(d['owner'])} both declare the timed credential "
                      f"'{d['name']}': a credential is one plugin's or the agent's.")
        seen[d["name"]] = d["owner"]


def service_run(run_id: str, key: str) -> str:
    """The run's id on the services: its RUN_ID and a digest of what else makes it the run (its
    project, its project group, or without either its directory: INST-01), so that two runs of one
    RUN_ID are two runs there too, each with its own credentials and identities."""
    return f"{run_id}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


class RunCredentials:
    """The run (its stage's environment `stage.env`: RUN_ID) on the credentials service, as the
    driver: what its plugins (`loaded`) and agent (`agent_api`) declare, and its token providers. `run`:
    the run's id on the service (service_run), its RUN_ID where none is given; its hooks' identities name it."""

    def __init__(self, stage, agent_api, loaded: dict, run: str | None = None, declared=None):
        self.stage, self.env = stage, dict(stage.env)
        self.run = run or self.env["RUN_ID"]
        stage.spec.state[plugin_api.SERVICE_RUN] = self.run
        if declared is not None:  # what the run's job learnt of them (stages.RunJob.declarations): {credentials, providers}
            self.declared, self.providers = list(declared["credentials"]), list(declared["providers"])
        else:
            self.declared = declarations(agent_api, loaded)
            self.providers = plugin_api.providers_of(loaded)
        check_declarations(self.declared)
        self.opened: dict | None = None
        self.hold: Hold | None = None
        self.service = Credentials(None, self.env)

    def open(self) -> dict:
        """open_run, once (SVC-34, CRED-01): {"credentials": the run's directory}; the run held from then on (SVC-76)."""
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, self.env, self.declared, self.providers)
                self.hold = Hold(self.service.client, self.run)
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def mount(self) -> str:
        """The spec's entry that mounts the run's credentials read-only at /run/credentials (SVC-40)."""
        return f"mount:ro:{TARGET}:{self.open()['credentials']}"

    def mint(self) -> None:
        """TOK-09, TOK-11: every timed credential minted for the first time, before the image is
        built; one that fails stops the run with what its mint said. Where the refreshes are logged
        said (TOK-17): the credentials service's journal."""
        if not self.declared:
            return
        try:
            done = self.service.mint(self.run)
        except Error as e:
            raise Die(e.message) from None
        if done.get("said"):  # what the mints warned of (TOK-12), for whoever watches
            say(done["said"].rstrip("\n"), file=sys.stderr)
        if done["credentials"]:
            say(f"🔑 Credentials: {' '.join(done['credentials'])} (refreshes logged: {JOURNAL})")

    def close(self) -> None:
        """close_run (SVC-35): its credentials gone; where the service cannot be reached, it closes the run
        once nothing holds it any more (SVC-34)."""
        if self.opened is None:
            return
        if self.hold is not None:
            self.hold.closing()
        try:
            self.service.close_run(self.run)
        except Error as e:
            warn("credentials", f"closing run {self.run} failed: {e.message}; the service closes it once the run's process ends")
        if self.hold is not None:
            self.hold.finish()
