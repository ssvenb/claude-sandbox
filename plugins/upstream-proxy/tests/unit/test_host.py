"""plugins/upstream-proxy/host.sh: the proxy it starts, shares and sweeps, and what it hands the sandbox."""
import glob
import json
import os
import shutil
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
    run = proxy_sb.plugin("upstream-proxy", HOST_ONLY="h", SANDBOX_AUTH_FILE=file).ok()
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert run.mounts == [f"{proxy_dir}/sockets:/run/upstream-proxy:ro"]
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
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "openai"})}}})
    run = proxy_sb.plugin("upstream-proxy", SANDBOX_AUTH_FILE=file).ok()
    assert run.env == {"UPSTREAM_PROXY_PORTS": "api:18080"}
    assert not any("hunter2" in a for a in run.spec)
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(auth={"credential": "nobody"})}}})
    died = proxy_sb.plugin("upstream-proxy", SANDBOX_AUTH_FILE=file).dies("route 'api': auth.credential 'nobody'")
    assert "has no authentication of that name" in died.err and "Traceback" not in died.err


def test_upstream_proxy_is_shared_while_another_run_uses_it(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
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
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    proxy_sb.plugin("upstream-proxy").ok()
    assert stale.wait(timeout=5) == -signal.SIGTERM
    assert os.listdir(orphan) == ["lock"]


def test_upstream_proxy_reports_a_proxy_that_cannot_start(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes(allowMethods=[])}}})
    proxy_sb.plugin("upstream-proxy").dies("the proxy exited during startup")


def test_upstream_proxy_engine_picks_the_proxy(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    proxy_sb.plugin("upstream-proxy", UPSTREAM_PROXY_ENGINE="nginx").dies("it takes python or envoy")
    # The Envoy prototype, with no envoy to run, says so instead of hanging the start.
    died = proxy_sb.plugin("upstream-proxy", UPSTREAM_PROXY_ENGINE="envoy", ENVOY_BIN="/nonexistent/envoy",
                           PATH="/usr/bin:/bin").dies("the proxy exited during startup")
    assert "envoy not found" in died.err


@pytest.mark.skipif(not shutil.which(os.environ.get("ENVOY_BIN") or "envoy"), reason="envoy is not installed")
def test_upstream_proxy_runs_the_envoy_prototype_like_the_python_proxy(proxy_sb):
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes()}}})
    env = {"UPSTREAM_PROXY_ENGINE": "envoy", "ENVOY_BIN": os.environ.get("ENVOY_BIN", "")}
    run = proxy_sb.plugin("upstream-proxy", **env).ok()
    assert run.env == {"UPSTREAM_PROXY_PORTS": "api:18080"} and "api proxied from the host" in run.out
    [proxy_dir] = proxy_dirs(proxy_sb)
    assert os.listdir(proxy_dir) == ["lock"]  # stopped by the last run, sockets and all
