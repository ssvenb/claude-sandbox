"""Authentications: every identity, key and token a sandbox may use, configured once,
outside every project, each under a name, and kept by the credentials service (entered.py):

    auth.json
    {
      "coder":    {"type": "github-app", "appId": "123456"},
      "reviewer": {"type": "github-app", "appId": "234567"},
      "data":     {"type": "gcp-service-account", "serviceAccount": "sandbox@my-project.iam.gserviceaccount.com"},
      "openai":   {"type": "api-key", "key": "sk-…"}
    }

The core knows no type: each plugin or agent declares, in its manifest, the types it takes and
what each holds (types()):

    "authTypes": {"github-app": {"required": ["appId", "privateKeyFile"],
                                 "optional": ["host"], "secrets": []}}

Several may declare one type (each the ones it takes), identically. Projects and plugins never hold
any of an entry: a plugin or an agent declares a setting of type "auth" that only names an entry, and which of its own (internal)
variables each field of the entry fills:

    {"key": "auth", "env": "BOT_AUTH", "type": "auth", "auth": "bot-account",
     "fills": {"id": "BOT_ID", "keyFile": "BOT_KEY_FILE"}}

With BOT_AUTH=reviewer its stages run with BOT_ID and BOT_KEY_FILE set from that entry, so
they need not know. A setting of type "auth" without `fills` names an entry its owner reads itself
(a proxy's routes, whose host side reads the file; every host stage is handed the settings
directory it is in as SANDBOX_SETTINGS_DIR, an absolute path: AUTH-19, AUTH-24). The web UI offers the names of the entries of the right type.

A field ending in "File" (a private key, a credentials JSON) is not in the entry, nor configured
anywhere: it is a file of its own under the entry's name, uploaded through the web UI. Where the stages are
handed the entry, it lies at its place in their settings directory (file_path).

An entry of the type GOOGLE without a `credentialFile` of its own is on the sandbox's own identity
(AUTH-38), once the user has registered it with Google: whoever mints with it is handed a credential in that file's place (USR-12).
"""
from __future__ import annotations

import json
import re

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root
from common.host import Die

from . import entered
from .config import expand_kinds, tostring

FILE = "auth.json"  # what a message calls the authentications
GOOGLE = "gcp-service-account"
CREDENTIAL, CREDENTIAL_FILE = "credential", "credentialFile"  # an uploaded Google credential: as a file, and the field it is
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
LONGEST = 200  # characters of an entry's name that has files
NAMED = f"a name with a file takes letters, digits, '_', '-' and '.' only, no '..' and no more than {LONGEST} of them"
TYPE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
PARTS = ("required", "optional", "secrets")


def types(env: dict) -> dict[str, dict[str, tuple]]:
    """Every type of authentication the plugins and agents on disk declare (their manifests'
    `authTypes`): type → {"required": fields, "optional": fields, "secrets": fields}. A field ending
    in "File" is a file at its own place (file_path), never a value of the entry; a secret holds a
    secret itself rather than where one is (the web UI never sends it back)."""
    found, by = {}, {}
    for path in [*sorted(plugin_root().glob("*/plugin.json")), *sorted(agent_root().glob("*/agent.json"))]:
        owner = f"{path.parent.parent.name}/{path.parent.name}"
        try:
            declared = json.loads(path.read_text())
        except (OSError, ValueError, UnicodeDecodeError):
            raise Die(f"Malformed manifest: {path}") from None
        declared = declared.get("authTypes", {}) if isinstance(declared, dict) else {}
        if not isinstance(declared, dict):
            raise Die(f"{owner}: authTypes must be an object of types keyed by name.")
        for kind, spec in declared.items():
            held = check_type(owner, kind, spec)
            if kind in found and found[kind] != held:
                raise Die(f"Authentication type '{kind}' is declared differently by {by[kind]} and {owner}.")
            found[kind], by[kind] = held, by.get(kind, owner)
    return dict(sorted(found.items()))


def check_type(owner: str, kind: str, spec) -> dict[str, tuple]:
    """A declared type, its fields as tuples, once it is well formed."""
    where = f"{owner}: authentication type '{kind}'"
    if not TYPE_NAME.fullmatch(kind) or not isinstance(spec, dict) or set(spec) - set(PARTS):
        raise Die(f"{where} must be named in lowercase letters, digits and '-' and hold only {', '.join(PARTS)}.")
    held = {part: spec.get(part) or [] for part in PARTS}
    if not all(isinstance(v, list) and all(isinstance(f, str) and FIELD.fullmatch(f) for f in v) for v in held.values()):
        raise Die(f"{where}: {', '.join(PARTS)} must be lists of field names.")
    fields = held["required"] + held["optional"]
    if len(fields) != len(set(fields)) or "type" in fields:
        raise Die(f"{where}: a field is either required or optional, once, and none is named 'type'.")
    if not set(held["secrets"]) <= set(fields) or any(map(file_field, held["secrets"])):
        raise Die(f"{where}: a secret is one of its fields, and not a file.")
    return {part: tuple(v) for part, v in held.items()}


def fields(held: dict) -> tuple:
    return (*held["required"], *held["optional"])


def file_field(field: str) -> bool:
    return field.endswith("File")


def names_files(name) -> bool:
    """Whether the files of an entry of this name can be kept: it is part of their key in the storage port (STO-04)."""
    return isinstance(name, str) and NAME.fullmatch(name) is not None and ".." not in name and len(name) <= LONGEST


def file_path(settings: str, name: str, field: str) -> str:
    """The one place of the entry `name`'s file `field` in the settings directory `settings` that a stage is handed (AUTH-24): privateKeyFile is
    auth-files/<name>/privateKey there."""
    if not file_field(field):
        raise Die(f"{field} is not a file of an authentication")
    if not names_files(name):
        raise Die(f"Authentication '{name}': {NAMED}.")
    return f"{settings}/auth-files/{name}/{field.removesuffix('File')}"


def on_the_sandboxs(name: str, found: dict) -> dict:
    """What the credentials service answered to mint with for the entry `name`, one without a credential of its own: {provider, token}. USR-14: Die where there is none."""
    google = found.get("google") or {}
    if not google.get("token"):
        raise Die(f"Authentication '{name}' has no Google credential: {google.get('why') or 'nothing was signed for it'}. In the web UI's menu General, register the sandbox with "
                  "Google (what to do there is shown), or upload a credential file for this authentication.")
    return google


def load(env: dict) -> dict:
    """Every entry, by name."""
    return check_entries(entered.of(env).entries)


def check_entries(entries) -> dict:
    if not isinstance(entries, dict) or not all(isinstance(e, dict) for e in entries.values()):
        raise Die(f"Authentications '{FILE}' must be a JSON object of entries keyed by name.")
    return entries


def names(env: dict, types) -> list[str]:
    """The names of the entries of these types, for a setting to offer."""
    types = [types] if isinstance(types, str) else list(types)
    return sorted(n for n, e in load(env).items() if e.get("type") in types)


def entry(env: dict, name: str, kind: str, entries: dict | None = None, known: dict | None = None) -> dict:
    """The entry `name`, which must be a complete `kind`."""
    known = types(env) if known is None else known
    if kind not in known:
        raise Die(f"No plugin or agent declares the authentication type '{kind}' (they declare: {', '.join(sorted(known)) or 'none'}).")
    entries = load(env) if entries is None else entries
    found = entries.get(name)
    if found is None:
        raise Die(f"No authentication '{name}' in {FILE} (it has: {', '.join(sorted(entries)) or 'none'}).")
    if found.get("type") != kind:
        raise Die(f"Authentication '{name}' in {FILE} is a {found.get('type')}, not a {kind}.")
    missing = [f for f in known[kind]["required"] if not file_field(f) and found.get(f) in (None, "")]
    if missing:
        raise Die(f"Authentication '{name}' in {FILE} lacks {', '.join(missing)}.")
    return found


def apply_auth(env: dict, owners) -> list[str]:
    """For each (owner, settings) — the enabled plugins and the agent — checks the entry each of its
    "auth" settings names, and fills, in place, the variables of those with `fills`. One without
    (a token that its owner's proxy reads itself) is checked all the same, so a name
    that is not there stops the run before anything starts. A file's variable names its place in the
    settings directory that `env` has. The names used."""
    used, entries, known = [], None, None
    for owner, settings in owners:
        for spec in expand_kinds(settings):
            if spec.get("type") != "auth" or not isinstance(spec.get("auth"), str) or not env.get(spec.get("env") or ""):
                continue
            name = env[spec["env"]]
            entries = load(env) if entries is None else entries
            known = types(env) if known is None else known
            try:
                found = entry(env, name, spec["auth"], entries, known)
            except Die as e:
                raise Die(f"{owner}: {spec['env']}={name}: {e}") from None
            required = known[spec["auth"]]["required"]
            for key, var in (spec.get("fills") or {}).items():
                if file_field(key):  # a required one even while missing: its stage says where it belongs
                    try:
                        path = file_path(env["SANDBOX_SETTINGS_DIR"], name, key)
                    except Die as e:
                        raise Die(f"{owner}: {spec['env']}={name}: {e}") from None
                    # An entry on the sandbox's own identity has a credential there too (USR-12); one with neither stops the run's start (USR-14)
                    if key in required or key in entered.of(env).files.get(name, {}) or key == CREDENTIAL_FILE and spec["auth"] == GOOGLE:
                        env[var] = path
                elif found.get(key) not in (None, ""):
                    env[var] = tostring(found[key])
            if name not in used:  # a kind of two lists (a role's and a view's) is one
                used.append(name)
    return used
