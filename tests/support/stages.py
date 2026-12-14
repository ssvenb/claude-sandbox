"""A run's host stage, as runs.py runs it, in this process: the sandbox service's Stage, the driver
interface's stages (the agent's home hooks, the plugins' host stages, the agent's host hooks, what
they left for after), its exit hooks once it is done. What Sandbox.stage (and so Sandbox.staged,
Sandbox.plugin and Sandbox.agent) runs: the harness's Run of it, its stdout and stderr (this
process's and what its hooks start, fd and all), the spec and build args."""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
from pathlib import Path

from interfaces.agent.host import agents
from interfaces.driver.host import stages
from interfaces.plugin.host import api, plugins
from common.host import Die
from services.sandbox.host.stage import Stage


def run(env: dict, *, plugin_names=(), home=False, host=False, during=None):
    """The host stage with `env`: the agent's home hooks (`home`), the named plugins' host stages in
    the order named, the agent's host hooks (`host`), what they left for after, then `during(stage)`
    (what the container would do meanwhile), then its exit hooks. A refusal is said as run.sh says it."""
    from support.harness import Run

    root = plugins.plugin_root()  # the checkout's, or the test's (Sandbox.roots)
    found = {p.name: p for p in plugins.discover(root)}
    with captured() as (out, err):
        stage = Stage(env)
        code = 0
        try:
            try:
                enabled = [found[name] for name in plugin_names]
                agent = agents.resolve_agent(env)
                agent_api = agents.load(agent) if (home or host) else agents.AgentApi(agent.name, agent.dir)
                loaded = {p.name: api.load(p, root) for p in enabled if p.python}
                tokens = api.tokens_of(loaded, root, stage.env, without_role=False)
                agent_run = stages.AgentRun(stage.spec, agent, dict(stage.env), tokens, enabled)
                if home:
                    agents.home_stage(agent_api, stage.spec, agent_run)
                api.plugins_host_stage(stage.spec, enabled, loaded, root, stage.env, tokens)
                if host:
                    agents.host_stage(agent_api, stage.spec, agent_run)
                stage.after_host_stages()
                if during is not None:
                    during(stage)
            finally:
                stage.finish()
        except Die as e:
            print(f"❌ {e}", file=sys.stderr, flush=True)
            code = 1
    return Run(code, out.text, err.text, list(stage.spec.entries), list(stage.spec.build))


class _Captured:
    def __init__(self):
        self.file = tempfile.TemporaryFile("a+", encoding="utf-8", errors="replace")
        self.text = ""


@contextlib.contextmanager
def captured():
    """What this process says on stdout and stderr, and what it starts says there too, into files
    of their own meanwhile: their text once the block is done."""
    out, err = _Captured(), _Captured()
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    saved = os.dup(1), os.dup(2)
    try:
        os.dup2(out.file.fileno(), 1)
        os.dup2(err.file.fileno(), 2)
        with contextlib.redirect_stdout(out.file), contextlib.redirect_stderr(err.file):
            yield out, err
    finally:
        for captured_, fd in ((out, 1), (err, 2)):
            captured_.file.flush()
            os.dup2(saved[fd - 1], fd)
            os.close(saved[fd - 1])
            captured_.file.seek(0)
            captured_.text = captured_.file.read()
            captured_.file.close()
