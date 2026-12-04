"""The web's fixtures: its pages built, the server in a subprocess, chats on the stand-in run.sh, an
agent that signs in. Registered for every test by the root conftest.py."""
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from support.harness import REPO

sys.path.insert(0, str(REPO / "drivers/web"))
from domain import sessions, state
from infra import paths
from support.web import STUB, UI, build_ui, vscode_engine  # noqa: F401


@pytest.fixture(scope="session")
def ui_dist():
    return build_ui()


@pytest.fixture
def ui(tmp_path, ui_dist):
    project = tmp_path / "proj"
    project.mkdir()
    listing = tmp_path / "projects"
    listing.mkdir()
    # A plugin is off until switched on: VS Code by the project, git-workspace by its group's settings.
    (listing / "proj.json").write_text(json.dumps({"repo": str(project), "group": "work", "plugins": {"vs-code": {"enabled": True}}}))
    (tmp_path / ".config/claude-sandbox/groups").mkdir(parents=True)
    (tmp_path / ".config/claude-sandbox/groups/work.json").write_text(json.dumps({"plugins": {"git-workspace": {"branchGuard": True}}}))
    (tmp_path / ".config/claude-sandbox/roles.json").write_text(json.dumps({"coder": {}}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work"]}))
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", listing,
                             ], stdout=subprocess.PIPE, text=True,
                            env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "SHELL": "/bin/sh", "HOME": str(tmp_path),
                                 "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker
                                 "DOCKER_HOST": vscode_engine(tmp_path / "bin/docker")})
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


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """Starts chat sessions on the stub in place of run.sh; `chat.until(s, test)` waits for it."""
    stub = tmp_path / "run.sh"
    shutil.copy(STUB, stub)
    stub.chmod(0o755)
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    # Docker answers (revive() waits on it after a restart); the rest does nothing.
    docker.write_text("#!/bin/sh\n[ \"$1\" != info ] || echo '{\"Runtimes\": {}}'\n")
    docker.chmod(0o755)
    monkeypatch.setattr(paths, "RUN", [str(stub)])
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


@pytest.fixture
def signing_agent(tmp_path, monkeypatch):
    """An agent whose `signIn` is `cli login`: like `claude auth login`, it prints its link (in an OSC 8
    hyperlink), then takes the code from stdin. `cli` is put in tmp_path; the caller puts it on a PATH."""
    agents = tmp_path / "agents"
    (agents / "a").mkdir(parents=True)
    (agents / "a/agent.json").write_text(json.dumps({"signIn": ["cli", "login"]}))
    (agents / "b").mkdir()
    (agents / "b/agent.json").write_text("{}")
    monkeypatch.setenv("AGENT_ROOT", str(agents))  # where the driver interface's catalog finds agents
    cli = tmp_path / "cli"
    cli.write_text("#!/bin/sh\nprintf 'Opening\\nvisit: \\033]8;;https://claude.com/x?a=1\\007https://claude.com/x?a=1\\033]8;;\\007\\n'\n"
                   "printf 'Paste code here if prompted > '\nread c\n[ \"$c\" = good ] || { echo 'Bad code'; exit 1; }\n")
    cli.chmod(0o755)
    return cli
