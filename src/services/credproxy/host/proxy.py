#!/usr/bin/env python3
"""The core credential proxy: credential-injecting reverse proxies, one per route, each on its own
unix socket. Any agent or plugin declares routes for it (src/services/credproxy/host/serve.py's
credential_proxy_serve): upstream-proxy the project's, the claude agent Anthropic's.

Runs on the HOST, where the long-lived secrets live. The container gets only the sockets, so the
agent can *use* an upstream API without ever holding the key that authenticates to it.

Usage: proxy.py [--auth-file FILE] <routes.json> <socket-dir>
       proxy.py [--auth-file FILE] --check <routes.json>   (the routes taken as a start would, then exit)
       proxy.py --provide PROVIDER OPTIONS     a provider's job of the credential proxy's daemon (daemon.py),
                                               where the run's open_run named no job command: its
                                               headers, one JSON line (provide())

One proxy serves every sandbox of a project at once: run.sh starts it for the first and stops it
after the last, and it outlives the terminal of the run that started it.

--auth-file is your authentications (~/.config/claude-sandbox/auth.json), where a route's
`auth.credential` is looked up. It is read by THIS process alone, so a key never enters run.sh's
environment, where a later plugin's pass_env could forward it into the container; again on every
request (a new key takes effect at once); and refused unless only its owner can read it.

Each route in routes.json:
  name           socket basename (<socket-dir>/<container>/<name>.sock)
  containers     which containers reach it: sandbox (the agent's), siblings (the run's other
                 containers beside it, dev-server's demo) or both (default). Each gets a socket in
                 <socket-dir>/sandbox or <socket-dir>/siblings, and only its own directory is
                 mounted into each kind of container.
  upstream       scheme://host[:port] every request is forwarded to
  allowMethods   HTTP methods the proxy will relay (default: every method)
  allowPaths     path prefixes the proxy will relay, matched on whole segments; a path with a
                 dot segment (even percent-encoded) is always refused (default: every path)
  auth           how the credential is injected, see _Injector below: a credential named in the
                 authentications file, or a provider of an agent's or a plugin's
  maxBodyBytes   request body cap (default 8 MiB)
  port           loopback port the container reaches this route on, used to derive localUrl
  localUrl       what the sandbox calls this upstream (default http://127.0.0.1:<port>)
  rewriteUrls    rewrite localUrl <-> upstream in bodies and headers (default true)
  stream         relay the response as it arrives rather than once it is complete (default
                 false): server-sent events, an API's streamed answers; never rewritten
  brief          whether the agent's briefing lists the route (default true)

Each <socket-dir>/<container>/ holds, beside the sockets, a `routes` file: a line "<port> <name>
<brief 1|0>" per route of a port, which the container's forwarder
(src/services/credproxy/container/credential-proxy.sh) reads — it is mounted read-only.

The rewrite keeps the real endpoint, not just the credential, on the host: the container knows only
the dummy localUrl, which is swapped for the upstream on the way out and swapped back on the way
in. Anything outside the method/path allowlists is refused with 403 without touching the upstream,
so the proxy is a capability boundary as well as a secrecy one.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
import re
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

DEFAULT_MAX_BODY = 8 * 1024 * 1024
TIMEOUT = 120
STREAM_TIMEOUT = 600  # a streamed answer may idle between events far longer than a plain one takes
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")  # its socket's name, bound through its directory's descriptor
# Where a provider may be: an agent's or a plugin's own code, in this checkout. A provider is code run
# in this process; a route's file names one, and only the stages, never a project's file, write it.
SANDBOX = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))))
PROVIDER_ROOTS = tuple(os.path.join(SANDBOX, d) + os.sep for d in ("agents", "plugins"))

# Hop-by-hop headers, plus the ones we own: the client's idea of Host and of authentication is
# never forwarded — that is the whole point.
STRIP_REQUEST_HEADERS = {
    "host", "authorization", "api-key", "x-api-key", "connection", "keep-alive",
    "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade",
    # Dropped so the upstream answers in plain text: we rewrite URLs in the response body, and a
    # compressed body would sail through unchanged (Content-Encoding is stripped on the way back).
    "accept-encoding",
}

# Only bodies we can safely search-and-replace as text get rewritten; images and octet-streams are
# forwarded byte for byte.
REWRITABLE_TYPES = ("application/json", "application/xml", "application/javascript",
                    "application/x-www-form-urlencoded", "text/", "+json", "+xml")
STRIP_RESPONSE_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
    "transfer-encoding", "upgrade", "content-encoding", "content-length",
}


def log(msg: str) -> None:
    print(f"[credential-proxy] {msg}", file=sys.stderr, flush=True)


def _rewritable(content_type: str) -> bool:
    ct = content_type.split(";", 1)[0].strip().lower()
    return bool(ct) and any(marker in ct for marker in REWRITABLE_TYPES)


AUTH_FILE = None  # --auth-file


def auth_file_in(env) -> str | None:
    """The authentication file of the settings directory a host stage is handed (AUTH-01, AUTH-24)."""
    return os.path.join(env["SANDBOX_SETTINGS_DIR"], "auth.json") if env.get("SANDBOX_SETTINGS_DIR") else None


USABLE = ("api-key", "oauth2-client", "gcp-service-account")


def credential(name: str, usable: tuple = USABLE, required: dict | None = None, auth_file: str | None = None) -> dict:
    """The entry called `name` in the authentications file (`auth_file`, else AUTH_FILE), of a type a
    route can use (a provider names its own `usable` types, and the fields each `required`)."""
    auth_file = auth_file or AUTH_FILE
    if not auth_file:
        raise ValueError(f"auth.credential '{name}' needs the authentications file (--auth-file)")
    try:
        if os.stat(auth_file).st_mode & 0o077:
            raise ValueError(f"{auth_file} holds keys: make it readable by you alone (chmod 600 {auth_file})")
        with open(auth_file, encoding="utf-8") as fh:
            entries = json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError(f"auth.credential '{name}': {e}") from None
    entry = entries.get(name) if isinstance(entries, dict) else None
    if not isinstance(entry, dict):
        raise ValueError(f"auth.credential '{name}': {auth_file} has no authentication of that name")
    if entry.get("type") not in usable:
        raise ValueError(f"auth.credential '{name}' is a {entry.get('type')}; a route takes an {', '.join(usable)}")
    needed = {"api-key": ["key"], "oauth2-client": ["tokenUrl", "clientId", "clientSecret"]} if required is None else required
    for key in needed.get(entry["type"], []):
        if not entry.get(key):
            raise ValueError(f"auth.credential '{name}' lacks {key}")
    return entry


def credential_file(name: str, auth_file: str | None = None) -> str:
    """Where the entry `name`'s credentialFile is kept, in place or not: <the authentications
    file's directory>/auth-files/<name>/credential (src/interfaces/driver/host/auth.py's file_path)."""
    return os.path.join(os.path.dirname(auth_file or AUTH_FILE or ""), "auth-files", name, "credential")


def put_login(path: str, key: str, value: dict, entry: str | None = None, lock: int | None = None) -> None:
    """For a provider that refreshed the user's login (AGT-12, AGT-29), in a provider's job: `value`
    written as `key` (or as `key`'s `entry`) of the login file `path`, its other keys kept, by the
    agent service (AGS-08, AGS-09), as the caller this job's token names (the agent of the run).
    `lock`: the descriptor of the file's directory whose lock the provider holds, handed over so that
    the service writes under that same lock. Raises the service's Error where it could not."""
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
    if src not in sys.path:
        sys.path.insert(0, src)
    from services.interface.client import Client, own_token  # noqa: PLC0415 - a provider's job alone gets here

    args = {"path": str(path), "key": key, "value": value, "entry": entry}
    _, fds = Client("agent", own_token()).exchange("agent_login_put", args, [] if lock is None else [lock])
    for fd in fds:
        os.close(fd)


def provide(path: str, options: dict) -> dict:
    """A route's provider (an agent's or a plugin's code) run in this process, a job of the credential
    proxy's (CPX-03), with the run's environment and the caller's token: {headers, reuse?, files?},
    `reuse` and `files` where the provider says how long its headers hold (its `reuse()`: {seconds,
    files}) until a file it names changes (a new login, AGT-13)."""
    global AUTH_FILE
    AUTH_FILE = auth_file_in(os.environ)
    given = load_provider(path, options)
    answer = {"headers": {str(k): str(v) for k, v in dict(given.headers()).items()}}
    reuse = getattr(given, "reuse", None)
    said = reuse() if callable(reuse) else None
    if isinstance(said, dict):
        answer["reuse"] = said.get("seconds")
        answer["files"] = [str(f) for f in said.get("files") or [] if f]
    return answer


def _provide_job(path: str, options: str) -> int:
    """`proxy.py --provide PATH OPTIONS`: provide()'s answer, one JSON line on stdout; what failed, on
    stderr, exit status 1 (SVC-46). What the provider prints goes to stderr: stdout is the answer's."""
    answer = os.dup(1)
    os.dup2(2, 1)
    try:
        text = json.dumps(provide(path, json.loads(options)))
    except BaseException as e:  # noqa: BLE001 - its first line is what the service says
        sys.stderr.write((str(e) or type(e).__name__).rstrip("\n") + "\n")
        sys.stderr.flush()
        return 1
    finally:
        sys.stdout.flush()
    os.write(answer, (text + "\n").encode())
    os.close(answer)
    return 0


_VARIABLE = re.compile(r"\$(?:([A-Za-z_][A-Za-z0-9_]*)|\{([^}]*)\})")


def expand_vars(value: str, env) -> str:
    """$VAR and ${VAR} in `value` from `env` (os.path.expandvars, but of the environment named): one
    `env` has not is kept as it is."""
    def one(m):
        name = m.group(1) or m.group(2)
        return env[name] if name in env else m.group(0)
    return _VARIABLE.sub(one, value)


def proxy_for(url: str, env) -> str | None:
    """The proxy `env` names for `url` (its scheme's `<scheme>_proxy`, lower-case first, as urllib
    takes them), None where it names none or its no_proxy names the url's host (UPX-41)."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    proxy = env.get(f"{scheme}_proxy") or env.get(f"{scheme.upper()}_PROXY")
    if not proxy:
        return None
    no = env.get("no_proxy") or env.get("NO_PROXY") or ""
    if no and urllib.request.proxy_bypass_environment(parts.netloc, {"no": no}):
        return None
    return proxy


class _Proxied(urllib.request.BaseHandler):
    """Every request through `proxy` (urllib's ProxyHandler, but without its look at this process's
    own no_proxy: whether to go through it is the route set's environment's to say)."""
    handler_order = 100

    def __init__(self, proxy: str):
        self.proxy = proxy

    def http_open(self, req):
        return self._through(req)

    def https_open(self, req):
        return self._through(req)

    def _through(self, req):
        kind, user, password, hostport = urllib.request._parse_proxy(self.proxy)
        if user and password:
            import base64  # noqa: PLC0415
            creds = f"{urllib.parse.unquote(user)}:{urllib.parse.unquote(password)}"
            req.add_header("Proxy-authorization", "Basic " + base64.b64encode(creds.encode()).decode("ascii"))
        original = req.type
        req.set_proxy(urllib.parse.unquote(hostport), kind or original)
        return None  # the handler of the request's own scheme opens it, now through the proxy


def opener_for(upstream: str, env=None):
    """How a route's requests go out (its credential to its upstream alone): no redirect followed,
    through the proxy `env` names for the upstream (UPX-41), else straight; TLS trusting what env's
    SSL_CERT_FILE or SSL_CERT_DIR name where it names either. `env` None: this process's own."""
    if env is None:
        return lambda *args, **kwargs: _open(*args, **kwargs)  # this module's, as it is when asked
    handlers = [_NoRedirect, urllib.request.ProxyHandler({})]
    proxy = proxy_for(upstream, env)
    if proxy:
        handlers.append(_Proxied(proxy))
    if env.get("SSL_CERT_FILE") or env.get("SSL_CERT_DIR"):
        import ssl  # noqa: PLC0415
        context = ssl.create_default_context()
        try:
            context.load_verify_locations(cafile=env.get("SSL_CERT_FILE") or None, capath=env.get("SSL_CERT_DIR") or None)
        except (OSError, ssl.SSLError):
            pass
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers).open


def load_provider(path: str, options: dict):
    """A provider: the Python file at `path`, an agent's or a plugin's, whose
    `provider(options, core)` returns what has a `headers()` (the headers that authenticate a
    request; it is asked again for every request, and caches, refreshes and locks as it needs).
    `core` is this module: its credential(), log() and TIMEOUT. Raises ValueError for a bad
    configuration, at startup."""
    real = os.path.realpath(path) if isinstance(path, str) else ""
    if not (real.endswith(".py") and real.startswith(PROVIDER_ROOTS) and os.path.isfile(real)):
        raise ValueError(f"auth.provider {path!r} is not a provider of an agent's or a plugin's "
                         f"(a .py file under {' or '.join(PROVIDER_ROOTS)})")
    name = "credential_provider_" + hashlib.sha256(real.encode()).hexdigest()[:12]
    spec = importlib.util.spec_from_file_location(name, real)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "provider", None)):
        raise ValueError(f"auth.provider {path!r} has no provider(options, core)")
    if not isinstance(options, dict):
        raise ValueError("auth.options must be an object")
    return module.provider(options, sys.modules[__name__])


class _Injector:
    """Turns a route's `auth` block into the headers that authenticate to the upstream: the type of
    the credential it names says how — an api-key as it is (in `header`, else as a bearer token),
    an oauth2-client's or a gcp-service-account's minted token as a bearer token. Or, instead of a
    credential, a `provider` (with its `options`): an agent's or a plugin's code that says itself."""

    def __init__(self, spec: dict, auth_file: str | None = None, provider=None, opener=None, env=None):
        self.spec = spec
        self.name = spec.get("credential")
        self.auth_file = auth_file  # None: AUTH_FILE
        self.open = opener  # how the tokens it mints are asked for (None: urlopen, this process's own way)
        self.env = env  # where a GCP login is looked for (None: this process's own)
        self._lock = threading.Lock()
        self._token = None
        self._expires = 0.0
        self.provider = None
        if spec.get("provider") is not None:
            if self.name:
                raise ValueError("auth takes a credential or a provider, not both")
            if not isinstance(spec.get("options") or {}, dict):
                raise ValueError("auth.options must be an object")
            # `provider(path, options)`: what has headers(); in this process unless one is named
            # (the credential proxy's daemon names one that runs it as a job: CPX-03, CPX-05).
            self.provider = (provider or load_provider)(spec["provider"], spec.get("options") or {})

    def kind(self) -> str:
        if self.provider is not None:
            return "provider"
        return credential(self.name, auth_file=self.auth_file)["type"] if self.name else "none"

    def headers(self) -> dict:
        if self.provider is not None:
            return dict(self.provider.headers())
        if not self.name:
            return {}
        entry = credential(self.name, auth_file=self.auth_file)
        if entry["type"] == "api-key":
            header = self.spec.get("header")
            return {header: str(entry["key"])} if header else {"Authorization": f"Bearer {entry['key']}"}
        if entry["type"] == "oauth2-client":
            return {"Authorization": f"Bearer {self._oauth_token(entry)}"}
        return {"Authorization": f"Bearer {self._gcp_token(entry)}"}

    def _oauth_token(self, entry: dict) -> str:
        with self._lock:
            if self._token and time.time() < self._expires:
                return self._token
            payload = {
                "grant_type": "client_credentials",
                "client_id": entry["clientId"],
                "client_secret": entry["clientSecret"],
            }
            if entry.get("audience"):
                payload["audience"] = entry["audience"]
            req = urllib.request.Request(
                entry["tokenUrl"],
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with (self.open or urllib.request.urlopen)(req, timeout=TIMEOUT) as resp:
                body = json.load(resp)
            self._token = body["access_token"]
            # Renew a minute early so an in-flight request never rides an expiring token.
            self._expires = time.time() + int(body.get("expires_in", 3600)) - 60
            log(f"minted upstream token, valid ~{int(self._expires - time.time())}s")
            return self._token


    def _gcp_token(self, entry: dict) -> str:
        """A Google access token for the entry's `serviceAccount` (none: the host's own account),
        minted with the entry's credentialFile where it is in place, else the host's application default
        credentials (`gcloud auth application-default login`).

        The host identity needs roles/iam.serviceAccountTokenCreator on the service account, which
        in turn holds only the roles the sandbox should have (e.g. storage.objectViewer on one
        bucket). An optional `accessBoundary` (a Credential Access Boundary, Cloud Storage only)
        downscopes the token further via Google's STS, so even a broadly-granted account yields a
        token good for just the listed buckets/prefixes. Nothing here ever leaves the host.
        """
        with self._lock:
            if self._token and time.time() < self._expires:
                return self._token
            # Imported here: only GCP routes need it (tests/e2e runs this file on the image's own python).
            import google.auth
            import google.auth.exceptions
            import google.auth.transport.requests
            from google.auth import impersonated_credentials
            account = entry.get("serviceAccount", "")
            scopes = ["https://www.googleapis.com/auth/cloud-platform"]
            file = credential_file(self.name, self.auth_file)
            env = self.env
            adc = env.get("GOOGLE_APPLICATION_CREDENTIALS") if env is not None else None
            try:
                if os.path.isfile(file):  # the entry's credentialFile, in place: instead of your login
                    creds, _ = google.auth.load_credentials_from_file(file, scopes=scopes)
                elif adc:  # the route set's environment's application default credentials
                    creds, _ = google.auth.load_credentials_from_file(adc, scopes=scopes)
                else:
                    creds, _ = google.auth.default(scopes=scopes)
                if account:
                    creds = impersonated_credentials.Credentials(source_credentials=creds, target_principal=account,
                                                                 target_scopes=scopes)
                creds.refresh(google.auth.transport.requests.Request(session=_session(env)))
            except google.auth.exceptions.GoogleAuthError as e:
                raise RuntimeError(f"no Google token{' for ' + account if account else ''} "
                                   f"(gcloud auth application-default login?): {e}") from e
            token = creds.token
            lifetime = int(creds.expiry.replace(tzinfo=datetime.timezone.utc).timestamp() - time.time()) if creds.expiry else 3600
            boundary = self.spec.get("accessBoundary")
            if boundary:
                form = urllib.parse.urlencode({
                    "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                    "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
                    "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
                    "subject_token": token,
                    "options": json.dumps({"accessBoundary": boundary}),
                }).encode()
                req = urllib.request.Request(
                    "https://sts.googleapis.com/v1/token", data=form,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST",
                )
                with (self.open or urllib.request.urlopen)(req, timeout=TIMEOUT) as resp:
                    body = json.load(resp)
                token = body["access_token"]
                lifetime = int(body.get("expires_in", lifetime))
            self._token = token
            # Renewed 10 minutes before it expires (UPX-13); one of less is minted for each request.
            self._expires = time.time() + lifetime - 600
            who = account or "the host's Google account"
            log(f"minted GCP token for {who}{' (downscoped)' if boundary else ''}")
            return self._token


def _session(env):
    """The requests session a GCP token is minted with: this process's own (env None), else one
    through the proxies and trusting the CA that `env` names, and nothing of this process's."""
    if env is None:
        return None
    import requests  # noqa: PLC0415 - only GCP routes need it

    session = requests.Session()
    session.trust_env = False
    session.proxies = {s: p for s in ("http", "https") if (p := proxy_for(f"{s}://oauth2.googleapis.com", env))}
    ca = env.get("REQUESTS_CA_BUNDLE") or env.get("SSL_CERT_FILE")
    if ca:
        session.verify = ca
    return session


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands every 3xx back to the agent instead of following it: urllib would follow it to whatever
    host the Location names, carrying the injected credential along (it keeps every header but
    Content-*), e.g. to another environment the same key is good for."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the 3xx then surfaces as an HTTPError, relayed like any other upstream answer


# The agent's requests go out through this, never urlopen, so only the route's upstream gets the credential.
_open = urllib.request.build_opener(_NoRedirect).open


def _segments(path: str) -> list[str]:
    """Split, then decode each segment, so an encoded %2F cannot fake a segment boundary."""
    return [urllib.parse.unquote(s) for s in path.split("/")]


def _has_dot_segment(path: str) -> bool:
    """True if "." or ".." appears once fully decoded, splitting on / and \\ and dropping ;params."""
    prev = None
    while prev != path:
        prev, path = path, urllib.parse.unquote(path)
    return any(s.split(";")[0] in (".", "..") for s in path.replace("\\", "/").split("/"))


class _Route:
    """A route, of the routes file this process was started with (`env` None: its own environment,
    AUTH_FILE), or of a route set the credential proxy's daemon serves: its `${VAR}`s and proxy
    variables from the serving run's environment `env` (CPX-02), its credentials from `auth_file`,
    its provider run by `provider(path, options)` (CPX-03)."""

    def __init__(self, cfg: dict, env=None, auth_file: str | None = None, provider=None):
        self.name = cfg["name"]
        # It names a socket file, and a line of the container's routes file.
        if not isinstance(self.name, str) or not NAME.fullmatch(self.name):
            raise ValueError(f"route {self.name!r}: a name takes 1 to 64 letters, digits, '_', '-' and '.'")
        containers = cfg.get("containers", "both")
        if containers not in ("sandbox", "siblings", "both"):
            raise ValueError(f"route '{self.name}': containers is sandbox, siblings or both, not {containers!r}")
        self.containers = ("sandbox", "siblings") if containers == "both" else (containers,)
        # ${VAR} in the upstream is expanded from the host env, so routes.json can reuse the
        # same CRIBL_SERVER_URL / AZURE_OPENAI_ENDPOINT the host tooling already sets.
        upstream = cfg.get("upstream")
        if not isinstance(upstream, str):
            raise ValueError(f"route '{self.name}': upstream must be an absolute http(s) URL with a host")
        self.upstream = (os.path.expandvars(upstream) if env is None else expand_vars(upstream, env)).rstrip("/")
        self.netloc = urllib.parse.urlsplit(self.upstream).netloc
        if not self.upstream.startswith(("http://", "https://")) or not urllib.parse.urlsplit(self.upstream).hostname:
            raise ValueError(f"route '{self.name}': upstream must be an absolute http(s) URL with a host")
        # Unset means unrestricted. An empty list would refuse every request, which is never what
        # the author meant — most likely a list emptied while editing — so it fails the start.
        for key in ("allowMethods", "allowPaths"):
            if cfg.get(key) == []:
                raise ValueError(f"route '{self.name}': {key} is empty; omit it to allow everything")
        methods = cfg.get("allowMethods")
        self.methods = {m.upper() for m in methods} if methods else None
        self.paths = tuple(cfg.get("allowPaths") or ["/"])
        self._path_segments = [_segments(p) for p in self.paths]
        self.max_body = int(cfg.get("maxBodyBytes", DEFAULT_MAX_BODY))
        auth = cfg.get("auth") or {}
        # An unknown key would otherwise run with no credential at all, and the upstream answers
        # the agent's request with a bare 401.
        unknown = sorted(set(auth) - {"credential", "header", "accessBoundary", "provider", "options"})
        if unknown:
            raise ValueError(f"route '{self.name}': auth.{', auth.'.join(unknown)} is not a key auth reads; "
                             "name an authentication in auth.credential")
        self.open = opener_for(self.upstream, env)
        self.injector = _Injector(auth, auth_file, provider, None if env is None else self.open, env)
        # Fail at startup, not on the agent's first request: a bad login or a missing
        # tokenCreator grant should stop run.sh while the user is still watching (the daemon's
        # route sets were checked so by the run that served them: serve.py).
        if env is None and self.injector.kind() == "gcp-service-account":
            self.injector.headers()

        # The address the sandbox knows this upstream by. It is a dummy — a loopback port on the
        # container's forwarder — so that the real hostname can stay out of the repo's
        # config and out of the container's environment entirely.
        port = cfg.get("port")
        try:
            self.port = None if port in (None, "") else int(port)
        except (TypeError, ValueError):
            raise ValueError(f"route '{self.name}': port must be a number, not {port!r}") from None
        self.stream = bool(cfg.get("stream", False))
        self.brief = bool(cfg.get("brief", True))
        self.local_url = str(cfg.get("localUrl") or (f"http://127.0.0.1:{port}" if port else "")).rstrip("/")
        self._out_pairs: list[tuple[bytes, bytes]] = []
        self._in_pairs: list[tuple[bytes, bytes]] = []
        if self.local_url and cfg.get("rewriteUrls", True):
            local_host = urllib.parse.urlsplit(self.local_url).netloc
            up_host = urllib.parse.urlsplit(self.upstream).netloc
            # Full URLs first: replacing the bare host inside a URL we already rewrote would be a
            # no-op, but doing it the other way round would leave a mangled scheme behind.
            self._out_pairs = [
                (self.local_url.encode(), self.upstream.encode()),
                (local_host.encode(), up_host.encode()),
            ]
            self._in_pairs = [(b, a) for a, b in self._out_pairs]

    @property
    def rewrites(self) -> bool:
        return bool(self._out_pairs)

    def permits(self, method: str, path: str) -> bool:
        if self.methods is not None and method.upper() not in self.methods:
            return False
        # An upstream that resolves dot segments would land outside the prefix that matched here.
        if _has_dot_segment(path):
            return False
        segs = _segments(path)
        # Whole segments: "/v1/models" covers "/v1/models/x" but not "/v1/modelsX"; a prefix
        # ending in "/" (last segment "") covers anything below it.
        return any(segs[:len(p) - 1] == p[:-1] and len(segs) >= len(p) if p[-1] == "" else segs[:len(p)] == p
                   for p in self._path_segments)

    def to_upstream(self, data: bytes) -> bytes:
        """Rewrite the sandbox's dummy address to the real one, on its way out."""
        for src, dst in self._out_pairs:
            data = data.replace(src, dst)
        return data

    def to_local(self, data: bytes) -> bytes:
        """Rewrite the real address back to the sandbox's dummy one, on its way in."""
        for src, dst in self._in_pairs:
            data = data.replace(src, dst)
        return data


CHUNK_SIZE = re.compile(rb"[0-9A-Fa-f]{1,16}")


class _Unframed(ValueError):
    """A chunked request body framed wrong, or ended before its last chunk."""


def _handler_for(route: _Route):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "credential-proxy"

        def log_message(self, fmt, *args):  # noqa: A002 - BaseHTTPRequestHandler API
            log(f"{route.name}: {fmt % args}")

        def _refuse(self, code: int, reason: str) -> None:
            body = json.dumps({"error": reason}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _relay(self) -> None:
            # Only an origin-form target: route.upstream + "@evil.test/x" (or + "http://evil.test/…")
            # would name another host, and the credential would go there with it.
            if not self.path.startswith("/"):
                self.log_message("refused %s %r: not a path", self.command, self.path)
                self._refuse(400, "the sandbox proxy takes a request target that begins with /")
                return
            path = urllib.parse.urlsplit(self.path).path
            if not route.permits(self.command, path):
                self.log_message("refused %s %s", self.command, path)
                self._refuse(403, f"{self.command} {path} is not permitted by the sandbox proxy")
                return

            try:
                body = self._body()
            except _Unframed as exc:
                self.log_message("refused %s %s: %s", self.command, path, exc)
                self.close_connection = True
                self._refuse(400, "the request's body is framed wrong or cut short")
                return
            if body is False:
                self.close_connection = True  # the rest of the body is not read
                self._refuse(413, "request body too large")
                return

            headers = {
                k: v for k, v in self.headers.items()
                if k.lower() not in STRIP_REQUEST_HEADERS
            }
            # The agent only ever knows the dummy localUrl, so anything it quotes back — a webhook
            # target, a Referer, an id in a JSON payload — has to be restored to the real endpoint.
            if body and _rewritable(self.headers.get("Content-Type", "")):  # any spelling
                body = route.to_upstream(body)
            if body:  # rewritten, or read chunked
                headers["Content-Length"] = str(len(body))
            for key in list(headers):
                if key.lower() not in ("content-length", "content-type"):
                    headers[key] = route.to_upstream(headers[key].encode()).decode("latin-1")
            try:
                headers.update(route.injector.headers())
            except Exception as exc:  # credential problem is the host's fault, not the agent's
                self.log_message("credential error: %s", exc)
                self._refuse(502, "sandbox proxy could not obtain upstream credentials")
                return

            url = route.upstream + self.path
            if urllib.parse.urlsplit(url).netloc != route.netloc:  # never another host (UPX-20)
                self._refuse(400, "the sandbox proxy takes a request target that begins with /")
                return
            req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
            try:
                with route.open(req, timeout=STREAM_TIMEOUT if route.stream else TIMEOUT) as resp:
                    if route.stream:
                        self._stream(resp)
                    else:
                        self._respond(resp.status, resp.headers.items(), resp.read())
            except urllib.error.HTTPError as exc:
                # Pass upstream errors through verbatim: the agent needs to see a real 404/429, and a
                # 3xx is the agent's to follow, back through this proxy, or not.
                self._respond(exc.code, exc.headers.items(), exc.read())
            except Exception as exc:
                self.log_message("upstream error: %s", exc)
                self._refuse(502, "sandbox proxy could not reach the upstream")

        def _body(self):
            """The request's body (None: none), framed by Content-Length or chunked; False where it
            is larger than the route's maxBodyBytes (UPX-33). Raises _Unframed for a body cut short
            or a chunked one framed wrong: nothing of it is relayed (UPX-40)."""
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                body = b""
                while True:
                    line = self.rfile.readline(1024)
                    size = line.split(b";")[0].strip(b" \t\r\n")
                    # Hex digits alone: int() would take a sign, and read(-1) reads to the end.
                    if not line.endswith(b"\n") or not CHUNK_SIZE.fullmatch(size):
                        raise _Unframed(f"chunk size {line[:40]!r}")
                    size = int(size, 16)
                    if not size:
                        break
                    if len(body) + size > route.max_body:
                        return False
                    chunk = self.rfile.read(size)
                    if len(chunk) < size or self.rfile.readline(3) not in (b"\r\n", b"\n"):
                        raise _Unframed("a chunk cut short")
                    body += chunk
                while (line := self.rfile.readline(8192)) not in (b"\r\n", b"\n"):  # trailers, up to the empty line
                    if not line.endswith(b"\n"):
                        raise _Unframed("no end of the body")
                return body or None
            length = int(self.headers.get("Content-Length") or 0)
            if length > route.max_body:
                return False
            if not length:
                return None
            body = self.rfile.read(length)
            if len(body) < length:
                raise _Unframed(f"{len(body)} of the {length} bytes of Content-Length")
            return body

        def _respond(self, status: int, headers, body: bytes) -> None:
            kept = [(k, v) for k, v in headers if k.lower() not in STRIP_RESPONSE_HEADERS]
            content_type = next((v for k, v in kept if k.lower() == "content-type"), "")
            # Hide the upstream wherever it names itself: Location and Link redirects, and any
            # self-referential URL in the body.
            if _rewritable(content_type):
                body = route.to_local(body)
            self.send_response(status)
            for key, value in kept:
                if key.lower() != "content-type":
                    value = route.to_local(value.encode("latin-1")).decode("latin-1")
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _stream(self, resp) -> None:
            """The answer as it arrives, chunk by chunk (a route's `stream`): headers as _respond
            sends them, the body neither buffered nor rewritten."""
            self.send_response(resp.status)
            for key, value in resp.headers.items():
                if key.lower() not in STRIP_RESPONSE_HEADERS:
                    self.send_header(key, value)
            if self.command == "HEAD" or resp.status in (204, 304) or resp.status < 200:
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                while chunk := resp.read1(65536):
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except Exception as exc:  # the agent hung up, or the upstream broke off: nothing to answer
                self.log_message("stream ended early: %s", exc)
                self.close_connection = True

        def __getattr__(self, name):
            # http.server dispatches to do_<METHOD> and answers 501 where there is none; route every
            # method to _relay instead, so the route's allowlist is the only thing that decides.
            if name.startswith("do_"):
                return self._relay
            raise AttributeError(name)

    return Handler


class _UnixServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    # BaseHTTPRequestHandler expects a (host, port) client address; AF_UNIX gives it "".
    def get_request(self):
        request, _ = super().get_request()
        return request, ("local", 0)


def bind(directory: str, name: str, handler) -> _UnixServer:
    """`handler`'s server, listening on `name` in `directory` (one there before replaced), bound
    through the directory's descriptor: an AF_UNIX address holds at most 108 bytes, a directory deep
    in HOME more. The container's forwarder connects as the agent, whose uid need not be yours."""
    folder = os.open(directory, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        path = f"/proc/self/fd/{folder}/{name}"
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        server = _UnixServer(path, handler)
        os.chmod(path, 0o666)
    finally:
        os.close(folder)
    return server


def _routes(routes_file: str) -> list[_Route] | None:
    """The routes in `routes_file`; None, once what is wrong with one is logged."""
    with open(routes_file, encoding="utf-8") as fh:
        raw = json.load(fh)
    routes = []
    for cfg in raw:
        try:
            routes.append(_Route(cfg))
        except (ValueError, RuntimeError) as e:  # a misconfigured route or no host login: what is wrong, not a traceback
            log(f"route '{cfg.get('name') if isinstance(cfg, dict) else cfg}': {e}")
            return None
    return routes


def main() -> int:
    if sys.argv[1:2] == ["--provide"] and len(sys.argv) == 4:
        return _provide_job(sys.argv[2], sys.argv[3])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth-file", metavar="FILE",
                        help="your authentications, where a route's auth.credential is looked up")
    parser.add_argument("--check", action="store_true",
                        help="only take the routes as a start would (their credentials read, a GCP token "
                             "minted), and exit: what a run sharing a running proxy checks (UPX-08, UPX-23)")
    parser.add_argument("routes_file")
    parser.add_argument("sock_dir", nargs="?")
    args = parser.parse_args()
    routes_file, sock_dir = args.routes_file, args.sock_dir
    if not args.check and not sock_dir:
        parser.error("the socket directory is needed, but with --check")
    global AUTH_FILE
    AUTH_FILE = args.auth_file

    if args.check:
        return 0 if _routes(routes_file) is not None else 1

    # Every sandbox of the project uses this one process, so it must not die with the terminal of
    # the run that happened to start it (a SIGHUP to that run's process group).
    with contextlib.suppress(OSError):
        os.setsid()

    routes = _routes(routes_file)
    if routes is None:
        return 1

    # Each container's routes file, before any socket: the stage waits for the sockets, and the
    # container's forwarder reads the file.
    for containers in ("sandbox", "siblings"):
        mine = [r for r in routes if containers in r.containers]
        if not mine:
            continue
        directory = os.path.join(sock_dir, containers)
        os.makedirs(directory, exist_ok=True)
        os.chmod(directory, 0o755)  # whatever the umask: the agent's uid need not be yours
        listing = "".join(f"{r.port} {r.name} {int(r.brief)}\n" for r in mine if r.port)
        tmp = os.path.join(directory, ".routes.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(listing)
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(directory, "routes"))

    servers = []
    for route in routes:
        handler = _handler_for(route)
        for containers in route.containers:
            servers.append(bind(os.path.join(sock_dir, containers), f"{route.name}.sock", handler))
        rewrite = f", rewriting {route.local_url} ↔ upstream" if route.rewrites else ""
        log(f"{route.name} ({'/'.join(route.containers)}) → {route.upstream} "
            f"({'/'.join(sorted(route.methods)) if route.methods else 'any method'} "
            f"{' '.join(route.paths)}{rewrite})")

    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()

    # The last run.sh of the project to exit kills us; until then just park.
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    for server in servers:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
