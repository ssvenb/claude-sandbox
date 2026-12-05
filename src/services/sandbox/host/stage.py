"""A host stage as a process: one bash running a stage script, which lives as long as the run does.

Whoever composes a run (the driver interface, layer 5) names the script; this service only holds the
process and reads what it reports. The script is sourced with spec.sh's helpers, which write the
report: files in a directory (NUL-separated lists `spec`, `build`, `env`; anything else by its
name, such as a JSON document), then one line, "done", on a pipe.

For a run, that bash outlives the stage: what was registered with `on_exit` (and whatever a stage
left running: a credentials refresher, a proxy) must last as long as the container does. It waits
on its stdin; closing that (finish(), or this process dying for any reason) lets it run the exit
hooks and go.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from common.host import SANDBOX, Die

# What bash itself puts in its environment, not anything a plugin exported.
SHELL_NOISE = {"_", "SHLVL", "PWD", "OLDPWD"}


@dataclass
class Report:
    files: dict = field(default_factory=dict)   # everything the stage wrote, by file name

    def _list(self, name: str) -> list[str]:
        data = self.files.get(name, b"").decode("utf-8", "surrogateescape")
        return data.split("\0")[:-1] if data else []

    @property
    def spec(self) -> list[str]:
        """What the stage hands the sandbox (spec.sh's SANDBOX_SPEC)."""
        return self._list("spec")

    @property
    def build(self) -> list[str]:
        """Its build args (BUILD_ARGS)."""
        return self._list("build")

    @property
    def env(self) -> dict:
        """Its exported environment, for docker build and run."""
        pairs = (item.split("=", 1) for item in self._list("env") if "=" in item)
        return {k: v for k, v in pairs if k not in SHELL_NOISE}

    def json(self, name: str):
        """A JSON document it wrote, None without one."""
        return json.loads(self.files[name]) if name in self.files else None


def with_python(env: dict) -> dict:
    """`env` with this Python first on PATH: the stages' python3 is this one, in the checkout's uv
    environment, with its packages."""
    path = os.pathsep.join(filter(None, [str(Path(sys.executable).parent), env.get("PATH")]))
    return {**env, "PATH": path}


def _read_report(proc: subprocess.Popen, fd: int) -> bytes:
    """The stage's one line ("done"), or what there is once it exits without one. Not read to EOF:
    what the stage left running (a proxy, the credentials refresher) holds the pipe open too."""
    data = b""
    while not data.endswith(b"\n"):
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            data += chunk
        elif proc.poll() is not None:
            ready, _, _ = select.select([fd], [], [], 0)
            if not ready:
                break
    return data


class Stage:
    """One bash running `script` with `args` (its mode first: `host`, `web`…)."""

    def __init__(self, script, *args: str, env: dict, stdout=None):
        with tempfile.TemporaryDirectory(prefix="sandbox-stage-") as report:
            r, w = os.pipe()
            try:
                self.proc = subprocess.Popen(["bash", str(script), *args], cwd=SANDBOX,
                                             env={**env, "SANDBOX_STAGE_REPORT_FD": str(w),
                                                  "SANDBOX_STAGE_REPORT": report},
                                             pass_fds=(w,), stdin=subprocess.PIPE, stdout=stdout)
            finally:
                os.close(w)
            try:
                done = _read_report(self.proc, r)
            finally:
                os.close(r)
            if done != b"done\n":
                self.proc.stdin.close()
                raise StageFailed(self.proc.wait() or 1)
            self.report = Report({f.name: f.read_bytes() for f in Path(report).iterdir() if f.is_file()})

    def finish(self) -> int:
        """Lets the stage go: its exit hooks run, its refresher stops. Its exit status."""
        if self.proc.stdin and not self.proc.stdin.closed:
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
        return self.proc.wait()


class StageFailed(Die):
    """The stage refused (a plugin's `die`, which already said why) with this exit status."""

    def __init__(self, code: int):
        super().__init__("")
        self.code = code
