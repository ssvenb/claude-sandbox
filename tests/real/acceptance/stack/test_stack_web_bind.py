"""The web UI at an address off loopback without a login, as `./install.sh --bind HOST` has the stack publish it (step 5.9 of stage 5; REQUIREMENTS.md › Services › The services' containers: STK-10, STK-31, STK-32; › Web UI: WEB-05, WEB-242, WEB-331, WEB-335, WEB-336, WEB-341; › Installation and running: INST-29,
INST-102, INST-161; SECURITY.md: INST-30, SEC-122, SEC-127). On a host of the test's own with a real Docker (web_stack.py), one for the file; HOST is a name that leads to an address the host has beside its first (a VPN's, say), which is gone after a boot until it is given again.

It shows what step 5.9 rests on (ARCHITECTURE.md, To be shown first in stage 5): an address that is not there at a boot; 32 published ports; and, at one of them, a demo's page and its WebSocket."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from real.acceptance.stack import web_stack
from acceptance.stack_host import Up
from real.acceptance.stack.stack_runs import container, names
from real.acceptance.stack.test_stack_web import socket_said
from real.acceptance.stack.web_stack import DEMO, DEMOS, MARK, PORT, SERVER, WEB, addresses, answered, asked, has, listening, opens, published, settled, update_command, web_run, without_runs

ADDRESS, HOST, OTHER = "10.98.7.6", "vpn.box", "other.box"
FLAGS = ("--bind", HOST, "--allow-host", OTHER, "--env", "MY_SECRET")
THERE = f"ip address replace {ADDRESS}/32 dev eth0; grep -q {HOST} /etc/hosts || echo {ADDRESS} {HOST} >>/etc/hosts"


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = web_stack.WebHost()
    try:
        web_stack.with_a_run(h)
        h.sh(THERE)
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.installed = h.install_web(*FLAGS, env={"MY_SECRET": "of-nina-alone"})
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    yield Up(host)


def at_host(host, path: str = "/", name: str = f"{HOST}:{PORT}", port: int = PORT, **more):
    return asked(host, path, name, ADDRESS, port, **more)


def test_INST_29_STK_10_WEB_336_the_web_server_is_published_at_host_and_nowhere_else(stack):
    """INST-29, INST-30, STK-44, STK-10, WEB-336: at HOST's address the page and the API answer, without a login; Docker publishes there the web UI's port and the 32 of the demos, at no other address of the host's, loopback among them, and nothing of the web driver's."""
    wanted = {p: {ADDRESS} for p in (PORT, *DEMOS)}
    assert published(stack, SERVER) == wanted and published(stack, WEB) == {}, f"STK-10: {published(stack, SERVER)} {published(stack, WEB)}"
    assert MARK in at_host(stack).body and at_host(stack, "/api/state").status == 200, f"INST-30: {at_host(stack, '/api/state')}"
    others = ["127.0.0.1", *(a for a in stack.sh("hostname -I").split() if ":" not in a and a != ADDRESS)]
    assert opens(stack, [(a, p) for a in others for p in (PORT, *DEMOS)]) == [], "WEB-336: it answers at another address"


def test_WEB_242_WEB_336_WEB_05_the_names_it_accepts(stack):
    """WEB-242, WEB-336, WEB-05, SEC-75: the API answers under HOST as it was given and under its address, under loopback's names, the host's own name (not the container's) and `<name>.local`, and the one of `--allow-host`; under any other, the container's name and address among them, 403."""
    for name in (HOST, ADDRESS, "localhost", "127.0.0.1", "box", "box.local", OTHER):
        assert at_host(stack, "/api/state", f"{name}:{PORT}").status == 200, f"WEB-242: {name}: {at_host(stack, '/api/state', f'{name}:{PORT}')}"
    inner = [container(stack, WEB)["Config"]["Hostname"], "web", "web-server", *addresses(stack, WEB).values()]
    for name in ("evil.example", f"x.{HOST}", *inner):
        assert at_host(stack, "/api/state", f"{name}:{PORT}").status == 403, f"SEC-75: {name}: {at_host(stack, '/api/state', f'{name}:{PORT}')}"


def test_WEB_331_WEB_341_a_live_demo_has_one_of_the_32_ports_and_no_other_is_open_to_anything(stack):
    """WEB-331, WEB-341: with a demo live the web driver listens on one of 17840 to 17871 beside its own port; there, at HOST, the demo answers a request with the Host it was sent, and a WebSocket. A connection to any other of the 32 comes to nothing, and is no page of the web UI's. The web driver takes that port's connections from the web server alone (SEC-127)."""
    s = web_run(stack.h)
    assert stack.until(lambda: set(listening(stack, WEB)) & set(DEMOS), 90), f"WEB-331: no port for the live demo: {listening(stack, WEB)}\n{stack.run(f'docker logs --tail 30 {WEB}').said}"
    [port] = set(listening(stack, WEB)) & set(DEMOS)
    name = f"{HOST}:{port}"
    got = answered(stack, "/x?y", name, address=ADDRESS, port=port)
    assert got.status == 200 and json.loads(got.body)["demo"] == f"{s.run}-{DEMO}" and {k.lower(): v for k, v in json.loads(got.body)["headers"]}["host"] == name, f"WEB-331: {got}"
    assert socket_said(stack, name, (1000,), address=ADDRESS, port=port) == ["ready", [True], "again"], "WEB-331: a WebSocket"
    other = next(p for p in DEMOS if p != port)
    got = at_host(stack, "/", f"{HOST}:{other}", other, within=30)
    assert got.status == 0 and got.error, f"WEB-331: port {other}, which no demo has, answers {got}"
    at_all = [(a, p) for a in addresses(stack, WEB).values() for p in listening(stack, WEB)]
    assert opens(stack, at_all) == [], f"SEC-127: the host reaches {opens(stack, at_all)}"
    assert opens(stack, at_all, inside=s.demo) == [], f"SEC-127: the demo's container reaches {opens(stack, at_all, inside=s.demo)}"


def test_WEB_331_the_port_of_a_demo_that_is_over_is_closed(stack):
    """WEB-331, WEB-249: the session is stopped: the web driver listens on none of the 32 ports any more."""
    s = web_run(stack.h)
    assert stack.until(lambda: set(listening(stack, WEB)) & set(DEMOS), 90), "the check itself: the demo has no port"
    s.stop(), s.over()
    stack.h.one = None
    assert stack.until(lambda: not set(listening(stack, WEB)) & set(DEMOS), 90), f"WEB-331: still open: {listening(stack, WEB)}"


def test_WEB_335_the_command_that_updates_it_has_the_flags(stack):
    """WEB-335, INST-161: `./install.sh` as the web UI gives it has `--bind`, `--allow-host` and `--env`, each value as it was typed, HOST by its name, the variable by its name and not by what it holds."""
    words = update_command(at_host(stack, "/api/server"))
    lacking = [f for f, v in zip(FLAGS[::2], FLAGS[1::2]) if not has(words, f, v)]
    assert not lacking and not [w for w in words if "of-nina-alone" in w], f"WEB-335: without {lacking}: {words}"


def test_SEC_122_STK_28_the_flags_reach_no_container_but_the_web_uis(stack):
    """SEC-122, STK-28: with a run up, whose containers are the agent's, its executor's, a demo's and VS Code's: a value that the flags alone have is in the definition, the environment, the command line or a file that is mounted of no container but the web UI's: none of the run's, and none other of the stack's."""
    web_run(stack.h)
    others = [n for n in names(stack) if n not in (WEB, SERVER)]
    assert len(others) > len(stack.services) - 2, f"the check itself: no container of the run's is there: {others}"
    found = {}
    for name in others:
        c = container(stack, name)
        pid = c["State"]["Pid"]
        its = json.dumps(c) + stack.sh(f"tr '\\0' '\\n' </proc/{pid}/environ; tr '\\0' '\\n' </proc/{pid}/cmdline")
        there = [m["Destination"] for m in c["Mounts"] if m["Type"] != "tmpfs" and stack.run(f"grep -rqsF -- {OTHER} /proc/{pid}/root{shlex.quote(m['Destination'])}").status == 0]
        if OTHER in its or there:
            found[name] = there or "its definition, environment or command line"
    assert not found, f"SEC-122: the flags are in {found}"


def test_STK_32_a_host_that_is_no_address_of_this_machine_stops_install_sh(stack):
    """STK-32: `--bind` with a name that leads nowhere, one that leads to another machine's address, and such an address: exit status 1, naming it, and the containers and where the web UI is are as they were."""
    before = stack.ids()
    stack.sh("grep -q elsewhere.box /etc/hosts || echo 192.0.2.9 elsewhere.box >>/etc/hosts")
    for name in ("nowhere.invalid", "elsewhere.box", "192.0.2.10"):
        done = stack.install_web("--bind", name)
        assert done.status == 1 and re.search(rf"❌.*{re.escape(name)}", done.said), f"STK-32: --bind {name}: exit status {done.status}: {done.said[-1500:]}"
    assert stack.ids() == before and MARK in at_host(stack).body, "STK-32: the stack is another"


def its_options(host) -> dict:
    return {**host.ask("stack.status")["result"]["options"], "environment": "SANDBOX_HOST_NAME=box\n"}


WRONG = {"an address of no interface's": {"address": "192.0.2.10"}, "a name in the address's place": {"address": HOST}, "a port below 1024": {"port": 80}, "a port that is none": {"port": 65536}, "a port as a text": {"port": f"{PORT}\n"}, "the sandbox service's port": {"port": 17810}, "a demo's port": {"port": DEMOS[3]},
         "a name that is none": {"names": ["a b"]}, "a name that is an option": {"names": ["x --insecure"]}, "a name with a line break": {"names": ["x\nservices: {}"]}, "names that are no list": {"names": "x"}, "one more field": {"volumes": ["/:/host"]}, "both ways at once": {"sign_in": {}}}


@pytest.mark.parametrize("which", WRONG)
def test_SEC_122_a_web_option_that_is_not_to_be_is_refused_and_nothing_is_another(stack, which):
    """SEC-122: the option `web` as install.sh handed it over, but for one thing: refused, naming the option; the stack and its options are as they were."""
    had, before = its_options(stack), stack.ids()
    assert {"address", "port", "names", "demo_ports"} <= set(had.get("web") or {}), f"the check itself: the option as `stack.status` says it: {had.get('web')}"
    said = stack.ask("stack.up", **{**had, "web": {**had["web"], **WRONG[which]}})
    assert said.get("refused") is True and "web" in said["error"], f"SEC-122: {which}: {said}"
    assert its_options(stack) == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"


def test_STK_31_STK_06_where_a_port_is_taken_there_the_web_server_alone_stays_down(stack):
    """STK-31, STK-06, STK-47: another program has one of the ports at HOST's address, and every container of the stack is to be made anew: `stack.up` fails with Docker's message, which has the port; every other container runs, whether or not it is ready, and that program goes on. Once it is gone the stack's command starts the web server and touches no other container."""
    stack.docker("rm", "--force", *stack.ids().values())
    stack.sh(f"systemd-run --quiet --unit cs-taker python3 -I -m http.server --bind {ADDRESS} -d /srv {PORT}")
    try:
        assert stack.until(lambda: opens(stack, [(ADDRESS, PORT)]), 30), "the check itself: the port is not taken"
        said = stack.ask("stack.up")
        assert "error" in said and not said.get("refused") and str(PORT) in said["error"], f"STK-06: {said}"
        others = stack.ids()
        assert set(others) == set(stack.services) - {"web-server"}, f"STK-31: there run {sorted(others)}"
        assert opens(stack, [(ADDRESS, PORT)]), "STK-31: the program that had it is gone"
    finally:
        stack.sh("systemctl stop cs-taker")
        done = stack.stack_up()
    now = stack.ids()
    assert done.status == 0 and set(now) == set(stack.services) and {n: now[n] for n in others} == others, f"STK-31, STK-47: exit status {done.status}: {done.said[-1500:]}"
    stack_host.all_run(stack.h)
    assert MARK in at_host(stack).body


def test_STK_31_STK_46_at_a_boot_without_the_address_all_but_the_web_server_run_until_the_stacks_command(stack):
    """STK-31, STK-46, STK-47: the machine boots and HOST's address is not there: every other container of the stack runs and is ready, the web driver among them, and the web server does not run, at this address or another. The stack's command given then fails, and touches no other container; the address comes up, and the command starts the web server: every other container is
    the one of before, the stack's executor among them, whose jobs would end with it."""
    without_runs(stack.h)
    stack.reboot()
    assert ADDRESS not in stack.sh("hostname -I"), "the check itself: the address is there after the boot"
    settled(stack.h, but=("web-server",))
    assert opens(stack.h, [("127.0.0.1", PORT)]) == [], "STK-31: it is at another address"
    since = lambda: {n: stack.h.service(n)["State"]["StartedAt"] for n in stack.h.ids() if n != "web-server"}  # noqa: E731
    others, began = {n: i for n, i in stack.h.ids().items() if n != "web-server"}, since()
    done = stack.stack_up()
    assert done.status != 0 and ADDRESS in done.said, f"STK-31: without the address: exit status {done.status}: {done.said[-1500:]}"
    stack.sh(THERE)
    assert (done := stack.stack_up()).status == 0, f"STK-31: {done.said[-1500:]}"
    assert stack.until(lambda: MARK in at_host(stack.h).body and at_host(stack.h, "/api/state").status == 200, 60), "STK-31: no web server at its address"
    now = stack.h.ids()
    assert set(now) == set(stack.h.services) and {n: now[n] for n in others} == others and since() == began, f"STK-31: with the web server, made or started anew: {[n for n in others if now.get(n) != others[n]]}"


def test_INST_102_INST_161_WEB_336_the_next_run_goes_by_its_own_flags_alone(stack):
    """INST-102, INST-161, INST-109, STK-28, WEB-335: `./install.sh` without a flag: one line for each flag left out, with its value as it was typed, that it holds no longer; the web UI is on loopback alone, with no port for a demo; the web driver takes HOST's name no more. Then `--port`: there alone, and the command that updates it has that flag alone. (Last: the web UI is where it is no more.)"""
    done = stack.install_web()
    assert done.status == 0, done.said[-2500:]
    for flag, value in (("--bind", HOST), ("--allow-host", OTHER)):
        lines = [ln for ln in done.said.splitlines() if re.search(rf"(^|\W){flag}\W+{value}\b", ln)]
        assert len(lines) == 1, f"INST-161: {flag}: {lines}\n{done.said[-1500:]}"
    assert len([ln for ln in done.said.splitlines() if re.search(r"(^|\W)--env\W+MY_SECRET\b", ln)]) == 1 and "of-nina-alone" not in done.said, f"INST-161: --env: {done.said[-1500:]}"
    assert published(stack, SERVER) == {PORT: {"127.0.0.1"}}, f"INST-102: {published(stack, SERVER)}"
    assert asked(stack, "/api/state").status == 200 and asked(stack, "/api/state", f"{HOST}:{PORT}").status == 403, "INST-102: HOST's name is taken still"
    assert "--insecure-no-login" not in json.dumps(container(stack, WEB)["Config"]["Cmd"]), "INST-102"
    done = stack.install_web("--port", "9443")
    assert done.status == 0 and published(stack, SERVER) == {9443: {"127.0.0.1"}}, f"WEB-336: {published(stack, SERVER)}: {done.said[-1500:]}"
    assert asked(stack, "/api/state", port=9443).status == 200 and opens(stack, [("127.0.0.1", PORT)]) == [], "WEB-336: --port"
    words = update_command(asked(stack, "/api/server", port=9443))
    assert has(words, "--port", "9443") and not [w for w in words if w.partition("=")[0] in FLAGS[::2]], f"WEB-335: {words}"
