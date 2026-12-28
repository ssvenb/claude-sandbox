"""The job `settings` (USR-19, SEC-126; jobs.py; ARCHITECTURE.md, The worker `settings`): what a driver shows and saves of what the user has entered, worked out for the
service that keeps it, which knows no manifest. Core code: it loads no plugin's or agent's, and is handed no token.

A worker, as long as its service: {"ready": true} first, then for each line it is sent, a JSON object, one line with its `id` and {"ok": …, "keep"?: …} or
{"error": {kind, message}}: what the driver is answered, and what the service is to keep from then on. Each has `of`, whose it is, with `held`, all that service keeps:

    of: "settings"           the sandbox service's; `held` {name: what it holds}, a name being `system`, `roles`, `group:<name>`, `project:<name>`; `keep` {name: what it
                             is to hold, null for gone}
    of: "authentications"    the credentials service's; `held` {entries, files: {entry: {field: {kind, size, modified}}}}; `keep` {entries} or {files: {entry: {field: {data,
                             kind}, null for gone}}}

and one of these:

    read: what               `system`, `group:<name>`, `project:<name>`, `roles`; not_found where there is none. Of `projects` {each project: the group its file names, "" for
                             none}, of `groups` {each project group: the agent its runs take}, in their order; of `auth` {config, files}: the entries, MASKED for each value but
                             those that their type declares as no secret, and what each file in place is
    save: what, value        kept, once it is one the sandbox takes (checks.py) and holds no more than settings.MOST bytes; of `role:<name>`, that role alone put among the
                             roles. A secret of an entry sent as MASKED keeps the value that is saved
    file: [entry, field], data   an authentication's file (AUTH-20), `data` in base64, MOST bytes of what that holds at most
    remove: what             a group's or a project's, `role:<name>` that role, `file:<entry>/<field>` an authentication's file; not_found where there is none

No secret, and nothing of an authentication's file, is in any answer to a driver, a refusal's among them."""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import sys

from common.host import Die, bare_url, on_loopback
from interfaces.service.host.client import Error

from . import auth, checks, config, entered, scopes, settings
from .watch_job import print_line

MASKED = "(saved, not shown)"  # what a driver is shown for a secret (a type's `secrets`, auth.types) that is set
NAMED = "a {}'s name is letters, digits, '_', '-' and '.', not starting with '.' or '-'"
LONGEST = 120  # bytes of a project's name
PEM = re.compile(rb"-----BEGIN ([A-Z0-9 ]+)-----")
OF = {"settings": ("system", "roles", "projects", "groups", "group", "project", "role"), "authentications": ("auth", "file")}
OWN_IDENTITY = "the sandbox's own identity needs no file: register it with Google in the menu General"


def named(what: str) -> tuple[str, str]:
    """(the sort, the name) of `what`, a name that is one."""
    of, _, name = what.partition(":")
    if of in ("group", "role") and not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError(NAMED.format(of))
    if of == "project" and not (config.proper_project(name) and name.isprintable() and len(name.encode()) <= LONGEST):  # CFG-21
        raise ValueError(f"a project's name is 1 to {LONGEST} bytes, holds no '/' and does not start with '.'")
    return of, name


def entrys_file(name, field) -> tuple[str, str]:
    """ValueError or Die for what is no authentication's file."""
    known = file_fields(auth.types({}))
    if field not in known:
        raise ValueError(f"{field} is not a file of an authentication (those are: {', '.join(known)})")
    auth.file_path("", name, field)
    return name, field


# --- read --------------------------------------------------------------------------------------------------------

def read(env: dict, what: str):
    now = entered.of(env)
    if what == "projects":
        return {name: config.project_group(env, name) for name in now.projects}
    if what == "groups":
        return {name: config.group_agent(env, name) for name in checks.groups(env)}
    if what == "auth":
        return authentications(env)
    if what in ("system", "roles"):
        found = now.held.get(what)
    else:
        of, name = named(what)
        if of not in ("group", "project"):
            raise ValueError(f"{what[:200]!r} is nothing that is kept")
        found = now.held.get(what)
    if found is None:
        raise Error("not_found", f"there is no {what}")
    return found


def authentications(env: dict) -> dict:
    try:
        known = auth.types(env)
    except Die:  # a manifest that cannot be read: what each type holds nobody can say
        known = {}
    return {"config": {name: shown(e, known) for name, e in auth.load(env).items()}, "files": entered.of(env).files}


def shown(entry: dict, known: dict) -> dict:
    """An entry as a driver is shown it: a field's value only where the entry's own type declares the field as one that is no secret. Of any other (of a type
    that nobody declares, of a name its type has not) nobody can say that it is none."""
    kind = known.get(entry["type"]) if isinstance(entry.get("type"), str) else None
    clear = {"type", *(set(auth.fields(kind)) - set(kind["secrets"]) if kind else ())}
    return {k: v if k in clear or v in (None, "") else MASKED for k, v in entry.items()}


def file_fields(known: dict) -> list[str]:
    """Every field of a declared type that is a file."""
    return sorted({f for held in known.values() for f in auth.fields(held) if auth.file_field(f)})


def described(data: bytes, field: str) -> str:
    """What a file of an authentication is, told without a byte of it: the type of a JSON credential, else the label of its first PEM block."""
    if field == auth.CREDENTIAL_FILE:
        try:
            got = json.loads(data)
        except ValueError:
            got = None
        return "Not JSON" if not isinstance(got, dict) else {
            "service_account": "Service-account key", "authorized_user": "User credentials",
            "external_account": "Workload identity config"}.get(got.get("type"), "JSON credentials")
    if m := PEM.search(data):
        words = [{"RSA": "RSA", "EC": "EC", "DSA": "DSA", "OPENSSH": "OpenSSH"}.get(w, w.lower()) for w in m.group(1).decode().split()]
        kind = " ".join(words)
        return kind[:1].upper() + kind[1:]
    return "Not a PEM key"


def rests_on(data: bytes) -> str:
    """AUTH-43: what of the host this Google credential rests on, or why it is none; "" for one that needs nothing of it."""
    try:
        found = json.loads(data)
    except ValueError:
        found = None
    if not isinstance(found, dict):
        return "it is no JSON object"
    kind, source = found.get("type"), found.get("credential_source")
    if kind in ("service_account", "authorized_user"):
        return ""
    if kind != "external_account":
        return f"its type is {str(kind)[:100]}, not service_account, authorized_user or external_account"
    if not isinstance(source, dict) or not set(source) - {"headers", "format"}:
        return "it is an external_account that names nothing to take its token from (credential_source)"
    if source.get("file"):
        return f"it takes its token from the file {str(source['file'])[:300]}"
    if source.get("certificate") is not None:
        certificate = source["certificate"] if isinstance(source["certificate"], dict) else {}
        return f"it takes its token by a certificate of this machine ({certificate.get('certificate_config_location') or 'the default certificate configuration'})"
    if source.get("executable") is not None:
        command = source["executable"].get("command") if isinstance(source["executable"], dict) else None
        return f"it takes its token from the program {(str(command).split() or ['(none is named)'])[0][:300]}"
    if not isinstance(source.get("url"), str) or set(source) - {"url", "headers", "format"}:
        return f"it takes its token from {', '.join(sorted(set(source) - {'headers', 'format'}))}, not from a url alone"
    if on_loopback(source["url"]):
        return f"it takes its token from {bare_url(source['url'])}, an address of this machine's loopback"
    return ""


# --- saved -------------------------------------------------------------------------------------------------------

def save(env: dict, what: str, value) -> dict:
    """What is to be kept."""
    if not isinstance(value, dict):
        raise ValueError(f"{what}: what is saved is a JSON object")
    if what == "auth":
        value = with_secrets(env, value)
        settings.written(value)
        now = entered.of(env)
        return {"entries": value, **({"renamed": its} if (its := renamed(now.entries, value, now.files)) else {})}
    now, (of, name) = entered.of(env), (what, "") if what in ("system", "roles") else named(what)
    if what == "system":
        checks.check_config(env, value, "system")
        unused(env, value)
    elif of in ("role", "roles"):  # each role that is saved is checked; another stays as it is, whatever it names that has gone since
        held = now.roles
        value, saved = ({**held, name: value}, [name]) if of == "role" else (value, [n for n in value if n not in held or value[n] != held[n]])
        for one in saved:
            if not scopes.ROLE_NAME.fullmatch(one):
                raise ValueError(NAMED.format("role"))
            checks.check_role(env, value[one], one, value)
        what = "roles"
    elif of == "group":
        if name not in checks.groups(env):
            raise Error("not_found", f"no project group {name!r}")
        checks.check_config(env, value, "group")
    elif of == "project":
        checks.check_config(env, value)
    else:
        raise ValueError(f"{what[:200]!r} is nothing that is saved")
    settings.written(value)
    return {what: value}


def unused(env: dict, system: dict, old: dict | None = None) -> None:
    """This machine's settings, about to be `system` in the place of `old`, those there are: a project group goes only once no project and no role is in it any more, an agent's
    profile once no project group names it."""
    old = scopes.load_system(env) if old is None else old
    gone = set(scopes.groups(old, scopes.SYSTEM)) - set(system.get("groups", []))
    using = [f"project {p}" for p in entered.of(env).projects if config.project_group(env, p) in gone]
    using += [f"role {r}" for r, role in scopes.load_roles(env).items() if isinstance(role.get("groupSettings"), dict) and gone & set(role["groupSettings"])]
    if using:
        raise Error("conflict", f"a project group to remove is still used by {', '.join(using)}: take it out there first")
    names = lambda c, agent: {p.get("name") for p in config.profiles_of(c, agent) if isinstance(p, dict)}  # noqa: E731
    named = []
    for group in [g for g in checks.groups(env) if g not in gone]:
        try:
            own = scopes.load_group(env, group)
        except Die:
            continue
        agent, profile = own.get("agent") or config.default_agent(), own.get("agentProfile")
        if isinstance(agent, str) and profile in names(old, agent) - names(system, agent):
            named.append(f"group {group} ({agent} {profile})")
    if named:
        raise Error("conflict", f"a profile to remove is the one {', '.join(named)} run with: pick another there first")


def renamed(before: dict, after: dict, files: dict) -> dict:
    """{an entry that has a file and went: the new one that is the same but for its name}, whose files go with it (AUTH-03); none where two could be it."""
    gone, new = [n for n in before if n in files and n not in after], [n for n in after if n not in before]
    found = {}
    for name in gone:
        same = [n for n in new if after[n] == before[name]]
        if len(same) == 1 and sum(before[n] == before[name] for n in gone) == 1:
            found[name] = same[0]
    return found


def with_secrets(env: dict, entries: dict) -> dict:
    """The authentications as they are to be saved, each a complete one of its type, with the secrets that are saved where MASKED stands for them."""
    known, stored, found = auth.types(env), None, {}
    for name, given in entries.items():
        if not isinstance(given, dict) or given.get("type") not in known:
            raise ValueError(f"{name}: .type must be one of {', '.join(known)}")
        kind = known[given["type"]]
        entry = found[name] = {k: v for k, v in given.items() if not auth.file_field(k)}  # a file has its own place (auth.file_path), no path
        if any(map(auth.file_field, kind["required"])) and not auth.names_files(name):  # one whose file may be left out is refused it as it is uploaded (AUTH-40)
            raise ValueError(f"{name}: {auth.NAMED}")
        for k in [k for k, v in entry.items() if v == MASKED]:  # whichever it is: with a manifest that cannot be read each is shown so
            stored = auth.load(env) if stored is None else stored
            saved = stored.get(name, {}).get(k)
            if saved in (None, "", MASKED):
                raise ValueError(f"{name}: no {k} saved under this name (renamed?): enter it again")
            entry[k] = saved
        auth.entry(env, name, entry["type"], found, known)
    return found


def save_file(env: dict, name, field, data: str) -> dict:
    name, field = entrys_file(name, field)
    try:
        held = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("data is no base64") from None
    if not held:
        raise ValueError("the file is empty")
    settings.within(held)
    entry = entered.of(env).entries.get(name) or {}
    if field == auth.CREDENTIAL_FILE and entry.get("type", auth.GOOGLE) == auth.GOOGLE and (why := rests_on(held)):  # AUTH-43
        raise ValueError(f"{name}: this is no Google credential that needs nothing of the host: {why}; {OWN_IDENTITY}")
    return {"files": {name: {field: {"data": data, "kind": described(held, field)}}}}


def remove(env: dict, what: str) -> dict:
    now = entered.of(env)
    if what.startswith("file:"):
        name, field = entrys_file(*what.removeprefix("file:").rpartition("/")[::2])
        if field not in now.files.get(name, {}):
            raise Error("not_found", f"the authentication {name} has no {field}")
        return {"files": {name: {field: None}}}
    of, name = named(what)
    if of == "role":
        if name not in now.roles:
            raise Error("not_found", f"no role {name!r}")
        return {"roles": {n: role for n, role in now.roles.items() if n != name}}
    if of not in ("group", "project"):
        raise ValueError(f"{what[:200]!r} is not removed: save what it is to hold")
    if what not in now.held:
        raise Error("not_found", f"there is no {what}")
    return {what: None}


# --- the worker --------------------------------------------------------------------------------------------------

def done(env: dict, asked: dict) -> dict:
    """What one request comes to: {ok, keep?}."""
    of = asked.get("of")
    ops = [op for op in ("read", "save", "remove", "file") if op in asked]
    if len(ops) != 1:
        raise ValueError("settings: one of read, save, remove and file is asked for at a time")
    [op] = ops
    what, data = asked[op], asked.get("data")
    if op == "file":
        if not (of == "authentications" and isinstance(what, list) and len(what) == 2 and all(isinstance(part, str) for part in (*what, data))):
            raise ValueError("settings: file takes [entry, field], and data")
        return {"ok": True, "keep": save_file(env, *what, data)}
    if not isinstance(what, str):
        raise ValueError(f"settings: {op} takes a text")
    if what.partition(":")[0] not in OF.get(of, ()):
        raise ValueError(f"{what[:200]!r} is nothing that this service keeps: that is {', '.join(OF.get(of, ()))}")
    if op == "read":
        return {"ok": read(env, what)}
    return {"ok": True, "keep": save(env, what, asked.get("value")) if op == "save" else remove(env, what)}


def answer(env: dict, asked: dict) -> dict:
    """The answer to one request: {"ok": …, "keep"?: …} or {"error": {kind, message}}."""
    held = asked.get("held") or {}
    now = entered.Entered(held, authentications=lambda: entered.asked(entered.credentials(env).entered)) if asked.get("of") == "settings" else entered.Entered({}, authentications=held)
    try:
        with entered.using(now):
            return done(env, asked)
    except Error as e:
        return e.answer()
    except settings.TooLarge as e:
        return Error("too_large", str(e)).answer()
    except (ValueError, Die) as e:
        return Error("bad_request", str(e)).answer()
    except Exception as e:  # noqa: BLE001 - the next request is answered all the same; its message is not said: it may hold a secret
        return Error("failed", f"the settings could not be worked on ({type(e).__name__})").answer()


def worker() -> int:
    print_line({"ready": True})
    for line in sys.stdin.buffer:
        asked = json.loads(line)
        print_line({"id": asked.get("id"), **answer(dict(os.environ), asked)})
    return 0
