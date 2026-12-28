"""The agent's own network and its token, with the delegation service as their first user, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for step 2 of part 4.4 of stage 4:
REQUIREMENTS.md › The runs' networks: NET-02, NET-06, NET-07; › The sandbox service: SBX-36; › Service daemons: SVC-71; › Plugins › orchestrator: ORC-61, ORC-64, ORC-216, ORC-223, ORC-295; SECURITY.md: SVC-13, SVC-26, POLL-24, ORC-56, ORC-302.

Three runs are up for the whole file: one of a project, a group's run whose role orchestrates the group (ORC-222), and one whose role only has the orchestrator plugin (ORC-223). What the agent's container asks a service is asked from inside it, with what it was handed and nothing else
(ASKS): the handshake is sealed.py's, not the sandbox's own client's, whose place in the image tests/e2e/acceptance looks at."""
import json
from pathlib import Path

import pytest

from acceptance import sealed, stack_host
from acceptance.services import ADDRESSES, PORTS, addresses
from acceptance.stack_host import STATE, Up, answering, kept
from real.acceptance.stack.stack_runs import CODER, GROUP, HELPER, LEAD, Runs, container, ended, inside, lay_out, mounted, networks, roles, secret_of, token_of
from real.acceptance.stack.test_stack_runs import REACHES, everywhere, members

SECRET = "/run/claude-sandbox"  # SBX-36
ALWAYS = {"credproxy"}  # NET-02: of the services, on the network of every agent's container
RUNS = {"a project's run": (lambda runs: runs.start(role=CODER), ALWAYS), "an orchestrator's run": (lambda runs: runs.group(LEAD), {*ALWAYS, "delegation"}), "a run with the plugin that orchestrates nothing": (lambda runs: runs.group(HELPER), ALWAYS)}
ORCHESTRATOR = "an orchestrator's run"


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        roles(h)
        h.installed = h.install()
        h.runs, h.up = Runs(h), {}
        yield h
    finally:
        h.close()


@pytest.fixture
def run(host):
    """`run(which)`: the file's run of that kind (RUNS), up; its first use brings it up."""
    stack = Up(host)

    def go(which: str):
        assert stack.installed.status == 0
        if which not in host.up:
            s = RUNS[which][0](host.runs)
            s.up()
            host.up[which] = s
        s = host.up[which]
        assert s.get()["exit"] is None, f"{which} is over: {s.said()[-2500:]}"
        return s
    return go


# Each [service, op, args] of the first argument, on a connection of its own to that service at the address this container was handed, made with the token it was handed; {"hello", "answer"} each, or the error of a connection that came to nothing.
ASKS = Path(sealed.__file__).read_text() + r"""
import json, os, sys
token = open("/run/claude-sandbox/token").read().strip()
where = dict(entry.split("=", 1) for entry in os.environ["CLAUDE_SANDBOX_SERVICES"].split(","))
said = []
for service, op, args in json.loads(sys.argv[1]):
    try:
        name, _, port = where[service].rpartition(":")
        with socket.create_connection((name, int(port)), 60) as raw, client(raw, token, service) as conn:
            lines, got = conn.makefile("rb"), []
            for line in ({"v": 2, "op": "hello", "args": {}}, {"v": 2, "op": op, "args": args}):
                conn.sendall(json.dumps(line).encode() + b"\n")
                got.append(json.loads(lines.readline() or b"null"))
            said.append({"hello": got[0], "answer": got[1]})
    except (OSError, KeyError) as e:
        said.append(f"{type(e).__name__}: {e}")
print(json.dumps(said))
"""


def asks(host, s, *requests) -> list:
    return inside(host, s.agent, ASKS, json.dumps(requests))


def handed(host, s) -> None:
    """The container was handed a token and addresses at all, on whose lack each test that goes by them fails at once, and says so."""
    env = dict(e.split("=", 1) for e in container(host, s.agent)["Config"]["Env"])
    assert ADDRESSES in env and SECRET in {m["Destination"] for m in container(host, s.agent)["Mounts"]}, f"SBX-36: the agent's container has no {ADDRESSES}, or nothing at {SECRET}"


def nets(host, s) -> tuple[dict, dict]:
    """The agent's container's own network and its way out, as Docker has them."""
    on = json.loads(host.docker("network", "inspect", *container(host, s.agent)["NetworkSettings"]["Networks"]))
    own, out = [n for n in on if n["Internal"]], [n for n in on if not n["Internal"]]
    assert len(own) == len(out) == 1, f"NET-02, NET-04: the agent's container is on {[(n['Name'], 'isolated' if n['Internal'] else 'outbound') for n in on]}, not on a network of its own and one that leads out"
    return own[0], out[0]


# --- NET-02, POLL-24: the network ------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("which", RUNS)
def test_NET_02_POLL_24_the_agents_container_is_on_a_network_of_its_own_with_the_services_it_may_call_alone(host, run, which):
    """NET-02, NET-04, POLL-24, ORC-222, ORC-223: the agent's container is on two networks: its way out, where it is alone, and one of its own, isolated, this session's by its label, whose other members are the credential proxy's container and, of a run that orchestrates its group, the delegation
    service's; and no other: neither the polling service nor any other, nor the run's own container or its executor's. From inside it each of those answers under its name at its manifest's port, and no other service has a name there."""
    s, (_, there) = run(which), RUNS[which]
    own, out = nets(host, s)
    assert members(host, own["Name"]) == {s.agent, *(f"claude-sandbox-{n}-1" for n in there)}, f"NET-02: of {which}: {members(host, own['Name'])}"
    assert members(host, out["Name"]) == {s.agent}, f"NET-04: of {which}: on its way out are {members(host, out['Name'])}"
    assert own["Labels"].get("claude-sandbox.session") == s.id and "isolated" in own["Options"].values(), f"NET-02, NET-07: {own['Labels']}, {own['Options']}"
    said = inside(host, s.agent, REACHES, *(f"{n}:{p}" for n, p in PORTS.items()))
    assert {n.partition(":")[0] for n, v in said.items() if v is True} == there, f"NET-02, POLL-24: of {which}: from its agent's container: {said}"


def test_NET_02_no_two_runs_agents_share_a_network(host, run):
    """NET-02, NET-05: the networks of the agents' containers of three runs that are up are six, none twice."""
    on = [n for which in RUNS for n in container(host, run(which).agent)["NetworkSettings"]["Networks"]]
    assert len(on) == len(set(on)) == 6, f"NET-02: {on}"


# --- SBX-36, SVC-13: what it is handed ----------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("which", RUNS)
def test_SBX_36_SVC_13_the_agents_container_has_its_own_token_and_the_addresses_of_the_services_on_its_network(host, run, which):
    """SBX-36, SVC-13, SVC-71, POLL-24, ORC-56: at /run/claude-sandbox, read-only, is the token of `container@<run>`, this run's, and nothing else; CLAUDE_SANDBOX_SERVICES names the services on its network, each under its name at its manifest's port, and no other; no other caller's token is in
    a file or a process of the container, and its own not in its definition, which whoever may ask Docker reads. Nothing of the delegation service's directory is mounted."""
    s, (_, there) = run(which), RUNS[which]
    handed(host, s)
    c = container(host, s.agent)
    of = container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    secret = secret_of(host, s.agent)
    assert set(secret) == {"token"} and token_of(secret["token"]) == [f"container@{of}"], f"SBX-36: {sorted(secret)}, of {token_of(json.dumps(secret))}"
    [mount] = [m for m in c["Mounts"] if m["Destination"] == SECRET]
    assert not mount["RW"], f"SBX-36: {mount}"
    env = dict(e.split("=", 1) for e in c["Config"]["Env"])
    assert addresses(env[ADDRESSES]) == {n: (n, PORTS[n]) for n in there}, f"SBX-36, SVC-71: {env[ADDRESSES]}"
    assert set(token_of(everywhere(host, s.agent))) == {f"container@{of}"}, f"SVC-13: it has the tokens of {set(token_of(everywhere(host, s.agent)))}"
    assert not token_of(json.dumps(c)), "SBX-36: the token is in the container's definition"
    has = mounted(host, s.agent)
    assert has and "/run/delegation" not in has and not [at for at in has.values() if at.startswith(f"{STATE}/delegation")], f"SVC-13: {has}"


# --- ORC-56, ORC-216, ORC-295, SVC-26: the delegation service over it --------------------------------------------------------------------------------------------------------------------------

def test_ORC_56_ORC_216_ORC_295_an_orchestrators_container_has_its_tools_answered_over_its_own_network(host, run):
    """ORC-56, ORC-61, ORC-216, ORC-295: from inside the agent's container of an orchestrator's run, with what it was handed: the delegation service does the handshake, lists its tools as ops of the container, and answers `group` with what the orchestrator driver answers: the run's own group."""
    s = run(ORCHESTRATOR)
    handed(host, s)
    [said] = asks(host, s, ["delegation", "group", {}])
    assert isinstance(said, dict), f"ORC-56: {said}"
    assert said["hello"]["ok"]["ops"]["start_session"]["callers"] == ["container"], f"ORC-216: {said['hello']}"
    assert said["answer"].get("ok", {}).get("group") == GROUP, f"ORC-295: {said['answer']}"


def test_SVC_26_ORC_302_the_agents_container_is_refused_what_is_not_its_own(host, run):
    """SVC-26, SVC-27, ORC-302, ORC-159: from inside that container: of the delegation service `delegation_serve`, `requests` and `answer`, and of the credential proxy `serve`, `stop` and `open_run`, are refused with the kind `refused`, naming the caller and the op; and a tool given another run's id as `run` is no
    request of its shape."""
    s = run(ORCHESTRATOR)
    handed(host, s)
    wrong = [["delegation", "delegation_serve", {}], ["delegation", "requests", {}], ["delegation", "answer", {"request": "x", "part": "{}"}], ["credproxy", "serve", {"name": "x", "routes": [], "env": {}}], ["credproxy", "stop", {"name": "x"}],
             ["credproxy", "open_run", {"run": "ffffff", "env": {}}]]
    *said, named = asks(host, s, *wrong, ["delegation", "group", {"run": "ffffff"}])
    for (service, op, _), one in zip(wrong, said, strict=True):
        assert isinstance(one, dict), f"SVC-26: {service}: {one}"
        error = one["answer"].get("error") or {}
        assert error.get("kind") == "refused" and f"container@{s.run}" in error["message"] and op in error["message"], f"SVC-26: {service}'s {op}: {one['answer']}"
    assert named["answer"].get("error", {}).get("kind") == "bad_request", f"ORC-159: {named['answer']}"


# --- NET-06, ORC-64: a service that was made anew ------------------------------------------------------------------------------------------------------------------------------------------------

def back(host, s, there: set) -> bool:
    """Whether the services are on the agent's own network again, each under its name, and nobody else."""
    own, _ = nets(host, s)
    return members(host, own["Name"]) == {s.agent, *(f"claude-sandbox-{n}-1" for n in there)} and all(v is True for v in inside(host, s.agent, REACHES, *(f"{n}:{PORTS[n]}" for n in there)).values())


@pytest.mark.parametrize("which", ["delegation", "credproxy", "sandbox", "every service"])
def test_NET_06_ORC_64_a_service_made_anew_is_on_the_agents_networks_again_and_the_token_goes_on(host, run, which):
    """NET-06, NET-02, ORC-64, SVC-38: two runs are up, one of which orchestrates; the container of the delegation service, of the credential proxy, of the sandbox service or of every one is made anew: it is on the networks of the agents' containers that it was on, under its name, and on no other of them; the agents'
    containers are those of before, unchanged; and the orchestrator's has `group` answered with the token and at the address it had."""
    both = [(run(w), RUNS[w][1]) for w in ("a project's run", ORCHESTRATOR)]
    for s, there in both:
        assert back(host, s, there), "the check itself: a service is not on the agent's network before"
    before = [container(host, s.agent) for s, _ in both]
    ids = host.ids()
    if which == "every service":
        host.docker("rm", "--force", *ids.values())
        assert "result" in host.ask("stack.up")
    else:
        assert "result" in host.ask("stack.restart", container=which)
    answering(host)
    now = host.ids()
    assert all(now[n] != ids[n] for n in ([which] if which in ids else ids)), "the check itself: the container is the one of before"
    for s, there in both:
        assert host.until(lambda: back(host, s, there), 60, 1), f"NET-06: after {which} was made anew, on the network of the agent's container of {s.run} are {members(host, nets(host, s)[0]['Name'])}"  # noqa: B023
    after = [container(host, s.agent) for s, _ in both]
    assert [(c["Id"], c["State"]["StartedAt"], c["Config"]["Env"]) for c in after] == [(c["Id"], c["State"]["StartedAt"], c["Config"]["Env"]) for c in before], "ORC-64: the agent's container is another"
    orchestrator = both[1][0]
    answered = host.until(lambda: isinstance(said := asks(host, orchestrator, ["delegation", "group", {}])[0], dict) and "ok" in said["answer"], 60, 1)
    assert answered, f"ORC-64: after {which} was made anew: {asks(host, orchestrator, ['delegation', 'group', {}])}"


# --- NET-07 -----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_07_SBX_36_of_an_orchestrators_run_that_is_over_no_network_and_no_token_is_left(host, run):
    """NET-07, SBX-33, ORC-62: an orchestrator's run is stopped: its agent's own network is gone, though the services were on it, with the rest of the session's; its token lies nowhere in the services' state; the services and another run go on."""
    other, s = run("a project's run"), host.runs.group(LEAD).up()
    own, _ = nets(host, s)
    token = secret_of(host, s.agent)["token"].strip()
    assert host.run(f"grep -rqs {token} {kept(STATE)}").status == 0, "the check itself: the token is not found while the run is up"
    s.stop()
    s.over()
    assert host.until(lambda: not ended(host, s) and own["Name"] not in {n["Name"] for n in networks(host)}, 60), f"NET-07: there is left {ended(host, s)}"
    assert host.run(f"grep -rls {token} {kept(STATE)}").status != 0, "SBX-33: the token of a run that is over lies in the services' state"
    answering(host)
    assert back(host, other, ALWAYS), "NET-07: another run's network lost a service"
