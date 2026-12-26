"""upstream-proxy: what each container is handed (which route is at which port, variables), the loopback ports there, and the route
set the run has in the credential proxy (REQUIREMENTS.md › Plugins › upstream-proxy: UPX-03, UPX-05, UPX-06,
UPX-10, UPX-11, UPX-24, UPX-25; the credential proxy's CPX-01, CPX-07, CPX-08). In real containers: tests/acceptance/test_stack_tunnels.py."""
import urllib.request

import pytest

from acceptance.credproxy import Forwarding
from acceptance.services import BLOCKS, PORTS


def sibling_takes(stage) -> list:
    """What a sibling of the run (dev-server's demo) is handed of upstream-proxy's: spec lines."""
    return list(stage.spec.spec_of("upstream-proxy"))


def sibling_env(lines) -> dict:
    return dict(line.split(":", 1)[1].split("=", 1) for line in lines if line.startswith("env:"))


# --- the routes, and the loopback ports (UPX-03) -----------------------------------------------

def forwarding(stage, upx, who: str) -> Forwarding:
    """A container of the run, booted with the routes it was handed of the plugin's."""
    its = upx.handed(stage, who == "sibling") or {}
    return Forwarding(stage.env["HOME"], upx.run_of(stage), {"upstream-proxy": "".join(f"{port} {name} 1\n" for name, port in its.items())}, who)


def test_upx_03_each_route_is_served_to_each_container_it_is_for_and_bridged_to_its_port(proxy_sb, upx, net):
    """UPX-03, CPX-01, CPX-08: of three routes, one for both kinds of container and one for each: the sandbox and a container beside it are each
    handed which of theirs is at which port, no socket and no path of the host; and booted with that, each has a request to a route's loopback port
    answered by that route's upstream, over a tunnel with its own token."""
    # Of the test's own block, past its services': below those the kernel gives out, and in no other test's
    one, two = BLOCKS[-1].first + len(PORTS), BLOCKS[-1].first + len(PORTS) + 1
    got = {}

    def containers(stage):
        for who in ("container", "sibling"):
            got[who] = upx.handed(stage, who == "sibling")
            with forwarding(stage, upx, who).ok():
                for port in (one, two):
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/{who}-{port - one}", timeout=60) as resp:
                        assert resp.status == 200
    net.hosts["agent.test"] = net.hosts["demo.test"] = lambda seen: (200, {}, b"ok")
    run, _ = upx.serve(proxy_sb, upx.route(name="both", port=one), upx.route(name="mine", port=two, upstream="http://agent.test", containers="sandbox"),
                       upx.route(name="theirs", port=two, upstream="http://demo.test", containers="siblings"), during=containers)
    run.ok()
    assert run.mounts == [], f"UPX-03, SVC-12: a path of the host is mounted: {run.mounts}"
    assert got == {"container": {"both": one, "mine": two}, "sibling": {"both": one, "theirs": two}}, f"UPX-03: {got}"
    assert [s.target for s in net.to("upstream.test")] == ["/container-0", "/sibling-0"]
    assert [s.target for s in net.to("agent.test")] == ["/container-1"] and [s.target for s in net.to("demo.test")] == ["/sibling-1"]


# --- variables (UPX-05, UPX-06) ----------------------------------------------------------------

# --- variables, and which containers (UPX-05, UPX-06, UPX-10, UPX-11) ------------------------------

@pytest.mark.parametrize("containers", ["sandbox", "siblings", "both", None])
def test_upx_05_06_10_a_route_and_its_variables_are_handed_to_the_containers_its_containers_names(
        proxy_sb, upx, containers):
    """UPX-10: sandbox → the sandbox, siblings → the run's other containers, both (or not set) → both.
    UPX-05: containerEnv set in each container the route is for, each ${VAR} replaced by its value
    in the run's environment (empty where unset). UPX-06: each credentialEnv variable set to the
    placeholder proxied-on-the-host there."""
    extra = {"containers": containers} if containers else {}
    sibling, has, answers = [], {}, {}

    def during(stage):
        sibling.extend(sibling_takes(stage))
        for who in ("container", "sibling"):
            has[who] = upx.handed(stage, who == "sibling")
            answers[who] = upx.door(stage, who=who).ask()
            if "ok" in answers[who]:
                assert upx.ask(upx.door(stage, who=who), target="/v1").status == 200
    run, _ = upx.serve(proxy_sb, upx.route(containerEnv={"API_URL": "http://127.0.0.1:18080",
                                                           "DEPLOYMENT": "${UPX_DEPLOYMENT}-x",
                                                           "UNSET": "a${UPX_NOT_SET}b", "BOTH": "${UPX_DEPLOYMENT}${UPX_DEPLOYMENT}"},
                                           credentialEnv=["OPENAI_API_KEY", "OTHER_KEY"], **extra),
                       during=during, UPX_DEPLOYMENT="gpt")
    run.ok()
    for_sandbox, for_siblings = containers in ("sandbox", "both", None), containers in ("siblings", "both", None)
    for who, for_it in (("container", for_sandbox), ("sibling", for_siblings)):
        assert has[who] == ({"api": 18080} if for_it else None), f"UPX-10: {who} is handed {has[who]}"
        assert ("ok" in answers[who]) == for_it and (for_it or answers[who]["error"]["kind"] == "not_found"), f"UPX-10, CPX-07: {who}: {answers[who]}"
    expected = {"API_URL": "http://127.0.0.1:18080", "DEPLOYMENT": "gpt-x", "UNSET": "ab", "BOTH": "gptgpt",
                "OPENAI_API_KEY": "proxied-on-the-host", "OTHER_KEY": "proxied-on-the-host"}
    assert run.env == (expected if for_sandbox else {})
    assert sibling_env(sibling) == (expected if for_siblings else {})


def test_upx_11_the_sandbox_and_the_siblings_each_have_their_own_routes(proxy_sb, upx, net):
    """UPX-11, SEC-16: a route set each, holding their routes alone, and their routes'
    containerEnv and credentialEnv alone, so that two routes, one for each side, share a port and a
    variable; neither has a tunnel to the other's."""
    net.hosts["agent.test"] = net.hosts["demo.test"] = lambda seen: (200, {}, b"ok")
    seen = {}

    def during(stage):
        lines = sibling_takes(stage)
        seen["lines"] = lines
        seen["sandbox"], seen["siblings"] = upx.handed(stage), upx.handed(stage, siblings=True)
        upx.ask(upx.door(stage, "llm"), target="/from-sandbox")
        upx.ask(upx.door(stage, "llm-demo", "sibling"), target="/from-demo")
        seen["refused"] = [upx.door(stage, "llm-demo").ask(), upx.door(stage, "llm", "sibling").ask()]
    run, _ = upx.serve(proxy_sb,
                       upx.route(name="shared", port=18081, containerEnv={"S": "1"}),
                       upx.route(name="llm", port=18080, upstream="http://agent.test", containers="sandbox",
                                 containerEnv={"API_URL": "for-the-agent"}, credentialEnv=["API_KEY"]),
                       upx.route(name="llm-demo", port=18080, upstream="http://demo.test", containers="siblings",
                                 containerEnv={"API_URL": "for-the-demo"}, credentialEnv=["API_KEY"]),
                       during=during)
    run.ok()
    assert seen["sandbox"] == {"shared": 18081, "llm": 18080}
    assert seen["siblings"] == {"shared": 18081, "llm-demo": 18080}
    assert [r.get("error", {}).get("kind") for r in seen["refused"]] == ["not_found"] * 2, f"SEC-16, CPX-07: {seen['refused']}"
    assert run.env == {"S": "1", "API_URL": "for-the-agent", "API_KEY": "proxied-on-the-host"}
    assert sibling_env(seen["lines"]) == {"S": "1", "API_URL": "for-the-demo", "API_KEY": "proxied-on-the-host"}
    assert [s.target for s in net.to("agent.test")] == ["/from-sandbox"]
    assert [s.target for s in net.to("demo.test")] == ["/from-demo"]


# --- a route set of the run's own in the one credential proxy (UPX-24, UPX-25, CPX-01) ------------

def test_upx_24_cpx_01_a_runs_routes_are_a_route_set_of_its_own_served_until_the_run_ends(proxy_sb, upx, net):
    """UPX-24, CPX-01: the run's routes are served by the one credential proxy, as a route set of the
    run's own, and no host proxy of the run's own is started (nothing of the run's in TMPDIR). While the run goes
    its route set is served, to its own containers alone: another run's has no tunnel to it (SEC-15); once it ended (closed), it is no longer served."""
    doors = []

    def during(stage):
        doors.append(upx.door(stage))
        assert "ok" in doors[0].ask()
    first, answers = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/during"}], during=during)
    first.ok()
    assert answers[0].status == 200
    assert upx.dirs(proxy_sb) == [], f"UPX-24: a host proxy of the run's own: {upx.dirs(proxy_sb)}"
    said = doors[0].ask()
    assert said.get("error", {}).get("kind") in ("refused", "not_found"), f"CPX-01: served though its run is over: {said}"


@pytest.mark.parametrize("differs", [None, "routes", "REPO_URL"])
def test_upx_24_a_later_run_has_the_routes_it_serves_and_none_of_the_run_before(proxy_sb, upx, net, differs):
    """UPX-24: a run of the project after another, with the same routes and the same REPO_URL (or other ones): what is served it is what it asked for. Two that go on at once, each with its own: src/services/tests/acceptance/test_tunnels.py's SEC-15."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "x"}})
    upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), upx.route(name="before", port=18081), REPO_URL="https://git.example/a.git")[0].ok()
    route, env = upx.route(auth={"credential": "k"}), {"REPO_URL": "https://git.example/a.git"}
    if differs == "routes":
        route["allowMethods"] = ["GET"]
    elif differs == "REPO_URL":
        env["REPO_URL"] = "https://git.example/b.git"
    answers = []

    def during(stage):
        answers.append([upx.ask(upx.door(stage), method, "/v1").status for method in ("GET", "DELETE")])
        answers.append(upx.door(stage, "before").ask())
    later, _ = upx.serve(proxy_sb, route, during=during, **env)
    later.ok()
    assert answers[0] == [200, 403 if differs == "routes" else 200], f"UPX-24: {answers}"
    assert answers[1].get("error", {}).get("kind") == "not_found", f"UPX-24: a route of the run before is served: {answers[1]}"


def test_upx_25_the_upstream_is_expanded_from_the_environment_of_the_run_that_serves_it(proxy_sb, upx, net):
    """UPX-25 (CPX-02): the upstream's ${VAR}s expand from the environment of each run at its serve: a later run
    with the variable changed reaches its own upstream. Of two at once: src/services/tests/acceptance/test_credproxy.py."""
    net.hosts["other.test"] = lambda seen: (200, {}, b"other")
    route = upx.route(upstream="${UPX_UPSTREAM}")
    upx.serve(proxy_sb, route, asks=[{"target": "/first"}], UPX_UPSTREAM="http://upstream.test")[0].ok()
    upx.serve(proxy_sb, route, asks=[{"target": "/second"}], UPX_UPSTREAM="http://other.test")[0].ok()
    assert [s.target for s in net.to("upstream.test")] == ["/first"]
    assert [s.target for s in net.to("other.test")] == ["/second"], "UPX-25: the later run's variable was not taken"
