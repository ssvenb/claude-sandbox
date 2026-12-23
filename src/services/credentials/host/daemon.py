#!/usr/bin/env python3
"""Layer 3, the credentials service's daemon (REQUIREMENTS.md › Services › The credentials service):
one per user, its systemd user unit's command (service.json). It hands each run's container its
short-lived credentials as files of the run's own directory (credentials/runs/<RUN_ID>/credentials),
which the driver interface mounts read-only at /run/credentials (CRED-01), and answers the token
interface (PLG-33).

Its ops, on the service interface (services/interface):

    open_run, close_run, forget_run   the driver's (SVC-34..SVC-36): open_run takes besides the run's
                                      id, process, environment and the driver interface's job command
                                      the timed credentials its plugins and agent declare
                                      (`credentials`: [{owner, name, interval, timeout}]) and its token
                                      providers (`providers`: [{plugin, type, answers, gives}]) (CRED-13);
                                      it answers the run's credentials directory
    mint(run)                         the driver's, once every host stage is done: each timed credential
                                      minted for the first time (TOK-09; one failing fails it, TOK-11),
                                      then again every `interval` (TOK-14..TOK-19), each mint a job
    put(name, data), remove(name)     a run's plugin's or agent's: a credential in place, or gone
                                      (CRED-02..CRED-05)
    token(type, which, project, job)  a token of a provider enabled in the caller's configuration: a
                                      run's, or for a polling job the project's without a role
                                      (`project`, whose providers its catalog job names, `job` the
                                      driver interface's job command); each mint a job (CRED-11),
                                      an answer reused for the time it gives, in memory alone (CRED-12)
    has_token(type)                   whether a provider enabled in the run would answer, minting nothing

It names no plugin, reads no manifest and imports no plugin's code: every mint, provider and catalog
is a job of the driver interface's command (SVC-41). The standard library alone.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Repeated, get_logger, now_stamp  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.credentials.host import tokens  # noqa: E402
from services.credentials.host.limits import DATA_MAX, INTERVAL, TIMEOUT, name_ok, whole  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.server import RUNS, Error, Run, Service  # noqa: E402
from services.interface.server import jobs  # noqa: E402

TICK = 60  # seconds between two looks at a run's deadlines (TOK-15)
PROVIDER_TIMEOUT = 30  # seconds a provider's mint has (CRED-11)
CATALOG_TIMEOUT = 60  # seconds a project's catalog job has
PROJECT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
OWNER = re.compile(r"(plugin|agent):[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
CREDENTIALS = "credentials"  # in a run's directory: its files, mounted into its container


def label(owner: str) -> str:
    """How a refusal names a credential's owner: Plugin 'netbird', Agent 'claude'."""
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


def contents(files) -> dict:
    """Each of a configuration's files (its catalog's `files`) and a digest of what it holds now, None
    where it cannot be read: what tells the configuration changed, however its files were written."""
    digests = {}
    for path in sorted(files):
        try:
            digests[path] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            digests[path] = None
    return digests


class Credentials(Service):
    def __init__(self):
        super().__init__("credentials", run_args={"credentials": ("array", False), "providers": ("array", False)},
                         log=get_logger("credentials"))
        self.reused: dict = {}  # (configuration, type, which): (token, until): in memory alone (CRED-12, TOK-58)
        self.reuse_lock = threading.Lock()
        self.refreshers: dict = {}  # run id: the Event that stops its refresher
        self.failing: dict = {}  # (run id, credential): its refresh, a repeated operation (TOK-74, LOG-34..LOG-37)
        self.failing_lock = threading.Lock()  # each run's refresher and closing() use `failing`
        self.op("mint", args={"run": "string"}, callers=("driver",))(self.first_mint)
        self.op("put", args={"name": "string", "data": "string"}, callers=("plugin", "agent"))(self.put)
        self.op("remove", args={"name": "string"}, callers=("plugin", "agent"))(self.remove)
        self.op("token", args={"type": "string", "which": ("string", False), "project": ("string", False),
                               "job": ("array", False)}, callers=("plugin", "agent", "poll"))(self.token)
        self.op("has_token", args={"type": "string"}, callers=("plugin", "agent"))(self.has_token)

    def namespace(self, env):
        return Storage("credentials", RUNS, env)

    def working(self, run_id):
        return [CREDENTIALS]

    # --- a run ----------------------------------------------------------------------------------

    def opened(self, run: Run, restored: bool) -> dict:
        declared = run.args.get("credentials") or []
        providers = run.args.get("providers") or []
        if not restored:
            self.check_declared(declared)
            self.check_providers(providers)
            if not run.args.get("job") and (declared or providers):
                raise Error("bad_request", "open_run: a run with timed credentials or token providers needs the job command (job)")
            run.state = {"owners": {d["name"]: d["owner"] for d in declared}, "minted": False, "due": {}}
        directory = run.dir / CREDENTIALS
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
        if restored and run.state.get("minted"):
            self.start_refresher(run)
        return {"credentials": str(directory)}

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

    def forgetting(self, run_id: str) -> None:
        with self.reuse_lock:
            for key in [k for k in self.reused if k[0] == ("run", run_id)]:
                del self.reused[key]

    # --- what a run's plugin or agent puts and removes (CRED-02..CRED-05) -----------------------

    def owner_of(self, call) -> str:
        return f"{call.caller.kind}:{call.caller.name}"

    def place(self, run: Run, name: str, raw: bytes) -> None:
        """`raw` as the credential `name`, replacing one of that name in one step (CRED-02): written
        beside the run's credentials directory, then renamed into it, mode 0600: readable in the
        container by the agent's user, which takes the host user's uid (an SSH key as ssh wants it)."""
        tmp = run.dir / f".put-{name}-{threading.get_ident()}"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            tmp.chmod(0o600)
            tmp.replace(run.dir / CREDENTIALS / name)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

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
            (run.dir / CREDENTIALS / name).unlink(missing_ok=True)
            if owner is not None and name not in {d["name"] for d in run.args.get("credentials") or []}:
                del run.state["owners"][name]
                self.save(run)
        return None

    # --- timed credentials (CRED-06, CRED-09) -----------------------------------------------------

    def mint_one(self, run: Run, declared: dict, told: list | None = None) -> bool:
        """One mint of a timed credential, as a job of its owner's for the run: whether it gave one
        (None gives none). Error where it failed. What the job wrote to its stderr goes to `told`."""
        kind, _, name = declared["owner"].partition(":")
        said = jobs.run([*run.args["job"], "mint", kind, name, declared["name"]], run.args["env"],
                        wire.sign(f"{kind}:{name}@{run.id}", self.key), declared["timeout"], said=told)
        if said is None:
            (run.dir / CREDENTIALS / declared["name"]).unlink(missing_ok=True)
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
        """TOK-09, TOK-11: every timed credential of the run minted for the first time (each a job, side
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
                # TOK-11: all the minter wrote to its standard error, its first line (SVC-46) first.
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
        """When a credential minted at `now` is minted again: its refresh deadline (LOG-22, TOK-74)."""
        return f"next refresh at {now_stamp(now + declared['interval'])}"

    def start_refresher(self, run: Run) -> None:
        if run.id in self.refreshers or not run.args.get("credentials"):
            return
        stop = self.refreshers[run.id] = threading.Event()
        threading.Thread(target=self.refresh, args=(run, stop), daemon=True, name=f"refresh-{run.id}").start()

    def refresh(self, run: Run, stop: threading.Event) -> None:
        """TOK-14..TOK-17, TOK-19: each timed credential minted again once its deadline (wall-clock,
        looked at once a minute) is past; a failed one kept as it was and tried again a minute later;
        each attempt in the service's diagnostics (TOK-74), none on the run's terminal."""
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
                    self.log.info(f"run {run.id}: {done}")  # TOK-74, LOG-22
            except Exception as e:  # noqa: BLE001 - logged, and tried again at the next look
                why = e.message if isinstance(e, Error) else str(e) or type(e).__name__
                # TOK-16, TOK-74, LOG-34, LOG-35: warned once a reason, the previous token kept
                repeated.failed(" ".join(why.split()), "the previous one is kept; it retries in a minute")

    # --- the token interface (CRED-11, CRED-12, CRED-15) ----------------------------------------

    def configuration(self, call, project, job):
        """Whose configuration a token request is made in, and how its providers are asked: (its key,
        its providers, the environment and job command their jobs run with, their identity's suffix,
        whether it is without a role)."""
        if call.caller.kind == "poll":
            if project is None or job is None:
                raise Error("bad_request", "token: a polling job names its project and the job command (project, job)")
            if not PROJECT.fullmatch(project):
                raise Error("bad_request", f"token: '{project}' is no project's name")
            if not job or not all(isinstance(w, str) for w in job):
                raise Error("bad_request", "token: job is a command, a list of strings")
            return ("project", project), None, dict(os.environ), list(job), "", True
        run = call.run
        return ("run", run.id), run.args.get("providers") or [], run.args["env"], run.args.get("job"), f"@{run.id}", False

    def token(self, call, type, which="repo", project=None, job=None):
        if which not in tokens.WHICH:
            raise Error("bad_request", f"token: which is one of {', '.join(tokens.WHICH)}, not {which!r}")
        key, providers, env, command, at, without_role = self.configuration(call, project, job)
        if providers is None:  # a project's: what its catalog job names (CRED-13), asked each time
            catalog = jobs.run([*command, "catalog", project], env, None, CATALOG_TIMEOUT)
            if not isinstance(catalog, dict) or "ok" not in catalog:
                why = catalog.get("error") if isinstance(catalog, dict) else None
                raise Error("failed", f"the project's catalog: {why or 'no answer'}")
            found = catalog["ok"] or {}
            providers = found.get("providers") or []
            # The configuration as it is now (its files' content, its providers): a token reused
            # for it before it changed is not its own (CRED-15); the same content written again is.
            key = (*key, json.dumps([contents(found.get("files") or {}), providers], sort_keys=True))
        cached = (key, type, which)
        with self.reuse_lock:
            found = self.reused.get(cached)
            if found is not None and time.time() < found[1]:
                return {"token": found[0], "why": None}
            self.reused.pop(cached, None)
        told: list = []
        for p in providers:
            if p.get("type") != type or which not in (p.get("answers") or ["repo"]):
                continue
            who = f"Plugin '{p['plugin']}'"
            argv = [*command, "view-provide", project, p["plugin"], type, which] if without_role else \
                [*command, "provide", p["plugin"], type, which]
            before = len(told)
            try:
                said = jobs.run(argv, env, wire.sign(f"plugin:{p['plugin']}{at}", self.key), PROVIDER_TIMEOUT, said=told)
            except Error as e:  # all it wrote to its stderr, for the mint that asked (TOK-11, PLG-36)
                raise with_stderr(e, "".join(told[before:])) from None
            try:
                token, reuse = tokens.answer(who, type, which, said)
            except ValueError as e:
                raise Error("failed", str(e)) from None
            if token is None:
                continue
            if reuse:
                with self.reuse_lock:
                    self.reused[cached] = (token, time.time() + reuse)
            return {"token": token, "why": None, "said": "".join(told)}
        return {"token": None, "why": tokens.why(type, without_role), "said": "".join(told)}

    def has_token(self, call, type):
        run = call.run
        for p in run.args.get("providers") or []:
            if p.get("type") != type or "repo" not in (p.get("answers") or ["repo"]):
                continue
            if not p.get("gives"):
                return True
            said = jobs.run([*run.args["job"], "gives", p["plugin"], type], run.args["env"],
                            wire.sign(f"plugin:{p['plugin']}@{run.id}", self.key), PROVIDER_TIMEOUT)
            if said is True:
                return True
        return False


if __name__ == "__main__":
    sys.exit(Credentials().main())
