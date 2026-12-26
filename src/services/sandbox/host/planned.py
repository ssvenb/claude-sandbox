"""Layer 3, the sandbox service, host side: a run's plan (USR-02, USR-03) taken apart for the run's own containers as its session starts (SEC-117). The
service keeps none of its files' content: each is a value of the secret of the run's executor's container, whose executor lays them out by `plan`; the
run's process has `run`, `paths` and `user`, and no file. What is kept with the session (`kept`) is where each file's value is, a digest of it, and which files
are renewed while the run is open (`follow`, USR-13): those under FURTHER, which `renew` puts anew.

    laid_out(plan)            in a container that was handed files of a plan: each at its place in PLACE
    held(places)              there: what the plan's files at these places hold, with the further files that they name (USR-12), for a plugin's process that is
                              handed them (SBX-38)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

from services.interface.wire import HANDED

# Where a run's jobs, and its plugins' processes, find the plan's files, in their own container. The tests, whose containers are processes of one machine, have another.
PLACE = os.environ.get("CLAUDE_SANDBOX_PLAN_PLACE") or "/tmp/plan"
FURTHER = "further"  # in the plan: the files that are put anew as the user's own are renewed (USR-13)


def inside(path) -> str:
    if not isinstance(path, str) or "\0" in path or any(p in ("", ".", "..") for p in path.split("/")):
        raise ValueError(f"plan: {path!r} is no path in it")
    return path


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def apart(plan: dict) -> tuple[dict, dict, dict]:
    """What the plan has for the run's container and for its executor's, {key: bytes} each, and what is kept of it. ValueError where it is of no form
    this takes; it names no more than a path of the plan (SEC-91)."""
    try:
        files = {inside(f["path"]): base64.b64decode(f["data"], validate=True) for f in plan.get("files") or []}
        paths = {var: inside(path) for var, path in (plan.get("paths") or {}).items()}
        follow, user = plan.get("follow") or [], plan.get("user") or {}
        keys = {path: f"file-{n}" for n, path in enumerate(files)}
        mine = {"plan": json.dumps({"run": plan.get("run"), "paths": paths, "user": user}).encode()}
        jobs = {"plan": json.dumps({"paths": paths, "files": [{"path": path, "key": key} for path, key in keys.items()]}).encode(),
                **{keys[path]: data for path, data in files.items()}}
        return mine, jobs, {"files": {path: [keys[path], _digest(data)] for path, data in files.items()}, "follow": [dict(f) for f in follow],
                            "user": {k: user[k] for k in ("settings_dir", "host_files") if k in user} if follow else {}}
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"plan: it is of no form a run's plan has ({type(e).__name__})") from None


def renew(kept: dict, now: dict, put) -> bool:
    """What the user's files hold now ({path in the plan: base64}, as a plan made now would) in place of what the plan has of them, by `put(key, data)`: those under
    FURTHER alone; every other file of the plan stays as it was at the run's start. Where one of the others would be another now, nothing is put: whether it was."""
    files, had = {inside(path): base64.b64decode(data) for path, data in now.items()}, kept["files"]
    if any(path not in had or not path.startswith(f"{FURTHER}/") and had[path][1] != _digest(data) for path, data in files.items()):
        return False
    for path, data in files.items():
        if path.startswith(f"{FURTHER}/"):
            put(had[path][0], data)
    return True


# --- in a container that has files of a plan ------------------------------------------------------------------------------------------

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


def held(places, place: str = PLACE) -> dict[str, bytes]:
    """{path in the plan: what it holds} of the files at `places`, each a file's or a directory's, and of the further files that one of them names, by the
    place it has here; nothing of a place that is not in the plan, or has nothing."""
    further = [os.path.join(at, name) for at, _, names in os.walk(os.path.join(place, FURTHER)) for name in names]
    found, looking = {}, [os.path.normpath(at) for at in places if at]
    while looking:
        at = looking.pop()
        path = os.path.relpath(at, place)
        if path in found or path.split("/")[0] == "..":
            continue
        if os.path.isdir(at):
            looking += [os.path.join(at, name) for name in os.listdir(at)]
        elif os.path.isfile(at):
            with open(at, "rb") as f:
                found[path] = f.read()
            looking += [one for one in further if one.encode() in found[path]]
    return found
