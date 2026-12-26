"""Layer 4, the credential proxy's typed wrappers on the service interface's client half (SVC-48:
CredentialProxy, a function per op of its daemon), and what any agent's or plugin's host hook declares routes
with. It hands the containers what they reach the routes by through the stage helpers (helpers.py).

    credential_proxy_serve(helpers, instance, routes)      # helpers: the hook's (helpers.py's Helpers)

asks the credential proxy's daemon (daemon.py, one per user, on the service interface) to serve those
routes as a route set of the run's own (`serve`, as the hook's plugin or agent of the run: CPX-01,
UPX-24), with the run's environment (its `${VAR}`s and proxy variables: CPX-02), and hands the
container nothing but the list of its routes, their containerEnv, and their
credentialEnv set to a placeholder: the keys, tokens and logins stay on the host. `instance` names it
(upstream-proxy, claude): the list is the file /run/credential-proxy/<instance>/routes, "<port> <route> <brief>" a line, by which
the container's forwarder (src/services/credproxy/container/credential-proxy.sh) has each route at its
loopback port. The route set is served until the run's exit hooks stop it, or the run closes.

A route (proxy.py says all it holds): {name, port, upstream, containers, containerEnv,
credentialEnv, allowMethods, allowPaths, auth, maxBodyBytes, localUrl, rewriteUrls, stream, brief}.
Its auth names an authentication (auth.credential, which the proxy asks the user's executor
for with each request) or an agent's or a plugin's provider (auth.provider, a .py file of theirs, with
auth.options): code that says what authenticates a request, e.g. a login it refreshes on this
machine, which the proxy runs as a job of the run's (CPX-03). Before they are served the routes are
taken as the proxy would take them, in a process of the run's own with its environment (provider.py
--check: each credential read, each provider loaded, a GCP token minted), so that one that cannot be
served stops the run while you watch (UPX-08, UPX-23).

A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
the default. Only a plugin's routes reach siblings (through sibling_pass); an agent's are the
sandbox's. A sibling takes the code the agent writes, so what it reaches the agent reaches too, one
restart later: give it different access, not more.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from common.host import say
from services.interface import wire

from .client import TOKEN_VARIABLE, Client, Error, Tunnel, token_of
from .provider import auth_file_in

SERVICE = "credproxy"  # its name, and its directory's (SVC-10)
CHECK = Path(__file__).resolve().parent / "provider.py"
PLACEHOLDER = "proxied-on-the-host"
INSTANCE = re.compile(r"[a-z0-9][a-z0-9-]*")
OPEN = "credproxy.open"  # in a run's spec's state: what opens the run on the credential proxy, where it is not yet


class CredentialProxy:
    """The credential proxy, as caller `token` (None: the driver), in `env`'s HOME."""

    def __init__(self, token: str | None = None, env=None):
        self.client = Client(SERVICE, token, env)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, env: dict, user: dict | None = None) -> dict:
        """`user`: {settings_dir, host_files}: where the user's own files are, as the run's plan names them; and `entries`, the
        authentications its configuration names, which its routes may use (CPX-09)."""
        return self.client.call("open_run", run=run, env=env, user=user)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    # --- a run's plugin's or agent's -----------------------------------------------------------

    def serve(self, name: str, routes: list, env: dict) -> dict:
        return self.client.call("serve", name=name, routes=list(routes), env=dict(env))

    def stop(self, name: str) -> None:
        self.client.call("stop", name=name)

    # --- a run's container's -------------------------------------------------------------------

    def tunnel(self, name: str, route: str) -> Tunnel:
        """HTTP on that route of that route set of the caller's run (CPX-07). In a container the forwarder opens them itself
        (src/services/credproxy/container/forward.py)."""
        return self.client.tunnel("tunnel", name=name, route=route)


def service(helpers) -> CredentialProxy:
    """The credential proxy as the hook's plugin or agent of the run (SVC-25), the run opened on it
    first where it is not yet (a stage of a process of its own, a test's)."""
    opener = helpers.spec.state.get(OPEN)
    if opener is not None:
        opener()
    try:
        return CredentialProxy(token_of(helpers.identity(), helpers.env), helpers.env)
    except Error as e:
        helpers.die(e.message)


def credential_proxy_serve(helpers, instance: str, routes) -> None:
    """The route set `instance` of `routes` (a list of them, or its JSON) served for the run, and which
    they are, their containerEnv and credentialEnv handed the sandbox, and a sibling where the owner
    may hand one anything."""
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
    # The routes taken as the proxy takes them, with the run's environment and today's credentials
    # (UPX-08, UPX-23): in a process of their own, as the run's environment is not this one's. It has the caller's token (SVC-32): a
    # provider that reads the user's login asks the agent service for it (AGS-13).
    auth_file = auth_file_in(env) or ""
    args = ["--auth-file", auth_file] if auth_file else []
    check = subprocess.run([sys.executable, str(CHECK), *args, "--check", "/dev/stdin"], input=text,
                           env={**env, **_token(helpers)}, capture_output=True, text=True, check=False)
    if check.returncode:
        helpers.die(f"{_which(helpers, instance)}the routes cannot be served.\n{check.stdout}{check.stderr}")

    proxy = service(helpers)
    try:
        served = proxy.serve(instance, parsed, {k: v for k, v in env.items() if isinstance(v, str)})
    except Error as e:
        helpers.die(f"{_which(helpers, instance)}the credential proxy: {e.message}")

    def stop():
        # The run is over (its exit hooks run once the container is gone): its route set goes.
        try:
            proxy.stop(instance)
        except Error:
            pass  # the run's close stops it as well
    helpers.on_exit(stop)

    _hand(helpers, "sandbox", instance, served.get("sandbox"), parsed, False)
    if siblings:
        # Siblings (dev-server's demo) take their own routes, not a copy of the sandbox's.
        helpers.sibling_pass()
        _hand(helpers, "siblings", instance, served.get("siblings"), parsed, True)

    names = [r.get("name") + ("" if _containers(r) == "both" else f" ({_containers(r)})") for r in parsed]
    say(f"🔒 {instance}: {', '.join(names)} proxied from the host")


def _token(helpers) -> dict:
    """The variable a process the hook starts finds the hook's token in; none where it was handed none (a stage of a test's own)."""
    try:
        return {TOKEN_VARIABLE: token_of(helpers.identity(), helpers.env)}
    except Error:
        return {}


def _which(helpers, instance: str) -> str:
    """Which proxy a refusal is of: its instance, but where it is its owner's own name, which the
    refusal names already ("Agent 'claude': …")."""
    owner = helpers.spec.owner
    return "" if owner is not None and owner.key == instance else f"{instance}: "


def _containers(route: dict) -> str:
    return route.get("containers") or "both"


def _hand(helpers, kind: str, instance: str, served: list | None, routes: list, sibling: bool) -> None:
    """What the routes for those containers (`kind`: their .containers, both by default) hand them,
    through the pass_ helpers, or for siblings through sibling_pass so the sandbox never sees them.
    `served`: those routes, as the credential proxy has them."""
    mine = [r for r in routes if _containers(r) in (kind, "both")]
    if not mine or not served:
        return

    def hand(helper, *args):
        if sibling:
            helpers.sibling_pass(helper, *args)
        else:
            getattr(helpers, helper)(*args)
    # A route without a port has none in the container either.
    hand("pass_files", f"{wire.ROUTES}/{instance}", {"routes": "".join(f"{r['port']} {r['name']} {int(r['brief'])}\n" for r in served if r["port"])})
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
