"""Layer 3, the sandbox service, host side: its stage helpers, what a host stage's Python (an
agent.py's and a plugin.py's hooks) hands the sandbox with. A run has one spec (Spec): what every
hook of it handed the sandbox, whose each entry is, what it handed a container beside the sandbox,
and what it left for later (after_host_stages) and for once the run is over (on_exit). Nothing here
knows a plugin, an agent or another service: they call these helpers, and whoever hands them out
says who is adding (`who`, "Plugin 'netbird'") and what its environment is (`env`). This file is all
of the sandbox service they may use, with docker.py (tests/unit/test_architecture.py).

    spec = Spec()
    with spec.own("netbird", "Plugin 'netbird'"):       # what is handed meanwhile is netbird's
        helpers = Helpers(spec, "Plugin 'netbird'", env)
        helpers.pass_value("GH_HOST", "github.com")
        helpers.on_exit(lambda: ...)

The spec's entries are typed, the fields of the broker's sandbox.create (sandbox_docker.py's spec()),
never `docker run` flags:

    env:NAME=VALUE   mount:ro|rw:TARGET:SOURCE   feature:NAME   port:CONTAINER:HOST_PORT:HOST_IP
"""
from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import orchestration.host  # where layer 2's sandbox_docker.py is, which sandbox_docker runs
from common.host import Die

_SANDBOX_DOCKER = Path(orchestration.host.__file__).resolve().parent / "sandbox_docker.py"
PASS_HELPERS = ("pass_env", "pass_value", "pass_mount", "pass_feature", "pass_port")
FEATURES = ("tun", "net_admin", "kvm", "sysbox")  # the broker's sandbox_api.FEATURES
_PORT = re.compile(r"[0-9]+")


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

    # --- whose entries are whose -------------------------------------------------------------------

    @contextlib.contextmanager
    def own(self, key: str, label: str, siblings: bool = True):
        """What is handed meanwhile is `key`'s, and a refusal names `label`. `siblings`: whether it may
        hand a container beside the sandbox anything (sibling_pass). A key that owns again starts
        afresh."""
        start, sibling_start = len(self.entries), len(self.siblings)
        self.owner = Owner(key, label, siblings)
        self._spans.pop(key, None)
        try:
            yield self.owner
        finally:
            self.owner = None
            self._spans[key] = (start, len(self.entries))
            self._sibling_spans[key] = (sibling_start, len(self.siblings))

    def staged(self, key: str) -> bool:
        """Whether `key`'s turn is over."""
        return key in self._spans

    def spec_of(self, *keys: str) -> list[str]:
        """What those owners hand a container beside the sandbox: the entries each passed through
        sibling_pass, or, one that never called it, those it handed the sandbox. Only owners whose
        turn is over (staged)."""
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
        return out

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


class Helpers:
    """The stage helpers for one owner's hooks, in the run's spec `spec`: `who` names it in a
    refusal, `env` is its environment."""

    def __init__(self, spec: Spec, who: str, env: dict):
        self.spec = spec
        self.who = who
        self.env = env

    # --- what the sandbox gets -----------------------------------------------------------------

    def pass_env(self, *names: str) -> None:
        """The environment's variables (`env`) into the container, each that is set and not empty."""
        for name in names:
            if self.env.get(name):
                self.pass_value(name, self.env[name])

    def pass_value(self, name: str, value) -> None:
        """A value the host has, as the container's variable `name`."""
        name, value = str(name), str(value)
        if "\0" in name or "\0" in value:
            raise Refused(f"{self.who}: a value handed the sandbox holds no NUL.")
        self.spec.add(f"env:{name}={value}")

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

    def pass_feature(self, name: str) -> None:
        """What the container may do beyond the ordinary, from a closed list: tun (a tun device and
        NET_ADMIN: the vpn plugin's tunnels), net_admin, kvm (/dev/kvm), sysbox (the Sysbox runtime: a
        Docker daemon of its own)."""
        if name not in FEATURES:
            raise Refused(f"{self.who} wants the feature '{name}': there are tun, net_admin, kvm and sysbox.")
        self.spec.add(f"feature:{name}")

    def pass_port(self, container_port, host_port="", host_ip: str = "") -> None:
        """Published on this machine: on 127.0.0.1 unless `host_ip` says otherwise, on a port Docker
        picks unless `host_port` names one."""
        container_port, host_port = str(container_port), "" if host_port is None else str(host_port)
        if not _PORT.fullmatch(container_port) or not _PORT.fullmatch(host_port or "0"):
            raise Refused(f"{self.who}: pass_port takes port numbers, got '{' '.join(filter(None, [container_port, host_port, host_ip]))}'.")
        self.spec.add(f"port:{container_port}:{host_port}:{host_ip or '127.0.0.1'}")

    def pass_build_arg(self, name: str, value) -> None:
        """For the image build (it must match an ARG in the Dockerfile): never a secret, build args
        are in the image's history."""
        self.spec.build += ["--build-arg", f"{name}={value}"]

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
            return
        name = helper if isinstance(helper, str) else getattr(helper, "__name__", repr(helper))
        if name not in PASS_HELPERS:
            raise Refused(f"{self.who}: sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, "
                          f"pass_feature, pass_port), not '{name}'.")
        with self.spec.for_siblings():
            getattr(Helpers, name)(self, *args)

    # --- the host's Docker ---------------------------------------------------------------------

    def sandbox_docker(self, op: str, payload=None) -> str:
        """The host's Docker, through the broker where there is one (sandbox_docker.py): what the op
        prints (its result as JSON, or its stream). `sandbox_docker("run", {...})` is sandbox.create
        then sandbox.start (attached, or with "detach": true printing the id); `spec` makes spec
        entries sandbox.create's fields. `payload` (the op's JSON, or for `spec` the entries) goes on
        stdin, never on the command line every user on this machine can read."""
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
