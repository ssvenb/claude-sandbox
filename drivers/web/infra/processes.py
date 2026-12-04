"""What runs a session on this machine: a run of the driver interface's (paths.RUN, which takes
run.sh's arguments), under drivers/web/infra/holder.py
(in a systemd scope of its own where there is one), and the unix sockets plugin servers listen on.
"""
import os
import shutil
import socket
import stat
import subprocess
import sys

from infra import paths


def command(project, kind, run_id, role="", branch=""):
    """A session's run: its agent behind its chat bridge, as `role`, on `branch` if it has one.
    Its task goes as its first prompt."""
    return [*paths.RUN, "--project", project, "--resume" if kind == "resume" else "--run-id", run_id, "--chat"] \
        + (["--role", role] if role else []) + (["--branch", branch] if branch else [])


def connect(path):
    """A connection to the unix socket at path, never to what a symlink there points at: a plugin's
    server may run in a container (VS Code's does), and a link it swaps in (to this machine's
    docker.sock, say) must not be reached as you. Through an O_PATH descriptor of the file itself."""
    fd = _socket_fd(path)
    up = socket.socket(socket.AF_UNIX)
    try:
        up.connect(f"/proc/self/fd/{fd}")
    except OSError:
        up.close()
        raise
    finally:
        os.close(fd)
    return up


def _socket_fd(path):
    """An O_PATH descriptor of the unix socket at `path` itself, a link there not followed; the
    caller closes it. Connecting to /proc/self/fd/<it> reaches that socket and no other."""
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            raise OSError(f"{path}: not a socket")
    except OSError:
        os.close(fd)
        raise
    return fd


scoped = []


def hold(folder, argv, cwd):
    """Starts a session's process under drivers/web/infra/holder.py, which outlives this server. Under systemd
    it goes into a scope of its own: restarting this server's unit stops everything in its cgroup.
    The scope comes from the manager this server runs under: the user's, or the system's for a system unit."""
    if not scoped:
        units = [["systemd-run", *user, "--scope", "--quiet", "--collect", "--"] for user in (["--user"], [])]
        under = os.environ.get("INVOCATION_ID") and shutil.which("systemd-run")
        ok = next((u for u in units if under and subprocess.run(u + ["true"], capture_output=True).returncode == 0), [])
        if under and not ok:
            print("  no systemd scope for sessions: a restart of this unit stops them all"
                  " (give its unit KillMode=process)", file=sys.stderr, flush=True)
        scoped.append(ok)
    with open(folder / "log", "ab") as log:  # what the holder itself says, should it fail
        subprocess.Popen(scoped[0] + [sys.executable, str(paths.HOLDER), str(folder), "--", *argv], cwd=cwd,
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
