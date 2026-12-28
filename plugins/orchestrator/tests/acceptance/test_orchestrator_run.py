"""REQUIREMENTS.md › Plugins › orchestrator › Orchestrator runs and › Delegation service: a project
group's run with the orchestrator plugin (`--group test`, as the session daemon starts a run, with
`docker` stood in for: tests/stubs/fake_docker.py), the user's delegation service and orchestrator
driver running (as the container of each starts it, in the run's HOME: ORC-58, ORC-59, ORC-76) or not; what the run's container is handed
(SBX-36) and what the service answers it (ORC-216); the agent's stage, which registers its MCP server; and that one's word on a service that is away. The network
it reaches the service over (NET-02) needs real containers: tests/real/acceptance/stack/test_stack_agents.py."""
import json
import re
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO, FakeDocker
from acceptance import on_its_own
from acceptance.checkout import BASE, TOK
from acceptance.entered import of_the_project
from acceptance.services import (ADDRESSES, PORTS, StandIn, addresses, agents_creates, host_environment, manifest, needs_services, prepare, settings_of,
                                 shown, where_to_look)

from acceptance.delegation_service import DRIVER_UNIT, Container, Delegating, needs_split

from interfaces.driver.host import runs



def orchestrator(**settings):
    """The run's role orchestrates the group (ORC-222: its `orchestrates`, a setting of the sandbox's
    own) and has the orchestrator plugin enabled for it (ORC-02)."""
    return {**BASE, "orchestrates": True, "plugins": {"orchestrator": {"enabled": True, **settings}}}


def plugin_only(**settings):
    """The orchestrator plugin enabled for the run's role, which does not orchestrate the group (ORC-223)."""
    return {**BASE, "plugins": {"orchestrator": {"enabled": True, **settings}}}


def orchestrates_only():
    """The run's role orchestrates the group, the orchestrator plugin not enabled for it (ORC-224)."""
    return {**BASE, "orchestrates": True}


@pytest.fixture
def run_sh(sb, short_tmp, credentials_service):
    needs_services()
    on_its_own.a_checkout(sb, "plugins/orchestrator", credentials_service)
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps(TOK))
    auth.chmod(0o600)

    def run(*args, config, **env):
        sb.config(config)
        done = subprocess.run([*runs.command(), *of_the_project(args)], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=90, check=False)
        done.created = agents_creates(FakeDocker(sb.tmp / "fake-docker").calls())
        return done
    return run


DELEGATION_SERVICE = "delegation"
DELEGATION = ".local/state/claude-sandbox/delegation"  # ORC-59: the delegation service's directory in HOME
SECRET = "/run/claude-sandbox"  # SBX-36


@pytest.fixture
def service(sb):
    """The user's delegation service and orchestrator driver, each as its container starts it
    (ORC-58, ORC-76) in the run's HOME, with the environment file and service key install.sh leaves
    there (acceptance/delegation_service.py's Delegating); `.root` the service's directory (ORC-59)."""
    host_environment(sb.home, {"PATH": sb.env["PATH"]})  # the stand-in docker first on it: the services go by their own (RTM-02)
    both = Delegating(sb.home, {**os.environ, "HOME": str(sb.home), "XDG_STATE_HOME": str(sb.tmp / "state")}, begin=False)
    both.root = sb.home / DELEGATION
    both.start()
    yield both
    both.stop()


@pytest.mark.parametrize("settings", [{"maxSessions": 0}, {"maxSessions": -2}, {"maxSessions": 1.5}, {"maxSessions": "many"},
                                      {"roles": "coder"}, {"roles": {"coder": True}}],
                         ids=["max-0", "max-negative", "max-fraction", "max-text", "roles-text", "roles-object"])
def test_ORC_160_bad_limits_stop_the_run_before_its_container(run_sh, service, settings):
    """ORC-160: maxSessions no whole number from 1 on, or roles no list: an error message, the run
    stopped before its container starts."""
    done = run_sh("--group", "test", config=orchestrator(**settings))
    assert done.returncode != 0
    assert done.stderr.strip()
    assert done.created == []


def test_ORC_63_SVC_08_without_the_service_the_run_stops_naming_it_and_where_to_look(run_sh):
    """ORC-63: the service does not answer: the error message of SVC-08, naming the service and the two commands that say more of it, before the
    container starts."""
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode != 0
    assert "delegation service" in done.stderr and all(c in done.stderr for c in where_to_look("delegation")), f"ORC-63, SVC-08:\n{done.stderr}"
    assert done.created == []


@pytest.fixture
def alone(sb):
    """The delegation service alone, the orchestrator driver not started (`.orchestrator.start()` does)."""
    host_environment(sb.home, {"PATH": sb.env["PATH"]})  # the stand-in docker first on it: the services go by their own (RTM-02)
    both = Delegating(sb.home, {**os.environ, "HOME": str(sb.home)}, begin=False)
    both.service.start()
    yield both
    both.stop()


def test_ORC_296_without_a_driver_the_run_stops_after_10_s_naming_where_its_lines_are_and_install_sh(run_sh, request):
    """ORC-296: the delegation service answers, but no orchestrator driver is connected to it within 10 s
    after the run asks it to take its requests: an error naming
    `sudo journalctl -t claude-sandbox-orchestrator` and `./install.sh`, before the container starts."""
    needs_split()
    request.getfixturevalue("alone")
    began = time.monotonic()
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode != 0
    assert DRIVER_UNIT in done.stderr and "./install.sh" in done.stderr, f"ORC-296:\n{done.stderr}"
    assert done.created == []
    assert time.monotonic() - began >= 9, "ORC-296: the run did not wait for a driver to connect"


def test_ORC_296_a_driver_that_connects_within_10_s_lets_the_run_go_on(run_sh, request):
    """ORC-296: the driver started some seconds after the run (its container still coming up): the run goes on,
    its container started."""
    needs_split()
    both = request.getfixturevalue("alone")
    late = threading.Timer(4, both.orchestrator.start)
    late.start()
    try:
        done = run_sh("--group", "test", config=orchestrator())
    finally:
        late.join()
    assert done.returncode == 0, f"ORC-296:\n{done.stderr}"
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"


@pytest.mark.parametrize("holds", ["none", "wrong", "another"])
def test_ORC_87_SEC_98_what_is_not_the_users_delegation_service_stops_the_run_and_is_sent_nothing(run_sh, sb, holds):
    """ORC-87, SEC-98 (SECURITY.md): what answers at the delegation service's address answers in plain JSON, or does the handshake
    with a key of its own or another service's: the run stops with an error message that names the service and its
    address and says that what answers there is not the user's service, before its container starts, having sent it
    nothing of a request."""
    host_environment(sb.home, {"PATH": sb.env["PATH"]})  # the stand-in docker first on it: the services go by their own (RTM-02)
    sb.env["OF_THE_RUN"] = "a-secret-of-the-runs-environment"
    with StandIn(sb.home, DELEGATION_SERVICE, {"open_run": {"args": {}, "stream": False, "callers": ["driver"]}}, holds=holds) as theirs:
        done = run_sh("--group", "test", config=orchestrator())
        assert theirs.tries, "the run never asked the delegation service"
        assert theirs.heard == [], f"SEC-98: sent {theirs.heard}"
    assert done.returncode != 0 and done.created == [], f"ORC-87: the run went on:\n{done.stderr}"
    assert shown(theirs.address) in done.stderr and "delegation" in done.stderr, f"SEC-98: {done.stderr}"
    assert re.search(r"not (the user's|your)", done.stderr), f"SEC-98: not said that it is not the user's service:\n{done.stderr}"


# What a program in the run's container does with what it was handed (SBX-36), stood in for as the container starts: each request of $ASK, after hello,
# on a connection of its own to the delegation service, made with the token of the secret mounted at /run/claude-sandbox; the
# service's name, which only the container's network has, is this machine's loopback here. What it was handed, and the answers, into $SAID.
CONTAINER = r"""
import json, os, socket, sys
sys.path.insert(0, os.environ["SEALED"])
import sealed
[c] = [c for c in json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json"))) if c["Name"].lstrip("/").startswith("sandbox-")][-1:]
created = c["create"]
binds = created["HostConfig"]["Binds"] or []
env = dict(e.split("=", 1) for e in created["Env"])
said = {"binds": binds, "env": env, "answers": [], "handed": {}}
[source] = [b.split(":")[0] for b in binds if b.split(":")[1:] == ["/run/claude-sandbox", "ro"]] or [None]
if source:
    said["handed"] = {f: open(os.path.join(source, f)).read() for f in sorted(os.listdir(source)) if os.path.isfile(os.path.join(source, f))}
def ask(token, port, request):
    try:
        with socket.create_connection(("127.0.0.1", port), 30) as raw:
            with sealed.client(raw, token, "delegation") as s:
                f, out = s.makefile("rb"), []
                for line in ({"v": 2, "op": "hello", "args": {}}, request):
                    s.sendall(json.dumps(line).encode() + b"\n")
                    out.append(json.loads(f.readline() or b"null"))
                return out
    except Exception as e:
        return [f"{type(e).__name__}: {e}"]
token = said["handed"].get("token", "").strip()
if token:
    said["answers"] = [ask(token, int(os.environ["PORT"]), r) for r in json.load(open(os.environ["ASK"]))]
json.dump(said, open(os.environ["SAID"], "w"))
"""


@pytest.fixture
def container(sb, run_sh):
    """The run's container, as it starts, asks the delegation service what `container.ask` holds (requests:
    {"op", "args"}); `container.said()` what it was handed and was answered."""
    (sb.tmp / "container.py").write_text(CONTAINER)
    sb.docker(on_start=f'"{sys.executable}" -I "{sb.tmp / "container.py"}"\n')
    sb.env.update(ASK=str(sb.tmp / "ask.json"), SAID=str(sb.tmp / "said.json"), SEALED=str(REPO / "tests/acceptance"),
                  PORT=str(addresses(sb.env.get(ADDRESSES) or os.environ[ADDRESSES])["delegation"][1]))
    (sb.tmp / "ask.json").write_text("[]")

    class Starts:
        @staticmethod
        def ask(requests):
            (sb.tmp / "ask.json").write_text(json.dumps([{"v": 2, **r} for r in requests]))

        @staticmethod
        def said():
            file = sb.tmp / "said.json"
            assert file.exists(), "the check itself: the run's container did not start"
            return json.loads(file.read_text())
    return Starts


def handed(said: dict) -> tuple[str, dict]:
    """SBX-36: the token the container was handed, the one thing in its secret, as its identity; and the services it has the addresses of."""
    assert set(said["handed"]) == {"token"}, f"SBX-36: at {SECRET} the agent's container has {sorted(said['handed'])}: {said['binds']}"
    [identity] = re.findall(r"^(.+)\.[0-9a-f]{64}$", said["handed"]["token"].strip()) or [None]
    assert identity, "SBX-36: what the secret holds is no token"
    assert said["handed"]["token"].strip() not in json.dumps(said["env"]), "SBX-36: the token is in the container's environment"
    return identity, addresses(said["env"].get(ADDRESSES, ""))


def named(*services) -> dict:
    """SVC-71: each service under its name, at its manifest's port."""
    ports = addresses(os.environ[ADDRESSES])  # which the manifests of the test's services declare
    return {n: (n, ports[n][1]) for n in services}


def test_ORC_61_ORC_56_SBX_36_the_container_of_an_orchestrators_run_reaches_the_service_with_its_own_token(container, run_sh, service):
    """ORC-61, ORC-56, SBX-36, SVC-71: a group's run whose role orchestrates it: its container is handed the token of `container@<run>`, alone, at /run/claude-sandbox, read-only, and
    in CLAUDE_SANDBOX_SERVICES the names of the credential proxy and the delegation service and no other's (POLL-24); as it starts, its request is answered. No path of the delegation service's is mounted (SVC-13).
    ORC-62: once the run is over, the same token gets nothing any more."""
    container.ask([{"op": "group", "args": {}}])
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode == 0, done.stderr
    said = container.said()
    identity, where = handed(said)
    assert re.fullmatch(r"container@[0-9a-f]{6}[\w-]*", identity), f"SBX-36: {identity}"
    assert where == named("credproxy", "delegation"), f"SBX-36: {where}"
    [[_, group]] = said["answers"]
    assert group.get("ok", {}).get("group") == "test", f"ORC-61: {group}"
    assert not [b for b in said["binds"] if b.split(":")[1] == "/run/delegation" or Path(b.split(":")[0]).is_relative_to(service.root)], f"SVC-13: {said['binds']}"
    assert "error" in Container(service.driver.home, identity.partition("@")[2]).ask("group"), "ORC-62: a request of a run that is over is taken"


def test_ORC_216_the_service_has_the_tools_as_ops_of_the_container_which_may_call_no_other(container, run_sh, service):
    """ORC-216, SVC-15, SVC-26, SVC-27, ORC-302: with the container's token hello lists the tools of ORC-55 as ops of the container; `group` is answered {"ok": …}; `delegation_serve`, `requests`, `answer` and `open_run` are refused
    with the kind `refused`, naming the caller and the op."""
    others = [{"op": "delegation_serve", "args": {}}, {"op": "requests", "args": {}}, {"op": "answer", "args": {"request": "x", "part": "{}"}}, {"op": "open_run", "args": {"run": "ffffff", "env": {}}}]
    container.ask([{"op": "group", "args": {}}, *others])
    done = run_sh("--group", "test", config=orchestrator())
    assert done.returncode == 0, done.stderr
    said = container.said()
    identity, _ = handed(said)
    [[hello, group], *rest] = said["answers"]
    ops = hello["ok"]["ops"]
    assert ops["start_session"]["callers"] == ["container"], ops["start_session"]
    assert isinstance(group, dict) and "ok" in group, f"ORC-216: group answered {group}"
    for asked, (_, answer) in zip(others, rest, strict=True):
        error = answer.get("error") or {}
        assert error.get("kind") == "refused" and identity in error["message"] and asked["op"] in error["message"], f"SVC-26: {asked['op']} by the run's container: {answer}"


def mcp_servers(sb, services=("credproxy", "delegation"), **env) -> dict:
    """The MCP servers the agent's stage registers with the orchestrator plugin enabled, in a container that has the
    addresses of these services (SBX-36), and `env`."""
    where = ",".join(f"{n}={n}:{PORTS[n]}" for n in services)
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"', **{ADDRESSES: where, **env}).ok()
    last = (run.out.splitlines() or [""])[-1].strip()
    return json.loads(last) if last else {}


def test_ORC_102_ORC_02_the_agent_waits_up_to_900_s_for_the_orchestrator_tools(sb):
    """ORC-102, ORC-02: with ORCHESTRATES=1 (ORC-222) the agent's stage registers the MCP server
    `orchestrator` with a 900 s tool timeout."""
    assert mcp_servers(sb, ORCHESTRATES="1").get("orchestrator", {}).get("timeout") == 900_000


def test_ORC_02_a_container_without_the_services_address_gets_no_orchestrator_mcp_server(sb):
    """ORC-02 (ARCHITECTURE.md, Part 4.4: by `delegation` in CLAUDE_SANDBOX_SERVICES the tools tell that they are there): a container that was handed the credential proxy's address alone: no MCP server `orchestrator`."""
    assert "orchestrator" not in mcp_servers(sb, services=("credproxy",), ORCHESTRATES="1")


@pytest.mark.parametrize("orchestrates", [None, "", "0"], ids=["unset", "empty", "zero"])
def test_ORC_223_without_ORCHESTRATES_1_the_agent_gets_no_orchestrator_mcp_server(sb, orchestrates):
    """ORC-223: the orchestrator plugin enabled for a run that has no ORCHESTRATES=1: its agent's stage
    registers no MCP server `orchestrator`."""
    sb.env.pop("ORCHESTRATES", None)
    env = {} if orchestrates is None else {"ORCHESTRATES": orchestrates}
    assert "orchestrator" not in mcp_servers(sb, **env)


def test_ORC_223_SBX_36_a_run_not_orchestrating_asks_the_service_for_nothing_and_has_no_address_of_it(container, run_sh, service):
    """ORC-223, SBX-36: the orchestrator plugin enabled for the group's run of a role that does not
    orchestrate the group: the run goes on, its container started, with a token of its own and the credential proxy's address alone; a request with that token,
    at the delegation service's address all the same, is answered an error: nobody asked the service to take them (ORC-61)."""
    container.ask([{"op": "group", "args": {}}])
    done = run_sh("--group", "test", config=plugin_only())
    assert done.returncode == 0, done.stderr
    said = container.said()
    identity, where = handed(said)
    assert identity.startswith("container@") and where == named("credproxy"), f"SBX-36: {identity}, {where}"
    [answers] = said["answers"]
    assert "error" in answers[-1], f"ORC-61, ORC-223: {answers[-1]}"


def test_ORC_223_a_run_not_orchestrating_is_not_stopped_without_the_service(run_sh):
    """ORC-223: the orchestrator plugin enabled, the role not orchestrating, and no delegation service
    answering: the run is not stopped (no ORC-63 refusal), its container started."""
    done = run_sh("--group", "test", config=plugin_only())
    assert done.returncode == 0, done.stderr
    assert "delegation service" not in done.stderr and "claude-sandbox-orchestrator" not in done.stderr, done.stderr
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"


def test_ORC_224_ORC_50_a_role_orchestrating_without_the_plugin_runs_the_groups_run_refusing_nothing(run_sh):
    """ORC-224, ORC-50: the role orchestrates the group, the orchestrator plugin not enabled for it,
    no delegation service answering: the group's run starts all the same, nothing refused."""
    done = run_sh("--group", "test", config=orchestrates_only())
    assert done.returncode == 0, done.stderr
    assert any(c[0] == "create" for c in done.created), "the run's container was not started"


# --- SVC-08, SEC-98: what the orchestrator's MCP server says of a service that is away, or is not the user's -----------------------------------------------------------

@pytest.fixture
def agents_container(sb):
    """The run's container's programs on this machine: the MCP server asked for `group`, with the delegation service at the address given: its answer, whether it is an error, and the seconds it took."""
    host_environment(sb.home, {"PATH": sb.env["PATH"]})
    prepare(sb.home, {"PATH": sb.env["PATH"]})
    mine = Container(sb.home, "0a1b2c")

    def group(address: str):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "group", "arguments": {}}}
        began = time.monotonic()
        done = subprocess.run([sys.executable, str(REPO / "plugins/orchestrator/bin/orchestrator-mcp")], input=json.dumps(call) + "\n", capture_output=True, text=True, timeout=300,
                              env={**mine.env(), ADDRESSES: f"delegation={address}"})
        assert done.stdout.strip(), f"the MCP server said nothing: {done.stderr[-2000:]}"
        result = json.loads(done.stdout.splitlines()[0])["result"]
        return result["content"][0]["text"], bool(result.get("isError")), time.monotonic() - began
    return group


def test_SVC_08_the_agents_tools_try_for_30_s_and_say_where_to_look(agents_container):
    """SVC-08: in the agent's container, where nobody has the name `delegation`: a tool tries for 30 s, not 10, and then fails, naming the service, its address there and the two commands."""
    port = manifest("delegation")["port"]
    said, failed, took = agents_container(f"delegation:{port}")
    assert failed and "delegation service" in said and f"delegation:{port}" in said and all(c in said for c in where_to_look("delegation")), f"SVC-08: {said}"
    assert took >= 25, f"SVC-08: given up after {took:.0f} s"


@pytest.mark.parametrize("holds", ["none", "another"])
def test_SEC_98_what_is_not_the_users_delegation_service_is_sent_nothing_of_the_agents(agents_container, sb, holds):
    """SEC-98: what answers in the agent's container at the service's address, as anything in there may pose as it, answers in plain JSON or has another service's key: the tool fails, having sent it nothing of a request."""
    with StandIn(sb.home, DELEGATION_SERVICE, {"group": {"args": {}, "stream": False, "callers": ["container"]}}, holds=holds) as theirs:
        said, failed, _ = agents_container(shown(theirs.address))
        assert theirs.tries, f"it never asked: {said}"
        assert failed and theirs.heard == [], f"SEC-98: sent {theirs.heard}: {said}"
