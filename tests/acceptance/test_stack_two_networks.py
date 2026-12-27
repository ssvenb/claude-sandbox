"""ARCHITECTURE.md, the steps of part 4.4, the row of step 2 in "To be shown first": a container on two networks reaches a service by its name whatever its plugins do to its names and routes (REQUIREMENTS.md › The runs' networks: NET-02, NET-04; › The sandbox service: SBX-36; › Plugins › vpn: AC-10, AC-11, NB-02;
› virtualization: VIRT-02). Nothing is to be built on it before these tests say that it holds.

On a host of the test's own (stack_host.py) with the stack up: the agent's image as the Dockerfile builds it, with the plugins vpn and virtualization and no agent's CLI, booted by its own entrypoint, its agent stage a sleep; the container made by root's broker, as the sandbox service will ask for it, on two networks
the broker made: one isolated, on which the stack's own credential proxy is `credproxy`, and one that leads out. No code of step 2 is in it, so it holds before that is built, and goes on to say what a change of these plugins breaks.

In the container the plugins bring up what they always do: openconnect with the plugin's dnsmasq and split routes, against a real ocserv; NetBird's client, against NetBird's own servers (vpn_servers.py); and a Docker daemon under Sysbox, whose package is the real one. It needs /dev/net/tun and a kernel that Sysbox runs on,
which CI's runners have: elsewhere a test whose part is missing is skipped, in CI it fails."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
from pathlib import Path

import pytest

from acceptance import sealed, stack_host, vpn_servers
from acceptance.services import PORTS
from acceptance.stack_host import GID, NAME, STATE, UID, WORKSPACES, Up, answering, kept
from acceptance.stack_runs import inside
from acceptance.test_stack_docker_restart import PINNED, no_sysbox

IMAGE = "claude-agent:two-networks"
RUN = "0a1b2c"
SETUP = "/usr/local/lib/sandbox/orchestration/container/agent-setup.sh"
ENTRYPOINT = "/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"


def missing(why: str) -> None:
    assert not os.environ.get("CI"), why
    pytest.skip(why)


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.installed = h.install()
        h.has = {}
        yield h
    finally:
        h.close()


def once(host, what: str, make):
    """What a test needs of the host, made at the first that does."""
    if what not in host.has:
        host.has[what] = make()
    return host.has[what]


def image(host) -> str:
    """The agent's image: the checkout's Dockerfile, with these two plugins and an agent that has no program to install."""
    host.sh(f"rm -rf /root/image && cp -r {shlex.quote(host.checkout)} /root/image && mkdir /root/image/agents/bare && touch /root/image/agents/bare/agent.json")
    host.sh(f"docker build --quiet --tag {IMAGE} --build-arg AGENT=bare --build-arg 'ENABLED_PLUGINS=vpn virtualization' --build-arg VIRTUALIZATION_KVM=0 /root/image", timeout=1200)
    return IMAGE


def tun(host) -> None:
    if host.run("mkdir -p /dev/net; [ -c /dev/net/tun ] || mknod /dev/net/tun c 10 200; exec 3<>/dev/net/tun && [ -c /dev/net/tun ]").status != 0:
        missing("this machine has no /dev/net/tun to give a container")


def sysbox(host) -> None:
    """Its real package, where the test's host has a stand-in, and that it runs a container here."""
    host.run("docker rm --force cs-test-signal cs-test-management")  # NetBird's servers: the package installs beside no container
    host.has.pop("netbird", None)
    no_sysbox(host)
    # Sysbox keeps its data on no overlayfs, which the root of this host is, itself a container: on its Docker's volume then, as a disk's.
    # A machine that is itself a container under Sysbox refuses that mount: none runs in another.
    put = host.run("mkdir -p /var/lib/sysbox /var/lib/docker/test-sysbox && (mountpoint -q /var/lib/sysbox || mount --bind /var/lib/docker/test-sysbox /var/lib/sysbox)")
    if put.status != 0:
        missing(f"Sysbox has no place for its data on this machine: {put.said[-1500:]}")
    # Its file system is mounted by `fusermount3`, which AppArmor's profile of that name, a newer Ubuntu's, lets mount in some places alone: /mnt is one, Sysbox's own /var/lib/sysboxfs none. The profile is the kernel's, so it holds in this host too.
    host.sh("mkdir -p /mnt/sysboxfs /etc/systemd/system/sysbox-fs.service.d && printf '[Service]\\nExecStart=\\nExecStart=/usr/bin/sysbox-fs --mountpoint /mnt/sysboxfs\\n' >/etc/systemd/system/sysbox-fs.service.d/test.conf && systemctl daemon-reload")
    done = host.install_host(*PINNED)
    assert done.status == 0, f"the check itself: Sysbox did not install: {done.said[-2500:]}"
    answering(host)
    tried = host.run("docker run --rm --runtime sysbox-runc --entrypoint true claude-sandbox-host")
    if tried.status != 0:
        missing(f"Sysbox runs no container on this machine: {tried.said[-1500:]}\n{host.run('journalctl --no-pager -u sysbox-mgr -u sysbox-fs | tail -30').said}")


KINDS = {
    "no plugin of the two": lambda host: {},
    "Sysbox, with a Docker of its own": lambda host: {"ENABLED_PLUGINS": "virtualization", "VIRTUALIZATION_DOCKER": "1"},
    "the vpn plugin's AnyConnect service": lambda host: {
        "ENABLED_PLUGINS": "vpn", "VPN_SERVICES": "anyconnect", "VPN_AC_SERVER": vpn_servers.address(host), "FILE": "anyconnect-session", "HOLDS": vpn_servers.session(host, IMAGE)},
    "the vpn plugin's NetBird service": lambda host: {
        "ENABLED_PLUGINS": "vpn", "VPN_SERVICES": "netbird", "NB_MANAGEMENT_URL": f"http://{vpn_servers.address(host)}:{vpn_servers.MANAGEMENT}", "FILE": "netbird-setup-key", "HOLDS": vpn_servers.setup_key(host)},
    "a NetBird whose own DNS server is to be asked for every name": lambda host: {
        "ENABLED_PLUGINS": "vpn", "VPN_SERVICES": "netbird", "NB_MANAGEMENT_URL": f"http://{vpn_servers.address(host)}:{vpn_servers.MANAGEMENT}", "FILE": "netbird-setup-key", "HOLDS": vpn_servers.setup_key(host, dns=True)},
}
FEATURES = {"vpn": ["tun"], "virtualization": ["sysbox"]}
# What each says as it boots once its service is up.
UP = {"anyconnect": "AnyConnect connected to", "netbird": "NetBird peer enrolled as", "virtualization": "Docker daemon running"}
NETBIRD = "NetBird"


class Agents:
    """The agent's container on its two networks: `.name`, `.own` and `.out` the networks as Docker names them, `.said()` what it printed."""

    def __init__(self, host, env: dict):
        self.host, mark = host, secrets.token_hex(3)
        self.name, self.nets = f"sandbox-{mark}", [f"two-{mark}-agent", f"two-{mark}-out"]
        for net, outbound in zip(self.nets, (False, True), strict=True):
            self.asked("network.create", name=net, outbound=outbound)
        self.asked("network.connect", network=self.nets[0], id="claude-sandbox-credproxy-1", aliases=["credproxy"])
        boot = f"""mkdir -p /run/credentials && {{ [ -z "$FILE" ] || printf %s "$HOLDS" >"/run/credentials/$FILE"; }} && unset HOLDS && printf '#!/bin/sh\\necho BOOTED\\nexec sleep 3600\\n' >{SETUP} && chmod 755 {SETUP} && exec {ENTRYPOINT}"""
        self.asked("sandbox.create", name=self.name, image=IMAGE, env={"FILE": "", "HOLDS": "", "AGENT": "claude", "RUN_ID": RUN, "RUN_DATE": "20261226", "RESUME": "0", "ENABLED_PLUGINS": "", **env},
                   features=[f for plugin in env.get("ENABLED_PLUGINS", "").split() for f in FEATURES[plugin]], networks=[{"name": n, "aliases": []} for n in self.nets],
                   entrypoint="sh", command=["-c", boot], init=True, host_gateway=True)
        self.asked("sandbox.start", id=self.name)

    def asked(self, op: str, **args) -> None:
        said = self.host.ask(op, **args)
        assert "error" not in said, f"{op}: {said}"

    def said(self) -> str:
        return self.host.run(f"docker logs {self.name}").said

    def booted(self) -> "Agents":
        runs = lambda: self.host.run(f"docker inspect --format '{{{{.State.Running}}}}' {self.name}").said.strip() == "true"  # noqa: E731
        assert self.host.until(lambda: "BOOTED" in self.said() or not runs(), 240, 1) and "BOOTED" in self.said(), f"the check itself: the container did not boot:\n{self.said()[-3000:]}"
        return self

    def address(self, which: int) -> str:
        found = json.loads(self.host.docker("inspect", self.name))[0]["NetworkSettings"]["Networks"]
        [address] = [e["IPAddress"] for n, e in found.items() if n.endswith(self.nets[which])]
        return address

    def gone(self) -> None:
        self.host.run(f"docker rm --force --volumes {self.name}")
        for net in self.nets:
            self.host.ask("network.disconnect", network=net, id="claude-sandbox-credproxy-1")
            self.host.ask("network.remove", network=net)


@pytest.fixture
def booted(host):
    """`booted(kind)`: a container of that kind (KINDS), up, its services with it."""
    stack, made = Up(host), []

    def go(kind: str) -> Agents:
        assert stack.installed.status == 0
        if "vpn" in kind or NETBIRD in kind:
            once(host, "tun", lambda: tun(host))
        elif "Sysbox" in kind:
            once(host, "sysbox", lambda: sysbox(host))
        once(host, "image", lambda: image(host))
        if "AnyConnect" in kind:
            once(host, "anyconnect", lambda: vpn_servers.anyconnect(host))
        elif NETBIRD in kind:
            once(host, "netbird", lambda: vpn_servers.netbird(host))
        env = KINDS[kind](host)
        one = Agents(host, env)
        made.append(one)
        one.booted()
        for name in env.get("VPN_SERVICES", "").split() or [p for p in env.get("ENABLED_PLUGINS", "").split() if p in UP]:
            assert UP[name] in one.said(), f"the check itself: {name} is not up:\n{one.said()[-3000:]}\n{host.run(f'docker exec {one.name} sh -c "tail -n 40 /var/log/*.log"').said[-5000:]}"
        return one
    yield go
    for one in made:
        one.gone()


REACHED = Path(sealed.__file__).read_text() + r"""
import json, sys
token, port, tries = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
def service():
    with socket.create_connection(("credproxy", port), 20) as raw:
        at, peer = raw.getsockname()[0], raw.getpeername()[0]
        with client(raw, token, "credproxy") as conn:
            conn.sendall(b'{"v":2,"op":"hello","args":{}}\n')
            return {"service": json.loads(conn.makefile("rb").readline())["ok"]["service"], "from": at, "to": peer}
def internet():
    with socket.create_connection(("github.com", 443), 20) as conn:
        return {"from": conn.getsockname()[0]}
said = {}
for name, ask in (("service", service), ("internet", internet)):
    for _ in range(tries):
        try:
            said[name] = ask()
            break
        except Exception as e:
            said[name] = f"{type(e).__name__}: {e}"
            time.sleep(1)
print(json.dumps(said))
"""


def token(host) -> str:
    key = bytes.fromhex(host.sh(f"od -An -v -tx1 {STATE}/service.key", user=NAME).replace(" ", "").replace("\n", ""))
    return f"container@{RUN}." + hmac.new(key, f"container@{RUN}".encode(), hashlib.sha256).hexdigest()


@pytest.mark.parametrize("kind", KINDS)
def test_NET_02_SBX_36_a_container_on_two_networks_reaches_a_service_by_its_name_whatever_its_plugins_do(host, booted, kind):
    """NET-02, SBX-36, NET-04: with this in the container and up, `credproxy` leads to the stack's credential proxy, at its address on the container's own network and from the container's own there, and the handshake with the container's key is done; and a name of the internet leads out over the other network. Of a VPN
    the names it has a server of its own for still lead there, and what it routes goes into its tunnel: it is up, and not merely in nobody's way."""
    one = booted(kind)
    said = inside(host, one.name, REACHED, token(host), PORTS["credproxy"], 10)
    found = f"with {kind}: {said}\n/etc/resolv.conf: {host.run(f'docker exec {one.name} cat /etc/resolv.conf').said}\n{host.run(f'docker exec {one.name} ip route').said}\n{host.run(f'docker exec {one.name} ip rule').said}"
    proxy = [e["IPAddress"] for n, e in json.loads(host.docker("inspect", "claude-sandbox-credproxy-1"))[0]["NetworkSettings"]["Networks"].items() if n.endswith(one.nets[0])]
    assert said["service"] == {"service": "credproxy", "from": one.address(0), "to": proxy[0]}, f"NET-02, SBX-36: {found}"
    assert said["internet"] == {"from": one.address(1)}, f"NET-04: {found}"
    if "AnyConnect" in kind:
        for name, where in vpn_servers.CORP.items():
            resolved = host.docker("exec", one.name, "python3", "-c", f"import socket; print(socket.gethostbyname('{name}'))").strip()
            assert resolved == where, f"AC-11: {name} is {resolved}; {found}"
            assert re.search(r"dev tun\d+", host.docker("exec", one.name, "ip", "route", "get", where)), f"AC-10: {where} is not routed through the tunnel: {found}"
    elif "Sysbox" in kind:
        assert host.docker("exec", one.name, "docker", "info", "--format", "{{.ServerVersion}}").strip(), f"VIRT-02: its Docker does not answer: {one.said()[-2000:]}"


# --- ARCHITECTURE.md, To be shown first in stage 5, step 5.1: a volume and a secret of the stack's volume in a container ------------------------------------------------------------------

def has_both(host, runtime: str, volume: str, secret: str, start) -> None:
    """A container that `start(its name)` starts, with the directory `volume` of the host at /workspace, to write, and `secret` at /run/secret, to read, sees what lies in both, writes as NAME in the first alone, where the file is NAME's on the host, and sees what is put later: in the secret's directory by a rename, as a secret is."""
    name = f"sandbox-{secrets.token_hex(3)}"

    def put(folder: str, text: str) -> None:
        host.sh(f"mkdir -p -m 700 {folder} && printf %s {text} >{folder}/.new && chmod 600 {folder}/.new && chown {UID}:{GID} {folder} {folder}/.new && mv {folder}/.new {folder}/value")

    def of(command: str) -> str:
        return host.run(shlex.join(["docker", "exec", "-u", f"{UID}:{GID}", name, "sh", "-c", command])).said.strip()
    put(volume, "one"), put(secret, "one")
    try:
        start(name)
        assert json.loads(host.docker("inspect", name))[0]["HostConfig"]["Runtime"] == RUNTIMES[runtime], "the check itself: its runtime"
        assert of("cat /workspace/value /run/secret/value") == "oneone", f"RTM-13: {of('ls -lan /workspace /run/secret; id')}"
        assert not (said := of("echo written >/workspace/its")), f"RTM-13: {said}"
        assert host.sh(f"stat -c '%u %g' {volume}/its; cat {volume}/its").split() == [str(UID), str(GID), "written"], "RTM-13: what it wrote is not NAME's on the host"
        assert "Read-only" in of("echo x >/run/secret/value"), "RTM-14: it writes in the secret"
        put(volume, "two"), put(secret, "two")
        assert of("cat /workspace/value /run/secret/value") == "twotwo", "RTM-14: it does not see what was put later"
    finally:
        host.run(f"docker rm --force {name}; rm -rf {volume} {secret}")


RUNTIMES = {"as Docker runs it": "runc", "under Sysbox": "sysbox-runc"}


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_STK_21_docker_mounts_parts_of_a_volume_that_root_opened(host, runtime):
    """STK-21, to be shown first: no code of step 5.1 is in it, so it holds before that is built: a volume of Docker's, and two directories in it that root opened and mounted at places of its own, as root's program does: a container that has these mounted, an ordinary one and one under Sysbox, reads, writes and sees what is put later."""
    if "Sysbox" in runtime:
        once(host, "sysbox", lambda: sysbox(host))
    host.docker("volume", "create", "cs-test-parts")
    top = host.docker("volume", "inspect", "--format", "{{.Mountpoint}}", "cs-test-parts").strip()

    def start(name: str) -> None:
        for part in ("a-volume", "a-secret"):
            host.sh(f"mkdir -p /run/cs-test-parts/{part}")
            host.python(BOUND, f"{top}/{part}", f"/run/cs-test-parts/{part}", user="root")
        host.docker("run", "--detach", "--name", name, "--runtime", RUNTIMES[runtime], "--mount", "type=bind,source=/run/cs-test-parts/a-volume,target=/workspace",
                    "--mount", "type=bind,source=/run/cs-test-parts/a-secret,target=/run/secret,readonly", "--entrypoint", "sleep", "claude-sandbox-host", "600")
    try:
        has_both(host, runtime, f"{top}/a-volume", f"{top}/a-secret", start)
    finally:
        host.run("umount /run/cs-test-parts/*; rm -rf /run/cs-test-parts; docker volume rm cs-test-parts")


# A directory opened and what was opened mounted at a place of root's (src/broker/mounts.py).
BOUND = """import ctypes, os, sys
fd = os.open(sys.argv[1], os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY)
libc = ctypes.CDLL(None, use_errno=True)
if libc.mount(f"/proc/self/fd/{fd}".encode(), sys.argv[2].encode(), None, 4096, None):
    sys.exit(os.strerror(ctypes.get_errno()))
"""


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_STK_21_RTM_13_RTM_14_SEC_118_a_container_of_the_brokers_has_a_volume_and_a_secret_of_the_stacks_volume(host, runtime):
    """STK-21, RTM-13, RTM-14, SEC-118, to be shown first: the same with the stack's volume and a container that root's broker makes, asked for the two by the paths the sandbox calls them by."""
    stack = Up(host)
    assert stack.installed.status == 0
    if "Sysbox" in runtime:
        once(host, "sysbox", lambda: sysbox(host))
    volume, secret = f"{WORKSPACES}/of-{secrets.token_hex(3)}", f"{STATE}/sessions/secrets/of-{secrets.token_hex(3)}"

    def start(name: str) -> None:
        made = [host.ask("sandbox.create", name=name, image="claude-sandbox-host", features=["sysbox"] if "Sysbox" in runtime else [], entrypoint="sleep", command=["600"],
                         mounts=[{"source": volume, "target": "/workspace"}, {"source": secret, "target": "/run/secret", "readonly": True}]), host.ask("sandbox.start", id=name)]
        assert not [m for m in made if "error" in m], f"SEC-118, RTM-13: {made}"
    has_both(host, runtime, kept(volume), kept(secret), start)
