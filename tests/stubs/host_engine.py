"""This machine's own Docker, for the tests that run a sandbox on it with the services as processes: its API at a socket of its own, everything passed on as it comes but the create of
one of the runs' own containers (own_containers.py). Those are real containers too, with their names, labels, networks, log and exit status, and are killed as such; but their image is
the tests' small one, and their program goes out of it at once, into this machine's own files and network, and is there what own_containers.process says, as the user of the request.

    serve(base)     such a socket's DOCKER_HOST; `base()`: the environment the sandbox service has now. stop(host): gone again"""
import contextlib
import json
import os
import shutil
import socket
import tempfile
import threading

import own_containers

IMAGE = "claude-sandbox-contract:1"  # acceptance/real_docker.py's, which has a Python
ENGINE = "/var/run/docker.sock"
LEAVES = """
import json, os, sys
what = json.loads(sys.argv[1])
for fd in [os.open(f"/proc/1/ns/{n}", os.O_RDONLY) for n in ("mnt", "net")]:
    os.setns(fd)
    os.close(fd)
os.setgroups([])
os.setgid(what["gid"])
os.setuid(what["uid"])
os.chdir(what["cwd"])
os.umask(0o022)
os.execve(what["argv"][0], what["argv"], what["env"])
"""
_serving: dict = {}


def leaving(body: dict, base: dict) -> dict:
    uid, _, gid = body["User"].partition(":")
    what = {**own_containers.process(body, base), "uid": int(uid), "gid": int(gid)}
    kept = {k: v for k, v in body["HostConfig"].items() if k in ("NetworkMode", "Init", "ExtraHosts")}
    return {**body, "Image": IMAGE, "User": "0:0", "Env": [], "Entrypoint": ["python3", "-c", LEAVES], "Cmd": [json.dumps(what)],
            "HostConfig": {**kept, "Privileged": True, "PidMode": "host"}}


def _passed(conn: socket.socket, base) -> None:
    with conn, socket.socket(socket.AF_UNIX) as to:
        to.connect(ENGINE)
        head = b""
        while b"\r\n\r\n" not in head:
            if not (data := conn.recv(1 << 16)):
                return
            head += data
        head, _, rest = head.partition(b"\r\n\r\n")
        first, *lines = head.decode("latin-1").split("\r\n")
        if first.startswith("POST ") and "/containers/create?" in first:
            fields = dict(line.split(": ", 1) for line in lines)
            while len(rest) < int(fields["Content-Length"]):
                rest += conn.recv(1 << 16)
            name = first.split("name=")[1].split()[0]
            if own_containers.is_one(name):
                rest = json.dumps(leaving(json.loads(rest), base())).encode()
                fields["Content-Length"] = str(len(rest))
                lines = [f"{k}: {v}" for k, v in fields.items()]
        to.sendall("\r\n".join([first, *lines, "", ""]).encode("latin-1") + rest)

        def pump(a, b):
            with contextlib.suppress(OSError):
                while data := a.recv(1 << 16):
                    b.sendall(data)
            with contextlib.suppress(OSError):
                b.shutdown(socket.SHUT_WR)
        back = threading.Thread(target=pump, args=(to, conn), daemon=True)
        back.start()
        pump(conn, to)
        back.join()


def serve(base) -> str:
    path = os.path.join(tempfile.mkdtemp(prefix="engine-", dir="/tmp"), "docker.sock")
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen(64)

    def accept():
        with contextlib.suppress(OSError):
            while True:
                conn, _ = server.accept()
                threading.Thread(target=_passed, args=(conn, base), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    _serving[f"unix://{path}"] = server
    return f"unix://{path}"


def stop(host: str) -> None:
    if (server := _serving.pop(host, None)) is not None:
        with contextlib.suppress(OSError):
            server.shutdown(socket.SHUT_RDWR)
        server.close()
        shutil.rmtree(os.path.dirname(host.removeprefix("unix://")), ignore_errors=True)
