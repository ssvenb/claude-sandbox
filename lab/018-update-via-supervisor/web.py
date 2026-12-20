"""A stand-in for the web UI's server under the supervisor (the real one needs the venv and its built
pages). It listens on 127.0.0.1:PORT (host networking) and serves
  GET  /         {"pid", "since"}
  POST /update   the web UI's update as A' would do it: the REAL drivers/web/domain/system.py sync()
                 (git pull --ff-only origin main, then install.sh --yes, in the checkout CHECKOUT),
                 then a restart of each other program through the supervisor's control socket, in
                 order, then the answer, then its own restart, last (WEB-236, WEB-280's order).
    web.py PORT CHECKOUT CONTROL_SOCKET REPO"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

port, checkout, control, repo = int(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
sys.path[:0] = [str(repo / "drivers/web"), str(repo / "src")]
from domain import system  # noqa: E402  the system under test: the web UI's update
from infra import paths  # noqa: E402

paths.ROOT = checkout  # the update's checkout: a lab clone, its install.sh a stand-in (ASM-19 tests the real one)
SINCE = time.time()


def supervisor(request):
    c = socket.socket(socket.AF_UNIX)
    c.connect(control)
    c.sendall((json.dumps(request) + "\n").encode())
    line = c.makefile().readline()
    return json.loads(line) if line else None


class Handler(BaseHTTPRequestHandler):
    def answer(self, value):
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        self.answer({"pid": os.getpid(), "since": SINCE})

    def do_POST(self):
        said = {"sync": system.sync()}  # the real function, as the web UI's update runs it today
        programs = supervisor({"op": "status"})
        said["restarted"] = [supervisor({"op": "restart", "name": n, "mode": "group"}) for n in programs if n != "web"]
        said["then"] = "web restarts itself, last"
        self.answer(said)
        threading.Thread(target=lambda: (time.sleep(0.5), supervisor({"op": "restart", "name": "web", "mode": "group"}))).start()

    def log_message(self, *a):
        pass


print(f"web (stand-in) pid={os.getpid()} on 127.0.0.1:{port}", flush=True)
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
