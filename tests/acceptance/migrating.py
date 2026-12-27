"""What an earlier version of the sandbox kept in the user's home, and the command that moves it into the stack's volume, for the tests of that alone (test_migration.py, test_migration_install.py, test_stack_update.py), on a host of the test's own (stack_host.py).

    migrate(host)           the command that moves it, run as its user: what it said. The one place to change once a migration script does it

    plant(host, bulk)       such files in the three directories of NAME's home (HELD): NAME's own, and what containers left there as root and as another uid, with modes, times, names and links of every kind; `bulk` MB of a run's home copy
    listing(host, where)    {path the sandbox calls it by: what it is} of all there is in the three directories, `where` "home" or "volume": its kind and mode, owner, time, and content or where it leads; the service key and the tokens left out
    differs(home, volume)   what of `home` is not in `volume` as it was; [] where all is
    about(size, text)       whether a text names that size, in whichever unit; sizes(text) those it names, in bytes
    CATCH                   a program that stops the container that copies in the middle of it (catch(host, then))"""
from __future__ import annotations

import json
import re
import shlex

from acceptance.stack_host import DATA, GID, KEPT, KEYS, PARTS, STATE, UID, WORKSPACES

OTHER = (4321, 4322)  # a uid and gid that a container wrote as, which are nobody's on the host
RUN = "0a1b2c"
COPY = f"{STATE}/agent/homes/claude/{RUN}"
# The directories no service changes anything in while no run is started: in the volume each is as it was, its times too.
HELD = (COPY, f"{STATE}/plugin-data/plugins/of-before", f"{DATA}/data/kept", f"{WORKSPACES}/the-users-own")

def migrate(host):
    return host.install()


PLANT = r"""
import json, os, socket, stat, sys
state, workspaces, data, copy = sys.argv[1:5]
uid, gid, bulk = map(int, sys.argv[5:])
OTHER = (4321, 4322)
os.umask(0)
def folder(path, owner=(uid, gid), mode=0o700):
    way = path.split("/")
    for n in range(2, len(way)):  # what is missing above it, NAME's own
        at = "/".join(way[:n])
        if at and not os.path.isdir(at):
            os.mkdir(at, 0o700), os.chown(at, uid, gid)
    if not os.path.isdir(path):
        os.mkdir(path)
    os.chown(path, *owner), os.chmod(path, mode)
    return path
def file(path, text, owner=(uid, gid), mode=0o600):
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode())
    os.chown(path, *owner), os.chmod(path, mode)
for top in (state, workspaces, data):
    folder(top)
folder(copy)
file(copy + "/settings.json", "{}", mode=0o644)
file(copy + "/of root's", "of-roots", (0, 0), 0o600)
file(copy + "/program", "#!/bin/sh\n", (0, 0), 0o4755)
folder(copy + "/locked", (0, 0), 0o000)
file(copy + "/locked/in it", "of-roots", (0, 0), 0o000)
folder(copy + "/of another", OTHER, 0o2750)
file(copy + "/of another/file", "of-another", OTHER, 0o640)
file(os.fsencode(copy) + b"/a line\nbreak, \xff and 'quotes\" $(id)", "odd", mode=0o604)
file(copy + "/.hidden", "", mode=0o400)
file(copy + "/-rf", "no option", mode=0o600)
folder(copy + "/empty", mode=0o755)
os.link(copy + "/settings.json", copy + "/the same file")
for name, to in (("to-nothing", "/nowhere/at/all"), ("to-shadow", "/etc/shadow"), ("to-the-host", "/root"), ("beside", "settings.json"), ("round", "round")):
    os.symlink(to, f"{copy}/{name}")
    os.lchown(f"{copy}/{name}", *((0, 0) if name == "to-shadow" else (uid, gid)))
os.mkfifo(copy + "/pipe", 0o600)
os.chdir(copy)
with socket.socket(socket.AF_UNIX) as s:
    s.bind("socket")
os.chdir("/")
if bulk:
    many = folder(copy + "/many")
    for n in range(4000):
        file(f"{many}/{n}", f"{n}\n")
    with open(copy + "/bulk", "wb") as f:
        for _ in range(bulk):
            f.write(os.urandom(1 << 20))
file(folder(state + "/plugin-data/plugins/of-before") + "/entry", "an entry of a plugin's")
file(folder(data + "/data/kept") + "/by-hand", "put there by hand before the update")
file(folder(data + "/data/kept/sub", mode=0o755) + "/of-a-container", "of-roots", (0, 0), 0o644)
file(folder(workspaces + "/the-users-own") + "/file", "of-the-users")
# Each with a time of its own, the directories last.
n = 0
for top in (copy, state + "/plugin-data/plugins/of-before", data + "/data/kept", workspaces + "/the-users-own"):
    for at, folders, files in os.walk(os.fsencode(top), topdown=False):
        for path in [*(os.path.join(at, f) for f in (*files, *(d for d in folders if os.path.islink(os.path.join(at, d))))), at]:
            n += 1
            when = 1_600_000_000_000_000_000 + n * 86_400_000_000_123
            os.utime(path, ns=(when, when), follow_symlinks=False)
"""

LIST = r"""
import hashlib, json, os, stat, sys
found = {}
for named, at in json.loads(sys.argv[1]).items():
    if not os.path.isdir(at) or os.path.islink(at):
        continue
    top = os.fsencode(at)
    for folder, folders, files in os.walk(top):
        for path in [folder, *(os.path.join(folder, f) for f in files), *(p for d in folders if os.path.islink(p := os.path.join(folder, d)))]:
            its = os.lstat(path)
            holds = os.fsdecode(os.readlink(path)) if stat.S_ISLNK(its.st_mode) else ""
            if stat.S_ISREG(its.st_mode):
                with open(path, "rb") as f:
                    holds = hashlib.file_digest(f, "sha256").hexdigest()
            found[named + os.fsdecode(path[len(top):])] = [stat.filemode(its.st_mode), its.st_uid, its.st_gid, its.st_mtime_ns, holds]
print(json.dumps({name: its for name, its in found.items() if name not in sys.argv[2:]}))
"""


def plant(host, bulk: int = 0) -> None:
    host.python(PLANT, STATE, WORKSPACES, DATA, COPY, UID, GID, bulk, user="root", timeout=600)


def listing(host, where: str) -> dict:
    return json.loads(host.python(LIST, json.dumps({of: of if where == "home" else f"{KEPT}/{part}" for of, part in PARTS.items()}), *KEYS, user="root", timeout=600))


def held(path: str) -> bool:
    return any(path == top or path.startswith(top + "/") for top in HELD)


def differs(home: dict, volume: dict) -> list[str]:
    """Each thing of `home` that is not in `volume` with its content, owner, mode and times, or, where a service may have changed it since (outside HELD), not there at all; and what is in HELD and was not."""
    wrong = [f"{path!r} is not there" for path in home if path not in volume]
    wrong += [f"{path!r}: {volume[path]} and was {its}" for path, its in home.items() if held(path) and path in volume and volume[path] != its]
    return wrong + [f"{path!r} was not there" for path in volume if held(path) and path not in home]


# Waits for the container that copies (STK-23), of the host's Docker the one that runs and is none of the stack's, stops it where it is, and says in /root/caught whether it was in the middle of it, and whether the volume had its mark then already; then does `then`: "copier" ends that container, "broker" kills root's program, "nothing" does nothing: with these two the container
# stays as it stands, in the middle of its work for as long as the test needs.
CATCH = r"""
import json, os, re, subprocess, sys, time
kept, then, end = sys.argv[1], sys.argv[2], time.monotonic() + 300
def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True)
while time.monotonic() < end:
    others = [line.split() for line in docker("ps", "--no-trunc", "--format", "{{.ID}} {{.Names}}").stdout.splitlines()]
    others = [cid for cid, name in others if not re.fullmatch(r"claude-sandbox-[a-z-]+-[0-9]+", name)]
    if others:
        stopped = docker("pause", others[0]).returncode == 0
        middle = stopped and bool(os.listdir(kept))
        with open("/root/caught.new", "w") as f:
            json.dump({"container": others[0], "middle": middle, "marked": middle and os.path.exists(kept + "/complete")}, f)
        if then == "broker" and middle:
            subprocess.run(["systemctl", "kill", "--signal", "KILL", "claude-sandbox-broker.service"])
        if then == "copier" and middle:
            docker("kill", others[0])
        if then == "copier" or not middle:
            docker("unpause", others[0])
        os.rename("/root/caught.new", "/root/caught")
        break
    time.sleep(0.02)
"""


def catch(host, then: str) -> None:
    """From now on the first container that copies is caught."""
    host.sh("systemctl stop cs-test-catch 2>/dev/null; systemctl reset-failed cs-test-catch 2>/dev/null; rm -f /root/caught; cat >/root/catch.py", input=CATCH)
    host.sh(f"systemd-run --quiet --collect --unit cs-test-catch python3 -I /root/catch.py {KEPT} {shlex.quote(then)}")


def caught(host) -> str:
    """The ID of the container, caught in the middle of the copy; "" where it was not. The test fails where no container ever copied, or the volume had the mark of a complete copy already."""
    assert host.until(lambda: host.run("test -e /root/caught").status == 0, 30), "ARCHITECTURE.md, The update to stage 5: no container that copies was ever there"
    said = json.loads(host.sh("cat /root/caught"))
    assert not said["marked"], "STK-24: the volume has the mark of its content while it is being copied"
    return said["container"] if said["middle"] else ""


SIZES = {"": 1, "b": 1, "bytes": 1, "byte": 1, **{f"{p}{b}": of ** n for n, p in enumerate("kmgt", 1) for b, of in (("", 1024), ("b", 1000), ("ib", 1024))}}


def sizes(text: str) -> list[float]:
    """The sizes a text names, in bytes: a number with a unit."""
    return [float(n.replace(",", "")) * SIZES[unit.lower()] for n, unit in re.findall(r"(?<![\w./-])(\d[\d,]*(?:\.\d+)?)\s?(bytes?|[KMGTkmgt]i?B?|B)\b", text)]


def about(size: float, text: str) -> bool:
    """Whether the text names that size: rounded, by whichever unit."""
    return any(abs(one - size) <= size * 0.12 for one in sizes(text))
