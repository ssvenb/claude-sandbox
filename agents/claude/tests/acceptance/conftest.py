"""Fixtures of the claude agent's acceptance tests (REQUIREMENTS.md › Agents › claude, › MCP servers,
› Chat bridge).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/test_agent_settings.py's,
                as it is
    https       HTTPS servers of the test's (`.answer[(host, method, path)] = (status, body)`), reached
                through an HTTPS proxy of the test's (`.env`: HTTPS_PROXY and the CA to trust), which
                records each request (`.seen`): Anthropic's API, claude.ai's OAuth endpoint, an MCP
                server's authorization server
    proxy       the credential proxy's daemon (src/services/credproxy, as its unit runs it) serving the
                routes a run declared for a run of their own (open on the sandbox and the agent service
                too, its job executor beside it), as the claude agent of that run, each sent to an upstream of the test's that records what reaches it
"""
import datetime
import json
import os
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from acceptance.test_agent_settings import machine  # noqa: F401 — the fixture, as it is
from acceptance.services import needs_services


# --- HTTPS servers of the test's, behind a proxy of its own ---------------------------------------

def _certificates(directory: Path, hosts) -> tuple[Path, Path, Path]:
    """A CA, and a certificate it signed for `hosts`: (ca.pem, cert.pem, key.pem)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False, key_agreement=False,
                                       encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in hosts]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    paths = directory / "ca.pem", directory / "cert.pem", directory / "key.pem"
    paths[0].write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    paths[1].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    paths[2].write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return paths


class Https:
    """Hosts of the test's over HTTPS, behind an HTTPS proxy (CONNECT) of the test's."""

    HOSTS = ("api.anthropic.com", "platform.claude.com", "mcp-proxy.anthropic.com", "auth.example.com",
             "mcp.example.com", "api.github.com")

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.ca, cert, key = _certificates(directory, self.HOSTS)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(cert, key)
        self.answer = {}  # (host, method, path) → (status, JSON body); else 404
        self.seen = []  # {"host", "method", "path", "headers", "body"}
        self.hold = threading.Event()  # cleared: requests wait until it is set
        self.hold.set()
        outer = self

        class Inner(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                path = self.path.split("?", 1)[0]
                outer.seen.append({"host": self.server_host, "method": self.command, "path": self.path,
                                   "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body.decode()})
                outer.hold.wait(30)
                status, answer = outer.answer.get((self.server_host, self.command, path), (404, {"error": "none"}))
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = _any

        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                host = self.path.rsplit(":", 1)[0]
                self.send_response(200, "Connection established")
                self.end_headers()
                self.wfile.flush()
                try:
                    tls = outer.tls.wrap_socket(self.connection, server_side=True)
                except (ssl.SSLError, OSError):
                    self.close_connection = True
                    return
                handler = type("Bound", (Inner,), {"server_host": host})
                try:
                    handler(tls, self.client_address, self.server)
                except OSError:
                    pass
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    @property
    def env(self) -> dict:
        """What sends a process's HTTPS through this proxy, trusting its hosts."""
        return {"HTTPS_PROXY": self.url, "https_proxy": self.url, "NO_PROXY": "", "no_proxy": "",
                "SSL_CERT_FILE": str(self.ca)}

    def requests(self, host: str, path: str = None) -> list:
        return [r for r in self.seen if r["host"] == host and (path is None or r["path"].split("?")[0] == path)]

    def close(self):
        self.hold.set()
        self.server.shutdown()


@pytest.fixture
def https(tmp_path):
    made = Https(tmp_path / "https")
    yield made
    made.close()


# --- the credential proxy on a run's routes --------------------------------------------------------

class Upstream(ThreadingHTTPServer):
    """An upstream of the test's: records each request, answers 200 {}."""
    daemon_threads = True

    def __init__(self):
        self.seen = []
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.server.seen.append({"method": self.command, "path": self.path, "body": body,
                                     "headers": {k.lower(): v for k, v in self.headers.items()}})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _any


class Proxy:
    """The credential proxy's daemon (src/services/credproxy, its unit's, answering in the run's HOME:
    acceptance/services.py's autouse fixture), serving `routes` (each sent to `upstream`) for a run
    opened on it, on the agent service (whose agent's provider has it write the user's login, AGS-08) and
    on the sandbox service (which else refuses the run's executor for good, JOB-13), as the claude agent of that run serves them (`serve`, CPX-01), with the run's `env`."""

    def __init__(self, home: Path, run: str, routes: list, upstream: Upstream, env: dict):
        from acceptance.credproxy import has_service, missing, open_run, served
        from acceptance import services
        from acceptance.services import AGENT, EXECUTOR, SANDBOX, RunsExecutor, has_executor
        assert has_service(), missing()
        assert has_executor(), f"JOB-01, CPX-03: no job executor ({EXECUTOR}) to run the provider's job"
        self.home, self.run = home, run
        for r in routes:
            r["upstream"] = upstream.url
        open_run(home, run, env, service=AGENT[1])
        open_run(home, run, env)
        said = services.open_run(home, run, env, SANDBOX[1], agent="claude", plugins=[])
        assert "ok" in said, said
        # The run's job executor, which the sandbox service starts where open_run names its command (JOB-02): it does not here.
        self.executor = RunsExecutor(home, run, env).start()
        self.sockets = served(home, f"agent:claude@{run}", "claude", routes, env)

    @property
    def said(self) -> str:
        return ""

    def request(self, route: str, method: str, path: str, body: bytes = b"{}", headers=None, timeout=60):
        """A request of the container's on the route: (status, body)."""
        from acceptance.credproxy import request
        got = request(self.sockets[route], method, path, body,
                      {"Content-Type": "application/json", **(headers or {})}, timeout)
        return got.status, got.body

    def stop(self):
        from acceptance.credproxy import close_run
        from acceptance.services import AGENT, SANDBOX
        self.executor.stop()
        for service in (None, AGENT[1], SANDBOX[1]):
            try:
                close_run(self.home, self.run, *(() if service is None else (service,)))
            except (OSError, AssertionError):
                pass


@pytest.fixture
def proxy(sb):
    """start(routes, env) → Proxy, the routes served for a run of their own; its upstream is .upstream."""
    needs_services()
    started = []
    upstream = Upstream()

    def start(routes, env):
        run = f"0a1b2c-{len(started):08x}"
        started.append(Proxy(sb.home, run, json.loads(json.dumps(routes)),
                             upstream, {"PATH": os.environ["PATH"], **env}))
        return started[-1]
    start.upstream = upstream
    yield start
    for p in started:
        p.stop()
    upstream.shutdown()
    upstream.server_close()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
