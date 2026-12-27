"""The web's fixtures: its pages built, the server in a subprocess, chats on the stand-in run.sh, an
agent that signs in. Registered for every test by the root conftest.py."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest
from support import plans
from support.harness import REPO, fake_engine

sys.path.insert(0, str(REPO / "drivers/web"))
from domain import sessions, state
from support.web import STUB, UI, build_ui, signed_in, vscode_engine  # noqa: F401

from interfaces.driver.host import runs
from interfaces.driver.host import sessions as held
from interfaces.service.host.sandbox import RunSandbox
from services.interface import wire
from services.sandbox.host import daemon as session_daemon_
from acceptance.services import ADDRESSES, AGENT, POLL, SANDBOX, drop_block, host_environment, new_block, prepare, service_daemon, until as until_


@pytest.fixture(scope="session")
def ui_dist():
    return build_ui()


@pytest.fixture
def ui(tmp_path, ui_dist):
    project = tmp_path / "proj"
    project.mkdir()
    listing = tmp_path / ".config/claude-sandbox/projects"  # the settings directory's (SET-31), HOME's default
    listing.mkdir(parents=True)
    # A plugin is off until switched on: VS Code and git-workspace by the project (GW-01); its repo the project file's own (CFG-04).
    (listing / "proj.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git",
                                                   "plugins": {"git-workspace": {"enabled": True}, "vs-code": {"enabled": True}}}))
    (tmp_path / ".config/claude-sandbox/groups").mkdir()
    (tmp_path / ".config/claude-sandbox/groups/work.json").write_text(json.dumps({"plugins": {"git-workspace": {"branchGuard": True}}}))
    (tmp_path / ".config/claude-sandbox/roles.json").write_text(json.dumps({"coder": {}}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work"]}))
    env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "SHELL": "/bin/sh", "HOME": str(tmp_path),
           "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker
           ADDRESSES: os.environ[ADDRESSES],  # the environment file does not say it (INST-90)
           "DOCKER_HOST": vscode_engine(tmp_path / "bin/docker")}
    host_environment(tmp_path, env)
    signed_in(tmp_path)
    # The sandbox service's daemon (the session daemon) of this HOME, as its unit has it answer (INST-142).
    sandbox = service_daemon(tmp_path, SANDBOX, env)
    # And its polling service, as its container has it answer (POLL-01: no client starts one).
    polling = service_daemon(tmp_path, POLL, env)
    # And the agent service, which has the agents' commands run (AGS-11).
    agents = service_daemon(tmp_path, AGENT, env)
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", listing,
                             ], stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]

    def call(path, body=None, method=None, **headers):
        req = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json", **headers}, method=method)
        try:
            return urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            return e
    call.project, call.tmp = "proj", tmp_path

    def viewed(test=lambda v: True, within=30):
        """The project's view, once the polling service the server wants it from pushed one `test` holds for."""
        for _ in range(within * 10):
            said = json.load(call("/api/projects/" + call.project))
            if said.get("plugins") and test(said):
                return said
            time.sleep(0.1)
        raise AssertionError(f"never viewed so: {said}")
    call.viewed = viewed
    yield call
    for s in json.load(call("/api/state"))["sessions"]:  # they would outlive the server
        call(f"/api/sessions/{s['id']}", method="DELETE")
    for _ in range(100):  # each one's folder goes once it has ended
        if not any(tmp_path.glob(".local/state/claude-sandbox/sessions/*/meta.json")):
            break
        time.sleep(0.05)
    proc.terminate()
    proc.wait(5)
    # The session daemon and the polling service outlive the server, as they should: this test's go with the test.
    for daemon in (sandbox, agents, polling):
        if daemon is not None:
            daemon.stop()
    proc.stdout.close()
    fake_engine.stop(env["DOCKER_HOST"])


@pytest.fixture
def session_daemon(monkeypatch, request):
    """The sandbox service's daemon (the session daemon) in this process, in a HOME of its own (a short
    path), which is the server's too: it asks that one (never yours) for its sessions and the runs' records.
    `.all` are its sessions, `.of(s)` the one a server's session mirrors; `.docker` the stand-in Docker its sessions' containers are in."""
    import os
    import tempfile
    from pathlib import Path
    block = None
    if "credentials_service" in request.fixturenames:  # an acceptance test's: its ports first
        request.getfixturevalue("credentials_service")
    else:
        block = new_block()
    home = Path(tempfile.mkdtemp(prefix="wd-", dir="/tmp"))
    prepare(home, {"PATH": os.environ["PATH"]})
    monkeypatch.setattr(session_daemon_, "SETTLE", 0.01)
    standing = plans.docker()
    docker = standing.__enter__()
    for name, value in docker.named.items():  # its own environment's say (RTM-02), which is this process's
        monkeypatch.setenv(name, value)
    served = session_daemon_.Sandbox()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], ADDRESSES: os.environ[ADDRESSES]}
    served.address = wire.address("sandbox", env)  # the test's own port, not its manifest's (SVC-71)
    served.start(env)
    monkeypatch.setenv("HOME", str(home))
    served.all, served.docker = served.sessions, docker
    served.of = lambda s: served.all.get(s.id)
    threading.Thread(target=served.serve, daemon=True).start()
    monkeypatch.setattr(sessions.daemon, "client", held.Sessions(env={**os.environ, "HOME": str(home)}))
    env = {**os.environ, "HOME": str(home)}
    monkeypatch.setattr(runs, "RunSandbox", lambda: RunSandbox(None, env))  # what a run's container is asked of, too
    monkeypatch.setattr(state, "sessions", {})
    sessions.following.clear()
    yield served
    sessions.following.set()  # a server that followed it (restore()) stops
    served.stop()
    standing.__exit__(None, None, None)
    shutil.rmtree(home, ignore_errors=True)
    if block is not None:
        drop_block(block)


@pytest.fixture
def chat(tmp_path, monkeypatch, session_daemon):
    """Starts chat sessions on the stub in place of run.sh; `chat.until(s, test)` waits for it,
    `test` asked of the daemon's session (its events, its state), and `s` brought up to date."""
    stub = tmp_path / "run.sh"
    shutil.copy(STUB, stub)
    stub.chmod(0o755)
    (tmp_path / "bin").mkdir()  # a test's own programs
    monkeypatch.setattr(runs, "command", lambda: [str(stub)])  # what a session's process is
    start_plans = plans.stand_in(monkeypatch)  # of no project there is
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{session_daemon.docker.named['PATH'].partition(':')[0]}:/usr/bin:/bin")
    monkeypatch.setenv("STUB_BOOT", "0.05")
    started = []

    def start(kind="run", run_id=None, task=None):
        s = sessions.start(str(tmp_path), kind, run_id, task)
        started.append(s)
        return s

    def until(s, test, within=10):
        real = session_daemon.all.sessions.get(s.id)
        for _ in range(within * 50):
            with session_daemon.all.lock:
                done = real is not None and test(real)
                if done:
                    s.taken(real.summary())
                    return real
            time.sleep(0.02)
        raise AssertionError(f"still {real and real.status()}: {real and real.events[-3:]}")
    start.until, start.tmp, start.real, start.daemon, start.plans = until, tmp_path, session_daemon.of, session_daemon, start_plans
    yield start
    live = session_daemon.all.live()
    for real in live:
        real.stop()
    assert until_(lambda: all(real.exit is not None for real in live), 20)
    state.sessions.clear()


@pytest.fixture
def signing_agent(tmp_path, monkeypatch):
    """An agent whose `signIn` is `cli login`: like `claude auth login`, it prints its link (in an OSC 8
    hyperlink), then takes the code from stdin, and leaves its login in ~/.a/login.json. `cli` is put in tmp_path; the caller puts it on a PATH."""
    agents = tmp_path / "agents"
    (agents / "a").mkdir(parents=True)
    (agents / "a/agent.json").write_text(json.dumps({"signIn": ["cli", "login"], "userFiles": [{"default": "~/.a", "kind": "directory", "writes": ["login.json"]}]}))
    (agents / "b").mkdir()
    (agents / "b/agent.json").write_text("{}")
    from interfaces.agent.host import agents as agent_interface
    monkeypatch.setattr(agent_interface, "ROOT", agents)  # where the driver interface's catalog finds agents (SEC-28: no AGENT_ROOT)
    cli = tmp_path / "cli"
    cli.write_text("#!/bin/sh\nprintf 'Opening\\nvisit: \\033]8;;https://claude.com/x?a=1\\007https://claude.com/x?a=1\\033]8;;\\007\\n'\n"
                   "printf 'Paste code here if prompted > '\nread c\n[ \"$c\" = good ] || { echo 'Bad code'; exit 1; }\nmkdir -p ~/.a && echo '{\"token\": \"new\"}' >~/.a/login.json\n")
    cli.chmod(0o755)
    return cli
