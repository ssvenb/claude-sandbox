"""Layer 3, the credential proxy service, host side: what any agent's or plugin's host hook declares
routes with. It hands the sandbox its sockets through the sandbox service's stage helpers (spec.py).

    credential_proxy_serve(helpers, instance, routes)      # helpers: the hook's (spec.py's Helpers)

starts (or shares) one credential-injecting reverse proxy (proxy.py, beside this file) for those
routes, on YOUR machine, and hands the container nothing but the unix sockets it listens on, the
routes' containerEnv, and their credentialEnv set to a placeholder: the keys, tokens and logins stay
with the proxy. `instance` names it (upstream-proxy, claude): the sockets are mounted read-only at
/run/credential-proxy/<instance>, where the container's forwarder
(src/services/credproxy/container/credential-proxy.sh) bridges each to its loopback port.

A route (proxy.py says all it holds): {name, port, upstream, containers, containerEnv,
credentialEnv, allowMethods, allowPaths, auth, maxBodyBytes, localUrl, rewriteUrls, stream, brief}.
Its auth names an authentication (auth.credential, which the proxy reads from auth.json in
SANDBOX_SETTINGS_DIR itself) or an agent's or a plugin's provider (auth.provider, a .py file of theirs, with
auth.options): code that says what authenticates a request, e.g. a login it refreshes on this
machine.

A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
the default. Only a plugin's routes reach siblings (through sibling_pass); an agent's are the
sandbox's. A sibling takes the code the agent writes, so what it reaches the agent reaches too, one
restart later: give it different access, not more.

One proxy per project and routes: every sandbox launched from this checkout with these routes
shares it, the first run starts it and the last one to exit stops it (each run that uses it is a
file in its users/, named after the run's process). A changed config gets a proxy of its own; one a
killed run left behind is swept by the next.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

PROXY_PY = Path(__file__).resolve().parent / "proxy.py"
MOUNT = "/run/credential-proxy"
PLACEHOLDER = "proxied-on-the-host"
INSTANCE = re.compile(r"[a-z0-9][a-z0-9-]*")
_VARIABLE = re.compile(r"\$\{([^}]*)\}")
WAIT, TICK = 50, 0.1  # looks at the sockets while the proxy starts, and the time between two


def credential_proxy_serve(helpers, instance: str, routes) -> str:
    """The proxy for `routes` (a list of them, or its JSON) started or shared, and its sockets and
    their containerEnv and credentialEnv handed the sandbox, and a sibling where the owner may hand
    one anything: its directory (its routes.json, proxy.log, users/)."""
    if not isinstance(instance, str) or not INSTANCE.fullmatch(instance):
        helpers.die(f"'{instance}' is not a credential proxy's name (lowercase letters, digits and '-').")
    text = routes if isinstance(routes, str) else json.dumps(routes)
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if not isinstance(parsed, list) or not parsed or not all(isinstance(r, dict) for r in parsed):
        helpers.die("credential_proxy_serve takes a non-empty JSON array of routes.")
    owner = helpers.spec.owner
    siblings = owner is not None and owner.siblings
    # Siblings take a plugin's routes through sibling_pass, which an agent's host stage has not.
    if not siblings and any(_containers(r) != "sandbox" for r in parsed):
        helpers.die(f"only a plugin's routes reach the run's other containers: give each of '{instance}' "
                    '"containers": "sandbox".')

    env = helpers.env
    # A route's auth.credential names an entry of your authentications, which the proxy reads itself:
    # no key ever passes through the run's environment, one stray pass_env away from the container.
    auth_file = os.path.join(env["SANDBOX_SETTINGS_DIR"], "auth.json") if env.get("SANDBOX_SETTINGS_DIR") else ""
    args = ["--auth-file", auth_file] if auth_file else []
    key = hashlib.sha256("".join(f"{line}\n" for line in (instance, env.get("REPO_URL") or "",
                                                         auth_file, text)).encode()).hexdigest()[:12]
    tmp = Path(env.get("TMPDIR") or "/tmp")
    prefix = f"credential-proxy-{os.getuid()}-"
    directory = tmp / f"{prefix}{key}"
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    if not _mine(directory):
        helpers.die(f"{_which(helpers, instance)}'{directory}' is not yours; remove it and run again.")

    # A killed run under another config (an edited route, a different checkout) leaves its proxy
    # orphaned in a dir no later run of that key visits. Sweep them all; a dir whose lock is busy
    # belongs to a run starting or exiting right now, which settles it itself.
    for other in sorted(tmp.glob(f"{prefix}*")):
        if other == directory or not other.is_dir() or not _mine(other):
            continue
        with _locked(other, wait=False) as held:
            if held:
                reap(other)

    with _locked(directory):
        prune(directory)
        pid = _pid(directory)
        if pid and _alive(pid):
            # The proxy took the routes when it started; this run checks them as a start would, with
            # its own environment and today's credentials (UPX-08, UPX-23): a token the proxy keeps
            # from before says nothing of a login or a grant gone since.
            check = subprocess.run([sys.executable, str(PROXY_PY), *args, "--check", "/dev/stdin"], input=text,
                                   env=env, capture_output=True, text=True, check=False)
            if check.returncode:
                helpers.die(f"{_which(helpers, instance)}the routes cannot be served.\n{check.stdout}{check.stderr}")
            print(f"♻️  {instance}: sharing the proxy of this project's other running sandbox(es)", flush=True)
        else:
            (directory / "sockets").mkdir(mode=0o755, exist_ok=True)  # proxy.py makes sandbox/ and siblings/ in it
            # proxy.py takes a file; keep the routes out of the process table. The proxy logs a line
            # per request; the run shares its terminal with the agent's TUI, so that goes to a file.
            (directory / "routes.json").write_text(text)
            with open(directory / "proxy.log", "wb") as log:
                pid = subprocess.Popen([sys.executable, str(PROXY_PY), *args, str(directory / "routes.json"),
                                        str(directory / "sockets")], env=env, stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, start_new_session=True).pid
            (directory / "proxy.pid").write_text(f"{pid}\n")
        users = directory / "users"
        users.mkdir(mode=0o700, exist_ok=True)
        (users / str(os.getpid())).touch()  # one file per run using the proxy, named after its process
        # The exit hooks run once the container is gone.
        helpers.on_exit(lambda: release(directory))

    # Wait for every socket rather than racing the container.
    sockets = [f"{c}/{r.get('name')}.sock" for r in parsed
               for c in (("sandbox", "siblings") if _containers(r) == "both" else (_containers(r),))]
    for _ in range(WAIT):
        if all((directory / "sockets" / s).is_socket() for s in sockets):
            break
        if not _alive(pid):
            helpers.die(f"{_which(helpers, instance)}the proxy exited during startup.\n{_log(directory)}")
        time.sleep(TICK)
    else:
        helpers.die(f"{_which(helpers, instance)}sockets did not appear in {directory}/sockets.\n{_log(directory)}")

    _hand(helpers, "sandbox", instance, directory, parsed, False)
    if siblings:
        # Siblings (dev-server's demo) take their own routes, not a copy of the sandbox's.
        helpers.sibling_pass()
        _hand(helpers, "siblings", instance, directory, parsed, True)

    names = [r.get("name") + ("" if _containers(r) == "both" else f" ({_containers(r)})") for r in parsed]
    print(f"🔒 {instance}: {', '.join(names)} proxied from the host", flush=True)
    return str(directory)


def _which(helpers, instance: str) -> str:
    """Which proxy a refusal is of: its instance, but where it is its owner's own name, which the
    refusal names already ("Agent 'claude': …")."""
    owner = helpers.spec.owner
    return "" if owner is not None and owner.key == instance else f"{instance}: "


def _containers(route: dict) -> str:
    return route.get("containers") or "both"


def _hand(helpers, kind: str, instance: str, directory: Path, routes: list, sibling: bool) -> None:
    """What the routes for those containers (`kind`: their .containers, both by default) hand them,
    through the pass_ helpers, or for siblings through sibling_pass so the sandbox never sees them.
    Each gets a socket directory of its own: a sandbox that could connect to a route meant for the
    demo alone would have that route's access too."""
    mine = [r for r in routes if _containers(r) in (kind, "both")]
    if not mine:
        return

    def hand(helper, *args):
        if sibling:
            helpers.sibling_pass(helper, *args)
        else:
            getattr(helpers, helper)(*args)
    # Read-only: the directory is shared by the project's running sandboxes, and one that could swap
    # a socket there for its own would sit between the others and the proxy. Connecting needs no
    # write. The routes file in it (proxy.py's) tells the forwarder which port is which socket.
    hand("pass_mount", directory / "sockets" / kind, f"{MOUNT}/{instance}", "ro")
    # Each route declares the env the container should see: endpoints pointed at loopback, and
    # placeholder credentials for SDKs that insist on one. The real values never leave this host.
    for route in mine:
        for name, value in (route.get("containerEnv") or {}).items():
            hand("pass_value", name, expand(value if isinstance(value, str) else json.dumps(value), helpers.env))
    # credentialEnv: the variables an SDK insists on holding a key in. The proxy adds the real one,
    # so the container only ever gets a fixed placeholder: nothing to configure, nothing to leak.
    for route in mine:
        for name in route.get("credentialEnv") or []:
            hand("pass_value", name, PLACEHOLDER)


def expand(value: str, env: dict) -> str:
    """${VAR} in a containerEnv value, from the run's environment, so a non-secret setting the host
    already has (a deployment name, an api version) need not be repeated. This DOES put that value
    in the container: naming a credential here defeats the proxy, so don't. One without its `}` is
    kept as it is, but its `${`."""
    out, rest = "", value
    while "${" in rest:
        before, _, after = rest.partition("${")
        out += before
        if "}" not in after:
            return out + after
        name, _, rest = after.partition("}")
        out += env.get(name, "")
    return out + rest


def release(directory: Path) -> None:
    """This run is done with the proxy in `directory` (an exit hook)."""
    with _locked(directory):
        (directory / "users" / str(os.getpid())).unlink(missing_ok=True)
        reap(directory)


def prune(directory: Path) -> None:
    """A run killed before its exit hook leaves its file behind; a dead pid holds nothing."""
    for user in (directory / "users").glob("*"):
        if not (user.name.isdigit() and _alive(int(user.name))):
            user.unlink(missing_ok=True)


def reap(directory: Path) -> None:
    """Stops the proxy in `directory` once no live run uses it. The caller holds its lock."""
    prune(directory)
    if any((directory / "users").glob("*")):
        return
    pid = _pid(directory)
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    # Everything but the lock, which a run starting right now may already be waiting on.
    for entry in directory.iterdir():
        if entry.name == "lock":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


class _locked:
    """`directory`'s lock held (flock on its lock file) for the block; `wait=False`: only if it is
    free at once, which the block is told (True: held)."""

    def __init__(self, directory: Path, wait: bool = True):
        self.path, self.wait, self.fd = directory / "lock", wait, None

    def __enter__(self) -> bool:
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return False
        except BaseException:
            os.close(self.fd)
            self.fd = None
            raise
        return True

    def __exit__(self, *exc) -> None:
        if self.fd is not None:
            os.close(self.fd)  # the lock with it


def _mine(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    return not path.is_symlink() and st.st_uid == os.getuid()


def _pid(directory: Path) -> int | None:
    try:
        text = (directory / "proxy.pid").read_text().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # one of this process's own that ended is no proxy, though not yet reaped
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def _log(directory: Path) -> str:
    try:
        return (directory / "proxy.log").read_text(errors="replace")
    except OSError:
        return ""
