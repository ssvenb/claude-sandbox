"""upstream-proxy's host side: the project's routes, served by the core credential proxy
(credential_proxy_serve, src/services/credproxy/host/serve.py): one credential-injecting
reverse proxy on YOUR machine, the container handed nothing but the unix sockets it listens on — the
API keys stay with the proxy and never reach the container (UPX-07, UPX-30).

Routes are the project's, from its file: what its code calls, on which port, with which credential
and which methods and paths:

  { "plugins": { "upstream-proxy": { "routes": [ {"name": "llm", "port": 8082, "upstream": …,
                                                  "auth": {…}, "allowMethods": […]} ] } } }

A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
the default. A sibling takes the code the agent writes, so what it reaches the agent reaches too,
one restart later: give it different access, not more.

No routes → the plugin does nothing, which is why it can stay on by default; but a leftover `grants`
(retired in its manifest, so that it runs the plugin all the same) stops the run (UPX-32).
"""
import subprocess

NAME = "upstream-proxy"
AUTH_KEYS = {"credential", "header", "accessBoundary"}


def register(api):
    api.on_start(start)


def start(run):
    file = run.env.get("PROJECT_CONFIG_FILE", "")
    routes = run.config(".routes", [])
    if not isinstance(routes, list):
        run.die(f".plugins[\"upstream-proxy\"].routes in '{file}' must be an array.")
    # Grants once held a route's credential, methods and paths. A route started without them would
    # relay every method and path unauthenticated, so a file that still has them is refused, not half-read.
    if run.config(".grants", None) is not None:
        run.die(f"grants are gone: in '{file}', move each grant's auth, allowMethods and allowPaths onto the "
                "route it names, then delete .plugins[\"upstream-proxy\"].grants.")
    if not routes:
        print(f"ℹ️  upstream-proxy: no routes configured in '{file}'; nothing proxied.", flush=True)
        return
    # A project's route names a credential, never a provider: a provider is code the proxy runs on
    # this machine, an agent's or a plugin's to declare, not a project file's.
    if not all(only_a_credential(route) for route in routes):
        run.die(f"a route's auth in '{file}' holds only credential, header and accessBoundary.")
    run.credential_proxy_serve("upstream-proxy", routes_text(run.env))


def routes_text(env) -> str:
    """The routes as jq -c writes them from the configuration: the
    proxy is keyed on their text, which a project's runs share it by, so jq writes it, not Python."""
    done = subprocess.run(["jq", "-c", "--arg", "p", NAME, "(.plugins[$p] // {}) | (.routes)"],
                          input=env.get("PROJECT_CONFIG_JSON") or "", capture_output=True, text=True,
                          encoding="utf-8", check=False)
    if done.returncode:
        raise RuntimeError(f"jq: {done.stderr.strip()}")
    return done.stdout.removesuffix("\n")


def only_a_credential(route) -> bool:
    """Whether a route's auth (none, null and false alike) is an object of AUTH_KEYS alone."""
    if not isinstance(route, dict):
        return False
    auth = route.get("auth")
    auth = {} if auth is None or auth is False else auth
    return isinstance(auth, dict) and set(auth) <= AUTH_KEYS
