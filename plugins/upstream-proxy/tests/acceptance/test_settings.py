"""upstream-proxy: when the sandbox runs the plugin, and which settings stop the run before its host
proxy or its container starts (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-01, UPX-02, UPX-31,
UPX-32, grants stopping a run only where the plugin runs; › Services › The credential proxy: CPX-10; SECURITY.md › Plugins › upstream-proxy: SEC-38)."""
import pytest

MOUNT = "/run/credential-proxy/upstream-proxy"


def plugins_of(create) -> list:
    env = dict(e.split("=", 1) for e in create["Env"])
    return env.get("ENABLED_PLUGINS", "").split()


def mount_targets(create) -> list:
    return [b.split(":")[1] for b in create["HostConfig"]["Binds"]]


@pytest.mark.parametrize("agent", ["claude", "copilot", "deepseek"])
def test_upx_01_a_run_with_routes_runs_the_plugin_whichever_agent_runs(run_sh, agent):
    """UPX-01: routes that are not empty run the plugin, for any agent: what it hands the
    container of its routes reaches it."""
    done, create = run_sh(agent, {"routes": [{"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9"}]})
    assert done.returncode == 0, done.stderr
    assert "upstream-proxy" in plugins_of(create)
    assert MOUNT in mount_targets(create)


@pytest.mark.parametrize("settings", [None, {}, {"routes": []}], ids=["no-settings", "no-routes", "empty-routes"])
def test_upx_02_a_run_without_routes_does_not_run_the_plugin(run_sh, settings):
    """UPX-02: no routes (none, or an empty list): the plugin does not run, so no host proxy, no
    socket and no variable of its own."""
    done, create = run_sh("claude", settings)
    assert done.returncode == 0, done.stderr
    assert "upstream-proxy" not in plugins_of(create)
    assert MOUNT not in mount_targets(create)
    assert "upstream-proxy:" not in done.stdout  # nothing proxied, nothing said of it


@pytest.mark.parametrize("grants", [[{"route": "api", "allowMethods": ["GET"]}], []])
def test_upx_32_grants_stop_the_run_saying_where_they_go(proxy_sb, upx, grants):
    """UPX-32: settings holding grants stop the run before the host proxy starts, saying to move
    each grant's auth, allowMethods and allowPaths onto the route it names."""
    proxy_sb.config(upx.config(upx.route(), grants=grants))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err
    for word in ("auth", "allowMethods", "allowPaths", "route"):
        assert word in run.err, run.err
    assert upx.dirs(proxy_sb) == []  # no host proxy


@pytest.mark.parametrize("settings", [
    {"grants": [{"route": "api", "allowMethods": ["GET"]}]},
    {"grants": [{"route": "api", "auth": {"credential": "k"}, "allowPaths": ["/v1/"]}], "routes": []},
    {"grants": []},
], ids=["no-routes", "empty-routes", "empty-grants"])
def test_upx_02_upx_32_grants_without_routes_do_not_run_the_plugin_and_the_run_goes_on(run_sh, settings):
    """UPX-02, UPX-32: settings holding grants and no routes (none, or an empty list; grants empty
    too): the plugin does not run (no socket, no variable of its own) and the run goes on; grants
    stop a run only where the plugin runs."""
    done, create = run_sh("claude", settings)
    said = done.stdout + done.stderr
    assert done.returncode == 0, f"the run stopped:\n{said[-2000:]}"
    assert create is not None, "no sandbox was created"
    assert "upstream-proxy" not in plugins_of(create)
    assert MOUNT not in mount_targets(create)


@pytest.mark.parametrize("agent", ["claude", "deepseek"])
def test_upx_32_grants_beside_routes_stop_the_run_whichever_agent_runs(run_sh, agent):
    """UPX-32: grants beside routes stop the run a session starts (run.sh's), whichever agent runs."""
    done, create = run_sh(agent, {"routes": [{"name": "api", "port": 18080, "upstream": "http://192.0.2.1:9"}],
                                  "grants": [{"route": "api", "allowMethods": ["GET"]}]})
    said = done.stdout + done.stderr
    assert done.returncode != 0, f"the run went on:\n{said[-2000:]}"
    for word in ("auth", "allowMethods", "allowPaths", "route"):
        assert word in said, said[-2000:]
    assert create is None, "a sandbox was created"


def _route(**fields):
    base = {"name": "api", "port": 18080, "upstream": "http://upstream.test"}
    return {k: v for k, v in {**base, **fields}.items() if v is not None}


@pytest.mark.parametrize("routes", [
    {"name": "api", "port": 18080, "upstream": "http://upstream.test"},   # not a list
    "api",
    ["api"],                                                                 # a route not an object
    [_route(name=None)],
    [_route(upstream=None)],
    [_route(name="a b")],
    [_route(name="a/b")],
    [_route(name=".hidden")],
    [_route(name="-x")],
    [_route(containers="all")],
    [_route(upstream="ftp://upstream.test")],
    [_route(upstream="upstream.test")],
    [_route(upstream="/v1")],
    [_route(upstream="${UPX_UNSET_VARIABLE}")],
    [_route(upstream="${UPX_NOT_A_URL}/v1")],
    [_route(upstream="http:///v1")],
    [_route(port="eighty")],
    [_route(allowMethods=[])],
    [_route(allowPaths=[])],
], ids=lambda r: repr(r)[:60])
def test_upx_31_a_malformed_route_stops_the_run_before_its_container_starts(proxy_sb, upx, routes):
    """UPX-31: routes not a list, a route not an object, without a name or an upstream, a name of
    other characters or starting with '.' or '-', another `containers`, an upstream not an absolute
    http(s) URL once its ${VAR}s are expanded, a port not a number, an empty allowMethods or
    allowPaths: the run stops with an error message (before the container: the host stage fails)."""
    proxy_sb.config({"plugins": {"upstream-proxy": {"routes": routes}}})
    run = proxy_sb.plugin("upstream-proxy", UPX_NOT_A_URL="upstream.test")
    assert run.code != 0, f"the run went on with {routes!r}:\n{run.out}"
    assert "❌" in run.err, run.err


def test_upx_31_an_upstream_is_expanded_from_the_runs_environment(proxy_sb, upx, net):
    """UPX-31: an upstream of ${VAR}s is checked, and taken, once they are expanded from the run's
    environment."""
    run, [answer] = upx.serve(proxy_sb, upx.route(upstream="${UPX_UPSTREAM}"), asks=[{"target": "/v1"}],
                              UPX_UPSTREAM="http://upstream.test")
    run.ok()
    assert answer.status == 200 and [s.target for s in net.to("upstream.test")] == ["/v1"]


@pytest.mark.parametrize("auth", [
    {"credential": "k", "provider": "agents/claude/host/credentials.py"},
    {"provider": "agents/claude/host/credentials.py", "options": {"source": "login"}},
    {"credential": "k", "options": {}},
    {"credential": "k", "scope": "x"},
], ids=["provider", "provider-options", "options", "other-key"])
def test_sec_38_a_routes_auth_holds_a_credential_header_and_access_boundary_alone(proxy_sb, upx, auth):
    """SEC-38: a project's route whose auth holds another key than credential, header and
    accessBoundary (a provider among them) stops the run before the host proxy starts."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "sekrit"}})
    proxy_sb.config(upx.config(upx.route(auth=auth)))
    run = proxy_sb.plugin("upstream-proxy")
    assert run.code != 0 and "❌" in run.err
    assert upx.dirs(proxy_sb) == []  # no host proxy


# --- what the credential proxy reaches no more from its container (CPX-10) ------------------------------------------------

@pytest.mark.parametrize("upstream", ["http://127.0.0.1:9", "http://localhost:9/v1"])
def test_CPX_10_a_run_whose_route_leads_to_the_hosts_loopback_stops_before_its_container_with_the_remedy(run_sh, upstream):
    """CPX-10: a route of the project's whose upstream is a service on the host's loopback, which the credential proxy's container does not reach: the run stops with the route, the address and what to do: have that
    service listen on an address of Docker's bridge too, and name it as host.docker.internal; no container was made."""
    done, create = run_sh("claude", {"routes": [{"name": "local", "port": 18080, "upstream": upstream}]})
    said = done.stdout + done.stderr
    assert done.returncode == 1 and create is None, f"CPX-10: exit {done.returncode}, container {create is not None}:\n{said[-1500:]}"
    assert "local" in said and upstream.split("/")[2] in said and "host.docker.internal" in said and "bridge" in said, f"CPX-10: {said[-1500:]}"


def test_CPX_10_NET_09_a_route_to_a_service_of_the_host_by_its_name_is_served(run_sh):
    """CPX-10's other side, NET-09: the same service named as host.docker.internal: the run goes on to its container."""
    done, create = run_sh("claude", {"routes": [{"name": "local", "port": 18080, "upstream": "http://host.docker.internal:9"}]})
    assert done.returncode == 0 and create is not None, done.stderr[-1500:]
