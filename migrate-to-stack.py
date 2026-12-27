#!/usr/bin/python3 -I
"""Moves this machine's claude-sandbox over to the services' stack, once.

    from  the default branch's version of before the stack (its commit 4aba9d06): its services and drivers are systemd user units of one user's
    to    the version of this checkout, whose services and runs are containers (stages 4 and 5 of the restructuring)

    sudo ./migrate-to-stack.py --user NAME    # this, once
    sudo ./install-host.sh --user NAME        # and then a fresh installation
    ./install.sh

It ends every running session, in order, their exit hooks included: what an agent has not pushed from its /workspace is lost, and each session can
be resumed with its conversation afterwards. Then it removes what the version before had set up: NAME's systemd user units, the command
claude-sandbox-web, the services' environment file and root's Docker broker. It asks nothing. Cut short, it is run again and does the rest; where
nothing of the version before is there, it changes nothing.

It needs the system's python3, systemd and Docker, and nothing else of the checkout. What it does in NAME's home and systemd session it does as NAME.
Once every machine is moved over it is deleted, with its tests and the two refusals that name it in install-host.sh and install.sh.
"""
from __future__ import annotations

import argparse
import json
import os
import pwd
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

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
OWNER = "claude-sandbox.owner"  # the label of each container the broker started: its user's uid

WITHIN = 120.0  # seconds the sessions have to end
AGAIN = 0.5  # seconds between two looks at whether something has ended
ANSWER = 10.0  # seconds an answer of the sandbox service may take
GONE = 60.0  # seconds a container has to be gone once Docker was told to remove it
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
    """The units of the version before that are there, and the address the web UI was given."""
    folder = units_folder(home)
    return {"units": [name for name in UNITS if os.path.lexists(folder / name)], "bind": web_address(folder)}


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
    if not Path(os.environ["XDG_RUNTIME_DIR"], "systemd").is_dir():
        return  # NAME's systemd does not run, so nothing of NAME's units does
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
    """The command that started the web UI's server, where it is install.sh's link into a checkout, and the services' environment file."""
    launcher, environment = home / LAUNCHER, home / ENVIRONMENT
    gone = [launcher] if launcher.is_symlink() and os.readlink(launcher).endswith("/drivers/web/serve.sh") else []
    gone += [environment] if os.path.lexists(environment) else []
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
        self.bind: str | None = None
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
                for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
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

    def report(self) -> None:
        say("\n▸ Done")
        self.say_ended()
        say("  Removed:")
        for what in self.removed:
            say(f"    {what}")
        bind = f" --bind {printable(shlex.quote(self.bind))}" if self.bind else ""
        if bind:
            say(f"  The web UI was reached at {printable(self.bind)}: it is again only where ./install.sh is given{bind}.")
        say(f"  Now, in the checkout: sudo ./install-host.sh --user {self.user.pw_name}\n"
            f"  and then, as {self.user.pw_name}: ./install.sh{bind}")


# What the migration does, in this order; the part that copies what the sandbox keeps comes once nothing runs any more, before the first removal.
STEPS = [
    ("The running sessions", Migration.say_what_ends),
    (None, Migration.stop_starters),
    (None, Migration.end_sessions),
    ("What is left running", Migration.remove_containers),
    (None, Migration.stop_services),
    (None, Migration.remove_containers),  # one that was being started as the services stopped
    ("The units, the command and the Docker broker of the version before", Migration.remove_units),
    (None, Migration.remove_files),
    (None, Migration.remove_broker),
    (None, Migration.remove_last_units),
]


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
        return None
    m.units, m.bind = found["units"], found["bind"]
    m.containers()  # whether Docker answers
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
    except (Stop, OSError) as e:
        why = str(e)
    except KeyboardInterrupt:
        why = "it was cut short"
    if m:
        m.say_ended()  # the next run finds them ended, and could not name them
    print(f"❌ migrate-to-stack.py: {why}{'. Run it again: it does what is left.' if m else ''}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
