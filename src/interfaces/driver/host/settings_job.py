"""The job `settings` (USR-19, SEC-126; jobs.py; ARCHITECTURE.md, The worker `settings`): what a driver shows and saves of the settings, read and
written in the user's executor's process, in its settings directory alone. Core code like user_jobs.py's: it loads no plugin's or agent's, and is handed no token.

A worker, as long as its service: {"ready": true} first, then for each line it is sent, a JSON object with an `id` and one of these, one line with that
`id` and {"ok": …} or {"error": {kind, message}}:

    read: what              what the file holds: `system`, `group:<name>`, `project:<name>`, `roles`; not_found where there is none. Of `projects` {each
                            project: the group its file names, "" for none}, of `groups` {each project group: the agent its runs take}, in their order; of
                            `auth` {exists, config, files}: the entries, MASKED for each value but those that
                            their type declares as no secret (AUTH-13), and what each file in place is (AUTH-21)
    save: what, value       the file replaced in one step by `value`, once that is one the sandbox takes (checks.py) and holds no more than
                            settings.MOST bytes; of `role:<name>`, that role alone put in the roles' file. A secret of an entry sent as MASKED
                            keeps the value that is saved
    file: [entry, field], data   an authentication's file put at its place (AUTH-20), `data` in base64, MOST bytes of what that holds at most
    remove: what            a group's or a project's file gone, `role:<name>` that role, `file:<entry>/<field>` an authentication's file;
                            not_found where there is none

No secret, and nothing of an authentication's file, is in any answer, a refusal's among them."""
from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from common.host import Die
from interfaces.service.host.client import Error

from . import auth, checks, config, scopes, settings
from .user_jobs import _answer as print_line

MASKED = "(saved, not shown)"  # what a driver is shown for a secret (a type's `secrets`, auth.types) that is set
FILES = {"system": scopes.system_file, "roles": scopes.roles_file, "auth": auth.auth_file}
NEW_PROJECT = re.compile(r"\w[\w.-]*")
NAMED = "a {}'s name is letters, digits, '_', '-' and '.', not starting with '.' or '-'"
PEM = re.compile(rb"-----BEGIN ([A-Z0-9 ]+)-----")
DESCRIBED = 1 << 20  # bytes of an authentication's file looked at for its kind


def place(env: dict, what: str) -> Path:
    """The file that `what` names. A name leads to no other file than its own."""
    of, _, name = what.partition(":")
    if what in FILES:
        return FILES[what](env)
    if of == "group":
        if not scopes.ROLE_NAME.fullmatch(name):
            raise ValueError(NAMED.format("group"))
        return scopes.group_file(env, name)
    if of == "project":
        if not name or name.startswith(".") or {"/", "\0"} & set(name):  # CFG-21
            raise ValueError(NAMED.format("project"))
        return config.projects_dir(env) / f"{name}.json"
    raise ValueError(f"{what[:200]!r} names no file of the settings: those are {', '.join(FILES)}, group:<name> and project:<name>")


def entrys_file(env: dict, name, field) -> Path:
    """The place of an authentication's file; ValueError for what is none."""
    known = file_fields(auth.types(env))
    if field not in known:
        raise ValueError(f"{field} is not a file of an authentication (those are: {', '.join(known)})")
    return auth.file_path(env, name, field)


# --- read --------------------------------------------------------------------------------------------------------

def read(env: dict, what: str):
    if what == "projects":
        return {name: config.project_group(env, name) for name in config.project_names(config.projects_dir(env))}
    if what == "groups":
        return {name: config.group_agent(env, name) for name in checks.groups(env)}
    if what == "auth":
        return authentications(env)
    path = place(env, what)
    try:
        found = json.loads(path.read_text())
    except FileNotFoundError:
        raise Error("not_found", f"there is no {path}") from None
    except ValueError as e:
        raise ValueError(f"{path} is not valid JSON ({e}): fix it by hand first") from None
    if not isinstance(found, dict):
        raise ValueError(f"{path} must hold a JSON object: fix it by hand first")
    return scopes.load_roles(env) if what == "roles" else found


def authentications(env: dict) -> dict:
    try:
        known = auth.types(env)
    except Die:  # a manifest that cannot be read: what each type holds nobody can say
        known = {}
    entries = {name: shown(e, known) for name, e in auth.load(env).items()}
    files = {}
    for d in sorted(auth.files_dir(env).glob("*/")):
        if auth.NAME.fullmatch(d.name) and (have := {f: described(p, f) for f in file_fields(known) if (p := auth.file_path(env, d.name, f)).is_file()}):
            files[d.name] = have
    return {"exists": auth.auth_file(env).exists(), "config": entries, "files": files}


def shown(entry: dict, known: dict) -> dict:
    """An entry as a driver is shown it: a field's value only where the entry's own type declares the field as one that is no secret. Of any other (of a type
    that nobody declares, of a name its type has not) nobody can say that it is none."""
    kind = known.get(entry["type"]) if isinstance(entry.get("type"), str) else None
    clear = {"type", *(set(auth.fields(kind)) - set(kind["secrets"]) if kind else ())}
    return {k: v if k in clear or v in (None, "") else MASKED for k, v in entry.items()}


def file_fields(known: dict) -> list[str]:
    """Every field of a declared type that is a file."""
    return sorted({f for held in known.values() for f in auth.fields(held) if auth.file_field(f)})


def described(path: Path, field: str) -> dict:
    """What a file of an authentication is, told without a byte of it: its kind (the type of a JSON
    credential, else the label of its first PEM block), its size, and when it was put there."""
    st = path.stat()
    with open(path, "rb") as f:
        head = f.read(DESCRIBED)
    if field == "credentialFile":
        try:
            got = json.loads(head)
        except ValueError:
            got = None
        kind = "Not JSON" if not isinstance(got, dict) else {
            "service_account": "Service-account key", "authorized_user": "User credentials",
            "external_account": "Workload identity config"}.get(got.get("type"), "JSON credentials")
    elif m := PEM.search(head):
        words = [{"RSA": "RSA", "EC": "EC", "DSA": "DSA", "OPENSSH": "OpenSSH"}.get(w, w.lower()) for w in m.group(1).decode().split()]
        kind = " ".join(words)
        kind = kind[:1].upper() + kind[1:]
    else:
        kind = "Not a PEM key"
    return {"kind": kind, "size": st.st_size, "modified": int(st.st_mtime)}


# --- saved -------------------------------------------------------------------------------------------------------

def save(env: dict, what: str, value) -> None:
    of, _, name = what.partition(":")
    path = place(env, "roles" if of == "role" else what)
    if not isinstance(value, dict):
        raise ValueError(f"{what}: what is saved is a JSON object")
    if what == "system":
        checks.check_config(env, value, "system")
        unused(env, value)
    elif of in ("role", "roles"):  # each role that is saved is checked; another stays as it is, whatever it names that has gone since (WEB-279)
        held = scopes.load_roles(env)
        value, saved = ({**held, name: value}, [name]) if of == "role" else (value, [n for n in value if n not in held or value[n] != held[n]])
        for one in saved:
            if not scopes.ROLE_NAME.fullmatch(one):
                raise ValueError(NAMED.format("role"))
            checks.check_role(env, value[one], one, value)
    elif what == "auth":
        value = with_secrets(env, value)
    elif of == "group":
        if name not in checks.groups(env):
            raise Error("not_found", f"no project group {name!r}")
        checks.check_config(env, value, "group")
    else:
        if not path.exists() and not NEW_PROJECT.fullmatch(name):
            raise ValueError(NAMED.format("project"))
        checks.check_config(env, value)
    replace(path, settings.written(value), 0o600 if what == "auth" else None)


def unused(env: dict, system: dict) -> None:
    """This machine's settings, about to be `system`: a project group goes only once no project and no role is in it any more (WEB-69), an agent's
    profile once no project group names it (WEB-160)."""
    old = scopes.load_system(env)
    gone = set(checks.groups(env)) - set(system.get("groups", []))
    using = [f"project {p}" for p in config.project_names(config.projects_dir(env)) if config.project_group(env, p) in gone]
    using += [f"role {r}" for r, role in scopes.load_roles(env).items() if isinstance(role.get("groupSettings"), dict) and gone & set(role["groupSettings"])]
    if using:
        raise Error("conflict", f"a project group to remove is still used by {', '.join(using)}: take it out there first")
    names = lambda c, agent: {p.get("name") for p in config.profiles_of(c, agent) if isinstance(p, dict)}  # noqa: E731
    named = []
    for group in checks.groups(env):
        try:
            own = scopes.load_group(env, group)
        except Die:
            continue
        agent, profile = own.get("agent") or "claude", own.get("agentProfile")
        if isinstance(agent, str) and profile in names(old, agent) - names(system, agent):
            named.append(f"group {group} ({agent} {profile})")
    if named:
        raise Error("conflict", f"a profile to remove is the one {', '.join(named)} run with: pick another there first")


def with_secrets(env: dict, entries: dict) -> dict:
    """The authentications as they are to be saved, each a complete one of its type, with the secrets that are saved where MASKED stands for them."""
    known, stored, found = auth.types(env), None, {}
    for name, given in entries.items():
        if not isinstance(given, dict) or given.get("type") not in known:
            raise ValueError(f"{name}: .type must be one of {', '.join(known)}")
        kind = known[given["type"]]
        entry = found[name] = {k: v for k, v in given.items() if not auth.file_field(k)}  # a file has its own place (auth.file_path), no path
        if any(map(auth.file_field, auth.fields(kind))) and not auth.NAME.fullmatch(name):
            raise ValueError(f"{name}: a name with a file takes letters, digits, '_', '-' and '.' only")
        for k in [k for k, v in entry.items() if v == MASKED]:  # whichever it is: with a manifest that cannot be read each is shown so
            stored = auth.load(env) if stored is None else stored
            saved = stored.get(name, {}).get(k)
            if saved in (None, "", MASKED):
                raise ValueError(f"{name}: no {k} saved under this name (renamed?): enter it again")
            entry[k] = saved
        auth.entry(env, name, entry["type"], found, known)
    return found


def save_file(env: dict, name, field, data: str) -> None:
    path = entrys_file(env, name, field)
    try:
        held = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("data is no base64") from None
    if not held:
        raise ValueError("the file is empty")
    settings.within(held)
    for folder in (path.parent.parent, path.parent):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
    replace(path, held, 0o600)


def replace(path: Path, data: bytes, mode: int | None = None) -> None:
    """`path` replaced in one step by a file that holds `data`; it keeps its mode (`mode` where given, else 644 for a new one)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            if mode is None:
                mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    except OSError as e:
        raise Error("failed", f"{path} cannot be written: {e.strerror}") from None


def remove(env: dict, what: str) -> None:
    of, _, name = what.partition(":")
    if of == "role":
        held = scopes.load_roles(env)
        if name not in held:
            raise Error("not_found", f"no role {name!r}")
        del held[name]
        return replace(scopes.roles_file(env), settings.written(held))
    if of == "file":
        path = entrys_file(env, *(name.rpartition("/")[::2]))
    elif what in FILES:
        raise ValueError(f"{what} is not removed: save what it is to hold")
    else:
        path = place(env, what)
    try:
        path.unlink()
    except FileNotFoundError:
        raise Error("not_found", f"there is no {path}") from None


# --- the worker --------------------------------------------------------------------------------------------------

def done(env: dict, asked: dict):
    """What one request comes to."""
    named = [op for op in ("read", "save", "remove", "file") if op in asked]
    if len(named) != 1:
        raise ValueError("settings: one of read, save, remove and file is asked for at a time")
    [op] = named
    what, data = asked[op], asked.get("data")
    if op == "file":
        if not (isinstance(what, list) and len(what) == 2 and all(isinstance(part, str) for part in (*what, data))):
            raise ValueError("settings: file takes [entry, field], and data")
        save_file(env, *what, data)
        return True
    if not isinstance(what, str):
        raise ValueError(f"settings: {op} takes a text")
    if op == "read":
        return read(env, what)
    save(env, what, asked.get("value")) if op == "save" else remove(env, what)
    return True


def answer(env: dict, asked: dict) -> dict:
    """The answer to one request: {"ok": …} or {"error": {kind, message}}."""
    try:
        return {"ok": done(env, asked)}
    except Error as e:
        return e.answer()
    except settings.TooLarge as e:
        return Error("too_large", str(e)).answer()
    except (ValueError, Die) as e:
        return Error("bad_request", str(e)).answer()
    except OSError as e:
        return Error("failed", f"{e.filename}: {e.strerror}").answer()
    except Exception as e:  # noqa: BLE001 - the next request is answered all the same; its message is not said: it may hold a secret
        return Error("failed", f"the settings could not be worked on ({type(e).__name__})").answer()


def worker() -> int:
    print_line({"ready": True})
    for line in sys.stdin.buffer:
        asked = json.loads(line)
        print_line({"id": asked.get("id"), **answer(dict(os.environ), asked)})
    return 0
