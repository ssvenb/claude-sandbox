"""The server's own update: pull main, run install.sh, restart under systemd."""
import os
import subprocess

from infra import paths

SERVICE = "claude-sandbox-web.service"  # install.sh registers it


def sync(bind="127.0.0.1"):
    """Pulls main into this checkout and runs install.sh; then, under systemd, restarts this server,
    listening where this one does (`bind`)."""
    root = paths.ROOT
    install = [str(root / "install.sh"), "--yes"] + ([] if bind in ("127.0.0.1", "localhost") else ["--bind", bind])
    for step in (["git", "-C", str(root), "pull", "--ff-only", "origin", "main"], install):
        done = subprocess.run(step, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise ValueError(f"{' '.join(step[:4])} failed:\n" + (done.stderr or done.stdout)[-2000:])
    if not os.environ.get("INVOCATION_ID"):  # systemd sets it in the services it starts
        return {"restarting": False}
    # Detached and a moment late, so this reply gets out before the restart takes the server down.
    subprocess.Popen(["sh", "-c", f"sleep 1; systemctl --user restart {SERVICE} || systemctl restart {SERVICE}"],
                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"restarting": True}
