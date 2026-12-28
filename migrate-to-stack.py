#!/usr/bin/python3 -I
"""Moves this machine's claude-sandbox over to the services' stack, once.

    from  the default branch's version of before the stack (its commit 4aba9d06): its services and drivers are systemd user units of one user's, and
          what they keep lies in that user's home
    to    the version of this checkout, whose services and runs are containers and keep it, and what the user enters, in a Docker volume (stages 4 to 6
          of the restructuring)

    sudo ./migrate-to-stack.py --user NAME    # this, once
    sudo ./install-host.sh --user NAME        # and then a fresh installation
    ./install.sh

It ends every running session, in order, their exit hooks included: what an agent has not pushed from its /workspace is lost, and each session can
be resumed with its conversation afterwards. Then it copies what the sandbox kept into the volume claude-sandbox-<NAME's uid>: the sessions, the runs'
records, the agents' home copies, the plugins' and the projects' data, but no key and no token of its own; and out of the settings directory this
machine's settings, the roles, the project groups, the projects and the authentications with their files, but no agent's login: it says which agents are
to be signed in to again, and what else it left out. Where that fails, the version before runs on. Then it
removes what that had set up: NAME's systemd user units, the command claude-sandbox-web, the services' environment file, their key with the tokens made
from it, and root's Docker broker. What else lies in the directories in the home stays as it is; it names them, and the command that removes them. It asks nothing. Cut short, it is run again and does the
rest; where nothing of the version before is there, it changes nothing.

Where XDG_DATA_HOME was set, the projects' data lies below that, claude-sandbox/data: move it to ~/.local/share/claude-sandbox/data first.

It needs the system's python3, systemd and Docker Engine 28.0 or later, which it looks at before it changes anything, and nothing else of the checkout. What it does in NAME's home and systemd session it does as NAME,
but for reading what it copies: a container may have written it as another user. No symbolic link is followed there, on the way to it nor in it.
Once every machine is moved over it is deleted, with its tests and the two refusals that name it in install-host.sh and install.sh.
"""
from __future__ import annotations

import argparse
import base64
import errno
import ipaddress
import json
import os
import pwd
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SANDBOX = "claude-sandbox-sandbox.service"  # what tells an installation of the version before (install.sh stops at it): removed last
SERVICES = [f"claude-sandbox-{name}.service" for name in ("agent", "credentials", "credproxy", "plugin-data", "poll")]
WEB = "claude-sandbox-web.service"
STARTERS = [WEB, "claude-sandbox-orchestrator.service", "claude-sandbox-sweep-runs.timer", "claude-sandbox-sweep-runs.service"]  # what starts sessions
UNITS = [*STARTERS, *SERVICES, SANDBOX]
SESSIONS = ".local/state/claude-sandbox/sessions"  # the sandbox service's directory, in the home
LAUNCHER = ".local/bin/claude-sandbox-web"
ENVIRONMENT = ".config/claude-sandbox/environment"

BROKER = Path("/usr/local/lib/claude-sandbox")  # root's copy of the Docker broker
BROKER_UNITS = ["claude-sandbox-broker.socket", "claude-sandbox-broker.service"]
SYSTEM_UNITS = Path("/etc/systemd/system")
BROKER_SOCKET = Path("/run/claude-sandbox/broker.sock")
OWNER = "claude-sandbox.owner"  # the label of each container the broker started: its user's uid; and of the stack's volume

STATE, SHARE, MIRRORS = ".local/state/claude-sandbox", ".local/share/claude-sandbox", ".agent-workspaces"  # what the version before kept, in the home
KEYS = [f"{STATE}/{name}" for name in ("service.key", "driver.token", "executor.token")]  # the services' key, and the tokens made from it: the new version makes its own, elsewhere
OPEN = r"(run\.json|\.run\.json\..*)"  # a service's record of an open run, which has its environment and so its secrets; and one that was being written
# What is copied: where it is in the home, where in the volume, and what of it is left out, by its path in there: what the services had there of
# themselves and of runs that were open, all of which the new ones make anew.
COPIED = [
    (f"{STATE}/sessions", "state/sessions", re.compile(r"runs|daemon\.sock|[^/]+/sock")),
    (f"{STATE}/runs", "state/runs", None),
    (f"{STATE}/agent/homes", "state/agent/homes", None),
    (f"{STATE}/agent/runs", "state/agent/runs", re.compile(rf"[^/]+/{OPEN}")),
    (f"{STATE}/plugin-data", "state/plugin-data", re.compile(rf"daemon\.sock|runs/[^/]+/{OPEN}")),
    (f"{SHARE}/data", "data/data", None),
]
MARK = ".migrating"  # in the volume, from before the copy until all else is done: what is in there is this script's own, to be copied anew. It holds the settings directory's path
SETTINGS = ".config/claude-sandbox"  # in the home: what the user had entered, where the environment file names no other directory
MOST = 640 << 10  # bytes that one thing the user entered may hold in this version
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")  # a project group's, a role's, and an authentication's that has files
LONGEST = 120  # bytes of a project's name
GOOGLE = "gcp-service-account"
FILES = {"github-app": "privateKeyFile", GOOGLE: "credentialFile"}  # the file that an authentication of the type has, in auth-files/<its name>/, without `File`
SIGNED_IN = ("claude", "copilot")  # the agents that have a login
PEM = re.compile(rb"-----BEGIN ([A-Z0-9 ]+)-----")
PIECE = 32 << 20  # bytes of a file copied at once
TELL = 10.0  # seconds between two words on how far the copy is

WITHIN = 120.0  # seconds the sessions have to end
AGAIN = 0.5  # seconds between two looks at whether something has ended
ANSWER = 10.0  # seconds an answer of the sandbox service may take
GONE = 60.0  # seconds a container has to be gone once Docker was told to remove it
ENGINE = 28  # Docker's oldest major version that the new version's installers take
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"  # directories of root's alone


class Stop(Exception):
    """Why the migration cannot go on."""


def say(text: str) -> None:
    print(text, flush=True)


def warn(text: str) -> None:
    print(f"⚠️  migrate-to-stack.py: {text}", file=sys.stderr, flush=True)


def printable(text) -> str:
    """`text` on one line, without what a terminal takes as a command: a session's title comes from its agent."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def own_environment() -> None:
    """Nothing left of the caller's environment: what root runs is not found through a PATH of the user's, nor led to another Docker."""
    os.environ.clear()
    os.environ.update(PATH=PATH, HOME="/root", LANG="C.UTF-8")


def command(*argv: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    except OSError as e:
        raise Stop(f"{argv[0]} cannot be run: {e.strerror or e}") from None


def size(count: int) -> str:
    """So many bytes, as somebody reads it."""
    for unit in ("bytes", "kB", "MB", "GB"):
        if count < 1000:
            return f"{count:.0f} {unit}" if unit == "bytes" else f"{count:.1f} {unit}"
        count /= 1000
    return f"{count:.1f} TB"


def still_running(units: list[str], *scope: str) -> list[str]:
    """Those of the units that systemd does not say have ended."""
    done = command("systemctl", *scope, "is-active", *units)
    states = done.stdout.split()
    if len(states) != len(units):
        raise Stop(f"systemd does not say what runs: {printable(done.stderr).strip()}")
    return [unit for unit, state in zip(units, states) if state not in ("inactive", "failed", "unknown")]


# --- what is done as NAME: in the home, NAME's systemd session and the old sandbox service (each in a process of its own, Migration.as_user) ---


def units_folder(home: Path) -> Path:
    """Where the user's systemd has the units install.sh wrote."""
    for line in command("systemctl", "--user", "show-environment").stdout.splitlines():
        name, _, value = line.partition("=")
        if name == "XDG_CONFIG_HOME" and value:
            return Path(value) / "systemd/user"
    return home / ".config/systemd/user"


def look(home: Path) -> dict:
    """The units of the version before that are there, those that run, and the address the web UI was given."""
    folder = units_folder(home)
    there = [name for name in UNITS if os.path.lexists(folder / name)]
    return {"units": there, "ran": still_running(there, "--user") if there and user_systemd() else [], "bind": web_address(folder), "settings": settings_named(home)}


def user_systemd() -> bool:
    """Whether NAME's systemd runs; where it does not, nothing of NAME's units does."""
    return Path(os.environ["XDG_RUNTIME_DIR"], "systemd").is_dir()


def web_address(folder: Path) -> str | None:
    """The HOST of `--bind HOST`, which install.sh had put into a drop-in of the web UI's unit."""
    found = None
    for file in (folder / WEB, *sorted((folder / f"{WEB}.d").glob("*.conf"))):
        with suppress(OSError, ValueError):
            for line in file.read_text().splitlines():
                if line.startswith("ExecStart=") and line != "ExecStart=":
                    words = [w.replace("%%", "%").replace("$$", "$") for w in shlex.split(line.partition("=")[2])]
                    found = words[words.index("--bind") + 1] if "--bind" in words[:-1] else None
    return found


def stop_user_units(names: list[str], home: Path | None = None) -> None:
    """These user units stopped, and then, with the `home` of the services among them, every process of a session or of a job that these had started
    beside themselves, which they do until they have stopped."""
    if not user_systemd():
        return
    if names:
        command("systemctl", "--user", "stop", *names)
        if left := still_running(names, "--user"):
            raise Stop(f"{', '.join(left)} did not stop: see journalctl --user")
    if home is not None:
        stop_user_units(scopes_left(home))


def scopes_left(home: Path) -> list[str]:
    """The scopes of the services' jobs and of the sessions' holders. A holder waits in its own until the service has heard of its end, which it no
    longer can; systemd describes that scope by its command line, `<python> <checkout>/src/…/holder.py <the session's directory> …`, a word with a
    space in quotes or, an older one, as it is."""
    holder = re.compile(rf'run-\S+\.scope +\S+ +\S+ +\S+ +(\[systemd-run\] )?"?/[^"]*?python[0-9.]*"? "?/[^"]*/src/services/sandbox/host/holder\.py"? "?{re.escape(str(home / SESSIONS))}/')
    listed = command("systemctl", "--user", "list-units", "--type=scope", "--plain", "--no-legend", "--no-pager", "--full").stdout.splitlines()
    return [line.split()[0] for line in listed if line.startswith("claude-sandbox-job-") or holder.match(line)]


def start_user_units(names: list[str]) -> list[str]:
    """These units started again: those that do not run then."""
    command("systemctl", "--user", "reset-failed", *names)
    command("systemctl", "--user", "start", *names)
    ended = set(names) - set(still_running(names, "--user"))
    return [name for name in names if name in ended]


def remove_user_units(home: Path, names: list[str]) -> list[str]:
    """These units, which have stopped, disabled and removed with their drop-ins, the unit's own file last."""
    if not names:  # `reset-failed` without one is for every unit of NAME's
        return []
    folder, removed = units_folder(home), []
    for name in names:
        file, dropins = folder / name, folder / f"{name}.d"
        if dropins.is_symlink():
            dropins.unlink()
        elif dropins.exists():
            shutil.rmtree(dropins)
        for link in folder.glob(f"*.wants/{name}"):
            link.unlink()
        if os.path.lexists(file):
            file.unlink()
            removed.append(name)
    command("systemctl", "--user", "daemon-reload")
    command("systemctl", "--user", "reset-failed", *names)
    return removed


def remove_files(home: Path) -> list[str]:
    """The command that started the web UI's server, where it is install.sh's link into a checkout, the services' environment file, their key and the tokens."""
    launcher = home / LAUNCHER
    gone = [launcher] if launcher.is_symlink() and os.readlink(launcher).endswith("/drivers/web/serve.sh") else []
    gone += [home / file for file in (ENVIRONMENT, *KEYS) if os.path.lexists(home / file)]
    for file in gone:
        file.unlink()
    return [str(file) for file in gone]


def ask(home: Path, op: str, **args):
    """What the old sandbox service answers: version 1 of the wire, on its unix socket, the driver's request, which has no token."""
    try:
        folder = os.open(home / SESSIONS, os.O_PATH | os.O_DIRECTORY)
        try:
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(ANSWER)
                conn.connect(f"/proc/self/fd/{folder}/daemon.sock")  # an address has room for 107 bytes
                with conn.makefile("rwb") as lines:
                    for name, given in (("hello", {}), (op, args)):  # hello first, on each connection
                        lines.write(json.dumps({"v": 1, "op": name, "args": given}).encode() + b"\n")
                        lines.flush()
                        said = json.loads(lines.readline())
                        if not isinstance(said, dict) or "ok" not in said:
                            raise Stop(f"its answer to {name} is {printable(said)[:200]}")
                    return said["ok"]
        finally:
            os.close(folder)
    except OSError as e:
        raise Stop(f"it does not answer on its socket: {e.strerror or e}") from None
    except ValueError:
        raise Stop("its answer is not JSON") from None


def running(home: Path) -> list[dict]:
    """The sessions that run: of each its id, its project (`@` and its project group where it has none, or its directory) and its title."""
    def project(meta: dict) -> str:
        return meta.get("project") or (f"@{meta['group']}" if meta.get("group") else meta.get("cwd") or "")
    return [{"id": s["id"], "project": project(s.get("meta") or {}), "title": s.get("title") or ""} for s in ask(home, "list") if s["exit"] is None]


def end_all(home: Path, within: float) -> dict:
    """Every session stopped, each once and none waiting for another: which they were, and whether all was over in that time. It is over once none runs
    and no run is open or ending: a run's record goes last, after its exit hooks."""
    ended: dict[str, dict] = {}

    def stop(sid: str) -> None:
        with suppress(Stop):  # it has ended by itself; where it has not, it is among those that run still
            ask(home, "stop", id=sid)
    until = time.monotonic() + within
    while time.monotonic() < until:
        with suppress(Stop):  # it is away: systemd starts one again that crashed
            there = running(home)
            for s in there:
                if s["id"] not in ended:
                    ended[s["id"]] = s
                    threading.Thread(target=stop, args=(s["id"],), daemon=True).start()
            if not there and not any((home / SESSIONS / "runs").glob("*/run.json")):
                return {"sessions": list(ended.values()), "over": True}
        time.sleep(AGAIN)
    return {"sessions": list(ended.values()), "over": False}


# --- what the user had entered ---------------------------------------------------------------------------------------------------------------


def settings_named(home: Path) -> str | None:
    """The settings directory that the services' environment file names, "" where it names none; None where there is no such file."""
    if (found := content(home, home / ENVIRONMENT)) is None:
        return None
    named = [value for name, _, value in (line.partition("=") for line in os.fsdecode(found[0]).split("\n")) if name == "SANDBOX_SETTINGS_DIR"]
    return named[-1] if named else ""


def directory(home: Path, path: Path) -> int | None:
    """opened(), of any directory of the host's: outside the home each on the way from the root."""
    return opened(home, str(path.relative_to(home))) if path.is_relative_to(home) else opened(Path("/"), str(path.relative_to("/")))


def content(home: Path, file: Path) -> tuple[bytes, float] | None:
    """What a file holds that the user, or the web UI for them, had written, and since when; None where there is none. Stop, naming it and saying nothing of what it holds, where this
    cannot take it over."""
    if (folder := directory(home, file.parent)) is None:
        return None
    where = printable(file)
    try:
        fd = os.open(file.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Stop(f"{where} is a symbolic link: this follows none. Put the file itself there" if e.errno == errno.ELOOP else f"{where} cannot be read: {e.strerror}") from None
    finally:
        os.close(folder)
    try:
        its = os.fstat(fd)
        if not stat.S_ISREG(its.st_mode):
            raise Stop(f"{where} cannot be read: it is no file")
        with open(fd, "rb", closefd=False) as f:
            data = f.read(MOST + 1)
    finally:
        os.close(fd)
    if len(data) > MOST:
        raise Stop(f"{where} holds more than {MOST >> 10} KiB, the most that this version keeps of one thing")
    return data, its.st_mtime


def parsed(data: bytes):
    """ValueError where it is no JSON."""
    def refused(name):
        raise ValueError(name)  # NaN and the like, which JSON does not have
    try:
        return json.loads(data, parse_constant=refused)
    except RecursionError:
        raise ValueError from None


def objects(home: Path, file: Path, each: str = "") -> dict | None:
    """The JSON object that the file holds, with `each` (what one is) one of objects; None where there is no file."""
    if (found := content(home, file)) is None:
        return None
    try:
        value = parsed(found[0])
    except ValueError:
        raise Stop(f"{printable(file)} is not JSON") from None
    if not isinstance(value, dict):
        raise Stop(f"{printable(file)} is not a JSON object")
    if each and (wrong := [name for name, one in value.items() if not isinstance(one, dict)]):
        raise Stop(f"{printable(file)}: the {each} {printable(wrong[0])} is not a JSON object")
    return value


def entered(home: Path, folder: str) -> dict:
    """What the user had entered, by the names that the version before went by: `held` {the new version's name of it: what it holds}, `entries` the authentications (None: none were),
    `files` {entry: {field: [the file in base64, since when]}}."""
    top, held = Path(folder), {}
    for name, file, each in (("system", "settings.json", ""), ("roles", "roles.json", "role")):
        if (value := objects(home, top / file, each)) is not None:
            held[name] = value
    groups = held.get("system", {}).get("groups")
    for group in groups if isinstance(groups, list) else ():
        if isinstance(group, str) and NAME.fullmatch(group) and (value := objects(home, top / f"groups/{group}.json")) is not None:
            held[f"group:{group}"] = value
    for project in projects(home, top / "projects"):
        if (value := objects(home, top / f"projects/{project}.json")) is not None:
            if not project.isprintable() or len(os.fsencode(project)) > LONGEST:
                raise Stop(f"{printable(top / 'projects' / project)}.json: {printable(project)} is no name of a project in this version, which takes {LONGEST} bytes at most that can be printed. Give the file another")
            held[f"project:{project}"] = value
    entries, files = objects(home, top / "auth.json", "authentication"), {}
    for name, entry in (entries or {}).items():
        field = FILES.get(entry["type"]) if isinstance(entry.get("type"), str) else None
        if field and NAME.fullmatch(name) and (found := content(home, top / "auth-files" / name / field.removesuffix("File"))) is not None:
            if ".." in name or len(name) > 200:
                raise Stop(f"{printable(top / 'auth-files' / name)}: an authentication of that name has no file in this version: it holds '..' or more than 200 characters. Rename it")
            files[name] = {field: [base64.b64encode(found[0]).decode(), found[1]]}
    return {"held": held, "entries": entries, "files": files}


def projects(home: Path, folder: Path) -> list[str]:
    """The names of the projects: of each <name>.json there, as the version before took them."""
    if (fd := directory(home, folder)) is None:
        return []
    try:
        with os.scandir(fd) as there:
            return sorted(e.name.removesuffix(".json") for e in there if e.name.endswith(".json") and not e.name.startswith(".") and not e.is_dir(follow_symlinks=False))
    except OSError as e:
        raise Stop(f"{printable(folder)} cannot be read: {e.strerror}") from None
    finally:
        os.close(fd)


def key_of(name: str) -> str:
    """The key of the sandbox service's record of what is named so (its settings.py): a name that no key can hold is in it in base64."""
    sort, colon, own = name.partition(":")
    if not colon or NAME.fullmatch(own) and ".." not in own and len(own) <= 150:
        return name.replace(":", "/")
    encoded = base64.urlsafe_b64encode(own.encode("utf-8", "surrogatepass")).decode().rstrip("=")
    return f"{sort}-b64/{encoded}"


def section(value, *names) -> dict:
    """The object at `names` in it; {} where there is none."""
    for name in names:
        value = value.get(name) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def left_out(held: dict) -> list[str]:
    """What the new version has no setting for, taken out of `held`: each key, and where it stood."""
    found = []

    def out(its: dict, key: str, where: str) -> None:
        if key in its:
            del its[key]
            found.append(f"{key} of {where}")
    system = held.get("system", {})
    for agent in section(system, "agents"):
        for key in ("homeMount", "homeDir"):
            out(section(system, "agents", agent), key, f"the agent {agent}, in settings.json")
    out(section(system, "plugins", "ca-certs"), "dir", "the plugin ca-certs, in settings.json")
    for role, its in held.get("roles", {}).items():
        for group in section(its, "groupSettings"):
            for agent in section(its, "groupSettings", group, "agents"):
                out(section(its, "groupSettings", group, "agents", agent, "mcp"), "servers", f"the role {role}'s mcp for the agent {agent} and the project group {group}, in roles.json")
    return found


def logins(held: dict) -> list[str]:
    """The agents whose login in the home the runs used: with a profile that names no token, or for the connectors of a role's."""
    system, found = held.get("system", {}), set()
    for name, group in held.items():
        if not name.startswith("group:"):
            continue
        agent = group.get("agent") or "claude"
        profiles = section(system, "agents", agent).get("profiles") if isinstance(agent, str) else None
        its = next((p for p in profiles if isinstance(p, dict) and p.get("name") == group.get("agentProfile")), {}) if isinstance(profiles, list) else {}
        connectors = [role for role in held.get("roles", {}).values() if section(role, "groupSettings", name.removeprefix("group:"), "agents", agent, "mcp").get("connectors")]
        if agent in SIGNED_IN and (connectors or not its.get("auth")):
            found.add(agent)
    return sorted(found)


def on_loopback(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host.partition("%")[0])
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))  # 127.1, 0x7f000001
        except (OSError, ValueError, UnicodeError):
            return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def rests_on(found) -> str:
    """What of the host a Google credential rested on, or why the new version takes none such; "" for one that it takes: as its own check has it (settings_job.py)."""
    if not isinstance(found, dict):
        return "a file that is no JSON object"
    kind, source = found.get("type"), found.get("credential_source")
    if kind in ("service_account", "authorized_user"):
        return ""
    if kind != "external_account":
        return f"a credential of the type {str(kind)[:100]}, which this version does not take"
    if not isinstance(source, dict) or not set(source) - {"headers", "format"}:
        return "an external_account that names nothing to take its token from"
    if source.get("file"):
        return f"the file {str(source['file'])[:300]}"
    if source.get("certificate") is not None:
        return f"a certificate of this machine ({section(source, 'certificate').get('certificate_config_location') or 'the default certificate configuration'})"
    if source.get("executable") is not None:
        return f"the program {(str(section(source, 'executable').get('command') or '').split() or ['(none is named)'])[0][:300]}"
    if not isinstance(source.get("url"), str) or set(source) - {"url", "headers", "format"}:
        return f"{', '.join(sorted(set(source) - {'headers', 'format'}))}, not on a url alone"
    if on_loopback(source["url"]):
        parts = urlsplit(source["url"])
        return f"{urlunsplit((parts.scheme, parts.netloc.rpartition('@')[2], parts.path, '', ''))}, an address of this machine's loopback"
    return ""


def kind_of(data: bytes, field: str) -> str:
    """What the web UI says that a file of an authentication is: as the new version has it (settings_job.py)."""
    if field == "credentialFile":
        return {"service_account": "Service-account key", "authorized_user": "User credentials"}.get(parsed(data).get("type"), "Workload identity config")
    if (label := PEM.search(data)) is None:
        return "Not a PEM key"
    kind = " ".join({"RSA": "RSA", "EC": "EC", "DSA": "DSA", "OPENSSH": "OpenSSH"}.get(word, word.lower()) for word in label.group(1).decode().split())
    return kind[:1].upper() + kind[1:]


def as_kept(had: dict) -> tuple[dict[str, bytes], dict]:
    """What the user had entered as the services of the new version keep it, {its file in the volume: what that holds}; and what is to be said of it."""
    held, entries, files = had["held"], had["entries"], had["files"]
    said = {"left out": left_out(held), "logins": logins(held), "no JSON": [], "without": {}, "no account": []}
    kept = {f"state/sessions/settings/{key_of(name).replace('/', '+')}": json.dumps(value).encode() for name, value in held.items()}
    if entries is None:
        return kept, said
    entries, notes = dict(entries), {}
    for name, entry in list(entries.items()):
        rested = "the host's application default credentials" if entry.get("type") == GOOGLE else ""
        for field, (encoded, since) in files.get(name, {}).items():
            data = base64.b64decode(encoded)
            if field == "credentialFile":
                try:
                    rested = rests_on(parsed(data))
                except ValueError:
                    said["no JSON"].append(name)
                    del entries[name]
                    break
            if not rested:
                kept[f"state/credentials/authentication-files/{name}/{field}"] = data
                notes[name] = {field: {"kind": kind_of(data, field), "size": len(data), "modified": int(since)}}
        if name in entries and rested:
            said["without"][name] = rested
        if name in entries and entry.get("type") == GOOGLE and not entry.get("serviceAccount"):
            said["no account"].append(name)
    kept["state/credentials/authentications/authentications"] = json.dumps(entries).encode()
    if notes:
        kept["state/credentials/file-notes/files"] = json.dumps(notes).encode()
    return kept, said


# --- the copy, as root ---------------------------------------------------------------------------------------------------------------------


def opened(home: Path, place: str) -> int | None:
    """The directory `place` of the home, each on the way to it entered from the one above and none through a link; None where there is none."""
    fd, at = os.open(home, os.O_RDONLY | os.O_DIRECTORY), home
    try:
        for name in place.split("/"):
            at = at / name
            inner = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = inner
        return fd
    except FileNotFoundError:
        os.close(fd)
        return None
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Stop(f"{at} is a symbolic link or no directory: this follows none. Put the directory itself there") from None
        raise Stop(f"{at} cannot be read: {e.strerror}") from None


def linked(home: Path, place: str) -> str | None:
    """The first name in the directory `place` of the home that is a symbolic link; None where none is."""
    if (fd := opened(home, place)) is None:
        return None
    try:
        with os.scandir(fd) as there:
            return min((e.name for e in there if e.is_symlink()), default=None)
    finally:
        os.close(fd)


class Copy:
    """What lies in directories of the home, copied to where `add` is told, with owners, modes and times, links as links; or, told no place, only counted.
    `bytes`: what it takes on the disk so far, once for each file, whatever its number of names; `told` is called now and then."""

    def __init__(self, told=lambda: None):
        self.bytes, self.told = 0, told
        self.names: dict[tuple, str | None] = {}  # of a file with several names: the first it has in the copy
        self.at = ""  # what it is at, for whoever says why it stopped

    def add(self, source: int, target: str | None, left_out=None, change=None, under: str = "") -> None:
        """All that is in the directory open as `source`; `target` a directory that is there. `change(path in here, data)` answers a file's data as it is to be."""
        for name in os.listdir(source):
            path, to = f"{under}{name}", None if target is None else f"{target}/{name}"  # an agent may have chosen it: printable() before it is said
            if left_out is not None and left_out.fullmatch(path):
                continue
            self.at = path
            try:
                its = os.stat(name, dir_fd=source, follow_symlinks=False)
                kind = stat.S_IFMT(its.st_mode)
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source) if kind == stat.S_IFDIR or kind == stat.S_IFREG and to is not None else None
            except FileNotFoundError:
                continue  # it went meanwhile
            try:
                if fd is not None and os.fstat(fd)[:3] != its[:3]:  # its mode, inode and device
                    if to is None:
                        continue  # the services run still, and write theirs
                    raise Stop(f"{printable(path)} was replaced as it was looked at")
                self.one(name, source, fd, its, kind, to, left_out, change, path)
            finally:
                if fd is not None:
                    os.close(fd)

    def one(self, name, source, fd, its, kind, to, left_out, change, path) -> None:
        if kind != stat.S_IFDIR and its.st_nlink > 1:
            if (its.st_dev, its.st_ino) in self.names:
                if to is not None:
                    os.link(self.names[its.st_dev, its.st_ino], to, follow_symlinks=False)
                return
            self.names[its.st_dev, its.st_ino] = to
        self.bytes += its.st_blocks * 512
        self.told()
        if kind == stat.S_IFDIR:
            if to is not None:
                os.mkdir(to, 0o700)
            self.add(fd, to, left_out, change, f"{path}/")
        elif to is None:
            return
        elif kind == stat.S_IFREG:
            self.file(fd, to, its.st_size, change and (lambda data: change(path, data)))
        elif kind == stat.S_IFLNK:
            os.symlink(os.readlink(name, dir_fd=source), to)
        elif kind in (stat.S_IFIFO, stat.S_IFSOCK):
            os.mknod(to, kind | 0o600)
        else:
            warn(f"{printable(path)} is a device, which is not copied.")
            return
        if to is not None:
            self.alike(to, its)

    @staticmethod
    def alike(to: str, its: os.stat_result) -> None:
        """The owner, the mode and the times of what it is a copy of; a directory's once all is in it."""
        os.chown(to, its.st_uid, its.st_gid, follow_symlinks=False)
        if not stat.S_ISLNK(its.st_mode):
            os.chmod(to, stat.S_IMODE(its.st_mode))
        os.utime(to, ns=(its.st_atime_ns, its.st_mtime_ns), follow_symlinks=False)

    def file(self, fd: int, to: str, length: int, change) -> None:
        with open(to, "xb", buffering=0, opener=lambda path, flags: os.open(path, flags, 0o600)) as new:
            if change and length:
                with open(fd, "rb", closefd=False) as old:
                    data = memoryview(change(old.read()))
                while data:
                    data = data[new.write(data):]
                return
            at = 0
            while at < length:  # what is a hole in it stays one
                try:
                    at = os.lseek(fd, at, os.SEEK_DATA)
                except OSError as e:
                    if e.errno == errno.ENXIO:
                        break
                    raise
                end = min(os.lseek(fd, at, os.SEEK_HOLE), length)
                os.lseek(new.fileno(), at, os.SEEK_SET)
                while at < end:
                    sent = os.sendfile(new.fileno(), fd, at, min(PIECE, end - at))
                    if not sent:  # it is shorter by now
                        return
                    at += sent
                    self.told()
            new.truncate(length)


def as_now(path: str, data: bytes) -> bytes:
    """A file of a session as the new version writes it. Its record (meta.json): one of before the services named the session's project, role and
    branch itself, and a later one may lack what came after it. What is known of it (state.json): the prompts that a session ended without were
    marked as waiting still. One that is no JSON stays as it is: the new service says so, as the old one did."""
    name = path.partition("/")[2]
    if name not in ("meta.json", "state.json"):
        return data
    try:
        kept = json.loads(data)
        if name == "state.json":
            waiting = [event for event, _ in kept.get("waiting", ())] if kept.get("exit") is not None else []
            late = {event.get("id") for event in waiting}
            events = [e for e in (*kept.get("events", ()), *waiting) if e.get("type") == "user" and e.get("id") in late]
            for event in events:
                event.pop("queued", None)
                event["undelivered"] = True
            return json.dumps(kept).encode() if events else data
        if "meta" in kept:
            now = {"id": "", "ui": "", "run_id": "", "key": "", "started": "", "locks": {}, **kept}
        else:
            theirs = {k: kept.get(k, "") for k in ("project", "kind", "role", "branch")}
            now = {"id": kept.get("id", ""), "ui": "chat", "run_id": kept.get("run_id", ""), "started": kept.get("started", 0),
                   "key": f"{theirs['project']}/{kept.get('run_id', '')}", "meta": theirs, "locks": {}}
        return data if now == kept else json.dumps(now).encode()
    except (ValueError, TypeError, AttributeError):
        return data


# --- the migration -------------------------------------------------------------------------------------------------------------------------


def broker_before() -> bool:
    """Whether root's copy of the broker is the version before's, as install-host.sh tells it too: it has no stack.py, and is none that install-host.sh
    began and is to finish."""
    return (BROKER / "broker.py").exists() and not (BROKER / "stack.py").exists() and not (BROKER / ".unfinished").exists()


def broker_user() -> str | None:
    """Whom the broker's unit was set up for."""
    with suppress(OSError):
        for line in (SYSTEM_UNITS / BROKER_UNITS[1]).read_text().splitlines():
            words = line.split()
            if line.startswith("ExecStart=") and "--user" in words[:-1]:
                return words[words.index("--user") + 1]
    return None


class Migration:
    def __init__(self, user: pwd.struct_passwd):
        self.user, self.home = user, Path(user.pw_dir)
        self.units: list[str] = []  # those of the version before that are there
        self.ran: list[str] = []  # those of them that ran as it began
        self.bind: str | None = None
        self.settings = self.home / SETTINGS  # the directory of what the user had entered
        self.said: dict | None = None  # what is to be said of it (as_kept), once it is in the volume
        self.volume = f"claude-sandbox-{user.pw_uid}"  # the stack's, by the name root's stack.py has for it
        self.kept = 0  # bytes that what is to be copied takes
        self.old = True  # whether the version before runs, or can again: until all is copied
        self.copied = False
        self.answers = False  # whether the old sandbox service says which sessions run
        self.there: list[dict] = []  # the sessions that ran as it began
        self.ended: list[dict] = []
        self.removed: list[str] = []

    def become(self) -> None:
        """This process NAME's, with nothing of root's."""
        os.initgroups(self.user.pw_name, self.user.pw_gid)
        os.setgid(self.user.pw_gid)
        os.setuid(self.user.pw_uid)
        os.environ.clear()
        os.environ.update(HOME=self.user.pw_dir, USER=self.user.pw_name, LOGNAME=self.user.pw_name, PATH=PATH, XDG_RUNTIME_DIR=f"/run/user/{self.user.pw_uid}")
        os.chdir("/")

    def as_user(self, fn, *args):
        """What `fn` answers, run as NAME in a process of its own."""
        out, into = os.pipe()
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if pid == 0:
            try:
                for sig in SIGNALS:
                    if signal.getsignal(sig) is not signal.SIG_IGN:
                        signal.signal(sig, signal.SIG_DFL)
                os.close(out)
                try:
                    self.become()
                    said = {"ok": fn(*args)}
                except Exception as e:  # noqa: BLE001 - whatever it is, the migration says it
                    said = {"error": str(e) if isinstance(e, (Stop, OSError)) else f"{type(e).__name__}: {e}"}
                with os.fdopen(into, "w") as pipe:
                    json.dump(said, pipe)
            finally:
                os._exit(0)
        os.close(into)
        try:
            with os.fdopen(out) as pipe:
                said = json.loads(pipe.read() or '{"error": "it was killed"}')
        except BaseException:  # this migration is cut short: so is that
            os.kill(pid, signal.SIGKILL)
            raise
        finally:
            os.waitpid(pid, 0)
        if "error" in said:
            raise Stop(said["error"])
        return said["ok"]

    def docker(self, *argv: str) -> str:
        done = command("docker", *argv)
        if done.returncode:
            raise Stop(f"docker {argv[0]} {argv[1]}: {printable(done.stderr).strip()}")
        return done.stdout.strip()

    def lies(self) -> Path | None:
        """Where the stack's volume is on this host; None where there is none."""
        if self.volume not in self.docker("volume", "ls", "--quiet").split():
            return None
        return Path(self.docker("volume", "inspect", "--format", "{{.Mountpoint}}", self.volume))

    def counted(self, *places) -> int:
        """The bytes that what lies in these directories of the home takes, (place, what is left out) each."""
        count = Copy()
        for place, left_out in places:
            if (fd := opened(self.home, place)) is not None:
                try:
                    count.add(fd, None, left_out)
                finally:
                    os.close(fd)
        return count.bytes

    def find_settings(self, named: str | None) -> None:
        """The settings directory: the one that the environment file names, `named`; with that file gone, the one that the run which removed it had written down."""
        if named is None and (top := self.lies()) is not None:
            with suppress(OSError):
                named = os.fsdecode((top / MARK).read_bytes())
        self.settings = Path(os.path.normpath(self.home / (named or SETTINGS)))

    def entered(self) -> tuple[dict[str, bytes], dict]:
        """What the user had entered, read as NAME (as_kept)."""
        return as_kept(self.as_user(entered, self.home, str(self.settings)))

    def check_room(self) -> None:
        """Whether the volume is free for the copy, and has room for it."""
        volume, there = self.lies(), 0
        if volume is not None and (held := os.listdir(volume)):
            if MARK not in held:
                raise Stop(f"the Docker volume {self.volume}, into which this copies what the sandbox kept, holds something already. Where that is not needed, remove it: "
                           f"sudo docker volume rm {self.volume}")
            fd = os.open(volume, os.O_RDONLY | os.O_DIRECTORY)
            try:  # of a run that was cut short: it goes before the copy
                done = Copy()
                done.add(fd, None)
                there = done.bytes
            finally:
                os.close(fd)
        if (name := linked(self.home, f"{SHARE}/data")) is not None:  # copied as a link, a project's data would stay behind
            raise Stop(f"{self.home / SHARE / 'data' / printable(name)} is a symbolic link: this follows none, and the data of that project would not be copied. Put the directory itself there")
        self.kept = self.counted(*((place, left_out) for place, _, left_out in COPIED)) + sum(-len(data) // 4096 * -4096 for data in self.entered()[0].values())
        room = os.statvfs(volume or Path(self.docker("info", "--format", "{{.DockerRootDir}}"), "volumes"))
        free = room.f_bavail * room.f_frsize + there
        if free < self.kept:
            raise Stop(f"what is to be copied into a Docker volume takes {size(self.kept)}, and only {size(free)} are free where Docker keeps its volumes: make room there")

    # The steps, in their order (STEPS). Each finds out itself what is left for it to do, so that a run after one that was cut short does the rest.

    def say_what_ends(self) -> None:
        lost = "what their agents have not pushed from /workspace is lost"
        try:
            there = self.as_user(running, self.home)
        except Stop as e:
            say(f"  How many sessions run cannot be told ({e}): this ends every one there is, and {lost}.")
            return
        self.answers, self.there = True, there
        say(f"  This ends {len(there)} running session{'' if len(there) == 1 else 's'}: {lost}.")

    def stop_starters(self) -> None:
        """The drivers and the sweep, so that none starts a session meanwhile."""
        self.as_user(stop_user_units, [name for name in STARTERS if name in self.units])

    def end_sessions(self) -> None:
        """As a driver's stop does, while the other services still answer the exit hooks."""
        if not self.answers:
            return
        self.ended = self.there  # for a run that is cut short meanwhile
        done = self.as_user(end_all, self.home, WITHIN)
        self.ended = done["sessions"]
        if not done["over"]:
            warn(f"not every session has ended within {WITHIN:.0f} s: what is left of them is removed, whether or not their exit hooks are through.")

    def containers(self) -> list[str]:
        done = command("docker", "ps", "--all", "--quiet", "--no-trunc", "--filter", f"label={OWNER}={self.user.pw_uid}")
        if done.returncode:
            raise Stop(f"Docker does not say which containers there are ({printable(done.stderr).strip()}): see systemctl status docker")
        return done.stdout.split()

    def remove_containers(self) -> None:
        """Each container of a run that is left."""
        until = time.monotonic() + GONE
        while there := self.containers():
            done = command("docker", "rm", "--force", "--volumes", *there)
            if not self.containers():
                self.removed.append(f"{len(there)} container{'' if len(there) == 1 else 's'} of runs that had not ended")
                return
            if time.monotonic() > until:  # Docker may be removing one already, and says so as an error
                raise Stop(f"Docker does not remove the containers {' '.join(c[:12] for c in there)}: {printable(done.stderr).strip()}")
            time.sleep(AGAIN)

    def stop_services(self) -> None:
        self.as_user(stop_user_units, [name for name in (*SERVICES, SANDBOX) if name in self.units], self.home)

    def copy(self) -> None:
        """What the sandbox kept, into the stack's volume, anew from nothing."""
        if not self.old:
            return
        self.docker("volume", "create", "--label", f"{OWNER}={self.user.pw_uid}", self.volume)  # as root's stack.py makes it
        top = self.lies()
        os.chmod(top, 0o700)
        (top / MARK).write_bytes(os.fsencode(self.settings))
        self.empty(top)
        say(f"  Copying {size(self.kept)} into the volume {self.volume}.")
        last = time.monotonic()

        def told() -> None:
            nonlocal last
            if time.monotonic() - last > TELL:
                last = time.monotonic()
                say(f"  {size(copy.bytes)} of {size(self.kept)}")
        copy = Copy(told)
        kept, said = self.entered()  # anew: the web UI ran until now
        self.put_there(top, kept)  # first, so that the directories that it shares with the rest have that one's times
        for place, to, left_out in COPIED:
            if (fd := opened(self.home, place)) is None:
                continue
            try:
                self.make(top, to)
                copy.add(fd, str(top / to), left_out, as_now if to == "state/sessions" else None)
                copy.alike(str(top / to), os.fstat(fd))
            except OSError as e:
                raise Stop(f"{self.home / place}/{printable(copy.at)} could not be copied: {e.strerror or e}") from None
            finally:
                os.close(fd)
        os.sync()  # on the disk, before anything of the version before goes
        self.old, self.copied, self.said = False, True, said

    def put_there(self, top: Path, kept: dict[str, bytes]) -> None:
        """What the user had entered, each a file of NAME's alone."""
        for place, data in kept.items():
            try:
                self.make(top, place.rpartition("/")[0])
                with open(top / place, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
                    f.write(data)
                os.chown(top / place, self.user.pw_uid, self.user.pw_gid)
            except OSError as e:
                raise Stop(f"what lay in {self.settings} could not be written to {place}: {e.strerror or e}") from None

    @staticmethod
    def empty(top: Path) -> None:
        for name in os.listdir(top):
            if name != MARK:
                shutil.rmtree(top / name)

    def make(self, top: Path, place: str) -> None:
        """The directories of `place` in the volume, NAME's alone, as root's stack.py makes them."""
        for part in place.split("/"):
            top = top / part
            with suppress(FileExistsError):
                os.mkdir(top, 0o700)
                os.chown(top, self.user.pw_uid, self.user.pw_gid)

    def put_back(self) -> str:
        """The volume emptied, which may have filled the disk, and then the units that this stopped started again, once nothing cuts this short any more:
        what became of it, for whoever reads why this stopped."""
        for sig in SIGNALS:
            signal.signal(sig, signal.SIG_IGN)
        with suppress(Stop, OSError):
            if (top := self.lies()) is not None and (top / MARK).exists():
                self.empty(top)
        left = self.ran
        with suppress(Stop, OSError):
            left = self.as_user(start_user_units, self.ran) if self.ran else []
        if not self.ran:
            return "Nothing of the version before ran as this began"
        if left:
            return f"Of the version before {', '.join(left)} did not start again: see journalctl --user"
        return "The version before runs on, without the sessions that were ended"

    def unmark(self) -> None:
        with suppress(FileNotFoundError):
            if (top := self.lies()) is not None:
                (top / MARK).unlink()

    def remove_units(self) -> None:
        """All but the last two (remove_last_units)."""
        self.removed += self.as_user(remove_user_units, self.home, [name for name in self.units if name not in (WEB, SANDBOX)])

    def remove_files(self) -> None:
        self.removed += self.as_user(remove_files, self.home)

    def remove_broker(self) -> None:
        """Its units, and root's copy of it last, broker.py after all else in there: by that install-host.sh and the next run of this know it."""
        if not broker_before():
            with suppress(OSError):  # empty, as a run that was cut short right before the last line of this left it
                BROKER.rmdir()
            return
        command("systemctl", "disable", "--now", *BROKER_UNITS)
        if left := still_running(BROKER_UNITS):
            raise Stop(f"{', '.join(left)} did not stop: see journalctl -u {left[0]}")
        for file in (*(SYSTEM_UNITS / name for name in BROKER_UNITS), BROKER_SOCKET):
            file.unlink(missing_ok=True)
        command("systemctl", "daemon-reload")
        command("systemctl", "reset-failed", *BROKER_UNITS)
        for left in BROKER.iterdir():
            if left.is_dir() and not left.is_symlink():
                shutil.rmtree(left)
            elif left.name != "broker.py":
                left.unlink()
        (BROKER / "broker.py").unlink()
        BROKER.rmdir()
        self.removed += [*BROKER_UNITS, str(BROKER)]

    def remove_last_units(self) -> None:
        """The web UI's, which has the address that a run after one that was cut short is to say still, and then the sandbox service's, by which
        install.sh and the next run of this know that the migration is not through."""
        self.removed += self.as_user(remove_user_units, self.home, [name for name in (WEB, SANDBOX) if name in self.units])

    def run(self) -> None:
        for title, step in STEPS:
            if title:
                say(f"\n▸ {title}")
            step(self)
        self.report()

    def say_ended(self) -> None:
        if self.ended:
            say("  Ended, and each can be resumed with its conversation once ./install.sh is through:")
        for s in self.ended:
            say("    " + "  ".join(printable(s[key]) for key in ("id", "project", "title") if s[key]))

    def say_left(self) -> None:
        """What stays in the home, which nothing reads any more, and how it is removed."""
        there = [place for place in (STATE, MIRRORS, SHARE) if (self.home / place).is_dir()]
        if not self.copied:
            say(f"  Nothing was copied: {SANDBOX} was not there, so there was no whole installation of the version before.")
            if there:
                say(f"  What lies in {', '.join(str(self.home / place) for place in there)} is there alone, and stays as it is: keep it.")
            return
        if not there:
            return
        say("  Left as they were, and read by nothing any more:")
        for place in there:
            try:
                its = size(self.counted((place, None)))
            except (Stop, OSError) as e:
                its = f"its size cannot be told: {e}"
            say(f"    {self.home / place}  ({its})")
        say(f"  Once you want nothing out of them any more, this removes them: sudo rm -rf {' '.join(shlex.quote(str(self.home / place)) for place in there)}")

    def say_lingering(self) -> None:
        """MIG-15: the version before needed it; NAME may have it for something else."""
        with suppress(Stop):  # no loginctl, no lingering
            if command("loginctl", "show-user", self.user.pw_name, "--property=Linger").stdout.strip() != "Linger=yes":
                return
            say(f"  Lingering is on for {self.user.pw_name}, which the sandbox needs no longer. Where nothing else of yours does, this switches it off: sudo loginctl disable-linger {self.user.pw_name}")

    def report(self) -> None:
        say("\n▸ Done")
        self.say_ended()
        say("  Removed:")
        for what in self.removed:
            say(f"    {what}")
        self.say_left()
        self.say_lingering()
        bind = f" --bind {printable(shlex.quote(self.bind))}" if self.bind else ""
        if bind:
            say(f"  The web UI was reached at {printable(self.bind)}: it is again only where ./install.sh is given{bind}.")
        say(f"  Now, in the checkout: sudo ./install-host.sh --user {self.user.pw_name}\n"
            f"  and then, as {self.user.pw_name}: ./install.sh{bind}")
        self.say_entered()

    def say_entered(self) -> None:
        """MIG-19: what of the settings directory is not in the new version, or needs the user."""
        if self.said is None:
            return
        say("\n▸ What you had entered")
        if there := self.said["left out"]:
            say("  Left out, since this version has no such setting:")
            for one in there:
                say(f"    {printable(one)}")
        if there := self.said["logins"]:
            say(f"  Sign in again on the dashboard, under Agents, once the sandbox runs: the runs used the login in your home, and none is taken over: {', '.join(there)}")
        if there := self.said["no JSON"]:
            say("  Left out, since the credential file is not JSON (what named one of them names none now: enter it again in the web UI's menu General):")
            for name in there:
                say(f"    {printable(name)}: its credential file is not JSON")
        if there := self.said["without"]:
            say("  Without a credential now, which was the host's. In the web UI's menu General register the sandbox with Google, or upload a credential file for each:")
            for name, rested in there.items():
                say(f"    {printable(name)}: it rested on {printable(rested)}")
        if there := self.said["no account"]:
            say("  Without a serviceAccount, which each needs now: name it in the web UI's menu General:")
            for name in there:
                say(f"    {printable(name)}: no serviceAccount")
        if not self.settings.is_dir():
            return
        whole = [self.settings] if not self.home.is_relative_to(self.settings) else [self.settings / name for name in ("settings.json", "roles.json", "auth.json", "auth-files", "groups", "projects")]
        say(f"  Nothing reads {printable(self.settings)} any more. Once you want nothing out of it, this removes it: rm -rf {' '.join(printable(shlex.quote(str(path))) for path in whole)}")


# What the migration does, in this order: the copy once nothing runs any more, and before the first removal.
STEPS = [
    ("The running sessions", Migration.say_what_ends),
    (None, Migration.stop_starters),
    (None, Migration.end_sessions),
    ("What is left running", Migration.remove_containers),
    (None, Migration.stop_services),
    (None, Migration.remove_containers),  # one that was being started as the services stopped
    ("What the sandbox keeps", Migration.copy),
    ("The units, the command, the keys and the Docker broker of the version before", Migration.remove_units),
    (None, Migration.remove_files),
    (None, Migration.remove_broker),
    (None, Migration.remove_last_units),
    (None, Migration.unmark),
]
SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def checked(name: str) -> Migration | None:
    """The migration of NAME's installation, nothing changed yet; None where nothing of the version before is there."""
    if os.geteuid() != 0:
        raise Stop(f"this needs root: sudo ./migrate-to-stack.py --user {shlex.quote(name)}")
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        raise Stop(f"--user {name}: no such user") from None
    if user.pw_uid == 0:
        raise Stop(f"--user {name} is root (uid 0): name the ordinary user who runs the sandboxes")
    broker = broker_before()
    if broker and (whose := broker_user()) not in (None, name):
        raise Stop(f"the Docker broker of the version before is {whose}'s, not {name}'s: run this with --user {whose}")
    m = Migration(user)
    found = m.as_user(look, m.home)
    if not broker and SANDBOX not in found["units"]:  # units of the other names are the new version's
        with suppress(Stop, OSError):  # where Docker is not even there
            m.unmark()  # all that a run that was cut short right before its end left
        return None
    m.units, m.ran, m.bind = found["units"], found["ran"], found["bind"]
    m.containers()  # whether Docker answers
    asked = command("docker", "version", "--format", "{{.Server.Version}}")
    engine = "" if asked.returncode else printable(asked.stdout).strip()
    if not (major := re.match(r"[0-9]+", engine)) or int(major[0]) < ENGINE:  # the installers stop at it, and the version before would be gone by then
        found = f"{engine} is too old" if engine else f"gives no version ({printable(asked.stderr).strip() or 'it says nothing'})"
        raise Stop(f"Docker Engine {found}: the new version needs {ENGINE}.0 or later. Nothing was changed. "
                   "Upgrade it (https://docs.docker.com/engine/install/) and run this again")
    m.old = SANDBOX in m.units  # else what it kept is copied, or was never there
    if m.old:
        m.find_settings(found["settings"])
        m.check_room()
    return m


def cut(*_) -> None:
    raise KeyboardInterrupt


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="migrate-to-stack.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user", metavar="NAME", required=True, help="who runs the sandboxes")
    name = parser.parse_args(argv).user
    own_environment()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, cut)
    m = None
    try:
        m = checked(name)
        if m is None:
            say(f"Nothing of the version before is there for {name}: nothing was changed.")
        else:
            m.run()
        return 0
    except KeyboardInterrupt:
        why = "it was cut short"
    except Exception as e:  # noqa: BLE001 - whatever it is, the version before is to run again
        why = str(e) if isinstance(e, (Stop, OSError)) else f"{type(e).__name__}: {e}"
    if m:
        why = f"{why}. {m.put_back()}. Run it again: it begins anew." if m.old else f"{why}. Run it again: it does what is left."
        m.say_ended()  # the next run finds them ended, and could not name them
    print(f"❌ migrate-to-stack.py: {why}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
