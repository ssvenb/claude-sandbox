"""What the web server's tests share: its pages built, a server to ask (a subprocess, or in this process),
chat sessions on a stand-in run.sh, an agent that signs in. The fixtures are imported where they are used.
"""
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest
from conftest import REPO
sys.path.insert(0, str(REPO / "src/server"))
from domain import sessions  # noqa: E402
from domain import state  # noqa: E402
from infra import paths  # noqa: E402
import main  # noqa: E402


UI = REPO / "web"  # the pages: a React app, built into UI/dist, which the server serves


@pytest.fixture(autouse=True)
def session_folders(tmp_path, monkeypatch):
    """Where sessions' holders keep their sockets and output: one place per test."""
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    return tmp_path / "state"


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


@pytest.fixture(scope="session")
def ui_dist():
    return build_ui()


def configured(tmp_path, monkeypatch, name="proj", repo=None):
    """A projects directory holding <name>.json, its repo `repo` (else tmp_path), for this test."""
    listing = tmp_path / "projects"
    listing.mkdir(exist_ok=True)
    (listing / f"{name}.json").write_text(json.dumps({"repo": str(repo or tmp_path)}))
    monkeypatch.setenv("SANDBOX_PROJECTS_DIR", str(listing))
    return listing


@pytest.fixture
def ui(tmp_path, ui_dist):
    project = tmp_path / "proj"
    project.mkdir()
    listing = tmp_path / "projects"
    listing.mkdir()
    (listing / "proj.json").write_text(json.dumps({"repo": str(project)}))
    proc = subprocess.Popen([sys.executable, REPO / "src/server/main.py", "--port", "0", "--projects", listing,
                             ], stdout=subprocess.PIPE, text=True,
                            env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "SHELL": "/bin/sh", "HOME": str(tmp_path)})
    base = proc.stdout.readline().split()[1]

    def call(path, body=None, method=None, **headers):
        req = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json", **headers}, method=method)
        try:
            return urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as e:
            return e
    call.project, call.tmp = "proj", tmp_path
    yield call
    for s in json.load(call("/api/state"))["sessions"]:  # they would outlive the server
        call(f"/api/sessions/{s['id']}", method="DELETE")
    for _ in range(100):  # each one's folder goes once it has ended
        if not any(tmp_path.glob(".local/state/claude-sandbox/sessions/*")):
            break
        time.sleep(0.05)
    proc.terminate()
    proc.wait(5)


# Stands in for `docker`, whose `run` of VS Code's container serves on WEB_SOCKET: echoes each
# request's head back as the response body.
FAKE_DOCKER = r"""#!/usr/bin/env python3
import os, socket, sys
args = sys.argv[1:]
if args[0] != "run":
    sys.exit(0)  # build, rm
assert args[-1] == "--serve" and "-e" in args and "WEB_SOCKET" in args
s = socket.socket(socket.AF_UNIX)
s.bind(os.environ["WEB_SOCKET"])
s.listen()
while True:
    c, _ = s.accept()
    head = b""
    while b"\r\n\r\n" not in head:
        head += c.recv(65536)
    c.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + head)
    c.close()
"""


STUB = REPO / "tests/stubs/chat_run.py"  # a sandbox that boots, then an agent speaking chat events


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """Starts chat sessions on the stub in place of run.sh; `chat.until(s, test)` waits for it."""
    stub = tmp_path / "run.sh"
    shutil.copy(STUB, stub)
    stub.chmod(0o755)
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    docker.write_text("#!/bin/sh\n")
    docker.chmod(0o755)
    monkeypatch.setattr(paths, "RUN_SH", stub)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:/usr/bin:/bin")
    monkeypatch.setenv("STUB_BOOT", "0.05")
    started = []

    def start(kind="run", run_id=None, task=None):
        s = sessions.start(str(tmp_path), kind, run_id, task)
        started.append(s)
        return s

    def until(s, test, within=10):
        for _ in range(within * 50):
            with state.lock:
                if test(s):
                    return
            time.sleep(0.02)
        raise AssertionError(f"still {s.status()}: {s.events[-3:]}")
    start.until, start.tmp = until, tmp_path
    yield start
    started = [state.sessions.get(s.id, s) for s in started]  # the one a restart took it back as
    for s in started:
        s.stop()
    for s in started:
        until(s, lambda s: s.exit is not None)
    state.sessions.clear()


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel


def sent_prompts(chat):
    """The prompts the stand-in agents were sent, in order."""
    commands = chat.tmp / "commands"
    lines = commands.read_text().splitlines() if commands.exists() else []
    return [c["text"] for c in map(json.loads, lines) if c["type"] == "prompt"]


def restart():
    """What a restart of the server does to its sessions: this one stops listening (saving what it
    knew), and a new one takes them back from their holders."""
    with state.lock:
        for s in state.sessions.values():
            s.save()
            s._data = s._end = s.save = s.close = lambda *_: None  # the old server is gone: it does nothing more
            if hasattr(s, "sock"):
                s.sock.shutdown(socket.SHUT_RDWR)
        state.sessions.clear()
    sessions.restore()
    return {s.id: s for s in state.sessions.values()}


@pytest.fixture
def signing_agent(tmp_path, monkeypatch):
    """An agent whose `signIn` is `cli login`: like `claude auth login`, it prints its link (in an OSC 8
    hyperlink), then takes the code from stdin. `cli` is put in tmp_path; the caller puts it on a PATH."""
    agents = tmp_path / "agents"
    (agents / "a").mkdir(parents=True)
    (agents / "a/agent.json").write_text(json.dumps({"signIn": ["cli", "login"]}))
    (agents / "b").mkdir()
    (agents / "b/agent.json").write_text("{}")
    monkeypatch.setattr(paths, "AGENTS", agents)
    cli = tmp_path / "cli"
    cli.write_text("#!/bin/sh\nprintf 'Opening\\nvisit: \\033]8;;https://claude.com/x?a=1\\007https://claude.com/x?a=1\\033]8;;\\007\\n'\n"
                   "printf 'Paste code here if prompted > '\nread c\n[ \"$c\" = good ] || { echo 'Bad code'; exit 1; }\n")
    cli.chmod(0o755)
    return cli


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
