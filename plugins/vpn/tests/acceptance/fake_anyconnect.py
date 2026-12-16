"""A stand-in Cisco AnyConnect server, over TLS on loopback (https://localhost:<port>), for the vpn
plugin's acceptance tests: the login (a username and password, answered with a session cookie), the
tunnel's CONNECT on that cookie (answered with the X-CSTP-* headers a server pushes: its split-include
networks, split-DNS domains and DNS servers) and the logout that ends the session. Its certificates
are signed by a CA of the tests' own (`CA`, a PEM file: what SSL_CERT_FILE names where the server is
to be trusted); `use("b")` swaps the certificate it presents for another of a different key, as a
server in the middle would.

It is what tests/fake_openconnect.py speaks to: the login there is a POST of
<config-auth type="auth-reply"> with the username and password; the logout is any request whose path
holds "logout" or whose body is a <config-auth type="logout">, with the cookie as `Cookie: webvpn=`
or as the body's <session-token>; either is how an AnyConnect client logs a session off.

    server.users        {username: password} it takes (USER: PASSWORD)
    server.ask          None, or what it asks for besides them: "otp", "group", "cert"
    server.sessions     {cookie: {"user": ..., "alive": bool}}
    server.logins       [(username, password)] each login it was sent
    server.logouts      [cookie] each logout it took
    server.connects     [cookie] each tunnel it set up
    server.split_include / split_include6 / split_dns / dns: what a CONNECT pushes
    server.fail_logout  an HTTP status to refuse logouts with
    server.fingerprints {"a"|"b": {"pin-sha256": ..., "sha256": hex, "sha1": hex}}
"""
from __future__ import annotations

import base64
import os
import hashlib
import ipaddress
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

USER = "alice-thm-7f3a"
PASSWORD = "pa55-Wd-91c4e"

_DIR = Path(tempfile.gettempdir()) / f"fake-anyconnect-{os.getpid()}"


def _openssl(*args, stdin=None) -> bytes:
    return subprocess.run(["openssl", *args], input=stdin, check=True, capture_output=True).stdout


def fingerprints_of(der: bytes) -> dict:
    """A certificate's fingerprints as openconnect gives and takes them: pin-sha256 (of its public
    key), sha256 and sha1 (of the certificate)."""
    pem = ssl.DER_cert_to_PEM_cert(der).encode()
    spki = _openssl("pkey", "-pubin", "-outform", "DER", stdin=_openssl("x509", "-pubkey", "-noout", stdin=pem))
    return {"pin-sha256": "pin-sha256:" + base64.b64encode(hashlib.sha256(spki).digest()).decode(),
            "sha256": hashlib.sha256(der).hexdigest(), "sha1": hashlib.sha1(der).hexdigest()}


_CERTS: dict = {}


def certs() -> dict:
    """The CA, and two server certificates (a, b) for localhost and 127.0.0.1, each of a key of its
    own: made once, by the first server."""
    if _CERTS:
        return _CERTS
    _DIR.mkdir(exist_ok=True)
    ca_key, ca = _DIR / "ca.key", _DIR / "ca.pem"
    _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(ca_key), "-out", str(ca),
             "-days", "2", "-subj", "/CN=fake-anyconnect test CA",
             "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
             "-addext", "subjectKeyIdentifier=hash")
    ext = _DIR / "san.ext"
    ext.write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\n"
                   "keyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                   "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n")
    for name in ("a", "b"):
        key, csr, cert = _DIR / f"{name}.key", _DIR / f"{name}.csr", _DIR / f"{name}.pem"
        _openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(csr), "-subj", "/CN=localhost")
        _openssl("x509", "-req", "-in", str(csr), "-CA", str(ca), "-CAkey", str(ca_key), "-CAcreateserial",
                 "-out", str(cert), "-days", "2", "-extfile", str(ext))
        der = _openssl("x509", "-in", str(cert), "-outform", "DER")
        _CERTS[name] = {"cert": str(cert), "key": str(key), "der": der, **fingerprints_of(der)}
    return _CERTS


CA = str(_DIR / "ca.pem")


def fingerprint_matches(given: str, der: bytes) -> bool:
    """Whether `given` (as openconnect's --servercert takes it: pin-sha256:<base64 of the key>,
    sha256:<hex>, sha1:<hex> or a bare hex prefix) is the fingerprint of the certificate `der`."""
    c = fingerprints_of(der)
    given = given.strip()
    if given.startswith("pin-sha256:"):
        return given == c["pin-sha256"]
    hexed = re.sub(r"^(sha256|sha1):", "", given.lower()).replace(":", "")
    return len(hexed) >= 6 and (c["sha256"].startswith(hexed) or c["sha1"].startswith(hexed))


def cookie_of(headers, body: str = "") -> str | None:
    for part in (headers.get("Cookie") or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == "webvpn" and value:
            return value
    found = re.search(r"<session-token>([^<]+)</session-token>", body)
    return found.group(1) if found else None


class AnyConnect(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.users = {USER: PASSWORD}
        self.ask: str | None = None
        self.sessions: dict[str, dict] = {}
        self.logins: list[tuple] = []
        self.logouts: list[str] = []
        self.connects: list[str] = []
        self.requests: list[dict] = []
        self.split_include = ["10.20.0.0/16", "172.30.5.0/24"]
        self.split_include6: list[str] = []
        self.split_dns = ["lab.example"]
        self.dns = ["10.20.0.53"]
        self.fail_logout: int | None = None
        self.fingerprints = {k: {f: v[f] for f in ("pin-sha256", "sha256", "sha1")} for k, v in certs().items()}
        self.use("a")
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def use(self, name: str) -> None:
        """Present certificate `name` ("a", "b") from the next connection on."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certs()[name]["cert"], certs()[name]["key"])
        self.context, self.cert = context, name

    def get_request(self):
        sock, addr = super().get_request()
        return self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    def handle_error(self, request, client_address):
        pass  # a client that refused the certificate, or broke off

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def host(self) -> str:
        """The server as an AnyConnect service's `server` names it: localhost:<port>."""
        return f"localhost:{self.port}"

    @property
    def url(self) -> str:
        return f"https://localhost:{self.port}"

    def alive(self, cookie: str) -> bool:
        return bool(self.sessions.get(cookie, {}).get("alive"))

    def full_tunnel(self) -> None:
        """Push no split-include network and no split-DNS domain: everything through the tunnel."""
        self.split_include, self.split_include6, self.split_dns = [], [], []


def _form(*inputs: str, error: str = "", message: str = "") -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?><config-auth client="vpn" type="auth-request">'
            f'<auth id="main"><message>{message}</message>{f"<error>{error}</error>" if error else ""}'
            f'<form method="post" action="/">{"".join(inputs)}</form></auth></config-auth>')


USERNAME = '<input type="text" name="username" label="Username:"/>'
PASSWORD_INPUT = '<input type="password" name="password" label="Password:"/>'


class Handler(BaseHTTPRequestHandler):
    server: AnyConnect
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _answer(self, status: int, body: str = "", headers=()):
        data = body.encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Type", "text/xml")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> str:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length).decode(errors="replace") if length else ""

    def _record(self, method: str, body: str):
        self.server.requests.append({"method": method, "path": self.path, "headers": dict(self.headers), "body": body})

    def _logout(self, body: str) -> bool:
        s = self.server
        if "logout" not in self.path.lower() and 'type="logout"' not in body:
            return False
        cookie = cookie_of(self.headers, body)
        if s.fail_logout:
            self._answer(s.fail_logout, "<error>logout refused</error>")
            return True
        if cookie in s.sessions:
            s.sessions[cookie]["alive"] = False
            s.logouts.append(cookie)
        self._answer(200, '<?xml version="1.0"?><config-auth client="vpn" type="complete"><logout/></config-auth>')
        return True

    def do_GET(self):
        self._record("GET", "")
        if not self._logout(""):
            self._answer(200, "")

    def do_POST(self):
        s = self.server
        body = self._body()
        self._record("POST", body)
        if self._logout(body):
            return
        field = lambda name: (re.search(rf"<{name}>([^<]*)</{name}>", body) or [None, None])[1]  # noqa: E731
        if 'type="auth-reply"' not in body:
            inputs = [USERNAME, PASSWORD_INPUT]
            return self._answer(200, _form(*inputs, message="Please enter your username and password."))
        username, password = field("username"), field("password")
        s.logins.append((username, password))
        if s.ask == "cert":
            return self._answer(200, '<?xml version="1.0"?><config-auth client="vpn" type="auth-request">'
                                     '<client-cert-request/></config-auth>')
        if s.ask == "group" and not field("group_list"):
            select = '<select name="group_list" label="GROUP:"><option>staff</option><option>students</option></select>'
            return self._answer(200, _form(select, USERNAME, PASSWORD_INPUT, message="Please choose a group."))
        if s.users.get(username) != password:
            return self._answer(200, _form(USERNAME, PASSWORD_INPUT, error="Login failed."))
        if s.ask == "otp" and not field("secondary_password"):
            return self._answer(200, _form('<input type="password" name="secondary_password" label="Code:"/>',
                                           message="Please enter your one-time password."))
        if s.ask == "otp":
            return self._answer(200, _form(USERNAME, PASSWORD_INPUT, error="Login failed."))
        cookie = "COOKIE-" + secrets.token_hex(12)
        s.sessions[cookie] = {"user": username, "alive": True}
        return self._answer(200, '<?xml version="1.0"?><config-auth client="vpn" type="complete"><auth id="success">'
                                 f'<message>Welcome</message></auth><session-token>{cookie}</session-token></config-auth>',
                            headers=[("Set-Cookie", f"webvpn={cookie}; path=/; secure")])

    def do_DELETE(self):
        body = self._body()
        self._record("DELETE", body)
        if not self._logout(body):
            self._answer(404)

    def do_CONNECT(self):
        s = self.server
        self._record("CONNECT", "")
        cookie = cookie_of(self.headers)
        if not cookie or not s.alive(cookie):
            return self._answer(401, "")
        s.connects.append(cookie)
        headers = [("X-CSTP-Version", "1"), ("X-CSTP-Address", "192.168.200.7"),
                   ("X-CSTP-Netmask", "255.255.255.0"), ("X-CSTP-MTU", "1399"),
                   ("X-CSTP-Default-Domain", s.split_dns[0] if s.split_dns else "vpn.example")]
        headers += [("X-CSTP-DNS", d) for d in s.dns]
        for net in s.split_include:
            n = ipaddress.ip_network(net)
            headers.append(("X-CSTP-Split-Include", f"{n.network_address}/{n.netmask}"))
        headers += [("X-CSTP-Split-Include-IP6", n) for n in s.split_include6]
        headers += [("X-CSTP-Split-DNS", d) for d in s.split_dns]
        self._answer(200, "", headers)
