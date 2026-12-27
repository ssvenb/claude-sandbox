"""`https`, a fixture of the agents' acceptance tests (agents/*/tests/acceptance/conftest.py): HTTPS servers of the test's, behind an HTTPS
proxy of its own."""
import datetime
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from acceptance.services import reachable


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

        self.server = ThreadingHTTPServer((reachable(), 0), Proxy)  # not on loopback, at which no run is started (USR-15)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://{reachable()}:{self.server.server_address[1]}"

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
def https(tmp_path, credentials_service):
    made = Https(tmp_path / "https")
    if credentials_service is not None:  # a run's own containers have their certificates from the host image, whose variables the stand-in docker takes from the services' own (USR-16, STK-16)
        credentials_service.extra["SSL_CERT_FILE"] = str(made.ca)
    yield made
    made.close()
