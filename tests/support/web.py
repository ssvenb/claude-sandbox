"""What the web server's tests share: its pages built, a server to ask in this process, chat
sessions on a stand-in run.sh, what a restart does. The fixtures on them are in web_fixtures.py."""
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

from support.harness import REPO, fake_engine, host_environment

sys.path.insert(0, str(REPO / "drivers/web"))
import main
from domain import sessions, state

UI = REPO / "web"  # the pages: a React app, built into UI/dist, which the server serves


def build_ui():
    """Makes sure web/dist is there and no older than what it is built from: `npm run build`
    (after `npm ci`, without node_modules) when it is not. Without npm, a build that is there is
    used as it is, and with none the test is skipped. Returns dist."""
    dist = UI / "dist"
    sources = [f for f in (*(UI / "src").rglob("*"), *(UI / name for name in (
        "index.html", "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json"))) if f.is_file()]
    built = (dist / "index.html").stat().st_mtime if (dist / "index.html").exists() else 0
    if built >= max(f.stat().st_mtime for f in sources):
        return dist
    if not shutil.which("npm"):
        if built:
            return dist  # stale, but all there is
        pytest.skip("the web UI is not built and there is no npm to build it: `npm ci && npm run build` in web")
    steps = ([] if (UI / "node_modules").exists() else [["npm", "ci"]]) + [["npm", "run", "build"]]
    for step in steps:
        done = subprocess.run(step, cwd=UI, capture_output=True, text=True)
        assert done.returncode == 0, f"{' '.join(step)} in web failed:\n{done.stdout}{done.stderr}"
    return dist


def configured(tmp_path, monkeypatch, name="proj", repo=None):
    """A projects directory (projects/ of the settings directory tmp_path) holding <name>.json, its repo `repo` (a git URL, else one of its name), for this test."""
    listing = tmp_path / "projects"
    listing.mkdir(exist_ok=True)
    (listing / f"{name}.json").write_text(json.dumps({"repo": repo or f"https://github.com/o/{name}.git", "plugins": {"git-workspace": {"enabled": True}}}))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # the settings directory (SET-31): projects/ is the listing
    # A deleted run's agent home copies go (their agent.py's forget_run): this test's, never yours.
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    # The session daemon is HOME's alone (INST-141): this test's, never yours.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    host_environment(tmp_path / "home", os.environ)
    return listing


# Stands in for `docker` as LocalDocker calls it (src/orchestration/host/sandbox_docker.py), with
# vscode_engine() as Docker's API: the create of VS Code's container is kept beside it (.create),
# whose `start --attach` serves on the WEB_SOCKET it was given, echoing each request's head back as the response body. `info` answers; `rm` is
# logged beside it (.rm), the rest (build) does nothing.
FAKE_DOCKER = r"""#!/usr/bin/env python3
import json, os, socket, sys
args = sys.argv[1:]
kept = os.path.realpath(__file__) + ".create"
if args[0] == "info":
    print(json.dumps({"Runtimes": {"runc": {}}, "ServerVersion": "27.0"}))
elif args[0] == "rm":
    open(os.path.realpath(__file__) + ".rm", "a").write(args[-1] + "\n")
elif args[:3] == ["inspect", "--type", "container"]:
    print(json.dumps([{"Id": "c" * 64, "Config": {"Tty": False}}]))
elif args[0] == "start" and "--attach" in args:
    env = dict(e.split("=", 1) for e in json.load(open(kept))["Env"])
    s = socket.socket(socket.AF_UNIX)
    s.bind(env["WEB_SOCKET"])
    s.listen()
    while True:
        c, _ = s.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            head += c.recv(65536)
        c.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + head)
        # Ended as a server ends it: the rest of the request read first, or closing on it unread
        # resets the connection, and the relay reads that as a failed answer (#388).
        c.shutdown(socket.SHUT_WR)
        while c.recv(65536):
            pass
        c.close()
"""


def vscode_engine(fake_docker):
    """Docker's API for FAKE_DOCKER at `fake_docker`: a create kept beside it, as its start reads it.
    Its DOCKER_HOST."""
    def create(name, body):
        assert body["Cmd"][-1] == "--serve" and any(e.startswith("WEB_SOCKET=") for e in body["Env"])
        with open(os.path.realpath(fake_docker) + ".create", "w") as f:
            json.dump({**body, "name": name}, f)
        return "c" * 64
    return fake_engine.serve(create)


STUB = REPO / "tests/stubs/chat_run.py"  # a sandbox that boots, then an agent speaking chat events


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel


def sent_prompts(chat):
    """The prompts the stand-in agents were sent, in order."""
    commands = chat.tmp / "commands"
    lines = commands.read_text().splitlines() if commands.exists() else []
    return [c["text"] for c in map(json.loads, lines) if c["type"] == "prompt"]


def restart():
    """What a restart of the server does to its sessions: nothing. They are the session daemon's,
    and the new server takes them up as the daemon lists them."""
    sessions.following.set()
    with state.lock:
        state.sessions.clear()
    sessions.following.clear()
    sessions.restore()
    return {s.id: s for s in state.sessions.values()}


def api_server(tmp_path, monkeypatch):
    """This server in-process, on its own port; `call(method, path, body)` answers (status, JSON, headers)."""
    server = main.serve(0, configured(tmp_path, monkeypatch))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def call(method, path, body=None):
        data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        try:
            got = opener.open(urllib.request.Request(base + path, data, {"Content-Type": "application/json"}, method=method), timeout=10)
        except urllib.error.HTTPError as e:
            got = e
        raw = got.read()
        return got.status, json.loads(raw) if raw else None, got.headers
    call.server = server
    return call
