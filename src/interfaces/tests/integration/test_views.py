"""The polling service started for real by the driver interface's client (views.connect()): a
process of its own, through the host services' environment file, running the driver interface's
jobs on a project with plugins of both kinds (POLL-01..POLL-25, SEC-30, INST-90, INST-91)."""
import json
import os
import stat
import subprocess
import sys
import time

import pytest
from support.harness import REPO, host_environment

from interfaces.driver.host import views
from services.poll.host import daemon


@pytest.fixture
def service(sb, polled, short_tmp, monkeypatch):
    """views.connect() on a socket of this test's own, from sb.env (its environment file written
    in sb.home); the service it started stopped at the end."""
    sb.env["SANDBOX_POLL_IDLE"] = "30"
    for name, value in sb._env({}).items():
        monkeypatch.setenv(name, value)
    host_environment(sb.home, sb._env({}))
    folder = short_tmp / "poll"
    started = []

    def connect(**env):
        c = views.connect(folder, env={**os.environ, **env} if env else None)
        started.append(c)
        return c
    connect.folder = folder
    yield connect
    for c in started:  # the first that it serves has it leave
        c.spawn = False
        try:
            c.shutdown()
            break
        except (views.Failed, views.Refused):
            pass


def until(check, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (value := check()):
            return value
        time.sleep(0.1)
    raise AssertionError("never came to be")


def test_the_service_polls_a_project_and_composes_its_view(service, sb, polled):
    """POLL-01, POLL-03, POLL-13..POLL-16, PLG-17: started by the first ask, in a directory only the
    user reaches (POLL-23); the view of both kinds' parts, tied across languages, pushed once in."""
    v = service()
    first = v.get("project")
    assert first["described"] is False and first["notes"] == [daemon.NOT_DESCRIBED]
    folder = service.folder
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / daemon.SOCKET).stat().st_mode) == 0o600
    held = v.hold()
    held.subscribe("project")
    view = until(lambda: next(m["view"] for m in held if "view" in m and m["view"]["lists"] and m["view"]["run_items"]))
    held.close()
    assert view["described"] is True and view["plugins"] == ["lister", "tier", "broken"]
    assert view["run_items"] == [{"title": "pr", "url": "u7", "branch": "claude-code/20261112-09fc4c", "run_id": "09fc4c",
                                  "on_delete": {"action": "close", "arg": "7", "ask": "Close #7?", "plugin": "lister"}}]
    assert view["lists"] == [{"title": "Bash", "items": [{"title": "b", "url": "ub"}]}]
    assert view["notes"] == ["hello", "env: ", "Plugin 'broken': register(api) failed: no App key"]
    assert view["commands"] == {"lister": {"changes": [f"{polled.root}/lister/host/changes.py", "{arg}"]}}


def test_an_action_runs_in_the_service_and_its_message_comes_back(service, polled):
    """POLL-18, POLL-19, PLG-27, PLG-28."""
    v = service()
    assert v.action("project", "lister", "close", "7") == {"done": True, "message": ""}
    assert v.action("project", "lister", "close", "8") == {"done": False, "message": "no pull request 8"}
    assert v.action("project", "tier", "sweep", "a b") == {"done": True, "message": ""}
    with pytest.raises(ValueError, match="Plugin 'broken' registered no action 'close'"):
        v.action("project", "broken", "close", "7")
    assert polled.log.read_text() == "closed 7\nswept a b\n"


def test_a_client_of_other_paths_is_refused_and_none_hands_the_calls_its_environment(service, sb, polled):
    """POLL-21, POLL-22: a second client, of other settings than the first that started it."""
    v = service()
    v.refresh("project")
    with pytest.raises(views.Refused, match=f"its projects directory is /elsewhere, this polling service's {sb.tmp}"):
        service(SANDBOX_PROJECTS_DIR="/elsewhere").get("project")
    script = ("import sys, json; sys.path.insert(0, %r); from interfaces.driver.host import views;"
              "c = views.connect(%r); c.refresh('project'); print(json.dumps(c.get('project')['notes']))") % (str(REPO / "src"), str(service.folder))
    done = subprocess.run([sys.executable, "-c", script], env={**os.environ, "CLIENT_ONLY": "1"},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)[:2] == ["hello", "env: "]


def test_the_service_takes_its_environment_from_the_file_and_refuses_to_start_without_it(service, sb, polled):
    """INST-90, INST-91: the projects directory the file names, over the one it was started with;
    no file, no service, the file and ./install.sh named."""
    other = sb.tmp / "other-projects"
    other.mkdir()
    (other / "elsewhere.json").write_text((sb.tmp / "project.json").read_text())
    host_environment(sb.home, {**sb._env({}), "SANDBOX_PROJECTS_DIR": str(other)})
    with pytest.raises(views.Refused, match=f"this polling service's {other}"):
        service().get("project")
    assert service(SANDBOX_PROJECTS_DIR=str(other)).get("elsewhere")["described"] is False
    service().spawn = False


@pytest.mark.parametrize("spoil, message", [
    (lambda f: f.unlink(), "environment is missing: run ./install.sh"),               # INST-91
    (lambda f: f.chmod(0o666), "environment is writable by others \\(mode 0666\\)"),  # INST-94
])
def test_without_a_safe_environment_file_the_service_does_not_start(service, sb, spoil, message):
    spoil(sb.home / ".config/claude-sandbox/environment")
    with pytest.raises(views.Failed, match="polling service: .*" + message):
        service().get("project")
