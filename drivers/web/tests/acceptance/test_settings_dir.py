"""Acceptance tests of REQUIREMENTS.md's Web UI (WEB-04, WEB-06) with Settings › Environment (SET-31):
the web UI server's projects are the <name>.json files of projects/ in the sandbox's settings directory
(SANDBOX_SETTINGS_DIR, from the host services' environment file, INST-90); `--projects DIR` must be
that directory. The server started as its unit starts it, asked over HTTP."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO

from interfaces.driver.host import views
from services.sandbox.host import client as session_client

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


@pytest.fixture
def home():
    """A HOME with a short path (the polling service's socket is under it), the services the server
    started stopped at the end."""
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    yield path
    # Each service stopped by its own client: the polling service greeted with the settings directory
    # of the environment file the test wrote in this HOME (POLL-22), not this process's.
    file, env = path / ".config/claude-sandbox/environment", {"HOME": str(path)}
    if file.exists():
        env.update(line.split("=", 1) for line in file.read_text().splitlines() if "=" in line)
    state = path / "state/claude-sandbox"  # XDG_STATE_HOME, as serve() sets it
    for stop in (lambda: views.connect(state / "poll", env=env).shutdown(),
                 lambda: session_client.Client(state / "sessions", spawn=False).shutdown(),
                 # the session daemon is HOME's, whatever XDG_STATE_HOME says (INST-141)
                 lambda: session_client.Client(path / ".local/state/claude-sandbox/sessions", spawn=False).shutdown()):
        try:
            stop()
        except Exception:  # noqa: BLE001 - none started, or gone already
            pass
    shutil.rmtree(path, ignore_errors=True)


def settings_dir(where: Path, *projects: str) -> Path:
    """A settings directory: one group, "work", and a project file of it for each name."""
    (where / "projects").mkdir(parents=True)
    (where / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    for name in projects:
        (where / f"projects/{name}.json").write_text(json.dumps({"group": "work"}))
    return where


def environment_file(home: Path, env: dict) -> None:
    file = home / ".config/claude-sandbox/environment"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    file.chmod(0o600)


def serve(home: Path, *args, inherited=None):
    """The web UI server, started in HOME `home` on a port of its own: (process, its first line, or what
    it said where it stopped)."""
    env = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME") and not k.startswith("SANDBOX_")}
    env.update({"HOME": str(home), "XDG_STATE_HOME": str(home / "state"), "CLAUDE_SANDBOX_BROKER": "", **(inherited or {})})
    proc = subprocess.Popen([sys.executable, str(REPO / "drivers/web/main.py"), "--port", "0", *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, env=env)
    line = proc.stdout.readline()
    if not line:
        proc.wait(30)
        return proc, proc.stderr.read()
    return proc, line


def listed(line: str) -> list[str]:
    base = line.split()[1]
    with urllib.request.urlopen(base + "/api/projects", timeout=30) as r:
        said = json.load(r)
    projects = said.get("projects", said) if isinstance(said, dict) else said
    return sorted(p["name"] if isinstance(p, dict) else p for p in projects)


@pytest.fixture
def server():
    started, daemons = [], []

    def start(home, *args, **kw):
        # HOME's polling service, as its unit has it answer where the checkout has the unit (POLL-01:
        # no client starts one), its environment the file the test wrote (INST-90).
        from acceptance.services import POLL, service_daemon
        if not daemons:
            daemons.append(service_daemon(home, POLL, {**os.environ, "HOME": str(home)}))
        proc, line = serve(home, *args, **kw)
        started.append(proc)
        return proc, line
    yield start
    for proc in started:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(10)
    for d in daemons:
        if d is not None:
            d.stop()


def test_WEB_06_SET_31_the_projects_are_the_files_of_projects_in_SANDBOX_SETTINGS_DIR(home, server):
    """WEB-06, SET-31: the environment file sets SANDBOX_SETTINGS_DIR: the server lists each <name>.json
    of its projects/, and none of ~/.config/claude-sandbox/projects."""
    mine = settings_dir(home / "mine", "alpha", "beta")
    settings_dir(home / ".config/claude-sandbox", "default-only")
    environment_file(home, {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(mine)})
    proc, line = server(home)
    assert proc.poll() is None, line
    assert f"(projects: {mine / 'projects'})" in line, line
    assert listed(line) == ["alpha", "beta"]


def test_WEB_04_projects_naming_the_settings_directorys_projects_is_served(home, server):
    """WEB-04: `--projects DIR`, DIR being projects/ of the environment file's SANDBOX_SETTINGS_DIR."""
    mine = settings_dir(home / "mine", "alpha")
    environment_file(home, {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(mine)})
    proc, line = server(home, "--projects", mine / "projects")
    assert proc.poll() is None, line
    assert listed(line) == ["alpha"]


def test_WEB_04_WEB_235_projects_naming_another_directory_is_refused(home, server):
    """WEB-04, WEB-235: `--projects` naming ~/.config/claude-sandbox/projects while the environment
    file's SANDBOX_SETTINGS_DIR is another directory: the server refuses to start, naming both
    directories and where the environment file's is set."""
    mine = settings_dir(home / "mine", "alpha")
    default = settings_dir(home / ".config/claude-sandbox", "default-only")
    environment_file(home, {"PATH": os.environ["PATH"], "SANDBOX_SETTINGS_DIR": str(mine)})
    proc, said = server(home, "--projects", default / "projects")
    assert proc.returncode not in (None, 0), said
    assert str(default / "projects") in said and str(mine / "projects") in said, said
    assert "SANDBOX_SETTINGS_DIR" in said and str(home / ".config/claude-sandbox/environment") in said, said


def test_WEB_04_SET_31_SANDBOX_PROJECTS_DIR_is_not_honoured(home, server):
    """WEB-04, SET-31: SANDBOX_PROJECTS_DIR, inherited, names a directory of other projects: the server
    serves the settings directory's projects/ (the default one, the file naming none)."""
    settings_dir(home / ".config/claude-sandbox", "default-one")
    other = settings_dir(home / "other", "other-one")
    environment_file(home, {"PATH": os.environ["PATH"]})
    proc, line = server(home, inherited={"SANDBOX_PROJECTS_DIR": str(other / "projects")})
    assert proc.poll() is None, line
    assert listed(line) == ["default-one"]
