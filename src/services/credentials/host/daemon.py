#!/usr/bin/env python3
"""Layer 3, the credentials service's daemon (REQUIREMENTS.md › Services › The credentials service):
one per user, its container's command (service.json). It hands each run's container its
short-lived credentials as a secret of the runtime port, `credentials/<run>`, each a value of it, which the driver
interface has mounted read-only at /run/credentials (CRED-01), and answers the token interface (PLG-33).

Its ops, on the service interface (services/interface):

    open_run, close_run, forget_run   the driver's (SVC-34..SVC-36): open_run takes besides the run's
                                      id and environment the timed credentials its plugins and agent declare
                                      (`credentials`: [{owner, name, interval, timeout}]) and its token
                                      providers (`providers`: [{plugin, type, answers, gives}]) (CRED-13);
                                      it answers the directory the run's credentials are in
    mint(run)                         the driver's, once every host stage is done: each timed credential
                                      minted for the first time (one failing fails it),
                                      then again every `interval`, each mint a job
    put(name, data), remove(name)     a run's plugin's or agent's: a credential in place, or gone
                                      (CRED-02..CRED-05)
    token(type, which, project)       a token of a provider enabled in the caller's configuration: a
                                      run's, or for a polling job the project's without a role
                                      (`project`, whose providers its catalog job names); each mint a job (CRED-11),
                                      an answer reused for the time it gives, in memory alone (CRED-12)
    has_token(type)                   whether a provider enabled in the run would answer, minting nothing
    settings, google                  the driver's: the authentications that the user has entered, and the sandbox's own identity at Google
    entered, authentication, changes  the stack's executor's: the same as whoever goes by them has them (authentications.py)

It names no plugin, reads no manifest and imports no plugin's code: every mint, provider and catalog
is a job of a job executor's (SVC-41): a run's of the run's own, a polling job's of the stack's. The
standard library alone.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Repeated, get_logger, now_stamp  # noqa: E402
from orchestration.host.runtime import PortError, Runtime  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.credentials.host import tokens  # noqa: E402
from services.credentials.host.limits import DATA_MAX, INTERVAL, TIMEOUT, name_ok, whole  # noqa: E402
from services.interface.server import RUNS, Error, Run, Service  # noqa: E402
from services.interface.server.jobs import STACKS, Watching  # noqa: E402
from services.credentials.host import contract  # noqa: E402
from services.credentials.host.authentications import COLLECTIONS, Authentications  # noqa: E402

TICK = 60  # seconds between two looks at a run's deadlines
PROVIDER_TIMEOUT = 30  # seconds a provider's mint has (CRED-11)
CATALOG_TIMEOUT = 60  # seconds a project's catalog job has
PROJECT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
OWNER = re.compile(r"(plugin|agent):[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
CREDENTIALS = "credentials"  # in a run's directory: where its secret lies (ARCHITECTURE.md › Volumes and secrets on Docker)


def label(owner: str) -> str:
    """How a refusal names a credential's owner: Plugin 'NAME', Agent 'NAME'."""
    kind, _, name = owner.partition(":")
    return f"{kind.capitalize()} '{name}'"


def check_name(name) -> None:
    if not name_ok(name):
        raise Error("bad_request", f"{name!r} is no credential's name: 1 to 64 letters, digits, '_', '.' and '-', "
                                   "not starting with '.' or '-'")


def check_data(data) -> bytes:
    if not isinstance(data, str):
        raise Error("bad_request", "a credential's data is text")
    raw = data.encode("utf-8", "surrogatepass")
    if len(raw) > DATA_MAX:
        raise Error("bad_request", f"a credential's data is text of at most 64 KiB, not {len(raw)} bytes")
    return raw


def with_stderr(e: Error, stderr: str) -> Error:
    """A failed job's error with all it wrote to its standard error: that text where its first line
    is the error's own (SVC-46), else the error's message followed by it; the error as it is where
    the job wrote nothing."""
    stderr = stderr.strip()
    if not stderr:
        return e
    first = stderr.splitlines()[0].strip()
    return Error(e.kind, stderr if first == e.message.strip() else f"{e.message}\n{stderr}")


class Credentials(Service):
    def __init__(self):
        super().__init__("credentials", run_args={"credentials": ("array", False), "providers": ("array", False)},
                         log=get_logger("credentials"), has_jobs=True)
        self.files = Watching(self.jobs)  # what a project's configuration is read from (USR-04, USR-05)
        self.authentications = Authentications(self)
        self.reused: dict = {}  # (configuration, type, which): (token, until, those files, files.mark() before): in memory alone (CRED-12)
        self.reuse_lock = threading.Lock()
        self.catalogs: dict = {}  # project: (its configuration's providers, {file: version} it was read from, files.mark() before), as last answered
        self.refreshers: dict = {}  # run id: the Event that stops its refresher
        self.failing: dict = {}  # (run id, credential): its refresh, a repeated operation (LOG-34..LOG-37)
        self.failing_lock = threading.Lock()  # each run's refresher and closing() use `failing`
        self.op("mint", args=contract.declared("mint"), callers=("driver",))(self.first_mint)
        self.op("put", args=contract.declared("put"), callers=("plugin", "agent"))(self.put)
        self.op("remove", args=contract.declared("remove"), callers=("plugin", "agent"))(self.remove)
        self.op("token", args=contract.declared("token"),
                callers=("plugin", "agent", "poll"))(self.token)
        self.op("has_token", args=contract.declared("has_token"), callers=("plugin", "agent"))(self.has_token)

    def namespace(self, env):
        return Storage("credentials", {**RUNS, **COLLECTIONS}, env)

    def serve(self) -> None:
        self.authentications.start()
        super().serve()

    def ask(self, op: str, **fields):
        """The runtime port's answer, in this service's HOME, or its error as the wire's."""
        try:
            return Runtime({**os.environ, "HOME": str(self.home)}).ask(op, fields)
        except PortError as e:
            raise Error(e.kind, e.message) from None

    @staticmethod
    def secret(run_id: str) -> str:
        """The name of a run's credentials."""
        return f"credentials/{run_id}"

    def connected(self, identity: str) -> None:
        if identity == STACKS:
            self.files.connected()

    # --- a run ----------------------------------------------------------------------------------

    def opened(self, run: Run, restored: bool) -> dict:
        declared = run.args.get("credentials") or []
        providers = run.args.get("providers") or []
        if not restored:
            self.check_declared(declared)
            self.check_providers(providers)
            run.state = {"owners": {d["name"]: d["owner"] for d in declared}, "minted": False, "due": {}}
            self.ask("secret.put", name=self.secret(run.id), key="none", data=b"")  # made, empty (CRED-01): the agent's container has it mounted, and
            self.ask("secret.remove", name=self.secret(run.id), key="none")  # who asks for that neither sees nor makes it
        if restored and run.state.get("minted"):
            self.start_refresher(run)
        return {"credentials": str(run.dir / CREDENTIALS)}

    @staticmethod
    def check_declared(declared: list) -> None:
        """What the driver says the run's plugins and agent declare (CRED-06, CRED-07), and no name
        declared twice (CRED-08)."""
        seen = {}
        for d in declared:
            if not isinstance(d, dict) or not isinstance(d.get("owner"), str) or not OWNER.fullmatch(d["owner"]):
                raise Error("bad_request", f"open_run: a timed credential is {{owner, name, interval, timeout}}, not {d!r}")
            check_name(d.get("name"))
            if not whole(d.get("interval"), *INTERVAL) or not whole(d.get("timeout"), *TIMEOUT):
                raise Error("bad_request", f"open_run: {label(d['owner'])}'s timed credential '{d['name']}' needs an interval "
                                           f"of {INTERVAL[0]} to {INTERVAL[1]} s and a timeout of {TIMEOUT[0]} to {TIMEOUT[1]} s")
            if d["name"] in seen:
                raise Error("conflict", f"{label(seen[d['name']])} and {label(d['owner'])} both declare the timed "
                                        f"credential '{d['name']}'")
            seen[d["name"]] = d["owner"]

    @staticmethod
    def check_providers(providers: list) -> None:
        for p in providers:
            if not (isinstance(p, dict) and isinstance(p.get("plugin"), str) and isinstance(p.get("type"), str)
                    and isinstance(p.get("answers"), list) and set(p["answers"]) <= set(tokens.WHICH)):
                raise Error("bad_request", f"open_run: a token provider is {{plugin, type, answers, gives}}, not {p!r}")

    def closing(self, run: Run) -> None:
        stop = self.refreshers.pop(run.id, None)
        if stop is not None:
            stop.set()
        with self.failing_lock:
            for key in [k for k in self.failing if k[0] == run.id]:
                del self.failing[key]
        self.ask("secret.remove", name=self.secret(run.id))  # CRED-10

    def forgetting(self, run_id: str) -> None:
        self.ask("secret.remove", name=self.secret(run_id))  # of a run that is not open too: one that could not be taken back
        with self.reuse_lock:
            for key in [k for k in self.reused if k[0] == ("run", run_id)]:
                del self.reused[key]

    # --- what a run's plugin or agent puts and removes (CRED-02..CRED-05) -----------------------

    def owner_of(self, call) -> str:
        return f"{call.caller.kind}:{call.caller.name}"

    def place(self, run: Run, name: str, raw: bytes) -> None:
        """`raw` as the credential `name`, replacing one of that name in one step (CRED-02): readable in the container by the
        agent's user, which takes the host user's uid, alone (an SSH key as ssh wants it)."""
        self.ask("secret.put", name=self.secret(run.id), key=name, data=raw)

    def put(self, call, name, data):
        check_name(name)
        raw = check_data(data)
        run, me = call.run, self.owner_of(call)
        with run.lock:
            owner = run.state["owners"].get(name)
            if owner is not None and owner != me:
                raise Error("conflict", f"the credential '{name}' is {label(owner)}'s, not {label(me)}'s")
            if run.closed.is_set():
                raise Error("refused", f"{call.caller.identity} may not call put: its run closed")
            self.place(run, name, raw)
            run.state["owners"][name] = me
            self.save(run)
        return None

    def remove(self, call, name):
        check_name(name)
        run, me = call.run, self.owner_of(call)
        with run.lock:
            owner = run.state["owners"].get(name)
            if owner is not None and owner != me:
                raise Error("conflict", f"the credential '{name}' is {label(owner)}'s, not {label(me)}'s")
            self.ask("secret.remove", name=self.secret(run.id), key=name)
            if owner is not None and name not in {d["name"] for d in run.args.get("credentials") or []}:
                del run.state["owners"][name]
                self.save(run)
        return None

    # --- timed credentials (CRED-06, CRED-09) -----------------------------------------------------

    def mint_one(self, run: Run, declared: dict, told: list | None = None) -> bool:
        """One mint of a timed credential, as a job of its owner's for the run: whether it gave one
        (None gives none). Error where it failed. What the job wrote to its stderr goes to `told`."""
        kind, _, name = declared["owner"].partition(":")
        said = self.jobs.run("mint", [kind, name, declared["name"]], caller=f"{kind}:{name}@{run.id}", run=run,
                             timeout=declared["timeout"], said=told)
        if said is None:
            self.ask("secret.remove", name=self.secret(run.id), key=declared["name"])
            return False
        if not isinstance(said, str) or not said:
            raise Error("failed", "it minted no text")
        raw = check_data(said)
        with run.lock:
            if run.closed.is_set():
                return False
            self.place(run, declared["name"], raw)
        return True

    def first_mint(self, call, run):
        """CRED-06: every timed credential of the run minted for the first time (each a job, side
        by side); one that fails fails the call, naming its owner and the credential."""
        found = self.runs.get(run)
        if found is None:
            raise Error("not_found", f"run {run} is not open on the credentials service")
        declared = found.args.get("credentials") or []
        failures: dict = {}
        minted: set = set()
        told: dict = {d["name"]: [] for d in declared}

        def one(d):
            try:
                if self.mint_one(found, d, told[d["name"]]):
                    minted.add(d["name"])
            except Error as e:
                failures[d["name"]] = e
            except Exception as e:  # noqa: BLE001 - the run hears of it
                failures[d["name"]] = Error("failed", str(e) or type(e).__name__)
        threads = [threading.Thread(target=one, args=(d,), daemon=True) for d in declared]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for d in declared:
            if d["name"] in failures:
                said = with_stderr(failures[d["name"]], "".join(told[d["name"]]))
                where = f"{label(d['owner'])}: Could not mint credential '{d['name']}'"
                # All the minter wrote to its standard error, its first line (SVC-46) first.
                raise Error(said.kind, f"{where}:\n{said.message}" if "\n" in said.message else f"{where}: {said.message}")
        now = time.time()
        with found.lock:
            found.state["minted"] = True
            found.state["due"] = {d["name"]: now + d["interval"] for d in declared}
            self.save(found)
        for d in declared:
            if d["name"] in minted:
                self.log.info(f"run {found.id}: {d['name']} minted ({label(d['owner'])}); {self.until(now, d)}")  # LOG-22
        if declared:
            self.start_refresher(found)
        return {"credentials": [d["name"] for d in declared if d["name"] in minted],
                "said": "".join(t for d in declared for t in told[d["name"]])}

    @staticmethod
    def until(now: float, declared: dict) -> str:
        """When a credential minted at `now` is minted again: its refresh deadline (LOG-22)."""
        return f"next refresh at {now_stamp(now + declared['interval'])}"

    def start_refresher(self, run: Run) -> None:
        if run.id in self.refreshers or not run.args.get("credentials"):
            return
        stop = self.refreshers[run.id] = threading.Event()
        threading.Thread(target=self.refresh, args=(run, stop), daemon=True, name=f"refresh-{run.id}").start()

    def refresh(self, run: Run, stop: threading.Event) -> None:
        """Each timed credential minted again once its deadline (wall-clock,
        looked at once a minute) is past; a failed one kept as it was and tried again a minute later;
        each attempt in the service's diagnostics (LOG-37), none on the run's terminal."""
        while not stop.wait(TICK):
            if run.closed.is_set():
                return
            self.refresh_due(run, time.time(), stop)

    def refresh_due(self, run: Run, now: float, stop: threading.Event | None = None) -> None:
        """Each timed credential of the run whose deadline is past `now` minted again."""
        for d in run.args.get("credentials") or []:
            if stop is not None and stop.is_set():
                return
            if now < run.state["due"].get(d["name"], 0):
                continue
            with self.failing_lock:
                repeated = self.failing.setdefault((run.id, d["name"]), Repeated(self.log, f"run {run.id}: refreshing {d['name']}"))
            try:
                self.mint_one(run, d)
                with run.lock:
                    run.state["due"][d["name"]] = now + d["interval"]
                    self.save(run)
                done = f"{d['name']} refreshed; {self.until(now, d)}"
                if not repeated.succeeded(done):  # LOG-36: its recovery's line says it
                    self.log.info(f"run {run.id}: {done}")  # LOG-22
            except Exception as e:  # noqa: BLE001 - logged, and tried again at the next look
                why = e.message if isinstance(e, Error) else str(e) or type(e).__name__
                # LOG-34, LOG-35: warned once a reason, the previous token kept
                repeated.failed(" ".join(why.split()), "the previous one is kept; it retries in a minute")

    # --- the token interface (CRED-11, CRED-12, CRED-15) ----------------------------------------

    def configuration(self, call, project):
        """Whose configuration a token request is made in: (its key, the run whose job each provider's is, None for a
        project's without a role, and its providers, None where its catalog job is to name them)."""
        if call.caller.kind == "poll":
            call.caller.plugin_only("token")
            if project is None:
                raise Error("bad_request", "token: a polling job names its project (project)")
            if not PROJECT.fullmatch(project):
                raise Error("bad_request", f"token: '{project}' is no project's name")
            return ("project", project), None, None
        return ("run", call.run.id), call.run, call.run.args.get("providers") or []

    def token(self, call, type, which="repo", project=None):
        if which not in tokens.WHICH:
            raise Error("bad_request", f"token: which is one of {', '.join(tokens.WHICH)}, not {which!r}")
        key, run, providers = self.configuration(call, project)
        read, mark = [], self.files.mark()
        if providers is None:  # a project's: what its catalog job names (CRED-13), asked each time
            providers, files = self.providers_of(project, mark)
            # A token reused for the configuration before it changed is not its own (CRED-15): neither where it has other providers, nor
            # once the stack's executor told that one of what it was read from has changed (USR-05).
            key, read = (*key, json.dumps(providers, sort_keys=True)), list(files)
        cached = (key, type, which)
        with self.reuse_lock:
            found = self.reused.get(cached)
            if found is not None and time.time() < found[1] and self.files.fresh(found[2], found[3]):
                return {"token": found[0], "why": None}
            self.reused.pop(cached, None)
        told: list = []
        for p in providers:
            if p.get("type") != type or which not in (p.get("answers") or ["repo"]):
                continue
            who = f"Plugin '{p['plugin']}'"
            caller = f"plugin:{p['plugin']}"
            before = len(told)
            try:
                said = self.jobs.run("view-provide", [project, p["plugin"], type, which], caller=caller, timeout=PROVIDER_TIMEOUT,
                                     said=told) if run is None else \
                    self.jobs.run("provide", [p["plugin"], type, which], caller=f"{caller}@{run.id}", run=run,
                                  timeout=PROVIDER_TIMEOUT, said=told)
            except Error as e:  # all it wrote to its stderr, for the mint that asked (PLG-36)
                raise with_stderr(e, "".join(told[before:])) from None
            try:
                token, reuse = tokens.answer(who, type, which, said)
            except ValueError as e:
                raise Error("failed", str(e)) from None
            if token is None:
                continue
            if reuse:
                with self.reuse_lock:
                    self.reused[cached] = (token, time.time() + reuse, read, mark)
            return {"token": token, "why": None, "said": "".join(told)}
        return {"token": None, "why": tokens.why(type, run is None), "said": "".join(told)}

    def providers_of(self, project: str, mark: int) -> tuple[list, dict]:
        """The token providers the project's configuration has now, and the files that is read from, watched from here on. With no stack's executor
        to ask, what it said last, as long as none of them is known to have changed (USR-09)."""
        known = self.catalogs.get(project)

        def goes_on() -> bool:
            return known is not None and bool(known[1]) and STACKS not in self.jobs.executors and self.files.fresh(known[1], known[2])
        if goes_on():  # not asked for then: it would be waited for (JOB-06)
            return known[:2]
        try:
            catalog = self.jobs.run("catalog", [project], timeout=CATALOG_TIMEOUT)
        except Error:
            if goes_on():  # it went meanwhile
                return known[:2]
            raise
        if not isinstance(catalog, dict) or "ok" not in catalog:
            why = catalog.get("error") if isinstance(catalog, dict) else None
            raise Error("failed", f"the project's catalog: {why or 'no answer'}")
        found = catalog["ok"] or {}
        providers, files = found.get("providers") or [], found.get("files") or {}
        self.files.watch(files)
        self.catalogs[project] = (providers, files, mark)
        return providers, files

    def has_token(self, call, type):
        run = call.run
        for p in run.args.get("providers") or []:
            if p.get("type") != type or "repo" not in (p.get("answers") or ["repo"]):
                continue
            if not p.get("gives"):
                return True
            said = self.jobs.run("gives", [p["plugin"], type], caller=f"plugin:{p['plugin']}@{run.id}", run=run,
                                 timeout=PROVIDER_TIMEOUT)
            if said is True:
                return True
        return False


if __name__ == "__main__":
    sys.exit(Credentials().main())
