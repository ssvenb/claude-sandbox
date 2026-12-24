"""Layer 3, the sandbox service, host side: a run's one spec (Spec), what every hook of it handed the
sandbox (SBX-03), whose each entry is, and what it handed a container beside the sandbox; and what a
hook may pass (Passing: the pass_ helpers' checks, which the daemon and the hooks' own side of them,
the service client's helpers.py, share). Nothing here knows a plugin, an agent or another service.

The service's daemon holds a Spec per run, and each helper is an op of it (SBX-08). The run's job
(SBX-01), where the hooks run, holds one too (the service client's RemoteSpec), so that it knows what
it handed.

    spec = Spec()
    with spec.own("netbird", "Plugin 'netbird'"):       # what is handed meanwhile is netbird's
        Passing(spec, "Plugin 'netbird'", env).pass_value("GH_HOST", "github.com")
    workload(spec.entries)                              # as fields of the runtime port's workload

The spec's entries are typed, never `docker run` flags:

    env:NAME=VALUE   volume:ro|rw:TARGET:VOLUME   secret:TARGET:SECRET   feature:NAME   port:CONTAINER:HOST_PORT:HOST_IP
    mount:ro|rw:TARGET:SOURCE   (a directory with a service's sockets, until stage 4's part 4.4)

A volume and a secret are the runtime port's, by name. The project's data directory (SBX-09) is the service's alone to
name, make and mount: a hook asks for it with pass_data_dir, handing no host path. So are the files of pass_files: a
secret the service puts them in.
"""
from __future__ import annotations

import base64
import contextlib
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from common.host import Die

PASS_HELPERS = ("pass_env", "pass_value", "pass_volume", "pass_files", "pass_mount", "pass_feature", "pass_port")
# What pass_feature takes, by a hook's name for it, and the runtime port's name for each.
FEATURES = {"tun": "tun", "net_admin": "net_admin", "kvm": "kvm", "sysbox": "nested_containers"}
_PORT = re.compile(r"[0-9]+")
FILE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")  # what pass_files names a file, and plugin_volume a volume: as CRED-04 a credential
FILES_MAX = 640 * 1024  # bytes of pass_files' files, together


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


def data_volume(project: str) -> str:
    """The volume of a project's data (SBX-09)."""
    return f"data/{project}"


def packed(files) -> dict:
    """pass_files' `files`, {name: text or bytes}, as the wire has them: {name: base64}. ValueError where a name is none
    of CRED-04's, a value is neither, or they are more than FILES_MAX together; it says no value (SEC-92)."""
    if not isinstance(files, dict) or not files:
        raise ValueError("files is a map of at least one name to a text or bytes")
    out, size = {}, 0
    for name, data in files.items():
        if not isinstance(name, str) or not FILE.fullmatch(name):
            raise ValueError(f"{name!r} is no file's name: 1 to 64 letters, digits, '_', '.' and '-', not starting with '.' or '-'")
        if isinstance(data, str):
            data = data.encode("utf-8", "surrogateescape")
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError(f"the file {name} is neither a text nor bytes")
        size += len(data)
        out[name] = base64.b64encode(data).decode()
    if size > FILES_MAX:
        raise ValueError(f"the files are {size} bytes together, more than {FILES_MAX >> 10} KiB")
    return out


def unpacked(files) -> dict:
    """The files off the wire, {name: bytes}, held to the same: ValueError."""
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise ValueError("files is a map of names to base64")
    found = {name: base64.b64decode(data, validate=True) for name, data in files.items()}
    packed(found)
    return found


def component_of(who: str) -> str:
    """The component a caller's name (`Plugin 'x'`, `Agent 'y'`) is, as user output names it (LOG-02): `x`."""
    m = re.fullmatch(r"\w+ '(.+)'", who)
    return m.group(1) if m else who.lower()


class Refused(Die):
    """A stage helper's caller refused (`die`), or what it registered failed: the run stops, saying
    so with the caller named."""


def workload(entries) -> dict:
    """A spec's entries as fields of a workload of the runtime port (ARCHITECTURE.md): env, mounts,
    features, ports."""
    out = {"env": {}, "mounts": [], "features": [], "ports": []}
    for entry in entries:
        kind, _, rest = entry.partition(":")
        if kind == "env":
            name, _, value = rest.partition("=")
            out["env"][name] = value
        elif kind == "mount":
            mode, target, source = rest.split(":", 2)
            out["mounts"].append({"source": {"host_path": source}, "target": target, "readonly": mode == "ro"})
        elif kind == "volume":
            mode, target, volume = rest.split(":", 2)
            out["mounts"].append({"source": {"volume": volume}, "target": target, "readonly": mode == "ro"})
        elif kind == "secret":
            target, _, secret = rest.partition(":")
            out["mounts"].append({"source": {"secret": secret}, "target": target, "readonly": True})
        elif kind == "feature":
            out["features"].append(FEATURES.get(rest, rest))
        elif kind == "port":
            port, host_port, host_ip = rest.split(":", 2)
            out["ports"].append({"port": int(port), "host_ip": host_ip or "127.0.0.1",
                                 **({"host_port": int(host_port)} if host_port else {})})
        else:
            raise Refused(f"not an entry of a run's spec: {entry!r}")
    return out


def volume_entry(volume: str, container_dir: str, read_only: bool) -> str:
    return f"volume:{'ro' if read_only else 'rw'}:{container_dir}:{volume}"


def secret_entry(secret: str, container_dir: str) -> str:
    return f"secret:{container_dir}:{secret}"


@dataclass
class Owner:
    key: str        # whose entries: a plugin's name, the agent's
    label: str      # who a refusal names: "Plugin 'netbird'"
    siblings: bool  # whether it may hand a container beside the sandbox anything (sibling_pass)


class Spec:
    """A run's one spec: what its hooks handed the sandbox (`entries`), its image build (`build`, the
    `--build-arg`s), a container beside it (`siblings`), by whom."""

    def __init__(self):
        self.entries: list[str] = []
        self.build: list[str] = []
        self.siblings: list[str] = []
        self.owner: Owner | None = None
        self._into = self.entries  # where a pass_ helper adds: the sandbox's, or a sibling's (sibling_pass)
        self._spans: dict = {}     # key: (from, to) in entries, once its turn is over
        self._sibling_spans: dict = {}
        self._sibling_own: set = set()  # owners that called sibling_pass: a sibling takes only what came through it
        self._turn = (0, 0)  # where the owner's turn began: (in entries, in siblings)
        self.data: list[str] = []          # the project's data directory as the run's container has it (SBX-09)
        self.data_siblings: list[str] = []  # and as every sibling has it: read-only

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
        """What a restarted daemon takes the spec back from (SVC-37): what its hooks handed; what they
        left for later is the run's job's."""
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

    def sources(self) -> list[dict]:
        """What the run's containers have mounted, as the runtime port's sources: its own, and those beside it."""
        return [m["source"] for m in workload([*self.entries, *self.siblings, *self.data_siblings])["mounts"]]

    def add_data_dir(self, volume: str, container_dir: str, read_only: bool) -> None:
        """SBX-09: the project's data directory at `container_dir` in the run's container (read-only
        where `read_only`), and read-only there in every sibling (spec_of)."""
        entry = volume_entry(volume, container_dir, read_only)
        self.add(entry)
        self.data.append(entry)
        sibling = volume_entry(volume, container_dir, True)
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


class Passing:
    """What one owner passes the run's sandbox, checked and added to the run's spec `spec`: `who` names it
    in a refusal, `env` is its environment. The service's daemon does each pass_ op with it; a run's hooks,
    the service client's Helpers (src/interfaces/service/host/helpers.py), which tells the service too."""

    def __init__(self, spec: Spec, who: str, env: dict):
        self.spec = spec
        self.who = who
        self.env = env
        self._quiet = False  # within sibling_pass: what it hands goes to the service as the sibling_pass
        self._beside = False  # within sibling_pass of a volume or files: the service is told so

    def _tell(self, op: str, /, **args):
        """Told of each op done here (the hooks' Helpers, whose spec is the service's too)."""
        return None

    def _hand(self, op: str, *args, needed: bool = False):
        """A volume or files, which the service has to allow or to keep, handed the sandbox, or a container beside it: its
        answer. `needed`: nothing goes on without the service."""
        names = {"pass_volume": ("volume", "container_dir", "read_only"), "pass_files": ("container_dir", "files")}[op]
        if self._beside:
            return self._tell("sibling_pass", helper=op, args=list(args))
        return self._tell(op, **dict(zip(names, args)))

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

    def place(self, container_dir) -> str:
        """A directory of the container's, as pass_volume and pass_files take one."""
        container_dir = str(container_dir)
        if not container_dir.startswith("/") or ":" in container_dir or "\0" in container_dir:
            raise Refused(f"{self.who}: '{container_dir}' is not an absolute path without ':'.")
        return container_dir

    def pass_volume(self, volume: str, container_dir: str, read_only: bool = False) -> None:
        """`volume`, one a service handed the caller (its home copy, the run's mirror, a volume of its own), mounted at
        `container_dir` (PLG-71)."""
        if not isinstance(volume, str) or not isinstance(read_only, bool):
            raise Refused(f"{self.who}: pass_volume takes a volume's name, a directory and whether it is read-only.")
        container_dir = self.place(container_dir)
        self._hand("pass_volume", volume, container_dir, read_only)  # refused: nothing is added here
        self.spec.add(volume_entry(volume, container_dir, read_only))

    def pass_files(self, container_dir: str, files: dict) -> None:
        """`files`, {name: text or bytes}, at most 640 KiB together, as files of those names in `container_dir`, read-only
        (PLG-70): in a secret the sandbox service puts them in, whose name it answers."""
        container_dir = self.place(container_dir)
        try:
            handed = packed(files)
        except ValueError as e:
            raise Refused(f"{self.who}: pass_files: {e}.") from None
        secret = self._hand("pass_files", container_dir, handed, needed=True)
        if not isinstance(secret, str):
            raise Refused(f"{self.who}: pass_files needs the sandbox service, and the run is not open on it.")
        self.spec.add(secret_entry(secret, container_dir))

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
            raise Refused(f"{self.who}: sibling_pass takes a pass_ helper ({', '.join(PASS_HELPERS)}), not '{name}'.")
        if name in ("pass_volume", "pass_files"):  # the service's to allow, or to put in a secret: told as such, not as texts
            self._beside = True
            try:
                with self.spec.for_siblings():
                    getattr(self, name)(*args)
            finally:
                self._beside = False
            return
        quiet, self._quiet = self._quiet, True
        try:
            with self.spec.for_siblings():
                getattr(Passing, name)(self, *args)
        finally:
            self._quiet = quiet
        if name == "pass_env":  # the values, as this hook's environment has them
            for a in [a for a in map(str, args) if self.env.get(a)]:
                self._tell("sibling_pass", helper="pass_value", args=[a, str(self.env[a])])
            return
        self._tell("sibling_pass", helper=name, args=[None if a is None else str(a) for a in args])

    def die(self, message: str):
        """Stops the run with `message`, the caller named."""
        raise Refused(f"{self.who}: {message}")
