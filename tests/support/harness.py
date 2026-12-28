"""Shared harness: run the host stage, plugin stages and Python helpers in isolation.

A host stage runs as runs.py runs it, in this process (support/stages.py): the agent's home and host
hooks, the plugins' host stages, what they left for after, its exit hooks; the spec entries and
build args they hand the sandbox are read back afterwards. What the driver interface resolves before
a stage (the project's config and settings) is done by that Python too (Sandbox.staged). Container
stages are sourced into `sh` the same way the boot's agent stage does, with the frameworks pointed
at this checkout instead of the image's paths.
"""
from __future__ import annotations

import fcntl
import importlib.util
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(REPO / "src"))
from interfaces.driver import host as driver  # noqa: E402  the driver interface: Die, and what resolves a run
sys.path.insert(0, str(REPO / "tests/stubs"))
import fake_engine  # noqa: E402
import host_engine  # noqa: E402
from interfaces.driver.host import config as host_config, scopes  # noqa: E402
from interfaces.plugin.host import plugins  # noqa: E402
from interfaces.agent.host import agents as agent_interface  # noqa: E402
from support.standins import default_agent  # noqa: E402



def load(rel: str):
    """Import a script that is not a package module (dashes in its name, no .py import path)."""
    path = REPO / rel
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@dataclass
class Run:
    code: int
    out: str
    err: str
    spec: list[str] = field(default_factory=list)        # SANDBOX_SPEC: env:…, mount:…, volume:…, secret:…, feature:…, port:…
    build_args: list[str] = field(default_factory=list)  # BUILD_ARGS
    prompt: str = ""                                     # AGENT_PROMPT_FILE, container stages
    files: dict = field(default_factory=dict)            # what pass_files handed: {container directory: {name: bytes}}

    def _of(self, kind: str) -> list[str]:
        return [e.split(":", 1)[1] for e in self.spec if e.startswith(kind + ":")]

    @property
    def env(self) -> dict[str, str]:
        """The env:NAME=VALUE entries of the spec."""
        return dict(p.split("=", 1) for p in self._of("env"))

    @property
    def mounts(self) -> list[str]:
        """The mount entries, as SOURCE:TARGET (and :ro when read-only)."""
        out = []
        for m in self._of("mount"):
            mode, target, source = m.split(":", 2)
            out.append(f"{source}:{target}" + (":ro" if mode == "ro" else ""))
        return out

    @property
    def volumes(self) -> list[str]:
        """The volume entries, as VOLUME:TARGET (and :ro when read-only)."""
        out = []
        for v in self._of("volume"):
            mode, target, volume = v.split(":", 2)
            out.append(f"{volume}:{target}" + (":ro" if mode == "ro" else ""))
        return out

    @property
    def features(self) -> list[str]:
        return self._of("feature")

    @property
    def builds(self) -> dict[str, str]:
        pairs = [self.build_args[i + 1] for i, a in enumerate(self.build_args) if a == "--build-arg"]
        return dict(p.split("=", 1) for p in pairs)

    def ok(self) -> "Run":
        assert self.code == 0, f"exit {self.code}\nstdout:\n{self.out}\nstderr:\n{self.err}"
        return self

    def dies(self, message: str) -> "Run":
        assert self.code != 0, f"expected a failure, got exit 0\nstdout:\n{self.out}"
        assert message in self.err, f"{message!r} not in stderr:\n{self.err}"
        return self


def host_environment(home, env) -> Path:
    """The host services' environment file in `home`, as install.sh would write it run with `env`
    (INST-88): what a session daemon, the web UI server or the delegation service started there
    reads before anything else, and refuses to start without."""
    file = Path(home) / ".config/claude-sandbox/environment"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"SANDBOX_HOST_NAME={socket.gethostname()}\n" + "".join(f"{n}={env[n]}\n" for n in ("SANDBOX_SETTINGS_DIR",) if n in env))
    file.chmod(0o600)
    # And the service key (SVC-29), where a service's container has it from root's program (SEC-124): every service daemon reads it.
    key = Path(home) / ".local/state/claude-sandbox/service.key"
    if not key.exists() and not key.is_symlink():
        import secrets
        key.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        key.parent.chmod(0o700)
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)
    return file


def checkout(dest: Path, plugins_dir=None, agents_dir=None):
    """A checkout of the test's own (acceptance/checkout.py's): the sandbox runs plugin and agent code
    only from the checkout it runs from (SEC-28), so a run, a job or a service started from it
    (`.command`, `.job`) is how a process of its own finds a test's plugins and agents. With
    `plugins_dir`/`agents_dir`, its plugins/ is that directory (a link to it: a test may change them) or its agents/ a copy of it, in place of
    the shipped ones: an agent's provider is taken from the checkout alone, links followed."""
    from acceptance.checkout import checkout as copy
    made = copy(Path(dest))
    for part, instead in (("plugins", plugins_dir), ("agents", agents_dir)):
        if instead is not None:
            shutil.rmtree(made.root / part)
            if part == "agents":
                shutil.copytree(instead, made.root / part, ignore=shutil.ignore_patterns("tests", "node_modules", "__pycache__"))
            else:
                (made.root / part).symlink_to(Path(instead).resolve())
    return made


def standing_in(job: list) -> list:
    """The job command `job`, which is a process of its own, with a directory in the place of the services that keep what the user has entered (support/entered.py)."""
    return [sys.executable, "-I", str(REPO / "tests/stubs/entered_job.py"), job[-2], job[-1]]


def settings_folder(env) -> Path:
    from support.entered import folder  # which has this module's paths to find the driver interface
    return folder(env)


def planned_settings(env, into: Path) -> Path:
    from support.entered import planned
    return planned(env, into)


class Sandbox:
    """A throwaway project checkout, home directory and stub bin dir for one test."""

    def __init__(self, tmp: Path, monkeypatch=None):
        self.tmp = tmp
        self._monkeypatch = monkeypatch
        self.stands_in, self.real = False, ""  # whether docker() was asked for; where this machine's own answers instead (_env)
        self.cwd = tmp / "project"
        self.home = tmp / "home"
        self.bin = tmp / "bin"
        for d in (self.cwd, self.home, self.bin):
            d.mkdir()
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "LANG": "C.UTF-8",
            "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker (#154)
            "RUN_ID": "abc123",
            "RUN_DATE": "20260102",
            "RESUME": "0",
            "AGENT": default_agent(),
        }

    def config(self, data: dict, role: str = "test") -> Path:
        """A run's configuration, in the project file's shape, written where each key belongs
        (interfaces/driver/host/scopes.py): the project's file (in its group, "test" unless it names one),
        that group's settings, the sandbox's own settings (which define that group) and the role `role` (the only one,
        when there is anything of it: its briefing, label and description, and its settings of
        scope "role" (a token provider's tokens) for the project's group). What belongs in an agent's
        profile (its token, the agent's version) is its one profile, "test", the group's."""
        parts = scopes.split(data, host_config.declared(self.env))
        if profile := parts.pop("profile"):
            run = data.get("agent") or self.env["AGENT"]
            agents = profile.pop("agents", {})
            if profile:  # the sandbox's own (agentVersion): the run's agent's profile
                agents[run] = {**profile, **agents.get(run, {})}
            for agent, fields in agents.items():
                if not (host_config.agent_root() / agent / "agent.json").is_file():
                    continue  # no such agent: running it says so
                parts["system"].setdefault("agents", {}).setdefault(agent, {})["profiles"] = [{"name": "test", **fields}]
                if agent == run:  # a group naming no profile runs with none (SET-50)
                    parts["group"].setdefault("agentProfile", "test")
        if (agent := self.env.get("AGENT")) and agent != default_agent():  # of a run that says no other: its group's
            parts["group"].setdefault("agent", agent)
        settings = settings_folder(self.env)
        path, there = self.tmp / "project.json", settings / "projects/project.json"  # a test reads and changes the first; there is one project, the second
        there.parent.mkdir(parents=True, exist_ok=True)
        if not there.is_symlink():
            there.unlink(missing_ok=True)
            there.symlink_to(path)
        roles, system = settings / "roles.json", settings / "settings.json"
        group = parts["project"].setdefault("group", "test")
        parts["system"]["groups"] = sorted({*parts["system"].get("groups", []), group})
        own = {k: v for k, v in parts["role"].items() if k in scopes.OWN_KEYS["role"]}
        if assigned := {k: v for k, v in parts["role"].items() if k not in scopes.OWN_KEYS["role"]}:
            own["groupSettings"] = {group: assigned}
        groups_dir = settings / "groups"
        groups_dir.mkdir(exist_ok=True)
        (groups_dir / f"{group}.json").write_text(json.dumps(parts["group"]))
        path.write_text(json.dumps(parts["project"]))
        roles.write_text(json.dumps({role: own} if own else {}))
        system.write_text(json.dumps(parts["system"]))
        self.env["PROJECT_CONFIG_FILE"] = str(path)
        return path

    def roots(self, plugins_dir=None, agents_dir=None) -> None:
        """This process's checkout's plugins and agents (what the interfaces run here find, SEC-28)
        are those of `plugins_dir`/`agents_dir` for this test: the in-process stand-in for a
        checkout of the test's own (checkout())."""
        if plugins_dir is not None:
            self._monkeypatch.setattr(plugins, "ROOT", Path(plugins_dir))
        if agents_dir is not None:
            self._monkeypatch.setattr(agent_interface, "ROOT", Path(agents_dir))

    def own_checkout(self, plugins_dir=None, agents_dir=None):
        """A checkout of this test's own (checkout()), its plugins/ and agents/ those given, that this
        process's interfaces (roots()), the polling service's jobs (views.JOB) and a run as a process
        of its own (runs.command()) run from."""
        from interfaces.driver.host import runs, views
        its = next(folder for n in itertools.count(1) if not (folder := self.tmp / f"test-checkout{f'-{n}' if n > 1 else ''}").exists())
        made = checkout(its, *(given if given is not None else interface.ROOT if interface.ROOT != REPO / name else None  # what the test has so far
                                                      for given, interface, name in ((plugins_dir, plugins, "plugins"), (agents_dir, agent_interface, "agents"))))
        self.roots(made.plugins, made.agents)
        self._monkeypatch.setattr(views, "JOB", standing_in(made.job))
        self._monkeypatch.setattr(runs, "command", lambda: list(made.command))
        return made

    def dotenv(self, text: str) -> Path:
        path = self.cwd / ".env"
        path.write_text(text)
        return path

    def stub(self, name: str, body: str) -> Path:
        """An executable on PATH ahead of the real one; body is a sh script."""
        path, new = self.bin / name, self.bin / f".{name}.new"
        new.write_text("#!/bin/sh\n" + body)
        new.chmod(0o755)
        new.replace(path)  # whole, and also while a service still runs the one before, which nobody may write to then
        return path

    def docker(self, on_start: str = "", on_exec: str = "", on_build: str = "", on_detached: str = "", images=(), runtimes: str = "runc",
               info_fails: bool = False) -> "FakeDocker":
        """`docker` on PATH: tests/stubs/fake_docker.py, with tests/stubs/fake_engine.py as Docker's
        API at DOCKER_HOST, which keep the containers they are asked to create, knows `images`, and runs the sh snippets given for the start of a run's agent container, an exec, a build, another's start."""
        fake = FakeDocker(self.tmp / "fake-docker")
        shutil.rmtree(fake.dir, ignore_errors=True)  # a fresh Docker each time it is asked for
        fake.dir.mkdir()
        for name, body in (("on-start", on_start), ("on-exec", on_exec), ("on-build", on_build), ("on-detached", on_detached)):
            if body:
                (fake.dir / name).write_text(body)
        (fake.dir / "images.json").write_text(json.dumps(list(images)))
        (fake.dir / "runtimes").write_text(runtimes)
        if info_fails:
            (fake.dir / "info-fails").write_text("")
        self.env["FAKE_DOCKER"] = str(fake.dir)
        # A create goes to Docker's API, not the CLI: the engine keeps it where fake_docker.py finds it.
        fake_engine.stop(self.env.get("DOCKER_HOST", ""))  # the one asked for before, if any: a fresh Docker
        self.env["DOCKER_HOST"] = fake_engine.serve(lambda name, body: fake_engine.fake_docker_create(fake.dir, name, body), fake.dir)
        # Its networks are none; the addresses it gives them are no real one's, which this machine would be found to have (RTM-08).
        self.env.setdefault("CLAUDE_SANDBOX_NETWORK_RANGE", "198.18.0.0/16")
        self.stub("docker", f'exec "{sys.executable}" "{REPO}/tests/stubs/fake_docker.py" "$@"\n')
        self.stands_in = True
        return fake

    def close(self) -> None:
        """What the sandbox's stand-ins hold in this process let go of (the Docker engine's socket)."""
        fake_engine.stop(self.env.get("DOCKER_HOST", ""))
        host_engine.stop(self.real)

    def _env(self, env: dict) -> dict:
        where = {k: v for k, v in os.environ.items() if k in ("CLAUDE_SANDBOX_SERVICES", "CLAUDE_SANDBOX_PLAN_PLACE")}  # the test's ports (acceptance/services.py), and conftest.py's
        if self.stands_in and "DOCKER_HOST" not in self.env:  # a test that took the stand-in's away: this machine's Docker, but for the runs' own containers
            self.real = self.real or host_engine.serve(lambda: {**where, **self.env})
            where["DOCKER_HOST"] = self.real
        merged = {k: str(v) for k, v in {**where, **self.env, **env}.items() if v is not None}
        return {**merged, "ENTERED_HERE": str(settings_folder(merged))}  # support/entered.py

    def stage(self, during=None, *, plugins="", home=False, host=False, **env) -> Run:
        """A run's host stage, in this process, with the sandbox's environment and `env`: the agent's
        home hooks (`home`), the plugins named (`plugins`, space-separated, in that order), the
        agent's host hooks (`host`), what they left for after, then `during(stage)` (what the
        container does meanwhile: it may look at stage.spec), then its exit hooks."""
        from support import stages
        return stages.run(self._env(env), plugin_names=plugins.split(), home=home, host=host, during=during)

    def staged(self, during=None, *, plugins="", home=False, host=False, group=None, **env) -> Run:
        """The same, the project's config loaded and its settings applied by the driver interface
        first, as run.sh does (a refusal there fails the Run). `group`: a run of that project group
        (--group), which has no project's file, instead of the project's."""
        merged = self._env(env)
        if group:
            merged.pop("PROJECT_CONFIG_FILE", None)
        try:
            project = host_config.load_project(merged, group=group)
            host_config.apply_settings(merged, project)
            merged["SANDBOX_SETTINGS_DIR"] = str(planned_settings(merged, self.tmp / "planned-settings"))  # as run.sh hands every stage (AUTH-24)
        except driver.Die as e:
            return Run(1, "", f"❌ {e}\n")
        config = json.dumps(project.config) if project.config is not None else ""
        from support import stages
        return stages.run({**merged, "PROJECT_CONFIG_JSON": config}, plugin_names=plugins.split(), home=home,
                          host=host, during=during)

    def plugin(self, name: str, during=None, group=None, **env) -> Run:
        """One plugin's host stage, after the project's config (or `group`'s, for a group's run) was loaded."""
        return self.staged(during, plugins=name, group=group, **env)

    def agent(self, during=None, **env) -> Run:
        """The agent's home and host stages (its agent.py's on_home and on_start hooks)."""
        return self.stage(during, home=True, host=True, **env)

    def sh(self, snippet: str, **env) -> Run:
        """A container stage: sourced by `sh` with the plugin and agent interfaces (and the services
        they bring), as the boot's agent stage does. Its briefing is open: AGENT_PROMPT_FILE."""
        prompt = self.tmp / "prompt"
        prompt.write_text("")
        lib = container_lib(self.tmp, env.pop("PLUGIN_ROOT", plugins.ROOT), env.pop("AGENT_ROOT", agent_interface.ROOT))
        script = f"""set -e
. "{lib}/interfaces/plugin/container/plugins.sh"
. "{lib}/interfaces/agent/container/agents.sh"
{snippet}
"""
        base = {"SANDBOX_LIB": lib, "AGENT_PROMPT_FILE": prompt}  # the container's
        done = subprocess.run(["sh", "-c", script], env=self._env({**base, **env}),
                              capture_output=True, text=True, timeout=30,
                              start_new_session=True)
        return Run(done.returncode, done.stdout, done.stderr, prompt=prompt.read_text())


def container_lib(tmp: Path, plugins: Path, agents: Path) -> Path:
    """A copy of src/ for $SANDBOX_LIB whose container interfaces look in `plugins` and `agents`
    instead of /opt/plugins and /opt/agents, which no variable changes (#384)."""
    lib = Path(tmp) / f"lib-{abs(hash((str(plugins), str(agents))))}"
    if not lib.exists():
        shutil.copytree(REPO / "src", lib, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for name in ("plugin/container/plugins.sh", "agent/container/agents.sh"):
            f = lib / "interfaces" / name
            f.write_text(f.read_text().replace("/opt/plugins", str(plugins)).replace("/opt/agents", str(agents)))
    return lib


class FakeDocker:
    """What tests/stubs/fake_docker.py was asked (`calls`: each argv) and made (`containers`)."""

    def __init__(self, directory: Path):
        self.dir = directory

    def calls(self, verb: str = None) -> list[list[str]]:
        log = self.dir / "calls.jsonl"
        whole = log.read_text().rpartition("\n")[0] if log.exists() else ""  # a last line that is being written is none yet
        found = [json.loads(line) for line in whole.splitlines()]
        return [c for c in found if verb is None or c[0] == verb]

    def created(self) -> list[dict]:
        """Each create's body, as Docker's API got it (its name added as "name")."""
        return [{**body, "name": name} for _, name, body in self.calls("create")]

    def running(self, name: str, image: str = "sha256:" + "1" * 64) -> None:
        """A container that is there already (the run's sandbox, say), this user's."""
        path = self.dir / "containers.json"
        with open(self.dir / "containers.lock", "w") as lock:  # as the stand-in itself changes it, which may run meanwhile
            fcntl.flock(lock, fcntl.LOCK_EX)
            containers = json.loads(path.read_text()) if path.exists() else []
            containers.append({"Id": f"{len(containers) + 1:064x}", "Name": "/" + name, "Image": image, "create": [],
                               "Config": {"Tty": False, "Labels": {"claude-sandbox.owner": str(os.getuid())}},
                               "State": {"Status": "running", "Running": True}, "NetworkSettings": {"Ports": {}}})
            new = path.with_name(f"containers.json.{os.getpid()}.tmp")
            new.write_text(json.dumps(containers))  # whole, or not at all: a docker may read it now
            new.replace(path)


def stub_agent(sb: Sandbox):
    """An agent binary that records its argv, NUL-separated; call the result to read it."""
    out = sb.tmp / "argv"
    sb.stub("fake-agent", f'printf "%s\\0" "$@" >"{out}"\n')
    return lambda: out.read_text().split("\0")[:-1]


def stage(sb: Sandbox, plugin: str, **env) -> Run:
    """A plugin's container stage (its agent-init.sh), as the boot's agent stage sources it."""
    return sb.sh(f". {REPO}/plugins/{plugin}/agent-init.sh", **env).ok()


GIT_ENV = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}


def git(*args, cwd):
    """git with no configuration of yours, its author and committer t."""
    return subprocess.run(["git", *map(str, args)], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout


def checkout_with_origin(sb: Sandbox, branch="main"):
    """The project's checkout, a clone of a bare origin with one commit on `branch`."""
    origin = sb.tmp / "origin.git"
    git("init", "-q", "--bare", "-b", branch, origin, cwd=sb.tmp)
    git("clone", "-q", origin, sb.tmp / "seed", cwd=sb.tmp)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=sb.tmp / "seed")
    git("push", "-q", "origin", f"HEAD:{branch}", cwd=sb.tmp / "seed")
    git("clone", "-q", origin, sb.cwd, cwd=sb.tmp)
    return origin
