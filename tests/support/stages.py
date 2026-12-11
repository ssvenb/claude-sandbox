"""A host stage's snippet run as a run's host stage is: one bash held by the sandbox service's
stage.py (Stage), so that a plugin.py's hooks run when plugins_host_stage comes to its plugin, in
this process, beside the bash plugins' host.sh (SEC-29). What Sandbox.staged (and so Sandbox.plugin)
runs a snippet with: the same Run back as Sandbox.bash gives, its spec and build args as the
snippet left them, its exit hooks run once it is done (stdout and stderr theirs too)."""
from __future__ import annotations

import contextlib
import os
import signal
import tempfile
import threading
from pathlib import Path

from interfaces.plugin.host import api, plugins
from services.sandbox.host.stage import Stage, StageFailed


def python_plugins(root: Path) -> dict:
    """Every plugin under `root` whose host side is a plugin.py, loaded (register(api)): what the
    stage may ask for, as plugins_host_stage comes to one of them ("host:<name>")."""
    return {p.name: api.load(p, root) for p in plugins.discover(root) if p.python}


def run(sb, snippet: str, env: dict, timeout: float = 30):
    """`snippet` in a host stage's shell with stage.sh's libraries (HOST_LIBS), under stage.py, with
    `env`; the harness's Run of it: exit status, stdout, stderr, the spec and build args."""
    from support.harness import HOST_LIBS, REPO, Run, _nul_list

    dump = sb.tmp / "dump"
    for suffix in (".spec", ".build"):
        Path(f"{dump}{suffix}").unlink(missing_ok=True)
    script = sb.tmp / "stage-snippet.sh"
    pid = sb.tmp / "stage-snippet.pid"
    pid.unlink(missing_ok=True)
    script.write_text(f"""set -euo pipefail
echo $$ >"{pid}"
cd "{REPO}"
{HOST_LIBS}
{snippet}
{{ [ ${{#SANDBOX_SPEC[@]}} -eq 0 ] || printf '%s\\0' "${{SANDBOX_SPEC[@]}}"; }} >"{dump}.spec"
{{ [ ${{#BUILD_ARGS[@]}} -eq 0 ] || printf '%s\\0' "${{BUILD_ARGS[@]}}"; }} >"{dump}.build"
stage_reported
stage_serve
""")
    root = Path(env.get("PLUGIN_ROOT") or REPO / "plugins")
    callbacks = api.host_callbacks(python_plugins(root), root, env)
    # Appended to by both sides: what the bash says, and what a plugin.py's hooks print here (as in
    # a run, where both are the run's stdout and stderr).
    with tempfile.TemporaryFile("a+") as out, tempfile.TemporaryFile("a+") as err, \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        timer = threading.Timer(timeout, _kill, [pid])  # as subprocess.run's timeout: a hang fails the test
        timer.start()
        try:
            stage = Stage(script, env=env, stdout=out, stderr=err, callbacks=callbacks)
            code = stage.finish()  # its exit hooks, then it goes
        except StageFailed as e:  # it refused (die), having said why
            code = e.code
        finally:
            timer.cancel()
            out.flush()
            err.flush()
        out.seek(0)
        err.seek(0)
        return Run(code, out.read(), err.read(), _nul_list(Path(f"{dump}.spec")), _nul_list(Path(f"{dump}.build")))


def _kill(pid: Path) -> None:
    try:
        os.kill(int(pid.read_text()), signal.SIGKILL)
    except (OSError, ValueError):
        pass
