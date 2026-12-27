"""plugins/vs-code: the run's checkout mirror, its cleanup, and VS Code beside it (host/vscode.py)."""
import asyncio
import importlib.util
import io
import json
import os
import re
import socket
import subprocess
import sys
import types

import pytest
from support.harness import REPO
from support.poll import until

# --- vs-code -----------------------------------------------------------------------

def test_vs_code_has_the_core_mirror_the_runs_workspace(sb, hosted):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    s = hosted("vs-code")
    assert [e for e in s.spec.entries if e.startswith(("mount:", "volume:", "secret:"))] == ["volume:rw:/workspace:workspace/abc123"]
    assert [p.name for p in (sb.home / ".agent-workspaces").iterdir()] == ["repo-20260102-abc123"]
    assert "settings" not in json.loads((REPO / "plugins/vs-code/plugin.json").read_text())


def test_WEB_114_vs_codes_settings_and_its_program_are_files_for_its_container_alone(sb, hosted):
    """Secrets of the sandbox service's, which the plugin's page server finds in plugin_spec: none in the run's container."""
    from support.stages import handed
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    s = hosted("vs-code")
    found = handed(s.spec.siblings, s.env)
    assert list(found) == ["/data/data/User", "/opt/vscode"]
    assert list(found["/opt/vscode"]) == ["vscode.py"]
    program = found["/opt/vscode"]["vscode.py"]
    assert (program if isinstance(program, str) else program.decode()) == (REPO / "plugins/vs-code/host/vscode.py").read_text()
    files = found["/data/data/User"]
    assert list(files) == ["settings.json"]
    assert json.loads(files["settings.json"]) == {"security.workspace.trust.enabled": True, "security.workspace.trust.startupPrompt": "never",
                                                  "security.workspace.trust.banner": "always"}
    assert not any(e.startswith("secret:") for e in s.spec.entries)


def test_vs_code_opens_the_runs_mirror_in_vs_code(sb, viewed):
    sb.config({"plugins": {"vs-code": {"enabled": True}}})
    assert viewed()["servers"]["vs-code"] == [str(REPO / "plugins/vs-code/host/vscode.py")]  # VS Code, on its first use; no path of a mirror


@pytest.fixture
def vscode():
    """vs-code's host/vscode.py, as a module."""
    spec = importlib.util.spec_from_file_location("vscode", REPO / "plugins/vs-code/host/vscode.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GIVEN = {"port": 10000, "secret": "s3cret"}  # its job's input (SEC-114)
SETTINGS = "secret:/data/data/User:sandbox/r-1"  # as plugin_spec has what the plugin passed for the containers beside the sandbox
PROGRAM = "secret:/opt/vscode:sandbox/r-2"


class Handing:
    """The sandbox service as the page server asks it for what it mounts: `.spec` plugin_spec's answer."""
    spec = ["volume:ro:/data:data/proj", SETTINGS, PROGRAM, "volume:ro:/x:plugin/vs-code/0a1b2c/x"]

    def plugin_spec(self, names):
        assert names == ["vs-code"]
        return self.spec

    def plugin_volume(self, name):
        return f"plugin/vs-code/0a1b2c/{name}"

    def workspace_mirror(self):
        return "workspace/0a1b2c"


def test_vscode_runs_in_a_container_of_its_own_with_only_its_runs_mirror(monkeypatch, vscode):
    from interfaces.service.host.helpers import workload
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    request = vscode.run(Handing(), "0a1b2c", workload, **GIVEN)
    mounts = {m["target"]: ([*m["source"].values()][0], m["readonly"]) for m in request["mounts"]}
    own = "plugin/vs-code/0a1b2c"
    assert mounts == {
        "/data": (f"{own}/data", False),
        "/data/data": (f"{own}/server", False),  # on the way to the settings: a mount of its own can't be moved aside
        "/data/data/User": ("sandbox/r-1", True),  # the settings that keep trust on, nothing of which it can write...
        "/data/data/User/globalStorage": (f"{own}/global-storage", False),  # ...but where it keeps its extensions' data
        "/data/data/User/workspaceStorage": (f"{own}/workspace-storage", False),
        "/data/data/User/History": (f"{own}/history", False),
        "/workspace": ("workspace/0a1b2c", False),  # this run's mirror alone
        "/opt/vscode": ("sandbox/r-2", True)}  # its program, no directory of the checkout's, and not the project's data (WEB-142)
    assert len(request["mounts"]) == len(mounts)
    assert request["name"] == f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"  # one for each run
    assert request.pop("host_access") is True and "networks" not in request and "outbound" not in request  # reached by this machine alone (WEB-111)
    assert request["unprivileged"] and request["user"] == f"{os.getuid()}:{os.getgid()}"
    assert request["args"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert request["env"] == {"HOME": "/data", "WEB_PORT": "10000", "WEB_SECRET": "s3cret", "WEB_BASE": "/plugins/vs-code/0a1b2c", "WEB_FOLDER": "/workspace"}
    from orchestration.host import runtime
    runtime.check("workload.run", request)  # a workload the port takes


@pytest.mark.parametrize("spec", [[], ["volume:ro:/data:data/proj"], ["volume:rw:/data/data/User:plugin/vs-code/0a1b2c/x"],
                                  [PROGRAM], [SETTINGS], [SETTINGS, "volume:rw:/opt/vscode:plugin/vs-code/0a1b2c/x"]])
def test_vscode_never_starts_without_the_settings_that_keep_trust_on_and_its_program(monkeypatch, vscode, spec):
    from interfaces.service.host.helpers import workload
    monkeypatch.setenv("WEB_BASE", "/b")
    sandbox = Handing()
    sandbox.spec = spec
    with pytest.raises(SystemExit, match="was not handed VS Code's settings and this program"):
        vscode.run(sandbox, "0a1b2c", workload, **GIVEN)


def test_vscode_settings_are_applied_over_the_ones_already_there(tmp_path, vscode):
    file = tmp_path / "data/Machine/settings.json"
    assert vscode.data(tmp_path) == tmp_path
    assert json.loads(file.read_text()) == {"chat.disableAIFeatures": True}
    file.write_text('{"editor.fontSize": 15, "chat.disableAIFeatures": false}')
    vscode.data(tmp_path)
    assert json.loads(file.read_text()) == {"editor.fontSize": 15, "chat.disableAIFeatures": True}


@pytest.mark.parametrize("planted", ['{\n  // mine\n  "chat.disableAIFeatures": false\n}', "[]", ""])
def test_vscode_settings_it_cannot_read_are_replaced_not_skipped(tmp_path, vscode, planted):
    file = tmp_path / "data/Machine/settings.json"
    file.parent.mkdir(parents=True)
    file.write_text(planted)
    vscode.data(tmp_path)
    assert json.loads(file.read_text()) == {"chat.disableAIFeatures": True}


@pytest.fixture
def asked(monkeypatch, vscode):
    """What vscode.py asks of the sandbox service, recorded: `.runs` (each operation, its fields). `.build` the image's build's answer, `.states` its
    container's each time it is looked at, `.logs` what it has printed as that is asked."""
    did = types.SimpleNamespace(runs=[], build={"exit": 0, "output": ""}, states=["running"] * 3 + ["ended"], logs=["", "Web UI available\nvscode.py: listens\n"])

    def next_of(said):
        value = said.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    class Sandbox(Handing):
        def runtime(self, op, args):
            did.runs.append((op, args))
            if op == "image.build":
                return did.build
            if op == "workload.log":
                return next_of(did.logs)
            return {"state": next_of(did.states), "networks": {"0a1b2c-net": "10.0.0.2"}}

        def register_container(self, spec):
            did.runs.append(("register_container", spec))
            return spec["name"]
    sys.path.insert(0, str(REPO / "src"))
    from interfaces.service.host.sandbox import RunSandbox
    monkeypatch.setattr(RunSandbox, "own", classmethod(lambda cls, env=None: Sandbox()))
    monkeypatch.setattr(vscode, "LOOK", 0)
    monkeypatch.setattr(vscode, "SOON", 0)
    return did


@pytest.fixture
def run_env(monkeypatch):
    """vscode.py's environment for the run 0a1b2c."""
    monkeypatch.setenv("WEB_BASE", "/plugins/vs-code/0a1b2c")
    monkeypatch.setenv("WEB_RUN_ID", "0a1b2c")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(GIVEN)))


def test_vscode_builds_its_image_and_has_its_container_tied_to_the_session_lasting_as_long(run_env, vscode, asked, capsys):
    from interfaces.service.host.helpers import workload
    with pytest.raises(SystemExit) as done:
        vscode.main([])
    name = f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    look, read = (("workload." + op, {"name": name}) for op in ("inspect", "log"))
    assert asked.runs == [("image.build", {"name": "claude-sandbox-vscode", "recipe": dockerfile}),
                          ("register_container", vscode.run(Handing(), "0a1b2c", workload, **GIVEN)), look, read, look, read, look, look]
    assert capsys.readouterr().out == '{"host": "10.0.0.2", "port": 10000}\n'  # once, and only once it listens (SBX-23)
    assert done.value.code == f"vscode.py: the container {name} has ended"  # what the page says where it never listened


def test_SBX_23_vscode_goes_on_looking_whether_it_listens_while_the_sandbox_service_is_away(run_env, vscode, asked, capsys):
    from interfaces.service.host.client import Error
    asked.logs.insert(1, Error("failed", "x"))
    asked.states.insert(1, "running")
    with pytest.raises(SystemExit):
        vscode.main([])
    assert capsys.readouterr().out == '{"host": "10.0.0.2", "port": 10000}\n'


@pytest.mark.parametrize("kind, over", [("not_found", True), ("refused", True), ("failed", False)])
def test_vscode_lasts_while_the_sandbox_service_cannot_say_and_ends_with_the_session(vscode, asked, kind, over):
    """A restart of the service ends no VS Code; a run whose session has ended (refused) or whose container
    is gone does."""
    from interfaces.service.host.client import Error
    from interfaces.service.host.sandbox import RunSandbox
    asked.states = [Error(kind, "x")]
    assert vscode.ended(RunSandbox.own(), "c") is over


def test_vscode_whose_image_does_not_build_says_so_and_starts_nothing(run_env, vscode, asked, capsys):
    asked.build = {"exit": 3, "output": "no such base"}
    with pytest.raises(SystemExit, match="did not build"):
        vscode.main([])
    assert "no such base" in capsys.readouterr().err and [op for op, _ in asked.runs] == ["image.build"]


def test_vscode_serves_nothing_that_is_no_run(run_env, vscode, asked, monkeypatch):
    monkeypatch.setenv("WEB_RUN_ID", "../x")
    with pytest.raises(SystemExit, match="no run id"):
        vscode.main([])
    assert asked.runs == []


# --- in its container: the program that has the port (WEB-116) ----------------------------------------------------

CODE = """#!%s
import json, os, socket, sys, time
with open(%r, "w") as f:
    json.dump({"argv": sys.argv[1:], "env": dict(os.environ)}, f)
given = dict(zip(sys.argv, sys.argv[1:]))
while not os.path.exists(%r):  # it takes its time
    time.sleep(0.01)
s = socket.create_server((given["--host"], int(given["--port"])))
print("Web UI available", flush=True)
while not os.path.exists(%r):
    s.settimeout(0.05)
    try:
        s.accept()
    except TimeoutError:
        pass
sys.exit(3)
"""


def test_WEB_116_SBX_23_the_container_listens_once_vs_code_does_and_ends_as_it_does(tmp_path):
    seen, ready, over = tmp_path / "seen", tmp_path / "ready", tmp_path / "over"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/code").write_text(CODE % (sys.executable, str(seen), str(ready), str(over)))
    (tmp_path / "bin/code").chmod(0o755)
    program = tmp_path / "vscode.py"  # its data directory: this test's
    program.write_text((REPO / "plugins/vs-code/host/vscode.py").read_text().replace('Path("/data")', f"Path({str(tmp_path)!r})"))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {"PATH": f"{tmp_path}/bin", "WEB_PORT": str(port), "WEB_SECRET": "s3cret", "WEB_BASE": "/plugins/vs-code/0a1b2c", "WEB_FOLDER": "/workspace", "VSCODE_COMMIT": "abc"}
    proc = subprocess.Popen([sys.executable, str(program), "--serve"], env=env, stdout=subprocess.PIPE, text=True)
    try:
        assert until(seen.exists)
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), 5)
        ready.touch()
        assert "vscode.py: listens" in (proc.stdout.readline().strip(), proc.stdout.readline().strip())
        with socket.create_connection(("127.0.0.1", port), 5) as c:
            c.sendall(b"GET / HTTP/1.1\r\n\r\n")
            assert c.recv(100).startswith(b"HTTP/1.1 403 ")
        over.touch()
        assert proc.wait(20) == 3
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
    said = json.loads(seen.read_text())
    inner = said["argv"][said["argv"].index("--port") + 1]
    assert inner != str(port) and "WEB_SECRET" not in said["env"]
    assert said["argv"] == ["serve-web", "--host", "127.0.0.1", "--port", inner, "--without-connection-token", "--server-base-path", "/plugins/vs-code/0a1b2c",
                            "--server-data-dir", str(tmp_path), "--cli-data-dir", "/opt/vscode-cli", "--commit-id", "abc", "--default-folder", "/workspace",
                            "--accept-server-license-terms"]
    assert json.loads((tmp_path / "data/Machine/settings.json").read_text()) == {"chat.disableAIFeatures": True}


ANSWER = b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nhello"
CARRIED = b"X-Claude-Sandbox-Page: s3cret\r\n"


@pytest.fixture
def guarded(vscode):
    """`guarded(sent, answer)`: what whoever sends the bytes `sent` to the container's port is answered, all of it, and what VS Code got, None where nobody
    connected to it. VS Code answers `answer` once it has a head, reads nothing more, and is there until whoever asked has the answer; after a 101, it
    answers each piece in capitals until its other side ends."""

    def go(sent, answer=ANSWER, needs=b"\r\n\r\n"):
        got = []

        async def code(reader, writer, answered):
            got.append(b"")
            while needs not in got[0]:
                if not (piece := await reader.read(1 << 16)):
                    break
                got[0] += piece
            writer.write(answer)
            if b" 101 " in answer:
                while piece := await reader.read(1 << 16):
                    got[0] += piece
                    writer.write(piece.upper())
            else:  # closed with some of the request unread, the connection would be reset, and the answer on its way lost with it
                writer.write_eof()
                await answered.wait()
            writer.close()

        async def ask():
            answered = asyncio.Event()
            small = socket.socket()
            small.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 12)  # what VS Code does not read, the kernel does not take for it either
            small.bind(("127.0.0.1", 0))
            inner = await asyncio.start_server(lambda r, w: code(r, w, answered), sock=small)
            port = inner.sockets[0].getsockname()[1]
            outer = await asyncio.start_server(lambda r, w: vscode.guard(b"s3cret", port, r, w), "127.0.0.1", 0, limit=vscode.BLOCK)
            async with inner, outer, asyncio.timeout(20):
                reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
                try:
                    pieces = [sent] if isinstance(sent, bytes) else sent
                    said = b""
                    for n, piece in enumerate(pieces):
                        if n:  # the first was answered
                            said += await reader.read(1 << 16)
                        writer.write(piece)
                        await writer.drain()
                    if n := len(pieces) - 1:
                        while not said.endswith(pieces[n].upper()):
                            said += await reader.readexactly(1)
                    else:
                        said = await reader.read()
                finally:
                    answered.set()
                writer.close()
                await writer.wait_closed()
            return said
        said = asyncio.run(ask())
        return said, got[0] if got else None
    return go


def test_WEB_116_a_request_with_the_secret_comes_to_vs_code_without_it_and_its_answer_back(guarded):
    said, got = guarded(b"GET /b/?x=1 HTTP/1.1\r\nHost: me\r\nConnection: keep-alive\r\nx-claude-sandbox-PAGE:  s3cret \r\nCookie: a=b\r\n\r\n")
    assert said == ANSWER and got == b"GET /b/?x=1 HTTP/1.1\r\nHost: me\r\nCookie: a=b\r\nConnection: close\r\n\r\n"


@pytest.mark.parametrize("carried", [b"", b"X-Claude-Sandbox-Page: \r\n", b"X-Claude-Sandbox-Page: s3cre\r\n", b"X-Claude-Sandbox-Page: s3crets\r\n", b"X-Claude-Sandbox-Page: S3CRET\r\n",
                                     CARRIED * 2, b"X-Claude-Sandbox-Page: x\r\n" + CARRIED, b"X-Claude-Sandbox-Page : s3cret\r\n", b"X: 1\n" + CARRIED, b"Cookie: X-Claude-Sandbox-Page=s3cret\r\n",
                                     b"X: " + b"x" * (1 << 17) + b"\r\n" + CARRIED],
                         ids=["none", "an empty one", "a part", "more", "capitals", "twice", "another first", "a space before the colon", "after a bare line's end", "a cookie", "too long a head"])
@pytest.mark.parametrize("kind", [b"", b"Connection: Upgrade\r\nUpgrade: websocket\r\n"], ids=["a request", "a WebSocket"])
def test_WEB_116_any_other_is_answered_403_and_vs_code_hears_nothing_of_it(guarded, carried, kind):
    said, got = guarded(b"POST /b/ HTTP/1.1\r\nHost: me\r\nContent-Length: 4\r\n" + kind + carried + b"\r\nbody")
    assert said.startswith(b"HTTP/1.1 403 ") and got is None


@pytest.mark.parametrize("framed", [b"Content-Length: 4\r\nTransfer-Encoding: chunked\r\n", b"Content-Length: 4\r\nContent-Length: 5\r\n", b"Content-Length: +4\r\n", b"Transfer-Encoding: gzip, chunked\r\n",
                                    b"no header\r\n", b" folded: x\r\n", b"X: a\nY: b\r\n"])
def test_WEB_116_one_that_could_be_read_two_ways_is_none(guarded, framed):
    """Though it carries the secret: VS Code could take its rest for a request of its own, which nobody looked at."""
    said, got = guarded(b"POST /b/ HTTP/1.1\r\n" + CARRIED + framed + b"\r\nbody")
    assert said.startswith(b"HTTP/1.1 400 ") and got is None


BODIES = {"a length": (b"Content-Length: 4\r\n\r\nbody", b"body"), "chunks": (b"Transfer-Encoding: chunked\r\n\r\n2\r\nbo\r\n2\r\ndy\r\n0\r\n\r\n", b"0\r\n\r\n"), "none": (b"\r\n", b"\r\n\r\n")}


@pytest.mark.parametrize("rest, needs", BODIES.values(), ids=BODIES)
def test_WEB_116_what_follows_a_request_on_its_connection_never_comes_to_vs_code(guarded, rest, needs):
    """With the secret or without it: one request a connection, with its body and no byte more."""
    said, got = guarded(b"POST /b/ HTTP/1.1\r\n" + CARRIED + rest + b"GET /b/?second HTTP/1.1\r\n" + CARRIED + b"\r\n", needs=needs)
    assert said == ANSWER and b"second" not in got and got.partition(b"\r\n\r\n")[2] == rest.partition(b"\r\n\r\n")[2]


def test_a_large_body_vs_code_does_not_read_costs_no_answer(guarded):
    said, _ = guarded(b"POST /b/ HTTP/1.1\r\n" + CARRIED + b"Content-Length: 3000000\r\n\r\n" + b"x" * 3_000_000)
    assert said == ANSWER


@pytest.mark.parametrize("chunk", [b"0x4\r\nbody\r\n0\r\n\r\n", b"4;x=y\r\nbody\r\n0\r\n\r\n", b"4\r\nbodyxx0\r\n\r\n"])
def test_a_chunk_that_is_none_ends_the_connection(guarded, chunk):
    said, got = guarded(b"POST /b/ HTTP/1.1\r\n" + CARRIED + b"Transfer-Encoding: chunked\r\n\r\n" + chunk + b"GET /b/?second HTTP/1.1\r\n\r\n", needs=b"0\r\n\r\n")
    assert said == b"" and b"second" not in (got or b"")


def test_a_websocket_passes_both_ways_once_vs_code_took_it_up(guarded):
    up = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n"
    said, got = guarded([b"GET /b/ws HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n" + CARRIED + b"\r\n", b"frames"], answer=up)
    assert said == up + b"FRAMES" and got == b"GET /b/ws HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nframes"


def test_WEB_116_after_a_websocket_vs_code_refused_nothing_more_comes_to_it(guarded):
    no = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"
    said, got = guarded(b"GET /b/ws HTTP/1.1\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n" + CARRIED + b"\r\nGET /b/?second HTTP/1.1\r\n\r\n", answer=no)
    assert said == no and b"second" not in got


def test_whoever_sends_no_whole_head_in_time_is_let_go(guarded, vscode, monkeypatch):
    monkeypatch.setattr(vscode, "HEAD", 1)
    assert guarded(b"GET /b/ HTTP/1.1\r\n" + CARRIED) == (b"", None)


def test_WEB_111_its_description_does_not_say_that_its_network_leads_nowhere():
    """Over it the container reaches what the host serves on all its addresses."""
    said = json.loads((REPO / "plugins/vs-code/plugin.json").read_text())["description"]
    assert "leads nowhere" not in said and "to nothing outside but what this machine serves on all its addresses" in said


def test_vscode_image_pins_and_checks_the_cli_and_its_server():
    dockerfile = (REPO / "plugins/vs-code/vscode.Dockerfile").read_text()
    assert "build=stable" not in dockerfile and "latest" not in dockerfile  # no moving release
    assert re.search(r"ENV VSCODE_COMMIT=[0-9a-f]{40}\n", dockerfile)
    assert "sha256sum -c" in dockerfile and len(re.findall(r"_sha=[0-9a-f]{64}", dockerfile)) == 4
    assert "/opt/vscode-cli/serve-web/$VSCODE_COMMIT" in dockerfile  # where serve-web finds it, offline
