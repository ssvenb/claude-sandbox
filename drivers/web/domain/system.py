"""The server's own update: pull main, run install.sh, restart under systemd: first the units the
drivers declare (install.sh restarts a user unit only when its command changes, INST-71), then this
server."""
import os
import re
import subprocess
import sys

from infra import paths
from interfaces.driver.host import installer

RESTART_TIMEOUT = 120  # seconds a unit's restart may take before it counts as failed
# A command run a moment late, by this Python (no shell, INST-99): its argv after the script's.
LATER = "import subprocess, sys, time; time.sleep(1); sys.exit(subprocess.call(sys.argv[1:]))"


def later(*command: str) -> list[str]:
    """The argv of a process that runs `command` a second from now."""
    return [sys.executable, "-c", LATER, *command]


def sync(bind="127.0.0.1"):
    """Pulls main into this checkout and runs install.sh; then, under systemd, restarts each running
    unit the drivers declare other than this server's own (WEB-236), and this server, listening
    where this one does (`bind`). `failed`: each such unit whose restart was refused or failed, with
    what systemd said (WEB-238). `restarting`: whether this server restarts itself, which it can
    where it runs in a unit a driver declares."""
    root = paths.ROOT
    install = [str(root / "install.sh"), "--yes"] + ([] if bind in ("127.0.0.1", "::1", "localhost") else ["--bind", bind])
    for step in (["git", "-C", str(root), "pull", "--ff-only", "origin", "main"], install):
        done = subprocess.run(step, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise ValueError(f"{' '.join(step[:4])} failed:\n" + (done.stderr or done.stdout)[-2000:])
    if not os.environ.get("INVOCATION_ID"):  # systemd sets it in the services it starts
        return {"restarting": False, "failed": []}
    names = units(root)
    try:
        mine = installer.own_unit()
    except OSError as e:  # which unit it runs in unknown: restarting one may kill this server before it answers
        said = (f"not restarted: this server could not tell which unit it runs in, so it restarted none, itself included:"
                f" restart it and the drivers' other running units by hand (its cgroup: {e})")
        return {"restarting": False, "failed": [{"unit": u, "message": said} for u in names if scope(u) is not None]}
    if mine is not None and mine[0] not in names:
        mine = None  # a unit no driver declares (systemd-run, say): not one this server restarts itself by
    failed = [{"unit": unit, "message": said} for unit in names
              if unit != (mine and mine[0]) and (said := restart(unit)) is not None]
    if mine is None:  # under systemd, but in no unit a driver declares: none to restart itself by
        return {"restarting": False, "failed": failed}
    unit, where = mine
    gone = missing_program(unit, where)
    if gone:  # restarting would only put it into a unit that cannot start (WEB-64)
        return {"restarting": False, "failed": failed + [{"unit": unit, "message":
                f"not restarted: it runs {gone}, which this update removed; point its ExecStart at what replaced it"}]}
    # Detached and a moment late, so this reply gets out before the restart takes the server down
    # (also after a driver's unit failed to restart, WEB-239).
    subprocess.Popen(later("systemctl", *where, "restart", unit), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"restarting": True, "failed": failed}


def units(root):
    """Every unit the drivers' manifests (driver.json) declare."""
    return [u["name"] for d in installer.load(root) for u in d.get("units")]


def _systemctl(*args, timeout=None):
    return subprocess.run(["systemctl", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)


def missing_program(unit, where):
    """The program the unit's ExecStart runs, where it no longer exists as an executable; "" where it
    does, or where systemd does not say (the restart goes ahead as before)."""
    try:
        done = _systemctl(*where, "show", "-p", "ExecStart", "--value", unit, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    # "{ path=/x/serve-oauth.sh ; argv[]=... ; ... }", one per ExecStart line
    paths = re.findall(r"path=(\S+) ;", done.stdout) if done.returncode == 0 else []
    return next((p for p in paths if not os.access(p, os.X_OK)), "")


def scope(unit):
    """Where the unit runs: ["--user"] as a user unit, [] as a system unit, None where it does not
    run (stopped, not registered, or no systemd). Asked of each scope with is-active, as a
    `try-restart` of a user unit that is not loaded succeeds without doing anything."""
    for where in (["--user"], []):
        try:
            if _systemctl(*where, "is-active", "--quiet", unit, timeout=30).returncode == 0:
                return where
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


def restart(unit):
    """Restarts the unit where it runs (WEB-236), leaving it be where it does not (WEB-237): None,
    or what systemd said when it refused or failed (WEB-238). Never asks for a password: a refusal
    is said, not waited on."""
    where = scope(unit)
    if where is None:
        return None
    try:
        done = _systemctl(*where, "--no-ask-password", "restart", unit, timeout=RESTART_TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"systemctl restart {unit} did not finish within {RESTART_TIMEOUT} seconds"
    except OSError as e:
        return str(e)
    if done.returncode:
        return (done.stderr or done.stdout).strip()[-2000:] or f"systemctl restart {unit} exited with {done.returncode}"
    return None
