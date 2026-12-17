"""Layer 5, the driver interface's side of the credentials service (REQUIREMENTS.md › Services › The
credentials service): a run opened on it, and the jobs it runs plugin and agent code in.

    service = RunCredentials(stage, agent_api, loaded, job)     (or declared={credentials, providers}:
                            what the run's job learnt of them, the run's process loading none)
    service.open()          the run opened on the service (open_run): the timed credentials its plugins
                            and agent declare and its token providers (CRED-13); its credentials
                            directory, which the run's container gets at /run/credentials (CRED-01)
    service.mint()          once every host stage is done: the first mints (TOK-09, TOK-11)
    service.close()         the run over (close_run, SVC-35)

The jobs, which the credentials service runs as `views.py job KIND ARG…` (views.JOB, SVC-41), each a
process of its own with the run's environment and the caller's token (SVC-44, SVC-45), printing its
answer as one JSON value, or its complaint on stderr and exiting 1 (SVC-46):

    mint KIND NAME CREDENTIAL       a timed credential's mint(run) of plugin (KIND "plugin") or agent NAME
    provide PLUGIN TYPE WHICH       a run's token from PLUGIN's provider of TYPE (CRED-11)
    gives PLUGIN TYPE               whether that provider would answer, minting nothing
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from common.host import Die, say
from interfaces.agent.host import agents
from interfaces.plugin.host import api as plugin_api
from interfaces.plugin.host.plugins import discover, plugin_root
from services.credentials.host.client import Credentials, Error
from services.interface.client import own_token
from services.credentials.host.tokens import Request

TARGET = "/run/credentials"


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
    driver: what its plugins (`loaded`) and agent (`agent_api`) declare, its token providers, and the
    driver interface's job command `job` the service runs their code with. `run`: the run's id on
    the service (service_run), its RUN_ID where none is given; its hooks' identities name it."""

    def __init__(self, stage, agent_api, loaded: dict, job: list[str], run: str | None = None, declared=None):
        self.stage, self.env = stage, dict(stage.env)
        self.run = run or self.env["RUN_ID"]
        stage.spec.state[plugin_api.SERVICE_RUN] = self.run
        if declared is not None:  # what the run's job learnt of them (stages.RunJob.declarations): {credentials, providers}
            self.declared, self.providers = list(declared["credentials"]), list(declared["providers"])
        else:
            self.declared = declarations(agent_api, loaded)
            self.providers = plugin_api.providers_of(loaded)
        check_declarations(self.declared)
        self.job = list(job)
        self.opened: dict | None = None
        self.service = Credentials(None, self.env)

    def open(self) -> dict:
        """open_run, once (SVC-34, CRED-01): {"credentials": the run's directory, "log": its refresh log}."""
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, os.getpid(), self.env, self.job, self.declared, self.providers)
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def mount(self) -> str:
        """The spec's entry that mounts the run's credentials read-only at /run/credentials (SVC-40)."""
        return f"mount:ro:{TARGET}:{self.open()['credentials']}"

    def mint(self) -> None:
        """TOK-09, TOK-11: every timed credential minted for the first time, before the image is
        built; one that fails stops the run with what its mint said. The refresh log said (TOK-17)."""
        if not self.declared:
            return
        try:
            done = self.service.mint(self.run)
        except Error as e:
            raise Die(e.message) from None
        if done.get("said"):  # what the mints warned of (TOK-12), for whoever watches
            print(done["said"].rstrip("\n"), file=sys.stderr, flush=True)
        if done["credentials"]:
            say(f"🔑 Credentials: {' '.join(done['credentials'])} (refresh log: {done['log']})")

    def close(self) -> None:
        """close_run (SVC-35): its credentials gone; where the service cannot be reached, it notices
        the run's process ending itself (SVC-34)."""
        if self.opened is None:
            return
        try:
            self.service.close_run(self.run)
        except Error as e:
            print(f"⚠️  {e.message}", file=sys.stderr, flush=True)


# --- the jobs --------------------------------------------------------------------------------------

def _plugin(name: str):
    root = plugin_root()
    found = next((p for p in discover(root) if p.name == name and p.python), None)
    if found is None:
        raise Die(f"Plugin '{name}' has no plugin.py in this checkout.")
    return plugin_api.load(found, root), root / name


def _provider(name: str, kind: str):
    api, directory = _plugin(name)
    found = next(((mint, gives) for k, mint, gives, _ in api.providers if k == kind), None)
    if found is None:
        raise Die(f"Plugin '{name}' provides no {kind} tokens.")
    return found, directory


def request(name: str, directory: Path, kind: str, which: str, env: dict, without_role: bool) -> Request:
    """What a provider's mint is handed: the request in its configuration (`env`), the plugin's own
    environment and section of it."""
    own = {**env, "PLUGIN_NAME": name, "PLUGIN_DIR": str(directory)}

    def config(filter=".", default=None):
        try:
            return plugin_api.plugin_config(own, name, filter, default)
        except ValueError as e:
            raise Die(str(e)) from None
    return Request(kind, which, own, without_role, config)


def provided(answer):
    """A provider's answer as the credentials service takes it: {"token", "reuse"}, or None."""
    if answer is None or isinstance(answer, dict):
        return answer
    if isinstance(answer, bytes):
        answer = answer.decode(errors="replace")
    return {"token": answer if isinstance(answer, str) else str(answer)}


def mint(kind: str, name: str, credential: str):
    """A timed credential's mint for the run whose environment this job has (CRED-06): its text, or None."""
    env = dict(os.environ)
    if kind == "agent":
        agent = agents.resolve_agent({"AGENT": name})
        api, directory = agents.load(agent), agent.dir
    elif kind == "plugin":
        api, directory = _plugin(name)
    else:
        raise Die(f"no such owner of a credential: {kind}")
    fn = next((fn for n, _, fn, _ in api.credentials if n == credential), None)
    if fn is None:
        raise Die(f"{kind.capitalize()} '{name}' declares no timed credential '{credential}'.")
    value = fn(plugin_api.JobRun(name, directory, env, kind))
    if isinstance(value, bytes):
        value = value.decode()
    if value is not None and not isinstance(value, str):
        raise Die(f"{kind.capitalize()} '{name}': timed credential '{credential}' minted {type(value).__name__}, not text.")
    return value


def provide(plugin: str, kind: str, which: str):
    (fn, _), directory = _provider(plugin, kind)
    return provided(fn(request(plugin, directory, kind, which, dict(os.environ), without_role=False)))


def gives(plugin: str, kind: str) -> bool:
    (_, fn), directory = _provider(plugin, kind)
    return True if fn is None else bool(fn(request(plugin, directory, kind, "repo", dict(os.environ), without_role=False)))


def put_login(path: str, key: str, value: dict, entry: str | None = None, lock: int | None = None) -> None:
    """For a provider that refreshed the user's login (AGT-12, AGT-29): `value` written as `key` (or
    as `key`'s `entry`) of the login file `path`, its other keys kept, by the agent service (AGS-08,
    AGS-09), as the caller this job's token names (the agent of the run). `lock`: the descriptor of
    the file's directory whose lock the provider holds, handed over so that the service writes under
    that same lock. Raises the service's Error where it could not."""
    from services.agent.host.client import AgentService  # noqa: PLC0415

    AgentService(own_token(), dict(os.environ)).agent_login_put(path, key, value, entry, lock)


def credential_provider(path: str, options: str) -> dict:
    """A route's provider (an agent's or a plugin's code), for the credential proxy (CPX-03): run in
    this job, with the run's environment and the caller's token, its `provider(options, core)`'s
    headers: {headers, reuse?, files?}, `reuse` and `files` where its provider says how long they
    hold (its `reuse()`: {seconds, files}) until a file it names changes."""
    from services.credproxy.host import proxy  # noqa: PLC0415 - the provider's `core`

    proxy.AUTH_FILE = proxy.auth_file_in(os.environ)
    proxy.put_login = put_login  # what a provider writes the user's refreshed login with (AGS-08)
    given = proxy.load_provider(path, json.loads(options))
    headers = given.headers()
    answer = {"headers": {str(k): str(v) for k, v in dict(headers).items()}}
    reuse = getattr(given, "reuse", None)
    said = reuse() if callable(reuse) else None
    if isinstance(said, dict):
        answer["reuse"] = said.get("seconds")
        answer["files"] = [str(f) for f in said.get("files") or [] if f]
    return answer


RUN_JOBS = {"mint": (mint, 3), "provide": (provide, 3), "gives": (gives, 2), "credential-provider": (credential_provider, 2)}


def answer_job(fn) -> int:
    """`fn()`'s value printed as the job's answer, one JSON value; what it raised on stderr, exit
    status 1 (SVC-46). What the plugin's code prints goes to stderr: stdout is the answer's alone."""
    sys.stdout.flush()
    answer_fd, stdout = os.dup(1), sys.stdout
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    try:
        value = fn()
        text = json.dumps(value)
    except BaseException as e:  # noqa: BLE001 - whatever it was, its first line is what the service says
        sys.stdout.flush()
        sys.stdout = stdout
        os.dup2(answer_fd, 1)
        os.close(answer_fd)
        message = str(e) or type(e).__name__
        if isinstance(e, Error):
            message = e.message
        sys.stderr.write(message.rstrip("\n") + "\n")
        sys.stderr.flush()
        return 1
    sys.stdout.flush()
    sys.stdout = stdout
    os.dup2(answer_fd, 1)
    os.close(answer_fd)
    stdout.write(text + "\n")
    stdout.flush()
    return 0


def run_job(argv: list[str]) -> int:
    kind, args = (argv[0], argv[1:]) if argv else ("", [])
    found = RUN_JOBS.get(kind)
    if found is None or len(args) != found[1]:
        print(f"no such job: {kind!r} with {len(args)} arguments", file=sys.stderr)
        return 2
    return answer_job(lambda: found[0](*args))
