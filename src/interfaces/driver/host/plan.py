"""A run's plan (USR-02): what the driver that starts a run hands the sandbox service with the start, worked out in the driver's own process
(runs.py's plan_of), so that neither the run's process nor its job opens one of the user's files. Here: what it holds of those (USR-03).

    gathered(env, agent, enabled, project)   {files: [{path, data: base64}], folders: [path], vars: {VARIABLE: path}} and what to warn of: the entries of the
                              authentication file that the run's configuration names, as a settings directory of their own (SETTINGS), each with
                              its files (AUTH-03), and what `hostFiles` of the run's agent and its enabled plugins declare, under HOST, each path
                              relative to the plan; `vars`: which variables are to name them once they lie where the run's jobs are.
                              Die for more than MOST bytes of them (USR-06)
    handed()                  the plan this process was started with (SANDBOX_PLAN_FD), None for one that was not: it works out its own

It holds secrets: it goes over the sealed connection to the sandbox service, and over a descriptor to the run's process, and nowhere else (SEC-91).
"""
from __future__ import annotations

import base64
import json
import os
import stat
from pathlib import Path

from common.host import Die
from interfaces.plugin.host.plugins import host_files
from interfaces.service.host.sandbox import PLAN_VARIABLE

from . import auth, config, scopes

MOST = 640 << 10  # bytes of the files together (USR-06)
SETTINGS, HOST = "settings", "host"  # in the plan: the settings directory the run's jobs find, and the host files


def handed() -> dict | None:
    fd = os.environ.pop(PLAN_VARIABLE, None)
    if fd is None:
        return None
    with os.fdopen(int(fd), "rb") as f:
        return json.loads(f.read())


class Gathered:
    """The plan's files as they come together: (their place in the plan, the user's file), read once all their sizes are known."""

    def __init__(self):
        self.found: list = []  # (path in the plan, the user's file or what it is to hold, its size)
        self.folders: list[str] = []
        self.vars: dict[str, str] = {}
        self.notes: list[str] = []

    def add(self, path: str, source) -> None:
        self.found.append((path, source, len(source) if isinstance(source, bytes) else os.stat(source).st_size))

    def held(self) -> None:
        """USR-06."""
        size = sum(n for _, _, n in self.found)
        if size > MOST:
            _, largest, n = max(self.found, key=lambda one: one[2])
            raise Die(f"The files the run is to be handed are {size / 1024:.0f} KiB together, more than {MOST >> 10} KiB: the largest is "
                      f"{largest if isinstance(largest, Path) else 'the authentications it names'}, {n / 1024:.0f} KiB ({n} bytes).")

    def dump(self) -> dict:
        self.held()
        files, sizes = [], []
        for path, source, _ in self.found:
            data = source if isinstance(source, bytes) else auth.read_file(source, MOST)
            files.append({"path": path, "data": base64.b64encode(data or b"").decode()})
            sizes.append((path, source, len(data or b"")))
        self.found = sizes  # one may have grown meanwhile
        self.held()
        return {"files": files, "folders": self.folders, "vars": self.vars}


def named(env: dict, project, owners) -> list[str]:
    """The authentications the run's configuration names: by a setting of its agent's or an enabled plugin's (`owners`) that names one, or by
    one within a list or an object of such a setting (a route's, a VPN service's)."""
    names: list[str] = []

    def within(spec: dict, value) -> None:
        if spec.get("type") == "auth":
            names.append(value)
        elif isinstance(value, list):
            for one in value:
                within(spec.get("items") or {}, one)
        elif isinstance(value, dict):
            for field in spec.get("fields") or []:
                if isinstance(field, dict):
                    within(field, value.get(field.get("key")))
    for owner in owners:
        section = owner.section(project.config or {})
        for spec in config.expand_kinds(owner.settings):
            if spec.get("type") == "auth":
                names.append(env.get(spec.get("env") or ""))  # as it is after --set
            elif not config.kinds_of(spec):  # whose names are their kinds' own, above: those of this configuration (AUTH-18)
                within(spec, section.get(spec.get("key")))
    return [n for n in dict.fromkeys(names) if isinstance(n, str) and n]


def _authentications(out: Gathered, env: dict, project, owners) -> None:
    out.folders.append(SETTINGS)
    out.vars["SANDBOX_SETTINGS_DIR"] = SETTINGS  # AUTH-24
    file = auth.auth_file(env)
    wanted = named(env, project, owners)
    entries = auth.load(env) if wanted else {}
    missing = [n for n in wanted if n not in entries]
    if missing:  # its plugin says so too, but knows the plan's file alone
        out.notes.append(f"the configuration names {', '.join(missing)}, which {file} has no authentication of")
    if wanted and not file.exists():
        return
    out.add(f"{SETTINGS}/auth.json", json.dumps({n: entries[n] for n in wanted if n in entries}).encode())
    filled = config.filled_names(config.declared(env))
    for name in wanted:
        folder = auth.files_dir(env) / name
        if name not in entries or not auth.NAME.fullmatch(name) or not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not _readable(path, out):
                continue
            place = f"{SETTINGS}/auth-files/{name}/{path.name}"
            out.add(place, path)
            out.vars.update({var: place for var in filled if env.get(var) == str(path)})


def _readable(path: Path, out: Gathered, warned: bool = True) -> bool:
    """Whether it is a regular file this process can read; one that it cannot is warned of."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            return stat.S_ISREG(os.fstat(f.fileno()).st_mode)
    except OSError as e:
        if warned:
            out.notes.append(f"{path} cannot be read: {e.strerror}; the run goes on without it")
        return False


def _host_files(out: Gathered, env: dict, owners) -> dict:
    """USR-03, USR-07: each declared file or directory in the plan at HOST/<its variable>/<where the user has it>, so that a message which
    names it names that too; {variable: the path as configured} of those that cannot be had."""
    left = {}
    for owner in owners:
        try:
            files = host_files(owner.manifest.get("hostFiles"))
        except ValueError:
            raise Die(f"Malformed manifest: {'/'.join(owner.where)}: hostFiles") from None
        for declared in files:
            var, kind = declared["env"], declared["kind"]
            configured = env.get(var) or declared.get("default") or ""
            path = Path(env.get("HOME") or Path.home(), configured[2:]) if configured.startswith("~/") else Path(configured)
            place = f"{HOST}/{var}/{str(path).strip('/')}"
            if path.is_absolute() and ".." not in path.parts and (
                    _directory(out, path, place) if kind == "directory" else _readable(path, out, warned=False) and out.add(place, path) is None):
                out.vars[var] = place
            else:
                left[var] = str(path)
    return left


def _directory(out: Gathered, path: Path, place: str) -> bool:
    """The directory with all it holds: a link to a file as that file, one to a directory left out."""
    try:
        os.listdir(path)
    except OSError:
        return False
    out.folders.append(place)

    def unread(e: OSError) -> None:
        out.notes.append(f"{e.filename} cannot be read: {e.strerror}; the run goes on without it")
    for at, folders, files in os.walk(path, onerror=unread):
        inside = "/".join([place, *Path(at).relative_to(path).parts])
        out.folders += [f"{inside}/{f}" for f in folders if not os.path.islink(os.path.join(at, f))]
        for name in sorted(files):
            if _readable(Path(at, name), out):
                out.add(f"{inside}/{name}", Path(at, name))
        if sum(n for *_, n in out.found) > 64 * MOST:  # no need to look at all of a directory that is much too large
            break
    return True


def gathered(env: dict, agent, enabled: list, project) -> tuple[dict, dict, list[str]]:
    """(the files, as above; {variable: the path as configured} of host files the plan lacks; what to warn of)."""
    out = Gathered()
    owners = [config.Owner(("agents", agent.name), agent.manifest),
              *(config.Owner(("plugins", p.name), {"settings": p.settings, "hostFiles": p.host_files}) for p in enabled)]
    _authentications(out, env, project, owners)
    left = _host_files(out, env, owners)
    return out.dump(), left, out.notes


def there(env: dict, files: dict) -> dict:
    """Which projects and project groups there are now (INST-136), for the sandbox service to tell old images by (its still_there());
    `files`: the projects' files elsewhere that this machine's runs' records name."""
    directory = config.projects_dir(env)
    try:
        groups = scopes.groups(scopes.load_system(env))
    except Die:
        groups = None  # they cannot be read: none is taken to be gone
    return {"projects": [str((directory / f"{name}.json").resolve()) for name in config.project_names(directory)],
            "projects_dir": str(directory.resolve()), "groups": groups, "files": {f: os.path.isfile(f) for f in files}}
