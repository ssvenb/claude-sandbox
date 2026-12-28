#!/usr/bin/env python3
"""Layer 3, the agent service's daemon (REQUIREMENTS.md › Services › The agent service): one per user,
its container's command (service.json), on the service interface (services/interface). What
a plugin has for the agent and the agent for a plugin, per open run (AGS-01), and the files an agent
keeps on the host: each run's home copy (AGS-02..AGS-06, AGS-10).

Its ops, each a run's plugin's or agent's (`plugin:<name>@<run>`, `agent:<name>@<run>`), each about
that run alone (SVC-31):

    agent_auth_provide()             a plugin brings the agent's credentials        (a plugin's)
    agent_auth_provided()            whether one of the run said so                 (the agent's, a plugin's)
    agent_home_handed(entries)       the agent's home as handed the sandbox         (the agent's)
    agent_home_spec()                that, for a container beside the sandbox       (a plugin's)
    agent_home()                     the run's home copy, the volume home/<agent>/<RUN_ID> of the runtime port, made
                                     where there is none: its name, which the agent mounts (the agent's)
    agent_home_put(path, data), agent_home_remove(path), agent_home_prune(keep)

an agent's own code's, of a run or without one, about the login that is kept of that agent (AGS-08), a file that the service looks into no more than any other:

    agent_login()                    {"login": its text, null for none, "version"}
    login_lock()                     a stream: the same once the login's lock is the caller's, which goes with the stream, however it ends (AGS-13)
    agent_login_put(login)           this one kept in place of the one before, in one step: {"version"}; refused from a caller that does not hold the lock.
                                     What a sign-in left (USR-23), or the agent's provider refreshed (a job of the credential proxy's)
    login_changes(names)             a stream: the version of `login:<agent>`, by which the stack's executor hears of another (USR-05)

and the driver's, each a job of the stack's executor as `agent:<name>` (AGS-11), which knows the agents' manifests
and hooks (the driver interface's jobs):

    signed_in(agent)                 whether the agent's program takes the login that is kept; it and the sign-in's run in a container of the agent's image (AGS-16)
    sign_in(agent)                   a stream: {"building": text} as that image is built first, where there is none, then {"link": what its sign-in prints}, the last: it
                                     then waits for its code; or, of one that shows a code itself (AGT-92), {"link", "code"} and, once it is through, last {"signed_in": what
                                     failed of the after-sign-in hooks}. One of the agent's under way before is ended
    sign_in_code(agent, code)        the code that page ended on: signed in, what failed of the agent's
                                     after-sign-in hooks ("": nothing); conflict where none is under way
    suggest(agent), models(agent, group)   what the agent's commands of that name answer
    forget_run(run)                  besides the home copy, every agent's forget-run hooks run (AGS-12): what
                                     failed, "<agent>: why" each

A path in the copy is relative, holds no `..` and leads through no link in it (bad_request, nothing
written); what it names is replaced, never written through (AGS-10). A run's home copy is kept when the
run closes and across the daemon's restarts (AGS-06), until the driver's forget_run (AGS-05): which
copy is the run's is the record `homes` of its namespace, kept with it. No agent writes a file on the host itself (SVC-50).

The standard library alone.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import shutil
import stat
import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import get_logger  # noqa: E402
from orchestration.host.runtime import PortError, Runtime  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.interface.server import RUNS, Error, Service, hung_up  # noqa: E402
from services.interface.server.changes import Changes  # noqa: E402
from services.interface.server.jobs import Talking  # noqa: E402
from services.agent.host import contract  # noqa: E402

SERVICE = "agent"  # its name, and its directory's (SVC-10)
RUN_ID = re.compile(r"[0-9a-f]{6}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
HOOK = 60  # seconds an agent's command or hook may take
BUILD = 1800  # seconds an image's build for a sign-in may be silent
TYPED = 1200  # seconds the user has to type in the code that a sign-in shows
LOGIN_MOST = 16 << 20  # bytes of a login
LOGINS = {"logins": ("blob", 1)}
LOOK = 0.2  # seconds between two looks at whether who holds a lock is still there
SIGNED = 2 * HOOK + 10  # seconds a sign-in's code may take: its command, then its after-sign-in hooks


def run_id_of(run) -> str:
    """The run's RUN_ID: its environment's, else its id on the services' first part."""
    found = (run.args.get("env") or {}).get("RUN_ID") or run.id.split("-", 1)[0]
    if not RUN_ID.fullmatch(found):
        raise Error("bad_request", f"run {run.id} has no RUN_ID (6 hex chars) to keep its home copy under")
    return found


def parts(path) -> list[str]:
    """AGS-10: a path in the copy as its names; bad_request where it is absolute or holds `..`."""
    if not isinstance(path, str) or not path or path.startswith("/") or "\0" in path:
        raise Error("bad_request", f"'{path}' is not a relative path in the run's home copy")
    names = [p for p in path.split("/") if p not in ("", ".")]
    if not names or ".." in names:
        raise Error("bad_request", f"'{path}' is not a path in the run's home copy (no '..')")
    return names


def walk(root: Path, names: list[str], make: bool) -> int | None:
    """The directory that holds the path's last name, opened (a descriptor) through no link: its
    directories made where missing (`make`), else None where one is missing; bad_request where one
    is a link or no directory (AGS-10)."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    for name in names[:-1]:
        try:
            nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            if not make:
                os.close(fd)
                return None
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
                nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as e:
                os.close(fd)
                raise Error("bad_request", f"'{'/'.join(names)}': {e.strerror}") from None
        except OSError:
            os.close(fd)
            raise Error("bad_request", f"'{'/'.join(names)}' leads through a link or a file in the run's home copy") from None
        os.close(fd)
        fd = nxt
    return fd


def drop(fd: int, name: str) -> None:
    """What `name` in the directory `fd` is, gone: a link or a file unlinked, a directory with all it holds."""
    try:
        st = os.lstat(name, dir_fd=fd)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode):
        try:
            shutil.rmtree(name, dir_fd=fd)
        except PermissionError:  # a directory of the user's that is not to be written, copied as it is
            for _, folders, _, at in os.fwalk(name, dir_fd=fd):
                for one in (".", *folders):
                    if not stat.S_ISLNK(os.lstat(one, dir_fd=at).st_mode):
                        os.chmod(one, 0o700, dir_fd=at)
            shutil.rmtree(name, dir_fd=fd)
    else:
        os.unlink(name, dir_fd=fd)


class Turn:
    """Who has an agent's login's lock, or waits for it."""

    def __init__(self, who: str):
        self.who = who


class Agent(Service):
    """The agent service."""

    def __init__(self):
        super().__init__(SERVICE, log=get_logger("agent service"), has_jobs=True)
        self.signing: dict[str, Talking] = {}  # agent: its sign-in under way, waiting for its code
        self.signing_lock = threading.Lock()
        self.turn = threading.Condition()  # over whose turn it is with an agent's login
        self.locks: dict[str, list[Turn]] = {}  # by agent: who has its login's lock, and who waits for it, in their order (AGS-13)
        self.changes = Changes(self, self._version)
        both, plugin, agent, own = ("plugin", "agent"), ("plugin",), ("agent",), ("agent", "poll")
        self.op("agent_auth_provide", callers=plugin)(self.auth_provide)
        self.op("agent_auth_provided", callers=both)(lambda call: bool(self._run(call).state.get("auth")))
        self.op("agent_home_handed", args=contract.declared("agent_home_handed"), callers=agent)(self.home_handed)
        self.op("agent_home_spec", callers=plugin)(lambda call: list(self._run(call).state.get("home") or []))
        self.op("agent_home", callers=agent)(lambda call: self.volume_of(call))
        self.op("agent_home_put", args=contract.declared("agent_home_put"), callers=agent)(self.home_put)
        self.op("agent_home_remove", args=contract.declared("agent_home_remove"), callers=agent)(self.home_remove)
        self.op("agent_home_prune", args=contract.declared("agent_home_prune"), callers=agent)(self.home_prune)
        self.op("agent_login", args=contract.declared("agent_login"), callers=own)(lambda call: self.login_of(self._own(call)))
        self.op("login_lock", args=contract.declared("login_lock"), callers=own, stream=True)(self.login_lock)
        self.op("agent_login_put", args=contract.declared("agent_login_put"), callers=own)(self.login_put)
        self.op("login_changes", args=contract.declared("login_changes"), callers=("poll",), stream=True)(self.login_changes)
        self.op("signed_in", args=contract.declared("signed_in"))(lambda call, agent: self.command("agent-signed-in", agent))
        self.op("sign_in", args=contract.declared("sign_in"), stream=True)(self.sign_in)
        self.op("sign_in_code", args=contract.declared("sign_in_code"))(self.sign_in_code)
        self.op("suggest", args=contract.declared("suggest"))(lambda call, agent: self.command("agent-suggest", agent))
        self.op("models", args=contract.declared("models"))(lambda call, agent, group: self.command("agent-models", agent, group))

    def namespace(self, env):
        """Its open runs; `homes`, by run: whose home copy is the run's ({agent, run_id}), kept until forget_run; and `logins`, by agent."""
        return Storage("agent", {**RUNS, **LOGINS, "homes": ("record", 1)}, env)

    def _run(self, call):
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call {call.op}: it is no run's")
        return call.run

    # --- what a plugin says for the agent, and the agent for a plugin (AGS-01) ----------------------

    def auth_provide(self, call):
        run = self._run(call)
        with run.lock:
            run.state["auth"] = True
            self.save(run)
        return None

    def home_handed(self, call, entries):
        run = self._run(call)
        if not all(isinstance(e, str) for e in entries):
            raise Error("bad_request", "agent_home_handed: the entries are strings")
        with run.lock:
            run.state["home"] = list(entries)
            self.save(run)
        return None

    # --- the run's home copy (AGS-02..AGS-06, AGS-10) -----------------------------------------------

    def ask(self, op: str, **fields):
        """The runtime port's answer, in this service's HOME, or its error as the wire's."""
        try:
            return Runtime({**os.environ, "HOME": str(self.home)}).ask(op, fields)
        except PortError as e:
            raise Error(e.kind, e.message) from None

    def volume_of(self, call) -> str:
        """The run's home copy, a volume, made where there is none (AGS-02): its name; which it is recorded with the run
        (AGS-05)."""
        run = self._run(call)
        agent, run_id = call.caller.name, run_id_of(run)
        if not NAME.fullmatch(agent):
            raise Error("bad_request", f"'{agent}' is no agent's name to keep a home copy under")
        with run.lock:
            self.ask("volume.create", name=f"home/{agent}/{run_id}")
            if self.kept("record.get", collection="homes", key=[run.id]) is None:
                self.kept("record.put", collection="homes", key=[run.id], value={"agent": agent, "run_id": run_id})
        return f"home/{agent}/{run_id}"

    def copy_of(self, call) -> Path:
        """Where this service writes in it."""
        return Path(self.ask("volume.path", name=self.volume_of(call)))

    def _in_home(self, call, path, make: bool):
        """The home copy's directory holding `path`'s last name (a descriptor, None where missing and
        not `make`), and that name."""
        names = parts(path)
        return walk(self.copy_of(call), names, make), names[-1]

    def home_put(self, call, path, data):
        """AGS-04: a file of `data` at `path` (0600), replacing what was there."""
        fd, name = self._in_home(call, path, make=True)
        try:
            tmp = f".put-{secrets.token_hex(6)}"
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(out, "w", encoding="utf-8") as f:
                f.write(data)
            if _is_dir(fd, name):  # a file replaces a link or a file in one step; a directory goes first
                drop(fd, name)
            os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            os.close(fd)
        return None

    def home_remove(self, call, path):
        """AGS-04: what `path` names gone; nothing there: nothing changes."""
        fd, name = self._in_home(call, path, make=False)
        if fd is None:
            return None
        try:
            drop(fd, name)
        finally:
            os.close(fd)
        return None

    def home_prune(self, call, keep):
        """AGS-04: all but the names `keep` lists gone from the copy."""
        if not all(isinstance(k, str) for k in keep):
            raise Error("bad_request", "agent_home_prune: keep is names")
        fd = os.open(self.copy_of(call), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for name in os.listdir(fd):
                if name not in keep:
                    drop(fd, name)
        finally:
            os.close(fd)
        return None

    # --- the agents' commands on this machine (AGS-11, AGS-12) --------------------------------------------

    @staticmethod
    def _named(agent: str) -> str:
        """The identity the agent's code runs as; what is no agent's name is no agent."""
        if not NAME.fullmatch(agent):
            raise Error("not_found", f"there is no agent {agent!r}")
        return f"agent:{agent}"

    def command(self, kind: str, agent: str, *args: str):
        return self.jobs.run(kind, [agent, *args], caller=self._named(agent), timeout=HOOK)

    def sign_in(self, call, agent):
        caller = self._named(agent)
        with self.signing_lock:
            before = self.signing.pop(agent, None)
        if before is not None:
            before.stop()
        signing = Talking(self.jobs, "agent-sign-in", [agent], caller)
        signing.shows = False  # whether it shows a code itself, and so takes none
        kept = False
        try:
            yield {}
            until = HOOK
            while True:
                said = signing.line(until, "print the link to sign in at", gone=lambda: call.closed.is_set() or self.stopping.is_set())
                if not isinstance(said, dict) or not (set(said) == {"building"} or "link" in said and set(said) <= {"link", "code"}):
                    raise Error("failed", f"agent {agent}'s sign-in gave no link")
                if "link" in said:
                    break
                yield said
                until = BUILD if said["building"] else HOOK  # its time for the link begins once the image is there, which an empty text says
            signing.shows, kept = "code" in said, "code" not in said
            with self.signing_lock:
                another, self.signing[agent] = self.signing.pop(agent, None), signing
            if another is not None:  # asked for at once with this one
                another.stop()
            yield said
            if not kept:  # it shows a code itself: the user types that in at the page, and it goes on by itself
                failed = signing.line(TYPED + SIGNED, "sign in", gone=lambda: call.closed.is_set() or self.stopping.is_set())
                yield {"signed_in": str(failed)}
        finally:
            if not kept:
                with self.signing_lock:
                    if self.signing.get(agent) is signing:
                        del self.signing[agent]
                signing.stop()

    def sign_in_code(self, call, agent, code):
        self._named(agent)
        if not code.strip():
            raise Error("failed", "no code")
        with self.signing_lock:
            signing = self.signing.pop(agent, None)
        if signing is None or not signing.alive or signing.shows:
            raise Error("conflict", "no sign-in under way: start it again")
        try:
            signing.say(code.strip())
            return str(signing.line(SIGNED, "sign in"))
        finally:
            signing.stop()

    def forget_hooks(self, run_id: str) -> list[str]:
        """AGS-12, AGT-81: what failed of the agents' forget-run hooks for the run."""
        failed: dict = {}

        def forget(agent):
            try:
                self.command("agent-forget", agent, run_id)
            except Error as e:
                failed[agent] = f"{agent}: {e.message}"
        try:
            agents = [a for a in self.jobs.run("agents", [], timeout=HOOK) if NAME.fullmatch(str(a))]
        except Error as e:
            return [f"the agents' forget-run hooks: {e.message}"]
        side_by_side = [threading.Thread(target=forget, args=(a,), daemon=True) for a in agents]
        for t in side_by_side:
            t.start()
        for t in side_by_side:
            t.join()
        return [failed[a] for a in agents if a in failed]

    # --- an agent's login (AGS-08, AGS-13) ---------------------------------------------------------------------------

    @staticmethod
    def _own(call) -> str:
        """The agent whose code the caller is, of a run or without one: no plugin's."""
        if not call.caller.identity.startswith("agent:"):
            raise Error("refused", f"{call.caller.identity} may not call {call.op}: it is an agent's")
        return call.caller.name

    def _login(self, agent: str) -> bytes | None:
        return self.kept("blob.get", collection="logins", key=[agent])

    def _version(self, name: str):
        """Of `login:<agent>`."""
        data = self._login(name.removeprefix("login:"))
        return None if data is None else hashlib.sha256(data).hexdigest()

    def login_of(self, agent: str) -> dict:
        version = self.changes.version(f"login:{agent}")  # before it is read (USR-09)
        data = self._login(agent)
        return {"login": None if data is None else data.decode("utf-8", "surrogateescape"), "version": version}

    def login_changes(self, call, names):
        if names != [f"login:{(agent := self._own(call))}"]:
            raise Error("refused", f"{call.caller.identity} may not call login_changes about another's than login:{agent}")
        yield from self.changes.stream(call, names)

    def login_lock(self, call):
        """AGS-13."""
        agent, me = self._own(call), Turn(call.caller.identity)

        def over() -> bool:
            return self.stopping.is_set() or call.run is not None and call.run.closed.is_set()
        with self.turn:
            waiting = self.locks.setdefault(agent, [])
            waiting.append(me)
        try:
            with self.turn:
                while waiting[0] is not me:
                    self.turn.wait(LOOK)
                    if over() or hung_up(call.conn):
                        raise Error("failed", "login_lock: nobody waits for it any more")
            yield self.login_of(agent)
            while not (call.closed.wait(LOOK) or over()):
                pass
        finally:
            with self.turn:
                waiting.remove(me)
                self.turn.notify_all()

    def login_put(self, call, login):
        agent, data = self._own(call), login.encode("utf-8", "surrogateescape")
        if not data or len(data) > LOGIN_MOST:
            raise Error("bad_request", f"agent_login_put: a login is 1 byte to {LOGIN_MOST >> 20} MiB")
        with self.turn:
            waiting = self.locks.get(agent)
            if not waiting or waiting[0].who != call.caller.identity:
                raise Error("refused", f"{call.caller.identity} may not call agent_login_put: it does not hold the login's lock (login_lock)")
            self.kept("blob.put", collection="logins", key=[agent], data=data)
        self.changes.saved(f"login:{agent}")
        return {"version": self.changes.version(f"login:{agent}")}

    # --- the run deleted for good (AGS-05) -----------------------------------------------------------

    def forgetting(self, run_id: str) -> list[str]:
        """Its home copy gone, then the agents' own hooks run (AGS-12): what failed of them."""
        self.forget_home(run_id)
        plain = run_id.split("-", 1)[0]
        return self.forget_hooks(plain) if RUN_ID.fullmatch(plain) else []

    def _remove_own(self, volume: str) -> None:
        """AGS-05: the home copy gone, but for what another user of a container wrote there: removing that takes a container of the runtime's, which this
        service has no way to in its own, so it is left to the sandbox service, which the driver tells next (SBX-47)."""
        if volume not in [v["name"] for v in self.ask("volume.list")]:
            return
        path = self.ask("volume.path", name=volume)
        _open_to_its_owner(path)
        for name in os.listdir(path):
            at = os.path.join(path, name)
            if stat.S_ISDIR(os.lstat(at).st_mode):
                shutil.rmtree(at, onexc=lambda *_: None)
            else:
                with contextlib.suppress(OSError):
                    os.unlink(at)
        if not os.listdir(path):
            self.ask("volume.remove", name=volume)

    def forget_home(self, run_id: str) -> None:
        found = self.kept("record.get", collection="homes", key=[run_id])
        if found is None:
            return
        said = found["value"] if isinstance(found["value"], dict) else {}
        agent, rid = said.get("agent"), said.get("run_id")
        if NAME.fullmatch(str(agent)) and RUN_ID.fullmatch(str(rid)):
            self._remove_own(f"home/{agent}/{rid}")
        self.kept("record.remove", collection="homes", key=[run_id])  # last: it says where the copy is


def _open_to_its_owner(root: str) -> None:
    """Each directory below `root` that is the user's to be emptied by them, whatever mode it was copied with."""
    for _, folders, _, at in os.fwalk(root):
        for name in folders:
            with contextlib.suppress(OSError):
                if not stat.S_ISLNK(os.lstat(name, dir_fd=at).st_mode):
                    os.chmod(name, 0o700, dir_fd=at)


def _is_dir(fd: int, name: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(name, dir_fd=fd).st_mode)
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    sys.exit(Agent().main())
