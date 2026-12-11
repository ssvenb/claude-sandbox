"""Shared harness: run the host-side bash libraries, plugin stages and Python helpers in isolation.

Host stages are sourced into a fresh `bash` with the stage's libraries loaded and `set -euo
pipefail`, exactly as src/interfaces/driver/host/stage.sh sources them; the SANDBOX_SPEC entries and build
args they contribute are read back afterwards. What the driver interface resolves before a stage (the
project's config and settings) is done by that Python, in-process (Sandbox.staged). Container
stages are sourced into `sh` the same way the boot's agent stage does, with the frameworks pointed
at this checkout instead of the image's paths.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(REPO / "src"))
from interfaces.driver import host as driver  # noqa: E402  the driver interface: Die, and what resolves a run
sys.path.insert(0, str(REPO / "tests/stubs"))
import fake_engine  # noqa: E402
from interfaces.driver.host import config as host_config, scopes  # noqa: E402
from interfaces.plugin.host import plugins  # noqa: E402

# What stage.sh sources: the sandbox service's stage helpers, then the plugin and agent interfaces,
# which bring the services with them.
HOST_LIBS = "\n".join(f". src/{lib}.sh" for lib in (
    "services/sandbox/host/spec", "interfaces/plugin/host/plugins", "interfaces/agent/host/agents"))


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
    spec: list[str] = field(default_factory=list)        # SANDBOX_SPEC: env:…, mount:…, feature:…, port:…
    build_args: list[str] = field(default_factory=list)  # BUILD_ARGS
    prompt: str = ""                                     # AGENT_PROMPT_FILE, container stages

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
    names = ("PATH", "SANDBOX_PROJECTS_DIR", "SANDBOX_AUTH_FILE", "SANDBOX_DELEGATION_DIR")
    file.write_text("".join(f"{n}={env[n]}\n" for n in names if n in env))
    file.chmod(0o600)
    return file


def _nul_list(path: Path) -> list[str]:
    if not path.exists():
        return []
    data = path.read_text()
    return data.split("\0")[:-1] if data else []


class Sandbox:
    """A throwaway project checkout, home directory and stub bin dir for one test."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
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
            "AGENT": "claude",
            "WORKSPACE_MIRRORS": plugins.workspace_mirrors({"HOME": str(self.home)}),  # the driver interface's
        }

    def config(self, data: dict, role: str = "test") -> Path:
        """A run's configuration, in the project file's shape, written where each key belongs
        (interfaces/driver/host/scopes.py): the project's file (in its group, "test" unless it names one),
        that group's settings, the sandbox's own settings (which define that group) and the role `role` (the only one,
        when there is anything of it: its briefing, label and description, and its settings of
        scope "role" (token-auth's tokens) for the project's group). What belongs in an agent's
        profile (its token, the agent's version) is its one profile, "test", the group's."""
        parts = scopes.split(data, host_config.declared(self.env))
        if profile := parts.pop("profile"):
            run = data.get("agent") or self.env.get("AGENT") or "claude"
            agents = profile.pop("agents", {})
            if profile:  # the sandbox's own (agentVersion): the run's agent's profile
                agents[run] = {**profile, **agents.get(run, {})}
            for agent, fields in agents.items():
                if not (host_config.agent_root(self.env) / agent / "agent.json").is_file():
                    continue  # no such agent: running it says so
                parts["system"].setdefault("agents", {}).setdefault(agent, {})["profiles"] = [{"name": "test", **fields}]
                if agent == run:  # a group naming no profile runs with none (SET-50)
                    parts["group"].setdefault("agentProfile", "test")
        path = self.tmp / "project.json"
        roles, system = self.tmp / "roles.json", self.tmp / "settings.json"
        group = parts["project"].setdefault("group", "test")
        parts["system"]["groups"] = sorted({*parts["system"].get("groups", []), group})
        own = {k: v for k, v in parts["role"].items() if k in scopes.OWN_KEYS["role"]}
        if assigned := {k: v for k, v in parts["role"].items() if k not in scopes.OWN_KEYS["role"]}:
            own["groupSettings"] = {group: assigned}
        groups_dir = self.tmp / "groups"
        groups_dir.mkdir(exist_ok=True)
        (groups_dir / f"{group}.json").write_text(json.dumps(parts["group"]))
        path.write_text(json.dumps(parts["project"]))
        roles.write_text(json.dumps({role: own} if own else {}))
        system.write_text(json.dumps(parts["system"]))
        self.env.update(PROJECT_CONFIG_FILE=str(path), SANDBOX_ROLES_FILE=str(roles), SANDBOX_SETTINGS_FILE=str(system),
                        SANDBOX_GROUPS_DIR=str(groups_dir))
        return path

    def dotenv(self, text: str) -> Path:
        path = self.cwd / ".env"
        path.write_text(text)
        return path

    def stub(self, name: str, body: str) -> Path:
        """An executable on PATH ahead of the real one; body is a sh script."""
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return path

    def docker(self, on_start: str = "", on_exec: str = "", on_build: str = "", images=(), runtimes: str = "runc",
               info_fails: bool = False, ports=None) -> "FakeDocker":
        """`docker` on PATH: tests/stubs/fake_docker.py, with tests/stubs/fake_engine.py as Docker's
        API at DOCKER_HOST, which keep the containers they are asked to create, knows `images`, and runs the sh snippets given for an attached start, an exec, a build."""
        fake = FakeDocker(self.tmp / "fake-docker")
        shutil.rmtree(fake.dir, ignore_errors=True)  # a fresh Docker each time it is asked for
        fake.dir.mkdir()
        for name, body in (("on-start", on_start), ("on-exec", on_exec), ("on-build", on_build)):
            if body:
                (fake.dir / name).write_text(body)
        (fake.dir / "images.json").write_text(json.dumps(list(images)))
        (fake.dir / "runtimes").write_text(runtimes)
        if info_fails:
            (fake.dir / "info-fails").write_text("")
        if ports is not None:
            (fake.dir / "ports.json").write_text(json.dumps(ports))
        self.env["FAKE_DOCKER"] = str(fake.dir)
        # A create goes to Docker's API, not the CLI: the engine keeps it where fake_docker.py finds it.
        self.env["DOCKER_HOST"] = fake_engine.serve(lambda name, body: fake_engine.fake_docker_create(fake.dir, name, body))
        self.stub("docker", f'exec "{sys.executable}" "{REPO}/tests/stubs/fake_docker.py" "$@"\n')
        return fake

    def _env(self, env: dict) -> dict:
        merged = {**self.env, **env}
        return {k: str(v) for k, v in merged.items() if v is not None}

    def bash(self, snippet: str, timeout: float = 30, **env) -> Run:
        """Source stage.sh's libraries, then run snippet; read back SANDBOX_SPEC and BUILD_ARGS."""
        dump = self.tmp / "dump"
        script = f"""set -euo pipefail
cd "{REPO}"
{HOST_LIBS}
{snippet}
{{ [ ${{#SANDBOX_SPEC[@]}} -eq 0 ] || printf '%s\\0' "${{SANDBOX_SPEC[@]}}"; }} >"{dump}.spec"
{{ [ ${{#BUILD_ARGS[@]}} -eq 0 ] || printf '%s\\0' "${{BUILD_ARGS[@]}}"; }} >"{dump}.build"
"""
        for suffix in (".spec", ".build"):
            Path(f"{dump}{suffix}").unlink(missing_ok=True)
        done = subprocess.run(["bash", "-c", script], env=self._env(env), capture_output=True,
                              text=True, timeout=timeout)
        return Run(done.returncode, done.stdout, done.stderr,
                   _nul_list(Path(f"{dump}.spec")), _nul_list(Path(f"{dump}.build")))

    def staged(self, snippet: str, **env) -> Run:
        """snippet in a stage's shell: the project's config loaded and its settings applied by
        the driver interface first, as run.sh does (a refusal there fails the Run)."""
        merged = self._env(env)
        try:
            project = host_config.load_project(merged)
            host_config.apply_settings(merged, project)
        except driver.Die as e:
            return Run(1, "", f"❌ {e}\n")
        config = json.dumps(project.config) if project.config is not None else ""
        # Under stage.py, as a run's host stage is: a plugin.py's hooks run in their plugin's turn.
        from support import stages
        return stages.run(self, snippet, {**merged, "PROJECT_CONFIG_JSON": config})

    def plugin(self, name: str, **env) -> Run:
        """One plugin's host stage, after the project's config was loaded."""
        return self.staged(f"ENABLED_PLUGINS={name}\nplugins_host_stage", **env)

    def agent(self, **env) -> Run:
        return self.bash("agent_host_stage", **env)

    def sh(self, snippet: str, **env) -> Run:
        """A container stage: sourced by `sh` with the plugin and agent interfaces (and the services
        they bring), as the boot's agent stage does. Its briefing is open: AGENT_PROMPT_FILE."""
        prompt = self.tmp / "prompt"
        prompt.write_text("")
        script = f"""set -e
. "{REPO}/src/interfaces/plugin/container/plugins.sh"
. "{REPO}/src/interfaces/agent/container/agents.sh"
{snippet}
"""
        base = {"PLUGIN_ROOT": REPO / "plugins", "AGENT_ROOT": REPO / "agents", "SANDBOX_LIB": REPO / "src",
                "AGENT_PROMPT_FILE": prompt}
        done = subprocess.run(["sh", "-c", script], env=self._env({**base, **env}),
                              capture_output=True, text=True, timeout=30,
                              start_new_session=True)
        return Run(done.returncode, done.stdout, done.stderr, prompt=prompt.read_text())


class FakeDocker:
    """What tests/stubs/fake_docker.py was asked (`calls`: each argv) and made (`containers`)."""

    def __init__(self, directory: Path):
        self.dir = directory

    def calls(self, verb: str = None) -> list[list[str]]:
        log = self.dir / "calls.jsonl"
        found = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return [c for c in found if verb is None or c[0] == verb]

    def created(self) -> list[dict]:
        """Each create's body, as Docker's API got it (its name added as "name")."""
        return [{**body, "name": name} for _, name, body in self.calls("create")]

    def running(self, name: str, image: str = "sha256:" + "1" * 64) -> None:
        """A container that is there already (the run's sandbox, say), this user's."""
        path = self.dir / "containers.json"
        containers = json.loads(path.read_text()) if path.exists() else []
        containers.append({"Id": f"{len(containers) + 1:064x}", "Name": "/" + name, "Image": image, "create": [],
                           "Config": {"Tty": False, "Labels": {"claude-sandbox.owner": str(os.getuid())}},
                           "State": {"Status": "running", "Running": True}, "NetworkSettings": {"Ports": {}}})
        path.write_text(json.dumps(containers))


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
