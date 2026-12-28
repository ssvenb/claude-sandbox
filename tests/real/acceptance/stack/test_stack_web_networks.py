"""ARCHITECTURE.md, To be shown first in stage 5, two rows of step 5.9: a container of the stack that is no service, on the networks of many runs (REQUIREMENTS.md › The runs' networks: NET-03, NET-06, NET-10), and a demo found by its name on one of them (› Web UI: WEB-249; › Plugins › dev-server: DEV-59); SECURITY.md: SEC-127. With 20 runs that
have a demo and VS Code each, 40 networks: the web driver's container is made anew. It is on every one of them again, and relays to each run's demo and VS Code; meanwhile the web server is answered; and it still takes connections over the web server's network alone.

On a host of the test's own with a real Docker (web_stack.py). As for the credential proxy (test_stack_many_networks.py, which says why), a time is Docker's own clock's, from the container's start to its last connect, and no failure by itself where Docker alone takes this machine as long."""
import json
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

from acceptance import stack_host
from real.acceptance.stack import web_stack
from acceptance.stack_host import UID, Up
from real.acceptance.stack.stack_runs import names
from real.acceptance.stack.web_stack import DEMO, ROLE, SERVER, WEB, addresses, answered, asked, beside, listening, opens

RUNS, WITHIN, TRIES = 20, 10, 4  # NET-06: within 10 s
# What the same connects take Docker by itself: a container that is nobody's put on each of these networks, one after another; ms.
ALONE = """docker run --detach --name cs-test-pace --network none --entrypoint sleep claude-sandbox-runs 600 >/dev/null && docker network disconnect none cs-test-pace
began=$(date +%s%N); for n in $NETS; do docker network connect "$n" cs-test-pace || exit 1; done; echo $(( ($(date +%s%N) - began) / 1000000 )); docker rm --force cs-test-pace >/dev/null"""
# In the web driver's container: how long its resolver takes for each name, asked for with a dot at its end, and what it answers; for one that is nobody's too.
NAMED = """import json, socket, sys, time
said = {}
for name in sys.argv[1:]:
    began = time.monotonic()
    try:
        at = socket.getaddrinfo(name + ".", 1, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except OSError:
        at = None
    said[name] = [at, time.monotonic() - began]
print(json.dumps(said))"""


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = web_stack.WebHost()
    try:
        web_stack.with_a_run(h)
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.installed = h.install_web()
        yield h
    finally:
        h.close()


def took(host, since: str) -> list[float]:
    """Of the web driver's container that there is now: the seconds from its start to each connect of it, by Docker's events."""
    cid = host.ids()["web"]
    events = [json.loads(line) for line in host.docker("events", "--since", since, "--until", host.sh("date +%s.%N").strip(), "--format", "{{json .}}").splitlines()]
    [start] = [e["timeNano"] for e in events if (e["Type"], e["Action"], e["Actor"]["ID"]) == ("container", "start", cid)]
    return sorted((e["timeNano"] - start) / 1e9 for e in events if (e["Type"], e["Action"], e["Actor"]["Attributes"].get("container")) == ("network", "connect", cid))


def reaches(host, sessions) -> None:
    """Each run's demo by its name, as that very demo, and its VS Code."""
    def one(s):
        demo, code = answered(host, "/", f"{s.run}-{DEMO}.localhost:{web_stack.PORT}", within=180), answered(host, f"/plugins/vs-code/{s.run}/", within=240)
        return demo.status == 200 and json.loads(demo.body)["demo"] == f"{s.run}-{DEMO}" and code.status == 200 or (s.run, demo, code)
    with ThreadPoolExecutor(4) as each:
        wrong = [w for w in each.map(one, sessions) if w is not True]
    assert not wrong, f"WEB-330, WEB-108: {len(wrong)} of {len(sessions)} runs are not reached: {wrong[:2]}"


def test_NET_06_NET_10_the_web_driver_made_anew_is_on_the_40_networks_of_20_runs_again(host):
    """NET-06, NET-03, NET-10, WEB-249, SEC-127: 20 runs are up, the web driver on two networks of each, and each demo and each VS Code is reached. Its container is made anew: the web server answers on, and the API within the time it takes the container to start; the web driver is on every network of before and no other, the last within 10 s of its start,
    and reaches each run again. A demo's name with a dot at its end leads to that demo, and one that is nobody's nowhere. Neither the host nor a demo's container opens a connection to it."""
    stack, runs = Up(host), host.runs
    assert stack.installed.status == 0
    with ThreadPoolExecutor(4) as side_by_side:
        sessions = list(side_by_side.map(lambda _: runs.start(role=ROLE).up(), range(RUNS)))
    reaches(host, sessions)
    before = set(addresses(host, WEB))
    assert len(before) == 2 * RUNS + 2, f"NET-10: the web driver is on {len(before)} networks with {RUNS} runs"
    late = []
    for _ in range(TRIES):
        since = host.sh("date +%s.%N").strip()
        assert "result" in host.ask("stack.restart", container="web")
        assert asked(host, "/").status == 200, "WEB-342: the pages are gone meanwhile"
        assert host.until(lambda: set(addresses(host, WEB)) >= before, 240), f"NET-06: the web driver is not on {len(before - set(addresses(host, WEB)))} of {len(before)} networks again"
        assert set(addresses(host, WEB)) == before, f"NET-06: it is on {set(addresses(host, WEB)) - before} too"
        connects = took(host, since)
        warnings.warn(f"NET-06: {len(connects)} networks, the last {connects[-1]:.1f} s after the container's start", stacklevel=1)
        if connects[-1] <= WITHIN:
            break
        alone = int(host.sh(ALONE, env={"NETS": " ".join(sorted(before))}).split()[-1]) / 1000
        late.append((connects[-1], alone))
        warnings.warn(f"NET-06: Docker alone takes this machine {alone:.1f} s for them", stacklevel=1)
    else:
        assert any(time <= 2 * alone for time, alone in late), f"NET-06: never within {WITHIN} s, and not for Docker's pace: (seconds, Docker's alone) {late}"
    reaches(host, sessions)
    demos = [f"sandbox-demo-{s.run}" for s in sessions]
    said = json.loads(host.docker("exec", WEB, "python3", "-I", "-c", NAMED, *demos, "sandbox-demo-0a1b2c"))
    wrong = [d for d in demos if said[d][0] not in addresses(host, d).values()]
    assert not wrong and said["sandbox-demo-0a1b2c"][0] is None, f"WEB-249: {wrong}, {said['sandbox-demo-0a1b2c']}"
    warnings.warn(f"WEB-249: a name took {max(t for _, t in said.values()) * 1000:.0f} ms at most, {sorted(t for _, t in said.values())[len(said) // 2] * 1000:.0f} ms in the middle", stacklevel=1)
    [port] = listening(host, WEB)
    its = addresses(host, WEB)
    [shared] = set(its) & set(addresses(host, SERVER))
    at_all = [(a, port) for a in its.values()]
    with beside(host, "--network", f"container:{SERVER}") as at:
        assert opens(host, at_all, inside=at) == [(its[shared], port)], "SEC-127: from the web server's place"
    assert opens(host, at_all) == [] and opens(host, at_all, inside=demos[0]) == [] and opens(host, at_all, inside=f"claude-sandbox-vscode-{UID}-{sessions[0].run}") == [], "SEC-127: the web driver is reached past the web server"
    first = sessions[0]
    first.stop(), first.over()
    assert host.until(lambda: demos[0] not in names(host), 60) and host.until(lambda: asked(host, "/", f"{first.run}-{DEMO}.localhost:{web_stack.PORT}").status == 502, 60), "WEB-249: a demo that is gone"
    assert asked(host, "/api/state", f"{first.run}-{DEMO}.localhost:{web_stack.PORT}").status == 502, "SEC-112: under the name of a demo that is gone the web UI's own API answers"
    runs.end()
