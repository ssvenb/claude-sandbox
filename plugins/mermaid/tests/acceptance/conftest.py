"""Fixtures of the mermaid plugin's acceptance tests: `show` runs the plugin's `show-mermaid` (the
command it gives the agent, MMD-02) as the container would, and `run_sh` a run end to end (the driver
interface's run, as a session starts it: runs.command()) against the stand-in docker, for any agent;
the credentials service's daemon in the HOME of each test that uses `sb` (acceptance/services.py)."""
import json
import os
import subprocess
import types

import pytest
from support.standins import AN_AGENT, ANOTHER_AGENT
from support.harness import REPO, FakeDocker
from acceptance import on_its_own
from acceptance.checkout import TOK
from acceptance.services import settings_of

PLUGIN = REPO / "plugins/mermaid"


def show_mermaid():
    """The plugin's show-mermaid, wherever in the plugin it lies (its bin/ as a rule); a failed
    assertion where the plugin has none."""
    found = sorted(p for p in PLUGIN.rglob("show-mermaid") if p.is_file()) if PLUGIN.is_dir() else []
    assert found, "MMD-02: the mermaid plugin (plugins/mermaid) has no command show-mermaid"
    return found[0]


@pytest.fixture
def show(tmp_path):
    """show(*args, stdin=None): show-mermaid run with `args` in tmp_path, `stdin` on its standard
    input: its exit status (.code), standard output (.out) and error (.err). Where the plugin has
    no show-mermaid, the test's first call fails on that (not the fixture)."""
    def run(*args, stdin=""):
        command = show_mermaid()
        done = subprocess.run([str(command), *map(str, args)], input=stdin, cwd=tmp_path, capture_output=True,
                              text=True, timeout=30, env={**os.environ, "HOME": str(tmp_path)})
        return types.SimpleNamespace(code=done.returncode, out=done.stdout, err=done.stderr)
    run.dir = tmp_path
    return run


@pytest.fixture
def run_sh(sb, short_tmp, credentials_service):  # noqa: F811  the fixture, by name
    """run(agent, groups): run.sh as the session daemon starts it, of project group "test", as role
    "r", whose roles.json entry has `groups` as its groupSettings (None: none at all), agent `agent`:
    the finished run (.returncode, .said) and the plugins it ran (.plugins: the container's
    ENABLED_PLUGINS)."""
    from interfaces.driver.host import runs
    on_its_own.a_checkout(sb, "plugins/mermaid", credentials_service)
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({**TOK, "other": {"type": "another-agent-token", "token": "c"}}))
    auth.chmod(0o600)
    settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)

    def run(agent, groups):
        config = {"agentVersion": "1.2.3", "agent": agent,
                  "agents": {AN_AGENT: {"mount": False, "auth": "tok"}, ANOTHER_AGENT: {"auth": "other"}}}
        sb.config(config)
        roles_file = settings_of(sb) / "roles.json"
        roles = json.loads(roles_file.read_text()) if roles_file.exists() else {}
        roles["r"] = {**roles.get("test", {}), **({"groupSettings": groups} if groups is not None else {})}
        roles_file.write_text(json.dumps(roles))
        settings_file = settings_of(sb) / "settings.json"
        system = json.loads(settings_file.read_text())
        system["groups"] = sorted({*system.get("groups", []), "other"})
        settings_file.write_text(json.dumps(system))
        (settings_of(sb) / "groups/other.json").write_text("{}")
        done = subprocess.run([*runs.command(), "--role", "r"], cwd=sb.cwd, env=sb._env({"AGENT": agent}),
                              capture_output=True, text=True, timeout=120, check=False)
        created = FakeDocker(sb.tmp / "fake-docker").created()
        env = dict(e.split("=", 1) for e in created[-1]["Env"]) if created else {}
        return types.SimpleNamespace(returncode=done.returncode, said=done.stdout + done.stderr,
                                     plugins=env.get("ENABLED_PLUGINS", "").split(), started=bool(created))
    return run


from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME

standins = on_its_own.standins("plugins/mermaid")
