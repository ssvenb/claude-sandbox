#!/usr/bin/env python3
"""VS Code in the browser (`code serve-web`), for opening a run's mirrored checkout: the server the
web server has started on first use for each run and relays /plugins/vs-code/<run id>/ to (its server,
api.server in ../plugin.py), under the base path WEB_BASE.

VS Code in a browser is a shell, and the folder it opens is the agent's: its .vscode/ and
.git/config run code once trusted or used. So it runs in a container of its own (../vscode.Dockerfile),
one for each run, not on this machine: as you (so the mirror stays yours), with no capabilities, on a
network that only this machine's processes reach it on (WEB-111), and nothing mounted but that run's mirror, the plugin's own volumes for the run (SBX-37), the settings
that keep workspace trust on and this program (a read-only secret each, WEB-114). Its terminal, tasks and git are a
shell in there. It runs without a connection token (the server refuses its token cookie on any
navigation another origin started, so none would survive): every local user reaches its port, so this program has the port, in there,
and hands VS Code, on the container's loopback, the requests alone that carry the secret the web server adds (WEB-116).

`vscode.py` is handed that port and secret on its input, starts the run's container (WEB_RUN_ID), building its image first, as one tied to
the run's session, which the sandbox service removes it with (SBX-13), says where it is reached once it listens (SBX-23), and lasts as long as it does;
inside, `vscode.py --serve` applies MACHINE, starts `code serve-web` and guards it. The volumes are kept for a resumed run until the
run is deleted for good, when the sandbox service removes them (WEB-112).
"""
import asyncio
import contextlib
import hmac
import json
import os
import re
import socket
import sys
import time
from pathlib import Path

# Settings every VS Code tab gets. Copilot's chat pane has no place here: the agent works in the
# sandbox, VS Code is for reading and editing what it did. Applied over what is there on each start.
MACHINE = {"chat.disableAIFeatures": True}
# The user's settings, a secret the plugin's hook passed (../plugin.py): their whole folder, read-only, so nothing in VS Code
# can turn workspace trust off (WEB-114).
USER_DIR = "/data/data/User"
# The plugin's volumes and where each is in the container: the server's data directory; the directory on the way to the
# user's settings, a mount point of its own, for one can't be renamed: else the container would move it aside and write
# another; and what VS Code itself writes in the settings' folder: its extensions' storage and the files' history.
VOLUMES = {"data": "/data", "server": "/data/data", "global-storage": f"{USER_DIR}/globalStorage",
           "workspace-storage": f"{USER_DIR}/workspaceStorage", "history": f"{USER_DIR}/History"}
PROGRAM_DIR = "/opt/vscode"  # this program, a secret the plugin's hook passed too
FOLDER = "/workspace"
IMAGE = "claude-sandbox-vscode"
LOOK = 2  # seconds between two looks at whether the container still runs
SOON = 0.5  # and at whether it listens yet
LISTENS = "vscode.py: listens"  # the line it prints in the container once it does
PAGE = b"x-claude-sandbox-page"  # the header a request has the secret in (SEC-114)
HEADER = re.compile(rb"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*([^\r\n\0]*)")  # a header's line, as every reader of HTTP takes it
CHUNK = re.compile(rb"([0-9a-fA-F]{1,15})\r\n")  # the line before each chunk of a body
HEAD = 10  # seconds a request's head may take to come
LINGER = 5  # seconds whoever was answered has to go
BLOCK = 1 << 16


def data(data):
    """VS Code's data directory (extensions, settings), with MACHINE applied over what is already
    there: other settings changed in VS Code itself are kept, a file that is not plain JSON (one
    with comments) is replaced. Run in the container: the directory is its to write, so this machine
    never follows what it planted there."""
    file = data / "data/Machine/settings.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        settings = json.loads(file.read_text())
    except (FileNotFoundError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    if not file.exists() or settings | MACHINE != settings:
        file.write_text(json.dumps(settings | MACHINE, indent=2) + "\n")
    return data


def name(run_id):
    return f"{IMAGE}-{os.getuid()}-{run_id}"


def volume(name, target, readonly=False):
    return {"source": {"volume": name}, "target": str(target), "readonly": readonly}


def run(sandbox, run_id, workload, port, secret):
    """The run's VS Code container, a workload of the runtime port. The mirror is its /workspace, as it is the agent's, and the
    folder it opens."""
    # Of what the plugin passed for it, its settings and its program alone: the project's data, in there too, is none of its business (WEB-142).
    passed = {m["target"]: m for m in workload(sandbox.plugin_spec(["vs-code"]))["mounts"] if m["target"] in (USER_DIR, PROGRAM_DIR) and m["readonly"]}
    if len(passed) < 2:  # never without the settings: VS Code would ask to trust the folder
        sys.exit("vscode.py: the run was not handed VS Code's settings and this program")
    return {"name": name(run_id), "image": IMAGE, "cleanup": True, "reaper": True,
            "user": f"{os.getuid()}:{os.getgid()}", "unprivileged": True, "host_access": True,
            "env": {"HOME": "/data", "WEB_PORT": str(port), "WEB_SECRET": secret, "WEB_BASE": os.environ["WEB_BASE"],
                    "WEB_FOLDER": FOLDER},
            "mounts": [*(volume(sandbox.plugin_volume(v), at) for v, at in VOLUMES.items()),
                       *passed.values(),
                       volume(sandbox.workspace_mirror(), FOLDER)],
            "args": ["python3", f"{PROGRAM_DIR}/vscode.py", "--serve"]}


def ended(sandbox, container):
    """Whether the container has ended, or is gone; not while the sandbox service cannot say (it restarts)."""
    from interfaces.service.host.client import Error
    try:
        return sandbox.runtime("workload.inspect", {"name": container})["state"] == "ended"
    except Error as e:
        return e.kind in ("not_found", "refused")  # refused: the run's session has ended, and its container with it


def reached(sandbox, container):
    """The container's address once it says that it listens there; None until then."""
    from interfaces.service.host.client import Error
    try:
        if LISTENS not in sandbox.runtime("workload.log", {"name": container}).splitlines():
            return None
        return next(filter(None, sandbox.runtime("workload.inspect", {"name": container})["networks"].values()), None)
    except Error:
        return None


# --- in the container ---------------------------------------------------------------------------------------

async def serve():
    """VS Code on the container's loopback, its server unpacked in the image (no network), and this program at WEB_PORT before it, which listens only
    once VS Code accepts connections: until VS Code ends, whose exit status it answers."""
    front = socket.socket()
    front.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    front.bind(("", int(os.environ["WEB_PORT"])))
    with socket.socket() as free:  # after `front`, so another port than that
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    secret = os.environ.pop("WEB_SECRET").encode()  # not in the environment of VS Code, whose terminals would have it
    code = await asyncio.create_subprocess_exec(
        "code", "serve-web", "--host", "127.0.0.1", "--port", str(port),
        "--without-connection-token", "--server-base-path", os.environ["WEB_BASE"],
        "--server-data-dir", str(data(Path("/data"))), "--cli-data-dir", "/opt/vscode-cli",
        "--commit-id", os.environ["VSCODE_COMMIT"], "--default-folder", os.environ["WEB_FOLDER"],
        "--accept-server-license-terms")
    while code.returncode is None:
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.1)
            continue
        writer.close()
        await asyncio.start_server(lambda r, w: guard(secret, port, r, w), sock=front, limit=BLOCK)
        print(LISTENS, flush=True)
        break
    return await code.wait()


async def guard(secret, port, reader, writer):
    """Whoever connects to the container's port: one request a connection, so that each is looked at (WEB-116)."""
    try:
        try:
            async with asyncio.timeout(HEAD):
                head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.LimitOverrunError:
            head = b""
        first, *lines = head.removesuffix(b"\r\n\r\n").split(b"\r\n")
        headers = [(m[1].lower(), m[2].rstrip(b" \t"), m[0]) for m in map(HEADER.fullmatch, lines) if m]
        carried = [value for name, value, _ in headers if name == PAGE]
        if len(carried) != 1 or not hmac.compare_digest(carried[0], secret):
            return refuse(writer, b"403 Forbidden")
        length, coding = ([value.lower() for name, value, _ in headers if name == of] for of in (b"content-length", b"transfer-encoding"))
        # What two readers could take for two different requests is none.
        if len(headers) != len(lines) or re.search(rb"[\r\n\0]", first) or len(length) + len(coding) > 1 or coding not in ([], [b"chunked"]) or not all(map(bytes.isdigit, length)):
            return refuse(writer, b"400 Bad Request")
        upgrade = any(name == b"upgrade" for name, _, _ in headers)
        kept = [line for name, _, line in headers if name != PAGE and (upgrade or name != b"connection")]
        head = b"\r\n".join([first, *kept, *([] if upgrade else [b"Connection: close"]), b"", b""])
        await relay(port, head, body(reader, int(length[0]) if length else 0, bool(coding)), upgrade, reader, writer)
    except (OSError, EOFError, ValueError, asyncio.LimitOverrunError):
        pass  # either side went, or what came is no request
    finally:
        await leave(reader, writer)


def refuse(writer, status):
    writer.write(b"HTTP/1.1 %s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % status)


async def leave(reader, writer):
    """The connection ended once whoever asked has gone: ended with something of theirs unread, it would be reset, and the answer lost."""
    with contextlib.suppress(OSError):
        writer.write_eof()
        async with asyncio.timeout(LINGER):
            while await reader.read(BLOCK):
                pass
    writer.close()


async def body(reader, length, chunked):
    """A request's body, piece by piece, and nothing of what comes after it."""
    while True:
        if chunked:
            line = await reader.readuntil(b"\r\n")
            if not (size := CHUNK.fullmatch(line)):
                raise ValueError("no chunk")
            length = left = int(size[1], 16)
            yield line
        else:
            left = length
        while left:
            if not (piece := await reader.read(min(left, BLOCK))):
                raise EOFError
            left -= len(piece)
            yield piece
        if not chunked:
            return
        if await reader.readexactly(2) != b"\r\n":
            raise ValueError("no end of a chunk")
        yield b"\r\n"
        if not length:
            return


async def relay(port, head, sent, upgrade, reader, writer):
    """The request `head` and its body `sent` to VS Code, and its answer back; where VS Code takes up a WebSocket, all that follows, both ways."""
    theirs, ours = await asyncio.open_connection("127.0.0.1", port, limit=BLOCK)
    switched = asyncio.get_running_loop().create_future()
    if not upgrade:
        switched.set_result(False)

    async def hand(piece):
        with contextlib.suppress(OSError):  # it takes no more, but may have answered
            ours.write(piece)
            await ours.drain()

    async def up():
        await hand(head)
        async for piece in sent:
            await hand(piece)
        through = await switched
        while piece := await reader.read(BLOCK):  # until whoever asked goes; what else they send after a request is nobody's
            if through:
                await hand(piece)

    async def down():
        if upgrade:
            answer = await theirs.readuntil(b"\r\n\r\n")
            writer.write(answer)
            switched.set_result(answer[9:12] == b"101")
        while piece := await theirs.read(BLOCK):
            writer.write(piece)
            await writer.drain()

    ways = [asyncio.ensure_future(way()) for way in (up, down)]
    try:
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)
        ours.close()


def main(argv):
    if argv == ["--serve"]:
        sys.exit(asyncio.run(serve()))
    run_id = os.environ.get("WEB_RUN_ID", "")
    if not re.fullmatch(r"[0-9a-f]{6}", run_id):
        sys.exit(f"vscode.py: no run id in WEB_RUN_ID ({run_id!r})")
    given = json.load(sys.stdin)
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parents[2] / "src"))
    from common.host import say
    from interfaces.service.host.client import Error
    from interfaces.service.host.helpers import workload
    from interfaces.service.host.sandbox import RunSandbox
    try:
        sandbox = RunSandbox.own()
        built = sandbox.runtime("image.build", {"name": IMAGE, "recipe": (here.parent / "vscode.Dockerfile").read_text()})
        if built["exit"]:
            say(built["output"], file=sys.stderr)
            sys.exit(f"vscode.py: the image {IMAGE} did not build")
        container = sandbox.register_container(run(sandbox, run_id, workload, **given))
    except Error as e:
        sys.exit(f"vscode.py: {e.message}")
    said = False
    while not ended(sandbox, container):
        if not said and (address := reached(sandbox, container)):
            print(json.dumps({"host": address, "port": given["port"]}), flush=True)
            said = True
        time.sleep(LOOK if said else SOON)
    sys.exit(f"vscode.py: the container {container} has ended")


if __name__ == "__main__":
    main(sys.argv[1:])
