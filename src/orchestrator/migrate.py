"""Moves the projects' files of before roles (every setting in the project's file) to where each
setting belongs now (scopes.py): the sandbox's own into settings.json, what an agent may do and who
it is into a role of roles.json, which the project then names. Run by run.sh and the web server
before they read a project, and by hand with `python3 -m orchestrator.migrate` (from src/); a
project already moved is left as it is, so running it again changes nothing.

Each project's settings of role scope become a role, shared by every project whose are the same:
`coder` for the first, `coder-<project>` for others. Its briefing is what every session was told
before: the testing rules, and with a github-app token, to open a pull request and see its CI
through. A project that had pr-review on also gets a `reviewer` role: the same, under the
reviewer's App (merge access), without sudo, routes, mounts or the dev server, briefed with
pr-review's guardrails and its prompt. What a role cannot carry from the old file (the permissions
plugin's docker and kvm: virtualization's now, the project's; a route's credential, methods and
paths: the role's grants now) is moved too. Every file it rewrites is copied first, into
.backup-<time>/ beside it.

A renamed plugin's sections go by its name now (agent-workspace: vs-code). A setting whose scope
changed since it was made is moved too: one a role made that this machine
makes now (Mount ~/.claude, an agent's token) goes into settings.json, the first role's value kept;
one this machine made that a role makes now (agent-status's webhook) goes into every role that does
not say otherwise.
"""
from __future__ import annotations

import copy
import datetime
import fcntl
import json
import os
import shutil
import sys
from pathlib import Path

from . import SANDBOX, Die, scopes
from .config import declared, projects_dir

EXAMPLES = SANDBOX / "examples/roles"  # the roles to start from: their briefings brief the roles made here


def example_briefing(role: str) -> str:
    """The briefing of examples/roles/<role>.json."""
    return json.loads((EXAMPLES / f"{role}.json").read_text())[role]["briefing"]
GRANTED = ("auth", "allowMethods", "allowPaths")
RENAMED = {"agent-workspace": "vs-code"}  # a plugin's name before → its name now
PR_SECTION = "## Pull request and CI"


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, UnicodeDecodeError):
        raise Die(f"{path} is not valid JSON: fix it by hand, then run again.") from None


def _write(path: Path, data, mode=0o644) -> None:
    """In one step, so nothing reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.replace(tmp, path)


def _plugins(config: dict) -> dict:
    found = config.get("plugins")
    return found if isinstance(found, dict) else {}


def stale(config: dict, owners) -> bool:
    """Whether a project's file is of before roles: one naming no roles, a key that belongs
    elsewhere, pr-review, a route that holds its own credential, the permissions plugin's Docker
    or KVM."""
    plugins = _plugins(config)
    routes = (plugins.get("upstream-proxy") or {}).get("routes") if isinstance(plugins.get("upstream-proxy"), dict) else None
    return bool("roles" not in config or scopes.misplaced(config, "project", owners) or "pr-review" in plugins
                or any(isinstance(r, dict) and set(r) & set(GRANTED) for r in routes or [])
                or any(k in (plugins.get("permissions") or {}) for k in ("docker", "kvm")))


def modernize(config: dict) -> tuple[dict, dict | None]:
    """A project's file of before roles in today's shape, still in one piece: Docker and KVM as
    virtualization's, every route granted as it was. And pr-review's section, taken out."""
    config = copy.deepcopy(config)
    _renamed(config)
    plugins = config.setdefault("plugins", {})
    review = plugins.pop("pr-review", None)
    perms = plugins.get("permissions")
    if isinstance(perms, dict) and any(k in perms for k in ("docker", "kvm")):
        virt = {k: perms.pop(k) for k in ("docker", "kvm") if k in perms}
        if any(v is True for v in virt.values()) and perms.get("enabled") is True:
            virt["enabled"] = True
        plugins["virtualization"] = {**virt, **(plugins.get("virtualization") or {})}
    proxy = plugins.get("upstream-proxy")
    if isinstance(proxy, dict) and isinstance(proxy.get("routes"), list) and "grants" not in proxy:
        routes = [r for r in proxy["routes"] if isinstance(r, dict)]
        proxy["grants"] = [{"route": r.get("name"), **{k: r[k] for k in GRANTED if k in r}} for r in routes]
        proxy["routes"] = [{k: v for k, v in r.items() if k not in GRANTED} for r in routes]
    return config, review if isinstance(review, dict) else None


def coder_briefing(role: dict) -> str:
    """What every session was told before roles: the testing rules, and with a github-app token,
    the pull request and its CI."""
    text = example_briefing("coder")
    tests, _, pr = text.partition(PR_SECTION)
    tokens = ((role.get("plugins") or {}).get("token-auth") or {}).get("tokens") or []
    has_app = any(isinstance(t, dict) and t.get("kind") == "github-app" for t in tokens)
    return (tests.rstrip() + ("\n\n" + PR_SECTION + pr.rstrip() if has_app else "")).strip()


def reviewer_role(coder: dict, review: dict) -> dict | None:
    """pr-review's reviewer, a role of its own: the coder's, under the reviewer's App, which may
    merge, with nothing that would run or reach more than the pull request."""
    auth = review.get("auth")
    if not isinstance(auth, str) or not auth or review.get("enabled") in (False, 0, "false", "0"):
        return None
    role = copy.deepcopy(coder)
    plugins = role.setdefault("plugins", {})
    tokens = [t for t in (plugins.get("token-auth") or {}).get("tokens") or [] if isinstance(t, dict) and t.get("kind") != "github-app"]
    plugins["token-auth"] = {**(plugins.get("token-auth") or {}), "tokens": [*tokens, {"kind": "github-app", "auth": auth, "access": "merge"}]}
    for name in ("permissions", "data-mounts"):
        plugins[name] = {"enabled": False}
    plugins["upstream-proxy"] = {"grants": []}
    plugins["dev-server"] = {**(plugins.get("dev-server") or {}), "run": False}
    briefing = example_briefing("reviewer").strip()
    if isinstance(review.get("prompt"), str) and review["prompt"].strip():
        briefing += "\n\n## What to do\n\n" + review["prompt"].strip()
    role.update(label="Reviewer", description="Reviews one pull request, named in the first message; may approve and merge it.",
                briefing=briefing)
    return role


def _same(a: dict, b: dict) -> bool:
    strip = lambda r: {k: v for k, v in r.items() if k not in ("label", "description")}  # noqa: E731
    return strip(a) == strip(b)


def _named(roles: dict, role: dict, base: str, project: str) -> str:
    """The name of the role in `roles` that is this one, else a new one's, which it is added under."""
    for name, existing in roles.items():
        if _same(existing, role):
            return name
    name = base if base not in roles else f"{base}-{project}"
    n = 2
    while name in roles:
        name, n = f"{base}-{project}-{n}", n + 1
    roles[name] = role
    return name


def _merge_system(system: dict, part: dict, notes: list, project: str) -> None:
    """The system's settings take a project's; what they say already stays."""
    for path, value in scopes.leaves(part):
        at = system
        for key in path[:-1]:
            at = at.setdefault(key, {})
        if path[-1] not in at:
            at[path[-1]] = copy.deepcopy(value)
        elif at[path[-1]] != value:
            notes.append(f"{project}: {scopes.dotted(path)} differs from the sandbox's settings, which keep theirs")


def _drop(config: dict, path: tuple) -> None:
    """Takes the key at `path` out, and the sections it leaves empty."""
    chain = [config]
    for key in path[:-1]:
        chain.append(chain[-1][key])
    del chain[-1][path[-1]]
    for parent, key, child in reversed(list(zip(chain, path, chain[1:]))):
        if child:
            break
        del parent[key]


def rescope(env: dict, owners, say=print) -> bool:
    """Moves the settings of the roles and of this machine whose scope changed (see above); whether
    there were any."""
    roles, system = scopes.load_roles(env), scopes.load_system(env)
    new_roles, new_system, notes = copy.deepcopy(roles), copy.deepcopy(system), []
    for name, role in new_roles.items():
        for path, value in list(scopes.leaves(role)):
            if scopes.scope_at(path, owners) == "system":
                part = {}
                scopes.put(part, path, value)
                _merge_system(new_system, part, notes, name)
                _drop(role, path)
    for path, value in list(scopes.leaves(system)):
        if scopes.scope_at(path, owners) == "role":
            for name, role in new_roles.items():
                there = role
                for key in path[:-1]:
                    there = there.setdefault(key, {})
                if path[-1] not in there:
                    there[path[-1]] = copy.deepcopy(value)
                elif there[path[-1]] != value:
                    notes.append(f"{name}: {scopes.dotted(path)} keeps its own, not this machine's")
            if not new_roles:
                notes.append(f"{scopes.dotted(path)}: no role to take it from this machine's settings")
            _drop(new_system, path)
    if (new_roles, new_system) == (roles, system):
        return False
    backup = scopes.config_dir(env) / f".backup-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(exist_ok=True)
    for path in (scopes.roles_file(env), scopes.system_file(env)):
        if path.exists():
            shutil.copy2(path, backup / path.name)
    _write(scopes.roles_file(env), new_roles)
    _write(scopes.system_file(env), new_system)
    say("📦 Moved the settings made elsewhere now between the roles and this machine's settings")
    for note in notes:
        say(f"⚠️  {note}")
    say(f"📦 The files as they were: {backup}")
    return True


def _renamed(config) -> bool:
    """Puts a renamed plugin's section under its name now (what is there already wins); whether it did."""
    plugins = config.get("plugins") if isinstance(config, dict) else None
    if not isinstance(plugins, dict) or not set(plugins) & set(RENAMED):
        return False
    for old, new in RENAMED.items():
        if old in plugins:
            section, there = plugins.pop(old), plugins.get(new)
            plugins[new] = {**section, **there} if isinstance(section, dict) and isinstance(there, dict) else there or section
    return True


def rename(env: dict, directory: Path, owners) -> None:
    """Every file's sections of renamed plugins, by their names now: the projects' (one of before
    roles is renamed as it is moved, after its backup), the roles', this machine's. Nothing is
    lost, so nothing is backed up."""
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        found = _read(path)
        if not path.name.startswith(".") and isinstance(found, dict) and not stale(found, owners) and _renamed(found):
            _write(path, found)
    roles = scopes.load_roles(env)
    if [name for name, role in roles.items() if _renamed(role)]:
        _write(scopes.roles_file(env), roles)
    system = scopes.load_system(env)
    if _renamed(system):
        _write(scopes.system_file(env), system)


def migrate(env: dict, say=print) -> list[str]:
    """Moves every project's file of before roles, then the settings whose scope changed; the
    names of the projects moved."""
    directory = projects_dir(env)
    if not (directory.is_dir() or scopes.roles_file(env).exists() or scopes.system_file(env).exists()):
        return []
    owners = declared(env)
    lock_path = scopes.config_dir(env) / ".migrate.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rename(env, directory, owners)
        moved = _projects(env, owners, directory, say) if directory.is_dir() else []
        rescope(env, owners, say)
        return moved


def _projects(env: dict, owners, directory: Path, say) -> list[str]:
    """Moves every project's file of before roles; the names of the projects moved."""
    files = {p.stem: p for p in sorted(directory.glob("*.json")) if not p.name.startswith(".")}
    found = {name: _read(path) for name, path in files.items()}
    todo = [n for n, c in found.items() if isinstance(c, dict) and stale(c, owners)]
    if not todo:
        return []
    roles_path, system_path = scopes.roles_file(env), scopes.system_file(env)
    roles = scopes.load_roles(env)
    system = scopes.load_system(env)
    backup = directory / f".backup-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(exist_ok=True)
    for path in (roles_path, system_path, *(files[n] for n in todo)):
        if path.exists():
            shutil.copy2(path, backup / path.name)
    notes = []
    for name in todo:
        config, review = modernize(found[name])
        parts = scopes.split(config, owners)
        _merge_system(system, parts["system"], notes, name)
        coder = {k: v for k, v in parts["role"].items() if k not in ("label", "description", "briefing")}
        coder = {"label": "Coding agent", "description": "Works on the repo: commits on its own branch.",
                 **coder, "briefing": coder_briefing(coder)}
        project = parts["project"]
        allowed = [r for r in project.get("roles") or [] if isinstance(r, str)]
        for role, base in ((coder, "coder"), (reviewer_role(coder, review or {}) if review else None, "reviewer")):
            if role is not None:
                named = _named(roles, role, base, name)
                if named not in allowed:
                    allowed.append(named)
        project["roles"] = allowed
        _write(files[name], project)
        say(f"📦 Moved project '{name}' to roles: {', '.join(allowed)}")
    _write(roles_path, roles)
    _write(system_path, system)
    for note in notes:
        say(f"⚠️  {note}")
    say(f"📦 The files as they were: {backup}")
    return todo


def main() -> int:
    try:
        moved = migrate(os.environ)
    except Die as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    if not moved:
        print("Nothing to move: every project's file is already as roles want it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
