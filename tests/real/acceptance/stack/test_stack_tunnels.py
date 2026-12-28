"""Tunnels to the credential proxy, and the networks and tokens of the containers beside the agent's, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for step 3 of part 4.4 of stage 4:
REQUIREMENTS.md › The runs' networks: NET-03, NET-06, NET-07; › The sandbox service: SBX-36; › The credential proxy: CPX-07, CPX-08; › Plugins › upstream-proxy: UPX-02, UPX-03, UPX-11; SECURITY.md: SVC-12, SVC-13, SEC-15, SEC-16.

Two runs are up for the whole file, each with a demo, which is the container beside the agent's: one whose project has the plugin upstream-proxy with a route for each kind of container and one for both, and one whose project has no routes. Both containers are of a small image that has the container side of the
sandbox's code as the Dockerfile puts it there, and boots by the credential proxy's `credential_proxy_forward`, as the real ones do (tests/e2e/acceptance/test_route_ports.py boots those). The routes lead to a server on the test's own host, by the name NET-09 gives it."""
import base64
import json
import re
import shlex

import pytest

from support.harness import REPO

from acceptance import stack_host
from real.acceptance.stack import stack_runs
from acceptance.services import ADDRESSES, PORTS, addresses
from acceptance.stack_host import HOME, NAME, STATE, Up, answering, kept
from real.acceptance.stack.stack_runs import Runs, container, ended, inside, lay_out, mounted, names, networks, secret_of, token_of
from real.acceptance.stack.test_stack_agents import ASKS, SECRET
from real.acceptance.stack.test_stack_runs import REACHES, everywhere, members

ROLE, ROUTED, PLAIN = "coder", "routed", "plain"
OWN, SHARED = 18080, 18081  # the routes' ports: the first is another route in each kind of container (UPX-11)
UPSTREAM = 9777
AT = "/run/credential-proxy/upstream-proxy"
ROUTES = {"agents": ("sandbox", OWN), "demos": ("siblings", OWN), "both": ("both", SHARED)}
SERVER = """import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        body = json.dumps({"path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass
ThreadingHTTPServer(("0.0.0.0", %d), Upstream).serve_forever()
""" % UPSTREAM
BOOT = """#!/bin/sh
set -e
. /usr/local/lib/sandbox/services/credproxy/container/credential-proxy.sh
credential_proxy_forward
exec python3 -u -c "import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: sys.exit(0)); print('it runs'); [time.sleep(3600) for _ in iter(int, 1)]"
"""
ASK = """import http.client, json, socket, sys
said = {}
for port in map(int, sys.argv[2:]):
    c = http.client.HTTPConnection(sys.argv[1] or socket.gethostbyname(socket.gethostname()), port, timeout=60)
    try:
        c.request("GET", "/asked")
        said[port] = json.loads(c.getresponse().read())["path"]
    except (OSError, http.client.HTTPException) as e:
        said[port] = type(e).__name__
print(json.dumps(said))"""


def recipe() -> str:
    """The image: Python, and the container side of the sandbox's code where, and as, the checkout's own Dockerfile copies it."""
    copies = re.findall(r"^COPY src/(?:[^\n]*\\\n)*[^\n]*$", (REPO / "Dockerfile").read_text(), re.M)
    assert any("credproxy/container" in c for c in copies), "the check itself: the Dockerfile copies the credential proxy's container side no more by a line of its own"
    boot = f"mkdir -p /opt/plugins/dev-server/bin && echo {base64.b64encode(BOOT.encode()).decode()} | base64 -d >/boot && chmod 755 /boot && cp /boot /opt/plugins/dev-server/bin/demo-server"
    return "\n".join(["FROM python:3.13-alpine", *copies, "RUN chmod -R a+rX /usr/local/lib/sandbox && chmod a+x /usr/local/lib/sandbox/services/credproxy/container/*.py", f"RUN {boot}", 'ENTRYPOINT ["/boot"]', ""])


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        h.sh(f"cat >{shlex.quote(h.checkout)}/Dockerfile", user=NAME, input=recipe())
        h.committed("an image with the container side of the sandbox's code")
        h.sh(f"cat >{HOME}/.config/claude-sandbox/roles.json", user=NAME, input=json.dumps({ROLE: {"demo": True}}))
        demo = {"dev-server": {"enabled": True, "command": "serve", "port": 5173}}
        stack_runs.project(h, PLAIN, demo)
        stack_runs.project(h, ROUTED, {**demo, "upstream-proxy": {"routes": [
            {"name": name, "port": port, "containers": containers, "upstream": f"http://host.docker.internal:{UPSTREAM}/{name}"} for name, (containers, port) in ROUTES.items()]}})
        h.sh("cat >/root/upstream.py", input=SERVER)
        h.sh("systemd-run --quiet --unit cs-test-upstream python3 -I /root/upstream.py")
        h.installed = h.install()
        h.runs, h.up = Runs(h), {}
        yield h
    finally:
        h.close()


def demo_of(s) -> str:
    return f"sandbox-demo-{s.run}"


def with_demo(host, s):
    """The session, its agent's container and the demo's running."""
    s.up()
    runs = lambda: demo_of(s) in names(host) and container(host, demo_of(s))["State"]["Running"]  # noqa: E731
    assert host.until(runs, 120), f"DEV-74: no demo's container runs: {names(host)}\n{s.said()[-2500:]}"
    return s


@pytest.fixture
def run(host):
    """`run(project)`: the file's run of that project, up with its demo; its first use brings it up."""
    stack = Up(host)

    def go(project: str):
        assert stack.installed.status == 0
        if project not in host.up:
            host.up[project] = with_demo(host, host.runs.start(role=ROLE, project=project))
        s = host.up[project]
        assert s.get()["exit"] is None, f"the run of {project} is over: {s.said()[-2500:]}"
        return s
    return go


def nets(host, name: str) -> tuple[list, list]:
    """The container's isolated networks, and those that lead out."""
    on = json.loads(host.docker("network", "inspect", *container(host, name)["NetworkSettings"]["Networks"]))
    return [n for n in on if n["Internal"]], [n for n in on if not n["Internal"]]


def own_of(host, s) -> str:
    """The demo's own network (NET-03), by its name."""
    own, _ = nets(host, demo_of(s))
    assert len(own) == 1, f"NET-03: the demo's container, which takes routes, is on {len(own)} isolated networks, not on one of its own with the credential proxy"
    return own[0]["Name"]


def answers(host, name: str, *ports, at: str = "127.0.0.1") -> dict:
    """What is answered at the ports in the container, {port: the path the upstream was asked, or what went wrong}; `at` "": at the container's own address."""
    return {int(p): v for p, v in inside(host, name, ASK, at, *ports).items()}



def has_routes(host, s) -> dict:
    """What is wrong with the routes in the run's two containers: {} where each has its own."""
    wanted = {name: {OWN: f"/{its}/asked", SHARED: "/both/asked"} for name, its in ((s.agent, "agents"), (demo_of(s), "demos"))}
    found = {name: answers(host, name, OWN, SHARED) for name in wanted}
    return {name: found[name] for name in wanted if found[name] != wanted[name]}


# --- NET-03: the network ------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_03_NET_04_a_container_beside_the_sandbox_that_takes_routes_is_on_a_network_of_its_own_with_the_credential_proxy_alone(host, run):
    """NET-03, NET-04, POLL-24: the demo of the run with routes is on two networks: its way out, where it is alone, and one of its own, isolated, this session's by its label, whose only other member is the credential proxy's container; the agent's container is on neither. From inside it the credential proxy answers under its name
    at its manifest's port, and no other service has a name there."""
    s = run(ROUTED)
    own, out = nets(host, demo_of(s))
    assert len(own) == len(out) == 1, f"NET-03: the demo's container is on {[n['Name'] for n in own + out]}"
    assert members(host, own[0]["Name"]) == {demo_of(s), "claude-sandbox-credproxy-1"}, f"NET-03: on it are {members(host, own[0]['Name'])}"
    assert members(host, out[0]["Name"]) == {demo_of(s)}, f"NET-04: on its way out are {members(host, out[0]['Name'])}"
    assert own[0]["Labels"].get("claude-sandbox.session") == s.id and "isolated" in own[0]["Options"].values(), f"NET-03, NET-07: {own[0]['Labels']}, {own[0]['Options']}"
    assert not {n["Name"] for n in own + out} & set(container(host, s.agent)["NetworkSettings"]["Networks"]), "NET-03: the agent's container is on it"
    said = inside(host, demo_of(s), REACHES, *(f"{n}:{p}" for n, p in PORTS.items()))
    assert {n.partition(":")[0] for n, v in said.items() if v is True} == {"credproxy"}, f"NET-03: from the demo's container: {said}"


def test_NET_03_SBX_36_UPX_02_a_container_beside_the_sandbox_without_routes_has_no_such_network_no_token_and_no_address(host, run):
    """NET-03 (the credential proxy "where the container takes routes"), SBX-36, UPX-02: the demo of the run without routes is on its way out and on the one network on which the web UI reaches it, of which the credential proxy is no member; it has nothing at /run/claude-sandbox, no service's address and no token anywhere; neither it nor the run's agent's container has the plugin's routes' file or anything at a port of theirs."""
    s = run(PLAIN)
    own, out = nets(host, demo_of(s))
    assert len(own) == len(out) == 1 and {m["Name"] for m in own[0]["Containers"].values()} <= {demo_of(s), "claude-sandbox-web-1"}, f"NET-03: {[(n['Name'], [m['Name'] for m in n['Containers'].values()]) for n in own + out]}"
    c = container(host, demo_of(s))
    assert SECRET not in {m["Destination"] for m in c["Mounts"]} and not [e for e in c["Config"]["Env"] if e.startswith(ADDRESSES)], f"SBX-36: {c['Mounts']}"
    assert token_of(everywhere(host, demo_of(s))) == []
    for name in (demo_of(s), s.agent):
        assert not [m for m in container(host, name)["Mounts"] if m["Destination"].startswith(AT)], f"UPX-02: {name}"
        assert set(answers(host, name, OWN, SHARED).values()) == {"ConnectionRefusedError"}, f"UPX-02: {name}"


# --- SBX-36, SVC-13, SEC-16: what each is handed -----------------------------------------------------------------------------------------------------------------------------------------------

def test_SBX_36_SVC_13_SEC_16_each_container_has_its_own_token_and_the_credential_proxys_address(host, run):
    """SBX-36, SVC-13, SVC-71, SEC-16: at /run/claude-sandbox of the demo's container, read-only, is the token of `sibling@<run>`, this run's, and nothing else; CLAUDE_SANDBOX_SERVICES names the credential proxy alone. In no file and no process of it is another caller's token, `container@<run>`'s among them; and in
    the agent's container none but that one: not the demo's, by which it had its routes. No container's definition has either."""
    s = run(ROUTED)
    c, of = container(host, demo_of(s)), container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    [mount] = [m for m in c["Mounts"] if m["Destination"] == SECRET] or [None]
    assert mount and not mount["RW"], f"SBX-36: at {SECRET}: {mount}"
    secret = secret_of(host, demo_of(s))
    assert set(secret) == {"token"} and token_of(secret["token"]) == [f"sibling@{of}"], f"SBX-36: {sorted(secret)}, of {token_of(json.dumps(secret))}"
    env = dict(e.split("=", 1) for e in c["Config"]["Env"])
    assert addresses(env.get(ADDRESSES, "")) == {"credproxy": ("credproxy", PORTS["credproxy"])}, f"SBX-36, SVC-71: {env.get(ADDRESSES)}"
    has = {name: set(token_of(everywhere(host, name))) for name in (demo_of(s), s.agent)}
    assert has == {demo_of(s): {f"sibling@{of}"}, s.agent: {f"container@{of}"}}, f"SVC-13, SEC-16: {has}"
    for name in has:
        assert not token_of(json.dumps(container(host, name))), f"SBX-36: a token is in the definition of {name}"


def test_SVC_12_SVC_13_UPX_03_of_the_routes_a_container_has_a_file_and_no_socket_and_nothing_of_the_proxys(host, run):
    """UPX-03, SVC-12, SVC-13 (ARCHITECTURE.md, The steps of part 4.4: what the containers find): in each container /run/credential-proxy/upstream-proxy holds the file `routes` alone, read-only, a line `<port> <route> <brief>` for each of its own routes; below /run/credential-proxy, where the agent's own set is too, is no socket, and
    nothing of the credential proxy's directory is mounted in any container of the run."""
    s = run(ROUTED)
    look = """import json, os, stat
found = {os.path.join(at, f): os.lstat(os.path.join(at, f)).st_mode for at, _, files in os.walk("/run/credential-proxy") for f in files}
print(json.dumps({"files": {f: open(f).read() for f, m in found.items() if stat.S_ISREG(m)}, "others": [f for f, m in found.items() if not stat.S_ISREG(m) or not f.endswith("/routes")]}))"""
    for name, its in ((s.agent, "agents"), (demo_of(s), "demos")):
        said = inside(host, name, look)
        assert f"{AT}/routes" in said["files"] and said["others"] == [], f"UPX-03, SVC-12: {name}: {said}"
        assert [line.split()[:2] for line in said["files"][f"{AT}/routes"].splitlines()] == [[str(OWN), its], [str(SHARED), "both"]], f"UPX-11: {name}"
    for name in (s.agent, demo_of(s), s.own, s.executor):
        has, writable = mounted(host, name), {m["Destination"] for m in container(host, name)["Mounts"] if m["RW"]}
        wrong = {at: source for at, source in has.items() if source.startswith(f"{STATE}/credproxy") or at in writable and "credential-proxy" in at}
        assert has and not wrong, f"SVC-13: {name}: {wrong} of {has}"


# --- CPX-08, CPX-07: the routes -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_CPX_08_UPX_03_UPX_11_each_container_has_its_routes_at_their_loopback_ports_alone(host, run):
    """CPX-08, UPX-03, UPX-11, NET-09: a request to 127.0.0.1 at the port that a route for the agent and one for its siblings share is answered by the one route's upstream in the agent's container and by the other's in the demo's; at the third route's port by its own, in both. At the container's own address nothing listens there."""
    s = run(ROUTED)
    assert host.until(lambda: not has_routes(host, s), 60, 1), f"CPX-08: {has_routes(host, s)}"
    for name in (s.agent, demo_of(s)):
        assert set(answers(host, name, OWN, SHARED, at="").values()) == {"ConnectionRefusedError"}, f"CPX-08: {name}: a route's port listens at another address than loopback's"


def test_CPX_07_SEC_16_SVC_26_from_inside_neither_container_has_a_tunnel_to_the_others_routes(host, run):
    """CPX-07, SEC-16, SVC-26, UPX-10: asked from inside with what each was handed, past the sandbox's own programs: the agent's container has a tunnel to its route and is refused the demo's, and the demo's the other way round, with the kind `not_found`, naming the route; the demo may call neither `serve` nor `stop`."""
    s = run(ROUTED)
    asks = [["credproxy", "tunnel", {"name": "upstream-proxy", "route": name}] for name in ROUTES] + [["credproxy", "serve", {"name": "x", "routes": [], "env": {}}], ["credproxy", "stop", {"name": "upstream-proxy"}]]
    for name, own, others, who in ((s.agent, "agents", "demos", "container"), (demo_of(s), "demos", "agents", "sibling")):
        said = inside(host, name, ASKS, json.dumps(asks))
        assert all(isinstance(one, dict) for one in said), f"SBX-36: from {name}: {said}"
        by = {**{ask[2]["route"]: one["answer"] for ask, one in zip(asks, said) if ask[1] == "tunnel"}, "serve": said[-2]["answer"], "stop": said[-1]["answer"]}
        assert "ok" in by[own] and "ok" in by["both"], f"CPX-07: {name}: {by}"
        assert by[others].get("error", {}).get("kind") == "not_found" and others in by[others]["error"]["message"], f"SEC-16, CPX-07: {name}: {by[others]}"
        for op in ("serve", "stop"):
            error = by[op].get("error") or {}
            assert error.get("kind") == "refused" and f"{who}@{s.run}" in error["message"], f"SVC-26: {name}: {by[op]}"
    assert not has_routes(host, s), "the route set was stopped"


# --- NET-06: a service that was made anew ----------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("which", ["credproxy", "sandbox", "every service"])
def test_NET_06_SVC_38_a_service_made_anew_is_on_the_demos_network_again_and_the_ports_go_on(host, run, which):
    """NET-06, NET-03, CPX-08, SVC-38: the container of the credential proxy, of the sandbox service or of every service is made anew: the credential proxy, and no other, is on the demo's own network again; the agent's and the demo's containers are those of before; and the routes' loopback ports in both answer
    as they did, with nothing started anew in them. The run without routes gets no such network by it."""
    s, plain = run(ROUTED), run(PLAIN)
    own, both = own_of(host, s), {demo_of(s), "claude-sandbox-credproxy-1"}
    assert members(host, own) == both and host.until(lambda: not has_routes(host, s), 60, 1), "the check itself: the routes are not there before"
    before = [container(host, name) for name in (s.agent, demo_of(s), demo_of(plain))]
    ids = host.ids()
    if which == "every service":
        host.docker("rm", "--force", *ids.values())
        assert "result" in host.ask("stack.up")
    else:
        assert "result" in host.ask("stack.restart", container=which)
    answering(host)
    now = host.ids()
    assert all(now[n] != ids[n] for n in ([which] if which in ids else ids)), "the check itself: the container is the one of before"
    assert host.until(lambda: members(host, own) == both, 60, 1), f"NET-06: after {which} was made anew there are on the demo's network {members(host, own)}"
    assert host.until(lambda: not has_routes(host, s), 90, 1), f"CPX-08: after {which} was made anew: {has_routes(host, s)}"
    after = [container(host, name) for name in (s.agent, demo_of(s), demo_of(plain))]
    assert [(c["Id"], c["State"]["StartedAt"]) for c in after] == [(c["Id"], c["State"]["StartedAt"]) for c in before], "SVC-38: a container of the run is another"
    assert set(after[2]["NetworkSettings"]["Networks"]) == set(before[2]["NetworkSettings"]["Networks"]), "NET-03"


# --- NET-07, SBX-33 ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_07_SBX_33_CPX_01_of_a_run_that_is_over_no_network_no_token_and_no_route_is_left(host, run):
    """NET-07, SBX-33, CPX-01: a second run of the project with routes, which has the same routes as the first beside it, is stopped: its demo's own network is gone, though the credential proxy was on it, with the rest of the session's; neither container's token lies anywhere in the services' state; the first run's
    routes answer on."""
    first = run(ROUTED)
    s = with_demo(host, host.runs.start(role=ROLE, project=ROUTED))
    assert host.until(lambda: not has_routes(host, s), 60, 1), f"CPX-08: {has_routes(host, s)}"
    own = own_of(host, s)
    assert own != own_of(host, first), "NET-03: two runs' demos share a network"
    tokens = [secret_of(host, name)["token"].strip() for name in (s.agent, demo_of(s))]
    for token in tokens:
        assert host.run(f"grep -rqs {token} {kept(STATE)}").status == 0, "the check itself: the token is not found while the run is up"
    s.stop()
    s.over()
    assert host.until(lambda: not ended(host, s) and own not in {n["Name"] for n in networks(host)}, 60), f"NET-07: there is left {ended(host, s)}"
    assert host.until(lambda: demo_of(s) not in names(host), 60), "SBX-14: the demo's container is there still"
    for token in tokens:
        assert host.run(f"grep -rls {token} {kept(STATE)}").status != 0, "SBX-33: a token of a run that is over lies in the services' state"
    answering(host)
    assert not has_routes(host, first), f"NET-07: another run's routes went: {has_routes(host, first)}"
