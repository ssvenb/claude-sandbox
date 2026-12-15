"""The polling service started for real by the driver interface's client (views.connect()): a
process of its own, through the host services' environment file, running the driver interface's
jobs on a project with plugins of both kinds (POLL-01..POLL-25, SEC-30, INST-90, INST-91)."""
import json
import os
import re
import stat
import subprocess
import sys
import time

import pytest
from support.harness import REPO, host_environment

from interfaces.driver.host import views
from services.poll.host import daemon


def serving(sb, short_tmp, monkeypatch):
    """views.connect() on a socket of this test's own, from sb.env as it is now (its environment
    file written in sb.home); every service it started stopped at the end (a generator)."""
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


@pytest.fixture
def service(sb, polled, short_tmp, monkeypatch):
    """The service, on the project `polled` made."""
    yield from serving(sb, short_tmp, monkeypatch)


def until(check, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (value := check()):
            return value
        time.sleep(0.1)
    raise AssertionError("never came to be")


def test_the_service_polls_a_project_and_composes_its_view(service, sb, polled):
    """POLL-01, POLL-03, POLL-13..POLL-16, PLG-17: started by the first ask, in a directory only the
    user reaches (POLL-23); the view of every plugin's part, tied by a later plugin's filter, pushed once in."""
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
    assert view["lists"] == [{"title": "Tier", "items": [{"title": "b", "url": "ub"}]}]
    assert view["notes"] == ["hello", "env: ", "Plugin 'broken': register(api) failed: no App key"]
    # The plugins of the checkout the service's jobs run from (SEC-28): the test's own, polled.root's.
    assert view["commands"] == {"lister": {"changes": [f"{sb.tmp}/test-checkout/plugins/lister/host/changes.py", "{arg}"]}}


def test_an_action_runs_in_the_service_and_its_message_comes_back(service, polled):
    """POLL-18, POLL-19, PLG-27, PLG-28."""
    v = service()
    assert v.action("project", "lister", "close", "7") == {"done": True, "message": "", "result": {}}
    assert v.action("project", "lister", "close", "8") == {"done": False, "message": "no pull request 8", "result": None}
    assert v.action("project", "tier", "sweep", "a b") == {"done": True, "message": "", "result": {"swept": "a b"}}
    with pytest.raises(ValueError, match="Plugin 'broken' registered no action 'close'"):
        v.action("project", "broken", "close", "7")
    assert polled.log.read_text() == "closed 7\nswept a b\n"


def test_a_client_of_other_paths_is_refused_and_none_hands_the_calls_its_environment(service, sb, polled):
    """POLL-21, POLL-22: a second client, of other settings than the first that started it."""
    v = service()
    v.refresh("project")
    elsewhere = sb.tmp / "elsewhere"
    elsewhere.mkdir()
    mine = sb.tmp.resolve()  # the settings directory polled names
    with pytest.raises(views.Refused, match=re.escape(f"its settings directory is {elsewhere.resolve()}, this polling service's {mine}")):
        service(SANDBOX_SETTINGS_DIR=str(elsewhere)).get("project")
    script = ("import sys, json; sys.path.insert(0, %r); from interfaces.driver.host import views;"
              "c = views.connect(%r); c.refresh('project'); print(json.dumps(c.get('project')['notes']))") % (str(REPO / "src"), str(service.folder))
    done = subprocess.run([sys.executable, "-c", script], env={**os.environ, "CLIENT_ONLY": "1"},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)[:2] == ["hello", "env: "]


def test_the_service_takes_its_environment_from_the_file_and_refuses_to_start_without_it(service, sb, polled):
    """INST-90, INST-91: the settings directory the file names, over the one it was started with;
    no file, no service, the file and ./install.sh named."""
    other = sb.tmp / "other-settings"
    (other / "projects").mkdir(parents=True)
    (other / "projects/elsewhere.json").write_text((sb.tmp / "project.json").read_text())
    host_environment(sb.home, {**sb._env({}), "SANDBOX_SETTINGS_DIR": str(other)})
    with pytest.raises(views.Refused, match=re.escape(f"this polling service's {other.resolve()}")):
        service().get("project")
    assert service(SANDBOX_SETTINGS_DIR=str(other)).get("elsewhere")["described"] is False
    service().spawn = False


@pytest.mark.parametrize("spoil, message", [
    (lambda f: f.unlink(), "environment is missing: run ./install.sh"),               # INST-91
    (lambda f: f.chmod(0o666), "environment is writable by others \\(mode 0666\\)"),  # INST-94
])
def test_without_a_safe_environment_file_the_service_does_not_start(service, sb, spoil, message):
    spoil(sb.home / ".config/claude-sandbox/environment")
    with pytest.raises(views.Failed, match="polling service: .*" + message):
        service().get("project")


# --- the view's token interface (PLG-34, TOK-54) -----------------------------------------------

READER = """
def s(view):
    return {"notes": ["token: %s" % view.token("github-app")]}
def close(view, arg):
    if view.token("github-app") != "tok":
        raise RuntimeError("no token to close %s with" % arg)
def register(api):
    api.source("s", 60, s)
    api.action("close", close)
"""


@pytest.fixture
def reader(sb, github, short_tmp, monkeypatch):
    """`reader(token_auth)`: project "project" of the settings directory sb.tmp, its group's token-auth settings
    `token_auth`, and a plugin.py, reader, whose source says the github-app token its view gets and
    whose action needs it; token-auth's github-app the real one, its App's minter saying "tok"
    (support.plugins' github); then the service, started on it."""
    root = sb.tmp / "plugins"
    (root / "reader").mkdir()
    (root / "reader/plugin.json").write_text(json.dumps({"priority": 90}))
    (root / "reader/plugin.py").write_text(READER)
    (sb.tmp / "projects").mkdir(exist_ok=True)
    (sb.tmp / "projects/project.json").symlink_to(sb.tmp / "project.json")  # the file sb.config writes
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    services = []

    def start(token_auth):
        sb.config({"plugins": {"reader": {"enabled": True}, "git-workspace": {"repo": "https://github.com/o/r"},
                               **({"token-auth": token_auth} if token_auth else {})}})
        services.append(serving(sb, short_tmp, monkeypatch))
        return next(services[-1])()
    yield start
    for s in services:
        next(s, None)


def test_a_source_and_an_action_get_the_groups_poll_token_without_a_role(reader):
    """PLG-34, TOK-54, TOK-55: the polling service's jobs hand a plugin.py's source and action the
    token interface of the project's configuration without a role: token-auth's github-app, from
    the group's hostTokens, never the role's tokens."""
    v = reader({"hostTokens": [{"kind": "github-app", "auth": "coder", "access": "read"}],
                "tokens": [{"kind": "github-app", "auth": "coder"}]})
    view = v.refresh("project")
    assert "token: tok" in view["notes"] and view["plugins"][-1] == "reader"
    assert v.action("project", "reader", "close", "7") == {"done": True, "message": "", "result": {}}


def test_without_host_tokens_a_source_gets_none_and_the_view_says_why(reader):
    """PLG-35: a role's tokens are no view's (TOK-55): the source gets none, the view a note."""
    v = reader({"tokens": [{"kind": "github-app", "auth": "coder"}]})
    view = v.refresh("project")
    assert "token: None" in view["notes"]
    assert any(n.startswith("Plugin 'reader': no github-app token for the project: ") for n in view["notes"])
    assert v.action("project", "reader", "close", "7") == {"done": False, "message": "no token to close 7 with", "result": None}


def test_a_roles_file_that_cannot_be_read_is_no_matter_to_a_projects_view(service, sb, polled):
    """POLL-04 (#273 integration review): the configuration without a role is this machine's, the
    group's and the project's alone; a broken roles.json neither stops a view nor its sources and actions."""
    (sb.tmp / "roles.json").write_text("{ not json")
    v = service()
    view = v.refresh("project")
    assert view["described"] is True and view["plugins"] == ["lister", "tier", "broken"]
    assert "hello" in view["notes"] and view["lists"] == [{"title": "Tier", "items": [{"title": "b", "url": "ub"}]}]
    assert v.action("project", "lister", "close", "7") == {"done": True, "message": "", "result": {}}
