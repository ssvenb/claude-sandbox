"""upstream-proxy's acceptance tests: the plugin as a run's host stage runs it (support.harness's
Sandbox.plugin), the routes it hands each container, a request on them over a tunnel of that
container's (acceptance/credproxy.py's Door), and the hosts the proxy then reaches.

The host proxy runs in a process of its own, with the run's environment. That environment points it
at a stand-in network (`net`): an HTTP proxy on this machine (http_proxy, https_proxy) through which
every host it reaches is one of the test's — any host over plain HTTP (upstream.test, evil.test,
oauth.test), and Google's token, IAM and STS endpoints over HTTPS, under a certificate authority of
the test's own (SSL_CERT_FILE, REQUESTS_CA_BUNDLE). What each host was asked is recorded, so a test
sees which host a credential went to."""
from __future__ import annotations

import datetime
import glob
import http.client
import json
import os
import socketserver
import ssl
import threading
import urllib.parse
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import jwt
import pytest
from support.standins import AN_AGENT, ANOTHER_AGENT
from acceptance import on_its_own
from acceptance.checkout import TOK
from acceptance.credproxy import Door
from acceptance.entered import of_the_project
from acceptance.services import STATE, agents_creates, settings_of

MOUNT = "/run/credential-proxy/upstream-proxy"
GOOGLE_HOSTS = ("oauth2.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com", "*.googleapis.com")


@dataclass
class Seen:
    """One request a stand-in host was asked."""
    scheme: str
    host: str
    port: int
    method: str
    target: str
    headers: dict   # lower-cased names
    body: bytes

    @property
    def path(self) -> str:
        return urllib.parse.urlsplit(self.target).path

    @property
    def form(self) -> dict:
        return dict(urllib.parse.parse_qsl(self.body.decode()))


def _certificates(directory: Path) -> tuple[Path, Path, Path]:
    """A CA (its certificate the trust store) and a server certificate it signed for Google's hosts."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "stand-in CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=2))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, GOOGLE_HOSTS[0])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in GOOGLE_HOSTS]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=False, crl_sign=False,
                                         content_commitment=False, key_encipherment=True, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    paths = directory / "ca.pem", directory / "server.pem", directory / "server.key"
    paths[0].write_bytes(ca.public_bytes(pem))
    paths[1].write_bytes(leaf.public_bytes(pem))
    paths[2].write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return paths


class Net:
    """The stand-in network. `hosts[name]` answers a request to that host: handler(seen) ->
    (status, headers, body); a host without one answers 404. `seen` is every request, in order."""

    def __init__(self, directory: Path):
        self.hosts: dict = {}
        self.seen: list[Seen] = []
        self.lock = threading.Lock()
        ca, cert, key = _certificates(directory)
        self.ca = ca
        self.tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        self.tls.load_cert_chain(cert, key)
        net = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            scheme, connected = "http", None

            def log_message(self, *args):
                pass

            def do_CONNECT(self):  # noqa: N802 - BaseHTTPRequestHandler API
                host, _, port = self.path.rpartition(":")
                self.send_response(200, "Connection established")
                self.end_headers()
                self.wfile.flush()
                try:
                    wrapped = net.tls.wrap_socket(self.connection, server_side=True)
                except (ssl.SSLError, OSError):
                    self.close_connection = True
                    return
                inner = type("Tls", (Handler,), {"scheme": "https", "connected": (host, int(port or 443))})
                inner(wrapped, self.client_address, self.server)
                self.close_connection = True

            def _body(self) -> bytes:
                if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                    out = b""
                    while True:
                        size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                        if size == 0:
                            self.rfile.readline()
                            return out
                        out += self.rfile.read(size)
                        self.rfile.readline()
                length = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(length) if length else b""

            def _any(self):
                if self.connected:
                    (host, port), target = self.connected, self.path
                else:  # a plain HTTP proxy's request: its absolute target names the host
                    url = urllib.parse.urlsplit(self.path)
                    host, port = url.hostname or "", url.port or 80
                    target = urllib.parse.urlunsplit(("", "", url.path or "/", url.query, ""))
                seen = Seen(self.scheme, host, port, self.command, target,
                            {k.lower(): v for k, v in self.headers.items()}, self._body())
                with net.lock:
                    net.seen.append(seen)
                handler = net.hosts.get(host)
                status, headers, body = handler(seen) if handler else (404, {}, b"no such host")
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def __getattr__(self, name):
                if name.startswith("do_"):
                    return self._any
                raise AttributeError(name)

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def env(self) -> dict:
        """What points a process's HTTP clients at this network."""
        url = f"http://127.0.0.1:{self.port}"
        return {"http_proxy": url, "https_proxy": url, "HTTP_PROXY": url, "HTTPS_PROXY": url,
                "no_proxy": "", "NO_PROXY": "", "SSL_CERT_FILE": str(self.ca), "REQUESTS_CA_BUNDLE": str(self.ca)}

    def to(self, host: str) -> list[Seen]:
        with self.lock:
            return [s for s in self.seen if s.host == host]


def echo(seen: Seen):
    """An upstream that answers 200 with what it was asked."""
    return 200, {"Content-Type": "application/json"}, {"method": seen.method, "path": seen.target}


@pytest.fixture
def net(tmp_path):
    network = Net(tmp_path)
    network.hosts["upstream.test"] = echo
    yield network
    network.server.shutdown()
    network.server.server_close()


# --- Google's endpoints, stood in --------------------------------------------------------------

class Google:
    """Google's token endpoint (application default credentials: an authorized user's refresh token),
    IAM's generateAccessToken (impersonation), STS (workload identity federation, access
    boundaries) and the resource manager (a federated credential's project). Each token says how it was minted: ya29.user-<refresh token>, ya29.key-<the account whose key it is>, ya29.wif-<subject
    token>, ya29.sa-<account>-by-<the caller's token>, ya29.down-<the token downscoped>.
    `refuse[host] = status` makes that host refuse; `lifetime` is each token's, in seconds."""

    def __init__(self, net: Net):
        self.net, self.refuse, self.lifetime = net, {}, 3600
        net.hosts.update({"oauth2.googleapis.com": self.oauth, "iamcredentials.googleapis.com": self.iam,
                          "sts.googleapis.com": self.sts, "cloudresourcemanager.googleapis.com": self.project})

    def _refused(self, seen):
        status = self.refuse.get(seen.host)
        return (status, {"Content-Type": "application/json"},
                {"error": "invalid_grant" if status == 400 else "PERMISSION_DENIED",
                 "error_description": "refused by the stand-in"}) if status else None

    def oauth(self, seen):
        if refused := self._refused(seen):
            return refused
        whose = f"user-{seen.form['refresh_token']}" if "refresh_token" in seen.form else f"key-{jwt.decode(seen.form['assertion'], options={'verify_signature': False})['iss']}"
        return 200, {"Content-Type": "application/json"}, {
            "access_token": f"ya29.{whose}", "expires_in": self.lifetime,
            "token_type": "Bearer"}

    def iam(self, seen):
        if not seen.path.endswith(":generateAccessToken"):  # google-auth's other lookups (allowed locations)
            return 404, {"Content-Type": "application/json"}, {"error": "not stood in"}
        if refused := self._refused(seen):
            return refused
        account = seen.path.rsplit("/", 1)[-1].removesuffix(":generateAccessToken")
        caller = seen.headers.get("authorization", "").removeprefix("Bearer ")
        expire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=self.lifetime)
        return 200, {"Content-Type": "application/json"}, {
            "accessToken": f"ya29.sa-{account}-by-{caller}", "expireTime": expire.strftime("%Y-%m-%dT%H:%M:%SZ")}

    def sts(self, seen):
        if refused := self._refused(seen):
            return refused
        form = seen.form
        subject = form.get("subject_token", "")
        token = f"ya29.down-{subject}" if "accessBoundary" in form.get("options", "") else f"ya29.wif-{subject}"
        return 200, {"Content-Type": "application/json"}, {
            "access_token": token, "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "token_type": "Bearer", "expires_in": self.lifetime}

    def project(self, seen):
        """What a federated credential's project number names (google-auth asks it as it loads one)."""
        return 200, {"Content-Type": "application/json"}, {"projectNumber": "1", "projectId": "p"}

    def calls(self, host: str) -> list[Seen]:
        return self.net.to(host)


@pytest.fixture
def google(net):
    return Google(net)


# --- the run ----------------------------------------------------------------------------------

@pytest.fixture
def proxy_sb(sb, short_tmp, net, credentials_service):  # noqa: F811  the fixture, by name
    """A project whose runs' host proxies live under a short TMPDIR and reach only the stand-in network; `.auth(entries)` enters the
    authentications, `.credential(entry, file)` an entry's credentialFile (None: takes it out), each from then on; `.lay(entries)` such as no save would take. This machine's user has a Google login of
    their own too, refresh token "adc", which nothing goes by (USR-14)."""
    sb.env["TMPDIR"] = str(short_tmp)
    sb.env.update(net.env())
    adc = sb.tmp / "adc.json"
    adc.write_text(json.dumps({"type": "authorized_user", "client_id": "adc-client", "client_secret": "s",
                               "refresh_token": "adc"}))
    sb.env["GOOGLE_APPLICATION_CREDENTIALS"] = str(adc)
    sb.env["CLOUDSDK_CONFIG"] = str(sb.tmp / "no-gcloud")
    settings_of(sb)
    sb.auth = lambda entries: write_auth(sb, entries)
    sb.credential = lambda entry, file: write_credential(sb, entry, file)
    sb.lay = credentials_service.lay_authentications
    sb.auth({})
    return sb


def write_auth(sb, entries: dict) -> None:
    file = settings_of(sb) / "auth.json"
    file.write_text(json.dumps(entries))
    file.chmod(0o600)
    if hasattr(sb, "enter"):  # once there are services to keep it (services.py's Pending)
        sb.enter()


def write_credential(sb, entry: str, file: dict | None) -> None:
    place = settings_of(sb) / "auth-files" / entry / "credential"
    place.parent.mkdir(parents=True, exist_ok=True)
    if file is None:
        place.unlink()
    else:
        place.write_text(json.dumps(file))
        place.chmod(0o600)
    if hasattr(sb, "enter"):
        sb.enter()


def routes_config(*routes, **settings) -> dict:
    return {"plugins": {"upstream-proxy": {"routes": list(routes), **settings}}}


def route(name="api", port=18080, upstream="http://upstream.test", **extra) -> dict:
    return {"name": name, "port": port, "upstream": upstream, **extra}


def proxy_dirs(sb) -> list[str]:
    return glob.glob(f"{sb.env['TMPDIR']}/credential-proxy-{os.getuid()}-*")


def run_of(stage) -> str:
    """The run's id on the services (SVC-34), as the driver interface names it."""
    from interfaces.driver.host.credentials import service_run
    return service_run(stage.env["RUN_ID"], stage.env.get("PROJECT_CONFIG_FILE") or os.getcwd())


def handed(stage, siblings: bool = False) -> dict | None:
    """{route: its port} of the file `routes` that the sandbox, or a container beside it, is handed at MOUNT (ARCHITECTURE.md: a line `<port> <route> <brief>`
    each), which is all there is of the plugin's there, a secret (PLG-70) and no directory of the host; None where it is handed nothing."""
    lines = stage.spec.spec_of("upstream-proxy") if siblings else stage.spec.entries
    its = [line for line in lines if MOUNT in line.split(":")[1:3]]
    if not its:
        return None
    assert len(its) == 1 and its[0].startswith(f"secret:{MOUNT}:"), f"UPX-03, SVC-13: at {MOUNT} there is not a secret with the routes, but {its}"
    folder = Path(stage.env["HOME"]) / STATE / "sessions/secrets" / its[0].rpartition(":")[2].removeprefix("sandbox/")
    assert [f.name for f in folder.iterdir()] == ["routes"], f"UPX-03: {sorted(f.name for f in folder.iterdir())}"
    words = [line.split() for line in (folder / "routes").read_text().splitlines()]
    assert all(len(w) == 3 and w[2] in ("0", "1") for w in words), words
    return {w[1]: int(w[0]) for w in words}


def door(stage, route: str = "api", who: str = "container") -> Door:
    """The plugin's route as the run's agent's container has it, or (`sibling`) one beside that."""
    return Door(Path(stage.env["HOME"]), run_of(stage), "upstream-proxy", route, who)


class _Tunnelled(http.client.HTTPConnection):
    def __init__(self, to: Door, timeout: float):
        super().__init__("127.0.0.1", timeout=timeout)
        self.to = to

    def connect(self):
        self.sock = self.to.tunnel(self.timeout)


@dataclass
class Answer:
    status: int
    headers: dict   # lower-cased names
    body: bytes

    @property
    def json(self):
        return json.loads(self.body)


def ask(to: Door, method: str = "GET", target: str = "/", headers: dict | None = None, body=None,
        chunked: bool = False, timeout: float = 30) -> Answer:
    """One request on a route, over a tunnel of its own, its target sent as it is."""
    conn = _Tunnelled(to, timeout)
    try:
        conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
        headers = {"Host": "127.0.0.1:18080", **(headers or {})}
        if chunked:
            headers["Transfer-Encoding"] = "chunked"
        elif body is not None:
            headers["Content-Length"] = str(len(body))
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders()
        if body is not None:
            try:
                if chunked:
                    for i in range(0, len(body), 65536):
                        piece = body[i:i + 65536]
                        conn.send(b"%x\r\n%s\r\n" % (len(piece), piece))
                    conn.send(b"0\r\n\r\n")
                else:
                    conn.send(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # answered before the body was all read (a 413, say): the answer is still there to read
        resp = conn.getresponse()
        return Answer(resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read())
    finally:
        conn.close()


def serve(sb, *routes, asks=(), during=None, settings=None, **env):
    """A run of the project with these routes (and the plugin's other `settings`): while it lasts,
    each of `asks` (ask()'s arguments, `route` the route's name, the first's by default) is sent over
    a tunnel of the sandbox's, then `during(stage)`. The run, and the answers in order."""
    sb.config(routes_config(*routes, **(settings or {})))
    answers = []

    def meanwhile(stage):
        for a in asks:
            a = dict(a)
            name = a.pop("route", routes[0]["name"])
            answers.append(ask(door(stage, name), **a))
        if during is not None:
            during(stage)
    return sb.plugin("upstream-proxy", during=meanwhile, **env), answers


@pytest.fixture
def upx():
    """The helpers above, for the tests (a conftest is not theirs to import)."""
    import types
    return types.SimpleNamespace(route=route, config=routes_config, ask=ask, door=door, handed=handed, run_of=run_of, dirs=proxy_dirs,
                                 serve=serve, MOUNT=MOUNT)


@pytest.fixture
def run_sh(sb, short_tmp, credentials_service):  # noqa: F811  the fixture, by name
    """run.sh as the session daemon starts it (runs.command()), its docker a stand-in, and an agent
    run(agent, plugin_settings): the finished run (its stdout, stderr, status) and the sandbox's
    create body (None where it made none)."""
    import subprocess

    from support.harness import FakeDocker

    from interfaces.driver.host import runs
    on_its_own.a_checkout(sb, "plugins/upstream-proxy", credentials_service)
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({**TOK, "other": {"type": "another-agent-token", "token": "c"}}))
    auth.chmod(0o600)
    settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)

    def run(agent: str, settings: dict | None):
        config = {"agentVersion": "1.2.3", "agent": agent,
                  "agents": {AN_AGENT: {"auth": "tok"}, ANOTHER_AGENT: {"auth": "other"}}}
        if settings is not None:
            config["plugins"] = {"upstream-proxy": settings}
        sb.config(config)
        done = subprocess.run([*runs.command(), *of_the_project([])], cwd=sb.cwd, env=sb._env({"AGENT": agent}), capture_output=True,
                              text=True, timeout=120, check=False)
        created = agents_creates(FakeDocker(sb.tmp / "fake-docker").calls())
        return done, ({**created[-1][2], "name": created[-1][1]} if created else None)
    return run

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME

standins = on_its_own.standins("plugins/upstream-proxy")
