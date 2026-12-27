"""Authentications: every identity, key and token a sandbox may use, configured once on YOUR
machine, outside every project, each under a name:

    ~/.config/claude-sandbox/auth.json        (auth.json in SANDBOX_SETTINGS_DIR, SET-31; chmod 600)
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

    {"key": "auth", "env": "GH_AUTH", "type": "auth", "auth": "github-app",
     "fills": {"appId": "GH_APP_ID", "privateKeyFile": "GH_PRIVATE_KEY_FILE"}}

With GH_AUTH=reviewer its stages run with GH_APP_ID and GH_PRIVATE_KEY_FILE set from that entry, so
they need not know. A setting of type "auth" without `fills` names an entry its owner reads itself
(upstream-proxy's routes, whose host proxy reads the file; every host stage is handed the settings
directory it is in as SANDBOX_SETTINGS_DIR, an absolute path: AUTH-19, AUTH-24). The web UI offers the names of the entries of the right type.

A field ending in "File" (a private key, a credentials JSON) is not in the entry, nor configured
anywhere: each has its one fixed place under the entry's name (file_path), uploaded there through
the web UI (readable by you alone).
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root
from common.host import Die

from . import scopes
from .config import expand_kinds, tostring

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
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


def secrets(known: dict) -> set[str]:
    """The fields any type holds a secret in."""
    return {f for held in known.values() for f in held["secrets"]}


def file_field(field: str) -> bool:
    return field.endswith("File")


def files_dir(env: dict) -> Path:
    """Where the entries' files are: one directory per entry, next to the authentications' file."""
    return auth_file(env).parent / "auth-files"


def file_path(env: dict, name: str, field: str) -> Path:
    """The one place of the entry `name`'s file `field` (privateKeyFile: <files_dir>/<name>/privateKey)."""
    if not file_field(field):
        raise Die(f"{field} is not a file of an authentication")
    if not NAME.fullmatch(name or ""):
        raise Die(f"Authentication '{name}': a name with a file takes letters, digits, '_', '-' and '.' only.")
    return files_dir(env) / name / field.removesuffix("File")


def files_of(env: dict, name: str, most: int) -> dict[str, bytes]:
    """What the files in the entry `name`'s place hold (AUTH-03), {the field's name without File: its bytes}: none for a name that
    has no place. Die for one of more than `most` bytes, which it names."""
    found = {}
    folder = files_dir(env) / name if NAME.fullmatch(name) else None
    for path in sorted(folder.iterdir()) if folder is not None and folder.is_dir() else ():
        data = read_file(path, most)
        if data is not None:
            found[path.name] = data
    return found


def read_file(path: Path, most: int) -> bytes | None:
    """What the regular file at `path` holds, None for anything else (a fifo would never end). Die for more than `most` bytes."""
    with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return None
        data = f.read(most + 1)
    if len(data) > most:
        raise Die(f"{path} is more than {most >> 10} KiB")
    return data


def auth_file(env: dict) -> Path:
    return scopes.settings_dir(env) / "auth.json"  # SET-31: no SANDBOX_AUTH_FILE


def load(env: dict) -> dict:
    """Every entry of the file, {} without one. Refused while anyone but you may read it: it holds
    keys and tokens."""
    path = auth_file(env)
    try:
        if path.stat().st_mode & 0o077:
            raise Die(f"Authentications '{path}' hold keys and tokens: make the file readable by you alone (chmod 600 {path}).")
        entries = json.loads(path.read_text())
    except FileNotFoundError:
        if path.is_symlink():
            raise Die(f"Authentications '{path}' is a link that leads to no file here: {scopes.SEEN}.") from None
        return {}
    except (OSError, ValueError, UnicodeDecodeError):
        entries = None
    if not isinstance(entries, dict) or not all(isinstance(e, dict) for e in entries.values()):
        raise Die(f"Authentications '{path}' must be a JSON object of entries keyed by name.")
    return entries


def names(env: dict, types) -> list[str]:
    """The names of the entries of these types, for a setting to offer."""
    types = [types] if isinstance(types, str) else list(types)
    return sorted(n for n, e in load(env).items() if e.get("type") in types)


def entry(env: dict, name: str, kind: str, entries: dict | None = None, known: dict | None = None) -> dict:
    """The entry `name`, which must be a complete `kind`."""
    path = auth_file(env)
    known = types(env) if known is None else known
    if kind not in known:
        raise Die(f"No plugin or agent declares the authentication type '{kind}' (they declare: {', '.join(sorted(known)) or 'none'}).")
    entries = load(env) if entries is None else entries
    found = entries.get(name)
    if found is None:
        raise Die(f"No authentication '{name}' in {path} (it has: {', '.join(sorted(entries)) or 'none'}).")
    if found.get("type") != kind:
        raise Die(f"Authentication '{name}' in {path} is a {found.get('type')}, not a {kind}.")
    missing = [f for f in known[kind]["required"] if not file_field(f) and found.get(f) in (None, "")]
    if missing:
        raise Die(f"Authentication '{name}' in {path} lacks {', '.join(missing)}.")
    return found


def apply_auth(env: dict, owners) -> list[str]:
    """For each (owner, settings) — the enabled plugins and the agent — checks the entry each of its
    "auth" settings names, and fills, in place, the variables of those with `fills`. One without
    (the claude agent's token, which its proxy reads itself) is checked all the same, so a name
    that is not there stops the run before anything starts. The names used."""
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
                        path = file_path(env, name, key)
                    except Die as e:
                        raise Die(f"{owner}: {spec['env']}={name}: {e}") from None
                    if key in required or path.is_file():
                        env[var] = str(path)
                elif found.get(key) not in (None, ""):
                    env[var] = tostring(found[key])
            if name not in used:  # a kind of two lists (a role's and a view's) is one
                used.append(name)
    return used
