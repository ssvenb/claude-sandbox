"""Layer 4, the service client: what a run's hooks (an agent.py's, a plugin.py's) hand its sandbox with,
in the run's job (SBX-01), and what they leave for later. Whoever hands them out says who is adding
(`who`, "Plugin 'netbird'") and what its environment is (`env`).

    spec = RemoteSpec(connect)          the run's spec as its job holds it: each helper is the sandbox
                                        service's op too (SBX-08), called as the hook's plugin or agent
                                        (Helpers.identity()); whose turn it is (own) the service is told
    helpers = Helpers(spec, "Plugin 'netbird'", env)
    helpers.pass_value("GH_HOST", "github.com"); helpers.pass_files("/opt/x", {"a.pem": text})
    helpers.pass_socket(…); helpers.pass_data_dir(…); helpers.pass_volume(helpers.plugin_volume("data"), "/data")
    helpers.runtime("workload.inspect", {"name": …})    an operation of the runtime port (SBX-11)
    helpers.register_container({…})                     a container tied to the run's session (SBX-13)
    helpers.after_host_stages(fn); helpers.on_exit(fn)  the job's own

What each pass_ helper takes and refuses is the service's to say (its spec.py's Passing). A HookSpec of
a process of its own (a test's) holds the spec itself, and what only the service can do it asks as the
hook's caller where its state names a client (SANDBOX).
"""
from __future__ import annotations

import os
import re
import socket

from common.host import warn
from services.sandbox.host.spec import Passing, Refused, Spec, component_of, volume_entry, workload  # noqa: F401  workload: a spec's entries as the port's

from .client import Error

MIRROR = "sandbox.mirror"  # in a spec's state: the run's mirror, once a hook asked for it
SANDBOX = "sandbox.client"  # in a spec's state: client(identity), the sandbox service as that caller of the run


class HookSpec(Spec):
    """A run's spec as its hooks' process holds it, with what they left to run later."""

    def __init__(self):
        super().__init__()
        self.afters: list = []   # after_host_stages: fn(), in the order registered
        self.exits: list = []    # on_exit: fn(), in the order registered
        self.state: dict = {}    # what the interfaces keep of the run between its hooks, each under a key of its own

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


class RemoteSpec(HookSpec):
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
    try:
        return getattr(client, op)(**args)
    except Error as e:
        raise Refused(e.message) from None


def listening(folder: str, name: str) -> int:
    """The descriptor of a unix socket listening as `name` (0600) in `folder`, reached by the folder's own
    descriptor: a path in an AF_UNIX address is at most 108 bytes."""
    at = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    server = socket.socket(socket.AF_UNIX)
    try:
        server.bind(f"/proc/self/fd/{at}/{name}")
        os.chmod(f"/proc/self/fd/{at}/{name}", 0o600)  # in a directory of 0700: no other user got to it before
        server.listen(64)
        return server.detach()
    except BaseException:
        server.close()
        raise
    finally:
        os.close(at)


class Helpers(Passing):
    """The helpers of one owner's hooks, in the run's spec `spec`: `who` names it in a refusal, `env`
    is its environment."""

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

    def _hand(self, op: str, *args, needed: bool = False):
        if needed and self.spec.remote(self) is None:  # a stage in a process of its own, whose spec says whose it is: the service all the same
            client = self._service(op)
            try:
                return getattr(client, op)(*args)
            except Error as e:
                raise Refused(e.message) from None
        return super()._hand(op, *args)

    # --- what only the service can do ----------------------------------------------------------

    def plugin_volume(self, name: str) -> str:
        """The plugin's own volume `name` for the run, made empty where there is none, for it to mount in containers it
        registers, or with pass_volume (SBX-37): kept until the run is deleted for good. What the service refuses raises
        its Error (`.kind`, `.message`)."""
        return self._service("plugin_volume").plugin_volume(name)

    def workspace_mirror(self) -> str:
        """The run's mirror of /workspace on this machine, a volume (MIR-08), made and mounted there by the first that asks:
        its name."""
        try:
            volume = self._service("workspace_mirror").workspace_mirror()
        except Error as e:
            raise Refused(e.message) from None
        if not self.spec.state.get(MIRROR):  # the run's hooks ask here alone: the first had it mounted
            self.spec.state[MIRROR] = volume
            self.spec.add(volume_entry(volume, "/workspace", False))
        return volume

    def pass_socket(self, name: str, container_dir: str) -> int:
        """A listening unix socket `name` for the run (mode 0600), made here in a directory of the run's own
        which the sandbox service makes and mounts read-only at `container_dir` in the container: its
        descriptor, the hook's to hand a process it starts (pass_fds) and to close (SBX-06). The hook binds
        no socket on the host itself."""
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
            raise Refused(f"{self.who}: pass_socket's name is 1 to 64 letters, digits, '.', '_' and '-', not {name!r}.")
        container_dir = str(container_dir)
        if not container_dir.startswith("/") or ":" in container_dir:
            raise Refused(f"{self.who}: '{container_dir}' is not an absolute path without ':'.")
        client = self.spec.client(self)
        if client is None:
            raise Refused(f"{self.who}: pass_socket needs the sandbox service, and the run is not open on it.")
        try:
            folder = client.pass_socket(name, container_dir)["dir"]
        except Error as e:
            raise Refused(e.message) from None
        try:
            server = listening(folder, name)
        except OSError as e:
            raise Refused(f"{self.who}: pass_socket could not listen on {name} in {folder}: {e.strerror or e}") from None
        self.spec.add(f"mount:ro:{container_dir}:{folder}")
        return server

    def pass_data_dir(self, container_dir: str, read_only: bool = False) -> str:
        """The project's data directory (~/.local/share/claude-sandbox/data/<project>), a volume
        which the sandbox service names after the run's project, makes where it is missing (0700) and
        mounts at `container_dir`, read-only where `read_only` is true, and read-only in every
        sibling container of the run (SBX-09): the volume's name. The hook hands no host path and makes
        nothing itself. A bad project name (DM-04) or a symbolic link on the way: refused (`.kind`)."""
        container_dir = str(container_dir)
        if not container_dir.startswith("/") or ":" in container_dir:
            raise Refused(f"{self.who}: '{container_dir}' is not an absolute path without ':'.")
        client = self.spec.client(self)
        if client is None:
            raise Refused(f"{self.who}: pass_data_dir needs the sandbox service, and the run is not open on it.")
        try:
            said = client.call("pass_data_dir", container_dir=container_dir, read_only=read_only is True)
        except Error as e:
            refused = Refused(e.message)
            refused.kind = e.kind
            raise refused from None
        self.spec.add_data_dir(said["volume"], container_dir, read_only is True)
        return said["volume"]

    def _service(self, what: str):
        client = self.spec.client(self)
        if client is None:
            raise Refused(f"{self.who}: {what} needs the sandbox service, and the run is not open on it.")
        return client

    def runtime(self, op: str, args: dict | None = None):
        """Operation `op` of the runtime port (ARCHITECTURE.md › The runtime port) on the user's own
        containers and images, with the fields `args`: its answer (SBX-11). What it could not do raises
        the service's Error (`.kind`: refused, not_found, failed; too_large: a command that printed more
        than 64 MiB; `.message`)."""
        return self._service("runtime").runtime(op, args)

    def register_container(self, spec: dict) -> str:
        """A container beside the sandbox (`spec`: a workload of the runtime port, but its networks: `outbound` true has the
        service give it a way out to the internet, over a network of its own, NET-04; `host_access` true, and not both, has the host's processes, the web UI server among them, reach it over one that leads nowhere, WEB-111;
        without either it is on none), started and
        tied to the run's session: the sandbox service removes it once the session ends (SBX-13, SBX-14). Its name."""
        return self._service("register_container").register_container(spec)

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
            except Exception as e:  # LOG-02, LOG-05: the run's user warned; the other exit hooks run all the same
                warn(component_of(self.who), f"its exit hook failed: {str(e) or 'it said not why'}; the other exit hooks run all the same")
        self.spec.exits.append(exit_hook)
