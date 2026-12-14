"""plugins/upstream-proxy/plugin.py: the project's routes, served by the core credential proxy
(src/services/credproxy/host/serve.py): the proxy it starts, shares and sweeps, and what it hands the sandbox."""
import glob
import importlib.util
import json
import os
import signal
import subprocess

import pytest
from support.harness import REPO

# --- upstream-proxy ------------------------------------------------------------------------

@pytest.fixture
def proxy_sb(sb, short_tmp):
    """The credential proxy's shared dirs live under TMPDIR; keep them away from any real sandbox's."""
    sb.env["TMPDIR"] = str(short_tmp)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)  # auth.json, and the sandbox's files sb.config writes (AUTH-01)
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def proxy_dirs(sb):
    return glob.glob(f"{sb.env['TMPDIR']}/credential-proxy-{os.getuid()}-*")


def routes(port=18080, **extra):
    return [{"name": "api", "port": port, "upstream": "http://127.0.0.1:9", **extra}]


def test_upstream_proxy_without_routes_does_nothing(proxy_sb):
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.spec == [] and "no routes configured" in run.out
    assert proxy_dirs(proxy_sb) == []


def test_upstream_proxy_routes_must_be_a_list(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": {"name": "api"}}}})
    proxy_sb.plugin("upstream-proxy").dies("must be an array")


def test_upstream_proxy_starts_a_proxy_and_hands_over_only_sockets_and_env(proxy_sb):
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(
        auth={"credential": "api"},
        containerEnv={"API_URL": "http://127.0.0.1:18080", "FROM_HOST": "${HOST_ONLY}", "MISSING": "x${NOPE}y"},
        credentialEnv=["API_KEY"])}}})
    run = proxy_sb.plugin("upstream-proxy", HOST_ONLY="h").ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert run.mounts == [f"{proxy_dir}/sockets/sandbox:/run/credential-proxy/upstream-proxy:ro"]
    assert run.env == {"API_URL": "http://127.0.0.1:18080",
                       "FROM_HOST": "h", "MISSING": "xy", "API_KEY": "proxied-on-the-host"}
    assert not any("hunter2" in a for a in run.spec)
    # The last run.sh to leave stops the proxy and clears everything but the lock.
    assert os.listdir(proxy_dir) == ["lock"]


def test_upstream_proxy_reads_a_routes_named_credential_itself(proxy_sb):
    """auth.credential: the proxy is handed the authentications file and checks the entry at
    startup; the key never reaches run.sh's stage or the container."""
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"openai": {"type": "api-key", "key": "sk-hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "openai"})}}})
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.env == {} and run.mounts == [f"{proxy_dirs(proxy_sb)[0]}/sockets/sandbox:/run/credential-proxy/upstream-proxy:ro"]
    assert not any("hunter2" in a for a in run.spec)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "nobody"})}}})
    died = proxy_sb.plugin("upstream-proxy").dies("route 'api': auth.credential 'nobody'")
    assert "has no authentication of that name" in died.err and "Traceback" not in died.err


def test_upstream_proxy_is_shared_while_another_run_uses_it(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    # A second, still-running run of the project: a process of the test's stands in for it (the stage
    # runs in this one).
    other = subprocess.Popen(["sleep", "60"])

    def another_run(stage):
        [proxy_dir] = proxy_dirs(proxy_sb)
        open(f"{proxy_dir}/users/{other.pid}", "w").close()
    try:
        run = proxy_sb.plugin("upstream-proxy", during=another_run).ok()
        [proxy_dir] = proxy_dirs(proxy_sb)
        pid = int(open(f"{proxy_dir}/proxy.pid").read())
        os.kill(pid, 0)  # still running
        again = proxy_sb.plugin("upstream-proxy").ok()
        assert "sharing the proxy" in again.out
        assert again.mounts == run.mounts
        assert int(open(f"{proxy_dir}/proxy.pid").read()) == pid
    finally:
        other.kill()
        other.wait()


def test_upstream_proxy_sweeps_orphans_of_other_configs(proxy_sb):
    orphan = f"{proxy_sb.env['TMPDIR']}/credential-proxy-{os.getuid()}-deadbeef0000"
    os.makedirs(f"{orphan}/users")
    open(f"{orphan}/users/999999999", "w").close()  # a run.sh killed before its exit hook
    stale = subprocess.Popen(["sleep", "60"])
    open(f"{orphan}/proxy.pid", "w").write(str(stale.pid))
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    proxy_sb.plugin("upstream-proxy").ok()
    assert stale.wait(timeout=5) == -signal.SIGTERM
    assert os.listdir(orphan) == ["lock"]


def test_upstream_proxy_reports_a_proxy_that_cannot_start(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(allowMethods=[])}}})
    proxy_sb.plugin("upstream-proxy").dies("the proxy exited during startup")


def test_upstream_proxy_hands_each_container_only_its_own_routes(proxy_sb):
    """containers: the sandbox gets the sockets and env of its routes alone, and a sibling (the
    demo) through sibling_pass those of its own — two routes may share a port, one per side."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": [
        {"name": "shared", "port": 18081, "upstream": "http://127.0.0.1:9", "containerEnv": {"S": "1"}},
        {"name": "agent", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "sandbox",
         "containerEnv": {"API_URL": "agent"}, "credentialEnv": ["AGENT_KEY"]},
        {"name": "demo", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "siblings",
         "containerEnv": {"API_URL": "demo"}, "credentialEnv": ["DEMO_KEY"]}]}}})
    run = proxy_sb.plugin("upstream-proxy", during=lambda stage: print(*stage.spec.spec_of("upstream-proxy"), sep="\n")).ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert run.mounts == [f"{proxy_dir}/sockets/sandbox:/run/credential-proxy/upstream-proxy:ro"]
    assert run.env == {"S": "1", "API_URL": "agent",
                       "AGENT_KEY": "proxied-on-the-host"}
    assert run.out.splitlines()[-4:] == [
        f"mount:ro:/run/credential-proxy/upstream-proxy:{proxy_dir}/sockets/siblings",
        "env:S=1", "env:API_URL=demo",
        "env:DEMO_KEY=proxied-on-the-host"]


def took(stage):
    """What a sibling takes of upstream-proxy (plugin_spec), counted."""
    print(f"took {len(stage.spec.spec_of('upstream-proxy'))}")


def test_upstream_proxy_without_routes_for_a_container_hands_it_nothing(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(containers="siblings")}}})
    run = proxy_sb.plugin("upstream-proxy", during=took).ok()
    assert run.spec == [] and "took 1" in run.out
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(containers="sandbox")}}})
    run = proxy_sb.plugin("upstream-proxy", during=took).ok()
    assert len(run.spec) == 1 and "took 0" in run.out


def test_upstream_proxy_takes_a_routes_credential_methods_and_paths(proxy_sb):
    """A route is started as it is: what it says of a credential, methods and paths is what the
    proxy enforces."""
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(
        auth={"credential": "api", "header": "x-api-key"}, allowMethods=["GET"], allowPaths=["/v1/"])}}})
    run = proxy_sb.plugin("upstream-proxy", during=lambda stage: print(open(f"{proxy_dirs(proxy_sb)[0]}/routes.json").read()),
                          SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert json.loads(run.out.splitlines()[-1]) == [{"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9",
                                                     "auth": {"credential": "api", "header": "x-api-key"},
                                                     "allowMethods": ["GET"], "allowPaths": ["/v1/"]}]
    assert run.env == {}


def test_upstream_proxy_refuses_a_project_file_that_still_holds_grants(proxy_sb):
    """Grants used to carry a route's credential and allowlists. Started without them, a route
    would relay every method and path with no credential: the start fails and says where they go."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(),
                                                    "grants": [{"route": "api", "allowMethods": ["GET"]}]}}})
    proxy_sb.plugin("upstream-proxy").dies("grants are gone")
    assert proxy_dirs(proxy_sb) == []


@pytest.mark.parametrize("auth", [
    {"provider": "agents/claude/host/credentials.py", "options": {"source": "login", "credentials": "/x"}},
    {"credential": "api", "options": {}}, "a key"])
def test_upstream_proxy_refuses_a_route_whose_auth_is_more_than_a_credential(proxy_sb, auth):
    """A provider is code the proxy runs on this machine: an agent's or a plugin's to name, never a
    project file's."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth=auth)}}})
    proxy_sb.plugin("upstream-proxy").dies("holds only credential, header and accessBoundary")
    assert proxy_dirs(proxy_sb) == []


@pytest.mark.parametrize("route", ["api", {"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9", "auth": []}])
def test_upstream_proxy_refuses_a_route_that_is_not_an_object_or_whose_auth_is_not(proxy_sb, route):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": [route]}}})
    proxy_sb.plugin("upstream-proxy").dies("holds only credential, header and accessBoundary")
    assert proxy_dirs(proxy_sb) == []


@pytest.mark.parametrize("route", [
    '{"name": "api", "port": 18080, "upstream": "https://é.example/${X}", "auth": false, '
    '"containerEnv": {"A": "1 2", "B": "\\t\\"q\\"", "DEL": "x\\u007fy", "RAW": "x\u007fy"}, "maxBodyBytes": 1000}',
    '{"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9", "maxBodyBytes": 1.000, "z": 1E+3, "e": 1e-2}'])
def test_upstream_proxy_hands_the_proxy_the_routes_as_jq_writes_them(route):
    """The proxy is keyed on the routes' text, which a project's runs share it by: the very text
    jq -c writes over PROJECT_CONFIG_JSON, U+007F escaped and
    number literals kept as jq 1.7 keeps them, not Python's rewriting of them."""
    upstream = importlib.util.spec_from_file_location("upstream_proxy_plugin", REPO / "plugins/upstream-proxy/plugin.py")
    module = importlib.util.module_from_spec(upstream)
    upstream.loader.exec_module(module)
    config = '{"plugins": {"upstream-proxy": {"routes": [' + route + ']}}}'
    served = []
    run = type("Run", (), {"env": {"PROJECT_CONFIG_JSON": config},
                           "config": lambda self, f, d=None: json.loads(config)["plugins"]["upstream-proxy"].get(f.lstrip("."), d),
                           "credential_proxy_serve": lambda self, name, routes: served.append((name, routes)),
                           "die": lambda self, m: pytest.fail(m)})()
    module.start(run)
    jq = subprocess.run(["jq", "-c", "--arg", "p", "upstream-proxy", "(.plugins[$p] // {}) | (.routes)"],
                        input=config, capture_output=True, text=True, check=True)
    assert served == [("upstream-proxy", jq.stdout.removesuffix("\n"))]
    assert served[0][1] != json.dumps(json.loads(config)["plugins"]["upstream-proxy"]["routes"],
                                      ensure_ascii=False, separators=(",", ":"))  # where Python's own would differ
