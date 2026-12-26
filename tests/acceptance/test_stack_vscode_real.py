"""The real VS Code of a run, of the image the vs-code plugin builds, on the services' stack (test_stack_vscode.py's host and session, without its stand-in): REQUIREMENTS.md › Web UI › VS Code: WEB-108, WEB-110 to WEB-112, WEB-116;
› The sandbox service: SBX-14, SBX-23; SECURITY.md: SEC-114. What only the real one shows: that it starts as the plugin starts it, in a container without a way out; that its page, its files and its editor's WebSocket come through
the program that guards its port, whole; and that nothing of it answers without the secret."""
import hashlib
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import NAME
from acceptance.stack_runs import container, inside, names
from acceptance.test_stack_vscode import PAGE, PORT, WS, direct, through, vscode, with_vscode  # noqa: F401  vscode: the fixture

ASSET = "out/vs/code/browser/workbench/workbench.js"
# VS Code's own first words on its editor's WebSocket (its remote protocol: a message has 13 bytes before it, its kind, two counters and its length): it is told `auth` and answers `sign`. With whoever's python has `websockets`.
EDITOR = r"""
import json, struct, sys
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
url, origin, headers = json.loads(sys.argv[1])
try:
    with connect(url, origin=origin, additional_headers=headers, open_timeout=60, max_size=None) as ws:
        said = json.dumps({"type": "auth", "auth": "0" * 20, "data": "x"}).encode()
        ws.send(struct.pack(">BIII", 2, 0, 0, len(said)) + said)
        got = b""
        while len(got) < 13 or len(got) < 13 + struct.unpack(">I", got[9:13])[0]:
            got += ws.recv(timeout=60)
        print(json.dumps([101, json.loads(got[13:13 + struct.unpack(">I", got[9:13])[0]])]))
except InvalidStatus as e:
    print(json.dumps([e.response.status_code, ""]))
"""
FETCH = r"""
import hashlib, http.client, json, sys
host, port, path, headers = json.loads(sys.argv[1])
c = http.client.HTTPConnection(host, port, timeout=60)
c.request("GET", path, headers=headers)
r = c.getresponse()
print(json.dumps([r.status, hashlib.sha256(r.read()).hexdigest()]))
"""


@pytest.fixture(scope="module")
def host():
    assert stack_host.IMAGE
    yield from with_vscode()


def editor(host, s, at: str, headers: dict) -> list:
    """[status, the server's first message] of the editor's WebSocket at `at` (host:port)."""
    commit = next(e.partition("=")[2] for e in container(host, s.name)["Config"]["Env"] if e.startswith("VSCODE_COMMIT="))
    url = f"ws://{at}{s.page}stable-{commit}?reconnectionToken=0a1b2c3d-0000-4000-8000-000000000001&reconnection=false&skipWebSocketFrames=false"
    return json.loads(host.sh(f"{shlex.quote(host.checkout)}/.venv/bin/python - {shlex.quote(json.dumps([url, f'http://{at}', headers]))}", user=NAME, input=EDITOR))


def test_WEB_110_SBX_23_the_real_vs_code_answers_as_soon_as_it_is_said_to_be_there(host, vscode):  # noqa: F811
    """WEB-110, SBX-23, WEB-108: the plugin's own image is built and VS Code started in it: the first request made where the driver is told it is, right after that, is answered with VS Code's page; so is one through
    the web UI server, on the run's mirror; and the container is on one network, which leads nowhere outside and nobody else is on (WEB-111)."""
    s = vscode()
    assert s.first[0] == 200 and "workbench" in s.first[1], f"SBX-23: the first request was answered {s.first[0]} {s.first[1][:500]}"
    status, said = through(host, f"{s.page}?folder=/workspace")
    assert status == 200 and "workbench" in said and s.page.rstrip("/") in said, f"WEB-108: {status} {said[:500]}"
    [net] = container(host, s.name)["NetworkSettings"]["Networks"]
    network = json.loads(host.docker("network", "inspect", net))[0]
    assert network["Internal"] and [m["Name"] for m in network["Containers"].values()] == [s.name], f"WEB-111: {network}"


def test_WEB_116_WEB_108_the_editors_files_and_its_websocket_come_through_whole(host, vscode):  # noqa: F811
    """WEB-108, WEB-116, SEC-114: with the secret, a script of some MB that VS Code's page names comes byte for byte as the image has it, and VS Code's server answers the editor's first words on its WebSocket: at the
    container's port, and through the web UI server, which adds the secret."""
    s = vscode()
    secret = {PAGE: s.where["secret"]}
    at = f"{s.where['host']}:{s.where['port']}"
    found = re.findall(r"[\"'(](?:https?://[^/\"']+)?(/[^\"'()\s]*?/static)/out/", s.first[1])
    assert found, f"WEB-108: VS Code's page names no script of its own: {s.first[1][:1500]}"
    path = f"{found[0]}/{ASSET}"
    its = inside(host, s.name, """import glob, hashlib, json, sys
[file] = glob.glob("/opt/vscode-cli/serve-web/*/" + sys.argv[1])
print(json.dumps(hashlib.sha256(open(file, "rb").read()).hexdigest()))""", ASSET)
    assert its != hashlib.sha256(b"").hexdigest()
    for way, (host_, port, headers) in {"at its port": (s.where["host"], s.where["port"], secret), "through the web UI": ("127.0.0.1", PORT, {})}.items():
        assert json.loads(host.python(FETCH, json.dumps([host_, port, path, headers]))) == [200, its], f"WEB-108: {way} {path} is not what VS Code has"
    for way, (where, headers) in {"at its port": (at, secret), "through the web UI": (f"127.0.0.1:{PORT}", {})}.items():
        status, said = editor(host, s, where, headers)
        assert status == 101 and said.get("type") == "sign", f"WEB-108: {way} the editor's WebSocket was answered {status} {said}"


def test_WEB_116_SEC_114_the_real_vs_code_answers_nothing_without_the_secret(host, vscode):  # noqa: F811
    """WEB-116, SEC-114: its page, a file of its and the editor's WebSocket, asked at its port without the secret or with another, by the user and by another local user: 403."""
    s = vscode()
    at = f"{s.where['host']}:{s.where['port']}"
    for headers in ({}, {PAGE: "0" * len(s.where["secret"])}):
        for user in (NAME, "otto"):
            for path, more in ((s.page, {}), ("/", {}), (f"{s.page}static/{ASSET}", {}), (f"{s.page}version", {}), (f"{s.page}stable-x", WS)):
                status, said = direct(host, s, path, {**headers, **more}, user)
                assert status == 403 and "workbench" not in said, f"WEB-116: {user} at {path} with {sorted(headers)}: {status} {said[:300]}"
        assert editor(host, s, at, headers) == [403, ""], f"WEB-116: the editor's WebSocket opens with {sorted(headers)}"


def test_WEB_112_SBX_14_the_real_vs_code_ends_with_its_session(host, vscode):  # noqa: F811
    """WEB-112, SBX-14, NET-07: the session is stopped while VS Code serves: its container and its network are gone, and the web UI server answers 502. (Last: the file's session ends here.)"""
    s = vscode()
    [net] = container(host, s.name)["NetworkSettings"]["Networks"]
    s.stop()
    s.over()
    host.one = None
    assert host.until(lambda: s.name not in names(host), 60), "WEB-112: VS Code's container is there still"
    assert host.until(lambda: net not in host.docker("network", "ls", "--format", "{{.Name}}").split(), 60), "NET-07: its network is there still"
    assert host.until(lambda: through(host, s.page)[0] == 502, 60), f"WEB-252: {through(host, s.page)}"
