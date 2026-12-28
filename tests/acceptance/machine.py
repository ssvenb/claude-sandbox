"""This machine as a run finds it, for the tests of its settings and of each agent: Machine, a run on its settings as every driver starts one (runs.command()), `docker` stood in for
(tests/stubs/fake_docker.py), and what it did (Done), the credential proxy's routes among it; and the npm registry's proxy (`registry`).

The npm registry is never reached unless a test says so: HTTPS_PROXY points at a port nobody listens
on, or at a proxy of the test's that records what was asked of it."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
from pathlib import Path

import pytest
from support.harness import FakeDocker
from support.standins import AN_AGENT

from interfaces.driver.host import runs
from acceptance import entered
from acceptance.checkout import checkout, stood_in
from acceptance.entered import PROJECT, of_the_project
from acceptance.services import agents_creates, reachable, settings_of

NOWHERE = f"http://{reachable()}:9"  # a proxy nobody listens on, and not on loopback, at which no run is started (USR-15): the registry, GitHub's API, unreachable
TOKENS = {"tok": {"type": "an-agent-token", "token": "secret-one"}, "tok2": {"type": "an-agent-token", "token": "secret-two"}}


class Done:
    """What a run did: its exit status, what it said, and what it asked of Docker."""

    def __init__(self, proc, calls, routes):
        self.code, self.out = proc.returncode, proc.stdout + proc.stderr
        self.calls = calls
        self.routes = routes  # the credential proxy's routes while the container ran: {instance: [route]}

    @property
    def creates(self):
        return [c[2] for c in agents_creates(self.calls)]

    @property
    def builds(self):
        return [c for c in self.calls if c[0] == "build"]

    @property
    def env(self) -> dict:
        """The container's environment (the last create)."""
        assert self.creates, f"no container was created (exit {self.code}):\n{self.out}"
        return dict(e.split("=", 1) for e in self.creates[-1]["Env"])

    @property
    def binds(self) -> list:
        assert self.creates, f"no container was created (exit {self.code}):\n{self.out}"
        return self.creates[-1]["HostConfig"].get("Binds") or []

    def bind_of(self, target: str):
        """The host path mounted at `target`, or None."""
        found = [b.split(":")[0] for b in self.binds if b.split(":")[1] == target]
        return found[0] if found else None

    @property
    def build_args(self) -> dict:
        """The last build's --build-arg values."""
        assert self.builds, f"nothing was built (exit {self.code}):\n{self.out}"
        build = self.builds[-1]
        return dict(build[i + 1].split("=", 1) for i, a in enumerate(build) if a == "--build-arg")

    def while_running(self, path) -> Path:
        """`path`, a per-run copy on this machine, as it was while the container ran."""
        root, seen = self.state
        return seen / Path(path).relative_to(root)

    def ok(self):
        assert self.code == 0, f"exit {self.code}\n{self.out}"
        return self

    @property
    def refusal(self) -> str:
        """What the run said it refused (its ❌ lines)."""
        return "\n".join(line for line in self.out.splitlines() if "❌" in line)

    def refused(self, *words):
        assert self.code != 0, f"expected a refusal, got exit 0\n{self.out}"
        assert not self.creates, f"refused, yet a container was created:\n{self.out}"
        for word in words:
            assert word in self.refusal, f"{word!r} not said in the refusal:\n{self.out}"
        return self


class Machine:
    """This machine's settings for the sandbox, written where each belongs before every run: the
    sandbox's (settings.json: its project groups, each agent's profiles), each project
    group's (groups/<name>.json), the roles' (roles.json), the project's file; and its auth.json (`entries`). Its runs are of `agent`: the stand-in, from a checkout with the
    stand-ins (`own()`), or one of this checkout's; `logins` {agent: the JSON of a login file of its} is what `login()` has the agent service keep. `services`: the
    fixture credentials_service, which has the test's services: the checkout's then."""

    def __init__(self, sb, short_tmp, agent=AN_AGENT, entries=None, logins=None, services=None):
        self.sb, self.services = sb, services
        sb.docker()
        sb.env.update(TMPDIR=str(short_tmp), HTTPS_PROXY=NOWHERE, https_proxy=NOWHERE, NO_PROXY="", no_proxy="")
        auth = settings_of(sb) / "auth.json"
        auth.write_text(json.dumps(TOKENS if entries is None else entries))
        auth.chmod(0o600)
        self.logins, self.made = logins or {}, None if agent != AN_AGENT else stood_in
        self.checkout = None  # a checkout of the test's own, once it adds a plugin or an agent (own())
        if self.made:
            self.own()
        self.settings = {"groups": ["work"], "agents": {agent: {"profiles": [{"name": "main", "auth": "tok", "agentVersion": "1.2.3"}]}}}
        self.groups = {"work": {"agent": agent, "agentProfile": "main"}}
        self.roles = {}
        self.project = {"group": "work"}
        self.fresh_docker = True

    # --- what the settings say -------------------------------------------------------------------

    def agent(self, name: str) -> dict:
        """This machine's settings of agent `name` (.agents["<name>"]), made where there are none."""
        return self.settings["agents"].setdefault(name, {})

    def profiles(self, agent: str, *profiles) -> None:
        self.agent(agent)["profiles"] = list(profiles)

    def login(self, agent: str, content: dict | str | None = None) -> None:
        """The agent service keeps a login of the agent (AGS-08), as a sign-in on the dashboard left it: `content`, else the one of `logins`."""
        content = self.logins[agent] if content is None else content
        self.services.keep_login(agent, content if isinstance(content, str) else json.dumps(content))

    def write(self) -> None:
        sb = self.sb
        groups = settings_of(sb) / "groups"
        groups.mkdir(exist_ok=True)
        for old in groups.glob("*.json"):
            old.unlink()
        for name, data in self.groups.items():
            (groups / f"{name}.json").write_text(json.dumps(data))
        for name, data in {"settings": self.settings, "roles": self.roles}.items():
            (settings_of(sb) / f"{name}.json").write_text(json.dumps(data))
        (settings_of(sb) / "projects").mkdir(exist_ok=True)
        (settings_of(sb) / f"projects/{PROJECT}.json").write_text(json.dumps(self.project))
        if self.services is not None:
            self.services.enter()

    def own(self):
        """The checkout runs start from, made the test's own (acceptance/checkout.py): the sandbox runs
        plugin and agent code only from its checkout (SEC-28)."""
        if self.checkout is None:
            self.checkout = (self.made or checkout)(self.sb.tmp / "checkout")
            if self.made:
                self.sb.roots(self.checkout.plugins, self.checkout.agents)
                if self.services is not None:
                    self.services.root = self.checkout.root
        return self.checkout

    # --- a run -----------------------------------------------------------------------------------

    def run(self, *args, timeout=90, **env) -> Done:
        """The sandbox's run, as a driver starts it, with these settings."""
        self.write()
        if self.fresh_docker:  # a Docker of no images: every run builds, its build args to see
            self.sb.docker()
        fake = FakeDocker(self.sb.tmp / "fake-docker")
        (fake.dir / "calls.jsonl").unlink(missing_ok=True)
        seen = self.sb.tmp / "routes-seen"
        shutil.rmtree(seen, ignore_errors=True)
        seen.mkdir()
        # While the container runs: what the services keep, the credential proxy's routes among it, and the per-run copies of the agents' config directories, as the container has them.
        (fake.dir / "on-start").write_text(
            f'cp -a "{self.sb.home}/.local/state/claude-sandbox" "{seen}/state" 2>/dev/null\ntrue\n')
        command = self.checkout.command if self.checkout else runs.command()
        proc = subprocess.run([*command, *of_the_project(args)], cwd=self.sb.cwd, env=self.sb._env(env),
                              capture_output=True, text=True, timeout=timeout, check=False)
        routes = {}
        # What the credential proxy kept of the open run as the container ran (ARCHITECTURE.md, the services' collections: `runs`): its route sets, wherever in the record they are.
        for f in sorted((seen / "state/credproxy/runs").glob("*/run.json")):
            for route in routes_in(json.loads(f.read_text())):
                routes.setdefault(route["name"], route)
        done = Done(proc, fake.calls(), routes)
        done.state = (self.sb.home / ".local/state/claude-sandbox", seen / "state")
        return done

    def refuses(self, *words, args=()) -> str:
        """These settings are taken by no run: their save is refused (USR-19), or, once they are saved, the run; what is said names each of `words`."""
        try:
            return self.run(*args).refused(*words).refusal
        except entered.Refused as e:
            assert not [w for w in words if w not in e.error["message"]], f"the save is refused, not naming {words}: {e.error}"
            return e.error["message"]


def routes_in(value) -> list:
    """The routes in a record: each object with a route's name and upstream."""
    if isinstance(value, dict) and {"name", "upstream"} <= set(value):
        return [value]
    return [r for v in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()) for r in routes_in(v)]


def auth_of(done: Done, route: str) -> dict:
    """The credentials the credential proxy adds on `route`: {"source": "token", "credential": NAME}
    or {"source": "login", …}."""
    assert route in done.routes, f"no route {route!r} was served: {sorted(done.routes)}\n{done.out}"
    return done.routes[route]["auth"]["options"]


class Registry:
    """An HTTPS proxy of the test's: records each CONNECT it is asked (host:port), then either
    hangs up (`hang` False: the registry unreachable) or never answers (`hang` True)."""

    def __init__(self, hang=False):
        self.asked, self.hang = [], hang
        self.server = socket.socket()
        self.server.bind((reachable(), 0))
        self.server.listen(16)
        self.url = f"http://{reachable()}:{self.server.getsockname()[1]}"
        self.held = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            data = b""
            conn.settimeout(5)
            try:
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except OSError:
                pass
            line = data.split(b"\r\n", 1)[0].decode(errors="replace").split()
            if len(line) >= 2:
                self.asked.append((line[0], line[1]))
            if self.hang:
                self.held.append(conn)
            else:
                conn.close()

    def close(self):
        self.server.close()
        for conn in self.held:
            conn.close()


@pytest.fixture
def registry():
    made = []

    def make(hang=False):
        made.append(Registry(hang))
        return made[-1]
    yield make
    for r in made:
        r.close()


def provider_plugin(machine) -> None:
    """`creds` added to the run's checkout beside the shipped plugins: it brings the agent's credentials
    (agent_auth_provide) and mounts nothing."""
    machine.own().plugin("creds", {"name": "creds", "description": "Brings the agent's credentials."},
                         "def register(api):\n    api.on_start(lambda run: run.agent_auth_provide())\n")


def container_stage(sb, env: dict, snippet: str):
    """The agent's container stage `snippet`, sourced as the boot's agent stage does, with the
    container's environment `env` (what the run handed Docker)."""
    handed = {k: v for k, v in env.items() if k not in ("HOME", "PATH")}
    return sb.sh(snippet, **handed)
