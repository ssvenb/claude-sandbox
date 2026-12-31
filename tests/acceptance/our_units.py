"""Every systemd unit, unit file, drop-in and link of this machine's that is the sandbox's, whoever's manager has it (INST-158): by its name and by what is in it, as lab/level2/units.py listed them. Run by root on the host that a test is about (stack_host.units()); prints a JSON object:

    {"left": [what there is besides the Docker broker's two], "brokers": [which of these two are there], "looked": [how many files, how many units]}

Looked at: each directory in which systemd's managers look for unit files, the system's and the users', whole; each unit that the system's manager has loaded or knows a file of, by all that `systemctl show` says of it; the same of each user's manager that runs. Not the sandbox's own: the scope that Docker has systemd make
for each container, whoever's; and passed over: the mount units that systemd lists while the Docker broker hands a starting container its mounts. The standard library alone."""
import json
import os
import re
import subprocess
from pathlib import Path

BROKERS = {"claude-sandbox-broker.socket", "claude-sandbox-broker.service"}
NAME = "claude-sandbox"
IN_A_MOUNTS_NAME = NAME.replace("-", r"\x2d")  # as systemd writes a path's dash
OURS = re.compile("|".join(map(re.escape, (NAME, IN_A_MOUNTS_NAME, "sandbox checkout"))), re.I)
PASSED_OVER = re.compile("run-" + re.escape(IN_A_MOUNTS_NAME + r"\x2dbroker-") + r".+\.mount")
RELATIONS = {"Before", "After", "Wants", "WantedBy", "Requires", "RequiredBy", "Requisite", "RequisiteOf", "BindsTo", "BoundBy", "Conflicts", "ConflictedBy", "PartOf", "ConsistsOf", "Upholds", "UpheldBy", "Triggers", "TriggeredBy", "SliceOf",
             "References", "ReferencedBy", "OnSuccessOf", "OnFailureOf", "JoinsNamespaceOf"}  # in which systemd's own units (sockets.target, system.slice) name the broker's
FOLDERS = ["/etc/systemd", "/run/systemd/system", "/run/systemd/user", "/run/systemd/transient", "/run/systemd/generator", "/run/systemd/generator.early", "/run/systemd/generator.late", "/run/systemd/system.control", "/usr/lib/systemd", "/usr/local/lib/systemd", "/etc/xdg/systemd",
           "/usr/share/systemd", "/usr/local/share/systemd"]


def files():
    """(path, what is in it, or where the link leads) of each there."""
    homes = {line.split(":")[5] for line in Path("/etc/passwd").read_text().splitlines()} - {"/", ""}
    for folder in [*FOLDERS, *(f"{home}/{at}" for home in sorted(homes) for at in (".config/systemd", ".local/share/systemd")), *map(str, Path("/run/user").glob("*/systemd"))]:
        for at, folders, names in os.walk(folder):
            for name in [*folders, *names]:
                path = Path(at, name)
                try:
                    if path.is_symlink():
                        yield path, os.readlink(path)
                    elif path.is_file():
                        yield path, path.read_text(errors="replace")
                    elif path.is_dir():
                        yield path, ""
                except OSError:
                    pass  # gone meanwhile


def units(*manager, before=()):
    """({unit: what of it is the sandbox's}, how many there are) that this manager knows."""
    def ask(*what):
        return subprocess.run([*before, "systemctl", *manager, *what, "--no-pager"], capture_output=True, text=True).stdout
    names = {line.split()[0] for what in (("list-units", "--all", "--plain"), ("list-unit-files",)) for line in ask(*what, "--no-legend", "--full").splitlines() if line.split()}
    names = sorted(n for n in names if "@." not in n)
    found = {}
    for block in ask("show", "--all", "--", *names).split("\n\n") if names else []:
        its = dict(line.partition("=")[::2] for line in block.splitlines())
        if why := [k for k, v in its.items() if OURS.search(v) and k not in RELATIONS]:
            found[its["Id"]] = f"{its.get('LoadState')} {its.get('ActiveState')}/{its.get('SubState')} {its.get('UnitFileState') or '-'}, by {', '.join(why[:3])}"
    return found, len(names)


left, brokers, looked = [], set(), [0, 0]
for path, text in files():
    looked[0] += 1
    if OURS.search(path.name) or OURS.search(path.parent.name) or OURS.search(text):
        if path.name in BROKERS:
            brokers.add(path.name)
        else:
            left.append(f"{path} {text if path.is_symlink() else ''}".strip())
managers = [("the system's", (), ())]
for folder in Path("/run/user").glob("*/systemd"):
    name = next(line.split(":")[0] for line in Path("/etc/passwd").read_text().splitlines() if line.split(":")[2] == folder.parent.name)
    at = f"/run/user/{folder.parent.name}"
    managers.append((f"{name}'s", ("--user",), ("runuser", "-u", name, "--", "env", f"XDG_RUNTIME_DIR={at}", f"DBUS_SESSION_BUS_ADDRESS=unix:path={at}/bus")))
for whose, manager, before in managers:
    found, count = units(*manager, before=before)
    if not count:
        left.append(f"{whose} manager does not say its units")
    looked[1] += count
    brokers |= BROKERS & set(found)
    left += [f"{whose} {unit}: {what}" for unit, what in found.items() if unit not in BROKERS and not PASSED_OVER.fullmatch(unit)]
print(json.dumps({"left": sorted(set(left)), "brokers": sorted(brokers), "looked": looked}))
