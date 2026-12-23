"""Layer 4, the plugin interface, host side: the workspace mirror. A plugin that needs the container's
/workspace on this machine (to open it in an editor, to serve it from a container beside the
sandbox) asks for it (run.workspace_mirror()): one directory per run under WORKSPACE_MIRRORS, made and
mounted by the first that asks, the same for every later one: the core's, so that no plugin needs
another for it. It only supplies the storage: what fills /workspace is up to the plugins.
"""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

from common.host import Die, say, warn
from interfaces.service.host.client import Error

STATE = "workspace-mirror"  # the run's mirror, in its spec's state
CLEANUP = 50  # seconds the throwaway container may take: a run's exit hooks have 60 (SBX-05)
OF_A_RUN = re.compile(r".+-([0-9a-f]{6})")  # <repo>-<date>-<RUN_ID>: a run's mirror, by its run's id


def current(helpers) -> str:
    """The run's mirror, "" while nobody asked for one."""
    return helpers.spec.state.get(STATE, "")


def workspace_mirror(helpers) -> str:
    """The run's mirror of /workspace on this machine, made, mounted and dropped once the run is over
    by the first that asks: its path."""
    if current(helpers):
        return current(helpers)
    env = helpers.env
    mirrors = env["WORKSPACE_MIRRORS"]
    # Named after the repo in the project's URL.
    repo = (env.get("REPO_URL") or "repo").rstrip("/")
    repo = repo.rsplit("/", 1)[-1] or "repo"
    if repo.endswith(".git") and repo != ".git":
        repo = repo[:-len(".git")]
    mirror = f"{mirrors}/{repo.rsplit(':', 1)[-1]}-{env.get('RUN_DATE', '')}-{env.get('RUN_ID', '')}"
    # On --resume the date segment is the day the run was created, not today: reuse the directory
    # that already carries this RUN_ID rather than opening a second one for the same run.
    if env.get("RESUME") == "1":
        existing = sorted(str(p) for p in Path(mirrors).glob(f"*-{env.get('RUN_ID', '')}") if p.is_dir())
        if existing:
            mirror = existing[0]
    # A clone refuses a non-empty target, so the mirror has to start empty. Only reachable on
    # --resume: all that is lost is what the previous container never pushed, which a run without a
    # mirror loses anyway.
    if Path(mirror).is_dir() and any(Path(mirror).iterdir()):
        warn("workspace mirror", f"clearing {mirror} so the run can populate /workspace from scratch")
        if not remove(helpers, mirror):
            helpers.die(f"{mirror} has to be empty for the run to start")
    try:
        Path(mirror).mkdir(parents=True, exist_ok=True)
    except OSError:
        helpers.die(f"cannot create {mirror} in {mirrors}")
    mirror = os.path.abspath(mirror)
    helpers.pass_mount(mirror, "/workspace")
    helpers.spec.state[STATE] = mirror
    say(f"📂 /workspace is mirrored to {mirror} on this machine")

    # Dropped once the container is gone (normal exit, failure or Ctrl-C alike), so mirrors don't
    # pile up on this machine: anything the agent did not push goes with it. Always: kept, they
    # would grow without limit, run after run (#86).
    def drop():
        say(f"🧹 Removing {mirror}")
        remove(helpers, mirror)
    helpers.on_exit(drop)
    return mirror


def sweep(helpers, running: set[str]) -> None:
    """Removes, as a run's own is removed, every mirror under WORKSPACE_MIRRORS of a run that is not
    `running` (the run ids of the session daemon's running sessions) nor this one: what a run killed
    before its on_exit hooks ran left behind (MIR-11)."""
    folder = Path(helpers.env["WORKSPACE_MIRRORS"])
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        run_id = OF_A_RUN.fullmatch(path.name)
        if run_id and run_id[1] not in running and run_id[1] != helpers.env.get("RUN_ID"):
            say(f"🧹 Removing {path}, the mirror of a run that is over")
            remove(helpers, str(path))


def remove(helpers, directory: str) -> bool:
    """Deletes a run's mirror; whether all of it went. What the agent's own containers wrote into it
    (a database under a Docker daemon of the sandbox's own) belongs to a user of theirs, mapped by
    Sysbox to a uid that is not yours, so you cannot delete it: what is left is deleted by root in a
    throwaway container of the sandbox's image (no network, nothing else mounted), the directory by you."""
    if _rm(directory):
        return True
    # Any of the sandbox's images (each variant has its tag): a run's mirror means one was built.
    try:
        images = helpers.runtime("image.list", {"name": "claude-agent"})
        if images:
            name = f"sandbox-cleanup-{helpers.env.get('RUN_ID', '')}"
            helpers.runtime("workload.run", {
                "name": name, "image": images[0]["id"], "network": "none", "user": "0", "command": "find",
                "args": ["/mirror", "-mindepth", "1", "-delete"],
                "mounts": [{"source": {"host_path": directory}, "target": "/mirror", "readonly": False}]})
            until = time.monotonic() + CLEANUP
            while helpers.runtime("workload.inspect", {"name": name})["state"] != "ended" and time.monotonic() < until:
                time.sleep(0.2)
            helpers.runtime("workload.remove", {"name": name})
    except (Die, Error):
        pass
    if _rm(directory):
        return True
    warn("sandbox", f"could not remove everything in {directory} (files owned by another user, from the agent's "
                    f"containers); remove it with: sudo rm -rf '{directory}'")
    return False


def _rm(directory: str) -> bool:
    path = Path(directory)
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)
    except OSError:
        return False
    return not os.path.lexists(path)
