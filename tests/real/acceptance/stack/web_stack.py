"""A host of the test's own (stack_host.py) whose stack has the web UI, for steps 5.8 to 5.10 of stage 5 (REQUIREMENTS.md › Services › The services' containers: STK-30 to STK-36; › Web UI; ARCHITECTURE.md › The web UI's containers).
stack_host.py's own `.install()` skips the web driver, so that no other test builds the pages.

    WebHost(pages="small")    a Host whose checkout has web/ too, and whose Docker asks a mirror of Docker Hub, which has no pull limit, before Docker Hub itself; "small": the pages are built by a build of a moment (SMALL), the files of web/ otherwise as they
                              are; "real": as they are, which takes npm a minute
      .install_web(*args, env=)   ./install.sh --yes --no-launchers … as NAME, with every driver
      .web                   the names of the web driver's containers there are; `WEB`, `SERVER`, `SIGN_IN`, `DRIVER`: the containers' names
    asked(host, …)           a request made there, by a process of NAME's (or `inside` a container that has Python): an Answer
      .status, .headers ([[name, value]] in their order), .get(name), .body (text), .began (seconds until the answer began), .error where there is no answer
    update_command(answer), has(words, flag, value)    the words of the `./install.sh …` that `GET /api/server` answered (WEB-335), and whether a flag is among them with that value
    types(ask)               of ECHO's answers those whose Content-Type came as another than it gave (WEB-341)
    websocket_client(host, code, given, inside=)   what a program of the test's own that speaks WebSocket prints
    opens(host, at, inside=, user=)       those of these [(address, port)] at which a connection is opened from there
    places(host, *names)     every (address, port) of these containers at which something listens
    addresses(host, name)    {network: address} of a container
    network(host, name)      Docker's word on a network
    ECHO                     a server for a demo's place: it says what it was asked, streams, takes and gives any number of bytes, and answers a WebSocket (see there)"""
from __future__ import annotations

import base64
import contextlib
import json
import secrets
import shlex
import subprocess
import urllib.parse
from dataclasses import dataclass, field

from support.harness import REPO

from acceptance import stack_host, vscode_code
from real.acceptance.stack import stack_runs
from acceptance.stack_host import NAME, UID
from acceptance.stack_stub import DRIVERS_IMAGE, texts

WEB, SERVER, SIGN_IN, DRIVER = (f"claude-sandbox-{n}-1" for n in ("web", "web-server", "sign-in", "orchestrator"))
MIRROR = "https://mirror.gcr.io"
PORT = 8787  # WEB-02
DEMOS = range(17840, 17872)  # WEB-331
MARK = "the pages of a small build"
# In the place of the pages' own build: what `npm ci && npm run build` leaves in web/dist (WEB-10), of the same kinds of file, made by Node alone.
SMALL = {
    "web/package.json": json.dumps({"name": "sandbox-web-ui", "private": True, "version": "0.0.0", "type": "module", "scripts": {"build": "node small-build.mjs"}, "engines": {"node": ">=20.19"}}),
    "web/package-lock.json": json.dumps({"name": "sandbox-web-ui", "version": "0.0.0", "lockfileVersion": 3, "requires": True, "packages": {"": {"name": "sandbox-web-ui", "version": "0.0.0", "engines": {"node": ">=20.19"}}}}),
    "web/small-build.mjs": """import { mkdirSync, writeFileSync } from 'node:fs';
mkdirSync('dist/assets', { recursive: true });
writeFileSync('dist/index.html', '<!doctype html><title>Sandboxes</title><script src="/assets/app-1a2b3c.js"></script><p>%s</p>');
writeFileSync('dist/assets/app-1a2b3c.js', 'window.loaded = 1;');
writeFileSync('dist/assets/app-1a2b3c.css', 'p { color: red }');
writeFileSync('dist/assets/font-1a2b3c.woff2', Buffer.from([0x77, 0x4f, 0x46, 0x32, 0, 255]));
writeFileSync('dist/assets/picture-1a2b3c.svg', '<svg xmlns="http://www.w3.org/2000/svg"/>');
""" % MARK,
}


class WebHost(stack_host.Host):
    left_out = ("sign-in",)  # until `--sign-in` is given

    def __init__(self, pages: str = "small"):
        super().__init__()
        try:
            self.sh(f"jq '. + {{\"registry-mirrors\": [\"{MIRROR}\"]}}' /etc/docker/daemon.json >/etc/docker/new && mv /etc/docker/new /etc/docker/daemon.json && systemctl restart docker")
            files = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "web", ":!web/tests"], cwd=REPO, capture_output=True, check=True).stdout
            there = b"\0".join(f for f in files.split(b"\0") if f and (REPO / f.decode()).exists())
            tar = subprocess.run(["tar", "--create", "--null", "--files-from=-", "--file=-"], cwd=REPO, input=there, capture_output=True, check=True).stdout
            self._unpacked(tar, self.checkout)
            for name, text in SMALL.items() if pages == "small" else ():
                self.sh(f"cat >{shlex.quote(f'{self.checkout}/{name}')}", user=NAME, input=text)
            self.committed("the web pages")
        except BaseException:
            self.close()
            raise

    def install_web(self, *args, env: dict | None = None) -> stack_host.Done:
        return self.up_first(self.run(f"{shlex.quote(self.checkout)}/install.sh --yes --no-launchers {shlex.join(args)}", user=NAME, env=env, timeout=1200))

    @property
    def web(self) -> list[str]:
        return [n for n in self.docker("ps", "--all", "--format", "{{.Names}}").split() if n in (WEB, SERVER, SIGN_IN)]


@dataclass
class Answer:
    status: int = 0
    headers: list = field(default_factory=list)
    body: str = ""
    began: float = 0
    error: str = ""

    def get(self, name: str) -> str | None:
        return next((v for k, v in self.headers if k.lower() == name.lower()), None)


ASK = r"""
import http.client, json, socket, ssl, sys, time
a = json.loads(sys.argv[1])
class Raw(http.client.HTTPConnection):
    _http_vsn_str = "HTTP/1.1"
    def connect(self):
        self.sock = socket.create_connection((a["address"], a["port"]), 15)
        self.sock.settimeout(a["within"])
        if a["tls"]:
            c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
            self.sock = c.wrap_socket(self.sock, server_hostname=a["host"].partition(":")[0])
said = {}
began = time.monotonic()
try:
    c = Raw(a["address"], a["port"])
    c._validate_path = lambda url: None
    c.putrequest(a["method"], a["path"], skip_host=True, skip_accept_encoding=True)
    for k, v in [["Host", a["host"]], *a["headers"]]:
        c.putheader(k, v)
    body = a["body"].encode() if a["body"] is not None else None
    if body is not None:
        c.putheader("Content-Length", str(len(body)))
    c.endheaders(body)
    r = c.getresponse()
    said = {"status": r.status, "headers": r.getheaders(), "began": time.monotonic() - began}
    if r.status == 101:
        got = b""
        while len(got) < 2 or len(got) < 2 + got[1]:
            more = r.fp.read1(1000)
            if not more:
                break
            got += more
        said["body"] = got[2:].decode(errors="replace")
    else:
        said["body"] = r.read().decode(errors="replace")
except (OSError, http.client.HTTPException) as e:
    said["error"] = repr(e)
print(json.dumps(said))
"""
WS = [["Connection", "Upgrade"], ["Upgrade", "websocket"], ["Sec-WebSocket-Version", "13"], ["Sec-WebSocket-Key", "dGhlIHNhbXBsZSBub25jZQ=="]]


def asked(host, path: str = "/", name: str | None = None, address: str = "127.0.0.1", port: int = PORT, method: str = "GET", headers=(), body: str | None = None, tls: bool = False, ws: bool = False, within: int = 60,
          inside: str | None = None, user: str = NAME) -> Answer:
    """`name`: the Host, as a browser puts it there; without one, the address and port."""
    given = json.dumps({"address": address, "port": port, "host": name or f"{address}:{port}", "path": path, "method": method, "headers": [*map(list, headers), *(WS if ws else ())], "body": body, "tls": tls, "within": within})
    said = host.sh(shlex.join(["docker", "exec", "-i", inside, "python3", "-I", "-", given]), input=ASK, timeout=within + 60) if inside else host.python(ASK, given, user=user, timeout=within + 60)
    return Answer(**json.loads(said))


OPENS = """import json, socket, sys
from concurrent.futures import ThreadPoolExecutor
def there(at):
    try:
        socket.create_connection((at[0], at[1]), 4).close()
        return True
    except OSError:
        return False
places = json.load(open(sys.argv[1])) if sys.argv[1].startswith("/") else json.loads(sys.argv[1])
with ThreadPoolExecutor(64) as each:
    print(json.dumps([at for at, yes in zip(places, each.map(there, places)) if yes]))
"""


def update_command(answer: Answer) -> list[str]:
    """WEB-335: the words of `./install.sh …` as `GET /api/server` gives it, as a shell takes them that a user pastes it into."""
    said = [t for t in texts(json.loads(answer.body)) if "./install.sh" in str(t)]
    assert len(said) == 1, f"WEB-335: not one command with ./install.sh: {answer}"
    return shlex.split(said[0].partition("./install.sh")[2])


def has(words: list[str], flag: str, value: str) -> bool:
    return f"{flag}={value}" in words or (flag, value) in zip(words, words[1:])


TYPES = ("text/html", "text/plain", "text/xml", "application/javascript", "application/json", "text/html; charset=windows-1252", "Text/HTML ;Charset=\"iso-8859-1\"")


def types(ask) -> dict:
    """WEB-341: of ECHO's answers with these types, asked for by `ask(path)`: {the type it gave: the one that came}, those that are another."""
    came = {given: ask(f"/typed?{urllib.parse.quote(given)}") for given in TYPES}
    return {given: got.get("Content-Type") or got for given, got in came.items() if [v for k, v in got.headers if k.lower() == "content-type"] != [given]}


def opens(host, at, inside: str | None = None, user: str = NAME) -> list[tuple]:
    given = json.dumps([list(p) for p in at])
    said = host.sh(shlex.join(["docker", "exec", "-i", inside, "python3", "-I", "-", given]), input=OPENS) if inside else host.python(OPENS, given, user=user)
    return [tuple(p) for p in json.loads(said)]


def addresses(host, name: str) -> dict[str, str]:
    return {n: e["IPAddress"] for n, e in json.loads(host.docker("inspect", name))[0]["NetworkSettings"]["Networks"].items()}


def network(host, name: str) -> dict:
    return json.loads(host.docker("network", "inspect", name))[0]


# At the place of the demo's program: GET answers what it was asked, {"demo", "method", "path", "headers", "body"}; `/big/<n>` n bytes; `/slow/<s>` begins to answer after s seconds; `/events/<n>/<s>` n events, one every s seconds, each with the time it was sent; `/echo` answers each chunk of a body as it comes; any other body is
# read to its end and its length and SHA-256 said; `/headers` answers with headers that nginx would take for itself; `/typed?<type>` with that Content-Type, `/typed` with none. A WebSocket: "ready", then each message echoed. PORT is replaced by the port.
ECHO = r'''#!/usr/local/bin/python3
import base64, hashlib, json, os, signal, struct, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Demo(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        if self.path == "/echo":  # chunk by chunk
            self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); self.close_connection = True
            while n := int(self.rfile.readline() or b"0", 16):
                data = self.rfile.read(n); self.rfile.readline()
                self.wfile.write(b"%x\r\n%s\r\n" % (n, data)); self.wfile.flush()
            self.rfile.readline(); self.wfile.write(b"0\r\n\r\n")
            return
        size, sha = int(self.headers.get("Content-Length") or 0), hashlib.sha256()
        left, kept = size, b""
        while left:
            part = self.rfile.read(min(left, 1 << 20))
            if not part:
                return
            sha.update(part); left -= len(part); kept = (kept + part)[:2000]
        words = self.path.partition("?")[0].strip("/").split("/")
        if self.headers.get("Upgrade", "").lower() == "websocket":
            return self.socket()
        if words[0] == "big":
            n = int(words[1])
            self.send_response(200); self.send_header("Content-Length", str(n)); self.end_headers()
            block = b"x" * (1 << 20)
            while n:
                n -= self.wfile.write(block[:min(n, 1 << 20)])
            return
        if words[0] == "events":
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers()
            for i in range(int(words[1])):
                if i:
                    time.sleep(float(words[2]))
                self.wfile.write(b"data: %d %f\n\n" % (i, time.time())); self.wfile.flush()
            self.close_connection = True
            return
        if words[0] == "slow":
            time.sleep(float(words[1]))
        body = json.dumps({"demo": os.environ.get("SANDBOX_DEMO_NAME"), "method": self.command, "path": self.path, "headers": self.headers.items(), "size": size, "sha256": sha.hexdigest(), "body": kept.decode(errors="replace")}).encode()
        self.send_response(200)
        if words[0] == "headers":
            for k, v in (("X-Accel-Redirect", "/chat"), ("X-Accel-Expires", "60"), ("X-Accel-Limit-Rate", "10"), ("Set-Cookie", "a=1"), ("Set-Cookie", "b=2"), ("Content-Security-Policy", "default-src 'none'"), ("X_Odd", "kept")):
                self.send_header(k, v)
        if self.path.startswith("/typed?"):
            self.send_header("Content-Type", urllib.parse.unquote(self.path.partition("?")[2]))
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = do_PROPFIND = do_GET
    def socket(self):
        accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        for name, value in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", accept)):
            self.send_header(name, value)
        self.end_headers()
        self.close_connection = True
        def say(data, kind=1):
            n = len(data)
            self.wfile.write(bytes([0x80 | kind]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)) + data); self.wfile.flush()
        say(b"ready")
        while (head := self.rfile.read(2)) and len(head) == 2:
            n = head[1] & 127
            n = struct.unpack(">H", self.rfile.read(2))[0] if n == 126 else struct.unpack(">Q", self.rfile.read(8))[0] if n == 127 else n
            mask = self.rfile.read(4) if head[1] & 128 else b"\0" * 4
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(n)))
            if head[0] & 15 == 8:
                return say(data, 8)
            if head[0] & 15 in (1, 2):
                say(data, head[0] & 15)
    def log_message(self, *_):
        pass
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
ThreadingHTTPServer(("0.0.0.0", PORT), Demo).serve_forever()
'''


# --- a run with a demo and VS Code on it ------------------------------------------------------------------------------------------------------------------------------

ROLE, DEMO = "coder", 5173


def with_a_run(h) -> None:
    """Before install.sh: a project whose runs have a demo, ECHO, and VS Code, with small images; `.runs`, `.one` (web_run())."""
    stack_runs.lay_out(h)
    program, place = "/opt/plugins/dev-server/bin/demo-server", shlex.quote(h.checkout)
    serves = base64.b64encode(ECHO.replace("PORT)", f"{DEMO})").encode()).decode()
    h.sh(f"cat >{place}/Dockerfile", user=NAME, input=stack_runs.RECIPE.replace("ENTRYPOINT", f"RUN mkdir -p {program.rpartition('/')[0]} && echo {serves} | base64 -d >{program} && chmod 755 {program}\nENTRYPOINT"))
    h.sh(f"cat >{place}/plugins/vs-code/vscode.Dockerfile", user=NAME, input=vscode_code.RECIPE)
    h.committed("small images, and a demo's server")
    h.sh(f"cat >{stack_host.SETTINGS}/roles.json", user=NAME, input=json.dumps({ROLE: {"demo": True}}))
    stack_runs.project(h, stack_runs.PROJECT, {"dev-server": {"enabled": True, "command": "serve", "port": DEMO}, "vs-code": {"enabled": True}})
    h.runs, h.one = stack_runs.Runs(h), None


def web_run(h):
    """The file's session, up, with `.demo`, `.vscode` (its containers' names) and `.page` (VS Code's path); its first use starts it."""
    if h.one is None:
        s = h.one = h.runs.start(role=ROLE).up()
        s.demo, s.vscode, s.page = f"sandbox-demo-{s.run}", f"claude-sandbox-vscode-{UID}-{s.run}", f"/plugins/vs-code/{s.run}/"
        assert h.until(lambda: s.demo in stack_runs.names(h), 120), f"DEV-54: no demo's container: {stack_runs.names(h)}\n{s.said()[-2500:]}"
    return h.one


def answered(host, path: str, name: str | None = None, but=(0, 502, 503), within: float = 120, **more) -> Answer:
    """What is answered once the web UI knows of the run: it learns of a demo and of VS Code a moment after they are there."""
    last = []
    host.until(lambda: last.append(asked(host, path, name, **more)) or last[-1].status not in but, within)
    return last[-1]


def settled(host) -> None:
    """Root's unit is through with what it does at a boot: a container that Docker itself started again may be made anew until then."""
    state = lambda: host.sh("systemctl show --property ActiveState --value claude-sandbox-stack.service").strip()  # noqa: E731
    assert host.until(lambda: state() not in ("activating", "deactivating", "reloading"), 180), f"STK-03: root's unit is still {state()}"


def without_runs(host) -> None:
    """The file's session is over and nothing of its networks is left."""
    if host.one is not None:
        host.one.stop(), host.one.over()
        host.one = None
    left = lambda: [n for n in host.docker("network", "ls", "--format", "{{.Name}}").split() if n not in ("bridge", "host", "none") and not n.startswith("claude-sandbox_")]  # noqa: E731
    assert host.until(lambda: not left(), 90), f"NET-07: the networks of a run that is over: {left()}"


def demo_name(s, port: int = PORT, host_name: str = "localhost") -> str:
    return f"{s.run}-{DEMO}.{host_name}:{port}"


def listening(host, name: str) -> list[int]:
    """The ports at which something listens in a container, but Docker's own resolver's: by its first process's /proc, as root of the host, whatever programs the container has."""
    pid = json.loads(host.docker("inspect", name))[0]["State"]["Pid"]
    lines = host.sh(f"cat /proc/{pid}/net/tcp /proc/{pid}/net/tcp6").splitlines()
    return sorted({int(words[1].rpartition(":")[2], 16) for words in map(str.split, lines) if len(words) > 3 and words[3] == "0A" and not words[1].startswith("0B00007F")})


def places(host, *containers: str) -> list[tuple]:
    """Every (address, port) of these at which something listens; of the demos' 32 ports, which one program opens in one line, the first and the last."""
    return [(a, p) for name in containers for a in addresses(host, name).values() for p in listening(host, name) if p not in DEMOS[1:-1]]


def websocket_client(host, code: str, given, inside: str | None = None, timeout: int = 300):
    """What a program that uses `websockets` prints, as JSON; `given` is its one argument, as JSON. It runs on the host's own network, by the drivers' image, whose Python has that package: the environment that install.sh makes on the host has only what runs there of the sandbox. Or `inside` a container of that image."""
    where = ["exec", "-i", inside, "/opt/venv/bin/python"] if inside else ["run", "--rm", "-i", "--network", "host", "--entrypoint", "/opt/venv/bin/python", DRIVERS_IMAGE]
    return json.loads(host.sh(shlex.join(["docker", *where, "-", json.dumps(given)]), input=code, timeout=timeout))


@contextlib.contextmanager
def beside(host, *options: str, image: str = "claude-sandbox-runs"):
    """A container of root's making, with these options of `docker run`, in which a test looks from where nothing of the sandbox's runs: its name."""
    name = f"cs-test-{secrets.token_hex(4)}"
    host.docker("run", "--detach", "--rm", "--name", name, "--entrypoint", "sleep", *options, image, "3600")
    try:
        yield name
    finally:
        host.run(f"docker rm --force {name}")


def bounded(host, name: str) -> dict:
    """SEC-110, SEC-107 of a container without Python: as Docker has it, and as the kernel has its first process: NAME's, with nothing to gain, a root it cannot write to, and no packet passed on; Docker's word on it."""
    c = stack_runs.container(host, name)
    how, pid = c["HostConfig"], c["State"]["Pid"]
    assert how["CapDrop"] == ["ALL"] and not how["CapAdd"] and not how["Privileged"] and not how["Devices"] and how["ReadonlyRootfs"], f"SEC-110: {name}: {how['CapDrop']} {how['CapAdd']} {how['Privileged']} {how['ReadonlyRootfs']}"
    assert "host" not in (how["NetworkMode"], how["PidMode"], how["IpcMode"], how["UTSMode"], how["CgroupnsMode"]), f"SEC-110: {name}: a namespace of the host's"
    status = dict(line.split(":", 1) for line in host.sh(f"cat /proc/{pid}/status").splitlines())
    assert {status[k].strip() for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")} == {"0" * 16} and status["NoNewPrivs"].strip() == "1" and set(status["Uid"].split()) == {str(UID)}, f"SEC-110: {name}: {status['Uid']} {status['CapEff']}"
    assert host.sh(f"nsenter -t {pid} -n cat /proc/sys/net/ipv4/ip_forward").strip() == "0", f"SEC-107: {name} passes packets on"
    return c


def mounts(host, name: str) -> dict[str, bool]:
    """{place: whether it is written} of what a container has mounted, but a /tmp of its own and what each is handed of itself."""
    return {m["Destination"]: m["RW"] for m in stack_runs.container(host, name)["Mounts"] if m["Type"] != "tmpfs" and not stack_host.of_itself(m["Destination"])}


def published(host, name: str) -> dict[int, set]:
    """{port of the host: the addresses it is published at} of a container."""
    found = {}
    for bindings in (stack_runs.container(host, name)["HostConfig"]["PortBindings"] or {}).values():
        for b in bindings or ():
            found.setdefault(int(b["HostPort"]), set()).add(b["HostIp"] or "0.0.0.0")
    return found
