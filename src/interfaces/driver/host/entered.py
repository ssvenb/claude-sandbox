"""What the user has entered, as the driver interface goes by it in a job of the stack's executor's (USR-04) or as a save of it is checked (USR-19): this machine's
settings, the roles', the project groups' and the projects', which the sandbox service keeps, and the authentications with their files, which the credentials
service does. Nothing of it is a file here.

    of(env)                     what there is, asked of the two services once in a process, as the stack's executor; or what using() says
    using(entered)              meanwhile of() answers this one
    .system, .roles             a JSON object each, {} where nothing was entered yet
    .group(name), .project(name)     the same; None where there is none of that name
    .projects                   the projects' names
    .entries                    the authentications, {name: entry}; .files what files each has, {name: {field: {kind, size, modified}}}
    .authentication(name, mint) one as it is now, {entry, files: {field without File: bytes}, and to mint with (USR-12), where it has no file of its own, `google`}
    .version(name)              of `system`, `roles`, `group:<name>`, `project:<name>` or `auth:<entry>`: another once it was saved again, None where there is none
    settings_dir()              where laid_out(env, names) puts these authentications alone, each with its files (AUTH-24), for plugin code: a directory of this job's own,
                                which goes with it (executor.py's `apart`)

A message names each by the file it is in an export's words: `settings.json`, `roles.json`, `groups/<name>.json`, `projects/<name>.json`, `auth.json`."""
from __future__ import annotations

import base64
import contextlib
import functools
import json
import os
import tempfile
from pathlib import Path

from common.host import Die, google_account
from interfaces.service.host.client import Error, file_token, own_token
from interfaces.service.host.credentials import Credentials
from interfaces.service.host.sandbox import Entering

EXECUTOR = "executor"  # the stack's executor's identity, as which the services answer
own_folder: Path | None = None  # the directory that this job was given for its own (jobs.py); None: it has none
_now: "Entered | None" = None


class Entered:
    """`held`: {name: what it holds} of the sandbox service; `authentications`: {entries, files} of the credentials service, or what gives them."""

    def __init__(self, held: dict, versions: dict | None = None, authentications=None, ask=None):
        self.held, self.versions = held, versions or {}
        self._authentications, self._ask = authentications or {}, ask

    @functools.cached_property
    def authentications(self) -> dict:
        return self._authentications() if callable(self._authentications) else self._authentications

    @property
    def system(self) -> dict:
        return self.held.get("system") or {}

    @property
    def roles(self) -> dict:
        return self.held.get("roles") or {}

    def group(self, name: str) -> dict | None:
        return self.held.get(f"group:{name}")

    def project(self, name: str) -> dict | None:
        return self.held.get(f"project:{name}")

    @property
    def projects(self) -> list[str]:
        return sorted(name.removeprefix("project:") for name in self.held if name.startswith("project:"))

    @property
    def entries(self) -> dict:
        return self.authentications.get("entries") or {}

    @property
    def files(self) -> dict:
        return self.authentications.get("files") or {}

    def authentication(self, name: str, mint: bool = False) -> dict:
        return self._ask(name, mint)

    def version(self, name: str):
        return (self.authentications.get("versions") or {}).get(name) if name.startswith("auth:") else self.versions.get(name)


def executors(env: dict) -> str:
    """The stack's executor's token: this process's own, where it is that one's, else its container's."""
    own = own_token(env)
    return own if own is not None and own.rpartition(".")[0] == EXECUTOR else file_token(EXECUTOR, env)


def asked(call, *args, **how):
    try:
        return call(*args, **how)
    except Error as e:
        raise Die(e.message) from None


def credentials(env: dict) -> Credentials:
    return Credentials(executors(env), env)


def authentication(env: dict, name: str, mint: bool = False) -> dict:
    found = asked(credentials(env).authentication, name, mint)
    return {**found, "files": {field: base64.b64decode(data) for field, data in found["files"].items()}}


def read(env: dict) -> Entered:
    """What there is now."""
    env = dict(env)
    said = asked(Entering(executors(env), env).entered)
    return Entered(said["held"], said["versions"], lambda: asked(credentials(env).entered), functools.partial(authentication, env))


def of(env) -> Entered:
    """What there was as this process asked first. The services are asked as this process knows them, not `env`, in which a run is worked out: a terminal's names neither
    their addresses nor the HOME where this one's token is (USR-16)."""
    global _now
    if _now is None:
        _now = read(dict(os.environ))
    return _now


@contextlib.contextmanager
def using(entered: Entered):
    global _now
    before, _now = _now, entered
    try:
        yield entered
    finally:
        _now = before


# --- a settings directory for plugin code (AUTH-24) ------------------------------------------------------------------------------

@functools.cache
def settings_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="settings-", dir=own_folder))


def laid_out(env: dict, names, minted=()) -> None:
    """`minted`: those of `names` that are minted with."""
    entries, now, folder = {}, of(env), settings_dir()
    for name in [n for n in names if n in now.entries]:
        found = now.authentication(name, name in minted)
        entries[name], files = found["entry"], dict(found["files"])
        at = folder / "auth-files" / name
        if (google := found.get("google") or {}).get("token"):
            files.update({"credential": google_account.federated(google["provider"], str(at / "token")), "token": google["token"].encode()})
        for field, data in files.items():
            at.mkdir(parents=True, exist_ok=True, mode=0o700)
            (at / field).touch(0o600)
            (at / field).write_bytes(data)
    file = folder / "auth.json"
    file.touch(0o600)
    file.write_text(json.dumps(entries))
