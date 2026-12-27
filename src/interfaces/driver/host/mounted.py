#!/usr/bin/env python3
"""What of the user's own files the user's executor is to have mounted (USR-20; ARCHITECTURE.md › What the user's executor has mounted), worked out from the settings as install.sh
runs, as the user: a program of installer.py's, `mounted.py DIR…`, each DIR one that `--mount` names, in the environment the executor will have. It answers a JSON list of

    {path, source, write, named, why?}     where it is mounted, and what: `source` with every link resolved; `write`: to be written to; `named`: by `--mount`; `why` it cannot be

The settings directory and the agents' config directories that are written are made here where they are missing (0700). What else is not there is left out. Whether the rest
may be mounted is root's to say (SEC-109, SEC-122)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for the driver interface
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.host import Die  # noqa: E402
from interfaces.driver.host import auth, config, federated, plan, scopes  # noqa: E402
from interfaces.plugin.host.plugins import host_files  # noqa: E402

MOST = 1 << 20  # bytes of a credential looked into


def _tolerant(read, *args):
    """What it reads, {} where that cannot be read: a run that needs it says so."""
    try:
        return read(*args)
    except (Die, OSError, ValueError):
        return {}


def files(env: dict) -> list[tuple[str, dict]]:
    """(scope, content) of every file of settings: this machine's, each group's, project's and role's part for a group (scopes.py)."""
    found = [("system", _tolerant(scopes.load_system, env))]
    for scope in ("group", "project"):
        for file in sorted((scopes.settings_dir(env) / f"{scope}s").glob("*.json")):
            found.append((scope, _tolerant(lambda f: json.loads(f.read_text()), file)))
    for role in _tolerant(scopes.load_roles, env).values():
        parts = role.get("groupSettings")
        found += [("role", part) for part in (parts.values() if isinstance(parts, dict) else ())]
    return [(scope, content) for scope, content in found if isinstance(content, dict)]


def places(env: dict, owner, declared: dict, settings: list) -> list[Path]:
    """Where a `userFiles` or `hostFiles` entry of the owner's manifest is: as each file of settings names it, and at its default where a run may go by that."""
    setting = next((s for s in owner.settings if s.get("env") and s["env"] == declared.get("env")), None)
    named, everywhere = [], False
    for scope, content in settings if setting is not None else ():
        kind, name = owner.where
        section = content.get(kind)
        value = (section.get(name) or {}).get(setting["key"]) if isinstance(section, dict) and isinstance(section.get(name) or {}, dict) else None
        if isinstance(value, str) and value:
            named.append(value)
            everywhere = everywhere or scope == "system"  # whose settings each run has
    default = (env.get(declared["env"]) if setting is None and declared.get("env") else None) or declared.get("default")
    if default and not everywhere:
        named.append(default)
    return [config.expanded(env, value) for value in named]


def further(env: dict) -> list[Path]:
    """USR-12: the files that the Google credentials among the authentications, and the application default ones, name."""
    credentials = [auth.files_dir(env) / name / plan.CREDENTIAL for name, entry in _tolerant(auth.load, env).items()
                   if auth.NAME.fullmatch(name) and config.host_files_of([entry.get("type")])]
    credentials += [config.host_file(env, declared) for declared in config.host_files_of()]
    found = []
    for file in credentials:
        data = _tolerant(auth.read_file, file, MOST)
        found += [Path(p) for p in federated.named(data, env)] if data else []
    return found


def wanted(env: dict, extra: list[str]) -> list[dict]:
    home, settings = Path(env["HOME"]), scopes.settings_dir(env)
    found: dict[str, dict] = {}

    def add(path: Path, write: bool = False, named: bool = False, **more) -> None:
        path = os.path.normpath(path)
        one = found.setdefault(path, {"path": path, "source": os.path.realpath(path), "write": False, "named": named, **more})
        one["write"] = one["write"] or write

    def made(path: Path) -> None:
        """To be written to, and there."""
        try:
            for folder in [p for p in (*reversed(path.parents), path) if not p.exists()]:
                folder.mkdir(mode=0o700)
            add(path, True)
        except OSError as e:
            add(path, True, why=f"it could not be made: {e.strerror}")

    def read(path: Path, kind: str) -> None:
        """The directory, a file's its directory: programs replace a file by a rename. One directly in the home is alone (USR-22)."""
        folder = path if kind == "directory" or path.parent == home else path.parent
        if path.is_absolute() and folder.exists():
            add(folder)
    made(settings)
    content = files(env)
    for owner in config.declared(env):
        if owner.where[:1] == ("agents",):
            for declared in owner.manifest.get("userFiles") or []:
                for path in places(env, owner, declared, content):
                    made(path) if declared.get("writes") else read(path, declared["kind"])
        elif owner.where:
            for declared in host_files(owner.manifest.get("hostFiles")):
                for path in places(env, owner, declared, content):
                    read(path, declared["kind"])
    for declared in config.host_files_of():
        read(config.host_file(env, declared), declared["kind"])
    for path in further(env):
        read(path, "file")
    # One within a directory that is mounted already, at the place it has there, is there: mounted again to read alone, it could not be written any more.
    there = [one for one in found.values() if "why" not in one]
    inside = {one["path"] for one in there for o in there if one is not o and not one["write"] and one["path"].startswith(o["path"] + "/")
              and one["source"] == o["source"] + one["path"][len(o["path"]):]}
    for path in extra:
        path = os.path.abspath(path)
        if path not in found or path in inside:
            inside.discard(path)
            found.pop(path, None)
            add(Path(path), named=True, **({} if os.path.isdir(path) else {"why": "there is no such directory"}))
        else:
            found[path]["named"] = True
    return [one for path, one in found.items() if path not in inside]


if __name__ == "__main__":
    json.dump(wanted(dict(os.environ), sys.argv[1:]), sys.stdout)
