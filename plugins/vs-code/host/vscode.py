#!/usr/bin/env python3
"""VS Code in the browser (`code serve-web`), for opening a run's mirrored checkout: the server the
web server starts on first use for each run and tunnels /plugins/vs-code/<run id>/ to (its server,
api.server in ../plugin.py), on the unix socket WEB_SOCKET names, under the base path WEB_BASE.

VS Code in a browser is a shell, and the folder it opens is the agent's: its .vscode/ and
.git/config run code once trusted or used. So it runs in a container of its own (../vscode.Dockerfile),
one for each run, not on this machine: as you (so the mirror stays yours), with no capabilities, no
network, and nothing mounted but that run's mirror, the plugin's own volumes for the run (SBX-37), the settings
that keep workspace trust on and this program (a read-only secret each, WEB-114) and the socket's directory. Its terminal, tasks and git are a
shell in there. It runs without a connection token: the web server's tunnel is the only way in,
behind its guard (and a token would not survive anyway: the server refuses its token cookie on any
navigation another origin started).

`vscode.py` starts the run's container (WEB_RUN_ID), building its image first, as one tied to
the run's session, which the sandbox service removes it with (SBX-13), and lasts as long as it does;
inside, `vscode.py --serve` applies MACHINE and becomes `code serve-web`. The volumes are kept for a resumed run until the
run is deleted for good, when the sandbox service removes them (WEB-112).
"""
import json
import os
import re
import sys
import time
from pathlib import Path

# Settings every VS Code tab gets. Copilot's chat pane has no place here: the agent works in the
# sandbox, VS Code is for reading and editing what it did. Applied over what is there on each start.
MACHINE = {"chat.disableAIFeatures": True}
# The user's settings, a secret the plugin's hook passed (../plugin.py): their whole folder, read-only, so nothing in VS Code
# can turn workspace trust off (WEB-114).
USER_DIR = "/data/data/User"
# The plugin's volumes and where each is in the container: the server's data directory; the directory on the way to the
# user's settings, a mount point of its own, for one can't be renamed: else the container would move it aside and write
# another; and what VS Code itself writes in the settings' folder: its extensions' storage and the files' history.
VOLUMES = {"data": "/data", "server": "/data/data", "global-storage": f"{USER_DIR}/globalStorage",
           "workspace-storage": f"{USER_DIR}/workspaceStorage", "history": f"{USER_DIR}/History"}
PROGRAM_DIR = "/opt/vscode"  # this program, a secret the plugin's hook passed too
SOCKETS = "/run/vscode"  # the directory of the socket it is to listen on, WEB_SOCKET's
FOLDER = "/workspace"
IMAGE = "claude-sandbox-vscode"
LOOK = 2  # seconds between two looks at whether the container still runs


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


def name(run_id):
    return f"{IMAGE}-{os.getuid()}-{run_id}"


def volume(name, target, readonly=False):
    return {"source": {"volume": name}, "target": str(target), "readonly": readonly}


def run(sandbox, run_id, workload):
    """The run's VS Code container, a workload of the runtime port. The mirror is its /workspace, as it is the agent's, and the
    folder it opens; the directory of its socket is at SOCKETS there: `code` takes a path alone, and a socket's address has room for 107 bytes."""
    sockets, name_ = os.path.split(os.environ["WEB_SOCKET"])
    sockets = os.path.realpath(sockets)  # as the host has it: a long one is handed over as a link of this container's
    # Of what the plugin passed for it, its settings and its program alone: the project's data, in there too, is none of its business (WEB-142).
    passed = {m["target"]: m for m in workload(sandbox.plugin_spec(["vs-code"]))["mounts"] if m["target"] in (USER_DIR, PROGRAM_DIR) and m["readonly"]}
    if len(passed) < 2:  # never without the settings: VS Code would ask to trust the folder
        sys.exit("vscode.py: the run was not handed VS Code's settings and this program")
    return {"name": name(run_id), "image": IMAGE, "cleanup": True, "reaper": True,
            "user": f"{os.getuid()}:{os.getgid()}", "unprivileged": True,
            "env": {"HOME": "/data", "WEB_SOCKET": f"{SOCKETS}/{name_}", "WEB_BASE": os.environ["WEB_BASE"],
                    "WEB_FOLDER": FOLDER},
            "mounts": [*(volume(sandbox.plugin_volume(v), at) for v, at in VOLUMES.items()),
                       *passed.values(),
                       volume(sandbox.workspace_mirror(), FOLDER),
                       {"source": {"host_path": sockets}, "target": SOCKETS, "readonly": False}],
            "args": ["python3", f"{PROGRAM_DIR}/vscode.py", "--serve"]}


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
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parents[2] / "src"))
    from common.host import say
    from interfaces.service.host.client import Error
    from interfaces.service.host.helpers import workload
    from interfaces.service.host.sandbox import RunSandbox
    try:
        sandbox = RunSandbox.own()
        built = sandbox.runtime("image.build", {"name": IMAGE, "recipe": (here.parent / "vscode.Dockerfile").read_text()})
        if built["exit"]:
            say(built["output"], file=sys.stderr)
            sys.exit(f"vscode.py: the image {IMAGE} did not build")
        container = sandbox.register_container(run(sandbox, run_id, workload))
    except Error as e:
        sys.exit(f"vscode.py: {e.message}")
    while not ended(sandbox, container):
        time.sleep(LOOK)
    sys.exit(f"vscode.py: the container {container} has ended")


if __name__ == "__main__":
    main(sys.argv[1:])
