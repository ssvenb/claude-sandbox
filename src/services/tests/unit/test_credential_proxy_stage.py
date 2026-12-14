"""src/services/credproxy/host/serve.py: credential_proxy_serve, the core credential proxy any agent's
or plugin's host hook declares routes with. upstream-proxy's tests (plugins/upstream-proxy) cover
what a plugin's routes get; these, what is the core's own."""
import glob
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from services.credproxy.host import serve
from services.sandbox.host.spec import Helpers, Refused
from services.sandbox.host.stage import Stage

ROUTE = {"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "sandbox"}


@pytest.fixture
def stage(short_tmp):
    """A run's stage, its TMPDIR a short one (socket paths); its exit hooks run, its proxies killed after."""
    s = Stage({"PATH": os.environ["PATH"], "TMPDIR": str(short_tmp), "HOME": str(short_tmp)})
    yield s
    s.finish()
    for pid_file in glob.glob(f"{short_tmp}/credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def gone(pid) -> bool:
    """Whether the proxy ended, given the moment its SIGTERM takes."""
    for _ in range(100):
        if not serve._alive(pid):
            return True
        time.sleep(0.05)
    return False


def dirs(stage):
    return sorted(glob.glob(f"{stage.env['TMPDIR']}/credential-proxy-{os.getuid()}-*"))


def agent(stage):
    """The agent's owner: no say over the run's other containers."""
    return stage.spec.own("claude", "Agent 'claude'", siblings=False), Helpers(stage.spec, "Agent 'claude'", stage.env)


def plugin(stage, name="upstream-proxy"):
    return stage.spec.own(name, f"Plugin '{name}'"), Helpers(stage.spec, f"Plugin '{name}'", stage.env)


def test_an_agents_routes_reach_the_sandbox_with_placeholders_for_their_credentials(stage, capsys):
    owner, h = agent(stage)
    with owner:
        directory = serve.credential_proxy_serve(h, "claude", [{**ROUTE, "containerEnv": {"BASE": "http://127.0.0.1:18080"},
                                                                "credentialEnv": ["TOKEN"]}])
    [proxy_dir] = dirs(stage)
    assert directory == proxy_dir and "🔒 claude: api (sandbox) proxied from the host" in capsys.readouterr().out
    assert stage.spec.entries == [f"mount:ro:/run/credential-proxy/claude:{proxy_dir}/sockets/sandbox",
                                  "env:BASE=http://127.0.0.1:18080", "env:TOKEN=proxied-on-the-host"]
    assert json.loads(open(f"{proxy_dir}/routes.json").read())[0]["name"] == "api"
    assert os.listdir(f"{proxy_dir}/users") == [str(os.getpid())]  # this run uses it
    stage.finish()
    assert os.listdir(proxy_dir) == ["lock"]  # the stage's exit stopped it


def test_a_plugins_routes_reach_a_sibling_on_their_own_not_as_a_copy(stage):
    owner, h = plugin(stage)
    routes = [{**ROUTE, "containers": "both", "containerEnv": {"URL": "http://127.0.0.1:${PORT_OF}"}},
              {**ROUTE, "name": "demo", "port": 18082, "containers": "siblings", "credentialEnv": ["KEY"]}]
    with owner:
        h.env["PORT_OF"] = "18080"
        directory = serve.credential_proxy_serve(h, "upstream-proxy", json.dumps(routes))
    assert stage.spec.entries == [f"mount:ro:/run/credential-proxy/upstream-proxy:{directory}/sockets/sandbox",
                                  "env:URL=http://127.0.0.1:18080"]
    assert stage.spec.spec_of("upstream-proxy") == [
        f"mount:ro:/run/credential-proxy/upstream-proxy:{directory}/sockets/siblings",
        "env:URL=http://127.0.0.1:18080", "env:KEY=proxied-on-the-host"]


def test_an_agents_routes_reach_no_other_container(stage):
    """Siblings take a plugin's routes through sibling_pass; an agent's host stage has none."""
    for containers in ("both", "siblings", None):
        route = {**ROUTE, "containers": containers} if containers else {k: v for k, v in ROUTE.items() if k != "containers"}
        owner, h = agent(stage)
        with owner, pytest.raises(Refused, match="Agent 'claude': only a plugin's routes reach the run's other containers"):
            serve.credential_proxy_serve(h, "claude", [route])
    assert dirs(stage) == []


@pytest.mark.parametrize("instance, routes, message", [
    ("Claude", [ROUTE], "is not a credential proxy's name"),
    ("../x", [ROUTE], "is not a credential proxy's name"),
    ("claude", [], "takes a non-empty JSON array of routes"),
    ("claude", {"name": "api"}, "takes a non-empty JSON array of routes"),
    ("claude", "not json", "takes a non-empty JSON array of routes"),
    ("claude", ["api"], "takes a non-empty JSON array of routes"),
])
def test_what_is_not_a_proxy_is_refused(stage, instance, routes, message):
    owner, h = plugin(stage)
    with owner, pytest.raises(Refused, match=message):
        serve.credential_proxy_serve(h, instance, routes)
    assert dirs(stage) == []


def test_two_proxies_of_one_stage_are_each_their_own(stage):
    """upstream-proxy's and the agent's: a directory, a socket mount and a process each, neither
    swept by the other, both stopped once the run is."""
    owner, h = agent(stage)
    with owner:
        serve.credential_proxy_serve(h, "claude", [ROUTE])
    owner, h = plugin(stage)
    with owner:
        serve.credential_proxy_serve(h, "upstream-proxy", [{**ROUTE, "name": "anthropic", "port": 18081}])
    assert [serve._alive(serve._pid(Path(d))) for d in dirs(stage)] == [True, True]
    assert sorted(m.split(":")[2] for m in stage.spec.entries) == ["/run/credential-proxy/claude", "/run/credential-proxy/upstream-proxy"]
    stage.finish()
    assert [os.listdir(d) for d in dirs(stage)] == [["lock"], ["lock"]]


def test_runs_of_the_same_routes_share_one_proxy_and_the_last_stops_it(stage, short_tmp, capsys):
    """One proxy per project and routes: a second run finds it and says so; the first to end leaves it to the other."""
    owner, h = plugin(stage)
    with owner:
        directory = serve.credential_proxy_serve(h, "upstream-proxy", [ROUTE])
    pid = serve._pid(Path(directory))
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # another run's process
    try:
        open(f"{directory}/users/{other.pid}", "w").close()
        second = Stage(stage.env)
        with second.spec.own("upstream-proxy", "Plugin 'upstream-proxy'"):
            assert serve.credential_proxy_serve(Helpers(second.spec, "Plugin 'upstream-proxy'", second.env),
                                                "upstream-proxy", [ROUTE]) == directory
        assert "♻️  upstream-proxy: sharing the proxy" in capsys.readouterr().out
        assert serve._pid(Path(directory)) == pid
        second.finish()
        assert serve._alive(pid)  # the other run still uses it
    finally:
        other.kill()
        other.wait()
    stage.finish()  # the last: gone with its dead neighbour's file
    assert os.listdir(directory) == ["lock"] and gone(pid)


def test_a_run_sharing_a_running_proxy_checks_its_credentials_and_stops_on_one_it_cannot_use(stage, short_tmp):
    """UPX-08: the proxy took the credential at its start; a run that shares it checks it again."""
    auth = short_tmp / "auth.json"
    auth.write_text(json.dumps({"k": {"type": "api-key", "key": "x"}}))
    auth.chmod(0o600)
    stage.env["SANDBOX_SETTINGS_DIR"] = str(short_tmp)
    route = {**ROUTE, "auth": {"credential": "k"}}
    owner, h = plugin(stage)
    with owner:
        directory = serve.credential_proxy_serve(h, "upstream-proxy", [route])
    auth.write_text(json.dumps({"k": {"type": "api-key"}}))  # its key gone since
    second = Stage(stage.env)
    with second.spec.own("upstream-proxy", "Plugin 'upstream-proxy'"), \
            pytest.raises(Refused, match="(?s)Plugin 'upstream-proxy': the routes cannot be served.*auth.credential 'k' lacks key"):
        serve.credential_proxy_serve(Helpers(second.spec, "Plugin 'upstream-proxy'", second.env), "upstream-proxy", [route])
    assert os.listdir(f"{directory}/users") == [str(os.getpid())]  # the first run's alone
    second.finish()


def test_a_proxy_a_killed_run_left_under_another_config_is_swept(stage):
    owner, h = plugin(stage)
    with owner:
        old = serve.credential_proxy_serve(h, "upstream-proxy", [ROUTE])
    old_pid = serve._pid(Path(old))
    for user in os.listdir(f"{old}/users"):  # its run killed: no exit hook, a dead pid's file
        os.rename(f"{old}/users/{user}", f"{old}/users/999999999")
    stage.spec.exits.clear()
    owner, h = plugin(stage)
    with owner:
        serve.credential_proxy_serve(h, "upstream-proxy", [{**ROUTE, "port": 18090}])
    assert os.listdir(old) == ["lock"] and gone(old_pid)


def test_a_directory_that_is_not_yours_is_refused(stage, short_tmp):
    owner, h = plugin(stage)
    with owner:
        key = serve.credential_proxy_serve(h, "upstream-proxy", [ROUTE])
    stage.finish()
    target = short_tmp / "elsewhere"
    target.mkdir()
    for entry in os.listdir(key):
        os.unlink(f"{key}/{entry}")
    os.rmdir(key)
    os.symlink(target, key)
    second = Stage(stage.env)
    with second.spec.own("upstream-proxy", "Plugin 'upstream-proxy'"), pytest.raises(Refused, match="is not yours; remove it and run again"):
        serve.credential_proxy_serve(Helpers(second.spec, "Plugin 'upstream-proxy'", second.env), "upstream-proxy", [ROUTE])
    second.finish()


def test_a_proxy_that_cannot_start_says_why(stage):
    owner, h = agent(stage)
    with owner, pytest.raises(Refused, match="Agent 'claude': the proxy exited during startup"):
        serve.credential_proxy_serve(h, "claude", [{**ROUTE, "auth": {"provider": "/etc/passwd"}}])


@pytest.mark.parametrize("value, expanded", [
    ("http://${HOST}:${PORT}/x", "http://h:1/x"),
    ("${UNSET}-x", "-x"),
    ("plain", "plain"),
    ("open ${HOST", "open HOST"),  # no `}`: kept, but its `${`
    ("$HOST {HOST}", "$HOST {HOST}"),
])
def test_a_container_env_value_takes_the_runs_variables(value, expanded):
    assert serve.expand(value, {"HOST": "h", "PORT": "1"}) == expanded
