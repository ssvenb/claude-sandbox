#!/usr/bin/env python3
"""Moves a machine's sandbox over, once, from the version whose containers a systemd unit brought up, `claude-sandbox-stack.service` (the compose file's template at version 11), to version 0.1.0, where Docker does.

    sudo ./migrate-to-0.1.py --user NAME     NAME: whose sandbox it is. Out of the folder of the new version: the release's archive, unpacked, or the clone, after `git pull`

It fetches the new images (but in a clone, whose ./install.sh builds them afterwards), stops and disables that unit, stops the two containers that have the agents' home copies, moves these within the
sandbox's Docker volume from state/agent/homes to state/homes, deletes the unit, runs the install-host.sh beside it, which brings the containers up as they were set up, and then takes away what is left
under /run/claude-sandbox-stack and the stamp of a timer of an earlier version. Runs that are open go on; the web UI is away for some seconds. Safe to run again, also after it was cut short between two of these steps: it does
what is left. Containers that it left half made, killed while Docker Compose was at work, it names and leaves to you (README, Updates).
Exit status 0 once every container runs and no systemd unit of the sandbox's is left but claude-sandbox-broker.socket and claude-sandbox-broker.service.

It is deleted once every installation is moved over (MIG-27)."""
import argparse
import os
import pwd
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # root leaves none in NAME's folder
sys.path.insert(0, str(HERE / "src/broker"))
import stack  # noqa: E402  root's program, of the new version

UNIT = "claude-sandbox-stack.service"
UNITS_FILE = Path("/etc/systemd/system") / UNIT  # there until the home copies have moved: install-host.sh refuses while it is
STAGED = "/run/claude-sandbox-stack"
BROKERS = ("claude-sandbox-broker.socket", "claude-sandbox-broker.service")
PASSING = re.compile(r"run-claude-sandbox-broker-.*\.mount")  # of the moment in which the Docker broker hands a container its mounts
COMMAND = f"docker compose -f {stack.FILE} up -d"


class Stop(Exception):
    """Why it goes no further."""


def said(*argv, fails=None):
    """What a command prints; where it fails Stop, with `fails` before its own message."""
    done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise Stop(f"{fails or ' '.join(argv)}: {done.stderr.strip() or f'exit status {done.returncode}'}")
    return done.stdout


def did(what):
    print(f"  ✓ {what}", flush=True)


def the_user(name):
    """Whose stack it is; Stop where that is not NAME."""
    if os.getuid() != 0:
        raise Stop(f"it needs root: sudo {HERE}/{Path(__file__).name} --user {name}")
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        raise Stop(f"--user {name}: no such user") from None
    if user.pw_uid == 0:
        raise Stop(f"--user {name} is root: name the user whose sandbox it is")
    try:
        uid, _ = stack.whose(Path(stack.FILE).read_text())
    except FileNotFoundError:
        raise Stop(f"there is no {stack.FILE}, so no sandbox to move over: sudo {HERE}/install-host.sh --user {name} sets one up") from None
    if uid != user.pw_uid:
        raise Stop(f"--user {name}: the sandbox of this machine is another user's, uid {uid}")
    return user


def new_images(user):
    """Those that the new compose file will name; none in a clone."""
    if not (HERE / "release").exists():
        return []
    text = stack.render((HERE / "src/broker/compose.yml").read_text(), user.pw_uid, user.pw_gid, "10.213.0.0/16", (HERE / "release").read_text().strip(), HERE / "drivers")
    root = stack.Stack()
    return sorted(set(re.findall(r'^ +image: "?([^"\n]+)"?$', root.made(text, user.pw_uid, root.options(user.pw_uid)), re.M)))


def homes(user, move=False):
    """The home copies looked at, and moved by one renaming; Stop where a link is on the way, or there are some at both places."""
    if not (volume := said("docker", "volume", "ls", "--quiet", "--filter", f"name=^{stack.volume_name(user.pw_uid)}$").strip()):
        return
    state = Path(said("docker", "volume", "inspect", "--format", "{{.Mountpoint}}", volume).strip()) / "state"
    old, new = state / "agent/homes", state / "homes"
    for path in (state, old.parent, old, new):
        if path.is_symlink():
            raise Stop(f"{path} is a link, where the agents' home copies are: nothing is moved")
    if not old.is_dir():
        return
    if new.is_dir() and any(new.iterdir()) and any(old.iterdir()):
        raise Stop(f"there are home copies of the agents in {old} and in {new}, state/agent/homes and state/homes of the volume {volume}: keep those that you want in the first, and remove the second")
    if move and not (new.is_dir() and any(new.iterdir())):
        fds = [os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW) for folder in (old.parent, state)]
        os.rename("homes", "homes", src_dir_fd=fds[0], dst_dir_fd=fds[1])  # over an empty one


def mounts():
    """What is mounted under STAGED, the last first."""
    lines = Path("/proc/self/mountinfo").read_text().splitlines()
    return [at for line in reversed(lines) if (at := re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])).startswith(f"{STAGED}/") or at == STAGED]


def units(user):
    """Each systemd unit, timer and drop-in of the sandbox's, the system's and NAME's, but the Docker broker's two: files, links and what the managers list."""
    home, at, found = Path(user.pw_dir), f"/run/user/{user.pw_uid}", []
    for folder in ("/etc/systemd", "/run/systemd/system", "/run/systemd/transient", "/usr/lib/systemd", "/usr/local/lib/systemd", home / ".config/systemd", home / ".local/share/systemd", f"{at}/systemd"):
        found += [f"{top}/{name}" for top, _, names in os.walk(folder) for name in names if "claude-sandbox" in f"{Path(top).name}/{name}" and name not in BROKERS]
    managers = [("systemctl",)]
    if os.path.isdir(f"{at}/systemd"):
        managers.append(("runuser", "-u", user.pw_name, "--", "env", f"XDG_RUNTIME_DIR={at}", "systemctl", "--user"))
    for manager in managers:
        names = [line.split()[0].replace(r"\x2d", "-") for line in said(*manager, "list-units", "--all", "--plain", "--no-legend", "--full").splitlines() if line.split()]
        found += [name for name in names if "claude-sandbox" in name and name not in BROKERS and not PASSING.fullmatch(name)]
    return sorted(set(found))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user", required=True, metavar="NAME", help="whose sandbox it is")
    user = the_user(parser.parse_args().user)
    before = UNITS_FILE.exists()
    said("docker", "version", fails="Docker does not run: start it (sudo systemctl start docker) and run this again")
    if before:
        homes(user)
    for image in new_images(user):
        said("docker", "pull", "--quiet", image, fails=f"the image {image} cannot be fetched, and nothing was changed")
        did(f"{image} (fetched)")

    if before:
        said("systemctl", "disable", "--now", UNIT)
        did(f"{UNIT} (stopped and disabled)")
        if there := said("docker", "ps", "--all", "--quiet", "--filter", "name=^claude-sandbox-(agent|sandbox)-1$").split():
            said("docker", "stop", *there)
        homes(user, move=True)
        did("the agents' home copies (in state/homes of the sandbox's volume)")
        UNITS_FILE.unlink()
    if said("systemctl", "list-units", "--all", "--plain", "--no-legend", UNIT).strip():
        said("systemctl", "daemon-reload")
        subprocess.run(["systemctl", "reset-failed", UNIT], capture_output=True)  # it fails where the unit is none that failed
        did(f"{UNIT} (deleted)")

    if status := subprocess.run([HERE / "install-host.sh", "--user", user.pw_name], stdin=subprocess.DEVNULL).returncode:
        raise Stop(f"install-host.sh ended with exit status {status} (see above): once that is mended, run this again, which does what is left")

    while there := mounts():
        for at in there:
            said("umount", at)
    if os.path.lexists(STAGED):
        said("rm", "-rf", "--one-file-system", STAGED)
        did(f"{STAGED} (unmounted and deleted)")
    Path(user.pw_dir, ".local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer").unlink(missing_ok=True)

    until = time.monotonic() + 30  # systemd is a moment behind the unmounting
    while (left := units(user)) and time.monotonic() < until and all(name.endswith(".mount") for name in left):
        time.sleep(0.5)
    root = stack.Stack()  # it counts none that a killed `docker compose up` left under another name, which Compose does (STK-47)
    down = sorted(name for name, its in root.status()["containers"].items() if not its["running"]) if root.options(user.pw_uid) else []
    if down:
        print(f"❌ not every container runs: {', '.join(down)}. Bring them up again with: sudo {COMMAND}\n   Where Docker still cannot start one of them: sudo docker rm -f <container>, and then that command.\n   One that was cut short may have left containers under another name: the README says how to remove them (Updates).", file=sys.stderr)
    if left:
        print("❌ of the sandbox's systemd units there are left, which are none of this version's:\n   " + "\n   ".join(left), file=sys.stderr)
    if down or left:
        return 1
    did("moved over: every container runs, and of the sandbox's systemd units the Docker broker's two alone are left")
    if not (HERE / "release").exists():
        print(f"  Now, as {user.pw_name}: ./install.sh, with your flags, which builds the new images")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Stop, stack.Refused, stack.DockerFailed, OSError) as e:
        sys.exit(f"❌ migrate-to-0.1.py: {e}")
