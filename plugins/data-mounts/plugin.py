"""data-mounts' host side: give the project one persistent data directory, the same one every
session (SEC-18):

    ${XDG_DATA_HOME:-~/.local/share}/claude-sandbox/data/<project>  →  /data

<project> is the project file's name (`--project my-app` → my-app), else the repo's name.
Read-write unless the project sets .plugins["data-mounts"].readOnly = true. A sibling (the
dev-server demo, DEV-103) gets it read-only whatever readOnly says: the demo runs the agent's code.
"""
import os


def register(api):
    api.on_start(start)


def start(run):
    project = basename(run.env.get("PROJECT_CONFIG_FILE") or run.env.get("REPO_URL") or "repo")
    project = project.removesuffix(".json").removesuffix(".git")
    if project in ("", ".", "..") or "/" in project:  # DM-04: data/ itself or outside it
        run.die(f"cannot name a data directory after '{project}'")
    home = run.env.get("XDG_DATA_HOME") or f"{run.env.get('HOME', '')}/.local/share"
    data = f"{home}/claude-sandbox/data/{project}"
    os.makedirs(data, exist_ok=True)
    # What plugin_config printed "true" for, alone: JSON true or the string "true", never 1 (== True).
    read_only = run.config(".readOnly", False)
    mode = "ro" if read_only is True or read_only == "true" else "rw"
    run.pass_mount(data, "/data", mode)
    run.sibling_pass(run.pass_mount, data, "/data", "ro")
    print(f"📁 data-mounts: {data} → /data ({mode})", flush=True)


def basename(path: str) -> str:
    """basename(1)'s: the last part of the path, trailing slashes aside ("/" of "/")."""
    stripped = path.rstrip("/")
    if not stripped:
        return "/" if path else ""
    return stripped.rsplit("/", 1)[-1]
