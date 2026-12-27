"""What no container of a run has of the host, whatever its kind (SECURITY.md: SVC-13, SEC-111; ARCHITECTURE.md, rule 45), for step 6 of part 4.4 of stage 4, on the services' stack of a host of the test's own (stack_host.py, stack_runs.py: a real Docker under a real systemd, the run started as every driver
starts it). One run is up that has every kind there is: the run's own container and its executor's, its agent's, a demo's that takes routes (dev-server, upstream-proxy), its VS Code's (vs-code, with a small image in place of the plugin's), and two of a plugin's processes, one of which serves the agent; with the project's data
mounted (data-mounts). What each kind is besides: test_stack_runs.py, test_stack_agents.py, test_stack_tunnels.py, test_stack_vscode.py and test_stack_plugin_processes.py.

What is mounted is looked at from the host, as root, through each container's own root directory (LOOKS), and told by its device and inode: Docker is handed a path of the broker's (SEC-109), not the place itself. The services' containers are looked at the same way: they have what a run's may not, so a look that sees nothing is not taken for a good one."""
import json
import re
import shlex

import pytest

from acceptance import stack_host, stack_runs, vscode_code
from acceptance.services import ADDRESSES, PORTS, addresses
from acceptance.stack_host import HOME, NAME, STATE, UID, Up
from acceptance.stack_runs import Runs, container, lay_out, names, token_of
from acceptance.stack_stub import BESIDE
from acceptance.test_stack_runs import everywhere
from acceptance.test_stack_tunnels import recipe
from acceptance.test_stack_vscode import where

ROLE, PROJECT, WORKER, SERVES = "coder", "every", "worker", 7300
SOCKET = "/run/claude-sandbox/broker.sock"
HOOKS = f'''
def register(api):
    api.on_start(start)

def start(run):
    run.start_process("quiet", ["./work.py"])
    run.start_process("server", ["./work.py"], serves={SERVES})
'''
WORK = """#!/usr/bin/env python3
import signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    time.sleep(60)
"""
# As root of the host, of each container {name: [its first process's ID, where something is mounted]}: {name: {place in it: {"is": device:inode, "sockets": [...], "key": [the files that hold the service key]}}}.
LOOKS = r"""
import base64, json, os, stat, sys
key = open(sys.argv[2], "rb").read()
forms = {key, key.strip(), key.hex().encode(), base64.b64encode(key), base64.urlsafe_b64encode(key).rstrip(b"=")}
def look(root, at):
    top = root + at
    said = {"is": "%d:%d" % (os.stat(top).st_dev, os.stat(top).st_ino), "sockets": [], "key": []}
    found = [top] if not os.path.isdir(top) else [os.path.join(d, f) for d, _, files in os.walk(top) for f in files]
    for path in found:
        try:
            its = os.lstat(path)
            if stat.S_ISSOCK(its.st_mode):
                said["sockets"].append(path[len(root):])
            elif stat.S_ISREG(its.st_mode) and its.st_size < 1 << 20 and any(form in open(path, "rb").read() for form in forms):
                said["key"].append(path[len(root):])
        except FileNotFoundError:
            pass  # gone meanwhile: a service's working file
    return said
print(json.dumps({name: {at: look(f"/proc/{pid}/root", at) for at in places} for name, (pid, places) in json.loads(sys.argv[1]).items()}))
"""


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        place = shlex.quote(h.checkout)
        h.sh(f"cat >{place}/Dockerfile", user=NAME, input=recipe())
        h.sh(f"cat >{place}/plugins/vs-code/vscode.Dockerfile", user=NAME, input=vscode_code.RECIPE)
        h.sh(f"mkdir -p {place}/plugins/{WORKER} && cat >{place}/plugins/{WORKER}/plugin.py", user=NAME, input=HOOKS)
        h.sh(f"cat >{place}/plugins/{WORKER}/plugin.json", user=NAME, input=json.dumps({"name": WORKER, "title": WORKER, "scope": "project", "priority": 60}))
        h.sh(f"cat >{place}/plugins/{WORKER}/work.py && chmod 755 {place}/plugins/{WORKER}/work.py", user=NAME, input=WORK)
        h.committed("small images, and a plugin with processes")
        h.sh(f"cat >{HOME}/.config/claude-sandbox/roles.json", user=NAME, input=json.dumps({ROLE: {"demo": True}}))
        stack_runs.project(h, PROJECT, {"vs-code": {"enabled": True}, "data-mounts": {"enabled": True}, WORKER: {"enabled": True}, "dev-server": {"enabled": True, "command": "serve", "port": 5173},
                                        "upstream-proxy": {"routes": [{"name": "both", "port": 18080, "containers": "both", "upstream": "http://host.docker.internal:9777"}]}})
        h.installed = h.install()
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()


@pytest.fixture
def every(host):
    """`every()`: the file's run, up, with a container of each kind: `.kinds` {kind: its container's name}; its first use brings it up."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.one = host.runs.start(role=ROLE, project=PROJECT)
        s = host.one
        s.up()
        s.kinds = {"the run's own": s.own, "its executor's": s.executor, "its agent's": s.agent, "a demo's": f"sandbox-demo-{s.run}", "VS Code's": f"claude-sandbox-vscode-{UID}-{s.run}",
                   **{f"a plugin's process's, {what}": f"claude-sandbox-plugin-{s.id}-{WORKER}-{name}" for name, what in (("quiet", "which serves nobody"), ("server", "which serves the agent"))}}
        said = where(host, s)
        assert "ok" in said, f"SBX-23: no VS Code: {said}"
        runs = lambda: {n for n in s.kinds.values() if n in names(host) and container(host, n)["State"]["Running"]}  # noqa: E731
        assert host.until(lambda: runs() == set(s.kinds.values()), 120), f"the check itself: there do not run {set(s.kinds.values()) - runs()}: {names(host)}\n{s.said()[-2500:]}"
        return s
    return go


def services() -> set[str]:
    return {f"claude-sandbox-{name}-1" for name in PORTS}


def mounted(host) -> dict:
    """What every container there is has mounted: LOOKS, each place with `source`, where on the host it lies: a path of the sandbox's directories, or Docker's own word of one that is none."""
    all_ = {name: container(host, name) for name in names(host)}
    asked = {name: [c["State"]["Pid"], [m["Destination"] for m in c["Mounts"] if m["Type"] != "tmpfs"]] for name, c in all_.items()}
    found = json.loads(host.python(LOOKS, json.dumps(asked), f"{STATE}/service.key", user="root"))
    listed = host.sh(f"find {HOME}/.agent-workspaces {HOME}/.local/share/claude-sandbox {STATE} -printf '%D:%i %p\\n' 2>/dev/null; true").splitlines()
    places = {line.partition(" ")[0]: line.partition(" ")[2] for line in listed}
    for name, its in found.items():
        for m in all_[name]["Mounts"]:
            if m["Destination"] in its:
                its[m["Destination"]]["source"] = places.get(its[m["Destination"]]["is"], f"{m['Type']} {m['Source']}")
    return found


# A volume's or a secret's place, or one below it (ARCHITECTURE.md, Volumes and secrets on Docker), of this run and project: `{run}` the run's RUN_ID.
PLACES = (r"{home}/\.agent-workspaces/[^/]+-{run}", r"{home}/\.local/share/claude-sandbox/data/[^/]+", r"{home}/\.local/share/claude-sandbox/plugins/[^/]+/{run}/[^/]+", r"{state}/agent/homes/[^/]+/{run}",
          r"{state}/[a-z-]+/secrets/[^/]+", r"{state}/credentials/runs/{run}[^/]*/credentials")


def test_SVC_13_RTM_19_no_container_of_a_run_has_a_path_or_a_port_of_the_host(host, every):
    """SVC-13, RTM-19, SVC-40: of every kind of container of a run, each thing mounted lies at a volume's or a secret's place of this run's or its project's, so it is no service's directory, no directory of the run's and none of the user's or of the system's; Docker publishes no port of it. These, the services' and the two of the stack that are no service's (STK-30), are all the containers there are."""
    s = every()
    assert set(names(host)) == services() | {f"claude-sandbox-{name}-1" for name in BESIDE} | set(s.kinds.values()), f"the check itself: a kind of container that this test does not know: {names(host)}"
    allowed = [re.compile(p.format(home=re.escape(HOME), state=re.escape(STATE), run=s.run) + "(/.*)?") for p in PLACES]
    has = mounted(host)
    assert all(has[name] for name in s.kinds.values()), f"the check itself: a container with nothing mounted: {has}"
    wrong = {f"{kind}, {at}": its["source"] for kind, name in s.kinds.items() for at, its in has[name].items() if not any(p.fullmatch(its["source"]) for p in allowed)}
    assert not wrong, f"SVC-13: mounted is what is no volume and no secret: {wrong}"
    open_ = {kind: (c["HostConfig"]["PortBindings"], c["HostConfig"]["PublishAllPorts"], c["NetworkSettings"]["Ports"]) for kind, name in s.kinds.items() if (c := container(host, name))
             and (c["HostConfig"]["PortBindings"] or c["HostConfig"]["PublishAllPorts"] or any(c["NetworkSettings"]["Ports"].values()))}
    assert not open_, f"RTM-19: Docker publishes {open_}"


def test_SEC_111_the_brokers_socket_in_the_sandbox_service_is_the_one_unix_socket_that_crosses_into_a_container(host, every):
    """SEC-111: in what is mounted in all the containers there are, the services' and every kind of a run's, there is one unix socket, the Docker broker's, in the sandbox service's container; and no container has the host's network, processes or IPC, by which another could be reached."""
    every()
    sockets = {name: found for name, its in mounted(host).items() if (found := [path for one in its.values() for path in one["sockets"]])}
    assert sockets == {"claude-sandbox-sandbox-1": [SOCKET]}, f"SEC-111: {sockets}"
    shared = {name: how for name in names(host) if "host" in (how := [container(host, name)["HostConfig"][mode] for mode in ("NetworkMode", "PidMode", "IpcMode", "UTSMode")])}
    assert not shared, f"SEC-111: {shared}"


def test_SVC_13_the_service_key_is_in_the_services_containers_alone(host, every):
    """SVC-13, SVC-33: the service key is mounted in each service's container; in no container of a run is it in a file that is mounted, nor, in hexadecimal, in a process's environment or command line, in /run or /tmp, or in the container's definition."""
    s = every()
    has = {name: [path for one in its.values() for path in one["key"]] for name, its in mounted(host).items()}
    assert {name for name, found in has.items() if found} == services(), f"SVC-13: the service key is in {has}"
    key = host.sh(f"od -An -v -tx1 {STATE}/service.key | tr -d ' \\n'").strip()
    assert len(key) >= 64, "the check itself: the key"
    assert not [kind for kind, name in s.kinds.items() if key in (everywhere(host, name) + json.dumps(container(host, name))).lower()], "SVC-13: the service key is in a container of the run"


def test_SVC_13_SBX_36_the_agents_container_and_those_beside_it_have_their_own_token_at_most_and_the_credential_proxys_address(host, every):
    """SVC-13, SBX-36, WEB-142: the agent's container has the token of `container@<run>` alone, a demo's that takes routes that of `sibling@<run>`, VS Code's none; the two that have one have the credential proxy's address, VS Code's none at all; no other service's is anywhere in the three."""
    s = every()
    run = container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    for kind, who, may in (("its agent's", {f"container@{run}"}, {"credproxy"}), ("a demo's", {f"sibling@{run}"}, {"credproxy"}), ("VS Code's", set(), set())):
        name = s.kinds[kind]
        text, c = everywhere(host, name), container(host, name)
        assert set(token_of(text)) == who and not token_of(json.dumps(c)), f"SVC-13: {kind}: tokens of {set(token_of(text))}, in its definition {token_of(json.dumps(c))}"
        env = dict(e.split("=", 1) for e in c["Config"]["Env"])
        assert set(addresses(env[ADDRESSES]) if env.get(ADDRESSES) else ()) == may, f"SBX-36: {kind}: {env.get(ADDRESSES)}"
        others = [service for service, port in PORTS.items() if service not in may and re.search(rf"\b{re.escape(service)}(-1)?:{port}\b", text)]
        assert not others, f"SVC-13: {kind} has the addresses of {others}"
