"""Fixtures that the acceptance tests of the interfaces, and of what works through them, share; each component's conftest.py takes those it uses.

    own_run     a run end to end (the driver interface's run, as a session starts it) against the
                stand-in docker, and the project's view as the polling service composes it, with
                plugins of the test's own beside the repo's: in a checkout of the test's own, since the
                sandbox runs plugin code only from the checkout it runs from (SEC-28)
    configured  this machine's settings, each project group's, the roles, the authentications and each project's file, entered (entered.py), and a run on
                them: .run(*args, **env)
"""
import json
import subprocess
from pathlib import Path

import pytest
from support.harness import FakeDocker
from support.plugins import view_env, view_of
from support.standins import AN_AGENT

from acceptance.checkout import BASE, TOK, stood_in
from acceptance.entered import of_the_project
from interfaces.driver.host import views
from acceptance.services import agents_creates, needs_services, settings_of

# A plugin of the tests' own beside the stand-ins, switched on by its settings (PLG-04), which it hands the sandbox and the image.
BY_SETTINGS = "by-settings"
BY_ITS_SETTINGS = {"priority": 45, "scope": "project", "enabledBy": "settings", "settings": [
    {"key": "tools", "type": "list", "label": "Tools"}, {"key": "strict", "env": "BY_SETTINGS_STRICT", "type": "boolean", "label": "Strict"},
    {"key": "rule", "scope": "group", "type": "string", "label": "The group's rule"}]}
HANDS_ON = """
def register(api):
    api.on_start(start)

def start(run):
    tools = " ".join(run.config(".tools", []) or [])
    if tools:
        run.pass_build_arg("BUILD_TOOLS", tools)
        run.pass_value("BY_SETTINGS_TOOLS", tools)
    if run.env.get("BY_SETTINGS_STRICT"):
        run.pass_value("BY_SETTINGS_STRICT", run.env["BY_SETTINGS_STRICT"])
"""


@pytest.fixture
def own_run(sb, short_tmp, monkeypatch, credentials_service):  # noqa: F811  the fixture, by name
    """`.plugin(name, plugin_py, priority)` adds a plugin (switched on in the project's file) to the
    test's checkout; `.command` a run of that checkout's argv; `.run(config)` a run of that checkout, done (its docker calls in .calls);
    `.view(config)` the project's view, its jobs that checkout's."""
    needs_services()
    copy = stood_in(sb.tmp / "checkout")
    if credentials_service is not None:  # its jobs (the view's catalog among them) are that checkout's
        credentials_service.root = copy.root
    sb.roots(copy.plugins, copy.agents)
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    # The settings directory (SET-31) is where sb.config writes the sandbox's files: auth.json beside them.
    settings_of(sb)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps(TOK))
    auth.chmod(0o600)
    monkeypatch.setattr(views, "JOB", copy.job)

    class Sandbox:
        command = copy.command  # a run of the test's checkout, as a driver starts one (runs.command() of its own)
        plugins = copy.plugins  # that checkout's plugins/, the test's beside the shipped ones

        @staticmethod
        def plugin(name, plugin_py, priority=50):
            copy.plugin(name, {"priority": priority, "scope": "project"}, plugin_py)

        @staticmethod
        def run(config, **env):
            sb.config({**BASE, **config})
            done = subprocess.run([*copy.command, *of_the_project([])], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                                  timeout=120, check=False)
            done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
            return done

        @staticmethod
        def view(config, **env):
            sb.config({**BASE, **config})
            return view_of(view_env(sb, env))
    return Sandbox


class Done:
    """A run, done: its exit status, what it said, and what it asked docker (`calls`): the image's
    build args (`build_args`), the sandbox's environment (`env`) and the plugins that ran (`plugins`,
    the container's ENABLED_PLUGINS)."""

    def __init__(self, proc, calls):
        self.returncode, self.stdout, self.stderr, self.calls = proc.returncode, proc.stdout, proc.stderr, calls
        self.said = proc.stdout + proc.stderr
        builds = [c for c in calls if c[0] == "build"]
        creates = [c[2] for c in agents_creates(calls)]
        self.build_args = dict(builds[-1][i + 1].split("=", 1) for i, a in enumerate(builds[-1]) if a == "--build-arg") \
            if builds else {}
        self.env = dict(e.split("=", 1) for e in creates[-1]["Env"]) if creates else {}
        self.plugins = self.env.get("ENABLED_PLUGINS", "").split() if creates else None

    def ok(self) -> "Done":
        assert self.returncode == 0, f"exit {self.returncode}\nstdout:\n{self.stdout}\nstderr:\n{self.stderr}"
        return self

    def refused(self) -> "Done":
        assert self.returncode == 1, f"exit {self.returncode}\nstdout:\n{self.stdout}\nstderr:\n{self.stderr}"
        assert not agents_creates(self.calls), "a sandbox was started"
        return self


class Configured:
    """This machine's settings, written into a directory of the test's (`dir`) and entered from there before a run (entered.py): its own (`system`), each project group's (`groups`),
    the roles (`roles`), the authentications (`auth`) and each project's file (`projects`). A run of
    project "p" of group "g" as role "r", the stand-in agent on profile "p" with auth.json's "tok", by default, from a checkout with the
    stand-in plugins and agents (`checkout`), which a test may add to."""

    def __init__(self, sb, short_tmp, checkout, services=None):
        self.sb, self.tmp, self.checkout, self.services = sb, short_tmp, checkout, services
        self.dir = sb.home / ".config/claude-sandbox"
        self.system = {"groups": ["g"], "agents": {AN_AGENT: {
            "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}
        self.groups = {"g": {"agent": AN_AGENT, "agentProfile": "p"}}
        self.roles = {"r": {}}
        self.projects = {"p": {"group": "g"}}
        self.auth = dict(TOK)
        sb.env["TMPDIR"] = str(short_tmp)
        for name in ("RUN_ID", "RUN_DATE", "RESUME"):
            sb.env.pop(name, None)

    def write(self, where: Path = None) -> Path:
        """The files, in `where` (else `dir`), at their fixed names."""
        where = Path(where or self.dir)
        (where / "groups").mkdir(parents=True, exist_ok=True)
        (where / "projects").mkdir(exist_ok=True)
        (where / "settings.json").write_text(json.dumps(self.system))
        (where / "roles.json").write_text(json.dumps(self.roles))
        (where / "auth.json").write_text(json.dumps(self.auth))
        (where / "auth.json").chmod(0o600)
        for name, data in self.groups.items():
            (where / f"groups/{name}.json").write_text(json.dumps(data))
        for name, data in self.projects.items():
            (where / f"projects/{name}.json").write_text(json.dumps(data))
        return where

    def run(self, *args, command=None, cwd=None, write=True, enter=True, after=None, **env) -> Done:
        """A run (`args`: run.sh's), as a session starts it: the driver interface's run of `checkout`
        (or `command`'s), against a Docker of no images, so that it builds. `enter` false: on what was entered before. `after()`: done once all is entered, before the run starts."""
        if write:
            self.write()
        if self.services is not None and enter:
            self.services.enter()  # what no save takes is laid beside the services (MIG-19 may leave it): the run is to say so itself
        if after is not None:
            after()
        self.sb.docker()
        merged = self.sb._env(env)
        proc = subprocess.run([*(command or self.checkout.command), *args], cwd=cwd or self.sb.cwd, env=merged,
                              capture_output=True, text=True, timeout=120, check=False)
        return Done(proc, FakeDocker(self.sb.tmp / "fake-docker").calls())


def refusal(configured, *args, **how) -> str:
    """What the sandbox says as it refuses what `configured` has: the save of it (USR-19), or the run on it."""
    return configured.run(*args, **how).refused().stderr


@pytest.fixture
def configured(sb, short_tmp, own_checkout, credentials_service):  # noqa: F811  the fixture, by name
    return Configured(sb, short_tmp, own_checkout, credentials_service)


@pytest.fixture
def own_checkout(sb, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own (acceptance/checkout.py), to add plugins and agents to; the
    credentials service's daemon runs in it."""
    copy = stood_in(sb.tmp / "checkout")
    copy.plugin(BY_SETTINGS, BY_ITS_SETTINGS, HANDS_ON)
    if credentials_service is not None:
        credentials_service.root = copy.root
    sb.roots(copy.plugins, copy.agents)  # by whose manifests this process cuts a configuration into its files (sb.config)
    return copy


from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
