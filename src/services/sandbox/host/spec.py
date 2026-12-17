"""Layer 3, the sandbox service, host side: its stage helpers, what a host stage's Python (an
agent.py's and a plugin.py's hooks) hands the sandbox with. A run has one spec (Spec): what every
hook of it handed the sandbox, whose each entry is, what it handed a container beside the sandbox,
and what it left for later (after_host_stages) and for once the run is over (on_exit). Nothing here
knows a plugin, an agent or another service: they call these helpers, and whoever hands them out
says who is adding (`who`, "Plugin 'netbird'") and what its environment is (`env`). This file is all
of the sandbox service they may use, with docker.py and client.py (tests/unit/test_architecture.py).

The sandbox service keeps a run's spec (SBX-03): its daemon holds a Spec per run, and each helper is
an op of it (SBX-08). The run's job (SBX-01), where the hooks run, holds a RemoteSpec: every helper
does there what it does here (so the job knows what it handed, and a refusal is said the same) and
is then the service's op, called as the hook's plugin or agent (`Helpers.identity()`); whose turn it
is (own) the service is told too. Its later hooks (after_host_stages, on_exit) are the job's own. A
Spec of a process of its own (a test's) holds it all itself; its pass_socket asks the sandbox service
as the hook's caller where its state names a client (SANDBOX).

    spec = Spec()
    with spec.own("netbird", "Plugin 'netbird'"):       # what is handed meanwhile is netbird's
        helpers = Helpers(spec, "Plugin 'netbird'", env)
        helpers.pass_value("GH_HOST", "github.com")
        helpers.on_exit(lambda: ...)

The spec's entries are typed, the fields of the broker's sandbox.create (sandbox_docker.py's spec()),
never `docker run` flags:

    env:NAME=VALUE   mount:ro|rw:TARGET:SOURCE   feature:NAME   port:CONTAINER:HOST_PORT:HOST_IP

The project's data directory (SBX-09) is the service's alone to name, make and mount: a hook asks for
it with pass_data_dir, handing no host path; project_data_dir names it (making nothing) for a
container beside the run that is not made from its spec (VS Code's, WEB-142).
"""
from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import orchestration.host  # where layer 2's sandbox_docker.py is, which sandbox_docker runs
from common.host import Die

_SANDBOX_DOCKER = Path(orchestration.host.__file__).resolve().parent / "sandbox_docker.py"
PASS_HELPERS = ("pass_env", "pass_value", "pass_mount", "pass_feature", "pass_port")
SANDBOX = "sandbox.client"  # in a spec's state: client(identity), the sandbox service as that caller of the run
FEATURES = ("tun", "net_admin", "kvm", "sysbox")  # the broker's sandbox_api.FEATURES
_PORT = re.compile(r"[0-9]+")
DATA = ("claude-sandbox", "data")  # under ${XDG_DATA_HOME:-~/.local/share}: every project's data directory (SBX-09)


def project_name(env: dict) -> str:
    """SBX-09: the run's project name: its project file's name without .json, else its repo's name
    without .git, else `repo` (as basename(1) has the last part of a path)."""
    path = env.get("PROJECT_CONFIG_FILE") or env.get("REPO_URL") or "repo"
    stripped = path.rstrip("/")
    name = stripped.rsplit("/", 1)[-1] if stripped else ("/" if path else "")
    return name.removesuffix(".json").removesuffix(".git")


def bad_project_name(name: str) -> bool:
    """DM-04: a name that would make the data directory data/ itself, a path outside it or one in
    another project's: empty, `.`, `..`, or holding a `/` or a NUL."""
    return name in ("", ".", "..") or "/" in name or "\0" in name


def data_home(env: dict) -> Path:
    """${XDG_DATA_HOME:-~/.local/share} of `env` (an XDG_DATA_HOME that is not absolute is not one)."""
    xdg = env.get("XDG_DATA_HOME") or ""
    return Path(xdg) if xdg.startswith("/") else Path(env.get("HOME") or Path.home()) / ".local/share"


def project_data_dir(env: dict) -> str | None:
    """The project's data directory as SBX-09 names it, where it is there (made by an earlier run's
    pass_data_dir) and no part of it under the data home is a symbolic link: its path; None
    otherwise, and for a bad project name (DM-04). Makes nothing."""
    name = project_name(env)
    if bad_project_name(name):
        return None
    path = data_home(env).joinpath(*DATA, name)
    for part in (path.parent.parent, path.parent, path):
        if part.is_symlink() or not part.is_dir():
            return None
    return str(path)


class Refused(Die):
    """A stage helper's caller refused (`die`), or what it registered failed: the run stops, saying
    so with the caller named."""


@dataclass
class Owner:
    key: str        # whose entries: a plugin's name, the agent's
    label: str      # who a refusal names: "Plugin 'netbird'"
    siblings: bool  # whether it may hand a container beside the sandbox anything (sibling_pass)


class Spec:
    """A run's one spec: what its hooks handed the sandbox (`entries`), its image build (`build`, the
    `--build-arg`s), a container beside it (`siblings`), by whom; and what they left to run later.
    `state` is what the services and interfaces keep of the run between its hooks (its credentials'
    directory, its workspace mirror), each under a key of its own."""

    def __init__(self):
        self.entries: list[str] = []
        self.build: list[str] = []
        self.siblings: list[str] = []
        self.afters: list = []   # after_host_stages: fn(), in the order registered
        self.exits: list = []    # on_exit: fn(), in the order registered
        self.state: dict = {}
        self.owner: Owner | None = None
        self._into = self.entries  # where a pass_ helper adds: the sandbox's, or a sibling's (sibling_pass)
        self._spans: dict = {}     # key: (from, to) in entries, once its turn is over
        self._sibling_spans: dict = {}
        self._sibling_own: set = set()  # owners that called sibling_pass: a sibling takes only what came through it
        self._turn = (0, 0)  # where the owner's turn began: (in entries, in siblings)
        self.data: list[str] = []          # the project's data directory as the run's container has it (SBX-09)
        self.data_siblings: list[str] = []  # and as every sibling has it: read-only

    def remote(self, helpers):
        """Where a helper of `helpers` is also the sandbox service's op: its client as the helper's
        caller; None for a spec that holds it all itself."""
        return None

    def client(self, helpers):
        """The sandbox service as `helpers`'s caller of the run, where this spec's holder named one
        (state SANDBOX); None otherwise."""
        remote = self.remote(helpers)
        if remote is not None:
            return remote
        connect = self.state.get(SANDBOX)
        return connect(helpers.identity()) if connect is not None else None

    # --- whose entries are whose -------------------------------------------------------------------

    def begin(self, key: str, label: str, siblings: bool = True) -> None:
        """`key`'s turn: what is handed from now is its, and a refusal names `label`. `siblings`:
        whether it may hand a container beside the sandbox anything (sibling_pass). A key that owns
        again starts afresh."""
        self.owner = Owner(key, label, siblings)
        self._spans.pop(key, None)
        self._turn = (len(self.entries), len(self.siblings))

    def end(self) -> None:
        """The owner's turn over."""
        if self.owner is None:
            return
        key, (start, sibling_start) = self.owner.key, self._turn
        self.owner = None
        self._spans[key] = (start, len(self.entries))
        self._sibling_spans[key] = (sibling_start, len(self.siblings))

    @contextlib.contextmanager
    def own(self, key: str, label: str, siblings: bool = True):
        """What is handed meanwhile is `key`'s (begin), until the block is done (end)."""
        self.begin(key, label, siblings)
        try:
            yield self.owner
        finally:
            self.end()

    def dump(self) -> dict:
        """What a restarted daemon takes the spec back from (SVC-37): all but its state and its later
        hooks, which are the run's job's."""
        return {"entries": self.entries, "build": self.build, "siblings": self.siblings,
                "owner": asdict(self.owner) if self.owner else None, "spans": self._spans,
                "sibling_spans": self._sibling_spans, "sibling_own": sorted(self._sibling_own), "turn": list(self._turn),
                "data": self.data, "data_siblings": self.data_siblings}

    @classmethod
    def load(cls, data: dict) -> "Spec":
        spec = cls()
        spec.entries, spec.build, spec.siblings = list(data["entries"]), list(data["build"]), list(data["siblings"])
        spec._into = spec.entries
        spec.owner = Owner(**data["owner"]) if data.get("owner") else None
        spec._spans = {k: tuple(v) for k, v in data["spans"].items()}
        spec._sibling_spans = {k: tuple(v) for k, v in data["sibling_spans"].items()}
        spec._sibling_own = set(data["sibling_own"])
        spec._turn = tuple(data["turn"])
        spec.data, spec.data_siblings = list(data.get("data") or []), list(data.get("data_siblings") or [])
        return spec

    def staged(self, key: str) -> bool:
        """Whether `key`'s turn is over."""
        return key in self._spans

    def spec_of(self, *keys: str) -> list[str]:
        """What those owners hand a container beside the sandbox: the entries each passed through
        sibling_pass, or, one that never called it, those it handed the sandbox. Only owners whose
        turn is over (staged). And, whoever asked for it, the project's data directory read-only
        (SBX-09), never as the run's container has it."""
        out = []
        for key in keys:
            if not self.staged(key):
                raise Refused(f"'{key}' handed the sandbox nothing yet: its stage has not run.")
            if key in self._sibling_own:
                start, end = self._sibling_spans[key]
                out += self.siblings[start:end]
            else:
                start, end = self._spans[key]
                out += self.entries[start:end]
        return [e for e in out if e not in self.data] + self.data_siblings

    def add_data_dir(self, path: str, container_dir: str, read_only: bool) -> None:
        """SBX-09: the project's data directory at `container_dir` in the run's container (read-only
        where `read_only`), and read-only there in every sibling (spec_of)."""
        entry = f"mount:{'ro' if read_only else 'rw'}:{container_dir}:{path}"
        self.add(entry)
        self.data.append(entry)
        sibling = f"mount:ro:{container_dir}:{path}"
        if sibling not in self.data_siblings:
            self.data_siblings.append(sibling)

    def add(self, entry: str) -> None:
        self._into.append(entry)

    @contextlib.contextmanager
    def for_siblings(self):
        """What the pass_ helpers add meanwhile goes to a sibling, not the sandbox."""
        self._into = self.siblings
        try:
            yield
        finally:
            self._into = self.entries


class RemoteSpec(Spec):
    """A run's spec as its job holds it (SBX-01, SBX-03): what the hooks handed, as here, and each
    helper then the sandbox service's op too, called with the client `connect(identity)` gives (the
    job's own for None); whose turn it is the service is told too."""

    def __init__(self, connect):
        super().__init__()
        self.connect = connect

    def remote(self, helpers):
        return self.connect(helpers.identity())

    def begin(self, key: str, label: str, siblings: bool = True) -> None:
        super().begin(key, label, siblings)
        tell(self.connect(None), "turn", owner=key, label=label, siblings=siblings)

    def end(self) -> None:
        if self.owner is not None:
            super().end()
            tell(self.connect(None), "turn")


def tell(client, op: str, /, **args):
    """Op `op` of the sandbox service, called with `client`: its result; what it refuses raises
    Refused with its message, which names the caller."""
    from services.interface.client import Error
    try:
        return client.call(op, **args)
    except Error as e:
        raise Refused(e.message) from None


class Helpers:
    """The stage helpers for one owner's hooks, in the run's spec `spec`: `who` names it in a
    refusal, `env` is its environment."""

    def __init__(self, spec: Spec, who: str, env: dict):
        self.spec = spec
        self.who = who
        self.env = env
        self._quiet = False  # within sibling_pass: what it hands goes to the service as the sibling_pass

    def identity(self) -> str | None:
        """The caller the hook's helpers call the services as (`plugin:<name>@<run>`); None: the
        job's own."""
        return None

    def _tell(self, op: str, /, **args):
        """Op `op` of the sandbox service, where the spec is the service's (RemoteSpec), as this caller."""
        if self._quiet:
            return None
        remote = self.spec.remote(self)
        return tell(remote, op, **args) if remote is not None else None

    # --- what the sandbox gets -----------------------------------------------------------------

    def pass_env(self, *names: str) -> None:
        """The environment's variables (`env`) into the container, each that is set and not empty."""
        values = {}
        for name in names:
            if self.env.get(name):
                self._value(name, self.env[name])
                values[str(name)] = str(self.env[name])
        self._tell("pass_env", values=values)

    def pass_value(self, name: str, value) -> None:
        """A value the host has, as the container's variable `name`."""
        name, value = self._value(name, value)
        self._tell("pass_value", name=name, value=value)

    def _value(self, name, value) -> tuple[str, str]:
        name, value = str(name), str(value)
        if "\0" in name or "\0" in value:
            raise Refused(f"{self.who}: a value handed the sandbox holds no NUL.")
        self.spec.add(f"env:{name}={value}")
        return name, value

    def pass_mount(self, host_path, container_path: str, mode: str = "rw") -> None:
        """`host_path` mounted at `container_path` (ro or rw). Where the broker runs, the host path
        must be yours, under your home, /tmp, /var/tmp or /run/user/<uid>, with no symlink on the way."""
        host_path, container_path = str(host_path), str(container_path)
        if not Path(host_path).exists():
            raise Refused(f"{self.who} wants to mount '{host_path}', which does not exist.")
        if mode not in ("ro", "rw"):
            raise Refused(f"{self.who}: pass_mount's mode is ro or rw, not '{mode}'.")
        if not container_path.startswith("/") or ":" in container_path:
            raise Refused(f"{self.who}: '{container_path}' is not an absolute path without ':'.")
        self.spec.add(f"mount:{mode}:{container_path}:{host_path}")
        self._tell("pass_mount", host_path=host_path, container_path=container_path, mode=mode)

    def pass_feature(self, name: str) -> None:
        """What the container may do beyond the ordinary, from a closed list: tun (a tun device and
        NET_ADMIN: the vpn plugin's tunnels), net_admin, kvm (/dev/kvm), sysbox (the Sysbox runtime: a
        Docker daemon of its own)."""
        if name not in FEATURES:
            raise Refused(f"{self.who} wants the feature '{name}': there are tun, net_admin, kvm and sysbox.")
        self.spec.add(f"feature:{name}")
        self._tell("pass_feature", name=name)

    def pass_port(self, container_port, host_port="", host_ip: str = "") -> None:
        """Published on this machine: on 127.0.0.1 unless `host_ip` says otherwise, on a port Docker
        picks unless `host_port` names one."""
        container_port, host_port = str(container_port), "" if host_port is None else str(host_port)
        if not _PORT.fullmatch(container_port) or not _PORT.fullmatch(host_port or "0"):
            raise Refused(f"{self.who}: pass_port takes port numbers, got '{' '.join(filter(None, [container_port, host_port, host_ip]))}'.")
        self.spec.add(f"port:{container_port}:{host_port}:{host_ip or '127.0.0.1'}")
        self._tell("pass_port", container_port=container_port, host_port=host_port, host_ip=str(host_ip or ""))

    def pass_build_arg(self, name: str, value) -> None:
        """For the image build (it must match an ARG in the Dockerfile): never a secret, build args
        are in the image's history."""
        self.spec.build += ["--build-arg", f"{name}={value}"]
        self._tell("pass_build_arg", name=str(name), value=str(value))

    def pass_socket(self, name: str, container_dir: str) -> int:
        """A listening unix socket `name` the sandbox service makes for the run (mode 0600, in a
        directory of the run's own there, mounted read-only at `container_dir` in the container):
        its descriptor, the hook's to hand a process it starts (pass_fds) and to close (SBX-06). The
        hook binds no socket on the host itself."""
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
            raise Refused(f"{self.who}: pass_socket's name is 1 to 64 letters, digits, '.', '_' and '-', not {name!r}.")
        container_dir = str(container_dir)
        if not container_dir.startswith("/") or ":" in container_dir:
            raise Refused(f"{self.who}: '{container_dir}' is not an absolute path without ':'.")
        client = self.spec.client(self)
        if client is None:
            raise Refused(f"{self.who}: pass_socket needs the sandbox service, and the run is not open on it.")
        from services.interface.client import Error
        try:
            said, fds = client.exchange("pass_socket", {"name": name, "container_dir": container_dir})
        except Error as e:
            raise Refused(e.message) from None
        if len(fds) != 1:
            for fd in fds:
                _close(fd)
            raise Refused(f"{self.who}: the sandbox service handed no socket for {name}.")
        self.spec.add(f"mount:ro:{container_dir}:{said['dir']}")
        return fds[0]

    def pass_data_dir(self, container_dir: str, read_only: bool = False) -> str:
        """The project's data directory (${XDG_DATA_HOME:-~/.local/share}/claude-sandbox/data/<project>),
        which the sandbox service names after the run's project, makes where it is missing (0700) and
        mounts at `container_dir`, read-only where `read_only` is true, and read-only in every
        sibling container of the run (SBX-09): its path. The hook hands no host path and makes
        nothing itself. A bad project name (DM-04) or a symbolic link on the way: refused (`.kind`)."""
        container_dir = str(container_dir)
        if not container_dir.startswith("/") or ":" in container_dir:
            raise Refused(f"{self.who}: '{container_dir}' is not an absolute path without ':'.")
        client = self.spec.client(self)
        if client is None:
            raise Refused(f"{self.who}: pass_data_dir needs the sandbox service, and the run is not open on it.")
        from services.interface.client import Error
        try:
            said = client.call("pass_data_dir", container_dir=container_dir, read_only=read_only is True)
        except Error as e:
            refused = Refused(e.message)
            refused.kind = e.kind
            raise refused from None
        self.spec.add_data_dir(said["dir"], container_dir, read_only is True)
        return said["dir"]

    def sibling_pass(self, helper=None, *args) -> None:
        """What `helper` (one of the pass_ helpers, or its name) would hand the sandbox, handed a
        container of the run's own beside it instead. An owner that calls it hands siblings only what
        came through it, not a copy of its sandbox entries: what both should get, it passes twice.
        With none, a sibling gets nothing of this owner's but what it passes so, possibly nothing."""
        owner = self.spec.owner
        if owner is None or not owner.siblings:
            raise Refused("sibling_pass is for a plugin's host stage.")
        self.spec._sibling_own.add(owner.key)
        if helper is None:
            self._tell("sibling_pass")
            return
        name = helper if isinstance(helper, str) else getattr(helper, "__name__", repr(helper))
        if name not in PASS_HELPERS:
            raise Refused(f"{self.who}: sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, "
                          f"pass_feature, pass_port), not '{name}'.")
        quiet, self._quiet = self._quiet, True
        try:
            with self.spec.for_siblings():
                getattr(Helpers, name)(self, *args)
        finally:
            self._quiet = quiet
        if name == "pass_env":  # the values, as this hook's environment has them
            for a in [a for a in map(str, args) if self.env.get(a)]:
                self._tell("sibling_pass", helper="pass_value", args=[a, str(self.env[a])])
            return
        self._tell("sibling_pass", helper=name, args=[None if a is None else str(a) for a in args])

    # --- the host's Docker ---------------------------------------------------------------------

    def sandbox_docker(self, op: str, payload=None) -> str:
        """The host's Docker, through the broker where there is one (sandbox_docker.py): what the op
        prints (its result as JSON, or its stream). `sandbox_docker("run", {...})` is sandbox.create
        then sandbox.start (attached, or with "detach": true printing the id); `spec` makes spec
        entries sandbox.create's fields. `payload` (the op's JSON, or for `spec` the entries) goes on
        stdin, never on the command line every user on this machine can read."""
        remote = self.spec.remote(self)
        if remote is not None:
            if payload is None:
                return tell(remote, "sandbox_docker", op=op)
            if op == "spec":
                return tell(remote, "sandbox_docker", op=op, entries=[str(e) for e in payload])
            return tell(remote, "sandbox_docker", op=op, payload=payload if isinstance(payload, str) else json.dumps(payload))
        if payload is None:
            argv, stdin = [op], None
        elif op == "spec":
            argv, stdin = [op, "-"], "".join(f"{entry}\0" for entry in payload)
        else:
            argv, stdin = [op, "-"], payload if isinstance(payload, str) else json.dumps(payload)
        done = subprocess.run([sys.executable, str(_SANDBOX_DOCKER), *argv], input=stdin, env=self.env,
                              capture_output=True, text=True, check=False)
        if done.returncode:
            raise Die(f"sandbox_docker {op}: {done.stderr.strip() or f'exit status {done.returncode}'}")
        return done.stdout

    # --- later in the run, and once it is over ---------------------------------------------------

    def after_host_stages(self, fn) -> None:
        """Runs `fn()` once every host stage is done, still before the container starts, in the
        order every such function was registered in: for what needs a value a later stage sets. What
        it raises stops the run."""
        if not callable(fn):
            raise Refused(f"{self.who}: after_host_stages takes a function, not {fn!r}.")

        def after():
            try:
                fn()
            except Refused:
                raise
            except Exception as e:
                raise Refused(f"{self.who}: {e or type(e).__name__}") from e
        self.spec.afters.append(after)

    def on_exit(self, fn) -> None:
        """Runs `fn()` once the run's container is gone, however the run ended (its end, a failure, a
        signal). What it raises is said, and the other exit hooks run all the same."""
        if not callable(fn):
            raise Refused(f"{self.who}: on_exit takes a function, not {fn!r}.")

        def exit_hook():
            try:
                fn()
            except Exception as e:
                print(f"⚠️  {self.who}: {e or type(e).__name__}", file=sys.stderr, flush=True)
        self.spec.exits.append(exit_hook)

    def die(self, message: str):
        """Stops the run with `message`, the caller named."""
        raise Refused(f"{self.who}: {message}")


def _close(fd: int) -> None:
    import os
    try:
        os.close(fd)
    except OSError:
        pass
