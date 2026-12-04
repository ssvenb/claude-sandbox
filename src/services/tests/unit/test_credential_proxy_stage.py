"""src/services/credproxy/host/credential-proxy.sh: credential_proxy_serve, the core credential proxy any agent's
or plugin's host stage declares routes with. upstream-proxy's tests (plugins/upstream-proxy) cover
what a plugin's routes get; these, what is the core's own."""
import glob
import json
import os
import signal

import pytest


@pytest.fixture
def proxy_sb(sb, short_tmp):
    sb.env["TMPDIR"] = str(short_tmp)
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def dirs(sb):
    return sorted(glob.glob(f"{sb.env['TMPDIR']}/credential-proxy-{os.getuid()}-*"))


def serve(instance, routes):
    return f"credential_proxy_serve {instance} '{json.dumps(routes)}'"


ROUTE = {"name": "api", "port": 18080, "upstream": "http://127.0.0.1:9", "containers": "sandbox"}


def test_an_agents_routes_reach_the_sandbox_with_placeholders_for_their_credentials(proxy_sb):
    run = proxy_sb.bash(serve("claude", [{**ROUTE, "containerEnv": {"BASE": "http://127.0.0.1:18080"},
                                          "credentialEnv": ["TOKEN"]}]) + "\necho \"dir=$CREDENTIAL_PROXY_DIR\"").ok()
    [proxy_dir] = dirs(proxy_sb)
    assert f"dir={proxy_dir}" in run.out and "🔒 claude: api (sandbox) proxied from the host" in run.out
    assert run.mounts == [f"{proxy_dir}/sockets/sandbox:/run/credential-proxy/claude:ro"]
    assert run.env == {"BASE": "http://127.0.0.1:18080", "TOKEN": "proxied-on-the-host"}
    assert os.listdir(proxy_dir) == ["lock"]  # the stage's exit stopped it


def test_an_agents_routes_reach_no_other_container(proxy_sb):
    """Siblings take a plugin's routes through sibling_pass; an agent's host stage has none."""
    for containers in ("both", "siblings", None):
        route = {**ROUTE, "containers": containers} if containers else {k: v for k, v in ROUTE.items() if k != "containers"}
        proxy_sb.bash(serve("claude", [route])).dies("only a plugin's routes reach the run's other containers")
    assert dirs(proxy_sb) == []


@pytest.mark.parametrize("instance, routes, message", [
    ("Claude", [ROUTE], "is not a credential proxy's name"),
    ("../x", [ROUTE], "is not a credential proxy's name"),
    ("claude", [], "takes a non-empty JSON array of routes"),
    ("claude", {"name": "api"}, "takes a non-empty JSON array of routes"),
])
def test_what_is_not_a_proxy_is_refused(proxy_sb, instance, routes, message):
    proxy_sb.bash(serve(instance, routes)).dies(message)
    assert dirs(proxy_sb) == []


def test_two_proxies_of_one_stage_are_each_their_own(proxy_sb):
    """upstream-proxy's and the agent's: a directory, a socket mount and a process each, neither
    swept by the other, both stopped once the run is."""
    other = {**ROUTE, "name": "anthropic", "port": 18081}
    run = proxy_sb.bash(serve("claude", [ROUTE]) + "\n" + serve("upstream-proxy", [other]) + "\n"
                        'for d in "$TMPDIR"/credential-proxy-*; do kill -0 "$(cat "$d/proxy.pid")" && echo alive; done').ok()
    assert run.out.count("alive") == 2
    assert sorted(m.split(":")[1] for m in run.mounts) == ["/run/credential-proxy/claude", "/run/credential-proxy/upstream-proxy"]
    assert [os.listdir(d) for d in dirs(proxy_sb)] == [["lock"], ["lock"]]


def test_a_proxy_that_cannot_start_says_why(proxy_sb):
    proxy_sb.bash(serve("claude", [{**ROUTE, "auth": {"provider": "/etc/passwd"}}])) \
        .dies("claude: the proxy exited during startup")
