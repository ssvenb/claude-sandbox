#!/usr/bin/env python3
"""What install.sh and install-host.sh install of the drivers under drivers/, in one place for all
of them: each driver's manifest (driver.json) read and checked, install.sh's arguments taken apart
against the flags the drivers declare, and what a manifest declares put in place (its install hook
run, its launchers linked, its systemd units written). It names no driver: what it does for one it
takes from that driver's manifest (ARCHITECTURE.md, "Anatomy of a driver").

The standard library alone, run with the system's `python3 -I`: install.sh runs it before the uv
environment exists, and install-host.sh as root from its own copy, which needs nothing of a checkout
(INST-17).

    installer.py args ROOT [ARG]...            install.sh's arguments: shell assignments, or why not
    installer.py help ROOT                     the drivers' flags, for install.sh --help
    installer.py install ROOT [ARG]...         install.sh's part for the drivers (hooks, launchers, user units)
                                               and the services (their key and user units, SVC-03..SVC-06)
    installer.py system-units ROOT [CHECKOUT]  install-host.sh: the manifests checked; with CHECKOUT, the
                                               units it registers there, one a line: NAME<TAB>COMMAND
    installer.py system-unit ROOT UNIT CHECKOUT USER PATH   install-host.sh: that system unit's text
    installer.py polkit-rule ROOT USER         install-host.sh: the polkit rule letting USER restart them
    installer.py stale-system-units ROOT DIR   install-host.sh: the system units in DIR it registered before
                                               whose driver no longer marks them `system` (INST-143)
    installer.py service-command ROOT NAME     the command service NAME's unit runs in ROOT, a JSON array:
                                               its command and, for a service.json with `jobs`, the driver
                                               interface's job command (unit_command, service_command)
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
import secrets
import shutil
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

# install.sh's own flags: a driver may not declare one (INST-60).
OWN_FLAGS = {"-y", "--yes", "--dev", "--no-launchers", "--group", "--project", "--skip", "-h", "--help"}
MANIFEST = "driver.json"
HOOK = "setup.sh"

FLAG = re.compile(r"--[a-z0-9][a-z0-9-]*")
LAUNCHER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.service")
AFTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@:-]*")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

TOP_KEYS = {"name", "description", "flags", "launchers", "units"}
LAUNCHER_KEYS = {"name", "command"}
UNIT_KEYS = {"name", "description", "command", "after", "system"}
FLAG_KEYS = {"name", "value", "help", "unitArgs"}


class Refused(Exception):
    """Why the install stops before it changes anything."""


class Usage(Refused):
    """An argument install.sh does not take: said with its usage."""


# --- the manifests -----------------------------------------------------------------------------------

class Driver:
    def __init__(self, name: str, directory: Path, manifest: dict | None):
        self.name, self.dir, self.manifest = name, directory, manifest

    @property
    def path(self) -> str:
        return f"drivers/{self.name}/{MANIFEST}"

    def get(self, key):
        return (self.manifest or {}).get(key, [])

    def unit(self, name: str) -> dict:
        return next(u for u in self.get("units") if u["name"] == name)


def driver_dirs(root: Path) -> list[Path]:
    """Every driver: a directory under drivers/ (not a hidden one, nor __pycache__)."""
    base = root / "drivers"
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def _text(path, where, value, multiline=False):
    if not isinstance(value, str) or (not multiline and CONTROL.search(value)):
        raise Refused(f"{path}: {where} is not a line of text")
    return value


def _match(path, where, value, pattern, what):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Refused(f"{path}: {where} is not {what} (got {json.dumps(value)})")
    return value


def _keys(path, where, value, allowed, required=()):
    if not isinstance(value, dict):
        raise Refused(f"{path}: {where} is not an object")
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise Refused(f"{path}: {where} has no key {', '.join(unknown)} (it takes {', '.join(sorted(allowed))})")
    for key in required:
        if key not in value:
            raise Refused(f"{path}: {where} lacks {key}")
    return value


def _list(path, where, value):
    if not isinstance(value, list):
        raise Refused(f"{path}: {where} is not a list")
    return value


def _command(path, where, value, inside=True):
    """A path relative to the driver's directory: inside it for a unit, which may run as root's
    system unit (INST-83); a launcher's may name what is the driver's at the checkout's root."""
    _text(path, where, value)
    parts = value.split("/")
    if not value or value.startswith("/") or "" in parts or (inside and ".." in parts):
        raise Refused(f"{path}: {where} is not a path {'inside' if inside else 'relative to'} the driver's directory (got {json.dumps(value)})")
    return value


def check(path: str, data) -> dict:
    """A manifest as the installers take it, its defaults filled in; Refused where it is not one."""
    _keys(path, "the manifest", data, TOP_KEYS)
    for key in ("name", "description"):
        if key in data:
            _text(path, key, data[key], multiline=True)
    launchers, units, flags = [], [], []
    for i, la in enumerate(_list(path, "launchers", data.get("launchers", []))):
        where = f"launchers[{i}]"
        _keys(path, where, la, LAUNCHER_KEYS, ("name", "command"))
        launchers.append({"name": _match(path, f"{where}.name", la["name"], LAUNCHER, "a command's name"),
                          "command": _command(path, f"{where}.command", la["command"], inside=False)})
    for i, u in enumerate(_list(path, "units", data.get("units", []))):
        where = f"units[{i}]"
        _keys(path, where, u, UNIT_KEYS, ("name", "command"))
        name = _match(path, f"{where}.name", u["name"], UNIT, "a unit's name (NAME.service)")
        after = [_match(path, f"{where}.after", a, AFTER, "a unit's name")
                 for a in _list(path, f"{where}.after", u.get("after", []))]
        if not isinstance(u.get("system", False), bool):
            raise Refused(f"{path}: {where}.system is not true or false")
        units.append({"name": name, "description": _text(path, f"{where}.description", u.get("description", name)),
                      "command": _command(path, f"{where}.command", u["command"]), "after": after,
                      "system": u.get("system", False)})
    unit_names = [u["name"] for u in units]
    for i, f in enumerate(_list(path, "flags", data.get("flags", []))):
        where = f"flags[{i}]"
        _keys(path, where, f, FLAG_KEYS, ("name",))
        flag = {"name": _match(path, f"{where}.name", f["name"], FLAG, "a flag (--name)"),
                "value": _text(path, f"{where}.value", f["value"]) if "value" in f else None,
                "help": _text(path, f"{where}.help", f.get("help", "")), "unitArgs": None}
        if flag["value"] == "":
            raise Refused(f"{path}: {where}.value is empty (leave it out for a switch)")
        if "unitArgs" in f:
            ua = _keys(path, f"{where}.unitArgs", f["unitArgs"], {"unit", "args"}, ("unit", "args"))
            if ua["unit"] not in unit_names:
                raise Refused(f"{path}: {where}.unitArgs.unit is none of this driver's units (got {json.dumps(ua['unit'])})")
            args = [_text(path, f"{where}.unitArgs.args", a) for a in _list(path, f"{where}.unitArgs.args", ua["args"])]
            # One drop-in per flag, each setting the unit's whole command: two would undo each other.
            if any(o["unitArgs"] and o["unitArgs"]["unit"] == ua["unit"] for o in flags):
                raise Refused(f"{path}: {where}.unitArgs: another flag's unitArgs are for {ua['unit']} already")
            flag["unitArgs"] = {"unit": ua["unit"], "args": args}
        flags.append(flag)
    for what, names in (("launcher", [it["name"] for it in launchers]), ("unit", unit_names),
                        ("flag", [f["name"] for f in flags])):
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise Refused(f"{path}: the {what} {twice[0]} is declared twice")
    return {"name": data.get("name", ""), "description": data.get("description", ""), "launchers": launchers, "units": units, "flags": flags}


def load(root: Path) -> list[Driver]:
    """Every driver under root/drivers, its manifest checked (None without one, INST-58), and none
    declaring what another does or what is install.sh's own (INST-59, INST-60)."""
    drivers = []
    for d in driver_dirs(root):
        file = d / MANIFEST
        manifest = None
        if file.exists():
            path = f"drivers/{d.name}/{MANIFEST}"
            try:
                data = json.loads(file.read_text())
            except (OSError, ValueError) as e:
                raise Refused(f"{path}: not valid JSON ({e})") from None
            manifest = check(path, data)
        drivers.append(Driver(d.name, d, manifest))
    seen: dict[tuple[str, str], Driver] = {}
    for d in drivers:
        declared = [("launcher", it["name"]) for it in d.get("launchers")] + [("unit", u["name"]) for u in d.get("units")]
        declared += [("flag", f["name"]) for f in d.get("flags")]
        for what, name in declared:
            if what == "flag" and name in OWN_FLAGS:
                raise Refused(f"{d.path} declares the flag {name}, which is install.sh's own")
            other = seen.setdefault((what, name), d)
            if other is not d:
                raise Refused(f"{other.path} and {d.path} both declare the {what} {name}")
    return drivers


# --- install.sh's arguments ----------------------------------------------------------------------------

class Args:
    def __init__(self):
        self.yes = self.dev = self.help = False
        self.launchers = True
        self.group = ""
        self.projects: list[str] = []
        self.skip: list[str] = []
        self.flags: dict[str, dict[str, str]] = {}  # driver → flag → its value ("1" for a switch)
        self.ignored: list[str] = []  # what a skipped driver's flags said (INST-55)


def parse(drivers: list[Driver], argv: list[str]) -> Args:
    """install.sh's arguments, against its own flags and those the drivers declare."""
    a = Args()
    by_flag = {}
    for d in drivers:
        for f in d.get("flags"):
            by_flag[f["name"]] = (d, f)
    given: list[tuple[Driver, dict, str]] = []
    i = 0
    while i < len(argv):
        arg = argv[i]

        def value(what):
            if i + 1 >= len(argv):
                raise Usage(f"{arg} needs {what}.")
            return argv[i + 1]
        if arg in ("-y", "--yes"):
            a.yes = True
        elif arg == "--dev":
            a.dev = True
        elif arg == "--no-launchers":
            a.launchers = False
        elif arg in ("-h", "--help"):
            a.help = True
        elif arg == "--group":
            a.group = value("a project group's name")
            i += 1
        elif arg == "--project":
            a.projects.append(value("a directory"))
            i += 1
        elif arg == "--skip":
            a.skip.append(value("a driver's name"))
            i += 1
        elif arg in by_flag:
            d, f = by_flag[arg]
            if f["value"] is not None:
                given.append((d, f, value(f["value"])))
                i += 1
            else:
                given.append((d, f, "1"))
        else:
            raise Usage(f"Unknown argument: {arg}")
        i += 1
    names = [d.name for d in drivers]
    unknown = [s for s in a.skip if s not in names]
    if unknown:
        raise Refused(f"--skip {unknown[0]}: no such driver; the drivers under drivers/ are: {', '.join(names) or 'none'}")
    for d, f, v in given:
        if d.name in a.skip:
            a.ignored.append(f"{f['name']} is the {d.name} driver's, which is skipped: ignored.")
        else:
            a.flags.setdefault(d.name, {})[f["name"]] = v
    return a


def assignments(a: Args) -> str:
    """What install.sh takes of its arguments, as shell assignments it evaluates."""
    q = shlex.quote
    lines = [f"YES={int(a.yes)} DEV={int(a.dev)} LAUNCHERS={int(a.launchers)} HELP={int(a.help)} GROUP={q(a.group)}",
             "PROJECTS=(" + " ".join(q(p) for p in a.projects) + ")"]
    return "\n".join(lines) + "\n"


def flags_help(drivers: list[Driver]) -> str:
    """The flags the drivers declare, each with its driver's name and its help (INST-62)."""
    rows = []
    for d in drivers:
        for f in d.get("flags"):
            rows.append((f["name"] + (f" {f['value']}" if f["value"] else ""), f"[{d.name}] {f['help']}".rstrip()))
    if not rows:
        return ""
    width = max(len(r[0]) for r in rows) + 2
    return "The drivers' flags:\n" + "".join(
        textwrap.fill(text, 100, initial_indent="  " + flag.ljust(width), subsequent_indent=" " * (width + 2),
                      break_on_hyphens=False) + "\n"
        for flag, text in rows)


# --- install.sh: what it installs of the drivers -------------------------------------------------------

def say(line: str):
    print(line, flush=True)


def step(line: str):
    say(f"\n▸ {line}")


def ok(line: str):
    say(f"  ✓ {line}")


def warn(line: str):
    print(f"  ⚠️  {line}", file=sys.stderr, flush=True)


def systemd_string(word: str, variables: bool = True) -> str:
    """One word of a unit's line, quoted, as systemd reads it: its specifiers (%) and, in a line
    where systemd expands them (ExecStart=, not Environment=: INST-69, INST-84), its variables ($)
    taken literally."""
    word = word.replace("%", "%%")
    if variables:
        word = word.replace("$", "$$")
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"') + '"'


def environment(name: str, value: str) -> str:
    """An Environment= line, its value character for character: systemd expands no $ in it."""
    return f"Environment={systemd_string(f'{name}={value}', variables=False)}"


def systemd_quote(word: str) -> str:
    """One word of a unit's command line: quoted only where it must be (a unit written before keeps
    its plain ExecStart)."""
    if word and not re.search(r'[\s"\'\\;%$]', word):
        return word
    return systemd_string(word)


def exec_start(command: str, args=()) -> str:
    return "ExecStart=" + " ".join(systemd_quote(w) for w in [command, *args])


def job_command(root: Path) -> list[str]:
    """The driver interface's job command in the checkout `root` (views.py job, as views.JOB names it in
    a process of that checkout), run by the checkout's Python environment where it has one (the plugins'
    packages), else by this Python: what a service runs its jobs with (SVC-41)."""
    python = Path(root) / ".venv/bin/python"
    return [str(python) if os.access(python, os.X_OK) else sys.executable, "-I",
            str(Path(root) / "src/interfaces/driver/host/views.py"), "job"]


def service_command(root: Path, name: str, data: dict) -> list[str]:
    """The command the unit of service `name` (its folder in src/services/, its service.json `data`) runs in
    the checkout `root` (SVC-03): its command, and where it runs jobs with no run to hand it their command
    (`jobs`), the driver interface's job command after it (POLL-31: layer 5 names it, rule 35)."""
    command = posixpath.normpath(f"{root}/src/services/{name}/{data['command']}")
    return [command, *(job_command(root) if data.get("jobs") else [])]


def unit_command(root: Path, name: str) -> list[str]:
    """The command the unit of service `name` (its folder in src/services/) runs in the checkout `root`,
    as install.sh registers it (SVC-03): what starts the service as its unit does."""
    file = Path(root) / "src/services" / name / "service.json"
    try:
        data = json.loads(file.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{file}: {e}") from None
    return service_command(root, name, data)


def user_unit(unit: dict, command: str, path: str, args=()) -> str:
    """A user unit: the unit's command in this checkout (and its `args`), with install.sh's PATH (INST-69)."""
    after = f"After={' '.join(unit['after'])}\n" if unit["after"] else ""
    return (f"[Unit]\nDescription={unit['description'].replace('%', '%%')}\n{after}\n"
            f"[Service]\n{exec_start(command, args)}\n{environment('PATH', path)}\n"
            "Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n")


def system_unit(unit: dict, command: str, user: str, path: str) -> str:
    """A system unit run as USER (INST-83): of the manifest, only the unit's name (its file's),
    description, command and the units it starts after."""
    for what, value in (("the user's name", user), ("the PATH", path), ("the command", command)):
        if CONTROL.search(value):  # a line break would add a directive to root's unit
            raise Refused(f"{what} has a control character: no system unit is written with it")
    after = f"After={' '.join(unit['after'])}\n" if unit["after"] else ""
    description = unit["description"].replace("%", "%%")
    return (f"# install-host.sh's: {unit['description']}, as {user}.\n"
            f"[Unit]\nDescription={description}, as {user}\n{after}\n"
            f"[Service]\nUser={user}\nExecStart={systemd_string(command)}\n{environment('PATH', path)}\n"
            "Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=multi-user.target\n")


def systemctl(*args) -> bool:
    try:
        return subprocess.run(["systemctl", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def own_unit() -> tuple[str, list[str]] | None:
    """The service this process runs in, from its cgroup, and its scope (["--user"] or []): None
    outside one. Asks no systemctl, so it cannot hang; OSError where the cgroup cannot be read.
    CLAUDE_SANDBOX_CGROUP stands in for /proc/self/cgroup (tests)."""
    text = Path(os.environ.get("CLAUDE_SANDBOX_CGROUP") or "/proc/self/cgroup").read_text()
    # cgroup v2's one line "0::/path", or v1's systemd hierarchy "N:name=systemd:/path"
    path = next((line.split(":", 2)[2] for line in text.splitlines()
                 if line.startswith("0::") or ":name=systemd:" in line), "")
    parts = path.strip().split("/")
    services = [i for i, p in enumerate(parts) if p.endswith(".service")]
    if not services:
        return None
    unit = parts[services[-1]]
    return unit, ["--user"] if any(p.startswith("user@") for p in parts[:services[-1]]) else []


def inside(unit: str) -> bool:
    """Whether install.sh runs in that unit (the web UI's Update and restart, which restarts it
    itself, INST-71): where its cgroup cannot be read, it does not."""
    try:
        own = own_unit()
    except OSError:
        return False
    return own is not None and own[0] == unit


def restart(unit: str):
    """A unit whose command changed runs it, unless this runs in it, where its caller restarts it."""
    if inside(unit):
        ok(f"{unit}: restarted by what runs this install, in it")
    else:
        systemctl("--user", "restart", unit)


def unit_started(unit: str) -> float | None:
    """When a running user unit's daemon started (its ActiveEnterTimestamp), None where it does not
    run or systemctl does not say."""
    try:
        done = subprocess.run(["systemctl", "--user", "show", unit, "--property=ActiveState,ActiveEnterTimestamp",
                               "--timestamp=unix"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    said = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    if done.returncode or said.get("ActiveState") != "active":
        return None
    stamp = said.get("ActiveEnterTimestamp", "").strip()
    if stamp.startswith("@"):
        try:
            return float(stamp[1:])
        except ValueError:
            return None
    words = stamp.split()
    try:  # "Wed 2026-12-16 10:00:00 UTC": the zone UTC, or this machine's
        when = datetime.strptime(" ".join(words[1:3]), "%Y-%m-%d %H:%M:%S")
    except (ValueError, IndexError):
        return None
    if len(words) > 3 and words[3] in ("UTC", "GMT"):
        return when.replace(tzinfo=timezone.utc).timestamp()
    return time.mktime(when.timetuple())


def link(target: str, at: Path):
    """at → target, unless it is already; replaced in one step where it is not."""
    if at.is_symlink() and os.readlink(at) == target:
        return
    tmp = at.with_name(f".{at.name}.{os.getpid()}")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(target)
    os.replace(tmp, at)


def write(path: Path, text: str) -> bool:
    """path holds text; whether it did not already."""
    if path.is_file() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)
    return True


def flag_env(flag: str) -> str:
    return "DRIVER_FLAG_" + flag[2:].upper().replace("-", "_")


class Install:
    def __init__(self, root: Path, drivers: list[Driver], a: Args):
        self.root, self.args = root, a
        self.drivers = [d for d in drivers if d.manifest and d.name not in a.skip]
        home = Path(os.environ["HOME"])
        self.bin = home / ".local/bin"
        self.units = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "systemd/user"
        self.has_systemctl = shutil.which("systemctl") is not None
        self.systemd_runs = Path(os.environ.get("SYSTEMD_RUNTIME_DIR") or "/run/systemd/system").is_dir()
        self.user = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()

    def command(self, d: Driver, command: str) -> str:
        return posixpath.normpath(f"{self.root}/drivers/{d.name}/{command}")

    def run(self):
        self.service_key()
        systemd = self.systemd()
        if systemd:
            self.lingering()
        self.hooks()
        if self.args.launchers:
            self.launchers()
        self.services()
        self.service_units(systemd)

    # --- the sandbox's services (src/services/<name>/service.json) ---------------------------------

    def systemd(self) -> bool:
        """Whether systemd runs here, for this user (SVC-05: a container, WSL without it, does not)."""
        return self.has_systemctl and (self.systemd_runs or systemctl("--user", "show-environment"))

    def service_key(self):
        """SVC-29: the user's service key, 32 random bytes for the user alone, where it is missing;
        one that is there kept as it is."""
        state = Path(os.environ["HOME"]) / ".local/state/claude-sandbox"
        key = state / "service.key"
        if key.exists() or key.is_symlink():
            return
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
        step("The services' key")
        ok(str(key))

    def lingering(self):
        """SVC-04: lingering on for this user, or the services' daemons would stop at its logout."""
        try:
            said = subprocess.run(["loginctl", "show-user", self.user, "--property=Linger"], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.TimeoutExpired):
            said = ""
        if not any(line.strip() in ("Linger=yes", "yes") for line in said.splitlines()):
            raise Refused(f"lingering is not on for {self.user}: the sandbox's services would stop when you log out. "
                          f"Run: sudo loginctl enable-linger {self.user}, then ./install.sh again")

    def service_manifests(self) -> list[tuple[str, dict]]:
        """Each service's unit (SVC-02): (its folder's name, its service.json)."""
        found = []
        for file in sorted((self.root / "src/services").glob("*/service.json")):
            try:
                data = json.loads(file.read_text())
            except (OSError, ValueError) as e:
                raise Refused(f"{file}: not JSON ({e})") from None
            path = str(file.relative_to(self.root))
            # `jobs`: whether the service runs jobs without a run to hand it their command (the polling
            # service's, POLL-31): its unit's command is then given the driver interface's (service_command).
            _keys(path, "the manifest", data, {"name", "description", "command", "jobs"}, ("name", "description", "command"))
            if "jobs" in data and not isinstance(data["jobs"], bool):
                raise Refused(f"{path}: jobs is true or false, not {json.dumps(data['jobs'])}")
            _match(path, "name", data["name"], UNIT, "a unit's name (NAME.service)")
            _text(path, "description", data["description"])
            _command(path, "command", data["command"])
            found.append((file.parent.name, data))
        return found

    def service_units(self, systemd: bool):
        """SVC-03: each service's unit, a user unit of this checkout, enabled and started, after the
        drivers'; SVC-05: none without systemd; SVC-06: a running one whose files changed, restarted."""
        services = self.service_manifests()
        if not services:
            return
        step("The sandbox's services (systemd)")
        if not systemd:
            warn("no systemd here: the sandbox's services need systemd (a user manager for you), and no run will start "
                 f"without them: {', '.join(d['name'] for _, d in services)} not registered.")
            return
        for name, data in services:
            unit = {"name": data["name"], "description": data["description"], "after": []}
            command, *args = service_command(self.root, name, data)
            file = self.units / unit["name"]
            was = file.is_file() and systemctl("--user", "is-active", "--quiet", unit["name"])
            changed = write(file, user_unit(unit, command, os.environ.get("PATH", ""), args))
            if changed:
                systemctl("--user", "daemon-reload")
            if changed or not was:
                if not systemctl("--user", "enable", "--now", unit["name"]):
                    raise Refused(f"{unit['name']} did not start: see journalctl --user -u {unit['name']}")
            if changed and was:  # another command than the one it runs (another checkout's, INST-70)
                restart(unit["name"])
            elif not changed and self.updated(name, unit["name"]):
                restart(unit["name"])
                ok(f"{unit['name']} (restarted: its files changed since it started)")
                continue
            ok(f"{unit['name']} (user service)")

    def updated(self, service: str, unit: str) -> bool:
        """SVC-06: whether the unit's daemon runs and a file it was started from (its service's, the
        service interface's) changed since it started."""
        started = unit_started(unit)
        if started is None:
            return False
        newest = 0.0
        for folder in (self.root / "src/services" / service, self.root / "src/services/interface"):
            for f in folder.rglob("*"):
                if f.is_file() and "__pycache__" not in f.parts and "tests" not in f.parts:
                    newest = max(newest, f.stat().st_mtime)
        return newest > started

    def hooks(self):
        """Each driver's install hook, as you, with its own flags alone (INST-65..67)."""
        for d in self.drivers:
            hook = d.dir / HOOK
            if not hook.is_file():
                continue
            step(f"The {d.name} driver ({d.path.rsplit('/', 1)[0]}/{HOOK})")
            env = {k: v for k, v in os.environ.items() if not k.startswith("DRIVER_FLAG_")}
            env.update(SANDBOX=str(self.root), INSTALL_YES=str(int(self.args.yes)), INSTALL_DEV=str(int(self.args.dev)))
            for flag, value in self.args.flags.get(d.name, {}).items():
                env[flag_env(flag)] = value
            try:
                status = subprocess.run([str(hook)], cwd=self.root, env=env).returncode
            except OSError as e:  # not executable, say
                warn(f"{hook}: {e.strerror or e}")
                status = 126
            if status:
                raise Refused(f"the {d.name} driver's install hook (drivers/{d.name}/{HOOK}) failed with status {status}: see the error above.")

    def launchers(self):
        rows = [(it["name"], self.command(d, it["command"])) for d in self.drivers for it in d.get("launchers")]
        if not rows:
            return
        step("Commands")
        self.bin.mkdir(parents=True, exist_ok=True)
        width = max(len(n) for n, _ in rows) + 2
        for name, target in rows:
            link(target, self.bin / name)
            ok(f"{name.ljust(width)}→ {target}")
        if str(self.bin) not in os.environ.get("PATH", "").split(":"):
            warn(f'{self.bin} is not on your PATH: add it (export PATH="$HOME/.local/bin:$PATH") to use them.')

    def services(self):
        units = [(d, u) for d in self.drivers for u in d.get("units")]
        if not units:
            return
        step("Services (systemd)")
        for d, u in units:
            self.register(d, u)
        for d in self.drivers:
            given = self.args.flags.get(d.name, {})
            for f in d.get("flags"):
                if f["unitArgs"] and f["name"] in given:
                    self.unit_args(d, f, given[f["name"]])
                elif f["unitArgs"]:
                    self.no_unit_args(f)

    def register(self, d: Driver, u: dict):
        """One unit, as a user unit of this checkout, or left as the system unit it is (INST-68..75)."""
        name, command = u["name"], self.command(d, u["command"])
        file = self.units / name
        start = exec_start(command)
        if not self.has_systemctl:
            warn(f"no systemd here: {name} not registered; start {command} yourself.")
        elif systemctl("cat", name):
            # install-host.sh's, or yours. A user unit beside it would want what it has (the
            # delegation service's socket): the second to start would fail, and restart, forever.
            if file.exists():
                systemctl("--user", "disable", "--now", name)
                file.unlink()
                systemctl("--user", "daemon-reload")
                warn(f"{name}: a user unit beside the system one, disabled and removed ({file})")
            ok(f"{name} (system service)")
        elif file.is_file() and start not in file.read_text().splitlines():
            self.repoint(name, file, start)
            systemctl("--user", "daemon-reload")
            restart(name)
            ok(f"{name} (now runs {command})")
        elif systemctl("--user", "cat", name):
            ok(f"{name} (already registered)")
        elif systemctl("--user", "show-environment"):
            write(file, user_unit(u, command, os.environ.get("PATH", "")))
            systemctl("--user", "daemon-reload")
            if not systemctl("--user", "enable", "--now", name):
                raise Refused(f"{name} did not start: see journalctl --user -u {name}")
            ok(f"{name} (user service; loginctl enable-linger keeps it running while you are logged out)")
        elif not self.systemd_runs:
            warn(f"no systemd running: {name} not registered; start {command} yourself.")
        elif u["system"]:
            # systemd runs, but not for this user (a web UI that is a system service, say): an error,
            # not a warning the dashboard's update would pass over.
            cmd = " ".join(shlex.quote(w) for w in [f"{self.root}/install-host.sh", "--user", self.user, "--checkout", str(self.root)])
            raise Refused(f"no systemd user session to register {name} with: run: sudo {cmd}")
        else:
            warn(f"no systemd user session: {name} not registered; start {command} yourself.")

    def repoint(self, name: str, file: Path, start: str):
        """A unit of another checkout pointed at this one, and the drop-ins of its flags with it (INST-70)."""
        lines = file.read_text().splitlines()
        old = next((it for it in lines if it.startswith("ExecStart=")), None)
        write(file, "\n".join(start if it.startswith("ExecStart=") else it for it in lines) + "\n")
        dropins = file.parent / f"{name}.d"
        if old is None or not dropins.is_dir():
            return
        for dropin in dropins.glob("*.conf"):
            text = dropin.read_text().splitlines()
            write(dropin, "\n".join(start + it[len(old):] if it.startswith(old + " ") or it == old else it for it in text) + "\n")

    def dropin(self, f: dict) -> Path:
        return self.units / f"{f['unitArgs']['unit']}.d" / f"{f['name'][2:]}.conf"

    def unit_args(self, d: Driver, f: dict, value: str):
        """A flag's arguments to its unit's command, in a drop-in of this run's (INST-29): a user unit's
        alone; a system unit is left as it is, and said (INST-106)."""
        u = d.unit(f["unitArgs"]["unit"])
        name, file = u["name"], self.units / u["name"]
        if self.has_systemctl and systemctl("cat", name):
            warn(f"{f['name']} not applied: {name} is a system unit (install-host.sh's), which install.sh leaves as it is.")
            return
        if not file.is_file():
            warn(f"{f['name']} not applied: {name} is no user unit here.")
            return
        args = [a.replace("{value}", value) for a in f["unitArgs"]["args"]]
        dropin = self.dropin(f)
        if write(dropin, f"[Service]\nExecStart=\n{exec_start(self.command(d, u['command']), args)}\n"):
            systemctl("--user", "daemon-reload")
            restart(name)
        ok(f"{name}: {f['name']}{' ' + value if f['value'] else ''} ({dropin})")

    def no_unit_args(self, f: dict):
        """A flag not given this run: the drop-in an earlier run wrote for it removed, and its unit
        restarted on its own command (INST-102, INST-109)."""
        name, dropin = f["unitArgs"]["unit"], self.dropin(f)
        if not (dropin.is_symlink() or dropin.exists()):
            return
        dropin.unlink()
        if (self.units / name).is_file():
            systemctl("--user", "daemon-reload")
            restart(name)
        ok(f"{name}: without {f['name']} (its drop-in {dropin} removed)")


# --- install-host.sh ----------------------------------------------------------------------------------

def system_units(drivers: list[Driver], checkout: Path) -> list[tuple[Driver, dict, str]]:
    """The units the manifests mark `system`, with their command in CHECKOUT, which must be absolute
    (INST-85) and have it (INST-78)."""
    if CONTROL.search(str(checkout)):  # NAME's, and the units' commands are in it (INST-83)
        raise Refused("--checkout: the directory's path has a control character (a line break, say): refused, "
                      "as it would add lines to a system unit")
    if not checkout.is_absolute():  # here, where the commands are built: one starting + or ! would be a prefix (INST-85)
        raise Refused(f"--checkout {checkout}: not an absolute path: refused, as the system units' commands "
                      "are built from it")
    found = []
    for d in drivers:
        for u in d.get("units"):
            if not u["system"]:
                continue
            command = posixpath.normpath(f"{checkout}/drivers/{d.name}/{u['command']}")
            if not (os.path.isfile(command) and os.access(command, os.X_OK)):
                raise Refused(f"--checkout {checkout}: no claude-sandbox checkout with {u['name']}'s command "
                              f"(no drivers/{d.name}/{u['command']})")
            found.append((d, u, command))
    return found


def stale_system_units(drivers: list[Driver], unit_dir: Path) -> list[str]:
    """INST-143: the system units install-host.sh registered before (its comment opens the file) whose
    driver declares them still, but no longer as units that may run as system units (the delegation
    service's, ORC-76): to be stopped, disabled and removed, so that the user unit takes over."""
    found = []
    for d in drivers:
        for u in d.get("units"):
            file = unit_dir / u["name"]
            if u["system"] or file.is_symlink() or not file.is_file():
                continue
            try:
                ours = file.read_text(errors="replace").startswith("# install-host.sh's:")
            except OSError:
                continue
            if ours:
                found.append(u["name"])
    return found


def polkit_rule(user: str, units: list[str]) -> str:
    """A polkit rule letting USER restart these system units, and do nothing else with them or any
    other (INST-96, INST-97): the web UI's Update and restart, as USER (WEB-236). JSON-quoted."""
    return ("// install-host.sh's: lets " + user + " restart the claude-sandbox system units run as "
            + user + " (Update and restart), and nothing else.\n"
            "polkit.addRule(function (action, subject) {\n"
            '  if (action.id == "org.freedesktop.systemd1.manage-units" &&\n'
            f"      subject.user == {json.dumps(user)} &&\n"
            '      action.lookup("verb") == "restart" &&\n'
            f'      {json.dumps(units)}.indexOf(action.lookup("unit")) >= 0) {{\n'
            "    return polkit.Result.YES;\n"
            "  }\n"
            "});\n")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    op, root = argv[0], Path(argv[1])
    try:
        drivers = load(root)
        if op == "args":
            a = parse(drivers, argv[2:])
            for line in a.ignored:
                warn(line)
            sys.stdout.write(assignments(a))
        elif op == "help":
            sys.stdout.write(flags_help(drivers))
        elif op == "install":
            Install(root, drivers, parse(drivers, argv[2:])).run()
        elif op == "system-units":
            if len(argv) > 2:
                for _, u, command in system_units(drivers, Path(argv[2])):
                    print(f"{u['name']}\t{command}")
        elif op == "service-command":  # the command a service's unit runs, as a JSON array (its tests start it so)
            print(json.dumps(unit_command(root, argv[2])))
        elif op == "stale-system-units":
            for name in stale_system_units(drivers, Path(argv[2])):
                print(name)
        elif op == "system-unit":
            unit, checkout, user, path = argv[2:6]
            for d, u, command in system_units(drivers, Path(checkout)):
                if u["name"] == unit:
                    sys.stdout.write(system_unit(u, command, user, path))
                    return 0
            raise Refused(f"no driver declares the system unit {unit}")
        elif op == "polkit-rule":
            if CONTROL.search(argv[2]):  # the comment's line: a line break would add code to root's rule
                raise Refused("the user's name has a control character: no polkit rule is written with it")
            names = [u["name"] for d in drivers for u in d.get("units") if u["system"]]
            sys.stdout.write(polkit_rule(argv[2], names))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except Usage as e:
        print(e, file=sys.stderr)
        return 2
    except Refused as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
