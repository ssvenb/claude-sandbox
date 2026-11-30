"""plugins/upstream-proxy/host.sh: the proxy it starts, shares and sweeps, and what it hands the sandbox."""
import glob
import json
import os
import signal
import subprocess

import pytest

# --- upstream-proxy ------------------------------------------------------------------------

@pytest.fixture
def proxy_sb(sb, short_tmp):
    """upstream-proxy's shared dirs live under TMPDIR; keep them away from any real sandbox's."""
    sb.env["TMPDIR"] = str(short_tmp)
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/upstream-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def proxy_dirs(sb):
    return glob.glob(f"{sb.env['TMPDIR']}/upstream-proxy-{os.getuid()}-*")


def routes(port=18080, **extra):
    return [{"name": "api", "port": port, "upstream": "http://127.0.0.1:9", **extra}]


GRANTED = ("auth", "allowMethods", "allowPaths")


def granted(routes):
    """upstream-proxy's section with every route granted: the project's routes, and the role's
    grants holding what the routes say of credentials, methods and paths."""
    if not isinstance(routes, list):
        return {"routes": routes}
    return {"routes": [{k: v for k, v in r.items() if k not in GRANTED} for r in routes],
            "grants": [{"route": r["name"], **{k: v for k, v in r.items() if k in GRANTED}} for r in routes]}


def test_upstream_proxy_without_routes_does_nothing(proxy_sb):
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.spec == [] and "no routes granted" in run.out
    assert proxy_dirs(proxy_sb) == []


def test_upstream_proxy_routes_must_be_a_list(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": granted({"name": "api"})}})
    proxy_sb.plugin("upstream-proxy").dies("must be an array")


def test_upstream_proxy_starts_a_proxy_and_hands_over_only_sockets_and_env(proxy_sb):
    file = proxy_sb.tmp / "auth.json"
    file.write_text(json.dumps({"api": {"type": "api-key", "key": "hunter2"}}))
    file.chmod(0o600)
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(
        auth={"credential": "api"},
        containerEnv={"API_URL": "http://127.0.0.1:18080", "FROM_HOST": "${HOST_ONLY}", "MISSING": "x${NOPE}y"},
        credentialEnv=["API_KEY"]))}})
    run = proxy_sb.plugin("upstream-proxy", HOST_ONLY="h", SANDBOX_AUTH_FILE=file).ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert run.mounts == [f"{proxy_dir}/sockets/sandbox:/run/upstream-proxy:ro"]
    assert run.env == {"UPSTREAM_PROXY_PORTS": "api:18080", "API_URL": "http://127.0.0.1:18080",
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
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(auth={"credential": "openai"}))}})
    run = proxy_sb.plugin("upstream-proxy", SANDBOX_AUTH_FILE=file).ok()
    assert run.env == {"UPSTREAM_PROXY_PORTS": "api:18080"}
    assert not any("hunter2" in a for a in run.spec)
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(auth={"credential": "nobody"}))}})
    died = proxy_sb.plugin("upstream-proxy", SANDBOX_AUTH_FILE=file).dies("route 'api': auth.credential 'nobody'")
    assert "has no authentication of that name" in died.err and "Traceback" not in died.err


def test_upstream_proxy_is_shared_while_another_run_uses_it(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes())}})
    # A second, still-running run.sh of the project: this test process stands in for it.
    run = proxy_sb.staged(f"ENABLED_PLUGINS=upstream-proxy\nplugins_host_stage\n"
                        f': >"$UPSTREAM_PROXY_USERS/{os.getpid()}"').ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    pid = int(open(f"{proxy_dir}/proxy.pid").read())
    os.kill(pid, 0)  # still running
    again = proxy_sb.plugin("upstream-proxy").ok()
    assert "sharing the proxy" in again.out
    assert again.mounts == run.mounts
    assert int(open(f"{proxy_dir}/proxy.pid").read()) == pid


def test_upstream_proxy_sweeps_orphans_of_other_configs(proxy_sb):
    orphan = f"{proxy_sb.env['TMPDIR']}/upstream-proxy-{os.getuid()}-deadbeef0000"
    os.makedirs(f"{orphan}/users")
    open(f"{orphan}/users/999999999", "w").close()  # a run.sh killed before its exit hook
    stale = subprocess.Popen(["sleep", "60"])
    open(f"{orphan}/proxy.pid", "w").write(str(stale.pid))
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes())}})
    proxy_sb.plugin("upstream-proxy").ok()
    assert stale.wait(timeout=5) == -signal.SIGTERM
    assert os.listdir(orphan) == ["lock"]


def test_upstream_proxy_reports_a_proxy_that_cannot_start(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(allowMethods=[]))}})
    proxy_sb.plugin("upstream-proxy").dies("the proxy exited during startup")


def test_upstream_proxy_hands_each_container_only_its_own_routes(proxy_sb):
    """containers: the sandbox gets the sockets and env of its routes alone, and a sibling (the
    demo) through sibling_pass those of its own — two routes may share a port, one per side."""
    proxy_sb.config({"plugins": {"upstream-proxy": granted([
        {"name": "shared", "port": 18081, "upstream": "http://127.0.0.1:9", "containerEnv": {"S": "1"}},
        {"name": "agent", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "sandbox",
         "containerEnv": {"API_URL": "agent"}, "credentialEnv": ["AGENT_KEY"]},
        {"name": "demo", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "siblings",
         "containerEnv": {"API_URL": "demo"}, "credentialEnv": ["DEMO_KEY"]}])}})
    run = proxy_sb.staged("ENABLED_PLUGINS=upstream-proxy\nplugins_host_stage\n"
                          'plugin_spec upstream-proxy\nprintf "%s\\n" "${PLUGIN_SPEC[@]}"').ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert run.mounts == [f"{proxy_dir}/sockets/sandbox:/run/upstream-proxy:ro"]
    assert run.env == {"UPSTREAM_PROXY_PORTS": "shared:18081 agent:18080", "S": "1", "API_URL": "agent",
                       "AGENT_KEY": "proxied-on-the-host"}
    assert run.out.splitlines()[-5:] == [
        f"mount:ro:/run/upstream-proxy:{proxy_dir}/sockets/siblings",
        "env:UPSTREAM_PROXY_PORTS=shared:18081 demo:18080", "env:S=1", "env:API_URL=demo",
        "env:DEMO_KEY=proxied-on-the-host"]


def test_upstream_proxy_without_routes_for_a_container_hands_it_nothing(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(containers="siblings"))}})
    run = proxy_sb.staged("ENABLED_PLUGINS=upstream-proxy\nplugins_host_stage\n"
                          'plugin_spec upstream-proxy\necho "took ${#PLUGIN_SPEC[@]}"').ok()
    assert run.spec == [] and "took 2" in run.out
    proxy_sb.config({"plugins": {"upstream-proxy": granted(routes(containers="sandbox"))}})
    run = proxy_sb.staged("ENABLED_PLUGINS=upstream-proxy\nplugins_host_stage\n"
                          'plugin_spec upstream-proxy\necho "took ${#PLUGIN_SPEC[@]}"').ok()
    assert len(run.spec) == 2 and "took 0" in run.out


def test_upstream_proxy_starts_only_the_routes_the_role_grants(proxy_sb):
    """The project names its routes; the role says which it may call, and with what: what a
    project's route says of a credential or of methods is not taken."""
    proxy_sb.config({"plugins": {"upstream-proxy": {
        "routes": [*routes(allowMethods=["DELETE"]), {"name": "admin", "port": 18081, "upstream": "http://127.0.0.1:9"}],
        "grants": [{"route": "api", "allowMethods": ["GET"]}, {"route": "elsewhere"}]}}})
    run = proxy_sb.staged("ENABLED_PLUGINS=upstream-proxy\nplugins_host_stage\n"
                          'cat "$UPSTREAM_PROXY_ROUTE_FILE"', SANDBOX_ROLE="test").ok()
    assert json.loads(run.out.splitlines()[-1]) == [{"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9",
                                                     "allowMethods": ["GET"]}]
    assert "not granted to role 'test', so not proxied: admin" in run.out
    assert run.env == {"UPSTREAM_PROXY_PORTS": "api:18080"}


def test_upstream_proxy_without_grants_proxies_nothing(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    run = proxy_sb.plugin("upstream-proxy").ok()
    assert run.spec == [] and "not proxied: api" in run.out and proxy_dirs(proxy_sb) == []


def test_upstream_proxy_grants_must_name_routes(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(), "grants": [{"name": "api"}]}}})
    proxy_sb.plugin("upstream-proxy").dies("must be a list of {route, …}")
