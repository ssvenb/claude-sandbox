"""A stand-in for Docker's API on a unix socket, as sandbox_api.engine_create calls it: POST
/v1.41/containers/create, which the tests' docker stand-ins (CLIs, which keep their containers in
files) cannot answer. `on_create(name, body)` keeps the container where its CLI stand-in finds it
and answers its id, or raises Answer for an error status."""
import fcntl
import json
import os
import socketserver
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler


class Answer(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(on_create):
    """The engine, listening in a thread of this process; its socket's DOCKER_HOST (unix://…)."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            url = urllib.parse.urlsplit(self.path)
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if url.path != "/v1.41/containers/create":
                return self.reply(404, {"message": f"page not found: {url.path}"})
            try:
                cid = on_create(urllib.parse.parse_qs(url.query)["name"][0], body)
            except Answer as e:
                return self.reply(e.status, {"message": e.message})
            self.reply(201, {"Id": cid, "Warnings": []})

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
    server = _Server(path, Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _serving[f"unix://{path}"] = server
    return f"unix://{path}"


_serving: dict = {}  # each engine serving, by its DOCKER_HOST


def stop(host: str) -> None:
    """The engine at DOCKER_HOST `host` stopped: its socket closed and its directory gone (none: nothing)."""
    server = _serving.pop(host, None)
    if server is None:
        return
    server.shutdown()
    server.server_close()
    path = host.removeprefix("unix://")
    try:
        os.unlink(path)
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
        cid = f"{len(kept) + 1:064x}"
        kept.append({"Id": cid, "Name": "/" + name, "Image": body["Image"], "create": body,
                     "Config": {"Tty": body["Tty"], "Labels": body["Labels"]}, "State": {"Status": "created"},
                     "NetworkSettings": {"Ports": {}}})
        with open(state + f".{os.getpid()}-{threading.get_ident()}.tmp", "w") as f:  # whole, or not at all: another session may read it now
            json.dump(kept, f)
        os.replace(state + f".{os.getpid()}-{threading.get_ident()}.tmp", state)
    return cid
