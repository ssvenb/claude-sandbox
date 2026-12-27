"""A run's VS Code with everything real but VS Code itself, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, the session started as every driver starts it), for step 5 of part 4.4 of stage 4:
REQUIREMENTS.md › Web UI › VS Code: WEB-108, WEB-110 to WEB-112, WEB-116, WEB-142; › The sandbox service: SBX-13, SBX-14, SBX-23; › The runs' networks: NET-05, NET-07; SECURITY.md: SEC-113, SEC-114, WEB-114. The vs-code plugin is this
checkout's, but for its image: a small one, in which `code` is a stand-in (vscode_code.py). The web UI server is this checkout's, as NAME, on loopback. What a browser does with it: web/tests/e2e/acceptance/test_vscode_tab.py;
each way to ask at the container's port: drivers/web/tests/acceptance/test_vscode.py; with the real VS Code: test_stack_vscode_real.py, which has its host and its session from here."""
import ipaddress
import json
import re
import shlex

import pytest

from acceptance import stack_host, stack_runs, vscode_code
from acceptance.services import PORTS
from acceptance.stack_host import GID, HOME, NAME, STATE, UID, Up, answering
from acceptance.stack_runs import Runs, container, inside, lay_out, names
from acceptance.test_stack_demo import asked

PORT = 8792  # the web UI server's, on the test's own host
LISTENS = 8099  # what a test has the agent's container listen at
OPEN, LOOPBACK = 8793, 8794  # what a test has the test's own host listen at, on all its addresses and on its loopback alone
PAGE = "X-Claude-Sandbox-Page"
WHERE = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
try:
    print(json.dumps({"ok": Client("sandbox").call("page_server", run=sys.argv[2], plugin="vs-code")}))
except Error as e:
    print(json.dumps({"kind": e.kind, "message": e.message}))
"""
# A request at the container's port, as any process of that host makes one: [status, body]
DIRECT = r"""
import http.client, json, sys
host, port, path, headers = json.loads(sys.argv[1])
c = http.client.HTTPConnection(host, port, timeout=60)
try:
    c.request("GET", path, headers=headers)
    r = c.getresponse()
    print(json.dumps([r.status, "" if r.status == 101 else r.read().decode(errors="replace")]))
except OSError as e:
    print(json.dumps([0, repr(e)]))
"""
# Which of these addresses a container's process can open a connection to, and the ways out it has.
REACHED = """import json, socket, sys
from concurrent.futures import ThreadPoolExecutor
def there(at):
    host, _, port = at.rpartition(":")
    try:
        socket.create_connection((host, int(port)), 4).close()
        return True
    except OSError:
        return False
with ThreadPoolExecutor(32) as all_:
    reached = [at for at, yes in zip(sys.argv[1:], all_.map(there, sys.argv[1:])) if yes]
print(json.dumps({"reached": reached, "routes": [line.split()[1] for line in open("/proc/net/route").read().splitlines()[1:]]}))"""
WS = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}


def with_vscode(recipe: str | None = None):
    """A host with the stack and a project with VS Code, for a file's `host`; `recipe` in the place of the plugin's own Dockerfile."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        if recipe is not None:
            h.sh(f"cat >{shlex.quote(h.checkout)}/plugins/vs-code/vscode.Dockerfile", user=NAME, input=recipe)
            h.committed("a small image in the place of VS Code's")
        stack_runs.project(h, stack_runs.PROJECT, {"vs-code": {"enabled": True}})
        h.installed = h.install()
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()


@pytest.fixture(scope="module")
def host():
    yield from with_vscode(vscode_code.RECIPE)


@pytest.fixture
def vscode(host):
    """`vscode()`: the file's session, up, with its VS Code, asked for through the web UI server; its first use brings both up. `.name` the container's, `.where` what a driver is told, `.first` what the first request ever
    made there was answered, right after that."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.one = host.runs.start().up()
            place = shlex.quote(host.checkout)
            host.sh(f"systemd-run --user --quiet --unit=web-loopback {place}/.venv/bin/python {place}/drivers/web/main.py --port {PORT}", user=NAME)
        s = host.one
        s.name, s.page = f"claude-sandbox-vscode-{UID}-{s.run}", f"/plugins/vs-code/{s.run}/"
        said = where(host, s)
        assert set(said.get("ok") or ()) == {"host", "port", "secret"}, f"SBX-23: a driver that asks for the run's VS Code is answered {said}"
        s.where, last = said["ok"], []
        if not hasattr(s, "first"):
            s.first = direct(host, s, s.page, {PAGE: s.where["secret"]})
        assert host.until(lambda: last.__setitem__(slice(None), through(host, s.page)) or last[0] == 200, 180, 1), f"WEB-108: the run's VS Code is not answered: {last}\n{log(host)}"
        return s
    return go


def log(host) -> str:
    return host.run("journalctl --user --no-pager -n 20 -u web-loopback; journalctl --no-pager -n 40 -o cat -t claude-sandbox-sandbox", user="root").said[-3000:]


def through(host, path: str, ws: bool = False) -> list:
    return asked(host, "127.0.0.1", PORT, f"127.0.0.1:{PORT}", path, ws)


def where(host, s) -> dict:
    run = container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    place = shlex.quote(host.checkout)
    return json.loads(host.sh(f"{place}/.venv/bin/python - {place} {shlex.quote(run)}", user=NAME, input=WHERE))


def direct(host, s, path: str, headers: dict, user: str = NAME) -> list:
    return json.loads(host.python(DIRECT, json.dumps([s.where["host"], s.where["port"], path, headers]), user=user))


def got(host, s) -> list[dict]:
    """What `code` in the container was asked."""
    return [json.loads(line) for line in host.docker("exec", s.name, "cat", vscode_code.LOG).splitlines()]


def test_WEB_108_WEB_110_WEB_111_vs_code_is_served_through_the_web_ui_from_a_container_of_its_own(host, vscode):
    """WEB-108, WEB-110, WEB-111, SBX-13, SBX-23: VS Code in the run's container answers a request and a WebSocket made to the web UI server under /plugins/vs-code/<RUN_ID>/. The container runs as the user, without a
    capability, on one network, which leads nowhere outside and has no other member; a driver is told the address it has there; Docker publishes no port of it."""
    s = vscode()
    assert s.first[0] == 200, f"SBX-23: a driver was told where it is before it answers: {s.first}"
    status, said = through(host, f"{s.page}?folder=/workspace")
    assert status == 200 and said.startswith(f"GET {s.page}?folder=/workspace "), f"WEB-108: {status} {said[:300]}"
    assert through(host, f"{s.page}ws", ws=True) == [101, vscode_code.WS]
    c = container(host, s.name)
    how = c["HostConfig"]
    assert c["Config"]["User"] == f"{UID}:{GID}" and how["CapDrop"] == ["ALL"] and not how["CapAdd"] and not how["Privileged"], f"WEB-111: {c['Config']['User']} {how['CapDrop']} {how['CapAdd']}"
    status = inside(host, s.name, "import json\nprint(json.dumps(dict(l.split(':', 1) for l in open('/proc/1/status').read().splitlines())))")
    assert int(status["CapEff"], 16) == int(status["CapPrm"], 16) == 0 and set(status["Uid"].split()) == {str(UID)}, f"WEB-111: {status}"
    assert not how["PortBindings"] and not how["PublishAllPorts"] and not any(c["NetworkSettings"]["Ports"].values()), f"WEB-111: it publishes {c['NetworkSettings']['Ports']}"
    [(net, on)] = c["NetworkSettings"]["Networks"].items()
    network = json.loads(host.docker("network", "inspect", net))[0]
    assert [m["Name"] for m in network["Containers"].values()] == [s.name] and network["Internal"], f"WEB-111: {network}"
    assert on["IPAddress"] == s.where["host"], f"SBX-23: a driver is told {s.where['host']}, and the container has {on['IPAddress']}"


def test_WEB_111_NET_05_vs_codes_container_reaches_no_other_and_none_reaches_it(host, vscode):
    """WEB-111, NET-05: from VS Code's container there is no way out and none to the services or to the run's own containers; from those of the run none to VS Code's port."""
    s = vscode()
    others = {name: [e["IPAddress"] for e in container(host, name)["NetworkSettings"]["Networks"].values() if e["IPAddress"]] for name in names(host) if name != s.name}
    ports = {f"claude-sandbox-{service}-1": port for service, port in PORTS.items()}
    services = [f"{a}:{port}" for name, port in ports.items() for a in others.get(name, ())]
    assert services and json.loads(host.python(REACHED, *services))["reached"], f"the check itself: this host reaches no service at {services}"
    host.docker("exec", "--detach", s.agent, "python3", "-m", "http.server", str(LISTENS))  # the stand-in for the agent listens nowhere
    agents = [f"{a}:{LISTENS}" for a in others[s.agent]]
    assert host.until(lambda: json.loads(host.python(REACHED, *agents))["reached"], 60), f"the check itself: this host does not reach the agent's container at any of {agents}"
    found = inside(host, s.name, REACHED, *services, *agents, *(f"{service}:{port}" for service, port in PORTS.items()))
    assert found["reached"] == [] and "00000000" not in found["routes"], f"WEB-111: VS Code's container has a way to {found}"
    at = f"{s.where['host']}:{s.where['port']}"
    assert json.loads(host.python(REACHED, at))["reached"] == [at], "RTM-08: the host does not reach it"
    for name in (s.agent, s.own, s.executor):
        assert inside(host, name, REACHED, at, f"{s.name}:{s.where['port']}")["reached"] == [], f"WEB-111, NET-05: {name} reaches VS Code's port"


def test_WEB_111_vs_codes_container_reaches_what_listens_on_all_of_the_hosts_addresses_and_nothing_on_its_loopback(host, vscode):
    """WEB-111, SEC-113 (accepted until stage 5): two programs of NAME's listen on the host, one on all its addresses, one on its loopback alone. VS Code's container, whose only neighbour is the host, connects to the first at its network's gateway address, and to the second neither there nor at 127.0.0.1, as to the web UI server, which listens on the
    loopback alone too."""
    s = vscode()
    [net] = container(host, s.name)["NetworkSettings"]["Networks"]
    [block] = [ipaddress.ip_network(c["Subnet"]) for c in json.loads(host.docker("network", "inspect", net))[0]["IPAM"]["Config"]]
    [gateway] = [a for a in host.sh("hostname -I").split() if ":" not in a and ipaddress.ip_address(a) in block]  # the host's own address there: some engines leave the one they recorded empty
    for name, address, port in (("open", "0.0.0.0", OPEN), ("loopback", "127.0.0.1", LOOPBACK)):
        host.sh(f"systemd-run --user --quiet --unit=listens-{name} python3 -m http.server --bind {address} {port}", user=NAME)
    try:
        mine = [f"127.0.0.1:{OPEN}", f"127.0.0.1:{LOOPBACK}", f"127.0.0.1:{PORT}", f"{gateway}:{OPEN}"]
        assert host.until(lambda: json.loads(host.python(REACHED, *mine))["reached"] == mine, 60), f"the check itself: this host does not reach each of {mine}"
        assert host.until(lambda: inside(host, s.name, REACHED, f"{gateway}:{OPEN}")["reached"], 60), f"WEB-111: VS Code's container does not reach the host at {gateway}:{OPEN}"
        found = inside(host, s.name, REACHED, *(f"{at}:{port}" for at in (gateway, "127.0.0.1") for port in (LOOPBACK, PORT)))
        assert found["reached"] == [], f"WEB-111: VS Code's container reaches what listens on the host's loopback alone: {found['reached']}"
    finally:
        host.run("systemctl --user stop listens-open listens-loopback", user=NAME)


def test_WEB_116_SEC_113_SEC_114_whoever_asks_without_the_secret_is_answered_403(host, vscode):
    """WEB-116, SEC-113, SEC-114: the port answers every local user, the user themself, root and another, 403 without the secret, a WebSocket too, and VS Code gets none of it; with the secret, 32 bytes, it lets the
    request through. The web UI server's page has it nowhere."""
    s = vscode()
    secret = s.where["secret"]
    assert len(secret) >= 43, "SEC-114: fewer than 32 bytes, in hex or in base64"
    for user in (NAME, "root", "otto"):
        for headers in ({}, {PAGE: secret[::-1] + "x"}, WS):
            status, said = direct(host, s, f"{s.page}?refused-{user}", headers, user)
            assert status == 403, f"WEB-116: {user} with {sorted(headers)}: {status} {said[:300]}"
    status, said = direct(host, s, f"{s.page}?let-in", {PAGE: secret})
    assert status == 200 and "?let-in" in said, f"WEB-116: with the secret: {status} {said[:300]}"
    paths = [g["path"] for g in got(host, s)]
    assert not [p for p in paths if "refused" in p] and [p for p in paths if "let-in" in p], f"WEB-116: VS Code was handed {paths}"
    for path in (s.page, "/api/state", f"/api/projects/{stack_runs.PROJECT}"):
        assert secret not in json.dumps(through(host, path)), f"SEC-114: {path} has the secret"


def test_WEB_142_WEB_114_the_container_has_its_mirror_its_data_and_two_read_only_secrets_alone(host, vscode):
    """WEB-142, WEB-114, SEC-114: mounted in the container are the run's mirror, volumes of the plugin's for the run, and, read-only, the settings that keep workspace trust on and the plugin's program: no directory of
    the run's or of the checkout's, no socket and no token of the services'; its server's secret is in its environment and not on its command line; and the settings cannot be written there."""
    s = vscode()
    c = container(host, s.name)
    # What each is on the host, by its device and inode: Docker is told a path of the broker's.
    listed = host.sh(f"find {HOME}/.agent-workspaces {HOME}/.local/share/claude-sandbox {STATE} -type d -printf '%D:%i %p\\n'").splitlines()
    places = {line.partition(" ")[0]: line.partition(" ")[2] for line in listed}
    found = inside(host, s.name, "import json, os, sys\nprint(json.dumps({at: '%d:%d' % (os.stat(at).st_dev, os.stat(at).st_ino) for at in sys.argv[1:]}))", *(m["Destination"] for m in c["Mounts"]))
    writable, fixed = ({m["Destination"]: places.get(found[m["Destination"]], f"none of the sandbox's: {m['Source']}") for m in c["Mounts"] if m["RW"] is rw} for rw in (True, False))
    own = {at: source for at, source in writable.items() if source.startswith(f"{HOME}/.local/share/claude-sandbox/plugins/vs-code/{s.run}/")}
    assert list(set(writable) - set(own)) == ["/workspace"] and own and writable["/workspace"].startswith(f"{HOME}/.agent-workspaces/") and writable["/workspace"].endswith(f"-{s.run}"), f"WEB-142: writable are {writable}"
    assert len(fixed) == 2 and all(source.startswith(f"{STATE}/sessions/secrets/") for source in fixed.values()), f"WEB-142: read-only are {fixed}"
    given = dict(e.split("=", 1) for e in c["Config"]["Env"])
    assert s.where["secret"] in given.values() and s.where["secret"] not in json.dumps([c["Path"], c["Args"], c["Config"]["Cmd"], c["Config"]["Labels"]]), f"SEC-114: {sorted(given)}"
    assert not re.search(r"(?:driver|executor|holder|plugin:|agent:|container|sibling)[\w:@-]*\.[0-9a-f]{64}", json.dumps(given)) and "CLAUDE_SANDBOX_SERVICES" not in given, f"WEB-142: a service's token is there: {sorted(given)}"
    trust = inside(host, s.name, """import glob, json, os, sys
found = {}
for at in sys.argv[1:]:
    for file in glob.glob(at + "/settings.json"):
        try:
            open(file, "a").close()
            found[file] = "written to"
        except OSError:
            found[file] = json.load(open(file)).get("security.workspace.trust.enabled")
print(json.dumps(found))""", *fixed)
    assert list(trust.values()) == [True], f"WEB-114: {trust}"


def test_SBX_23_JOB_08_the_same_server_answers_once_the_sandbox_service_was_made_anew(host, vscode):
    """SBX-23, JOB-08, NET-07: the sandbox service's container is made anew: the run's VS Code is the one of before, at its address with its secret, and answers through the web UI server; no second container of it was
    started."""
    s = vscode()
    before = container(host, s.name)
    assert "result" in host.ask("stack.restart", container="sandbox")
    answering(host)
    said = []
    assert host.until(lambda: said.__setitem__(slice(None), [where(host, s)]) or "ok" in said[0], 90, 1), f"SBX-23: {said}"
    assert said[0]["ok"] == s.where, "SBX-23: another server, or another secret"
    now = container(host, s.name)
    assert (now["Id"], now["State"]["StartedAt"]) == (before["Id"], before["State"]["StartedAt"]), "SBX-23: another container"
    assert host.until(lambda: through(host, s.page)[0] == 200, 90, 1), f"WEB-110: {through(host, s.page)}\n{log(host)}"


def test_WEB_112_NET_07_vs_code_goes_with_its_session(host, vscode):
    """WEB-112, SBX-14, NET-07, WEB-252: the session is stopped: its VS Code container and that one's network are gone, and the web UI server answers 502 and starts none. (Last: the file's session ends here.)"""
    s = vscode()
    [net] = container(host, s.name)["NetworkSettings"]["Networks"]
    s.stop()
    s.over()
    host.one = None
    assert host.until(lambda: s.name not in names(host), 60), "WEB-112: VS Code's container is there still"
    assert host.until(lambda: net not in host.docker("network", "ls", "--format", "{{.Name}}").split(), 60), "NET-07: its network is there still"
    assert host.until(lambda: through(host, s.page)[0] == 502, 60), f"WEB-252: {through(host, s.page)}"
    assert s.name not in names(host), "WEB-112: started again for a session that has ended"
