#!/usr/bin/env python3
"""Layer 3, the credential proxy's daemon (REQUIREMENTS.md › Services › The credential proxy): one per
user, its container's command (service.json), on the service interface (services/interface).
Its control is on the service interface, its data plane stays HTTP over unix sockets (UPX-03, AGT-10):

    serve(name, routes, env)   a run's plugin or agent: the route set `name` of the caller's run
                               (CPX-01), its routes as credential_proxy_serve takes them (proxy.py says
                               what a route holds), their `${VAR}`s and proxy variables from `env`, the
                               environment of the run that serves them (CPX-02, UPX-25, UPX-41), never
                               this daemon's: {dir, sandbox?, siblings?}, the directories of the
                               sockets each kind of container gets (mounted at /run/credential-proxy/<name>)
    stop(name)                 that route set no longer served, its sockets gone

A route set lives in a directory of the run's own (runs/<run>/<name>-<8 hex digits>, in this service's
directory, SVC-39: a directory of each serve's own, which no earlier run of that id had): `routes.json` (the
routes as they were served, for whoever looks: nothing reads it back) and, for each kind of container a route
is for, `sandbox/` and `siblings/` holding its routes' sockets (`<route>.sock`) and the `routes` file the
container's forwarder reads: only those two are mounted, never the run's directory. What a restarted daemon
serves it from again is kept in the run's record (the storage port's). It is served from the run's `serve` until its `stop` or the run's close (UPX-24): no two runs share one.

A route's `auth.credential` is asked of the user's executor for each request (UPX-29: the worker user-files), in the settings directory
the run's driver had (`user`, which open_run takes: {settings_dir, host_files}); this service opens none of the user's files (USR-01). Its `auth.provider`, an agent's or a plugin's code, is
run as a job of the run's executor (SVC-41) as the caller that served it, with the run's environment, never
in this process (CPX-03, CPX-05): the job answers {headers, reuse?, files?}, and its headers are added to each request for `reuse`
seconds, but not once the user's executor has told that a file `files` names has changed (a new login: AGT-13), nor once the authentication its options
name (`credential`), asked for with each request too and handed to the job, is another. A job that fails or runs
longer than 30 s answers the request 502, nothing relayed, and runs again for the next one (CPX-04).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.credproxy.host import proxy  # noqa: E402
from common.host import get_logger  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.interface.server import RUNS, Error, Run, Service  # noqa: E402
from services.interface.server.jobs import UNHEARD, USERS, Failed, UserFiles  # noqa: E402

SERVICE = "credproxy"  # its name, and its directory's (SVC-10)
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # a route set's name: /run/credential-proxy/<name>
KINDS = ("sandbox", "siblings")  # the containers a route is for, each a directory of sockets of its own
PROVIDER_TIMEOUT = 30  # seconds a provider's job may take (CPX-04)
REUSE_MAX = 24 * 3600  # seconds a provider's credential is reused, at most


class Provided:
    """A route's provider, as the daemon has it: each request's headers from a job of the run's
    (`ask(path, options, given)`), reused as its answer says (CPX-03); one job at a time. `given(name)`: the authentication its options name,
    as it is now; `files`: what the user's executor says of the user's files."""

    def __init__(self, path: str, options: dict, ask, given, files: UserFiles):
        self.path, self.options, self.ask, self.given, self.files = path, options, ask, given, files
        self.lock = threading.Lock()
        self.kept = None  # (headers, until, the authentication they were made with, the paths of the files it read, files.mark() before)

    def headers(self) -> dict:
        with self.lock:
            name = self.options.get("credential")
            entry = self.given(name) if isinstance(name, str) and name else None
            if self.kept is not None:
                headers, until, of, paths, mark = self.kept
                if time.monotonic() < until and of == entry and self.files.fresh(paths, mark):
                    return dict(headers)
                self.kept = None
            mark = self.files.mark()
            try:
                said = self.ask(self.path, self.options, entry)
            except Failed as e:  # the provider's own message, the proxy's answer (CPX-06)
                raise proxy.Said(e.message) from None
            headers = said.get("headers") if isinstance(said, dict) else None
            if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
                raise Error("failed", "the provider's job answered no headers")
            reuse, files = said.get("reuse"), said.get("files") or {}
            if isinstance(files, list):  # without their versions: asked for once more as they are watched
                files = {path: UNHEARD for path in files}
            if isinstance(reuse, (int, float)) and not isinstance(reuse, bool) and reuse > 0 \
                    and isinstance(files, dict) and all(isinstance(f, str) for f in files):
                self.files.watch(files)
                self.kept = (dict(headers), time.monotonic() + min(reuse, REUSE_MAX), entry, list(files), mark)
            return dict(headers)


class RouteSet:
    """A run's route set: its routes' servers, a socket each per kind of container, in `directory`."""

    def __init__(self, directory: Path, routes: list, servers: list, owner: str):
        self.directory, self.routes, self.servers, self.owner = directory, routes, servers, owner

    def close(self) -> None:
        stopping = [threading.Thread(target=s.shutdown, daemon=True) for s in self.servers]
        for t in stopping:
            t.start()
        for t in stopping:
            t.join(5)
        for s in self.servers:
            s.server_close()
        shutil.rmtree(self.directory, ignore_errors=True)


def _write(path: Path, text: str, mode: int) -> None:
    """`text` as the file `path` (mode `mode`), replacing one there atomically: a container reading
    it (its forwarder, the routes file) never finds it half written."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _unreachable(route: str, what: str, url: str) -> Error:
    return Error("refused", f"serve: the route {route}: {what}, {proxy.bare_url(url)}, is on this machine's loopback, which the credential proxy's container does "
                            "not reach: have that service listen on an address of Docker's bridge too, and name it as host.docker.internal")


class CredentialProxy(Service):
    def __init__(self):
        super().__init__(SERVICE, run_args={"user": ("object", False)}, log=get_logger("credential proxy"), has_jobs=True)
        self.files = UserFiles(self.jobs)
        self.sets: dict = {}  # (run id, name): RouteSet
        self.sets_lock = threading.Lock()
        self.op("serve", args={"name": "string", "routes": "array", "env": "object"},
                callers=("plugin", "agent"))(self.serve_set)
        self.op("stop", args={"name": "string"}, callers=("plugin", "agent"))(self.stop_set)

    def namespace(self, env):
        return Storage("credproxy", RUNS, env)

    def working(self, run_id):
        """The route sets' directories there are of the run, one a daemon killed as it served it had made too."""
        return [found.name for found in self.run_dir(run_id).glob("*-????????")]

    def connected(self, identity: str) -> None:
        if identity == USERS:
            self.files.connected()

    # --- a run ------------------------------------------------------------------------------------

    def opened(self, run: Run, restored: bool) -> dict | None:
        """A run taken back after a restart (SVC-37): its route sets served again, in the directories
        its containers have mounted."""
        if restored:
            for name, kept in sorted((run.state.get("sets") or {}).items()):
                try:
                    self._serve(run, name, kept["routes"], kept["env"], kept["caller"], kept.get("dir"))
                except (Error, KeyError, TypeError) as e:
                    self.log.warning(f"run {run.id}: its route set {name} could not be served again: "
                                     f"{getattr(e, 'message', e)}; the run goes on without it")
        return None

    def closing(self, run: Run) -> None:
        """SVC-35: the run's route sets no longer served (CPX-01)."""
        with self.sets_lock:
            gone = [k for k in self.sets if k[0] == run.id]
            closing = [self.sets.pop(k) for k in gone]
        for s in closing:
            s.close()

    # --- its ops ------------------------------------------------------------------------------------

    def serve_set(self, call, name, routes, env):
        run = call.run
        if not NAME.fullmatch(name):
            raise Error("bad_request", f"serve: '{name}' is no route set's name (lowercase letters, digits and '-')")
        if not routes or not all(isinstance(r, dict) for r in routes):
            raise Error("bad_request", "serve: routes is a non-empty array of routes (objects)")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
            raise Error("bad_request", "serve: env maps names to strings")
        if call.caller.kind == "agent" and any((r.get("containers") or "both") != "sandbox" for r in routes):
            raise Error("bad_request", f"serve: an agent's routes are the sandbox's alone: give each of '{name}' "
                                       '"containers": "sandbox"')
        with self.sets_lock:
            held = self.sets.get((run.id, name))
            if held is not None and held.owner != call.caller.identity:
                raise Error("conflict", f"serve: the route set '{name}' of run {run.id} is {held.owner}'s")
        said = self._serve(run, name, routes, env, call.caller.identity)
        with run.lock:
            run.state.setdefault("sets", {})[name] = {"routes": routes, "env": env, "caller": call.caller.identity,
                                                      "dir": Path(said["dir"]).name}
        self.save(run)
        return said

    def stop_set(self, call, name):
        run = call.run
        with self.sets_lock:
            held = self.sets.get((run.id, name))
            if held is not None and held.owner != call.caller.identity:
                raise Error("conflict", f"stop: the route set '{name}' of run {run.id} is {held.owner}'s")
            if held is not None:
                del self.sets[(run.id, name)]
        if held is not None:
            held.close()
        with run.lock:
            (run.state.get("sets") or {}).pop(name, None)
        self.save(run)
        return None

    # --- serving --------------------------------------------------------------------------------------

    def _provider(self, run: Run, caller: str):
        """What runs a route's provider: a job of the run's (CPX-03), as `caller`, with the run's
        environment; the path checked to be an agent's or a
        plugin's code (which the job checks: of its checkout's agents/ or plugins/; a .py file here)."""
        def make(path, options):
            if not (isinstance(path, str) and os.path.isabs(path) and path.endswith(".py")):
                raise ValueError(f"auth.provider {path!r} is not a provider of an agent's or a plugin's (a .py file)")

            def ask(path, options, entry):
                return self.jobs.run("credential-provider", [path, json.dumps(options)], caller=caller, run=run,
                                     timeout=PROVIDER_TIMEOUT, input=None if entry is None else json.dumps(entry))
            return Provided(path, options, ask, self._given(run), self.files)
        return make

    def _given(self, run: Run):
        """An authentication as it is now, where the run has its own (UPX-29)."""
        user = run.args.get("user") or {}
        return lambda name: self.files.get(name, user.get("settings_dir"), user.get("host_files"))

    def _allowed(self, run: Run, parsed: list, again: bool) -> None:
        """CPX-09, CPX-10: refused where a route names an authentication that the run's configuration does not, or leads to the host's loopback, which
        this service's container does not reach, itself or by the `tokenUrl` of its authentication. The user's executor is asked for that alone, once every route is
        one the run may have; not of routes served `again` after a restart, whose authentications it was asked for as they were first."""
        entries = (run.args.get("user") or {}).get("entries") or []
        for r in parsed:
            for name in r.auth_names():
                if name not in entries:
                    raise Error("refused", f"serve: the route {r.name} names the authentication '{name}', which the run's configuration does not name")
        for r in parsed:
            if proxy.on_loopback(r.upstream):
                raise _unreachable(r.name, "its upstream", r.upstream)
        given = self._given(run)
        for r in [] if again else [r for r in parsed if r.injector.name]:  # a provider's says itself where it goes
            try:
                url = given(r.injector.name)["entry"].get("tokenUrl")
            except Error:  # what is wrong with it a request on the route is told (CPX-06)
                continue
            if isinstance(url, str) and proxy.on_loopback(url):
                raise _unreachable(r.name, f"the tokenUrl of its authentication '{r.injector.name}'", url)

    def _serve(self, run: Run, name: str, routes: list, env: dict, caller: str, folder: str | None = None) -> dict:
        """The route set `name` of `run` served anew (one it had stopped first), in its directory
        `folder` of the run's (one made anew where None): its directories."""
        try:
            parsed = [proxy._Route(cfg, env=env, provider=self._provider(run, caller), given=self._given(run)) for cfg in routes]
        except (ValueError, RuntimeError, KeyError, TypeError) as e:
            raise Error("bad_request", f"serve: {e}") from None
        names = [r.name for r in parsed]
        if len(set(names)) != len(names):
            raise Error("bad_request", f"serve: two routes of '{name}' have one name")
        self._allowed(run, parsed, again=folder is not None)
        with self.sets_lock:
            old = self.sets.pop((run.id, name), None)
        if old is not None:
            old.close()
        # A route set taken back after a restart keeps its directories (SVC-37): a running container has
        # them bind-mounted, which holds the directory itself, not its path; its sockets are bound anew in them.
        fresh = folder is None or not re.fullmatch(rf"{re.escape(name)}-[0-9a-f]{{8}}", folder)
        if fresh:
            folder = f"{name}-{secrets.token_hex(4)}"
        directory = run.dir / folder
        if fresh:
            shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(mode=0o700, parents=True, exist_ok=not fresh)
        servers = []
        made = {}
        try:
            _write(directory / "routes.json", json.dumps(routes), 0o600)
            for kind in KINDS:
                mine = [r for r in parsed if kind in r.containers]
                if not mine:
                    continue
                folder = directory / kind
                folder.mkdir(mode=0o755, exist_ok=not fresh)
                folder.chmod(0o755)  # whatever the umask: the agent's uid need not be yours
                _write(folder / "routes", "".join(f"{r.port} {r.name} {int(r.brief)}\n" for r in mine if r.port), 0o644)
                for route in mine:
                    servers.append(proxy.bind(str(folder), f"{route.name}.sock", proxy._handler_for(route)))
                made[kind] = str(folder)
        except BaseException:
            for s in servers:
                s.server_close()
            if fresh:
                shutil.rmtree(directory, ignore_errors=True)
            raise
        for s in servers:
            threading.Thread(target=s.serve_forever, daemon=True, name=f"credproxy-{run.id}-{name}").start()
        with self.sets_lock:
            self.sets[(run.id, name)] = RouteSet(directory, parsed, servers, caller)
        self.log.info(f"run {run.id}: route set {name} served: " + ", ".join(
            f"{r.name} ({'/'.join(r.containers)}) → {proxy.bare_url(r.upstream)}" for r in parsed))
        return {"dir": str(directory), **made}


if __name__ == "__main__":
    sys.exit(CredentialProxy().main())
