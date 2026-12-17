"""upstream-proxy: what each container is handed — sockets, bridged ports, variables — and the host
proxy the project's runs share (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-03, UPX-05, UPX-06,
UPX-10, UPX-11, UPX-24, UPX-25; the credential proxy's CPX-01)."""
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


# --- a route set of the run's own in the one credential proxy (UPX-24, UPX-25, CPX-01) ------------

STATE = ".local/state/claude-sandbox/credproxy"  # the credential proxy's directory (CPX-01, SVC-10)


@pytest.fixture
def still_running():
    """Another run of the project, still going while a later one starts: a process of the test's stands
    in for it, its pid written where a host proxy shared between runs would count its users (so that,
    were one shared, it would not stop with the first run); it ends with the test."""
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


def in_the_credential_proxy(sb, run) -> str:
    """The run's route set's directory, mounted read-only at /run/credential-proxy/upstream-proxy,
    checked to be a run directory of its own in the credential proxy's directory (CPX-01)."""
    [mount] = [m for m in run.mounts if m.split(":")[1] == MOUNT]
    assert mount.endswith(f":{MOUNT}:ro"), mount
    source = os.path.realpath(mount.split(":")[0])
    state = os.path.realpath(os.path.join(sb.env["HOME"], STATE))
    assert source.startswith(state + os.sep), \
        f"CPX-01, UPX-24: the route set is not the credential proxy's (in {state}): {source}"
    return source


def test_upx_24_cpx_01_a_runs_routes_are_a_route_set_of_its_own_in_the_credential_proxy(proxy_sb, upx, net):
    """UPX-24, CPX-01: the run's routes are served by the one credential proxy, as a route set of the
    run's own: the sockets mounted read-only at /run/credential-proxy/upstream-proxy lie in a run
    directory of its own in the credential proxy's directory, and no host proxy of the run's own is
    started (nothing of the run's in TMPDIR)."""
    run, answers = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/v1"}])
    run.ok()
    assert answers[0].status == 200
    in_the_credential_proxy(proxy_sb, run)
    assert upx.dirs(proxy_sb) == [], f"UPX-24: a host proxy of the run's own: {upx.dirs(proxy_sb)}"


@pytest.mark.parametrize("differs", [None, "routes", "REPO_URL"])
def test_upx_24_runs_with_the_same_or_other_routes_never_share_a_route_set(proxy_sb, upx, net, still_running, differs):
    """UPX-24: a run starting while another of the project still goes, with the same routes and the
    same REPO_URL (or other ones): it gets a route set of its own, never the other run's."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}})
    first, _ = upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), during=still_running(proxy_sb),
                         REPO_URL="https://git.example/a.git")
    first.ok()
    route, env = upx.route(auth={"credential": "k"}), {"REPO_URL": "https://git.example/a.git"}
    if differs == "routes":
        route["allowMethods"] = ["GET"]
    elif differs == "REPO_URL":
        env["REPO_URL"] = "https://git.example/b.git"
    answers = []
    later, _ = upx.serve(proxy_sb, route, during=lambda stage: answers.append(
        upx.ask(upx.mounted(stage) / "api.sock", target="/v1")), **env)
    later.ok()
    assert answers[0].status == 200
    assert sockets_of(later) != sockets_of(first), "UPX-24: the later run shares the first one's route set"
    assert in_the_credential_proxy(proxy_sb, later) != in_the_credential_proxy(proxy_sb, first)


def test_upx_24_a_runs_route_set_is_served_until_the_run_ends(proxy_sb, upx, net):
    """UPX-24, CPX-01: while the run goes its route set is served; once it ended (closed), its socket is
    no longer served."""
    first, answers = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/during"}])
    first.ok()
    assert answers[0].status == 200
    in_the_credential_proxy(proxy_sb, first)
    gone = os.path.join(sockets_of(first), "api.sock")
    with pytest.raises(OSError):
        upx.ask(gone, target="/after", timeout=5)


def test_upx_25_the_upstream_is_expanded_from_the_environment_of_the_run_that_serves_it(proxy_sb, upx, net, still_running):
    """UPX-25 (CPX-02): the upstream's ${VAR}s expand from the environment of each run at its serve: a run
    starting while another still goes, with the variable changed, reaches its own upstream."""
    net.hosts["other.test"] = lambda seen: (200, {}, b"other")
    route = upx.route(upstream="${UPX_UPSTREAM}")
    first, _ = upx.serve(proxy_sb, route, asks=[{"target": "/first"}], during=still_running(proxy_sb),
                         UPX_UPSTREAM="http://upstream.test")
    first.ok()
    second, _ = upx.serve(proxy_sb, route, asks=[{"target": "/second"}], UPX_UPSTREAM="http://other.test")
    second.ok()
    assert [s.target for s in net.to("upstream.test")] == ["/first"]
    assert [s.target for s in net.to("other.test")] == ["/second"], "UPX-25: the later run's variable was not taken"
    in_the_credential_proxy(proxy_sb, second)
