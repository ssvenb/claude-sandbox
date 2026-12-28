"""A checkout of the test's own with an authentication file and plugins that record what they are handed of it (`authed`), for the tests of the authentications."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from support.harness import REPO, FakeDocker
from support.plugins import view_env, view_of

from acceptance.services import agents_creates, settings_of
from interfaces.driver.host import views

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
TOK = {"tok": {"type": "claude-token", "token": "t"}}

# What a run reads of its checkout; the copy's .venv is this one's.
PARTS = ("src", "plugins", "agents", "drivers/cli", "Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock")
IGNORE = shutil.ignore_patterns("__pycache__", "tests", "node_modules", ".venv", "dist")

# A plugin's host stage writing its environment to $LOG (a JSON line per stage), and its view's
# source saying the same as a note.
RECORDER = '''
import json, os

def register(api):
    api.on_start(start)
    api.source("seen", 60, seen)

def held(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None

def start(run):
    env = dict(run.env)
    env["HELD"] = {n: held(v) for n, v in env.items() if n.startswith("WIDGET_") and n.endswith("_FILE")}  # what the entry's files hold
    env["ENTRIES"] = json.loads(held(os.path.join(env.get("SANDBOX_SETTINGS_DIR", ""), "auth.json")) or "null")
    with open(run.env["LOG"], "a") as f:
        f.write(json.dumps({"plugin": os.path.basename(run.env.get("PLUGIN_DIR", "")), "env": env}) + "\\n")

def seen(view):
    return {"notes": ["seen " + json.dumps({k: v for k, v in view.env.items() if k.startswith("LIST_")})]}
'''

# The type the test's plugin "widget" takes: two required fields (one a file), three optional (one a
# file), a secret.
WIDGET_KEY = {"required": ["key", "keyFile"], "optional": ["host", "port", "certFile"], "secrets": ["key"]}
FILLS = {"key": "WIDGET_KEY", "host": "WIDGET_HOST", "port": "WIDGET_PORT", "keyFile": "WIDGET_KEY_FILE",
         "certFile": "WIDGET_CERT_FILE"}


def widget_setting(**more):
    return {"key": "auth", "env": "WIDGET_AUTH", "type": "auth", "auth": "widget-key", "label": "Widget",
            "fills": FILLS, **more}


class Done:
    """A run, done: its exit status, what it said (`said`), the environment of each of the test's
    plugins' host stages (`seen`: plugin → env) and whether a sandbox was created (`created`)."""

    def __init__(self, proc, calls, log: Path):
        self.returncode, self.said = proc.returncode, proc.stdout + proc.stderr
        lines = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        self.seen = {line["plugin"]: line["env"] for line in lines}
        self.created = bool(agents_creates(calls))

    def ok(self) -> "Done":
        assert self.returncode == 0, f"exit {self.returncode}:\n{self.said}"
        return self

    def stopped(self, *named) -> "Done":
        """Stopped before its host stages ran, saying each of `named`."""
        assert self.returncode != 0, f"the run went on:\n{self.said}"
        assert not self.seen, f"a host stage ran: {sorted(self.seen)}"
        assert not self.created, "a sandbox was created"
        for text in named:
            assert text in self.said, f"{text!r} is not in what the run said:\n{self.said}"
        return self


@pytest.fixture
def authed(sb, short_tmp, monkeypatch, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own and its settings directory (settings_of()): `.plugin(name, manifest)`
    adds a recording plugin to it, `.auth(entries)` writes auth.json (the agent's "tok" in it too),
    `.file(entry, field, data)` an entry's file at its place, `.run(config, *args, **env)` a run and
    `.view(config, **env)` the project's view. HOME's services and the user's job executor are that checkout's."""
    root = sb.tmp / "checkout"
    credentials_service.root = root
    for part in PARTS:
        source = REPO / part
        if source.is_dir():
            shutil.copytree(source, root / part, symlinks=True, ignore=IGNORE)
        else:
            (root / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, root / part)
    (root / ".venv").symlink_to(REPO / ".venv")
    monkeypatch.setattr(views, "JOB", [sys.executable, "-I", str(root / "src/interfaces/driver/host/views.py"), "job"])
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    settings = settings_of(sb)
    (sb.home / ".config").mkdir()
    (sb.home / ".config/claude-sandbox").symlink_to(settings)
    log = sb.tmp / "seen.jsonl"

    class Authed:
        dir = settings
        checkout = root

        @staticmethod
        def plugin(name, settings=(), auth_types=None, **manifest):
            d = root / "plugins" / name
            d.mkdir()
            declared = {"title": name, "priority": 50, "scope": "project", "settings": list(settings), **manifest}
            if auth_types is not None:
                declared["authTypes"] = auth_types
            (d / "plugin.json").write_text(json.dumps(declared))
            (d / "plugin.py").write_text(RECORDER)
            return d

        @staticmethod
        def widget(**setting):
            """The plugin "widget", declaring widget-key, with the auth setting WIDGET_AUTH."""
            return Authed.plugin("widget", [widget_setting(**setting)], {"widget-key": WIDGET_KEY})

        @staticmethod
        def auth(entries, mode=0o600, at=None):
            path = Path(at or settings / "auth.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(entries if isinstance(entries, str) else json.dumps({**TOK, **entries}))
            path.chmod(mode)
            return path

        @staticmethod
        def file(entry, field, data="-----BEGIN PRIVATE KEY-----\nk\n"):
            path = settings / "auth-files" / entry / field
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
            path.chmod(0o600)
            return path

        @staticmethod
        def run(config, *args, **env):
            log.unlink(missing_ok=True)
            sb.config({**BASE, **config})
            (sb.tmp / "fake-docker/calls.jsonl").unlink(missing_ok=True)
            done = subprocess.run([sys.executable, str(root / "src/interfaces/driver/host/__main__.py"), *args],
                                  cwd=sb.cwd, env=sb._env({"LOG": str(log), **env}), capture_output=True, text=True,
                                  timeout=120, check=False)
            return Done(done, FakeDocker(sb.tmp / "fake-docker").calls(), log)

        @staticmethod
        def view(config, **env):
            sb.config({**BASE, **config})
            said = view_of(view_env(sb, {"LOG": str(log), **env}))
            notes = [n.removeprefix("seen ") for n in said["notes"] if n.startswith("seen ")]
            assert notes, f"the recording plugin's source said nothing: {said['notes']}"
            return json.loads(notes[0])
    return Authed


def on(name, **settings):
    return {"plugins": {name: {"enabled": True, **settings}}}


def same(a, b) -> bool:
    return a is not None and Path(a).resolve() == Path(b).resolve()
