"""A run's plan (USR-02; ARCHITECTURE.md, A run's plan): what the driver that starts a run hands the sandbox service with the start, worked out in the
driver's own process (runs.py's plan_of), so that neither the run's process nor its job opens one of the user's files:

    {run     what the run's process needs of the configuration (runs.py's own)
     files   [{path, data: base64}]: what the run has of the user's files (USR-03), by their paths in the plan's directory
     paths   {VARIABLE: path}: which variables are to name them, once they lie where the run's jobs are
     user    {settings_dir, host_files: {VARIABLE: path}, entries: the authentications the run's configuration names (CPX-09), agent_files: [{path, kind,
             writes}], what its agent's code may have copied, read or written (USR-17)}: the user's own places, as texts
     follow  [{entry, path, version}]: the further files of a Google credential (USR-12), to be put anew as they are renewed (USR-13)}

    gathered(env, agent, enabled, project)   the last four, {VARIABLE: the path as configured} of host files that cannot be had (USR-07), and what the run's
                              user is told: the entries of the authentication file that the run's configuration names, as a settings directory of
                              their own (SETTINGS), each with its files (AUTH-03); what `hostFiles` of the run's agent and its enabled plugins declare,
                              under HOST, and what the core's does where such an entry needs it (USR-11), a federated Google credential with its further files
                              (federated.py), under FURTHER. Die for more than MOST bytes of them (USR-06), and for a credential no container can use (USR-14)
    renewed(env, entry)       {path in the plan: what it holds} of the credential of `entry` and its further files, as a plan made now would have them
    handed()                  the plan this process's container was handed, without its files; None where it has none
    laid_out(plan)            its files in PLACE, in the container of the run's executor (SEC-117)

It holds secrets: it goes over the sealed connection to the sandbox service, and in the secrets of the run's own containers, and nowhere else (SEC-91).
"""
from __future__ import annotations

import base64
import json
import os
import stat
from pathlib import Path

from common.host import Die
from interfaces.plugin.host.plugins import host_files
from interfaces.service.host.sandbox import FURTHER, HANDED
from interfaces.service.host.sandbox import handed as value_handed

from . import auth, config, federated, scopes

MOST = 640 << 10  # bytes of the files together (USR-06)
SETTINGS, HOST = "settings", "host"  # in the plan: the settings directory the run's jobs find, and the host files
CREDENTIAL = "credential"  # the file of a credentialFile (AUTH-03)
# Where a run's jobs find the plan's files, in the container of its executor. The tests, whose containers are processes of one machine, have another.
PLACE = os.environ.get("CLAUDE_SANDBOX_PLAN_PLACE") or "/tmp/plan"


def handed() -> dict | None:
    found = value_handed("plan")
    return json.loads(found) if found else None


def laid_out(planned: dict, place: str = PLACE) -> None:
    """Each file a link to its value in the secret, so that one put anew (USR-13) is what the next reader finds, in directories of the user's alone; a
    path of the plan that holds nothing is a directory."""
    os.makedirs(place, mode=0o700, exist_ok=True)

    def folder(parts) -> str:
        at = place
        for part in parts:
            at = os.path.join(at, part)
            if not os.path.isdir(at):
                os.mkdir(at, 0o700)
        return at
    for file in planned["files"]:
        *way, name = file["path"].split("/")
        link = os.path.join(folder(way), name)
        os.symlink(os.path.join(os.environ[HANDED], file["key"]), f"{link}.new")
        os.replace(f"{link}.new", link)
    for path in planned["paths"].values():
        if not os.path.exists(os.path.join(place, path)):
            folder(path.split("/"))


class Gathered:
    """The plan's files as they come together: (their place in the plan, the user's file), read once all their sizes are known."""

    def __init__(self):
        self.found: list = []  # (path in the plan, the user's file or what it is to hold, its size)
        self.paths: dict[str, str] = {}
        self.said: list[str] = []
        self.notes: list[str] = []
        self.entries: list[str] = []
        self.follow: list[dict] = []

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
        return {"files": files, "paths": self.paths, "follow": self.follow}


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
    out.paths["SANDBOX_SETTINGS_DIR"] = SETTINGS  # AUTH-24
    file = auth.auth_file(env)
    wanted = out.entries = named(env, project, owners)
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
            if not (path.name == CREDENTIAL and config.host_files_of([entries[name].get("type")]) and _federated(out, env, name, path, place, f"the authentication '{name}'")):
                out.add(place, path)
            out.paths.update({var: place for var in filled if env.get(var) == str(path)})
    # USR-11: what the core declares for the type of such an entry, where that brings no file of its own.
    needing = {entries[n].get("type"): n for n in reversed(wanted) if n in entries and f"{SETTINGS}/auth-files/{n}/{CREDENTIAL}" not in [p for p, *_ in out.found]}
    for declared in config.host_files_of(needing):
        path, place = config.host_file(env, declared), f"{HOST}/{declared['env']}"
        if _readable(path, out, warned=False):
            if not _federated(out, env, needing[declared["authType"]], path, place, f"the application default credentials ({path})"):
                out.add(place, path)
            out.paths[declared["env"]] = place


def _federated(out: Gathered, env: dict, entry: str, path: Path, place: str, whose: str) -> bool:
    """Whether the Google credential in the file `path` is a federated one (USR-12): then it is in the plan at `place` with its further files. Refused
    where no container can use it (USR-14)."""
    data = auth.read_file(path, MOST) or b""
    try:
        federated.reachable(data)
        further = federated.found(data, env)
    except federated.Unusable as e:
        raise federated.refused(whose, e) from None
    if further is None:
        return False
    for at, held in _placed(further, place).items():
        out.add(at, held)
    out.follow += [{"entry": entry, "path": p, "version": version} for p, version in further.versions.items()]
    return True


def _placed(further: federated.Further, place: str) -> dict[str, bytes]:
    """A federated credential and its further files, by their paths in the plan: the credential at `place`."""
    at = "/".join((FURTHER, *place.split("/")[-2:])).removesuffix(f"/{CREDENTIAL}")
    credential, held = further.placed(f"{PLACE}/{at}")
    return {place: credential, **{f"{at}/{name}": data for name, data in held.items()}}


def renewed(env: dict, name: str) -> dict[str, bytes]:
    entry = auth.load(env).get(name)
    if entry is None:
        raise Die(f"No authentication '{name}' in {auth.auth_file(env)}.")
    own = auth.files_of(env, name, MOST).get(CREDENTIAL)
    places = [(own, f"{SETTINGS}/auth-files/{name}/{CREDENTIAL}")] if own is not None else \
        [(auth.read_file(config.host_file(env, f), MOST) or b"", f"{HOST}/{f['env']}") for f in config.host_files_of([entry.get("type")])]
    found = {}
    for data, place in places:
        try:
            further = federated.found(data, env)
        except federated.Unusable as e:
            raise federated.refused(f"the authentication '{name}'", e) from None
        found.update({place: data} if further is None else _placed(further, place))
    return found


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
    """USR-03, USR-07: each declared file or directory in the plan at HOST/<its variable>; {variable: the path as configured} of those that cannot
    be had."""
    left = {}
    for owner in owners:
        try:
            files = host_files(owner.manifest.get("hostFiles"))
        except ValueError:
            raise Die(f"Malformed manifest: {'/'.join(owner.where)}: hostFiles") from None
        for declared in files:
            var, place = declared["env"], f"{HOST}/{declared['env']}"
            path = config.host_file(env, declared)
            had = path.is_absolute() and (_directory(out, path, place) if declared["kind"] == "directory" else _readable(path, out, warned=False))
            if not had:
                left[var] = str(path)
                continue
            if declared["kind"] == "file":
                out.add(place, path)
            out.paths[var] = place
            out.said.append(f"📁 {var}: {path}")  # its plugin knows, and names, its place in the plan alone
    return left


def _directory(out: Gathered, path: Path, place: str) -> bool:
    """The directory with the files it holds: a link to a file as that file, one to a directory left out."""
    try:
        os.listdir(path)
    except OSError:
        return False

    def unread(e: OSError) -> None:
        out.notes.append(f"{e.filename} cannot be read: {e.strerror}; the run goes on without it")
    for at, _, files in os.walk(path, onerror=unread):
        inside = "/".join([place, *Path(at).relative_to(path).parts])
        for name in sorted(files):
            if _readable(Path(at, name), out):
                out.add(f"{inside}/{name}", Path(at, name))
        if sum(n for *_, n in out.found) > 64 * MOST:  # no need to look at all of a directory that is much too large
            break
    return True


def gathered(env: dict, agent, enabled: list, project) -> tuple[dict, dict, list[str], list[str]]:
    """({files, paths, follow, user}; {variable: the path as configured}; what the run's user is told; what of it is a warning)."""
    out = Gathered()
    owners = [config.Owner((), config.kernel(env)), config.Owner(("agents", agent.name), agent.manifest),
              *(config.Owner(("plugins", p.name), {"settings": p.settings, "hostFiles": p.host_files}) for p in enabled)]
    _authentications(out, env, project, owners)
    left = _host_files(out, env, owners[1:])
    try:
        files = config.user_files(env, agent.manifest)
    except ValueError:
        raise Die(f"Malformed manifest: agents/{agent.name}: userFiles") from None
    user = {"settings_dir": str(scopes.settings_dir(env).resolve()),
            "host_files": {f["env"]: str(config.host_file(env, f).resolve()) for f in config.host_files_of()}, "entries": out.entries, "agent_files": files}
    return {**out.dump(), "user": user}, left, out.said, out.notes


def known(env: dict, files) -> dict:
    """Which projects and project groups there are (INST-136), for the sandbox service to tell old images by (its still_there()):
    {projects, groups: their names, null where they cannot be read; projects_dir; files: {a project's file elsewhere: whether it is there}},
    `files` those that this machine's runs' records name."""
    directory = config.projects_dir(env)
    try:
        groups = scopes.groups(scopes.load_system(env))
    except Die:
        groups = None  # they cannot be read: none is taken to be gone
    return {"projects": config.project_names(directory), "groups": groups, "projects_dir": os.path.normpath(directory),
            "files": {f: os.path.isfile(f) for f in files}}
