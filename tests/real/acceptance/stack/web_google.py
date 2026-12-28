"""Google's sign-in as oauth2-proxy asks it (REQUIREMENTS.md › Web UI › Google sign-in; SECURITY.md: SEC-133), played on a test's own host (stack_host.py): the sign-in's container reaches it as it reaches the internet there, through the proxy that `--env HTTPS_PROXY` names (STK-36), and takes its certificate, which is of an authority that the host's
store alone has (STK-16). So nothing goes to Google, and a sign-in that goes past the proxy, or trusts other authorities, gets no further.

    play(host)              before install.sh: the authority in the host's store, and the stand-in, a unit of root's at PROXY; again after a boot, which ends that
    PROXY                   the proxy's address, as `--env` hands it over
    code(email)             what Google would send the browser back with, for that account
    connected(host)         the names the proxy was asked to connect to; `asked` of them by the sign-in's container
    signed_in(host, name, email, port, tls)   what a browser has after it went through the sign-in: its cookies, a header; "" where the sign-in refuses the account"""
from __future__ import annotations

import base64
import urllib.parse

from real.acceptance.stack.web_stack import Answer, asked

PORT = 3128
PROXY = f"http://host.docker.internal:{PORT}"
LOG = "/root/google/connected"
STAND_IN = r'''
import base64, http.server, json, os, socket, socketserver, ssl, subprocess, threading, time, urllib.parse
AT = "/root/google/"
def certificate(name):
    crt = AT + name + ".crt"
    if not os.path.exists(crt):
        open(AT + name + ".ext", "w").write("subjectAltName=DNS:%s\nbasicConstraints=critical,CA:false\nauthorityKeyIdentifier=keyid\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n" % name)
        subprocess.run(["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", AT + name + ".key", "-out", AT + name + ".csr", "-subj", "/CN=" + name], check=True, capture_output=True)
        subprocess.run(["openssl", "x509", "-req", "-in", AT + name + ".csr", "-CA", AT + "ca.crt", "-CAkey", AT + "ca.key", "-CAcreateserial", "-days", "2", "-extfile", AT + name + ".ext", "-out", crt + ".new"], check=True, capture_output=True)
        os.rename(crt + ".new", crt)
    c = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); c.load_cert_chain(crt, AT + name + ".key")
    return c
lock = threading.Lock()
part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
class Google(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_POST(self):
        given = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()))
        if self.path.partition("?")[0].endswith("/token"):
            email = base64.urlsafe_b64decode(given.get("code", "") + "==").decode()
            return self.say({"access_token": "of-google", "token_type": "Bearer", "expires_in": 3600, "refresh_token": "again",
                             "id_token": ".".join([part({"alg": "RS256", "typ": "JWT"}), part({"iss": "https://accounts.google.com", "aud": given.get("client_id", ""), "sub": email, "email": email, "email_verified": True, "iat": int(time.time()), "exp": int(time.time()) + 3600}), "c2ln"])})
        self.say({})
    def do_GET(self):
        self.say({"audience": "x", "expires_in": 3600})
    def say(self, what):
        body = json.dumps(what).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
class Proxy(http.server.BaseHTTPRequestHandler):
    def do_CONNECT(self):
        name = self.path.rpartition(":")[0]
        with open("@LOG@", "a") as f:
            f.write(name + "\n")
        with lock:
            context = certificate(name)
        self.send_response(200); self.end_headers(); self.wfile.flush()
        try:
            Google(context.wrap_socket(self.connection, server_side=True), self.client_address, self.server)
        except (OSError, ssl.SSLError):
            pass
        self.close_connection = True
    def log_message(self, *a): pass
class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
Server(("0.0.0.0", @PORT@), Proxy).serve_forever()
'''.replace("@LOG@", LOG).replace("@PORT@", str(PORT))


def play(host) -> None:
    host.sh(f"""[ ! -e /root/google/ca.crt ] || exit 0
mkdir -p /root/google && cd /root/google && openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.crt -days 3 -subj '/CN=an authority of the box' -addext keyUsage=critical,keyCertSign,cRLSign 2>/dev/null
cp ca.crt /usr/local/share/ca-certificates/of-the-box.crt && update-ca-certificates >/dev/null 2>&1 && touch {LOG}""")
    host.sh("cat >/root/google/stand-in.py; systemctl is-active --quiet cs-google || systemd-run --quiet --collect --unit cs-google python3 -I /root/google/stand-in.py", input=STAND_IN)
    assert host.until(lambda: host.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{PORT}'").status == 0, 30), "the check itself: the stand-in for Google does not run"


def code(email: str) -> str:
    return base64.urlsafe_b64encode(email.encode()).decode().rstrip("=")


def connected(host) -> list[str]:
    return host.sh(f"cat {LOG}").split()


def cookies(answer: Answer) -> dict[str, str]:
    """{name: value} of what an answer sets, but those it takes away."""
    found = {}
    for k, v in answer.headers:
        if k.lower() == "set-cookie":
            name, _, value = v.partition(";")[0].partition("=")
            found[name.strip()] = value
    return {k: v for k, v in found.items() if v}


def signed_in(host, name: str, email: str, port: int, tls: bool = True) -> str:
    """`name`: the web UI's, as the browser opens it, with its port."""
    first = asked(host, "/", name, port=port, tls=tls)
    where = first.get("Location") or ""
    assert first.status in (302, 303, 307) and where.startswith("https://accounts.google.com/"), f"WEB-15: whoever is not signed in is not sent to Google: {first}"
    given = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(where).query))
    back = urllib.parse.urlsplit(given["redirect_uri"])
    assert (back.scheme, back.hostname, back.path) == ("https", name.partition(":")[0], "/oauth2/callback"), f"WEB-15: Google is to send the browser to {given['redirect_uri']}"
    csrf = "; ".join(f"{k}={v}" for k, v in cookies(first).items())
    done = asked(host, f"/oauth2/callback?{urllib.parse.urlencode({'code': code(email), 'state': given['state']})}", name, port=port, tls=tls, headers=[("Cookie", csrf)])
    got = {k: v for k, v in cookies(done).items() if "csrf" not in k}
    return "; ".join(f"{k}={v}" for k, v in got.items())
