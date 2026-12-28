"""Acceptance: a hand-edited, malformed `hostTokens` entry in a group's file (TOK-63), through the
polling service (HOME's daemon, started as its container starts it where the checkout has the service, POLL-01;
else the one the driver interface's client starts, views.connect()) and the project's view."""
import json
import shutil

import pytest
from support.harness import REPO
from acceptance.services import host_environment, needs_services, settings_of

from interfaces.driver.host import views

READER = """
def s(view):
    return {"notes": ["token: %s" % view.token("github-app")]}
def register(api):
    api.source("s", 60, s)
"""


@pytest.fixture
def an_app(sb):
    """A checkout of the test's own with the real token-auth alone, whose App's minter says "tok", and the App's authentication "coder" with its key in place."""
    root = sb.tmp / "plugins"
    shutil.copytree(REPO / "plugins/token-auth", root / "token-auth", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    (root / "token-auth/github-app/mint.py").write_text("#!/bin/sh\necho tok\n")
    settings = settings_of(sb)
    file, key = settings / "auth.json", settings / "auth-files/coder/privateKey"
    file.write_text(json.dumps({"coder": {"type": "github-app", "appId": "7"}}))
    key.parent.mkdir(parents=True)
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    for secret in (file, key):
        secret.chmod(0o600)
    sb.own_checkout(plugins_dir=root)


@pytest.fixture
def view_of(sb, an_app, short_tmp, monkeypatch, credentials_service):
    """`view_of(host_tokens)`: project "project" whose group's file holds token-auth's `hostTokens`
    as given (as if edited by hand), a plugin.py whose source says the github-app token its view
    gets, the real token-auth whose App's minter says "tok"; the polling service started on it."""
    needs_services()
    root = sb.tmp / "plugins"
    (root / "reader").mkdir()
    (root / "reader/plugin.json").write_text(json.dumps({"priority": 90}))
    (root / "reader/plugin.py").write_text(READER)
    settings_of(sb)  # where sb.config writes the sandbox's files (SET-31)
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        sb.env.pop(name, None)
    if credentials_service is not None:  # HOME's services run from the test's checkout (SEC-28)
        credentials_service.root = sb.tmp / "test-checkout"
    started = []

    def start(host_tokens):
        sb.config({"repo": "https://github.com/o/r", "plugins": {"reader": {"enabled": True},
                                                                  "token-auth": {"hostTokens": host_tokens}}})
        (settings_of(sb) / "projects").mkdir(exist_ok=True)  # the project's file in the settings directory's projects/
        (settings_of(sb) / "projects/project.json").write_text((sb.tmp / "project.json").read_text())
        for name, value in sb._env({}).items():
            monkeypatch.setenv(name, value)
        host_environment(sb.home, sb._env({}))
        c = views.connect()
        started.append(c)
        return c
    yield start


@pytest.mark.parametrize("bad", [
    {"kind": "github-app", "auth": "coder", "permissions": {"issues": "admin"}},  # TOK-38
    {"kind": "github-app", "auth": "coder", "access": "all"},
    {"kind": "github-app"},                                                          # TOK-03: no authentication
])
def test_TOK_63_a_malformed_host_tokens_entry_mints_nothing_stops_nothing_and_the_view_names_it(view_of, bad):
    """TOK-63: a hostTokens entry not of a role's tokens entry's shape mints no token for the
    configuration without a role, the polling service keeps serving, and the project's view says
    so, naming the entry (hostTokens[0])."""
    v = view_of([bad])
    try:
        view = v.refresh("project")
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"the project's view was refused over the entry instead of noting it: {e}")
    notes = view["notes"]
    assert "token: None" in notes, f"the source was handed a token or failed: {notes}"
    assert any("hostTokens[0]" in n for n in notes), f"no note names the entry hostTokens[0]: {notes}"
    # The service still serves: asked again, it answers.
    again = v.refresh("project")
    assert "token: None" in again["notes"]
