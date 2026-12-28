"""The containers of the plugins' processes (REQUIREMENTS.md › The sandbox service: SBX-38, SBX-39) in a stand-in Docker, for the tests of a plugin or of the sandbox service that have no host of their own: each runs its program as a process of this machine (plugin_docker.py). What a real
Docker does with one is tests/real/acceptance/stack/test_stack_plugin_processes.py's.

    containers = PluginContainers(sb)          after `sb.docker(…)`, whose `docker` it takes the place of
      .started(run_id="", name="")             each such container that was started, in their order, of the run and of the process `name` alone: a Container
      .one(run_id, name)                       the last of them; the test fails, saying which there are, where there is none
    Container  .name, .id, .body               as Docker was asked for it; .run, .session whose it is; .of `<plugin>-<name>`
               .address                        its own, where its program listens
               .handed                         the directory of its secret: {file: text} is .secret()
               .runs(), .exit()                whether its program runs; its exit status once it has ended; .there() whether Docker has it still
               .kill(signum=9)                 the signal from somebody else, at once
               .log()                          what it printed
    names_env(**names)                         what a Python process is to have in its environment to find each name at an address, as a container on the same network does

Pinned from ARCHITECTURE.md (part 4.4): the container's name, `claude-sandbox-plugin-<session>-<plugin>-<name>`; its secret at /run/claude-sandbox with `token` and `secret`. A program looks for the secret where SANDBOX_HANDED says and, without it, at that path."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from support.harness import FakeDocker, fake_engine

HERE = Path(__file__).resolve().parent
NAMED = re.compile(r"claude-sandbox-plugin-([0-9a-f]+)-(.+)")
RUN = "claude-sandbox.run"  # the label whose run a container is


class Container:
    def __init__(self, docker: Path, engine: str, kept: dict):
        self.docker, self.engine = docker, engine
        self.name, self.id, self.body, self.address = kept["name"], kept["id"], kept["body"], kept["address"]
        self.session, self.of = NAMED.fullmatch(self.name).groups()
        self.run = self.body["Labels"].get(RUN, "")

    def _now(self) -> dict | None:
        return next((c for c in json.loads((self.docker / "containers.json").read_text()) if c["Id"] == self.id), None)

    def there(self) -> bool:
        return self._now() is not None

    def exit(self) -> int | None:
        file = self.docker / f"exit-{self.id}"
        text = file.read_text() if file.exists() else ""
        return int(text) if text else None

    def runs(self) -> bool:
        now = self._now()
        return now is not None and bool(now["State"].get("Running")) and self.exit() is None

    @property
    def handed(self) -> Path:
        found = [b.rsplit(":", 2) for b in self.body["HostConfig"].get("Binds") or [] if b.rsplit(":", 2)[1] == "/run/claude-sandbox"]
        assert len(found) == 1 and found[0][2] == "ro", f"SBX-38: {self.name} has no secret of its own, read-only, at /run/claude-sandbox: {self.body['HostConfig'].get('Binds')}"
        return Path(found[0][0])

    def secret(self) -> dict:
        return {p.name: p.read_text(errors="replace") for p in self.handed.iterdir() if p.is_file()}

    def kill(self, signum: int = 9) -> None:
        fake_engine.ask(self.engine, self.id, "kill", signal=signum)

    def log(self) -> str:
        file = self.docker / f"log-{self.id}"
        return file.read_text(errors="replace") if file.exists() else ""


class PluginContainers:
    def __init__(self, sb):
        self.sb = sb
        sb.stub("docker", f'exec "{sys.executable}" "{HERE / "plugin_docker.py"}" "$@"\n')

    def started(self, run_id: str = "", name: str = "") -> list[Container]:
        docker = Path(self.sb.env["FAKE_DOCKER"])
        file = docker / "plugin-containers.jsonl"
        whole = file.read_text().rpartition("\n")[0] if file.exists() else ""  # a last line that is being written is none yet
        found = [Container(docker, self.sb.env["DOCKER_HOST"], json.loads(line)) for line in whole.splitlines()]
        return [c for c in found if (not run_id or c.run.startswith(f"{run_id}-")) and (not name or f"-{c.of}".endswith(f"-{name}"))]

    def one(self, run_id: str = "", name: str = "") -> Container:
        found = self.started(run_id, name)
        assert found, f"SBX-38: no process of a plugin's was started in a container of its own{f' as {name}' if name else ''}: Docker was asked for {[c[1] for c in FakeDocker(Path(self.sb.env['FAKE_DOCKER'])).calls('create')]}"
        return found[-1]


def names_env(env: dict, **names: str) -> dict:
    """`env` with what a Python process started with it needs to find each of `names` at its address (names/sitecustomize.py)."""
    path = os.pathsep.join(filter(None, [str(HERE / "names"), env.get("PYTHONPATH")]))
    return {**env, "PYTHONPATH": path, "FAKE_CONTAINER_NAMES": ",".join(f"{n.replace('_', '-')}={a}" for n, a in names.items())}
