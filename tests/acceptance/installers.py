"""The installers' acceptance tests' host (SPEC-09's sections): a host of stand-ins, over which
install-host.sh and install.sh run as they are, so that nothing here changes the machine.

Every command the installers would change the machine with (a package manager, systemctl, docker,
usermod, …) is a stub that logs its call; every other command is the system's. install-host.sh
"runs as root" where `id -u` says 0 (`host.root()`); the service user is `svc` (or the name given).
The directories it writes (systemd's units, the broker's copy, the compose file's, daemon.json) are
pointed into the test's own directory by the variables the scripts read for them.
"""
import json
import os
import subprocess
from pathlib import Path

from support.harness import REPO

from acceptance.services import BLOCKS, SANDBOX_UNIT
from acceptance.stack_stub import Stack

# What the tests stand in for or take away; every other command is the system's.
CONTROLLED = {"sudo", "git", "jq", "curl", "docker", "sysbox-runc", "uv", "apt-get", "dnf", "pacman", "zypper",
              "brew", "dpkg", "dpkg-query", "systemctl", "usermod", "gpasswd", "service", "id", "getent",
              "node", "npm", "loginctl"}
ME = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()


class Host:
    """A host of stand-ins: `stub` writes one, logging each call; `run` runs a script over them."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.home = tmp_path / "home"  # the HOME the scripts run with (root's for install-host.sh)
        self.system = tmp_path / "system"
        self.system.mkdir()
        for d in ("/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
            for name in os.listdir(d) if os.path.isdir(d) else []:
                if name not in CONTROLLED and not (self.system / name).exists() and os.access(f"{d}/{name}", os.X_OK):
                    (self.system / name).symlink_to(f"{d}/{name}")
        real_id = subprocess.run(["sh", "-c", "command -v id"], capture_output=True, text=True, check=True).stdout.strip()
        (self.system / "id").symlink_to(real_id)  # root() stands in
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        self.logfile = tmp_path / "log"
        self.daemon = tmp_path / "etc-docker/daemon.json"
        self.daemon.parent.mkdir()
        self.groups = tmp_path / "groups"  # the service user's groups, as `id -nG` says them
        self.groups.write_text("svc")
        for tool in ("git", "jq", "curl", "sysbox-runc", "gpasswd", "apt-get"):
            self.stub(tool)
        self.stub("usermod", f'echo "svc docker" >"{self.groups}"\n')
        self.stub("dpkg", 'echo amd64\n')
        self.sysbox = tmp_path / "sysbox-version"  # sysbox-ce's version, as dpkg-query says it
        self.stub("dpkg-query", f'cat "{self.sysbox}" 2>/dev/null || exit 1\n')
        self.svc_home = tmp_path / "svc-home"  # the service user's home, as getent says it
        self.svc_home.mkdir()
        self.stub("getent", f'[ "$1" = passwd ] && echo "$2:x:1001:1001::{self.svc_home}:/bin/sh"\n')
        # A systemd host: the units go to `units`, the broker's code to `broker`.
        self.systemd = tmp_path / "run-systemd"
        self.systemd.mkdir()
        self.units = tmp_path / "units"
        self.units.mkdir()
        self.broker = tmp_path / "broker"
        self.compose = tmp_path / "etc-claude-sandbox"  # the compose file's directory: SANDBOX_COMPOSE_DIR, by default /etc/claude-sandbox (STK-01)
        self.docker()
        # Root's systemctl: a socket is active once enabled; docker.service is there.
        self.stub("systemctl", f'case "$1" in is-active) [ -e "{tmp_path}/active-$3" ] ;; '
                               f'enable) touch "{tmp_path}/active-$3" ;; esac\n')
        self.stub("uv", '[ "$1" != --version ] || echo "uv 0.0.0"\n')
        self.linger("yes")
        # sudo refusing as it does for a user without it, without a terminal.
        self.stub("sudo", 'echo "sudo: a password is required" >&2\nexit 1\n')
        self.cache("40GB")
        self.stack: Stack | None = None  # session()

    def close(self):
        if self.stack is not None:
            self.stack.close()

    def stub(self, name, body=""):
        (self.stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{self.logfile}"\n{body}')
        (self.stubs / name).chmod(0o755)

    def docker(self, running="", version="28.0.4", networks=""):
        """docker, of Engine `version` (`docker version --format '{{.Server.Version}}'`: how install-host.sh asks, INST-146), with `running`
        the ids `docker ps -q` gives (none: no container runs) and no networks of its own; `networks`: a docker that is asked
        for them instead (`docker network …`: a real one, whose routes this machine has)."""
        self.stub("docker", f'case "$1" in version) echo "{version}"; exit 0 ;; network) ' + (f'exec "{networks}" "$@"' if networks else "exit 0") + ' ;; esac\n'
                            'case "$1 $2 $3" in "info --format {{json .}}") '
                            f'echo \'{{"ServerVersion": "{version}", "Runtimes": {{"runc": {{}}, "sysbox-runc": {{}}}}}}\' ;; "info --format"*) echo "runc sysbox-runc" ;;'
                            f' "ps -q "*) printf "%s" "{running}" ;; esac\n')

    def root(self, user="svc"):
        """`id` as root sees itself, with a service user `user`."""
        quoted = user.replace("'", "'\\''")
        self.stub("id", f'case "$*" in -u|"-u root"|"-u toor"|"-g root"|"-g toor") echo 0 ;; -un) echo root ;; -nG*) cat "{self.groups}" ;;'
                        f" '-u {quoted}'|'-g {quoted}'|'-u -- {quoted}'|'-g -- {quoted}') echo 1001 ;; '{quoted}') echo \"uid=1001\" ;; root|toor) echo \"uid=0\" ;; *) exit 1 ;; esac\n")

    def session(self):
        """A systemd user session (systemctl --user answers), without any unit registered yet,
        and no system unit of any name (`systemctl cat` finds none); and, as install.sh then has the services in containers (STK-06), a
        Docker broker with their stack and a service that answers at each address (stack_stub.py: `.stack`)."""
        if self.stack is None:
            self.stack = Stack(self.home, BLOCKS[-1].value)
        self.stub("systemctl", 'case "$1 $2" in "--user cat") [ -e "$HOME/.config/systemd/user/$3" ] ;; cat*) exit 1 ;; esac\n')

    def no_systemd(self):
        """A host where systemd does not run (SVC-05: a container, WSL without it)."""
        self.stub("systemctl", 'case "$*" in *cat*|*show-environment*) exit 1 ;; esac\n')
        self.systemd.rmdir()

    def linger(self, on: str):
        """loginctl, saying of every user that lingering is `on` (yes or no: SVC-04)."""
        self.stub("loginctl", f'case "$*" in *show-user*--value*|*--value*show-user*) echo "{on}" ;; '
                              f'*show-user*) echo "Linger={on}" ;; esac\n')

    def node(self):
        """Node and npm that build nothing (the web driver's install hook)."""
        self.stub("node", 'case "$1" in -p) echo 1 ;; *) echo v22.0.0 ;; esac\n')
        self.stub("npm", '[ "$1" = --version ] && echo 10.0.0; exit 0\n')

    def cache(self, keep):
        self.daemon.write_text(json.dumps({"builder": {"gc": {"enabled": True, "defaultKeepStorage": keep}}}))

    def env(self, extra=None):
        return {**(extra or {}), "HOME": str(self.home), "PATH": f"{self.stubs}:{self.system}",
                "DOCKER_DAEMON_JSON": str(self.daemon), "LANG": "C.UTF-8", "CLAUDE_SANDBOX_BROKER": "",
                "SYSTEMD_RUNTIME_DIR": str(self.systemd), "SYSTEMD_UNIT_DIR": str(self.units),
                "SANDBOX_BROKER_DIR": str(self.broker), "SANDBOX_COMPOSE_DIR": str(self.compose),
                **(self.stack.env if self.stack is not None else {}), **{k: v for k, v in (extra or {}).items() if self.stack is not None and k in self.stack.env}}

    def run(self, *args, env=None, cwd=None):
        self.logfile.write_text("")
        full = self.env(env)
        if env and "PATH" in env:
            full["PATH"] = env["PATH"]
        done = subprocess.run(["bash", *map(str, args)], env=full, capture_output=True, text=True, timeout=180,
                              check=False, stdin=subprocess.DEVNULL, cwd=cwd)
        done.log = self.logfile.read_text().splitlines()
        return done

    def install(self, *args, root=REPO, env=None):
        """./install.sh as the user (not root), with --yes."""
        return self.run(root / "install.sh", "--yes", *args, env=env)

    def install_host(self, *args, root=REPO, user="svc", env=None, cwd=None):
        return self.run(root / "install-host.sh", "--user", user, *args, env=env, cwd=cwd)

    def without(self, *tools):
        for tool in tools:
            for where in (self.stubs, self.system):
                if (where / tool).is_symlink() or (where / tool).exists():
                    (where / tool).unlink()

    def checkout(self, name="checkout", **drivers):
        """A checkout of this repo's installers and core with drivers of its own: name → (its
        manifest: a dict, a string as the file's text, or None for none; {file: script body}); and what the host image is made of (STK-05), and the Python
        environment `uv sync`, a stand-in here, would have made."""
        root = self.tmp / name
        root.mkdir()
        for link in ("install.sh", "install-host.sh", "src", "pyproject.toml", "uv.lock", "agents", "plugins", "Dockerfile", ".dockerignore", ".venv"):
            (root / link).symlink_to(REPO / link)
        (root / "drivers").mkdir()
        for driver, (manifest, files) in drivers.items():
            d = root / "drivers" / driver
            d.mkdir(parents=True)
            if manifest is not None:
                (d / "driver.json").write_text(manifest if isinstance(manifest, str) else json.dumps(manifest))
            for file, body in files.items():
                (d / file).write_text(f"#!/bin/sh\n{body}")
                (d / file).chmod(0o755)
        return root

    def user_units(self) -> Path:
        return self.home / ".config/systemd/user"

    def bin(self) -> Path:
        return self.home / ".local/bin"

    def keep(self):
        """The build cache daemon.json keeps, or None."""
        try:
            return json.loads(self.daemon.read_text())["builder"]["gc"]["defaultKeepStorage"]
        except (ValueError, KeyError, TypeError, OSError):
            return None


def service_units(root=REPO) -> set:
    """The user units install.sh registers of its own: the sandbox service's (until stage 4's part 4.3b2) and the user's job executor's (JOB-03)."""
    return {SANDBOX_UNIT, EXECUTOR_UNIT}


# The sweep of kept runs' timer and its service, which install.sh registers beside the services' units
# (SVC-63): no driver's.
EXECUTOR_UNIT = "claude-sandbox-jobs.service"  # JOB-03
SWEEP_UNITS = {"claude-sandbox-sweep-runs.timer", "claude-sandbox-sweep-runs.service"}


def drivers_units(folder: Path, root=REPO) -> list:
    """The names in a folder of units (and their drop-in folders) but install.sh's own (service_units()) and the
    sweep's (SVC-63): the drivers' alone, sorted."""
    services = service_units(root) | SWEEP_UNITS
    found = folder.iterdir() if folder.exists() else []
    return sorted(p.name for p in found if p.name not in services and p.name.removesuffix(".d") not in services)


def calls(done, *prefixes):
    """The stubs' calls in a run that start with any of `prefixes`."""
    return [c for c in done.log if c.startswith(prefixes)]


# Calls that change something: the package managers, Docker's install, the docker group, systemd's
# state (a `systemctl cat` or `is-active` only reads), Sysbox's download.
CHANGES = ("apt-get", "dnf", "pacman", "zypper", "usermod", "gpasswd", "service", "sudo",
           "systemctl daemon-reload", "systemctl enable", "systemctl restart", "systemctl try-restart",
           "systemctl start", "systemctl stop", "systemctl disable",
           "systemctl --user daemon-reload", "systemctl --user enable", "systemctl --user restart",
           "systemctl --user disable", "systemctl --user start", "systemctl --user stop")


def changes(done):
    return calls(done, *CHANGES)


def tree(root: Path) -> dict:
    """Every path under `root` with its content (a link's target), mode and mtime: what a run
    changed shows as a difference."""
    if not root.exists():
        return {}
    found = {}
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        what = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
        found[str(p)] = (what, st.st_mode, st.st_mtime_ns)
    return found


def file_hosts(host, *extra) -> dict:
    """What install-host.sh writes on the host stood in for."""
    snap = {}
    for root in (host.units, host.broker, host.compose, host.daemon.parent, *extra):
        snap.update(tree(root))
    return snap


A = {"name": "a",
     "flags": [{"name": "--a-opt", "value": "V", "help": "a's option",
                "unitArgs": {"unit": "a.service", "args": ["--opt", "{value}"]}}],
     "launchers": [{"name": "a-cmd", "command": "run.sh"}],
     "units": [{"name": "a.service", "description": "a's service", "command": "serve.sh"}]}
B = {"flags": [{"name": "--b-switch", "help": "b's switch"}],
     "launchers": [{"name": "b-cmd", "command": "b.sh"}],
     "units": [{"name": "b.service", "description": "b's service", "command": "b.sh"}]}


def drivers(host, a=A, b=B, a_hook=None, name="checkout"):
    """A checkout with drivers `a` (a hook, a flag to its unit, a launcher, a user unit), `b` (a
    switch, a launcher, a user unit) and `c` (no manifest). Each hook says
    in the log what it was run with: its driver, SANDBOX*, INSTALL_*, DRIVER_FLAG_*, and `linked`
    where a's launcher is linked already."""
    said = (f'echo "hook $(basename "$(dirname "$0")") $(id -un) $(env | grep -E "^(SANDBOX|INSTALL_|DRIVER_FLAG_)" | sort | tr "\\n" " ")'
            f'$([ -e "$HOME/.local/bin/a-cmd" ] && echo linked)" >>"{host.logfile}"\n')
    return host.checkout(name, a=(a, {"run.sh": "", "serve.sh": "", "setup.sh": a_hook or said}),
                         b=(b, {"b.sh": "", "setup.sh": said}), c=(None, {"setup.sh": said, "run.sh": ""}))


def systemd_value(line: str, key: str) -> str:
    """The value systemd reads from a unit's `KEY="..."` line: the quoted string unescaped (C-style
    \\\\ and \\"), its specifiers (%%) undone. Fails where the line is not one quoted string."""
    assert line.startswith(key + "="), line
    rest = line[len(key) + 1:]
    assert rest.startswith('"') and rest.endswith('"'), f"not one quoted string: {line}"
    out, i, body = [], 0, rest[1:-1]
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            nxt = body[i + 1]
            out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
            i += 2
            continue
        if ch == '"':
            raise AssertionError(f"an unescaped quote in {line}")
        if ch == "%":
            assert body[i + 1] == "%", f"a specifier systemd would expand in {line}"
            out.append("%")
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)
