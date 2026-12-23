#!/usr/bin/env python3
"""VS Code in the browser (`code serve-web`), for opening a run's mirrored checkout: the server the
web server starts on first use for each run and tunnels /plugins/vs-code/<run id>/ to (its server,
api.server in ../plugin.py), on the unix socket WEB_SOCKET names, under the base path WEB_BASE.

VS Code in a browser is a shell, and the folder it opens is the agent's: its .vscode/ and
.git/config run code once trusted or used. So it runs in a container of its own (../vscode.Dockerfile),
one for each run, not on this machine: as you (so the mirror stays yours), with no capabilities, no
network, and nothing mounted but that run's mirror, the run's own data directory
(…/claude-sandbox/vscode/<RUN_ID>) and the socket's directory. Its terminal, tasks and git are a
shell in there. It runs without a connection token: the web server's tunnel is the only way in,
behind its guard (and a token would not survive anyway: the server refuses its token cookie on any
navigation another origin started).

`vscode.py <mirrors>` starts the run's container (WEB_RUN_ID), building its image first, as one tied to
the run's session, which the sandbox service removes it with (SBX-13), and lasts as long as it does;
inside, `vscode.py --serve` applies MACHINE and becomes `code serve-web`. With WEB_DELETE=1 (the run's
last session deleted) it removes the run's data directory instead, kept until then for a resumed run.
"""
import glob
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

# Settings every VS Code tab gets. Copilot's chat pane has no place here: the agent works in the
# sandbox, VS Code is for reading and editing what it did. Applied over what is there on each start.
MACHINE = {"chat.disableAIFeatures": True}
# Workspace trust is application-scoped, so only read from the user's settings: that file is
# written here, on this machine, and mounted read-only, so nothing in VS Code can turn trust off.
USER = {
    "security.workspace.trust.enabled": True,  # off would trust every folder
    "security.workspace.trust.startupPrompt": "never",  # no dialog whose button trusts the folder
    "security.workspace.trust.banner": "always",
}
USER_FILE = "data/User/settings.json"  # under the server's data directory, /data
USER_DIRS = ("data", "data/User")  # the directories on the way to it
IMAGE = "claude-sandbox-vscode"
LOOK = 2  # seconds between two looks at whether the container still runs
HERE = Path(__file__).resolve().parent


def data(data):
    """VS Code's data directory (extensions, settings), with MACHINE applied over what is already
    there: other settings changed in VS Code itself are kept, a file that is not plain JSON (one
    with comments) is replaced. Run in the container: the directory is its to write, so this machine
    never follows what it planted there."""
    file = data / "data/Machine/settings.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        settings = json.loads(file.read_text())
    except (FileNotFoundError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    if not file.exists() or settings | MACHINE != settings:
        file.write_text(json.dumps(settings | MACHINE, indent=2) + "\n")
    return data


def mount_point(root, rel):
    """An empty file at root/rel for a mount to cover, so docker need not make one (as root): made
    without following any symlink on the way, since the container writes under root."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        *dirs, name = rel.split("/")
        for d in dirs:
            try:
                os.mkdir(d, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            sub = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = sub
        os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd))
    finally:
        os.close(fd)


def name(run_id):
    return f"{IMAGE}-{os.getuid()}-{run_id}"


def bind(source, target, readonly=False):
    return {"source": {"host_path": str(source)}, "target": str(target), "readonly": readonly}


def run(mirror, store, run_id):
    """The run's VS Code container, a workload of the runtime port. The mirror and the socket keep
    their paths, so `?folder=` and WEB_SOCKET mean the same in there."""
    sockets = os.path.dirname(os.environ["WEB_SOCKET"])
    return {"name": name(run_id), "image": IMAGE, "cleanup": True, "reaper": True, "network": "none",
            "user": f"{os.getuid()}:{os.getgid()}", "unprivileged": True,
            "env": {"HOME": "/data", "WEB_SOCKET": os.environ["WEB_SOCKET"], "WEB_BASE": os.environ["WEB_BASE"],
                    "WEB_FOLDER": str(mirror)},
            # The settings file read-only, and each directory on the way to it a mount point of its
            # own: one can't be renamed, else the container would move the file aside and write another.
            "mounts": [bind(f"{store}/data", "/data"), *(bind(f"{store}/data/{d}", f"/data/{d}") for d in USER_DIRS),
                       bind(f"{store}/settings.json", f"/data/{USER_FILE}", readonly=True),
                       bind(mirror, mirror), bind(sockets, sockets), bind(HERE, "/opt/vscode", readonly=True)],
            "args": ["python3", "/opt/vscode/vscode.py", "--serve"]}


def ended(sandbox, container):
    """Whether the container has ended, or is gone; not while the sandbox service cannot say (it restarts)."""
    from interfaces.service.host.client import Error
    try:
        return sandbox.runtime("workload.inspect", {"name": container})["state"] == "ended"
    except Error as e:
        return e.kind in ("not_found", "refused")  # refused: the run's session has ended, and its container with it


def main(argv):
    if argv == ["--serve"]:  # in the container, its server unpacked in the image (no network)
        os.execvp("code", ["code", "serve-web", "--socket-path", os.environ["WEB_SOCKET"],
                           "--without-connection-token", "--server-base-path", os.environ["WEB_BASE"],
                           "--server-data-dir", str(data(Path("/data"))), "--cli-data-dir", "/opt/vscode-cli",
                           "--commit-id", os.environ["VSCODE_COMMIT"], "--default-folder", os.environ["WEB_FOLDER"],
                           "--accept-server-license-terms"])
    run_id = os.environ.get("WEB_RUN_ID", "")
    if not re.fullmatch(r"[0-9a-f]{6}", run_id):
        sys.exit(f"vscode.py: no run id in WEB_RUN_ID ({run_id!r})")
    store = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "claude-sandbox/vscode" / run_id
    if os.environ.get("WEB_DELETE") == "1":  # the run is over, its container gone with its session
        shutil.rmtree(store, ignore_errors=True)
        sys.exit(f"vscode.py: could not remove {store}" if store.exists() else 0)
    [mirrors] = argv
    mirror = next(iter(sorted(glob.glob(f"{glob.escape(mirrors)}/*-{run_id}"))), None)
    if not mirror:
        sys.exit(f"vscode.py: run {run_id} has no mirror in {mirrors}")
    os.makedirs(store / "data", exist_ok=True)  # or docker creates it, as root
    mount_point(store / "data", USER_FILE)
    (store / "settings.json").write_text(json.dumps(USER, indent=2) + "\n")  # out of the container's reach
    sys.path.insert(0, str(HERE.parents[2] / "src"))
    from common.host import say
    from interfaces.service.host.client import Error
    from interfaces.service.host.sandbox import RunSandbox
    try:
        sandbox = RunSandbox.own()
        built = sandbox.runtime("image.build", {"name": IMAGE, "recipe": (HERE.parent / "vscode.Dockerfile").read_text()})
        if built["exit"]:
            say(built["output"], file=sys.stderr)
            sys.exit(f"vscode.py: the image {IMAGE} did not build")
        container = sandbox.register_container(run(mirror, store, run_id))
    except Error as e:
        sys.exit(f"vscode.py: {e.message}")
    while not ended(sandbox, container):
        time.sleep(LOOK)
    sys.exit(f"vscode.py: the container {container} has ended")


if __name__ == "__main__":
    main(sys.argv[1:])
