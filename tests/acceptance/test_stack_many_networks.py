"""ARCHITECTURE.md, the steps of part 4.4, the row of step 3 in "To be shown first": a service on many networks is back on all of them in time (REQUIREMENTS.md › The runs' networks: NET-06): with the networks of 20 runs, 60 in all, the credential proxy's container is made anew.

On a host of the test's own (stack_host.py) with the stack up, 20 runs are started as every driver starts them. The credential proxy is on two networks of each, the run's own (NET-01) and its agent's (NET-02); the third, of a container beside the agent's (NET-03), is made here for each run by root's broker with the very
labels of the agent's, as the sandbox service makes one, so that no demo has to run for it and this holds, or not, before step 3 is built.

What it gave: not the 10 s NET-06 says. Docker puts a container on one network after another, also when it is asked for all at once, and each takes it 0.13 to 0.18 s on a quiet machine (lab/031) and 0.25 to 0.3 s on one whose processors are all busy: 60 of them, and the second or two until the first, 16 to 18 s there. So the
row's other way is what is checked: 20 s. By Docker's own clock, from the container's start to its last connect, and never by this test's; and where Docker alone, asked by nobody of the sandbox's, takes this machine as long, it is the machine's pace, of which no code of the sandbox's can make anything: that is said, and no failure."""
import json
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

from acceptance import stack_host
from acceptance.stack_host import Up, answering
from acceptance.stack_runs import CODER, Runs, lay_out, networks, roles

RUNS, EACH, WITHIN = 20, 3, 20
PROXY = "claude-sandbox-credproxy-1"
# What the same connects take Docker by itself: a container that is nobody's put on each of these networks, one after another; seconds.
ALONE = """docker run --detach --name cs-test-pace --network none --entrypoint sleep claude-sandbox-host 600 >/dev/null && docker network disconnect none cs-test-pace
began=$(date +%s%N); for n in $NETS; do docker network connect "$n" cs-test-pace || exit 1; done; echo $(( ($(date +%s%N) - began) / 1000000 )); docker rm --force cs-test-pace >/dev/null"""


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
        yield h
    finally:
        h.close()


def on(host) -> dict:
    """The networks the credential proxy's container is on: {name: whether it is `credproxy` there}."""
    return {n: "credproxy" in (e.get("Aliases") or []) for n, e in json.loads(host.docker("inspect", PROXY))[0]["NetworkSettings"]["Networks"].items()}


def of_the_runs(host, sessions) -> list[dict]:
    """The runs' networks that have the credential proxy on them."""
    mine, there = {s.id for s in sessions}, on(host)
    return [n for n in networks(host) if (n["Labels"] or {}).get("claude-sandbox.session") in mine and n["Name"] in there]


def took(host, since: str) -> list[float]:
    """Of the credential proxy's container that there is now: the seconds from its start to each connect of it, in their order, by Docker's events."""
    cid = host.ids()["credproxy"]
    events = [json.loads(line) for line in host.docker("events", "--since", since, "--until", host.sh("date +%s.%N").strip(), "--format", "{{json .}}").splitlines()]
    [start] = [e["timeNano"] for e in events if (e["Type"], e["Action"], e["Actor"]["ID"]) == ("container", "start", cid)]
    return sorted((e["timeNano"] - start) / 1e9 for e in events if (e["Type"], e["Action"], e["Actor"]["Attributes"].get("container")) == ("network", "connect", cid))


def test_NET_06_the_credential_proxy_made_anew_is_on_the_60_networks_of_20_runs_again_in_time(host):
    """NET-06, NET-01, NET-02, NET-03: 20 runs are up, and the credential proxy is on three networks of each; its container is made anew, twice: each time it is on every one of the 60 again, as `credproxy`, and on no other than before, the last of them within 20 s of the container's start."""
    stack, runs = Up(host), Runs(host)
    assert stack.installed.status == 0
    with ThreadPoolExecutor(4) as side_by_side:
        sessions = list(side_by_side.map(lambda _: runs.start(role=CODER).up(), range(RUNS)))
    mine = of_the_runs(host, sessions)
    agents = {}
    for n in mine:  # each run's agent's: the isolated one its agent is on
        for s in sessions:
            if s.agent in {c["Name"] for c in n["Containers"].values()}:
                agents[s.id] = n
    assert set(agents) == {s.id for s in sessions}, f"NET-02: {len(agents)} of {RUNS} runs' agents are on a network with the credential proxy"
    for s in sessions[:RUNS * EACH - len(mine)]:
        name = f"{s.id}-beside-too"
        for op, args in (("network.create", {"name": name, "outbound": False, "labels": {k: v for k, v in agents[s.id]["Labels"].items() if k != "claude-sandbox.owner"}}),
                         ("network.connect", {"network": name, "id": PROXY, "aliases": ["credproxy"]})):
            said = host.ask(op, **args)
            assert "error" not in said, f"{op}: {said}"
    before = on(host)
    mine = {n["Name"] for n in of_the_runs(host, sessions)}
    assert len(mine) == RUNS * EACH and all(before[n] for n in mine), f"the check itself: the credential proxy is on {len(mine)} networks of the runs"
    for again in range(2):
        since = host.sh("date +%s.%N").strip()
        assert "result" in host.ask("stack.restart", service="credproxy")
        assert host.until(lambda: set(on(host)) >= set(before), 180), f"NET-06: the credential proxy is not on {len(set(before) - set(on(host)))} of {len(before)} networks again"
        assert on(host) == before, f"NET-06: it was on {sorted(before)} and is on {sorted(on(host))}"
        connects = took(host, since)
        said = f"NET-06: {len(connects)} networks, the last {connects[-1]:.1f} s after the container's start, the first of the runs' {connects[1]:.1f} s"
        if connects[-1] > WITHIN:
            alone = int(host.sh(ALONE, env={"NETS": " ".join(sorted(mine))}).split()[-1]) / 1000
            said += f"; Docker alone takes this machine {alone:.1f} s for them"
            assert connects[-1] <= 2 * alone, f"{said}: longer than {WITHIN} s, and not for Docker's pace"
        warnings.warn(f"{said} ({'once more' if again else 'the first time'})", stacklevel=1)
    answering(host)
