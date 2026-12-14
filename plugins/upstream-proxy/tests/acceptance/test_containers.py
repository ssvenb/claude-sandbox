"""upstream-proxy: what each container is handed — sockets, bridged ports, variables — and the host
proxy the project's runs share (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-03, UPX-05, UPX-06,
UPX-10, UPX-11, UPX-24, UPX-25)."""
import json
import os
import socket
import subprocess
import urllib.request

import pytest
from support.harness import REPO

MOUNT = "/run/credential-proxy/upstream-proxy"


def sibling_takes(stage) -> list:
    """What a sibling of the run (dev-server's demo) is handed of upstream-proxy's: spec lines."""
    return list(stage.spec.spec_of("upstream-proxy"))


def sibling_env(lines) -> dict:
    return dict(line.split(":", 1)[1].split("=", 1) for line in lines if line.startswith("env:"))


def sibling_mounts(lines) -> dict:
    """{target: (source, mode)} of a sibling's mount lines (mount:MODE:TARGET:SOURCE)."""
    out = {}
    for line in lines:
        if line.startswith("mount:"):
            _, mode, target, source = line.split(":", 3)
            out[target] = (source, mode)
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- the sockets, and the loopback port (UPX-03) -----------------------------------------------

def test_upx_03_each_route_is_a_socket_mounted_read_only_and_bridged_to_its_port(proxy_sb, upx, net, short_tmp):
    """UPX-03: each route served on the host as a unix socket, the sockets mounted read-only at
    /run/credential-proxy/upstream-proxy, and there (the container's forwarder, given that mount)
    each bridged to the loopback port its route's `port` names."""
    ports = free_port(), free_port()
    got = {}

    def container(stage):
        sockets = upx.mounted(stage)
        got["sockets"] = sorted(p.name for p in sockets.iterdir() if p.is_socket())
        root = short_tmp / "run"  # the container's /run/credential-proxy: the mount, at its name
        root.mkdir()
        (root / "upstream-proxy").symlink_to(sockets)
        boot = proxy_sb.sh(f". {REPO}/src/services/credproxy/container/credential-proxy.sh\ncredential_proxy_forward",
                           CREDENTIAL_PROXY_ROOT=root)
        got["boot"] = boot
        try:
            for name, port in (("one", ports[0]), ("two", ports[1])):
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                        f"http://127.0.0.1:{port}/{name}", timeout=10) as resp:
                    got[name] = resp.status
        finally:
            subprocess.run(["pkill", "-f", str(root)], check=False)
    run, _ = upx.serve(proxy_sb, upx.route(name="one", port=ports[0]),
                       upx.route(name="two", port=ports[1], upstream="http://upstream.test"), during=container)
    run.ok()
    got["boot"].ok()
    [mount] = run.mounts
    assert mount.endswith(f":{MOUNT}:ro")
    assert got["sockets"] == ["one.sock", "two.sock"]
    assert (got["one"], got["two"]) == (200, 200)
    assert [s.target for s in net.to("upstream.test")] == ["/one", "/two"]


# --- variables (UPX-05, UPX-06) ----------------------------------------------------------------

@pytest.mark.parametrize("containers", ["sandbox", "siblings", "both", None])
def test_upx_05_06_a_routes_variables_are_set_in_each_container_it_is_for(proxy_sb, upx, containers):
    """UPX-05: containerEnv set in each container the route is for, each ${VAR} replaced by its value
    in the run's environment (empty where unset). UPX-06: each credentialEnv variable set to the
    placeholder proxied-on-the-host there."""
    extra = {"containers": containers} if containers else {}
    sibling = []
    run, _ = upx.serve(proxy_sb, upx.route(containerEnv={"API_URL": "http://127.0.0.1:18080",
                                                           "DEPLOYMENT": "${UPX_DEPLOYMENT}-x",
                                                           "UNSET": "a${UPX_NOT_SET}b", "BOTH": "${UPX_DEPLOYMENT}${UPX_DEPLOYMENT}"},
                                           credentialEnv=["OPENAI_API_KEY", "OTHER_KEY"], **extra),
                       during=lambda stage: sibling.extend(sibling_takes(stage)), UPX_DEPLOYMENT="gpt")
    run.ok()
    expected = {"API_URL": "http://127.0.0.1:18080", "DEPLOYMENT": "gpt-x", "UNSET": "ab", "BOTH": "gptgpt",
                "OPENAI_API_KEY": "proxied-on-the-host", "OTHER_KEY": "proxied-on-the-host"}
    for_sandbox, for_siblings = containers in ("sandbox", "both", None), containers in ("siblings", "both", None)
    assert run.env == (expected if for_sandbox else {})
    assert sibling_env(sibling) == (expected if for_siblings else {})


# --- which containers (UPX-10, UPX-11) ---------------------------------------------------------

@pytest.mark.parametrize("containers", ["sandbox", "siblings", "both", None])
def test_upx_10_a_route_is_handed_to_the_containers_its_containers_names(proxy_sb, upx, containers):
    """UPX-10: sandbox → the sandbox, siblings → the run's other containers, both (or not set) → both."""
    extra = {"containers": containers} if containers else {}
    sibling, served = [], []

    def during(stage):
        sibling.extend(sibling_takes(stage))
        sources = [e.split(":", 3)[3] for e in stage.spec.entries if e.startswith(f"mount:ro:{MOUNT}:")]
        if MOUNT in sibling_mounts(sibling):
            sources.append(sibling_mounts(sibling)[MOUNT][0])
        served.extend(upx.ask(os.path.join(source, "api.sock"), target="/v1").status for source in sources)
    run, _ = upx.serve(proxy_sb, upx.route(**extra), during=during)
    run.ok()
    sandbox_has = [m for m in run.mounts if m.split(":")[1] == MOUNT]
    siblings_have = sibling_mounts(sibling).get(MOUNT)
    assert bool(sandbox_has) == (containers in ("sandbox", "both", None))
    assert bool(siblings_have) == (containers in ("siblings", "both", None))
    assert served and set(served) == {200}  # each one handed is the route's socket


def test_upx_11_the_sandbox_and_the_siblings_each_have_their_own_routes(proxy_sb, upx, net):
    """UPX-11: a socket directory each, holding the sockets of their routes alone, and their routes'
    containerEnv and credentialEnv alone — so two routes, one for each side, share a port and a
    variable."""
    net.hosts["agent.test"] = net.hosts["demo.test"] = lambda seen: (200, {}, b"ok")
    seen = {}

    def during(stage):
        lines = sibling_takes(stage)
        seen["lines"] = lines
        sandbox_dir = upx.mounted(stage)
        siblings_dir = sibling_mounts(lines)[MOUNT][0]
        seen["sandbox"] = sorted(p for p in os.listdir(sandbox_dir) if p.endswith(".sock"))
        seen["siblings"] = sorted(p for p in os.listdir(siblings_dir) if p.endswith(".sock"))
        upx.ask(sandbox_dir / "llm.sock", target="/from-sandbox")
        upx.ask(os.path.join(siblings_dir, "llm-demo.sock"), target="/from-demo")
    run, _ = upx.serve(proxy_sb,
                       upx.route(name="shared", port=18081, containerEnv={"S": "1"}),
                       upx.route(name="llm", port=18080, upstream="http://agent.test", containers="sandbox",
                                 containerEnv={"API_URL": "for-the-agent"}, credentialEnv=["API_KEY"]),
                       upx.route(name="llm-demo", port=18080, upstream="http://demo.test", containers="siblings",
                                 containerEnv={"API_URL": "for-the-demo"}, credentialEnv=["API_KEY"]),
                       during=during)
    run.ok()
    assert seen["sandbox"] == ["llm.sock", "shared.sock"]
    assert seen["siblings"] == ["llm-demo.sock", "shared.sock"]
    assert run.env == {"S": "1", "API_URL": "for-the-agent", "API_KEY": "proxied-on-the-host"}
    assert sibling_env(seen["lines"]) == {"S": "1", "API_URL": "for-the-demo", "API_KEY": "proxied-on-the-host"}
    assert [s.target for s in net.to("agent.test")] == ["/from-sandbox"]
    assert [s.target for s in net.to("demo.test")] == ["/from-demo"]


# --- one host proxy for the project's runs (UPX-24, UPX-25) ------------------------------------

@pytest.fixture
def still_running():
    """Another run of the project, still going: a process of the test's stands in for it, using every
    host proxy there is while `during` runs; it ends with the test."""
    import glob
    other = subprocess.Popen(["sleep", "300"])

    def keep(sb):
        def during(stage):
            for users in glob.glob(f"{sb.env['TMPDIR']}/credential-proxy-{os.getuid()}-*/users"):
                open(f"{users}/{other.pid}", "w").close()
        return during
    yield keep
    other.kill()
    other.wait()


def sockets_of(run) -> str:
    [mount] = [m for m in run.mounts if m.split(":")[1] == MOUNT]
    return mount.split(":")[0]


@pytest.mark.parametrize("differs", [None, "routes", "REPO_URL", "authentication file"])
def test_upx_24_runs_with_the_same_routes_repository_and_authentication_file_share_one_proxy(
        proxy_sb, upx, net, still_running, differs):
    """UPX-24: the same routes, the same REPO_URL (or none), the same authentication file: the first
    run starts the host proxy and a later one shares it (the same sockets); a run differing in any
    of them gets one of its own."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}})
    first, _ = upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), during=still_running(proxy_sb),
                         REPO_URL="https://git.example/a.git")
    first.ok()
    route, env = upx.route(auth={"credential": "k"}), {"REPO_URL": "https://git.example/a.git"}
    if differs == "routes":
        route["allowMethods"] = ["GET"]
    elif differs == "REPO_URL":
        env["REPO_URL"] = "https://git.example/b.git"
    elif differs == "authentication file":
        # Another settings directory (SET-31), its own auth.json; its other files are the project's.
        other = proxy_sb.tmp / "other-settings"
        other.mkdir()
        for name in ("settings.json", "roles.json", "groups", "projects"):
            (other / name).symlink_to(proxy_sb.tmp / name)
        (other / "auth.json").write_text(json.dumps({"k": {"type": "api-key", "key": "x"}}))
        (other / "auth.json").chmod(0o600)
        env["SANDBOX_SETTINGS_DIR"] = str(other)
    answers = []
    later, _ = upx.serve(proxy_sb, route, during=lambda stage: answers.append(
        upx.ask(upx.mounted(stage) / "api.sock", target="/v1")), **env)
    later.ok()
    assert answers[0].status == 200
    assert (sockets_of(later) == sockets_of(first)) == (differs is None)


def test_upx_24_the_last_run_to_end_stops_the_proxy(proxy_sb, upx, net, still_running):
    """UPX-24: a run ending while another still uses the proxy leaves it serving; the last to end
    stops it."""
    first, _ = upx.serve(proxy_sb, upx.route(), during=still_running(proxy_sb))
    first.ok()
    sock = os.path.join(sockets_of(first), "api.sock")
    assert upx.ask(sock, target="/still").status == 200  # the other run is still served
    alone, _ = upx.serve(proxy_sb, upx.route(), REPO_URL="https://git.example/alone.git")
    alone.ok()
    gone = os.path.join(sockets_of(alone), "api.sock")
    with pytest.raises(OSError):
        upx.ask(gone, target="/after", timeout=5)


def test_upx_25_the_upstream_is_expanded_from_the_run_that_started_the_proxy(proxy_sb, upx, net, still_running):
    """UPX-25: the environment the upstream's ${VAR}s expand from is the starting run's, taken once:
    a run sharing the proxy with that variable changed still reaches the first upstream."""
    net.hosts["other.test"] = lambda seen: (200, {}, b"other")
    route = upx.route(upstream="${UPX_UPSTREAM}")
    upx.serve(proxy_sb, route, asks=[{"target": "/first"}], during=still_running(proxy_sb),
              UPX_UPSTREAM="http://upstream.test")[0].ok()
    upx.serve(proxy_sb, route, asks=[{"target": "/second"}], UPX_UPSTREAM="http://other.test")[0].ok()
    assert [s.target for s in net.to("upstream.test")] == ["/first", "/second"]
    assert net.to("other.test") == []
