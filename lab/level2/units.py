#!/usr/bin/python3 -I
"""Every systemd unit and unit file of this machine that is ours, whoever's manager has it: by its name (claude-sandbox*) and by what is in it (a path, a name or a checkout of ours). Root's, on the host.

    units.py [WHEN]     prints them; exit status 1 where there is another than the Docker broker's two

Looked at: each directory in which systemd's managers look for unit files (the system's, the users', generated and transient ones), whole, drop-ins and links with where they lead; each unit
that the system's manager has loaded, whatever its kind and state, by all that `systemctl show` says of it; the same of each user's manager that runs; who has lingering on. And beside systemd: cron, tmpfiles.d, rc.local."""
import os
import re
import subprocess
import sys
from pathlib import Path

BROKERS = {"claude-sandbox-broker.socket", "claude-sandbox-broker.service"}
OURS = re.compile(r"claude-sandbox|claude\\x2dsandbox|sandbox checkout", re.I)
RELATIONS = {"Before", "After", "Wants", "WantedBy", "Requires", "RequiredBy", "Requisite", "RequisiteOf", "BindsTo", "BoundBy", "Conflicts", "ConflictedBy", "PartOf", "ConsistsOf", "Upholds", "UpheldBy", "Triggers",
             "TriggeredBy", "SliceOf", "References", "ReferencedBy", "OnSuccessOf", "OnFailureOf", "JoinsNamespaceOf"}  # in which systemd's own units (sockets.target, system.slice) name the broker's
homes = [Path(line.split(":")[5]) for line in Path("/etc/passwd").read_text().splitlines()]
FOLDERS = ["/etc/systemd", "/run/systemd/system", "/run/systemd/user", "/run/systemd/transient", "/run/systemd/generator", "/run/systemd/generator.early", "/run/systemd/generator.late", "/run/systemd/system.control",
           "/usr/lib/systemd", "/usr/local/lib/systemd", "/etc/xdg/systemd", "/usr/share/systemd", "/usr/local/share/systemd",
           *(f"{h}/{d}" for h in dict.fromkeys(homes) if str(h) != "/" for d in (".config/systemd", ".local/share/systemd")), *map(str, Path("/run/user").glob("*/systemd"))]
BESIDE = ["/etc/crontab", "/etc/cron.d", "/etc/cron.hourly", "/etc/cron.daily", "/etc/cron.weekly", "/var/spool/cron", "/etc/rc.local", "/etc/init.d", "/etc/tmpfiles.d", "/run/tmpfiles.d", "/usr/lib/tmpfiles.d", "/etc/udev/rules.d"]


def below(folder):
    top = Path(folder)
    for path in [top] if top.is_file() else sorted(top.rglob("*")) if top.is_dir() else []:
        try:
            if path.is_symlink():
                yield path, f"-> {os.readlink(path)}"
            elif path.is_file():
                yield path, path.read_text(errors="replace")
        except OSError:
            pass


def loaded(*scope):
    """{unit: what of it is ours} that this manager has."""
    listed = subprocess.run(["systemctl", *scope, "list-units", "--all", "--plain", "--no-legend", "--no-pager", "--full"], capture_output=True, text=True)
    names = [line.split()[0] for line in listed.stdout.splitlines() if line.split()]
    listed = subprocess.run(["systemctl", *scope, "list-unit-files", "--no-legend", "--no-pager", "--full"], capture_output=True, text=True)
    names += [line.split()[0] for line in listed.stdout.splitlines() if line.split() and "@." not in line.split()[0]]
    names = sorted(set(names))
    shown = subprocess.run(["systemctl", *scope, "show", "--all", "--no-pager", "--", *names], capture_output=True, text=True).stdout.split("\n\n") if names else []
    found = {}
    for block in shown:
        its = dict(line.partition("=")[::2] for line in block.splitlines())
        why = [k for k, v in its.items() if OURS.search(v) and k not in RELATIONS]
        if why:
            found[its["Id"]] = f"{its.get('LoadState')} {its.get('ActiveState')}/{its.get('SubState')} {its.get('UnitFileState') or '-'}; by {', '.join(why[:4])}"
    return len(names), found


others = set()
print(f"=== units of ours: {' '.join(sys.argv[1:])}".rstrip())
count = 0
for folder in FOLDERS:
    for path, text in below(folder):
        count += 1
        if OURS.search(path.name) or OURS.search(str(path.parent.name)) or OURS.search(text):
            its = path.name if path.name in BROKERS else None
            others |= set() if its else {str(path)}
            print(f"  file    {path} {text if text.startswith('-> ') else ''}".rstrip())
print(f"  ({count} files looked at in {sum(Path(f).is_dir() for f in FOLDERS)} directories)")
scopes = [("system", ())]
for d in Path("/run/user").glob("*"):
    if (d / "systemd").is_dir():
        name = next(line.split(":")[0] for line in Path("/etc/passwd").read_text().splitlines() if line.split(":")[2] == d.name)
        scopes.append((f"user {name}", ("--user", "-M", f"{name}@")))
for who, scope in scopes:
    n, found = loaded(*scope)
    for unit, what in found.items():
        others |= set() if unit in BROKERS else {f"{who}: {unit}"}
        if not unit.endswith(".mount"):
            print(f"  loaded  {who}: {unit}: {what}")
    if mounts := [u for u in found if u.endswith(".mount")]:
        print(f"  loaded  {who}: {len(mounts)} mount units, which systemd makes of the mounts there are: {' '.join(mounts)}")
    print(f"  ({who}: {n} units looked at)")
scopes = len(list(Path("/run/systemd/transient").glob("docker-*.scope")))
print(f"  not ours: {scopes} docker-<id>.scope, which Docker itself has systemd make for each container that runs, whoever's, and which end with it")
linger = os.listdir("/var/lib/systemd/linger") if os.path.isdir("/var/lib/systemd/linger") else []
print(f"  lingering: {linger or 'nobody'}")
beside = [str(p) for f in BESIDE for p, text in below(f) if OURS.search(str(p)) or OURS.search(text)]
print(f"  cron, tmpfiles.d, rc.local, init.d, udev: {beside or 'nothing of ours'}")
others |= set(beside)
print(f"  => {'ONLY THE BROKER' + chr(39) + 'S TWO' if not others else 'OTHERS: ' + ', '.join(sorted(others))}")
sys.exit(bool(others))
