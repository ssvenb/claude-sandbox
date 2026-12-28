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
    agent_home_copy(source, target, exclude?)   a path of the user's, read by the user's executor (USR-04), copied into it as `cp -a`
                                     does, the names in it that `exclude` lists left out, replacing `target`; `target` ".":
                                     what the directory holds, each replacing what is of its name at the top of the copy, whose other
                                     names stay; not_found where there is nothing at `source`
    agent_home_put(path, data), agent_home_remove(path), agent_home_prune(keep)
    login_lock(path)                 a stream: the user's login file `path` (the claude agent's .credentials.json) as it is once the
                                     exclusive lock on its directory is the caller's, {"file": its text, null for none, "version": its version,
                                     "fixed"?: why it is not to be written, where it is not}; the lock goes with the stream, however it ends (AGS-13)  (the agent's)
    agent_login_put(path, key, value, entry?)   that file with `value` as its `key` (or `key`'s `entry`),
                                     its other keys kept, replaced in one step (AGS-08), {"version": the new one's}: refused from a caller that does not hold its
                                     lock. What the agent's provider refreshed (a job of the credential proxy's, AGT-12, AGT-29)  (the agent's)

The user's own files this service opens none of (USR-01): the user's executor does, in the jobs `user-tree` and `user-login`.

and the driver's, each a job of the user's executor as `agent:<name>` (AGS-11), which knows the agents' manifests
and hooks (the driver interface's jobs):

    signed_in(agent)                 whether the agent's program takes the user's login; it and the sign-in's run in a container of the agent's image (AGS-16)
    sign_in(agent)                   a stream: {"building": text} as that image is built first, where there is none, last {"link": what its sign-in prints}; the
                                     sign-in then waits for its code, and one of the agent's under way before is ended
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
import itertools
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tarfile
import threading
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import get_logger  # noqa: E402
from orchestration.host.runtime import PortError, Runtime  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.interface.server import RUNS, Error, Service, hung_up  # noqa: E402
from services.interface.server.jobs import SAID, Talking, first_line  # noqa: E402
from services.agent.host import contract  # noqa: E402

SERVICE = "agent"  # its name, and its directory's (SVC-10)
RUN_ID = re.compile(r"[0-9a-f]{6}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
HOOK = 60  # seconds an agent's command or hook may take
BUILD = 1800  # seconds an image's build for a sign-in may be silent
COPY = 600  # seconds a copy of a directory of the user's may take
NOTHING_THERE = 4  # how the job user-tree ends where there is nothing to copy
LOCKED = 60  # seconds a login file's lock may be waited for and held
WRITTEN = 20  # seconds its write may take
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


class Coming:
    """What the job of a copy prints: its tar, as it comes, to be read from `.file` by whoever unpacks it, who holds the job up where
    that takes longer; and its complaint."""

    def __init__(self):
        reading, self.fd = os.pipe()
        self.file = os.fdopen(reading, "rb")
        self.err = bytearray()
        self.writing = threading.Lock()  # an end that comes while a part is written waits for it

    def take(self, which: str, data: bytes) -> None:
        if which == "err":
            self.err += data[:SAID - len(self.err)]
            return
        with self.writing:
            try:
                while data and self.fd is not None:
                    data = data[os.write(self.fd, data):]
            except BrokenPipeError:
                pass  # it is unpacked no further: how the job ends is still to be heard

    def end(self) -> None:
        with self.writing:
            os.close(self.fd)
            self.fd = None


def unpack(file, at: int, name: str) -> bool:
    """The tar of user-tree in `file` as `name` in the directory `at`, which has nothing of that name: whether it is a directory's. Each
    with its mode and its times, a link as a link; nothing outside `name`, whatever the tar says."""
    dest = f"/proc/self/fd/{at}/{name}"
    folders = {"."}

    def inside(member, _):
        path = os.path.normpath(member.name)
        if member.name.startswith("/") or ".." in path.split("/") or (os.path.dirname(path) or ".") not in folders:
            raise tarfile.TarError(f"what was copied holds a name that is not in it: {member.name!r}")
        if member.islnk():  # user-tree gives each as a file of its own
            raise tarfile.TarError(f"what was copied holds a second name of a file: {member.name!r}")
        if member.isdir():
            folders.add(path)
        return member
    with tarfile.open(fileobj=file, mode="r|") as tar:
        tar.errorlevel = 1
        first = tar.next()
        if first is None:
            raise tarfile.TarError("nothing came")
        if first.isdir():
            os.mkdir(name, 0o700, dir_fd=at)
            tar.extractall(dest, itertools.chain([first], tar), filter=inside)
            return True
        if first.issym():
            os.symlink(first.linkname, name, dir_fd=at)
        elif first.isreg():
            with open(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=at), "wb") as out:
                shutil.copyfileobj(tar.extractfile(first), out)
                os.fchmod(out.fileno(), first.mode & 0o7777)
        else:
            raise tarfile.TarError("it is neither a file nor a directory nor a link")
        os.utime(name, (first.mtime, first.mtime), dir_fd=at, follow_symlinks=False)
        return False


class Lock:
    """The lock of the login file `path`, which the job `held` has, its caller `who`'s."""

    def __init__(self, who: str, path: str, held: Talking):
        self.who, self.path, self.held = who, path, held
        self.writing = threading.Lock()  # one write at a time (AGS-08)


class Agent(Service):
    """The agent service."""

    def __init__(self):
        super().__init__(SERVICE, run_args={"agent_files": ("array", False)}, log=get_logger("agent service"), has_jobs=True)
        self.signing: dict[str, Talking] = {}  # agent: its sign-in under way, waiting for its code
        self.signing_lock = threading.Lock()
        self.locks: list[Lock] = []  # the login files' locks that providers hold (AGS-13)
        both, plugin, agent = ("plugin", "agent"), ("plugin",), ("agent",)
        self.op("agent_auth_provide", callers=plugin)(self.auth_provide)
        self.op("agent_auth_provided", callers=both)(lambda call: bool(self._run(call).state.get("auth")))
        self.op("agent_home_handed", args=contract.declared("agent_home_handed"), callers=agent)(self.home_handed)
        self.op("agent_home_spec", callers=plugin)(lambda call: list(self._run(call).state.get("home") or []))
        self.op("agent_home", callers=agent)(lambda call: self.volume_of(call))
        self.op("agent_home_copy", args=contract.declared("agent_home_copy"),
                callers=agent)(self.home_copy)
        self.op("agent_home_put", args=contract.declared("agent_home_put"), callers=agent)(self.home_put)
        self.op("agent_home_remove", args=contract.declared("agent_home_remove"), callers=agent)(self.home_remove)
        self.op("agent_home_prune", args=contract.declared("agent_home_prune"), callers=agent)(self.home_prune)
        self.op("login_lock", args=contract.declared("login_lock"), callers=agent, stream=True)(self.login_lock)
        self.op("agent_login_put", args=contract.declared("agent_login_put"),
                callers=agent)(self.login_put)
        self.op("signed_in", args=contract.declared("signed_in"))(lambda call, agent: self.command("agent-signed-in", agent))
        self.op("sign_in", args=contract.declared("sign_in"), stream=True)(self.sign_in)
        self.op("sign_in_code", args=contract.declared("sign_in_code"))(self.sign_in_code)
        self.op("suggest", args=contract.declared("suggest"))(lambda call, agent: self.command("agent-suggest", agent))
        self.op("models", args=contract.declared("models"))(lambda call, agent, group: self.command("agent-models", agent, group))

    def namespace(self, env):
        """Its open runs, and `homes`, by run: whose home copy is the run's ({agent, run_id}), kept until forget_run."""
        return Storage("agent", {**RUNS, "homes": ("record", 1)}, env)

    def _run(self, call):
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call {call.op}: it is no run's")
        return call.run

    # --- what of the user's an agent's code may name (USR-17, AGS-14, AGS-15) ----------------------------------------------------

    def opened(self, run, restored: bool) -> None:
        if not restored:
            run.state["files"] = [f for f in run.args.get("agent_files") or [] if isinstance(f, dict) and os.path.isabs(str(f.get("path")))]

    def _handed(self, call, path: str) -> None:
        """Refused where `path`, as it is written, is none the driver handed for the run and lies below no directory it handed: where a link on the way
        leads is the user's own affair, but `..` may be on none."""
        sound = os.path.isabs(path) and ".." not in path.split("/") and "\0" not in path
        for one in self._files(call) if sound else ():
            if path == one["path"] or one.get("kind") == "directory" and path.startswith(one["path"].rstrip("/") + "/"):
                return
        raise Error("refused", f"{call.op}: '{path}' is none of the files of yours that the run's agent declares (its manifest's userFiles)")

    def _written(self, call, path: str) -> None:
        """The same where none of what it handed says that the file `path` may be written."""
        self._handed(call, path)
        if not any(path == (f"{one['path'].rstrip('/')}/{name}" if one.get("kind") == "directory" else one["path"])
                   for one in self._files(call) for name in one.get("writes") or []):
            raise Error("refused", f"{call.op}: '{path}' is not to be written: the run's agent does not declare it so (the writes of its manifest's userFiles)")

    def _files(self, call) -> list[dict]:
        return self._run(call).state.get("files") or []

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

    def home_copy(self, call, source, target, exclude=None):
        """AGS-03: `source` copied as `cp -a` does to `target`, replacing it once all of it is here; `exclude`'s names left out."""
        exclude = list(exclude or [])
        if not all(isinstance(e, str) for e in exclude):
            raise Error("bad_request", "agent_home_copy: exclude is names")
        self._handed(call, source)
        whole = target == "."
        if whole:
            fd, name = os.open(self.copy_of(call), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW), "."
        else:
            fd, name = self._in_home(call, target, make=True)
        tmp = f".copy-{secrets.token_hex(6)}"
        try:
            folder = self._copied(f"{source}/." if whole else source, exclude, fd, tmp)  # the directory itself, a link to one as well (SET-08, SET-68)
            if whole and not folder:
                raise Error("bad_request", f"agent_home_copy: {source} is no directory")
            if whole:
                os.chmod(tmp, 0o700, dir_fd=fd)
                inside = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    for one in os.listdir(inside):
                        drop(fd, one)
                        os.rename(one, one, src_dir_fd=inside, dst_dir_fd=fd)
                finally:
                    os.close(inside)
            else:
                drop(fd, name)
                os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        except OSError as e:
            raise Error("failed", f"agent_home_copy: could not copy {source} to {target}: {e}") from None
        finally:
            with contextlib.suppress(OSError):
                drop(fd, tmp)
            os.close(fd)
        return None

    def _copied(self, source: str, exclude: list, fd: int, tmp: str) -> bool:
        """What the user's executor finds at `source`, as `tmp` in the directory `fd`: whether it is a directory. Error, whatever came of it
        by then, where the job did not end well (SVC-43, SVC-46, JOB-06, JOB-07)."""
        coming, wrong, folder = Coming(), None, False
        job = self.jobs.begin("user-tree", [source, *exclude], timeout=COPY, sink=coming.take)

        def over():
            self.jobs.wait(job, COPY)
            coming.end()
        ending = threading.Thread(target=over, daemon=True, name="copy")
        ending.start()
        try:
            with coming.file as file:
                folder = unpack(file, fd, tmp)
                while file.read(1 << 16):  # what is past a tar's end
                    pass
        except (OSError, tarfile.TarError) as e:
            wrong = e
        ending.join()
        why = first_line(bytes(coming.err))
        if job.error is not None:
            raise Error(job.error.kind, f"agent_home_copy: {source}: {job.error.message}")
        if job.exit:
            raise Error("not_found" if job.exit == NOTHING_THERE else "failed",
                        f"agent_home_copy: {why or f'{source}: its copy ended with status {job.exit}'}")
        if wrong is not None:
            raise Error("failed", f"agent_home_copy: could not copy {source}: {wrong}")
        return folder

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
        kept = False
        try:
            yield {}
            until = HOOK
            while True:
                said = signing.line(until, "print the link to sign in at", gone=lambda: call.closed.is_set() or self.stopping.is_set())
                if not isinstance(said, dict) or len(said) != 1 or not {"building", "link"} & set(said):
                    raise Error("failed", f"agent {agent}'s sign-in gave no link")
                if "link" in said:
                    break
                yield said
                until = BUILD if said["building"] else HOOK  # its time for the link begins once the image is there, which an empty text says
            with self.signing_lock:
                another, self.signing[agent] = self.signing.pop(agent, None), signing
            kept = True
            if another is not None:  # asked for at once with this one
                another.stop()
            yield said
        finally:
            if not kept:
                signing.stop()

    def sign_in_code(self, call, agent, code):
        self._named(agent)
        if not code.strip():
            raise Error("failed", "no code")
        with self.signing_lock:
            signing = self.signing.pop(agent, None)
        if signing is None or not signing.alive:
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

    # --- the user's agent login file (AGS-08, AGS-13) ---------------------------------------------------

    def login_lock(self, call, path):
        """AGS-13: the login file's lock the caller's for as long as this stream lasts, `path` as it is by then its first answer."""
        run, who = self._run(call), call.caller.identity
        self._handed(call, path)
        if not os.path.basename(path):
            raise Error("bad_request", f"login_lock: '{path}' is no login file's path")
        held = Talking(self.jobs, "user-login", [path], None, timeout=LOCKED)
        lock = Lock(who, path, held)
        try:
            said = held.line(LOCKED, "take the lock", lambda: run.closed.is_set() or self.stopping.is_set() or hung_up(call.conn))
            if not isinstance(said, dict) or "file" not in said:
                raise Error("failed", f"login_lock: the user's executor did not say what {path} holds")
            with self.lock:
                self.locks.append(lock)
            yield {"file": said["file"], "version": said.get("version"), **({"fixed": str(said["fixed"])} if said.get("fixed") else {})}
            while not (call.closed.wait(LOOK) or run.closed.is_set() or self.stopping.is_set()):
                if held.job.done:
                    raise held.job.error or Error("failed", f"login_lock: the lock of {path} was lost")
        finally:
            with self.lock:
                if lock in self.locks:
                    self.locks.remove(lock)
            held.stop()

    def login_put(self, call, path, key, value, entry=None):
        """AGS-08: the agent's refreshed login written into the user's login file by the job that has its lock, which has to be the
        caller's."""
        self._written(call, path)
        with self.lock:
            lock = next((one for one in self.locks if (one.who, one.path) == (call.caller.identity, path)), None)
        if lock is None:
            raise Error("refused", f"{call.caller.identity} may not call agent_login_put: it does not hold the lock of {path} (login_lock)")
        if not key:
            raise Error("bad_request", "agent_login_put: key: the name of what is written")
        with lock.writing:
            lock.held.say(json.dumps({"write": {"key": key, "value": value, **({"entry": entry} if entry is not None else {})}}))
            said = lock.held.line(WRITTEN, "write the login")
        if not isinstance(said, dict) or said.get("ok") is not True:
            raise Error("failed", f"agent_login_put: {said.get('error') if isinstance(said, dict) else 'the login was not written'}")
        return {"version": said.get("version")}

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
