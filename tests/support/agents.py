"""What the agents' tests share: a chat bridge run under `node` against the SDKs' stand-ins, and a models API that redirects."""
import contextlib
import http.server
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest
from support.harness import REPO

RS = "\x1e"


def sdk(agent) -> Path:
    """The stand-in for the agent's SDK, beside its tests: a node_modules/, the variable that names its CLI (env.json) and, where it has one, more.mjs (wrapped_sdk)."""
    return REPO / "agents" / agent / "tests/sdk"


def cli(agent) -> dict:
    """The variable that names the agent's CLI, whose value is a file of its stand-in's where there is one of that name."""
    return {name: str(sdk(agent) / at) if (sdk(agent) / at).is_file() else at for name, at in json.loads((sdk(agent) / "env.json").read_text()).items()}


class Bridge:
    """One run of a bridge: `say` sends it a command, `until` reads its events up to one."""

    def __init__(self, agent, tmp, script, **env):
        self.log = tmp / "log"
        self.log.write_text("")
        (tmp / "script").write_text(json.dumps(script))
        (tmp / "work").mkdir(exist_ok=True)
        self.proc = subprocess.Popen(
            ["node", REPO / f"agents/{agent}/chat.mjs"], cwd=tmp / "work", text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={"PATH": os.environ["PATH"], "HOME": str(tmp), "RUN_ID": "0a1b2c",
                 "SANDBOX_LIB": str(REPO / "src"), "AGENT_SDK_DIR": str(sdk(agent)), **cli(agent),
                 "FAKE_LOG": str(self.log), "FAKE_SCRIPT": str(tmp / "script"), **env})
        self.events = []

    def say(self, **command):
        self.proc.stdin.write(json.dumps(command) + "\n")
        self.proc.stdin.flush()

    def until(self, test):
        for line in self.proc.stdout:
            assert line.startswith(RS), f"not an event: {line!r}"  # stdout is the wire, and nothing else
            self.events.append(json.loads(line[1:]))
            if test(self.events[-1]):
                return self.events[-1]
        raise AssertionError(f"it ended first:\n{self.events}\n{self.proc.stderr.read()}")

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def close(self):
        self.proc.stdin.close()
        assert self.proc.wait(10) == 0, self.proc.stderr.read()


@pytest.fixture
def bridge():
    """Bridge(agent, tmp, script, **env): agents/<agent>/chat.mjs started in tmp/work, its SDK
    (the agent's tests/sdk) answering each prompt with the messages in script."""
    return Bridge


@pytest.fixture
def wrapped_sdk(tmp_path):
    """An AGENT_SDK_DIR whose SDKs are the stand-ins with a little more they can be made to say."""
    root = tmp_path / "sdk"
    for more in sorted(REPO.glob("agents/*/tests/sdk/more.mjs")):
        packages = more.parent / "node_modules"
        [name] = [str(p.parent.relative_to(packages)) for p in packages.glob("*/*/package.json")]
        code = more.read_text().replace("SDK/", f"{packages}/")
        pkg = root / "node_modules" / name
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": name, "type": "module", "exports": {".": "./index.mjs"}}))
        (pkg / "index.mjs").write_text(code)
    return str(root)


@contextlib.contextmanager
def redirecting():
    """A server that answers 302 to a second one, and what each was asked: (first's URL, asked)."""
    asked = {"first": [], "second": []}

    def handler(name, answer):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked[name].append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                answer(self)

            def log_message(self, *args):
                pass
        return H

    def ok(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.end_headers()
        h.wfile.write(b'{"data": [{"id": "elsewhere"}]}')

    second = http.server.HTTPServer(("127.0.0.1", 0), handler("second", ok))

    def moved(h):
        h.send_response(302)
        h.send_header("Location", f"http://127.0.0.1:{second.server_port}/models")
        h.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), handler("first", moved))
    for server in (first, second):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{first.server_port}", asked
    finally:
        for server in (first, second):
            server.shutdown()
            server.server_close()


def auth_file(sb, entries):
    """In a settings directory of its own, beside HOME: nothing in it is read for an agent (USR-04)."""
    path = sb.tmp / "settings/auth.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(entries))
    path.chmod(0o600)
    return path


def keep_login(home, agent, login) -> None:
    """The agent service of that home keeps this login of the agent (AGS-08), as a sign-in left it."""
    from orchestration.host.storage import Storage
    data = login if isinstance(login, str) else json.dumps(login)
    Storage("agent", {"logins": ("blob", 1)}, {"HOME": str(home)}).ask("blob.put", {"collection": "logins", "key": [agent], "data": data.encode()})


@pytest.fixture
def kept_login(monkeypatch):
    """What a provider asks the agent service for its login (interfaces/service/host/provider.py: kept(), login()), stood in for: `.text` the one that is kept, `.version` its version, `.puts` those that
    were put in its place, `.locked()` whether its lock is held now, `.waiting` how many wait for that; `.down` has it refuse to keep another."""
    from interfaces.service.host import provider
    lock = threading.Lock()

    class Kept:
        text, waiting, down = None, 0, False

        def __init__(self):
            self.puts, self.lock, self.locked = [], lock, lock.locked

        @property
        def version(self):
            return None if self.text is None else f"v{hash(self.text)}"
    its = Kept()

    class Login:
        def __init__(self):
            its.waiting += 1
            lock.acquire()
            its.waiting -= 1
            self.text, self.version = its.text, its.version

        def put(self, text):
            assert lock.locked()
            if its.down:
                raise RuntimeError("the agent service does not answer")
            its.puts.append(text)
            its.text = text
            self.version = its.version

        def __enter__(self):
            return self

        def __exit__(self, *_):
            lock.release()
    monkeypatch.setattr(provider, "login", Login)
    monkeypatch.setattr(provider, "kept", lambda: {"login": its.text, "version": its.version})
    monkeypatch.setattr(provider, "in_job", True)
    return its
