"""The web UI's containers on a host whose name server answers every name, as a captive portal's and some providers' do, and whose way to the npm registry only the host's own certificates open, as behind a proxy that opens TLS (REQUIREMENTS.md › Services › The services' containers: STK-16, STK-34; › Web UI:
WEB-22, WEB-249, WEB-331, WEB-342; SECURITY.md: SEC-112, SEC-124, SEC-127). On a host of the test's own with a real Docker (web_stack.py), one for the file.

The name server (NAMES) hands a name on to the one this machine has, and answers a name that nobody has with STRANGER, an address of the host's at which something answers every request, and at which each connection from a container is counted (`met`). So a name that leads there because its container is gone shows twice:
by the answer, and by the count. No name server or registry of anybody's is asked for a name of the sandbox's."""
import json
import re
import shlex
import time

import pytest

from acceptance import stack_host
from real.acceptance.stack import web_google, web_stack
from acceptance.stack_host import NAME, Up
from real.acceptance.stack.web_stack import DEMOS, DRIVER, MARK, PORT, SERVER, WEB, answered, asked, demo_name, opens, web_run

STRANGER, OF_NOBODY, REGISTRY = "10.98.9.9", "of-nobodys", 4873
AT, BOX = "/root/names", "box.example.com"
NAMES = r"""
import socket, struct, sys, threading
upstream, own, stranger = sys.argv[1:]
server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); server.bind((own, 53))
def answer(question, end, address):
    head = question[:2] + struct.pack(">HHHHH", 0x8180, 1, 1 if address else 0, 0, 0) + question[12:end]
    return head + (b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 1, 4) + socket.inet_aton(address) if address else b"")
def serve(question, whom):
    labels, at = [], 12
    while question[at]:
        labels.append(question[at + 1:at + 1 + question[at]].decode("latin-1")); at += 1 + question[at]
    name, kind, end = ".".join(labels).lower(), struct.unpack(">H", question[at + 1:at + 3])[0], at + 5
    if name == "npm.box":
        return server.sendto(answer(question, end, own if kind == 1 else None), whom)
    for _ in range(3):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(5); s.sendto(question, (upstream, 53))
            try:
                said = s.recv(65535)
            except OSError:
                continue
        code, found = said[3] & 15, struct.unpack(">H", said[6:8])[0]
        if code == 0 and found:
            return server.sendto(said, whom)
        if code in (0, 3) or "." not in name:
            if kind == 1:
                with open("@AT@/of-nobody", "a") as f:
                    f.write(name + "\n")
            return server.sendto(answer(question, end, stranger if kind == 1 else None), whom)
while True:
    threading.Thread(target=serve, args=server.recvfrom(65535), daemon=True).start()
""".replace("@AT@", AT)
SOMEBODY = r"""
import sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Stranger(BaseHTTPRequestHandler):
    def any(self):
        self.send_response(200); self.send_header("Content-Length", "13"); self.end_headers(); self.wfile.write(b"a stranger's\n")
    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = any
    def log_message(self, *_): pass
for port in map(int, sys.argv[2:]):
    threading.Thread(target=ThreadingHTTPServer((sys.argv[1], port), Stranger).serve_forever).start()
"""


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = web_stack.WebHost()
    try:
        web_stack.with_a_run(h)
        h.own = h.sh("hostname -I").split()[0]
        [upstream, *_] = re.findall(r"(?m)^nameserver (\d[\d.]+)", h.sh("cat /etc/resolv.conf"))
        h.sh(f"mkdir -p {AT} && touch {AT}/of-nobody && ip address replace {STRANGER}/32 dev eth0 && iptables -t raw -I PREROUTING -d {STRANGER} -p tcp --syn && cat >{AT}/names.py", input=NAMES)
        h.sh(f"cat >{AT}/somebody.py; systemd-run --quiet --unit cs-names python3 -I {AT}/names.py {upstream} {h.own} {STRANGER}; systemd-run --quiet --unit cs-somebody python3 -I {AT}/somebody.py {STRANGER} {PORT} {web_stack.DEMO} 8080 {DEMOS[0]}", input=SOMEBODY)
        h.sh(f"printf 'nameserver {h.own}\\nsearch lan.example\\n' >/etc/resolv.conf && systemctl restart docker")
        assert h.until(lambda: STRANGER in h.run(f"getent ahostsv4 {OF_NOBODY}").said, 30), "the check itself: the name server does not answer every name"
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.installed = h.install_web()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    up = Up(host)
    # What the tests rest on: from a container of the stack a name that nobody has leads to the stranger, and a connection there is counted.
    before = met(up)
    assert opens(up, [(f"{OF_NOBODY}.example", PORT)], inside=DRIVER) == [(f"{OF_NOBODY}.example", PORT)] and met(up) > before, "the check itself: a container's connection to the stranger is not made, or not counted"
    return up


def met(host) -> int:
    """The connections to the stranger that anybody began."""
    return sum(int(line.split()[0]) for line in host.sh("iptables -t raw -nvxL PREROUTING").splitlines() if STRANGER in line)


def for_a_while(host, *asks) -> list:
    """What `asks` get, again and again for longer than anybody keeps an address that a name had (WEB-342)."""
    end, got = time.monotonic() + 8, []
    while time.monotonic() < end:
        got += [ask() for ask in asks]
        time.sleep(0.3)
    return got


def test_WEB_342_SEC_127_while_the_web_driver_is_gone_nothing_goes_to_whom_its_name_leads_to(stack):
    """WEB-342, SEC-127: the web driver's container is gone, and the host's name server answers its name with a stranger's address: the API, a message that is sent and a WebSocket are answered 502, never by the stranger, to whom no connection is made; the pages are there. The web driver back, the API is."""
    before = met(stack)
    stack.docker("rm", "--force", WEB)
    try:
        got = for_a_while(stack, lambda: asked(stack, "/api/state"), lambda: asked(stack, "/api/sessions/0a1b2c/messages", method="POST", body="a secret of mine"), lambda: asked(stack, "/api/x", ws=True))
        assert MARK in asked(stack, "/").body, "WEB-342: the pages are gone"
        assert {a.status for a in got} == {502} and met(stack) == before, f"WEB-342: {met(stack) - before} connections to the stranger; {next((a for a in got if a.status != 502), None)}"
    finally:
        assert "result" in stack.ask("stack.up")
    assert stack.until(lambda: asked(stack, "/api/state").status == 200, 60), "WEB-342"


def test_WEB_249_SEC_112_a_demo_whose_container_is_gone_is_answered_by_no_stranger(stack):
    """WEB-249, SEC-112, DEV-59: a demo's container is gone while its run is up, and the host's name server answers its name with a stranger's address: a request under the demo's name is answered 502, a WebSocket is refused (the web driver's refusal is a 403), and no connection to the stranger is made."""
    s = web_run(stack.h)
    name = demo_name(s)
    assert answered(stack, "/", name).status == 200, "WEB-330"
    before = met(stack)
    stack.docker("rm", "--force", s.demo)
    got = for_a_while(stack, lambda: (asked(stack, "/", name), asked(stack, "/ws", name, ws=True)))
    assert {(one.status, ws.status in (403, 502)) for one, ws in got} == {(502, True)} and met(stack) == before, f"WEB-249: {met(stack) - before} connections to the stranger; {got[-1]}"


def test_WEB_331_WEB_342_a_demos_port_leads_to_no_stranger_while_the_web_driver_is_gone(stack):
    """WEB-331, WEB-342, SEC-127: with `--bind` the web server passes on what comes in at the demos' ports: the web driver's container gone, a connection there comes to nothing and none to the stranger is made."""
    done = stack.install_web("--bind", stack.h.own)
    assert done.status == 0, done.said[-2500:]
    before = met(stack)
    stack.docker("rm", "--force", WEB)
    try:
        got = for_a_while(stack, lambda: asked(stack, "/", f"{stack.h.own}:{DEMOS[0]}", stack.h.own, DEMOS[0], within=20))
        assert {a.status for a in got} == {0} and met(stack) == before, f"WEB-331: {met(stack) - before} connections to the stranger; {next((a for a in got if a.status), None)}"
    finally:
        assert "result" in stack.ask("stack.up")


def test_WEB_342_WEB_22_the_sign_in_hands_nobodys_cookie_to_a_stranger_while_the_web_server_is_gone(stack):
    """WEB-342, WEB-22, NET-11: the same one container further out: with `--sign-in` the web server's container is gone, and its name leads to the stranger: a request of who is signed in, whose cookie would sign the stranger in too, is answered 502 by the sign-in, and no connection to the stranger is made. The web server back, the API answers."""
    web_google.play(stack.h)
    env = {"OAUTH2_PROXY_CLIENT_ID": "an-id", "OAUTH2_PROXY_CLIENT_SECRET": "a-secret", "OAUTH2_PROXY_COOKIE_SECRET": "0123456789abcdef0123456789abcdef", "HTTPS_PROXY": web_google.PROXY}
    try:
        done = stack.install_web("--sign-in", BOX, "--sign-in-domain", "example.org", "--env", "HTTPS_PROXY", env=env)
        assert done.status == 0, done.said[-2500:]
        cookie = web_google.signed_in(stack.h, BOX, "nina@example.org", 4180, tls=False)
        ask = lambda: asked(stack, "/api/state", BOX, port=4180, headers=[("Cookie", cookie)])  # noqa: E731
        assert ask().status == 200, f"the check itself: {ask()}"
        before = met(stack)
        stack.docker("rm", "--force", SERVER)
        got = for_a_while(stack, ask)
        assert {a.status for a in got} == {502} and met(stack) == before, f"WEB-342, WEB-22: {met(stack) - before} connections to the stranger; {next((a for a in got if a.status != 502), None)}"
        assert "result" in stack.ask("stack.up") and stack.until(lambda: ask().status == 200, 60), f"WEB-342: {ask()}"
    finally:
        done = stack.install_web()
        assert done.status == 0, done.said[-2500:]


# --- the build of the pages where the host's certificates alone open the way (STK-34, STK-16) ---------------------------------------------------------------------

NPM = r"""
import base64, hashlib, http.server, io, json, os, ssl, subprocess, sys, tarfile
os.chdir("@AT@")
for words in (["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.crt", "-days", "3", "-subj", "/CN=who opens TLS", "-addext", "keyUsage=critical,keyCertSign,cRLSign"],
              ["req", "-newkey", "rsa:2048", "-nodes", "-keyout", "npm.key", "-out", "npm.csr", "-subj", "/CN=npm.box"],
              ["x509", "-req", "-in", "npm.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-extfile", "npm.ext", "-out", "npm.crt"]):
    open("npm.ext", "w").write("subjectAltName=DNS:npm.box\nbasicConstraints=critical,CA:false\nauthorityKeyIdentifier=keyid\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n")
    subprocess.run(["openssl", *words], check=True, capture_output=True)
packed = io.BytesIO()
with tarfile.open(fileobj=packed, mode="w:gz") as tar:
    text = json.dumps({"name": "tiny", "version": "1.0.0"}).encode()
    its = tarfile.TarInfo("package/package.json"); its.size = len(text); tar.addfile(its, io.BytesIO(text))
packed = packed.getvalue()
class Registry(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open("fetched", "a") as f:
            f.write(self.path + "\n")
        self.send_response(200 if self.path.endswith(".tgz") else 404); self.send_header("Content-Length", str(len(packed))); self.end_headers(); self.wfile.write(packed)
    def log_message(self, *_): pass
context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); context.load_cert_chain("npm.crt", "npm.key")
server = http.server.ThreadingHTTPServer((sys.argv[1], @REGISTRY@), Registry); server.socket = context.wrap_socket(server.socket, server_side=True)
open("fetched", "w").close()
open("integrity", "w").write("sha512-" + base64.b64encode(hashlib.sha512(packed).digest()).decode())
server.serve_forever()
""".replace("@AT@", AT).replace("@REGISTRY@", str(REGISTRY))
# Every file of every layer of an image, packed or not, and its definition: how many they are, and in which each of these texts is.
LAYERS = r"""
import io, json, subprocess, sys, tarfile
image, *texts = sys.argv[1:]
saved = subprocess.run(["docker", "save", image], check=True, capture_output=True).stdout
found, files = {text: [] for text in texts}, 0
def look(tar, where, deep):
    global files
    for member in tar:
        if member.isfile():
            data = tar.extractfile(member).read()
            files += 1
            [found[text].append(where + member.name) for text in texts if text.encode() in data]
            if deep:
                try:
                    look(tarfile.open(fileobj=io.BytesIO(data)), f"{member.name}: ", False)
                except tarfile.ReadError:
                    pass
look(tarfile.open(fileobj=io.BytesIO(saved)), "", True)
print(json.dumps([files, *found.values()]))
"""


def test_STK_34_STK_16_the_pages_build_by_the_hosts_certificates_and_the_image_holds_none(stack):
    """STK-34, STK-16: a package of the pages comes from a registry whose certificate the host's store alone knows (a proxy that opens TLS). Before the store has it, the build fails: exit status 1, naming the image, and the stack as it was. Once it has, the image is built, with the package from there; and in no layer of it, nor in its definition, is the host's certificate."""
    place = shlex.quote(stack.checkout)
    stack.sh(f"cat >{AT}/npm.py; systemd-run --quiet --unit cs-npm python3 -I {AT}/npm.py {stack.h.own}", input=NPM)
    assert stack.until(lambda: stack.run(f"test -s {AT}/integrity").status == 0, 60), f"the check itself: no registry: {stack.run('journalctl -u cs-npm --no-pager | tail').said}"
    package, lock = json.loads(web_stack.SMALL["web/package.json"]), json.loads(web_stack.SMALL["web/package-lock.json"])
    package["dependencies"] = lock["packages"][""]["dependencies"] = {"tiny": "1.0.0"}
    lock["packages"]["node_modules/tiny"] = {"version": "1.0.0", "resolved": f"https://npm.box:{REGISTRY}/tiny/-/tiny-1.0.0.tgz", "integrity": stack.sh(f"cat {AT}/integrity").strip()}
    for name, text in (("package.json", json.dumps(package)), ("package-lock.json", json.dumps(lock)), (".npmrc", "fetch-retries=0\n")):
        stack.sh(f"cat >{place}/web/{name}", user=NAME, input=text)
    stack.committed("a package for the pages")
    before = stack.ids()
    done = stack.install_web("--bind", stack.h.own)
    assert done.status == 1 and "claude-sandbox-web-server" in done.said and re.search("(?i)certificate|UNABLE_TO|SELF_SIGNED", done.said), f"the check itself: built without the certificate: {done.status}: {done.said[-2500:]}"
    assert stack.ids() == before and not stack.sh(f"cat {AT}/fetched"), "STK-34: the stack is another"
    stack.sh(f"cp {AT}/ca.crt /usr/local/share/ca-certificates/who-opens-tls.crt && update-ca-certificates >/dev/null 2>&1")
    done = stack.install_web("--bind", stack.h.own)
    assert done.status == 0, f"STK-34, STK-16: the pages' build does not go by the host's certificates: {done.said[-2500:]}"
    assert "/tiny/-/tiny-1.0.0.tgz" in stack.sh(f"cat {AT}/fetched"), "the check itself: the package came from elsewhere"
    lines = [ln for ln in stack.sh(f"cat {AT}/ca.crt").splitlines() if "-----" not in ln]
    files, page, certificate = json.loads(stack.python(LAYERS, "claude-sandbox-web-server", MARK, lines[2], user="root"))
    assert files > 100 and page, f"the check itself: the page is in no layer, of {files} files"
    assert not certificate, f"STK-34: the host's certificate is in {certificate}"
