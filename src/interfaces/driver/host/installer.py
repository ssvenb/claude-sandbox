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
                                               and the services (their key, their stack in containers, the sessions of an earlier
                                               version's ended for it, and the user unit of the job executor), and the sweep of
                                               kept runs' timer (SVC-63)
    installer.py check ROOT                    install-host.sh: the manifests checked (INST-59)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import posixpath
import re
import shlex
import secrets
import shutil
import stat
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__":  # run as a script, with the system's python3 -I: src, for common.host
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common import host  # noqa: E402
from common.host import Die, ok, say, step  # noqa: E402

# install.sh's own flags: a driver may not declare one (INST-60).
OWN_FLAGS = {"-y", "--yes", "--dev", "--no-launchers", "--group", "--project", "--skip", "-h", "--help"}
MANIFEST = "driver.json"
HOOK = "setup.sh"

FLAG = re.compile(r"--[a-z0-9][a-z0-9-]*")
LAUNCHER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
SERVICE = re.compile(r"[a-z][a-z-]*")
UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.service")
AFTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@:-]*")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

TOP_KEYS = {"name", "description", "flags", "launchers", "units"}
LAUNCHER_KEYS = {"name", "command"}
UNIT_KEYS = {"name", "description", "command", "after"}
FLAG_KEYS = {"name", "value", "help", "unitArgs"}


class Refused(Exception):
    """Why the install stops before it changes anything."""


class Stopped(Exception):
    """A program of the install's own failed, and has said why: its exit status."""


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
    """A path relative to the driver's directory: inside it for a unit; a launcher's may name what is
    the driver's at the checkout's root."""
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
        units.append({"name": name, "description": _text(path, f"{where}.description", u.get("description", name)),
                      "command": _command(path, f"{where}.command", u["command"]), "after": after})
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

COMPONENT = "install.sh"  # what its warnings and refusals name (LOG-39): install-host.sh's check names that


def systemd_string(word: str, variables: bool = True) -> str:
    """One word of a unit's line, quoted, as systemd reads it: its specifiers (%) and, in a line
    where systemd expands them (ExecStart=, not Environment=: INST-69), its variables ($)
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


def service_unit(name: str) -> str:
    """The systemd user unit that the service `name` had in an earlier version (STK-12): all run in the stack now (STK-01)."""
    return f"claude-sandbox-{name}.service"


def user_unit(unit: dict, command: str, path: str) -> str:
    """A user unit: the unit's command in this checkout, with install.sh's PATH (INST-69)."""
    after = f"After={' '.join(unit['after'])}\n" if unit["after"] else ""
    return (f"[Unit]\nDescription={unit['description'].replace('%', '%%')}\n{after}\n"
            f"[Service]\n{exec_start(command)}\n{environment('PATH', path)}\n"
            "Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n")


def user_bus(environ=None) -> dict:
    """The environment with the way to the user's systemd manager: XDG_RUNTIME_DIR, the runtime
    directory /run/user/<uid> where it names none and that is there. A system service run as the
    user (a web UI's, which runs install.sh) has none, though lingering keeps the manager running."""
    environ = dict(os.environ if environ is None else environ)
    runtime = f"/run/user/{os.getuid()}"
    if not environ.get("XDG_RUNTIME_DIR") and os.path.isdir(runtime):
        environ["XDG_RUNTIME_DIR"] = runtime
    return environ


def systemctl(*args) -> bool:
    try:
        return subprocess.run(["systemctl", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env=user_bus()).returncode == 0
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


def restart(unit: str) -> bool:
    """A unit whose command or code changed runs it, unless this runs in it, where its caller restarts it: whether it was restarted here."""
    if inside(unit):
        ok(f"{unit}: restarted by what runs this install, in it")
        return False
    return systemctl("--user", "restart", unit)


def unit_started(unit: str) -> float | None:
    """When a running user unit's daemon started (its ActiveEnterTimestamp), None where it does not
    run or systemctl does not say."""
    try:
        done = subprocess.run(["systemctl", "--user", "show", unit, "--property=ActiveState,ActiveEnterTimestamp",
                               "--timestamp=unix"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
                              env=user_bus())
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


STACK = "src/orchestration/host/stack.py"  # the runtime's part of the stack: the host image, and root's broker asked
ANSWERING = "src/interfaces/driver/host/answering.py"  # whether each service answers (STK-06)
ENDING = "src/interfaces/driver/host/ending.py"  # the sessions of a sandbox service that is a user unit still, ended (STK-19)
EXECUTOR = {"name": "claude-sandbox-jobs.service", "after": [],  # JOB-03: the user's job executor, of no manifest
            "description": "claude-sandbox job executor (the services' jobs without a run: plugin and agent code, a process each)"}
EXECUTOR_COMMAND = "src/interfaces/driver/host/executor.py"
EXECUTOR_FROM = ["src/interfaces/driver", "src/interfaces/service", "src/services/interface", "src/common"]  # what it loads (JOB-03)
DRIVER_FROM = ["src/interfaces", "src/services/interface", "src/common"]  # what a driver's process loads beside its own directory (INST-152)
SWEEP_TIMER = "claude-sandbox-sweep-runs.timer"      # SVC-63
SWEEP_SERVICE = "claude-sandbox-sweep-runs.service"


def own_file(path: Path, data: bytes) -> None:
    """`path` a file of the user's alone (0600) that holds `data`, replacing what is there in one step, a link never followed."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def holds(path: Path, data: bytes) -> bool:
    """Whether `path` is a file of the user's alone that holds `data`."""
    try:
        st = path.lstat()
        return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077 and path.read_bytes() == data
    except OSError:
        return False


def printable(text) -> str:
    """`text` on one line, without what a terminal takes as a command: a session's title comes from its agent."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def flag_env(flag: str) -> str:
    return "DRIVER_FLAG_" + flag[2:].upper().replace("-", "_")


class Install:
    def __init__(self, root: Path, drivers: list[Driver], a: Args):
        self.root, self.args = root, a
        self.drivers = [d for d in drivers if d.manifest and d.name not in a.skip]
        home = Path(os.environ["HOME"])
        self.bin = home / ".local/bin"
        self.key = home / ".local/state/claude-sandbox/service.key"
        self.python = root / ".venv/bin/python"  # the checkout's own, whose TLS a call of a service needs (SVC-86)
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
            self.program(STACK, "check")  # before anything is changed that needs root's part (STK-09, STK-15)
        self.hooks()
        if self.args.launchers:
            self.launchers()
        self.services()
        services = self.service_manifests()
        if systemd and services:
            self.stack(services)
        self.executor_unit(systemd, services)
        self.sweep_timer(systemd)
        if systemd and services:
            step("The sandbox's services answer")
            self.program(ANSWERING, python=self.python)
            self.renewed()

    # --- the sandbox's services (src/services/<name>/service.json) ---------------------------------

    def systemd(self) -> bool:
        """Whether systemd runs here, for this user (SVC-05: a container, WSL without it, does not)."""
        return self.has_systemctl and (self.systemd_runs or systemctl("--user", "show-environment"))

    def service_key(self):
        """SVC-29: the user's service key, 32 random bytes for the user alone, where it is missing;
        one that is there kept as it is. SEC-99: the driver's and the user's executor's tokens beside it."""
        key, state = self.key, self.key.parent
        wrote = []
        if not (key.exists() or key.is_symlink()):
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            own_file(key, secrets.token_bytes(32))
            wrote.append(key)
        try:
            data = key.read_bytes()
        except OSError as e:  # the services say what is wrong with it (SVC-30)
            host.warn(COMPONENT, f"{key} cannot be read ({e.strerror}): no token is written, and no service will start")
            return
        for identity in ("driver", "executor"):
            file = state / f"{identity}.token"
            token = f"{identity}.{hmac.new(data, identity.encode(), hashlib.sha256).hexdigest()}".encode()
            if not holds(file, token):
                own_file(file, token)
                wrote.append(file)
        if wrote:
            step("The services' key and tokens")
            for file in wrote:
                ok(str(file))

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

    def program(self, path: str, *args, python=sys.executable, stdout=None) -> str | None:
        """A program of this checkout's run to its end, on this process's own output, or with what it prints as the result (`stdout` a PIPE);
        one that fails has said why, and ends this."""
        sys.stdout.flush()
        done = subprocess.run([str(python), "-I", str(self.root / path), *args, str(self.root)], stdin=subprocess.DEVNULL, stdout=stdout, text=True)
        if done.returncode:
            raise Stopped(done.returncode)
        return done.stdout

    def stack(self, services: list[tuple[str, dict]]) -> None:
        """STK-05, STK-06, STK-12: the host image, then the services' containers, in place of the user units of an earlier version,
        which have their ports; those serve until the image is there and the sessions they have are ended."""
        step("The sandbox's services (containers)")
        self.program(STACK, "build")
        ended = self.end_sessions()
        try:
            for _, data in services:
                self.unregister(service_unit(data["name"]))
            self.program(STACK, "up")
        finally:  # also where the stack does not come up: the next install finds none of them running
            if ended:
                say("  Each session that ended can be resumed, with its conversation:")
            for s in ended:
                say("    " + "  ".join(printable(s[key]) for key in ("id", "project", "title") if s[key]))

    def end_sessions(self) -> list[dict]:
        """STK-19, STK-20: the sessions of a sandbox service that is a user unit still, none of which can move into the stack: ended, as a driver's stop
        does, while every service is there for their exit hooks to ask. Which they were ([]: none ran, or the service does not answer)."""
        file = self.units / service_unit("sandbox")
        if not (file.exists() or file.is_symlink()):
            return []
        running = json.loads(self.program(ENDING, "running", python=self.python, stdout=subprocess.PIPE))
        if running is None:
            return []
        if running:
            say(f"  This update ends {len(running)} running session{'s' if len(running) > 1 else ''}: what their agents have not pushed from /workspace is lost")
        self.program(ENDING, "stop", *(s["id"] for s in running), python=self.python)  # with none to stop too: a run may be ending still
        return running

    def unregister(self, unit: str) -> None:
        """A user unit of an earlier version's stopped, disabled and removed."""
        file = self.units / unit
        if not (file.exists() or file.is_symlink()):
            return
        systemctl("--user", "disable", "--now", unit)
        for left in (file, *self.units.glob(f"*.wants/{unit}")):
            left.unlink(missing_ok=True)
        shutil.rmtree(self.units / f"{unit}.d", ignore_errors=True)
        systemctl("--user", "daemon-reload")
        systemctl("--user", "reset-failed", unit)
        ok(f"{unit} (removed: the service runs in a container now)")

    def service_manifests(self) -> list[tuple[str, dict]]:
        """Each service (SVC-02): (its folder's name, its service.json)."""
        found = []
        for file in sorted((self.root / "src/services").glob("*/service.json")):
            try:
                data = json.loads(file.read_text())
            except (OSError, ValueError) as e:
                raise Refused(f"{file}: not JSON ({e})") from None
            path = str(file.relative_to(self.root))
            # `port`: where it is, on loopback, unless CLAUDE_SANDBOX_SERVICES says otherwise (SVC-73).
            # `runtime`, `storage`: whether its daemon loads that port.
            _keys(path, "the manifest", data, {"name", "description", "command", "port", "runtime", "storage"},
                  ("name", "description", "command", "port"))
            if isinstance(data["port"], bool) or not isinstance(data["port"], int) or not 1024 <= data["port"] <= 32767:
                raise Refused(f"{path}: port is a number from 1024 to 32767, not {json.dumps(data['port'])}")
            for key in ("runtime", "storage"):
                if key in data and not isinstance(data[key], bool):
                    raise Refused(f"{path}: {key} is true or false, not {json.dumps(data[key])}")
            _match(path, "name", data["name"], SERVICE, "a service's name")
            _text(path, "description", data["description"])
            _command(path, "command", data["command"])
            found.append((file.parent.name, data))
        return found

    def executor_unit(self, systemd: bool, services: list[tuple[str, dict]]):
        """JOB-03: the unit of the user's job executor, a user unit of this checkout, enabled and started, after the drivers';
        restarted where it runs and its files or the service key changed. SVC-05: none without systemd."""
        if not services:
            return
        step("The user's job executor (systemd)")
        name = EXECUTOR["name"]
        if not systemd:
            host.warn(COMPONENT, "no systemd here: the sandbox's services need systemd (a user manager for you), and no run will start "
                 f"without them: {', '.join(d['name'] for _, d in services)}, and the job executor {name}.")
            return
        file = self.units / name
        was = file.is_file() and systemctl("--user", "is-active", "--quiet", name)
        changed = write(file, user_unit(EXECUTOR, str(self.root / EXECUTOR_COMMAND), os.environ.get("PATH", "")))
        if changed:
            systemctl("--user", "daemon-reload")
        if changed or not was:
            if not systemctl("--user", "enable", "--now", name):
                raise Refused(f"{name} did not start: see journalctl --user -u {name}")
        if changed and was:  # another command than the one it runs (another checkout's, INST-70)
            restart(name)
        elif not changed and ((new := was and self.rekeyed(name)) or self.updated(name, EXECUTOR_FROM)):
            restart(name)
            ok(f"{name} (restarted: {'the services have a new key' if new else 'its files changed since it started'})")
            return
        ok(f"{name} (user service)")

    def sweep_timer(self, systemd: bool):
        """SVC-63: the hourly timer of the sweep of kept runs (this checkout's run.sh --sweep-runs) and its
        service, the timer enabled and started; SVC-64: none without systemd, saying how to sweep by hand."""
        step("The sweep of kept runs (systemd timer)")
        if not systemd:
            host.warn(COMPONENT, f"no systemd here: {SWEEP_TIMER} not registered; runs kept after their last session was"
                                 f" deleted are deleted for good only by {self.root}/run.sh --sweep-runs, run by hand.")
            return
        service = (f"[Unit]\nDescription=claude-sandbox: delete for good the kept runs nothing keeps any more\n\n"
                   f"[Service]\nType=oneshot\n{exec_start(str(self.root / 'run.sh'), ['--sweep-runs'])}\n"
                   f"{environment('PATH', os.environ.get('PATH', ''))}\n")
        timer = (f"[Unit]\nDescription=claude-sandbox: the sweep of kept runs, hourly\n\n"
                 f"[Timer]\nOnCalendar=hourly\nPersistent=true\nUnit={SWEEP_SERVICE}\n\n"
                 "[Install]\nWantedBy=timers.target\n")
        changed = write(self.units / SWEEP_SERVICE, service)
        changed = write(self.units / SWEEP_TIMER, timer) or changed
        if changed:
            systemctl("--user", "daemon-reload")
        if changed or not systemctl("--user", "is-active", "--quiet", SWEEP_TIMER):
            if not systemctl("--user", "enable", "--now", SWEEP_TIMER):
                raise Refused(f"{SWEEP_TIMER} did not start: see journalctl --user -u {SWEEP_TIMER}")
        ok(f"{SWEEP_TIMER} (hourly: {self.root}/run.sh --sweep-runs)")

    def renewed(self):
        """INST-152: a driver whose code changed since its unit started asks the services with that of before: restarted, now that they answer."""
        for d in self.drivers:
            for u in d.get("units"):
                if self.updated(u["name"], [f"drivers/{d.name}", *DRIVER_FROM]):
                    if restart(u["name"]):
                        ok(f"{u['name']} (restarted: its files changed since it started)")
                    elif not inside(u["name"]):
                        host.warn(COMPONENT, f"{u['name']} did not start again with its new code: see journalctl --user -u {u['name']}")

    def rekeyed(self, unit: str) -> bool:
        """Whether the service key was put there since the unit's daemon started, whose token is of the one before (JOB-03): by this
        install or by one that was stopped before it came this far."""
        started = unit_started(unit)
        try:
            return started is not None and self.key.stat().st_ctime > started
        except OSError:
            return False  # the services say what is wrong with it (SVC-30)

    def updated(self, unit: str, loads: list[str]) -> bool:
        """JOB-03, INST-152: whether the unit's daemon runs and a file of the folders `loads`, which it has its code from,
        changed since it started."""
        started = unit_started(unit)
        if started is None:
            return False
        newest = 0.0
        for folder in (self.root / f for f in loads):
            for f in folder.rglob("*"):
                if f.is_file() and not {"__pycache__", "tests"} & set(f.relative_to(self.root).parts):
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
                host.warn(COMPONENT, f"{hook}: {e.strerror or e}")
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
            host.warn(COMPONENT, f'{self.bin} is not on your PATH: add it (export PATH="$HOME/.local/bin:$PATH") to use them.')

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
        """One unit, as a user unit of this checkout (INST-68..75)."""
        name, command = u["name"], self.command(d, u["command"])
        file = self.units / name
        start = exec_start(command)
        if not self.has_systemctl:
            host.warn(COMPONENT, f"no systemd here: {name} not registered; start {command} yourself.")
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
            host.warn(COMPONENT, f"no systemd running: {name} not registered; start {command} yourself.")
        else:
            host.warn(COMPONENT, f"no systemd user session: {name} not registered; start {command} yourself.")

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
        """A flag's arguments to its unit's command, in a drop-in of this run's (INST-29): a user unit's alone."""
        u = d.unit(f["unitArgs"]["unit"])
        name, file = u["name"], self.units / u["name"]
        if not file.is_file():
            host.warn(COMPONENT, f"{f['name']} not applied: {name} is no user unit here.")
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


def main(argv: list[str]) -> int:
    global COMPONENT
    if len(argv) < 2:
        say(__doc__, file=sys.stderr)
        return 2
    op, root = argv[0], Path(argv[1])
    COMPONENT = "install-host.sh" if op == "check" else "install.sh"  # check: install-host.sh's
    try:
        drivers = load(root)
        if op == "args":
            a = parse(drivers, argv[2:])
            for line in a.ignored:
                host.warn(COMPONENT, line)
            sys.stdout.write(assignments(a))
        elif op == "help":
            sys.stdout.write(flags_help(drivers))
        elif op == "install":
            Install(root, drivers, parse(drivers, argv[2:])).run()
        elif op == "check":  # load() has checked them
            pass
        else:
            say(__doc__, file=sys.stderr)
            return 2
    except Usage as e:
        say(str(e), file=sys.stderr)
        return 2
    except Refused as e:
        return host.refuse(Die(str(e)), COMPONENT)
    except Stopped:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
