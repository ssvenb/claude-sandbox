"""The sandbox service's stage helpers for Python (spec.sh's, beside this file): what a host stage's
Python (a plugin.py's hooks) hands the sandbox with. Each runs spec.sh's helper in the stage's one
shell, as its owner (the stage set it): one spec, whichever language added an entry, and the same
checks and refusals. Nothing here knows a plugin: whoever hands these out says who is adding
(`who`, "Plugin 'netbird'") and what the stage's environment is (`env`).

    helpers = Helpers(stage, "Plugin 'x'", env)    # stage: what stage.py runs (call, get, out, callback)
    helpers.pass_value("GH_HOST", "github.com")
    helpers.on_exit(lambda: ...)
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import orchestration.host  # where layer 2's sandbox_docker.py is (the shell's sandbox_docker runs it)
from common.host import Die

_SANDBOX_DOCKER = Path(orchestration.host.__file__).resolve().parent / "sandbox_docker.py"
PASS_HELPERS = ("pass_env", "pass_value", "pass_mount", "pass_feature", "pass_port")


class Refused(Die):
    """A stage helper's caller refused (`die`), or what it registered failed: the run stops, saying
    so with the caller named."""


class Helpers:
    """spec.sh's helpers for one owner's Python, in the stage `stage`."""

    def __init__(self, stage, who: str, env: dict):
        self.stage = stage   # for the services' Python: spec.sh's conversation (call, get, out, callback)
        self.who = who
        self.env = env

    # --- what the sandbox gets -----------------------------------------------------------------

    def pass_env(self, *names: str) -> None:
        """The stage environment's variables (`env`) into the container, each that is set and not empty."""
        for name in names:
            if self.env.get(name):
                self.stage.call("pass_value", name, self.env[name])

    def pass_value(self, name: str, value) -> None:
        self.stage.call("pass_value", name, value)

    def pass_mount(self, host_path, container_path: str, mode: str = "rw") -> None:
        self.stage.call("pass_mount", host_path, container_path, mode)

    def pass_feature(self, name: str) -> None:
        self.stage.call("pass_feature", name)

    def pass_port(self, container_port, host_port="", host_ip: str = "") -> None:
        """Published on this machine: on 127.0.0.1 unless `host_ip` says otherwise, on a port Docker
        picks unless `host_port` names one."""
        self.stage.call("pass_port", container_port, host_port, host_ip)

    def pass_build_arg(self, name: str, value) -> None:
        """For the image build: never a secret (build args are in the image's history)."""
        self.stage.call("pass_build_arg", name, value)

    def sibling_pass(self, helper=None, *args) -> None:
        """What `helper` (one of the pass_ helpers, or its name) would hand the sandbox, handed a
        container of the run's own beside it instead; with none, a sibling gets nothing of this
        owner's but what it passes so."""
        if helper is None:
            self.stage.call("sibling_pass")
            return
        name = helper if isinstance(helper, str) else getattr(helper, "__name__", "")
        if name == "pass_env":  # the values are this side's: the shell's would be its own
            self.stage.call("sibling_pass")
            for var in args:
                if self.env.get(var):
                    self.stage.call("sibling_pass", "pass_value", var, self.env[var])
            return
        self.stage.call("sibling_pass", name or repr(helper), *args)

    # --- the host's Docker ---------------------------------------------------------------------

    def sandbox_docker(self, op: str, payload=None) -> str:
        """The host's Docker, through the broker where there is one, as spec.sh's sandbox_docker:
        what the op prints (its result as JSON, or its stream). `payload` (the op's JSON, or for
        `spec` the entries) goes on stdin, never on the command line every user can read."""
        if payload is None:
            argv, stdin = [op], None
        elif op == "spec":
            argv, stdin = [op, "-"], "".join(f"{entry}\0" for entry in payload)
        else:
            argv, stdin = [op, "-"], payload if isinstance(payload, str) else json.dumps(payload)
        done = subprocess.run([sys.executable, str(_SANDBOX_DOCKER), *argv], input=stdin, env=self.env,
                              capture_output=True, text=True, check=False)
        if done.returncode:
            raise Die(f"sandbox_docker {op}: {done.stderr.strip() or f'exit status {done.returncode}'}")
        return done.stdout

    # --- later in the run, and once it is over ---------------------------------------------------

    def after_host_stages(self, fn) -> None:
        """Runs `fn()` once every host stage is done, still before the container starts, in the
        order every such function was registered in (the agent's host.sh's too). What it raises stops the run."""
        def after():
            try:
                fn()
            except Refused:
                raise
            except Exception as e:
                raise Refused(f"{self.who}: {e or type(e).__name__}") from e
        self.stage.call("stage_callback_hook", "after", self.stage.callback(after))

    def on_exit(self, fn) -> None:
        """Runs `fn()` once the run's container is gone, however the run ended. What it raises is
        said, and the other exit hooks run all the same."""
        def exit_hook():
            try:
                fn()
            except Exception as e:
                print(f"⚠️  {self.who}: {e or type(e).__name__}", file=sys.stderr, flush=True)
        self.stage.call("stage_callback_hook", "exit", self.stage.callback(exit_hook, exit=True))

    def die(self, message: str):
        """Stops the run with `message`, the caller named."""
        raise Refused(f"{self.who}: {message}")
