"""Acceptance: a hand-edited, malformed `pollTokens` entry in a group's file (TOK-63), through the
polling service the driver interface's client starts (views.connect()) and the project's view."""
import json

import pytest
from support.harness import host_environment

from interfaces.driver.host import views

READER = """
def s(view):
    return {"notes": ["token: %s" % view.token("github-app")]}
def register(api):
    api.source("s", 60, s)
"""


@pytest.fixture
def view_of(sb, github, short_tmp, monkeypatch):
    """`view_of(poll_tokens)`: project "project" whose group's file holds token-auth's `pollTokens`
    as given (as if edited by hand), a plugin.py whose source says the github-app token its view
    gets, the real token-auth whose App's minter says "tok"; the polling service started on it."""
    root = sb.tmp / "plugins"
    (root / "reader").mkdir()
    (root / "reader/plugin.json").write_text(json.dumps({"priority": 90}))
    (root / "reader/plugin.py").write_text(READER)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # where sb.config writes the sandbox's files (SET-31)
    sb.env["SANDBOX_POLL_IDLE"] = "30"
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    started = []

    def start(poll_tokens):
        sb.config({"plugins": {"reader": {"enabled": True}, "git-workspace": {"repo": "https://github.com/o/r"},
                               "token-auth": {"pollTokens": poll_tokens}}})
        (sb.tmp / "projects").mkdir(exist_ok=True)  # the project's file in the settings directory's projects/
        (sb.tmp / "projects/project.json").write_text((sb.tmp / "project.json").read_text())
        for name, value in sb._env({}).items():
            monkeypatch.setenv(name, value)
        host_environment(sb.home, sb._env({}))
        c = views.connect(short_tmp / "poll")
        started.append(c)
        return c
    yield start
    for c in started:
        c.spawn = False
        try:
            c.shutdown()
            break
        except (views.Failed, views.Refused):
            pass


@pytest.mark.parametrize("bad", [
    {"kind": "github-app", "auth": "coder", "permissions": {"issues": "admin"}},  # TOK-38
    {"kind": "github-app", "auth": "coder", "access": "all"},
    {"kind": "github-app"},                                                          # TOK-03: no authentication
])
def test_TOK_63_a_malformed_poll_tokens_entry_mints_nothing_stops_nothing_and_the_view_names_it(view_of, bad):
    """TOK-63: a pollTokens entry not of a role's tokens entry's shape mints no token for the
    configuration without a role, the polling service keeps serving, and the project's view says
    so, naming the entry (pollTokens[0])."""
    v = view_of([bad])
    try:
        view = v.refresh("project")
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"the project's view was refused over the entry instead of noting it: {e}")
    notes = view["notes"]
    assert "token: None" in notes, f"the source was handed a token or failed: {notes}"
    assert any("pollTokens[0]" in n for n in notes), f"no note names the entry pollTokens[0]: {notes}"
    # The service still serves: asked again, it answers.
    again = v.refresh("project")
    assert "token: None" in again["notes"]
