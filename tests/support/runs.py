"""A run end to end, as the session daemon starts one (runs.command(): run.sh's arguments, its pipeline), with `docker` replaced by a stand-in that records its command lines
(tests/stubs/fake_docker.py): the fixture `run_sh`, for whoever imports it, and how what it did is read."""
import json
import subprocess

import pytest
from interfaces.driver.host import runs  # noqa: F401  what starts one
from support.harness import FakeDocker
from support.plugins import view_env, view_of
from support.standins import A_PLUGIN, AGENTS, AN_AGENT, ANOTHER_PLUGIN, PLUGINS, beside

from acceptance.entered import of_the_project
from acceptance.services import agents_creates

# A plugin is off until a project switches it on. The agent runs on a token: an authentication of the fixture's auth.json the project only names.
BASE = {"agent": AN_AGENT, "agentVersion": "1.2.3", "agents": {AN_AGENT: {"auth": "tok"}}, "plugins": {name: {"enabled": True} for name in (A_PLUGIN, ANOTHER_PLUGIN)}}


@pytest.fixture
def run_sh(sb, short_tmp, standins, request):
    """run_sh(*args, config=BASE, **env): a run of a checkout of the test's own, whose plugins and agents are the stand-ins and, of a plugin's or an agent's own tests, itself: the
    sandbox runs plugin and agent code only from the checkout it runs from (SEC-28). `.own(plugins_dir, agents_dir)`: those instead; HOME's services run from it too, whose jobs check what is entered and work out a run's plan; `.root` that checkout's directory, `.command()`: its argv; `.auth` the auth.json."""
    sb.docker()
    sb.env.update(TMPDIR=str(short_tmp), AGENT=AN_AGENT)
    settings = sb.tmp / "settings"  # the settings directory (SET-31), beside HOME: auth.json, and where sb.config writes
    settings.mkdir()
    auth = settings / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": f"{AN_AGENT}-token", "token": "t"}, "max": {"type": f"{AN_AGENT}-token", "token": "oauth-tok"}}))
    auth.chmod(0o600)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)
    roots, made = beside(standins) if standins else (PLUGINS, AGENTS), []
    sb.roots(*roots)  # by which sb.config() knows what belongs where, before the checkout is made

    services = request.getfixturevalue("credentials_service") if "credentials_service" in request.fixturenames else None

    def own(plugins_dir=roots[0], agents_dir=roots[1]):
        its = sb.own_checkout(plugins_dir, agents_dir)
        made[:] = [its.command]
        run.root = its.root
        if services is not None:
            run_from(services, its.root)

    def command():
        if not made:
            own()
        return made[0]

    def run(*args, config=BASE, timeout=60, **env):
        its = command()
        if config is not None:
            sb.config(config)
        done = subprocess.run([*its, *of_the_project(args)], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True, timeout=timeout, check=False)
        done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
        return done
    run.own, run.command, run.auth = own, command, auth
    own()
    (settings / "groups").mkdir()  # entered as the services start: a role's model is checked against its group's agent, which is there then
    (settings / "groups/test.json").write_text(json.dumps({"agent": AN_AGENT}))
    (settings / "settings.json").write_text(json.dumps({"groups": ["test"]}))
    return run


def run_from(services, root) -> None:
    """The services of the test's HOME (the fixture credentials_service) run from the checkout `root`: started again where they ran already."""
    services.root = root
    if services.daemon is not None:
        for one in services.processes:
            one.stop()
        for its in ("daemon", "data", "sandbox", "agent", "poll", "credproxy", "executor"):
            setattr(services, its, None)
        services.start(wait=True)


def calls(done, command):
    """Its docker calls of `command`; "run": the body of the sandbox's create, through Docker's API
    (its start follows it), not those of the run's own containers (SBX-32)."""
    if command == "run":
        return [c[2] for c in agents_creates(done.calls)]
    return [c for c in done.calls if c[0] == command]


def makes(calls):
    """Those of the calls that make, start or build something: the sandbox service looks at what there is on its own."""
    return [c for c in calls if c[0] in ("create", "start", "build")]


def env_of(create):
    return dict(e.split("=", 1) for e in create["Env"])


def viewed(sb, config=BASE, **env):
    """The project's view as the polling service composes it from the driver interface's jobs (support.plugins.view_of)."""
    if config is not None:
        sb.config(config)
    return view_of(view_env(sb, env))
