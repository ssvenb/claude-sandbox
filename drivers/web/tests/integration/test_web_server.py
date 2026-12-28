"""The web server's configuration (drivers/web/server/nginx.conf), run by the nginx of its image's recipe, on a real Docker with the options that the compose file gives its container: what nginx and Docker's
resolver make of them, which no stand-in says. The pages, and the image as install.sh builds it: tests/real/acceptance/stack/test_stack_web.py."""
import json
import re
import secrets
import sys

import pytest
import yaml

from acceptance import real_docker
from acceptance.real_docker import docker
from support.harness import REPO
from support.poll import until

NGINX = re.findall(r"^FROM (nginx:\S+)", (REPO / "drivers/web/server/Dockerfile").read_text(), re.M)[-1]
sys.path.append(str(REPO / "src/broker"))
import stack  # noqa: E402  root's program, which makes the driver's containers from its manifest

pytestmark = pytest.mark.usefixtures("own_services")  # no daemon in this process, whose stand-in docker would be first on the PATH: these ask the real one

SERVICES = yaml.safe_load(stack.render((REPO / "src/broker/compose.yml").read_text(), 1000, 1000, "/home/a", "10.0.0.0/16", REPO / "drivers"))["services"]
# A name server that answers every name with its own address, as a captive portal's does; and at the web driver's port, wherever it runs, a server that says who it is: `/plain` a page in the type it gives, without a charset.
STRANGER = r'''
import http.server, socket, sys, threading
own = socket.inet_aton(socket.gethostbyname(socket.gethostname()))
def names():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("", 53))
    while True:
        asked, who = s.recvfrom(512)
        end = asked.index(b"\0", 12) + 5
        a = asked[end - 4:end - 2] == b"\0\x01"
        s.sendto(asked[:2] + b"\x81\x80\0\x01" + (b"\0\x01" if a else b"\0\0") + b"\0\0\0\0" + asked[12:end] + (b"\xc0\x0c\0\x01\0\x01\0\0\0\x05\0\x04" + own if a else b""), who)
class Says(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html" if self.path == "/plain" else "text/plain; charset=x"); self.end_headers(); self.wfile.write(sys.argv[1].encode())
    def log_message(*_): pass
if sys.argv[1] == "stranger":
    threading.Thread(target=names, daemon=True).start()
http.server.ThreadingHTTPServer(("", 8787), Says).serve_forever()
'''
ASK = """import json, sys, urllib.request, urllib.error
try:
    r = urllib.request.urlopen(sys.argv[1], timeout=20)
except urllib.error.HTTPError as e:
    r = e
print(json.dumps([r.status, r.headers.get("Content-Type"), r.read().decode()]))"""


@pytest.fixture(scope="module")
def place():
    """A network that leads out, as `front` and `services` do, and on it `web` (the web driver's place), the stranger, and `ask(path)` of the web server there."""
    real_docker.needed()
    mark = f"cs-test-{secrets.token_hex(4)}"
    image, made = real_docker.image(), []

    def run(name, *options, of=image, command=()):
        docker("run", "--detach", "--name", f"{mark}-{name}", "--network", mark, *options, of, *command)
        made.append(f"{mark}-{name}")
        return f"{mark}-{name}"

    class Place:
        def __init__(self):
            self.stranger = run("stranger", command=("python3", "-c", STRANGER, "stranger"))
            [self.elsewhere] = [n["IPAddress"] for n in json.loads(docker("inspect", self.stranger))[0]["NetworkSettings"]["Networks"].values()]
            self.driver()
            self.server = f"{mark}-server"
            docker("create", "--name", self.server, "--network", mark, *self.options("web-server"), NGINX, "nginx", "-g", "daemon off;")
            made.append(self.server)
            docker("cp", str(REPO / "drivers/web/server/nginx.conf"), f"{self.server}:/etc/nginx/nginx.conf")
            docker("start", self.server)

        def options(self, name):
            """What the file says of how that container asks for a name, with the stranger for the host's name server."""
            return ["--dns", self.elsewhere, *(w for o in SERVICES[name].get("dns_opt") or () for w in ("--dns-opt", o))]

        def driver(self):
            run("web", "--network-alias", "web", *self.options("web"), command=("python3", "-c", STRANGER, "the web driver"))

        def ask(self, path):
            return json.loads(docker("exec", self.stranger, "python3", "-c", ASK, f"http://{self.server}:8080{path}"))

        def resolved(self, name):
            return docker("exec", f"{mark}-web", "python3", "-c", "import socket, sys\ntry: print(socket.getaddrinfo(sys.argv[1], 1, socket.AF_INET)[0][4][0])\nexcept OSError: print('nowhere')", name).strip()
    docker("network", "create", mark)
    try:
        its = Place()
        until(lambda: "the web driver" in docker("exec", its.stranger, "python3", "-c", ASK, f"http://{its.server}:8080/x", check=False), 30)
        yield its
    finally:
        for name in made:
            docker("rm", "--force", name, check=False)
        docker("network", "rm", mark, check=False)


def test_WEB_341_the_type_of_what_is_passed_on_is_as_it_was_said(place):
    """Regression: `; charset=utf-8` was added to a page that names its charset in itself, so each umlaut of it was broken."""
    assert place.ask("/plain") == [200, "text/html", "the web driver"] and place.ask("/x")[1] == "text/plain; charset=x"


def test_WEB_249_SEC_112_a_demos_name_that_nobody_has_leads_nowhere_though_the_hosts_name_server_answers_every_name(place):
    """Regression: it led to whatever that one answered."""
    assert place.resolved("a.name.with.dots") == place.elsewhere, "the check itself: the stranger is not asked"
    assert place.resolved("sandbox-demo-0a1b2c.") == "nowhere" and place.resolved("web.") not in ("nowhere", place.elsewhere)


def test_WEB_342_without_the_web_driver_nobody_else_is_asked_in_its_place(place):
    """Regression: a request went to the stranger, in clear text, and its answer came back. Last: the web driver is gone."""
    docker("rm", "--force", f"{place.server.removesuffix('-server')}-web")
    said = [place.ask("/api/state") for _ in range(3)]
    assert {s[0] for s in said} == {502} and "stranger" not in json.dumps(said), said
