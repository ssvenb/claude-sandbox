"""Fixtures of the plugin interface's acceptance tests: a run end to end (the driver interface's run,
as a session starts it: runs.command()) against the stand-in docker, and the project's view as the
polling service composes it, with plugins of the test's own beside the repo's."""
import json
import subprocess

import pytest
from support.harness import REPO, FakeDocker
from support.plugins import view_env, view_of

from interfaces.driver.host import runs

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}


@pytest.fixture
def sandbox(sb, short_tmp):
    """`.plugin(name, plugin_py, priority)` adds a plugin (switched on per group); `.run(config)` a
    run, done (its docker calls in .calls); `.view(config)` the project's view."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in (REPO / "plugins").iterdir():
        (root / p.name).symlink_to(p)
    sb.env["PLUGIN_ROOT"] = str(root)
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_AUTH_FILE"] = str(auth)

    class Sandbox:
        @staticmethod
        def plugin(name, plugin_py, priority=50):
            (root / name).mkdir()
            (root / name / "plugin.json").write_text(json.dumps({"title": name, "priority": priority, "scope": "group"}))
            (root / name / "plugin.py").write_text(plugin_py)

        @staticmethod
        def run(config, **env):
            sb.config({**BASE, **config})
            done = subprocess.run(runs.command(), cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                                  timeout=120, check=False)
            done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
            return done

        @staticmethod
        def view(config, **env):
            sb.config({**BASE, **config})
            return view_of(view_env(sb, env))
    return Sandbox
