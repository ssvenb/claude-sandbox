"""plugins/dev-server: its command, and the demo container beside the sandbox."""
import json
import re
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from common.host import Die
from interfaces.plugin.host import plugins
from interfaces.plugin.host.api import plugin_config
from services.interface import wire
from support.harness import REPO, container_lib, git, load
from support.stages import handed

@pytest.fixture(autouse=True)
def demo_role(sb):
    """The run's role has `demo` on, as the core says (SANDBOX_DEMO, DEV-74): a coder's."""
    sb.env["SANDBOX_DEMO"] = "1"


# Two plugins that go before this one and fit a container beside the sandbox too (their manifests' `sibling`): one hands the sandbox a feature of the host's, one routes of the credential proxy's.
BESIDE = {
    "a-daemon": """
def register(api):
    api.on_start(lambda run: run.pass_feature("sysbox"))
""",
    "a-proxy": """
def register(api):
    api.on_start(lambda run: run.credential_proxy_serve("a-proxy", run.config(".routes", [])))
"""}


@pytest.fixture
def beside(sb):
    """The two of BESIDE among the plugins that the test has."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for one in plugins.ROOT.iterdir():
        (root / one.name).symlink_to(one.resolve())
    for name, text in BESIDE.items():
        (root / name).mkdir()
        (root / name / "plugin.json").write_text(json.dumps({"name": name, "scope": "project", "priority": 15, "sibling": True, "settings": [{"key": "routes", "type": "json"}]}))
        (root / name / "plugin.py").write_text(text)
    sb.roots(plugins_dir=root)


def passed(stage) -> dict:
    """What a host stage (the hosted fixture's) hands the container's environment."""
    return dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))


def mounts(stage) -> list:
    return [e for e in stage.spec.entries if e.startswith(("mount:", "volume:"))]


def until(done, what: str, seconds: float = 20):
    for _ in range(int(seconds * 10)):
        if done():
            return
        time.sleep(0.1)
    raise AssertionError(f"{what} never happened")


def items_of(sb) -> list:
    """Every run's items, as dev-server keeps them: the runs' entries `items` in the plugin data
    service (DATA-09); none where its daemon does not answer (no run asked it for anything yet)."""
    from acceptance.services import run_entries
    try:
        found = run_entries(sb.home, "dev-server")
    except OSError:
        return []
    return [i for (_, key), text in sorted(found.items()) if key == "items" for i in json.loads(text)]


def demo_log(sb) -> str:
    """The demo's log: the runs' entries `demo.log` in the plugin data service (DATA-10)."""
    from acceptance.services import run_entries
    try:
        found = run_entries(sb.home, "dev-server")
    except OSError:  # its daemon stopped with the run's stage (no run asked it for anything since)
        return ""
    return "".join(text for (_, key), text in sorted(found.items()) if key == "demo.log")


def published(sb) -> bool:
    """Whether the run's demo is in the entry its source reads: it came up."""
    return any(i.get("run_id") == "abc123" for i in items_of(sb))


class FakeData:
    """A plugin's `data` (run.data, view.data) over a dict: {(run, key): text}; `run` the run a run's
    hooks have, None for a view's."""

    def __init__(self, entries=None, run=None):
        self.entries, self.run = dict(entries or {}), run

    def put(self, scope, key, data, run=None):
        self.entries[(run or self.run, key)] = data

    def remove(self, scope, key, run=None):
        self.entries.pop((run or self.run, key), None)

    def get(self, scope, key, run=None):
        return self.entries.get((run or self.run, key))

    def list(self, scope, prefix=None, run=None):
        found = {}
        for r, k in sorted(self.entries):
            found.setdefault(r, []).append(k)
        return found


# --- dev-server ------------------------------------------------------

def test_dev_server_passes_its_command_only_when_configured(sb, hosted):
    assert hosted("dev-server").spec.entries == []
    sb.config({"plugins": {"dev-server": {"command": "PORT=3000 pnpm dev"}}})
    assert passed(hosted("dev-server")) == {"DEV_SERVER_COMMAND": "PORT=3000 pnpm dev"}


def test_dev_server_is_not_run_by_a_project_that_says_so(sb, hosted, capfd):
    """DEV-93: a project whose code is only read, never run: neither in the sandbox (DEV-51) nor as
    the demo (DEV-54), even for a run whose role has one."""
    docker = docker_of(sb)
    docker.running("sandbox-abc123")
    sb.config({"plugins": {"dev-server": {**DEMO["plugins"]["dev-server"], "run": False}}})
    s = hosted("dev-server")
    assert s.spec.entries == [] and "the project's server is not run" in capfd.readouterr().out
    assert docker.created() == []


@pytest.mark.parametrize("value", ["yes", "false", "true", 0, 1, [], {}])
def test_dev_server_refuses_a_run_setting_that_is_not_true_or_false(sb, hosted, capfd, value):
    """DEV-94: not taken for off (nor, a string, for on): the run is refused, naming the setting."""
    sb.config({"plugins": {"dev-server": {**DEMO["plugins"]["dev-server"], "run": value}}})
    dies(hosted, capfd, '.plugins["dev-server"].run must be true or false')


def dies(hosted, capfd, message, **env):
    with pytest.raises(Die):
        hosted("dev-server", **env)
    err = capfd.readouterr().err
    assert "Plugin 'dev-server': " in err and message in err, err


# --- dev-server's demo container ----------------------------------------------------------

DEMO = {"plugins": {"dev-server": {"command": "HOST=0.0.0.0 PORT=5173 npm run dev", "port": 5173,
                                   "demoSetup": ["echo $DEMO_TOKEN >.token"], "ignore": [".next", "é*"]}}}


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("settings", [{"command": "make serve"}, {}, {"command": "make serve", "run": False}])
@pytest.mark.parametrize("port", ["http", "5173", 0, 65536, -1, 80.5, True, None])
def test_dev_server_refuses_a_port_that_is_not_a_whole_number_from_1_to_65535_on_every_run(sb, hosted, capfd, demo, settings, port):
    """DEV-97: with a demo or without, with a command or none, run false: named, and what it was."""
    sb.config({"plugins": {"dev-server": {**settings, "port": port}}})
    dies(hosted, capfd, f'.plugins["dev-server"].port must be a whole number from 1 to 65535 (got: {json.dumps(port)})',
         SANDBOX_DEMO=demo)


@pytest.mark.parametrize("port", [1, 65535])
def test_dev_server_takes_a_port_from_1_to_65535(sb, hosted, port):
    sb.config({"plugins": {"dev-server": {"command": "make serve", "port": port}}})
    assert passed(hosted("dev-server", SANDBOX_DEMO="0")) == {"DEV_SERVER_COMMAND": "make serve"}


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("settings", [{"command": "make serve", "port": 80}, {"command": "make serve"}, {"port": 80},
                                      {"command": "make serve", "port": 80, "run": False}])
@pytest.mark.parametrize("setup", ["make creds", [1], [["make"]], {"0": "make"}])
def test_dev_server_refuses_a_demo_setup_that_is_not_a_list_of_strings_on_every_run(sb, hosted, capfd, demo, settings, setup):
    """DEV-98: with a demo or without, with a port or none, a command or none, run false."""
    sb.config({"plugins": {"dev-server": {**settings, "demoSetup": setup}}})
    dies(hosted, capfd, '.plugins["dev-server"].demoSetup must be an array of strings', SANDBOX_DEMO=demo)


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("settings", [{"command": "make serve", "port": 80}, {"command": "make serve"}, {"port": 80},
                                      {"command": "make serve", "port": 80, "run": False}])
@pytest.mark.parametrize("ignore", [".next", None, {"0": ".next"}, [1], [".next", ""], ["site/.next"]])
def test_dev_server_refuses_a_malformed_ignore_on_every_run(sb, hosted, capfd, demo, settings, ignore):
    """DEV-105: anything but a list of strings (null included), an entry that is empty or holds a /."""
    sb.config({"plugins": {"dev-server": {**settings, "ignore": ignore}}})
    dies(hosted, capfd, '.plugins["dev-server"].ignore must be an array of file or folder names', SANDBOX_DEMO=demo)


its_acceptance = load("plugins/dev-server/tests/acceptance/conftest.py")
ADDRESS = its_acceptance.ADDRESS  # the demo's container's, on its outbound network


def docker_of(sb, **how):
    """The stand-in Docker, which gives a demo's container ADDRESS on its network."""
    fake = sb.docker(**how)
    [stub] = re.findall(r'"([^"]+fake_docker\.py)"', (sb.bin / "docker").read_text())
    program = sb.tmp / "docker-on-networks.py"
    program.write_text(its_acceptance.ON_NETWORKS)
    sb.stub("docker", f'exec {shlex.join([sys.executable, str(program), stub, ADDRESS])} "$@"\n')
    return fake


@pytest.mark.parametrize("demo", ["0", ""])
def test_dev_server_starts_no_demo_for_a_run_whose_role_has_none(sb, hosted, capfd, demo):
    """DEV-75: a role with `demo` off or unset, or no role: the server runs in the sandbox alone."""
    docker = docker_of(sb)
    docker.running("sandbox-abc123")
    sb.config(DEMO)
    s = hosted("dev-server", SANDBOX_DEMO=demo)
    assert passed(s) == {"DEV_SERVER_COMMAND": DEMO["plugins"]["dev-server"]["command"]}
    assert "no demo container (the role <none> has no demo)" in capfd.readouterr().out
    assert docker.created() == []
    s.finish()
    sb.config({"plugins": {"dev-server": {"command": "make serve", "port": "http"}}})
    dies(hosted, capfd, "port must be a whole number from 1 to 65535", SANDBOX_DEMO=demo)  # still checked


def test_dev_server_starts_the_demo_once_the_runs_container_runs_not_once_it_is_created(sb, hosted):
    """The demo serves from the run's own image, asked of its container: until that runs, the demo waits."""
    docker = docker_of(sb)
    docker.running("sandbox-abc123")
    containers = docker.dir / "containers.json"
    created = json.loads(containers.read_text())
    created[0]["State"] = {"Status": "created", "Running": False}
    containers.write_text(json.dumps(created))
    sb.config(DEMO)
    hosted("dev-server")
    # Asked twice whether it is up, and told it is there but not running: no demo yet (one made
    # meanwhile ends the wait at once). Then it runs.
    asked = lambda: [c for c in docker.calls("inspect") if c[-1] == "sandbox-abc123"]  # noqa: E731
    until(lambda: len(asked()) >= 2 or docker.created(), "two looks at the run's container")
    assert docker.created() == []
    created[0]["State"] = {"Status": "running", "Running": True}
    containers.write_text(json.dumps(created))
    until(lambda: published(sb), "the demo")
    assert [c["name"] for c in docker.created()] == ["sandbox-demo-abc123"]


def env_of(create):
    return dict(e.split("=", 1) for e in create["Env"])


def binds(create):
    return create["HostConfig"]["Binds"]


def test_dev_server_demo_takes_what_the_sibling_plugins_hand_the_sandbox(sb, hosted, beside):
    (sb.home / ".an-agent").mkdir()
    sb.config(DEMO)

    def demo_run(names, agent_home=False):
        docker = docker_of(sb, runtimes="runc sysbox-runc")
        docker.running("sandbox-abc123")
        s = hosted(names, agent_home=agent_home, AN_AGENT_KEEPS_HOME="1")
        until(lambda: published(sb), "the demo")
        s.finish()
        [create] = docker.created()
        return create

    both = demo_run("a-daemon dev-server")
    assert both["HostConfig"]["Runtime"] == "sysbox-runc"  # what the other plugin asked of the host for the sandbox
    assert env_of(both)["DEMO_SERVER_PLUGINS"] == "a-daemon"
    assert not any(".an-agent" in a for a in binds(both))  # the agent's home only with .agentHome
    sb.config({"plugins": {"dev-server": {**DEMO["plugins"]["dev-server"], "agentHome": True}}})
    copy = sb.home / ".local/state/claude-sandbox/agent/homes/an-agent/abc123"  # the agent service's (AGS-02)
    # The agent's home stage (its agent.py's on_home) before the plugins'.
    assert f"{copy}:/home/node/.an-agent:rw" in binds(demo_run("dev-server", agent_home=True))  # the run's copy, never ~/.an-agent
    sb.config(DEMO)
    alone = demo_run("dev-server")  # what the sandbox has not, the demo has not either
    assert "Runtime" not in alone["HostConfig"] and not any(".an-agent" in a for a in binds(alone))
    assert env_of(alone)["DEMO_SERVER_PLUGINS"] == ""


def test_dev_server_demo_takes_the_upstream_routes_meant_for_it_and_the_sandbox_not(sb, hosted, beside, short_tmp):
    """A plugin's routes for siblings reach the demo container, those for the sandbox the
    sandbox, and neither plugin knows the other: the contract's sibling_pass and plugin_spec."""
    route = {"port": 18080, "upstream": "http://192.0.2.1:9"}
    sb.config({"plugins": {**DEMO["plugins"], "a-proxy": {"routes": [
        {**route, "name": "agent", "containers": "sandbox", "containerEnv": {"API_URL": "agent"}},
        {**route, "name": "demo", "containers": "siblings", "containerEnv": {"API_URL": "demo"}}]}}})
    docker = docker_of(sb)
    docker.running("sandbox-abc123")
    s = hosted("a-proxy dev-server", TMPDIR=str(short_tmp))
    until(lambda: published(sb), "the demo")
    [create] = docker.created()
    # What each finds of the routes, a file in a secret of its own (PLG-70): which port is which of its routes.
    at = "/run/credential-proxy/a-proxy"
    demos = {target: source for source, target, _ in (b.split(":") for b in binds(create))}
    routes = [handed(s.spec.entries, s.env)[at]["routes"].decode(), (Path(demos[at]) / "routes").read_text()]
    s.finish()
    assert (passed(s)["API_URL"], env_of(create)["API_URL"]) == ("agent", "demo")
    # The sandbox's /workspace mirrored on this machine, which the demo serves: the core's, no other plugin's.
    mirror = sb.home / ".agent-workspaces/repo-20260102-abc123"
    assert mounts(s) == ["volume:rw:/workspace:workspace/abc123"]
    assert f"{mirror}:/workspace:rw" in binds(create)
    assert routes == ["18080 agent 1\n", "18080 demo 1\n"]
    # What it reaches them with (SBX-36): its own token, and the credential proxy's address alone.
    assert "/run/claude-sandbox" in demos and re.fullmatch(r"credproxy=credproxy:\d+", env_of(create)[wire.ADDRESSES])
    assert env_of(create)["DEMO_SERVER_PLUGINS"] == "a-proxy"


def test_dev_server_demo_hands_its_env_to_docker_on_no_command_line(sb, hosted, beside, short_tmp):
    """#84: a value the plugins pass the demo container (a route's containerEnv, a token) was
    in the argv of jq and of the docker client, which every user on the host may read."""
    sb.config({"plugins": {**DEMO["plugins"], "a-proxy": {"routes": [
        {"port": 18080, "upstream": "http://192.0.2.1:9", "name": "demo", "containers": "siblings",
         "containerEnv": {"API_KEY": "s3cret-value"}}]}}})
    docker = docker_of(sb)
    docker.running("sandbox-abc123")
    argv_log = sb.tmp / "argv.log"
    for tool in ("jq", "python3"):  # every jq and python3 the stage starts, its argv logged
        sb.stub(tool, f'printf "%s\\n" "$*" >>"{argv_log}"\nexec "{shutil.which(tool)}" "$@"\n')
    seen = []
    real_popen = subprocess.Popen.__init__

    def popen(self, args, *a, **kw):  # and every process this one starts
        seen.append(" ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args))
        real_popen(self, args, *a, **kw)
    subprocess.Popen.__init__ = popen
    try:
        s = hosted("a-proxy dev-server", TMPDIR=str(short_tmp))
        until(lambda: published(sb), "the demo")
        s.finish()
    finally:
        subprocess.Popen.__init__ = real_popen
    [create] = docker.created()
    assert env_of(create)["API_KEY"] == "s3cret-value"  # it got there
    assert not any(docker_call and "s3cret-value" in " ".join(docker_call) for docker_call in docker.calls() if docker_call[0] != "create")
    logged = argv_log.read_text() if argv_log.exists() else ""  # the stage itself starts neither any more
    assert "s3cret-value" not in logged + "\n".join(seen)


def test_dev_server_demo_runs_the_checkout_in_a_sibling_container_and_lists_where_it_is(sb, hosted):
    """DEV-59: the same wherever the web UI listens: the link is the web UI's to make."""
    mirror = sb.home / ".agent-workspaces/repo-20260102-abc123"  # made by the core, for this plugin alone
    docker = docker_of(sb)
    docker.running("sandbox-abc123", image="sha256:" + "a" * 64)
    sb.config(DEMO)
    # The container comes up in the background: wait for its link, then the run ends (exit hooks).
    s = hosted("dev-server")
    until(lambda: published(sb), "the demo")
    [item] = items_of(sb)
    # The run's entry of the plugin data service (DATA-10), in the diagnostics' format (LOG-15, LOG-10).
    assert re.search(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d INFO dev-server: run abc123: "
                     r"the demo sandbox-demo-abc123 serves at its port 5173$", demo_log(sb), re.M), demo_log(sb)
    s.finish()
    assert passed(s) == {"DEV_SERVER_COMMAND": DEMO["plugins"]["dev-server"]["command"]}  # the sandbox's own
    assert item == {"run_id": "abc123", "ref": "demo", "demo": True, "port": 5173,  # marked: the dashboard puts it on the branch
                    "container": "sandbox-demo-abc123", "title": "The run's checkout, served by sandbox-demo-abc123"}  # what the web UI relays to, by its name
    [create] = docker.created()
    assert f"{mirror}:/workspace:rw" in binds(create)
    assert not create["HostConfig"].get("PortBindings") and not create["HostConfig"].get("PublishAllPorts")
    assert env_of(create)["SANDBOX_DEMO_NAME"] == "abc123-5173"
    assert env_of(create)["DEMO_SERVER_SETUP"] == '["echo $DEMO_TOKEN >.token"]'
    assert env_of(create)["DEMO_SERVER_COMMAND"] == DEMO["plugins"]["dev-server"]["command"]
    assert json.loads(env_of(create)["DEMO_SERVER_IGNORE"]) == [".next", "é*"]
    assert env_of(create)["HOST_UID"] == str(os.getuid())
    assert create["name"] == "sandbox-demo-abc123"
    assert create["Image"] == "sha256:" + "a" * 64  # the run's own image
    assert "Runtime" not in create["HostConfig"] and not any("docker.sock" in a or ".an-agent" in a for a in binds(create))
    assert [c["Name"] for c in json.loads((docker.dir / "containers.json").read_text())] == ["/sandbox-abc123"]  # gone with the run
    assert create["HostConfig"]["NetworkMode"].endswith("-out")  # a way out, over a network of its own (NET-04)
    assert items_of(sb) == [] and demo_log(sb) == ""


def test_dev_server_demo_that_does_not_start_warns_the_runs_user_and_logs_why(sb, hosted, capfd):
    """LOG-05: the demo failing to start (here: there is a container of its name that is not the run's), its user
    warned, what failed and that the run goes on; LOG-15: an error line of demo.log."""
    docker = docker_of(sb)
    docker.running("sandbox-abc123", image="sha256:" + "a" * 64)
    docker.running("sandbox-demo-abc123")
    sb.config(DEMO)
    s = hosted("dev-server")
    until(lambda: " ERROR dev-server: " in demo_log(sb), "the demo's failure")
    err = capfd.readouterr().err
    assert "⚠️  dev-server: the demo sandbox-demo-abc123 did not start: " in err and "the run goes on without it" in err, err
    assert re.search(r" ERROR dev-server: run abc123: the demo sandbox-demo-abc123 did not start: .*sandbox-demo-abc123.*; the run goes on without it", demo_log(sb)), demo_log(sb)
    assert items_of(sb) == []
    s.finish()


def test_dev_server_run_that_ends_before_its_container_runs_starts_no_demo(sb, hosted):
    """The exit hook stops the wait: no demo is started for a run that is over."""
    docker = docker_of(sb)
    sb.config(DEMO)
    s = hosted("dev-server")
    until(lambda: docker.calls("inspect"), "a look at the run's container")
    s.finish()
    time.sleep(2.5)
    assert docker.created() == [] and items_of(sb) == []


def test_dev_server_keeps_a_runs_demo_as_its_entry_items_and_shows_every_runs():
    """DATA-09: a run's item is its entry `items` (a JSON list), put whole and removed with the run's
    demo; the source lists each run's, skipping what is not a list of items."""
    plugin = load("plugins/dev-server/plugin.py")
    mine, theirs = SimpleNamespace(data=FakeData(run="abc123-00000000")), SimpleNamespace(data=FakeData(run="0a1b2c-00000000"))
    plugin.publish(mine, {"run_id": "abc123", "url": "u1"})
    plugin.publish(mine, {"run_id": "abc123", "url": "u2"})
    assert mine.data.entries == {("abc123-00000000", "items"): json.dumps([{"run_id": "abc123", "url": "u2"}])}
    plugin.publish(theirs, {"run_id": "0a1b2c", "url": "u3"})
    view = SimpleNamespace(data=FakeData({**mine.data.entries, **theirs.data.entries, ("0a1b2c-00000000", "other"): "x",
                                          ("ffffff-00000000", "items"): "{not json", ("eeeeee-00000000", "items"): '[3, {"run_id": "e"}]'}))
    assert plugin.demos(view) == {"live": [{"run_id": "0a1b2c", "url": "u3"}, {"run_id": "abc123", "url": "u2"}, {"run_id": "e"}]}
    plugin.publish(mine)
    assert mine.data.entries == {}
    assert plugin.demos(SimpleNamespace(data=FakeData())) == {"live": []}


@pytest.mark.parametrize("role, settings", [("1", {}), ("0", {}), ("1", {"port": None}), ("1", {"run": False}), ("1", {"command": ""}), ("1", {"port": "80"})],
                         ids=["a demo", "the role has none", "no port", "not run", "no command", "refused"])
def test_dev_server_lists_no_demo_an_earlier_session_of_the_run_left_behind(role, settings):
    """The item of a session whose exit hook never ran (a power cut): it goes as the run starts again, with a demo this time or without; a new one is listed once it is up."""
    plugin = load("plugins/dev-server/plugin.py")
    config = {k: v for k, v in {"command": "serve", "port": 5173, **settings}.items() if v is not None}
    data, exits, up = FakeData(run="abc123-00000000"), [], []

    def runtime(op, args):
        if not up:
            raise RuntimeError("not there yet")
        return {"image": "sha256:" + "a" * 64, "state": "running", "networks": {"0a1b2c3d-out": "198.18.0.9"}}

    def die(message):
        raise Die(message)
    run = SimpleNamespace(data=data, env={"RUN_ID": "abc123", "SANDBOX_DEMO": role}, runtime=runtime, die=die, on_exit=exits.append, name="dev-server",
                          config=lambda filter=".", default=None: plugin_config({"PROJECT_CONFIG_JSON": json.dumps({"plugins": {"dev-server": config}})}, "dev-server", filter, default),
                          pass_value=lambda *_: None, plugin_siblings=lambda: [], plugin_spec=lambda *_: [], workspace_mirror=lambda: "mirror", register_container=lambda spec: spec["name"])
    plugin.publish(run, {"run_id": "abc123", "demo": True, "port": 5173, "container": "of-before"})
    view = SimpleNamespace(data=data)
    try:
        if settings.get("port") == "80":
            with pytest.raises(Die):
                plugin.start(run)
        else:
            plugin.start(run)
        assert plugin.demos(view) == {"live": []}
        up.append(True)
        if role == "1" and not settings:
            until(lambda: plugin.demos(view)["live"], "the new demo")
            assert [i["container"] for i in plugin.demos(view)["live"]] == ["sandbox-demo-abc123"]
    finally:
        for fn in exits:
            fn()


def test_dev_server_demo_runs_shared_stages_and_its_setup_then_restarts_on_changes(sb, short_tmp):
    work, starts = sb.tmp / "checkout", sb.tmp / "starts"
    (work / ".git").mkdir(parents=True)
    (work / "node_modules").mkdir()
    shared = sb.tmp / "plugins/a-proxy"  # a plugin whose host stage shared with the demo container
    shared.mkdir(parents=True)
    (shared / "agent-init.sh").write_text(f'echo "$ENABLED_PLUGINS" >{sb.tmp}/stage; [ ! -e {work}/.token ]\n')
    # The routes its host stage shared with it: which port is which, had by the credential proxy's forwarder.
    mounted = short_tmp / "a-proxy"
    mounted.mkdir()
    (mounted / "routes").write_text("18080 demo 1\n")
    forward = sb.tmp / "forward.py"
    forward.write_text(f'#!/bin/sh\necho "$*" >{sb.tmp}/forwarded\n')
    forward.chmod(0o755)
    proc = subprocess.Popen([REPO / "plugins/dev-server/bin/demo-server", "watch"], start_new_session=True,
                            env=sb._env({"DEMO_SERVER_DIR": work, "DEMO_SERVER_PLUGINS": "a-proxy",
                                         "CREDENTIAL_PROXY_ROOT": short_tmp, "CREDENTIAL_PROXY_FORWARD": forward,
                                         "SANDBOX_LIB": container_lib(sb.tmp, sb.tmp / "plugins", REPO / "agents"),
                                         "DEMO_SERVER_COMMAND": f"echo x >>{starts}; exec sleep 60",
                                         "DEMO_SERVER_SETUP": json.dumps(["echo set-up >.token"])}),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def count(n):
        for _ in range(100):
            if starts.exists() and len(starts.read_text().split()) == n:
                return True
            time.sleep(0.1)

    try:
        assert count(1)
        assert (work / ".token").read_text() == "set-up\n"  # before the command, in the checkout
        assert (sb.tmp / "stage").read_text() == "a-proxy\n"  # the shared plugins' agent stage, before the setup
        assert (sb.tmp / "forwarded").read_text() == f"--log {sb.home}/.cache/credential-proxy.log 18080=a-proxy/demo\n"
        time.sleep(1.1)  # past the start's mtime
        (work / "node_modules/dep.js").write_text("x")
        time.sleep(3)
        assert count(1)  # what tools write does not count
        (work / "app.py").write_text("x")
        assert count(2)
    finally:
        os.killpg(proc.pid, signal.SIGKILL)


# --- which changes restart the demo: bin/demo-changed ---------------------------------------

@pytest.fixture
def checkout(sb):
    """A git checkout, everything in it older than the stamp; `checkout(path, ignore=[...])`: whether a
    change of that file alone restarts the demo."""
    work, stamp = sb.tmp / "checkout", sb.tmp / "stamp"
    work.mkdir()
    git("init", "-q", cwd=work)
    stamp.touch()
    at = stamp.stat().st_mtime

    def changed(path, ignore=()):
        file = work / os.fsdecode(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        for f in work.rglob("*"):
            if f.is_file():
                os.utime(f, (at - 9, at - 9))
        os.utime(file, (at + 9, at + 9))
        done = subprocess.run(["python3", "-I", REPO / "plugins/dev-server/bin/demo-changed", stamp], cwd=work,
                              env=sb._env({"DEMO_SERVER_IGNORE": json.dumps(list(ignore))}), capture_output=True, text=True)
        assert done.returncode in (0, 1) and not done.stderr, done.stderr
        return done.returncode == 0
    changed.work = work
    return changed


@pytest.mark.parametrize("path, ignore, restarts", [
    ("src/app.py", [], True),
    ("site/node_modules/x.js", [], False),
    ("site/dist/x.js", [], False),
    ("site/dist", [], True),  # a file: the built-in names are directories' (DEV-57)
    (".git/HEAD", [], False),
    ("site/.next/deep/x", [".next"], False),
    ("site/next-env.d.ts", [".next", "next-env.d.ts"], False),
    (".nextish/x", [".next"], True),
    ("src/app.py", [".*", "?", "$(touch x)", "-o", "(", "a\0b", "\ud800"], True),  # nor `.` itself, nor find's words
    ("é/x", ["?"], False),  # a character, not a byte
    (b"\xff.log", ["*.log"], False),  # a name that is no UTF-8
])
def test_a_change_restarts_the_demo_but_for_the_names_it_ignores(checkout, path, ignore, restarts):
    """DEV-57, DEV-106."""
    assert checkout(path, ignore) is restarts


def test_a_change_of_what_git_ignores_does_not_restart_the_demo(checkout):
    """DEV-107, DEV-108: untracked and matched by a rule; where git fails, nothing is ignored."""
    (checkout.work / ".gitignore").write_text("*.log\n/build/\n")
    (checkout.work / "kept.log").touch()
    git("add", "-f", "kept.log", cwd=checkout.work)
    assert not checkout("a.log")
    assert not checkout(":(top)a\nb.log")  # no pathspec, no line
    assert not checkout("build/deep/x")
    assert checkout("kept.log")  # tracked
    (checkout.work / ".git/index").write_text("no index")
    assert checkout("a.log")


@pytest.mark.parametrize("submodule", [False, True])
def test_a_nested_repositorys_own_rules_and_the_outer_ones_on_its_folder_keep_the_demo(checkout, submodule):
    """DEV-57, DEV-107, DEV-108: a file in a nested repository is ignored where that one ignores it or
    the outer one ignores its folder."""
    nested = checkout.work / "vendor/lib"
    deep = nested / "deep/er"
    for repo in (nested, deep):
        repo.mkdir(parents=True)
        git("init", "-q", cwd=repo)
    (nested / ".gitignore").write_text(".next\n*.log\n")
    (nested / ".git/info").mkdir(exist_ok=True)
    (nested / ".git/info/exclude").write_text("scratch\n")
    (nested / "kept.log").touch()
    git("add", "-f", "kept.log", cwd=nested)
    if submodule:
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x", cwd=nested)
        git("add", "vendor/lib", cwd=checkout.work)
    (checkout.work / ".gitignore").write_text("*.tmp\n")
    assert checkout("vendor/lib/a.py")
    assert checkout("vendor/lib/kept.log")  # tracked there
    assert checkout("vendor/lib/a.tmp")  # the outer rules are about its folder, not what is in it
    assert checkout("vendor/lib/deep/er/a.log")  # nor are its own about what is in the one inside it
    for path in ("vendor/lib/.next/x", "vendor/lib/a.log", "vendor/lib/scratch"):
        assert not checkout(path), path
    index = (nested / ".git/index").read_bytes()
    (nested / ".git/index").write_text("no index")
    assert checkout("vendor/lib/a.log")  # git cannot say there …
    assert not checkout("a.tmp")  # … which is nothing to the outer one
    (nested / ".git/index").write_bytes(index)
    head = nested / ".git/HEAD"
    head.rename(nested / ".git/was")
    assert checkout("vendor/lib/a.log")  # no repository: the outer one does not answer for it
    (nested / ".git/was").rename(head)
    (nested / ".gitignore").write_text("/deep/\n")
    assert not checkout("vendor/lib/deep/er/a.py")
    (checkout.work / ".gitignore").write_text("/vendor/\n")
    assert checkout("vendor/lib/a.py") is submodule  # a submodule is tracked, whatever the rules


@pytest.mark.parametrize("value", ["yes", "true", "false", 0, 1, [], {}])
def test_dev_server_demo_takes_the_agents_home_only_when_told_plainly(sb, hosted, capfd, value):
    """DEV-66, DEV-95: a string "true" is not taken for on (nor "false" for off), naming the setting."""
    sb.config({"plugins": {"dev-server": {**DEMO["plugins"]["dev-server"], "agentHome": value}}})
    dies(hosted, capfd, '.plugins["dev-server"].agentHome must be true or false')


@pytest.mark.parametrize("demo", ["1", "0"])
@pytest.mark.parametrize("settings", [{"command": "make serve"}, {"port": 80}, {"command": "make serve", "port": 80, "run": False}])
def test_dev_server_refuses_an_agent_home_that_is_not_true_or_false_on_every_run(sb, hosted, capfd, demo, settings):
    """DEV-95: with no demo too: no port, no command, run false, the role's demo off."""
    sb.config({"plugins": {"dev-server": {**settings, "agentHome": "true"}}})
    dies(hosted, capfd, '.plugins["dev-server"].agentHome must be true or false', SANDBOX_DEMO=demo)


def test_dev_server_shows_each_runs_demo_from_the_entry_its_host_stage_keeps(sb, viewed):
    """The runs' demos, as `live` items of a source every 2 s: a
    button in the run's chat, a demo tag on its branch's heading in the dashboard, read back
    from the runs' entries `items` in the plugin data service (DATA-09)."""
    from acceptance.services import ask, data_daemon, let_go, open_run
    sb.config({"plugins": {"dev-server": {"enabled": True}}})
    daemon = data_daemon(sb.home, sb._env({}))
    try:
        assert viewed()["live"] == []  # no demo yet
        demo = {"run_id": "abc123", "ref": "demo", "demo": True, "port": 5173, "container": "sandbox-demo-abc123", "title": "The run's checkout, served by sandbox-demo-abc123"}
        run = "abc123-00000000"
        assert "ok" in open_run(sb.home, run, {"HOME": str(sb.home)}, name="plugin-data")
        assert "ok" in ask(sb.home, "put", {"scope": "run", "key": "items", "data": json.dumps([demo, 3])}, f"plugin:dev-server@{run}")
        said = viewed()
    finally:
        let_go(sb.home, "abc123-00000000", "plugin-data")
        if daemon is not None:
            daemon.stop()
    assert said["live"] == [demo]
    assert {"plugin": "dev-server", "name": "demos", "seconds": 2, "timeout": 30} in said["catalog"]["sources"]


# --- the server in the sandbox: agent-init.sh and bin/sandbox-server -----------------------

@pytest.fixture
def server(sb):
    """bin/sandbox-server with its log, pid file and directory in the sandbox; call it with its
    arguments (and env); the server's processes are killed after."""
    work = sb.tmp / "work"
    work.mkdir()
    env = {"SANDBOX_SERVER_LOG": sb.tmp / "server.log", "SANDBOX_SERVER_PID": sb.tmp / "server.pid",
           "SANDBOX_SERVER_DIR": work, "DEV_SERVER_COMMAND": f"echo $$ >{sb.tmp}/child; exec sleep 60"}

    def run(*args, **more):
        done = subprocess.run([REPO / "plugins/dev-server/bin/sandbox-server", *args], env=sb._env({**env, **more}),
                              capture_output=True, text=True, timeout=30)
        return done.returncode, done.stdout + done.stderr
    run.env, run.log, run.pid = env, sb.tmp / "server.log", sb.tmp / "server.pid"
    yield run
    if run.pid.exists():
        try:
            os.killpg(int(run.pid.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:  # a zombie is gone too
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # before it is opened, or before it is read
        return False


def wait_for(path):
    for _ in range(100):
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        time.sleep(0.05)
    raise AssertionError(f"{path} never written")


def test_sandbox_server_starts_once_and_stops_everything_it_started(sb, server):
    code, said = server("start")
    pid = int(server.pid.read_text())
    assert code == 0 and said.startswith(f"Started: echo $$ >{sb.tmp}/child; exec sleep 60 (pid {pid}, log {server.log})")
    assert int(wait_for(sb.tmp / "child")) == pid  # in a session of its own, of which it is the leader
    assert server("start") == (0, f"Already running (pid {pid}).\n")
    assert server("status")[0] == 0 and server("status")[1].startswith(f"Running (pid {pid}): ")
    assert server("stop") == (0, "Stopped.\n")
    assert not alive(pid) and not server.pid.exists()
    assert server("stop") == (0, "Not running.\n")
    assert server("status") == (3, "Not running.\n")
    assert server.log.read_text().startswith("--- ") and server.log.read_text().count("--- ") == 1


def test_sandbox_server_stop_ends_what_its_command_started(sb, server):
    server("start", DEV_SERVER_COMMAND=f"sleep 60 & echo $! >{sb.tmp}/child; wait")
    child = int(wait_for(sb.tmp / "child"))
    server("stop")
    until(lambda: not alive(child), "the end of what its command started")  # the command itself is waited for, and this one told with it


def test_sandbox_server_restart_logs_and_refuses_without_a_command(sb, server):
    server("start", DEV_SERVER_COMMAND="echo hello; exec sleep 60")
    first = int(server.pid.read_text())
    code, said = server("restart", DEV_SERVER_COMMAND="echo again; exec sleep 60")
    assert code == 0 and said.startswith("Stopped.\nStarted: echo again")
    assert int(server.pid.read_text()) != first and not alive(first)
    for _ in range(100):
        if server.log.read_text().endswith("\nagain\n"):
            break
        time.sleep(0.05)
    assert server("log", "1") == (0, "again\n")
    assert server("start", DEV_SERVER_COMMAND="")[0] == 1
    assert server("bounce") == (2, f"Usage: {REPO}/plugins/dev-server/bin/sandbox-server start|stop|restart|status|log [lines]\n")


def test_dev_server_starts_the_server_at_boot_and_gives_the_agent_its_tools(sb, server):
    """The server's tools say what it is: the briefing says nothing."""
    assert sb.sh(f". {REPO}/plugins/dev-server/agent-init.sh\necho \"[${{AGENT_MCP_SERVERS:-}}]\"").ok().out == "[]\n"
    run = sb.sh(f'. {REPO}/plugins/dev-server/agent-init.sh\necho "$AGENT_MCP_SERVERS"',
                PLUGIN_DIR=REPO / "plugins/dev-server", **server.env).ok()
    assert server("status")[0] == 0
    assert run.prompt == ""
    assert json.loads(run.out.splitlines()[-1]) == {"dev-server": {"command": "python3", "args": ["-I", f"{REPO}/plugins/dev-server/bin/mcp-server"]}}


def test_dev_server_that_will_not_start_still_boots(sb, server):
    run = sb.sh(f". {REPO}/plugins/dev-server/agent-init.sh", PLUGIN_DIR=REPO / "plugins/dev-server",
                **{**server.env, "SANDBOX_SERVER_DIR": sb.tmp / "absent"}).ok()
    assert "dev-server: could not start" in run.err and run.code == 0


# --- the agent's tools: bin/mcp-server -----------------------------------------------------------

MCP_SERVER = REPO / "plugins/dev-server/bin/mcp-server"


def mcp(sb, server, *calls, **env):
    """bin/mcp-server as the agent runs it, handed `calls` (tool name, arguments) after the handshake:
    {"tools": the listing, "results": each call's (text, isError)}."""
    lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}]
    lines += [{"jsonrpc": "2.0", "id": 2 + i, "method": "tools/call", "params": {"name": n, "arguments": a}}
              for i, (n, a) in enumerate(calls)]
    done = subprocess.run(["python3", "-I", str(MCP_SERVER)], capture_output=True, text=True, timeout=30,
                          input="".join(json.dumps(m) + "\n" for m in lines),
                          env=sb._env({**server.env, "SANDBOX_LIB": REPO / "src", **env}))
    answers = {a["id"]: a for a in map(json.loads, done.stdout.splitlines())}
    assert answers[0]["result"]["serverInfo"]["name"] == "dev-server", done.stderr
    results = [answers[2 + i]["result"] for i in range(len(calls))]
    return {"tools": answers[1]["result"]["tools"],
            "results": [(r["content"][0]["text"], r["isError"]) for r in results]}


def test_the_agents_tools_say_what_the_server_is(sb, server):
    tools = {t["name"]: t for t in mcp(sb, server)["tools"]}
    assert sorted(tools) == ["log", "restart", "start", "status", "stop"]
    for tool in tools.values():
        assert f"`echo $$ >{sb.tmp}/child; exec sleep 60`, run in /workspace" in tool["description"]
        assert f"{server.log}" in tool["description"] and "nothing this container listens on reaches the user" in tool["description"]
    assert tools["log"]["inputSchema"]["properties"]["lines"]["type"] == "integer"


def test_the_agents_tools_control_the_server(sb, server):
    results = mcp(sb, server, ("status", {}), ("start", {}), ("status", {}), ("restart", {}), ("stop", {}))["results"]
    assert results[0] == ("Not running.", False)  # an answer, not a failure
    assert results[1][0].startswith("Started: ") and not results[1][1]
    assert results[2][0].startswith("Running (pid ") and not results[2][1]
    assert results[3][0].startswith("Stopped.\nStarted: ") and not results[3][1]
    assert results[4] == ("Stopped.", False)
    assert not server.pid.exists()


def test_the_agents_log_tool_reads_the_servers_last_lines(sb, server):
    server.log.write_text("one\ntwo\nthree\n")
    assert mcp(sb, server, ("log", {"lines": 2}), ("log", {}))["results"] == [("two\nthree", False), ("one\ntwo\nthree", False)]


def test_the_agents_tools_say_when_the_server_cannot_start(sb, server):
    assert mcp(sb, server, ("start", {}), DEV_SERVER_COMMAND="")["results"] == [
        ('No server configured (plugins["dev-server"].command).', True)]


def test_the_manifest_declares_the_port_from_1_to_65535():
    """DEV-101: the web UI server refuses to save what its declared type does not take (check_setting)."""
    manifest = json.loads((REPO / "plugins/dev-server/plugin.json").read_text())
    port = next(s for s in manifest["settings"] if s["key"] == "port")
    assert (port["type"], port["min"], port["max"]) == ("integer", 1, 65535)


def test_the_manifest_declares_ignore_as_name_patterns_without_a_slash():
    """DEV-105: what the web UI server refuses to save, and the project's form offers."""
    manifest = json.loads((REPO / "plugins/dev-server/plugin.json").read_text())
    ignore = next(s for s in manifest["settings"] if s["key"] == "ignore")
    assert (ignore["type"], ignore["items"]["type"]) == ("list", "string")
    taken = [e for e in [".next", "*.tsbuildinfo", "", "site/.next", ".next/"] if re.fullmatch(ignore["items"]["pattern"], e)]
    assert taken == [".next", "*.tsbuildinfo"]
