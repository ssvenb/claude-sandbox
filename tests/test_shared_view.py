"""#229: the web UI's dashboard and the delegation service's wait_sessions see a pull request's CI
from one view, which one polling service keeps: the project's sources run once for both, not once
each (WEB-163, WEB-232, WEB-233, ORC-97, ORC-110, ORC-111). The web UI server runs as a process of
its own, the delegation service's wait in this one; the polling service is a process of its own
with the test's stand-in job (the plugins' sources are tested on their own)."""
import json
import subprocess
import sys
import time
import urllib.request

import pytest
from support.harness import REPO, host_environment, load
from support.poll import Served, leave

from services.sandbox.host import client as session_client

main = load("drivers/orchestrator/main.py")
URL = "https://github.com/o/app/pull/7"


class Held:
    """The session daemon as the delegation service sees it: one session the orchestrator started,
    on branch fix/x of project app."""

    def list(self):
        return [{"id": "s1", "run_id": "111111", "exit": None, "status": "idle", "events": 3, "started": 1, "title": "t",
                 "said": "s", "meta": {"project": "app", "role": "coder", "branch": "fix/x", "parent": "abc123"}}]


@pytest.fixture
def shared(tmp_path, short_tmp, monkeypatch):
    """Project app (group work); its polling service, started first with the test's job; the web UI
    server on it (`.page(path)`), and an orchestrator's wait (`.orch`), all of one environment."""
    home, projects = tmp_path / "home", tmp_path / "projects"
    projects.mkdir()
    (projects / "app.json").write_text(json.dumps({"group": "work"}))
    (home / ".config/claude-sandbox").mkdir(parents=True)
    (home / ".config/claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work"]}))
    (home / ".config/claude-sandbox/roles.json").write_text(json.dumps({"lead": {}, "coder": {}}))
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "SHELL": "/bin/sh", "SANDBOX_PROJECTS_DIR": str(projects),
           "CLAUDE_SANDBOX_BROKER": "", "SANDBOX_SESSIONS_IDLE": "30", "SANDBOX_POLL_IDLE": "30"}
    host_environment(home, env)
    monkeypatch.setenv("HOME", str(home))
    served = Served(short_tmp, monkeypatch, env=env)
    served.world.project("app", sources=(("github", "pulls", 3600),))
    served.pull = lambda status: served.world.answer("app", "github", "pulls", {"run_items": [
        {"url": URL, "title": "Fix", "ref": "#7", "branch": "fix/x", "status": status, "section": "Pull requests"}]})
    served.pull("pending")
    served.client().get("app")  # the service, with the test's job: the server and the wait find it
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", projects],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    served.page = lambda path: json.load(urllib.request.urlopen(base + path, timeout=10))
    served.orch = main.Orchestrator(Held(), run_id="abc123", group="work", role="lead", env={**env})
    yield served
    proc.terminate()
    proc.wait(5)
    session_client.Client(home / ".local/state/claude-sandbox/sessions", spawn=False).shutdown()
    leave(env)


def dashboard_ci(shared):
    """The CI the dashboard shows on the pull request (WEB-163), once the server has a view."""
    for _ in range(300):
        said = shared.page("/api/projects/app")
        items = [i for i in said.get("run_items") or [] if i["url"] == URL]
        if items:
            return items[0]["status"]
        time.sleep(0.05)
    raise AssertionError(f"no pull request on the dashboard: {said}")


def until(check, within=15):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if (got := check()):
            return got
        time.sleep(0.05)
    raise AssertionError("never came to be")


def test_the_dashboard_and_wait_sessions_see_the_same_ci_from_one_view_described_once(shared, monkeypatch):
    monkeypatch.setattr(main, "LOOK", 0.05)
    monkeypatch.setattr(main, "AGAIN", -1)
    orch = shared.orch
    assert dashboard_ci(shared) == "pending"
    assert orch.wait(timeout=2) == []  # its first wait learns the CI from the view: no change
    assert orch._pull(Held().list()[0]) == (URL, "pending")
    # Both looked; the project's one source ran once, for both of them (#229).
    assert len(shared.world.calls()) == 1

    shared.pull("ok")
    shared.client().refresh("app")  # its source called again (what a sub-interval change would be)
    assert until(lambda: dashboard_ci(shared) == "ok")
    [changed] = orch.wait(timeout=10)
    assert changed["pull"] == {"url": URL, "ci": "ok"} and changed["id"] == "s1"
    assert len(shared.world.calls()) == 2  # once more, for both: no one of them ran it on its own
