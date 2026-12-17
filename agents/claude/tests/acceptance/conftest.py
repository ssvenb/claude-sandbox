"""Fixtures of the claude agent's acceptance tests (REQUIREMENTS.md › Agents › claude, › MCP servers,
› Chat bridge).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/test_agent_settings.py's,
                as it is
    https       HTTPS servers of the test's (`.answer[(host, method, path)] = (status, body)`), reached
                through an HTTPS proxy of the test's (`.env`: HTTPS_PROXY and the CA to trust), which
                records each request (`.seen`): Anthropic's API, claude.ai's OAuth endpoint, an MCP
                server's authorization server
    proxy       the credential proxy (src/services/credproxy/host/proxy.py) started on the routes a run
                declared, each sent to an upstream of the test's that records what reaches it
"""
import datetime
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.test_agent_settings import machine  # noqa: F401 — the fixture, as it is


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
    """The credential proxy, started on `routes` (each sent to `upstream`), with `env`."""

    def __init__(self, directory: Path, routes: list, upstream: Upstream, env: dict):
        auth = env.get("SANDBOX_SETTINGS_DIR")
        self.dir = directory
        for r in routes:
            r["upstream"] = upstream.url
        (directory / "routes.json").write_text(json.dumps(routes))
        self.err = open(directory / "proxy.err", "w+")
        self.proc = subprocess.Popen([sys.executable, str(REPO / "src/services/credproxy/host/proxy.py"),
                                      *(["--auth-file", f"{auth}/auth.json"] if auth else []), str(directory / "routes.json"), str(directory)],
                                     env=env, stderr=self.err, stdout=subprocess.DEVNULL)
        deadline = time.time() + 15
        while not all((directory / f"sandbox/{r['name']}.sock").exists() for r in routes):
            if self.proc.poll() is not None:
                raise AssertionError(f"the credential proxy exited: {self.said}")
            assert time.time() < deadline, f"the credential proxy's sockets never appeared: {self.said}"
            time.sleep(0.05)

    @property
    def said(self) -> str:
        self.err.flush()
        self.err.seek(0)
        return self.err.read()

    def request(self, route: str, method: str, path: str, body: bytes = b"{}", headers=None, timeout=30):
        """A request of the container's on the route: (status, body)."""
        conn = http.client.HTTPConnection("localhost", timeout=timeout)
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(timeout)
        conn.sock.connect(str(self.dir / f"sandbox/{route}.sock"))
        conn.request(method, path, body=body, headers={"Content-Type": "application/json", **(headers or {})})
        resp = conn.getresponse()
        return resp.status, resp.read()

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.err.close()


@pytest.fixture
def proxy(short_tmp):
    """start(routes, env) → Proxy; its upstream is .upstream."""
    started = []
    upstream = Upstream()

    def start(routes, env):
        d = short_tmp / f"p{len(started)}"
        d.mkdir()
        started.append(Proxy(d, json.loads(json.dumps(routes)), upstream, {"PATH": os.environ["PATH"], **env}))
        return started[-1]
    start.upstream = upstream
    yield start
    for p in started:
        p.stop()
    upstream.shutdown()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
