"""An agent's command in a container of its own (SBX-57), played on this machine: what the driver interface's jobs ask the sandbox service for, for tests that are not about the container.

    agent_command(command, env, login, build)     in the place of interfaces.service.host.sandbox's: the command run beside the test, in a home of its own that has the
                                                  login file alone; its events, and its input, as that stream's. `$PLAYED/build`, where it is there: the image's build, a text
    Kept(token)                                   in the place of interfaces.service.host.agent's AgentService: the one login that it keeps is the file `kept-login` in HOME, and what
                                                  was asked about its lock is in the file `asked` beside it"""
import base64
import contextlib
import os
import subprocess
import tempfile
from pathlib import Path


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Played:
    def __init__(self, command, env, login, build):
        self.home = tempfile.TemporaryDirectory()
        self.login = Path(self.home.name) / login["path"]
        self.login.parent.mkdir(parents=True, exist_ok=True)
        if "data" in login:
            self.login.write_bytes(base64.b64decode(login["data"]))
        self.build = build
        self.proc = subprocess.Popen(command, env={"PATH": os.environ["PATH"], "HOME": self.home.name, **env}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def send(self, message) -> bool:
        self.proc.stdin.write(base64.b64decode(message["in"]))
        self.proc.stdin.flush()
        return True

    def __iter__(self):
        yield {"ok": {}}
        building = Path(os.environ.get("PLAYED", "/nowhere")) / "build"
        if building.exists():
            yield {"event": {"build": b64(building.read_bytes())}}
        while data := os.read(self.proc.stdout.fileno(), 1 << 16):
            yield {"event": {"out": b64(data)}}
        yield {"event": {"exit": self.proc.wait(), **({"login": b64(self.login.read_bytes())} if self.login.exists() else {})}}
        yield {"end": True}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.proc.kill()
        self.proc.wait()
        self.home.cleanup()


def agent_command(command, env, login, build=False, environ=None) -> Played:
    return Played(command, env, login, build)


class Kept:
    def __init__(self, token=None, env=None):
        self.file, self.asked = Path(os.environ["HOME"], "kept-login"), Path(os.environ["HOME"], "asked")

    def _note(self, what: str) -> None:
        with open(self.asked, "a") as f:
            f.write(f"{what}\n")

    def agent_login(self) -> dict:
        return {"login": self.file.read_text() if self.file.exists() else None, "version": "1"}

    @contextlib.contextmanager
    def login_lock(self):
        self._note("lock")
        yield self
        self._note("unlocked")

    def agent_login_put(self, login: str) -> dict:
        self._note("put")
        self.file.write_text(login)
        return {"version": "2"}
