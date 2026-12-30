"""A stand-in for Docker's API on a unix socket, as sandbox_api calls it: POST /v1.41/containers/create, which
the tests' docker stand-ins (CLIs, which keep their containers in files) cannot answer, and the networks' requests.
`on_create(name, body)` keeps the container where its CLI stand-in finds it and answers its id, or raises Answer for
an error status. A container that `docker start` starts detached and that does something (fake_docker.py's on-start) runs here, in this process,
which outlives whoever started it, as Docker does (Containers): its log, its attachments, its wait. The networks are kept in `networks.json` of `directory`, where fake_docker.py's `network rm` and
`network disconnect` find them (Networks). What becomes of the containers is told whoever asks for `/events` (Events)."""
import contextlib
import fcntl
import json
import os
import queue
import shutil
import signal
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler

import own_containers


class Answer(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class Networks:
    """The networks a stand-in Docker has, in `directory`: {id: as Docker's API gives one}."""

    def __init__(self, directory):
        self.file = os.path.join(directory, "networks.json")

    def change(self, fn):
        """`fn(networks)` on them as they are, kept after it: its answer."""
        with open(self.file + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            found = {}
            if os.path.exists(self.file):
                with open(self.file) as f:
                    found = json.load(f)
            answer = fn(found)
            tmp = f"{self.file}.{os.getpid()}-{threading.get_ident()}.tmp"
            with open(tmp, "w") as f:
                json.dump(found, f)
            os.replace(tmp, self.file)
            return answer

    def asked(self, method, path, body):
        """(status, answer) of a request on the networks."""
        what = path.removeprefix("/v1.41/networks").strip("/").split("/")

        def named(found, ref):
            return next((n for n in found.values() if ref in (n["Id"], n["Name"])), None)

        def create(found):
            if named(found, body["Name"]):
                return 409, {"message": f"network with name {body['Name']} already exists"}
            nid = os.urandom(32).hex()
            found[nid] = {**{k: v for k, v in body.items() if k != "CheckDuplicate"}, "Id": nid, "Containers": {}}
            return 201, {"Id": nid, "Warning": ""}

        def one(found):
            n = named(found, what[0])
            if n is None:
                return 404, {"message": f"network {what[0]} not found"}
            if what[1:] == ["connect"]:
                n["Containers"][body["Container"]] = {"Name": body["Container"]}
            return 200, n
        return self.change(create if (method, what) == ("POST", ["create"]) else (lambda found: (200, list(found.values()))) if what == [""] else one)


class Events:
    """What became of the containers, as Docker tells of it: create, start, die and destroy, of those this engine was asked to make."""

    def __init__(self):
        self.changed, self.told, self.known = threading.Condition(), [], {}

    def add(self, cid, action, **more):
        if cid in self.known:
            now = time.time()
            with self.changed:
                self.told.append((now, {"Type": "container", "Action": action, "time": int(now), "Actor": {"ID": cid, "Attributes": {**self.known[cid], **more}}}))
                self.changed.notify_all()

    def since(self, when, wanted):
        """Each of them, from `when` on, of the containers with the labels `wanted` ("name=value" each), as they come."""
        n = 0
        while True:
            with self.changed:
                while len(self.told) <= n:
                    self.changed.wait()
                at, event = self.told[n]
            n += 1
            if at >= when and all(event["Actor"]["Attributes"].get(w.split("=", 1)[0]) == w.split("=", 1)[1] for w in wanted):
                yield event


class Ran:
    """A container that runs, or ran: what it printed, [(1 or 2, bytes)], who hears it live, and how it ended."""

    def __init__(self, tty):
        self.tty, self.changed = tty, threading.Condition()
        self.printed, self.heard, self.code, self.proc, self.into = [], [], None, None, None
        self.own = self.lays = False  # one of the runs' own; an executor's, which lays out its plan's files

    def add(self, which, data):
        with self.changed:
            self.printed.append((which, data))
            for q in self.heard:
                q.put((which, data))
            self.changed.notify_all()

    def frame(self, which, data):
        return data if self.tty else struct.pack(">BxxxL", which, len(data)) + data


class Containers:
    """The containers started detached, by id. How each ended is kept in `directory` too (`exit-<id>`), where fake_docker.py's inspect finds it, and what it printed
    (`log-<id>`), where its logs does."""

    def __init__(self, directory, events):
        self.dir, self.lock, self.ran, self.events, self.ending = directory, threading.Lock(), {}, events, []

    def of(self, cid, tty=False):
        with self.lock:
            return self.ran.setdefault(cid, Ran(tty))

    def start(self, cid, tty, argv=None, env=None, own=None):
        """`argv` as the container's program: on pipes, or on a terminal of its own; or, of the runs' own, `own` (own_containers.py's process)."""
        ran = self.of(cid)
        ran.tty, ran.own = tty, own is not None
        self.events.add(cid, "start")
        if own is not None:
            what, told = os.pipe()
            place = own["env"].get(own_containers.PLACE)
            if place and any("executor.py" in word for word in own["argv"]) and not any(r.own and r.lays and r.code is None for r in self.ran.values() if r is not ran):
                shutil.rmtree(place, ignore_errors=True)  # its /tmp is its own, and new
            ran.lays = any("executor.py" in word for word in own["argv"])
            ran.proc = subprocess.Popen([sys.executable, "-I", own_containers.__file__, str(what)], pass_fds=(what,), cwd="/", env={},
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            os.close(what)
            with os.fdopen(told, "w") as f:
                json.dump(own, f)
            ran.into, outputs = None, [(1, ran.proc.stdout), (2, ran.proc.stderr)]
        elif tty:
            ours, theirs = os.openpty()
            ran.proc = subprocess.Popen(argv, env=env, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True,
                                        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
            os.close(theirs)
            ran.into, outputs = ours, [(1, open(ours, "rb", buffering=0, closefd=False))]
        else:
            ran.proc = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            ran.into, outputs = ran.proc.stdin.fileno(), [(1, ran.proc.stdout), (2, ran.proc.stderr)]

        def read(which, output):
            with output, contextlib.suppress(OSError):  # a terminal's end
                while data := os.read(output.fileno(), 1 << 16):
                    ran.add(which, data)
                    with open(os.path.join(self.dir, f"log-{cid}"), "ab") as f:
                        f.write(data)
        readers = [threading.Thread(target=read, args=one, daemon=True) for one in outputs]
        for r in readers:
            r.start()

        def over():
            code = ran.proc.wait()
            for r in readers:
                r.join(5)
            self.ended(cid, code if code >= 0 else 128 - code)
        ending = threading.Thread(target=over, daemon=True, name=f"container {cid}")
        ending.start()
        self.ending.append(ending)

    def ended(self, cid, code):
        ran = self.of(cid)
        with open(os.path.join(self.dir, f"exit-{cid}"), "w") as f:
            f.write(str(code))
        with ran.changed:
            ran.code = code if ran.code is None else ran.code
            for q in ran.heard:
                q.put(None)
            ran.changed.notify_all()
        self.events.add(cid, "die", exitCode=str(ran.code))

    def signal(self, cid, signum):
        ran = self.of(cid)
        if ran.own and ran.code is None:
            own_containers.kill(ran.proc.pid, signum)
        elif ran.proc is not None and ran.code is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(ran.proc.pid, signum)

    def stop(self):
        for cid in list(self.ran):
            self.signal(cid, signal.SIGKILL)
        for ending in list(self.ending):
            ending.join(20)  # how it ended is written: the directory may go


def serve(on_create, directory=None):
    """The engine, listening in a thread of this process; its socket's DOCKER_HOST (unix://…)."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/v1.41/networks"):
                return self.reply(*networks.asked("GET", path, None))
            if path == "/v1.41/_ping":
                return self.reply(200, "OK")
            if path == "/v1.41/events":
                return self.events(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query))
            if path.startswith("/v1.41/containers/") and path.endswith("/logs"):
                return self.logs(path.split("/")[3], "follow=1" in self.path)
            self.reply(404, {"message": f"page not found: {path}"})

        def do_POST(self):
            url = urllib.parse.urlsplit(self.path)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if url.path.startswith("/v1.41/networks"):
                return self.reply(*networks.asked("POST", url.path, body))
            if url.path.startswith("/v1.41/containers/") and url.path.count("/") == 4:
                return self.container(*url.path.split("/")[3:], urllib.parse.parse_qs(url.query), body)
            if url.path != "/v1.41/containers/create":
                return self.reply(404, {"message": f"page not found: {url.path}"})
            try:
                name = urllib.parse.parse_qs(url.query)["name"][0]
                cid = on_create(name, body)
            except Answer as e:
                return self.reply(e.status, {"message": e.message})
            events.known[cid] = {"name": name, **body["Labels"]}
            events.add(cid, "create")
            self.reply(201, {"Id": cid, "Warnings": []})

        def events(self, asked):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.flush()
            with contextlib.suppress(OSError):
                for event in events.since(float(asked["since"][0]), json.loads(asked["filters"][0]).get("label") or []):
                    self.wfile.write(json.dumps(event).encode() + b"\n")

        def raw(self, status):
            self.send_response(status)
            self.send_header("Content-Type", "application/vnd.docker.raw-stream")
            self.end_headers()

        def logs(self, cid, follow):
            """All it printed; with `follow` what it prints too, until it has ended."""
            ran, n = containers.of(cid), 0
            self.raw(200)
            with contextlib.suppress(OSError):
                while True:
                    with ran.changed:
                        ran.changed.wait_for(lambda: len(ran.printed) > n or ran.code is not None or not follow, 0.5)
                        now, over = ran.printed[n:], ran.code is not None or not follow
                    n += len(now)
                    self.wfile.write(b"".join(ran.frame(*one) for one in now))
                    if over and not now:
                        return

        def container(self, cid, what, asked, body):
            ran = containers.of(cid)
            if what == "start":  # this stand-in's own: fake_docker.py's, for a container that does something
                containers.start(cid, **body)
                self.reply(200, {})
            elif what == "told":  # its own too: what became of one that does nothing
                events.add(cid, body["action"])
                self.reply(200, {})
            elif what == "kill":
                containers.signal(cid, int(body["signal"]))
                self.reply(200, {})
            elif what == "resize":
                if ran.tty and ran.into is not None:
                    fcntl.ioctl(ran.into, termios.TIOCSWINSZ, struct.pack("HHHH", int(asked["h"][0]), int(asked["w"][0]), 0, 0))
                self.reply(200, {})
            elif what == "wait":
                with ran.changed:
                    while ran.proc is not None and ran.code is None:
                        ran.changed.wait(1)
                self.reply(200, {"StatusCode": ran.code or 0})
            elif what == "attach" and "stdin" in asked:
                self.raw(101)
                with contextlib.suppress(OSError):
                    while data := self.connection.recv(1 << 16):
                        while data:
                            data = data[os.write(ran.into, data):]
            elif what == "attach":
                q = queue.Queue()
                with ran.changed:
                    ran.heard.append(q)
                    over = ran.code is not None
                self.raw(101)
                self.wfile.flush()
                with contextlib.suppress(OSError):
                    while not over and (one := q.get()) is not None:
                        self.wfile.write(ran.frame(*one))
                with contextlib.suppress(OSError):
                    self.connection.shutdown(socket.SHUT_RDWR)
            else:
                self.reply(404, {"message": f"page not found: {self.path}"})

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def address_string(self):
            return "unix"

        def log_message(self, *_):
            pass

    path = os.path.join(tempfile.mkdtemp(prefix="engine-", dir="/tmp"), "docker.sock")  # short: AF_UNIX's 108
    events = Events()
    networks, containers = Networks(directory or os.path.dirname(path)), Containers(directory or os.path.dirname(path), events)
    server = _Server(path, Handler)
    server.containers = containers
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _serving[f"unix://{path}"] = server
    return f"unix://{path}"


_serving: dict = {}  # each engine serving, by its DOCKER_HOST


def ask(host: str, cid: str, what: str, **body) -> None:
    """fake_docker.py's: a request about the container to the engine at DOCKER_HOST `host`."""
    data = json.dumps(body).encode()
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(host.removeprefix("unix://"))
        s.sendall(f"POST /v1.41/containers/{cid}/{what} HTTP/1.0\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
        while s.recv(1 << 16):
            pass


def stop(host: str) -> None:
    """The engine at DOCKER_HOST `host` stopped: its socket closed and its directory gone (none: nothing)."""
    server = _serving.pop(host, None)
    if server is None:
        return
    server.shutdown()
    server.containers.stop()
    server.server_close()
    path = host.removeprefix("unix://")
    for name in ("docker.sock", "networks.json", "networks.json.lock"):
        try:
            os.unlink(os.path.join(os.path.dirname(path), name))
        except OSError:
            pass
    try:
        os.rmdir(os.path.dirname(path))
    except OSError:
        pass


def fake_docker_create(directory, name, body):
    """A create for tests/stubs/fake_docker.py, whose state is in `directory`: the container kept
    where its `ps`, `inspect` and `start` find it, the call logged as ["create", NAME, BODY]."""
    with open(os.path.join(directory, "calls.jsonl"), "a") as f:
        f.write(json.dumps(["create", name, body]) + "\n")
    state = os.path.join(directory, "containers.json")
    with open(os.path.join(directory, "containers.lock"), "w") as lock:  # fake_docker.py's changing()
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = []
        if os.path.exists(state):
            with open(state) as f:
                kept = json.load(f)
        if taken := next((c for c in kept if c["Name"] == "/" + name), None):
            raise Answer(409, f'Conflict. The container name "/{name}" is already in use by container "{taken["Id"]}".')
        made = os.path.join(directory, "containers-made")  # an id is none of one before, removed or not
        number = int(open(made).read()) + 1 if os.path.exists(made) else len(kept) + 1
        with open(made, "w") as f:
            f.write(str(number))
        cid = f"{number:064x}"
        kept.append({"Id": cid, "Name": "/" + name, "Image": body["Image"], "create": body,
                     "Config": {"Tty": body["Tty"], "Labels": body["Labels"]}, "State": {"Status": "created"},
                     "NetworkSettings": {"Ports": {}}})
        with open(state + f".{os.getpid()}-{threading.get_ident()}.tmp", "w") as f:  # whole, or not at all: another session may read it now
            json.dump(kept, f)
        os.replace(state + f".{os.getpid()}-{threading.get_ident()}.tmp", state)
    return cid
