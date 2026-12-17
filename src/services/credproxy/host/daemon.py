#!/usr/bin/env python3
"""Layer 3, the credential proxy's daemon (REQUIREMENTS.md › Services › The credential proxy): one per
user, its systemd user unit's command (service.json), on the service interface (services/interface).
Its control is on the service interface, its data plane stays HTTP over unix sockets (UPX-03, AGT-10):

    serve(name, routes, env)   a run's plugin or agent: the route set `name` of the caller's run
                               (CPX-01), its routes as credential_proxy_serve takes them (proxy.py says
                               what a route holds), their `${VAR}`s and proxy variables from `env`, the
                               environment of the run that serves them (CPX-02, UPX-25, UPX-41), never
                               this daemon's: {dir, sandbox?, siblings?}, the directories of the
                               sockets each kind of container gets (mounted at /run/credential-proxy/<name>)
    stop(name)                 that route set no longer served, its sockets gone

A route set lives in a directory of the run's own (runs/<run>/<name>, in this service's directory,
SVC-39): `routes.json` (the routes as they were served) and, for each kind of container a route is
for, `sandbox/` and `siblings/` holding its routes' sockets (`<route>.sock`) and the `routes` file the
container's forwarder reads: only those two are mounted, never the run's directory (its run.json). It
is served from the run's `serve` until its `stop` or the run's close (UPX-24): no two runs share one.

A route's `auth.credential` is read from the run's authentications file (SANDBOX_SETTINGS_DIR's
auth.json, of `env`) for each request (UPX-29); its `auth.provider`, an agent's or a plugin's code, is
run as a job (SVC-41) as the caller that served it, with the run's environment and the job command
open_run handed (else this checkout's driver interface's), never in this process (CPX-03, CPX-05):
the job answers {headers, reuse?, files?}, and its headers are added to each request for `reuse`
seconds, but not once a file `files` names has changed (a new login: AGT-13). A job that fails or runs
longer than 30 s answers the request 502, nothing relayed, and runs again for the next one (CPX-04).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.credproxy.host import proxy  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.server import Error, Run, Service  # noqa: E402
from services.interface.server import jobs  # noqa: E402

SERVICE = "credproxy"  # its name, and its directory's (SVC-10)
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # a route set's name: /run/credential-proxy/<name>
KINDS = ("sandbox", "siblings")  # the containers a route is for, each a directory of sockets of its own
PROVIDER_TIMEOUT = 30  # seconds a provider's job may take (CPX-04)
REUSE_MAX = 24 * 3600  # seconds a provider's credential is reused, at most
SNAPSHOT_MAX = 1 << 20  # bytes of a file the provider names that are compared, at most
CHECKOUT = Path(__file__).resolve().parents[4]
# The driver interface's job command, where open_run hands none (SVC-41): this checkout's.
JOB = [sys.executable, "-I", str(CHECKOUT / "src/interfaces/driver/host/views.py"), "job"]


def snapshot(path) -> tuple | None:
    """What a file is now (its identity, size, times and a digest of its start), None where there is
    none: another snapshot unlike it says it changed."""
    try:
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            digest = hashlib.sha256(f.read(SNAPSHOT_MAX)).hexdigest()
    except (OSError, TypeError, ValueError):
        return None
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, digest)


class Provided:
    """A route's provider, as the daemon has it: each request's headers from a job of the run's
    (`ask(path, options)`), reused as its answer says (CPX-03); one job at a time."""

    def __init__(self, path: str, options: dict, ask):
        self.path, self.options, self.ask = path, options, ask
        self.lock = threading.Lock()
        self.kept = None  # (headers, until, {file: snapshot})

    def headers(self) -> dict:
        with self.lock:
            if self.kept is not None:
                headers, until, files = self.kept
                if time.monotonic() < until and all(snapshot(f) == s for f, s in files.items()):
                    return dict(headers)
                self.kept = None
            said = self.ask(self.path, self.options)
            headers = said.get("headers") if isinstance(said, dict) else None
            if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
                raise Error("failed", "the provider's job answered no headers")
            reuse = said.get("reuse")
            files = said.get("files") or []
            if isinstance(reuse, (int, float)) and not isinstance(reuse, bool) and reuse > 0 \
                    and isinstance(files, list) and all(isinstance(f, str) for f in files):
                self.kept = (dict(headers), time.monotonic() + min(reuse, REUSE_MAX), {f: snapshot(f) for f in files})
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


def _bind(directory: Path, name: str, route) -> proxy._UnixServer:
    """`route`'s server, listening on `name` in `directory` (through its descriptor: a path in an
    AF_UNIX address is at most 108 bytes), which the container's uid may connect to."""
    folder = os.open(directory, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        path = f"/proc/self/fd/{folder}/{name}"
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        server = proxy._UnixServer(path, proxy._handler_for(route))
        os.chmod(path, 0o666)  # the container's forwarder connects as the agent, whose uid need not be yours
    finally:
        os.close(folder)
    return server


class CredentialProxy(Service):
    def __init__(self):
        super().__init__(SERVICE)
        self.sets: dict = {}  # (run id, name): RouteSet
        self.sets_lock = threading.Lock()
        self.op("serve", args={"name": "string", "routes": "array", "env": "object"},
                callers=("plugin", "agent"))(self.serve_set)
        self.op("stop", args={"name": "string"}, callers=("plugin", "agent"))(self.stop_set)

    # --- a run ------------------------------------------------------------------------------------

    def opened(self, run: Run, restored: bool) -> dict | None:
        """A run taken back after a restart (SVC-37): its route sets served again, in the directories
        its containers have mounted."""
        if restored:
            for name, kept in sorted((run.state.get("sets") or {}).items()):
                try:
                    self._serve(run, name, kept["routes"], kept["env"], kept["caller"])
                except (Error, KeyError, TypeError) as e:
                    print(f"⚠️  credproxy: run {run.id}'s route set {name}: {getattr(e, 'message', e)}",
                          file=sys.stderr, flush=True)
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
            run.state.setdefault("sets", {})[name] = {"routes": routes, "env": env, "caller": call.caller.identity}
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
        environment and the job command open_run handed; the path checked to be an agent's or a
        plugin's code first (bad_request where it is not)."""
        def make(path, options):
            real = os.path.realpath(path) if isinstance(path, str) else ""
            if not (real.endswith(".py") and real.startswith(proxy.PROVIDER_ROOTS) and os.path.isfile(real)):
                raise ValueError(f"auth.provider {path!r} is not a provider of an agent's or a plugin's "
                                 f"(a .py file under {' or '.join(proxy.PROVIDER_ROOTS)})")

            def ask(path, options):
                command = run.args.get("job") or JOB
                return jobs.run([*command, "credential-provider", path, json.dumps(options)], run.args.get("env") or {},
                                wire.sign(caller, self.key), PROVIDER_TIMEOUT)
            return Provided(path, options, ask)
        return make

    def _serve(self, run: Run, name: str, routes: list, env: dict, caller: str) -> dict:
        """The route set `name` of `run` served anew (one it had stopped first): its directories."""
        settings = env.get("SANDBOX_SETTINGS_DIR")
        auth_file = os.path.join(settings, "auth.json") if settings else None
        try:
            parsed = [proxy._Route(cfg, env=env, auth_file=auth_file, provider=self._provider(run, caller)) for cfg in routes]
        except (ValueError, RuntimeError, KeyError, TypeError) as e:
            raise Error("bad_request", f"serve: {e}") from None
        names = [r.name for r in parsed]
        if len(set(names)) != len(names):
            raise Error("bad_request", f"serve: two routes of '{name}' have one name")
        with self.sets_lock:
            old = self.sets.pop((run.id, name), None)
        if old is not None:
            old.close()
        directory = run.dir / name
        shutil.rmtree(directory, ignore_errors=True)
        directory.mkdir(mode=0o700, parents=True)
        servers = []
        made = {}
        try:
            fd = os.open(directory / "routes.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(routes, f)
            for kind in KINDS:
                mine = [r for r in parsed if kind in r.containers]
                if not mine:
                    continue
                folder = directory / kind
                folder.mkdir(mode=0o755)
                folder.chmod(0o755)  # whatever the umask: the agent's uid need not be yours
                listing = "".join(f"{r.port} {r.name} {int(r.brief)}\n" for r in mine if r.port)
                fd = os.open(folder / "routes", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(listing)
                for route in mine:
                    servers.append(_bind(folder, f"{route.name}.sock", route))
                made[kind] = str(folder)
        except BaseException:
            for s in servers:
                s.server_close()
            shutil.rmtree(directory, ignore_errors=True)
            raise
        for s in servers:
            threading.Thread(target=s.serve_forever, daemon=True, name=f"credproxy-{run.id}-{name}").start()
        with self.sets_lock:
            self.sets[(run.id, name)] = RouteSet(directory, parsed, servers, caller)
        for route in parsed:
            print(f"credproxy: run {run.id} {name}: {route.name} ({'/'.join(route.containers)}) → {route.upstream}",
                  flush=True)
        return {"dir": str(directory), **made}


if __name__ == "__main__":
    sys.exit(CredentialProxy().main())
