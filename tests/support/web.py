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
from pathlib import Path

import pytest

from support.harness import load, REPO, fake_engine, host_environment

from support.standins import default_agent, pages_driver

import docker_beside  # tests/stubs, as fake_engine is
import own_containers
from interfaces.plugin.host import plugins as plugin_interface
sys.path.insert(0, str(pages_driver()))
import main
from domain import sessions, state
from infra import paths

UI = paths.DIST.parent  # the pages: a React app, built into UI/dist, which the server serves


def signed_in(home) -> None:
    """A login of the default agent's in HOME `home`, where its manifest has one: without one the dashboard says "Signed out" on every page (AGS-17), and with one, on a machine
    with no image of the agent's to check it in, it cannot tell and does not ask."""
    its = json.loads((REPO / "agents" / default_agent() / "agent.json").read_text()) if (REPO / "agents" / default_agent()).is_dir() else {}
    where = next((f["default"].removeprefix("~/") + "/" + f["writes"][0] for f in its.get("userFiles", []) if f.get("writes")), None)
    if where is None:
        return
    file = Path(home) / where
    file.parent.mkdir(mode=0o700, exist_ok=True)
    file.write_text('{"claudeAiOauth": {"accessToken": "t"}}')
    file.chmod(0o600)


def build_ui():
    """Makes sure the pages' build is there and no older than what it is built from: `npm run build`
    (after `npm ci`, without node_modules) when it is not: the pages' own sources and the plugins' and agents'. Without npm, a build that is there is
    used as it is, and with none the test is skipped. Returns dist."""
    dist = UI / "dist"
    sources = [f for f in (*(UI / "src").rglob("*"), *(UI / name for name in (
        "index.html", "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json")),
        *REPO.glob("plugins/*/web/**/*"), *REPO.glob("agents/*/web/**/*")) if f.is_file() and "node_modules" not in f.parts]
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


def switched_on(root) -> dict:
    """The plugins under `root` with a page part that a project switches on, as its file does."""
    its = {f.parent.name: json.loads(f.read_text()) for f in sorted(Path(root).glob("*/plugin.json")) if any(f.parent.glob("*/index.tsx"))}
    return {name: {"enabled": True} for name, m in its.items() if m.get("scope", "project") == "project" and m.get("enabledBy", "switch") == "switch"}


def configured(tmp_path, monkeypatch, name="proj", repo=None):
    """A projects directory (projects/ of the settings directory tmp_path) holding <name>.json, its repo `repo` (a git URL, else one of its name), for this test."""
    listing = tmp_path / "projects"
    listing.mkdir(exist_ok=True)
    (listing / f"{name}.json").write_text(json.dumps({"repo": repo or f"https://github.com/o/{name}.git", "plugins": switched_on(plugin_interface.ROOT)}))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # the settings directory (SET-31): projects/ is the listing
    # A deleted run's agent home copies go (their agent.py's forget_run): this test's, never yours.
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    # The session daemon is HOME's alone (INST-141): this test's, never yours.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    host_environment(tmp_path / "home", os.environ)
    return listing


# Stands in for `docker` as the runtime port's Docker adapter calls it (src/orchestration/host/docker.py),
# with vscode_engine() as Docker's API: the container of a run's page server is a small real one, the plugin's own program in it before a
# stand-in for its editor that echoes each request's head back as the response's body.
FAKE_DOCKER = load(str(pages_driver().relative_to(REPO) / "tests/acceptance/vscode_run.py")).DOCKER


def vscode_engine(fake_docker):
    """Docker's API for FAKE_DOCKER at `fake_docker`: a create kept beside it, as its start and inspect read it.
    The runs' own containers are processes of this machine (stubs/docker_beside.py), whether a FAKE_DOCKER is there or not. Its DOCKER_HOST."""
    path = os.path.realpath(fake_docker)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    docker_beside.beside(path)

    def create(name, body):
        if own_containers.is_one(name):
            return docker_beside.created(path, name, body)
        assert body["Cmd"][-1] == "--serve"
        with open(path + ".create", "w") as f:
            json.dump({**body, "name": name}, f)
        return "c" * 64
    return fake_engine.serve(create, path + ".own")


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
