"""src/interfaces/driver/host/stage.sh: the host stage of a run, the real one, over stand-in
plugins and a stand-in agent; and the environment runs.py starts them in."""
import subprocess
import sys
from pathlib import Path

import pytest

from interfaces.driver.host import runs
from interfaces.plugin.host import api, plugins as plugin_interface
from services.sandbox.host import stage


def test_the_environ_is_everything_resolved_with_this_python_first_on_path(tmp_path):
    env = runs.environ({"PATH": "/bin", "X": "1", "HOME": "/h"}, config={"plugins": {"a": {}}}, agent_dir=tmp_path,
                       enabled=["a", "b"], resume="1")
    assert env == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1", "HOME": "/h", "PROJECT_CONFIG_JSON": '{"plugins":{"a":{}}}',
                   "AGENT_DIR": str(tmp_path), "ENABLED_PLUGINS": "a b", "RESUME": "1",
                   "WORKSPACE_MIRRORS": "/h/.agent-workspaces"}  # the one place it is said (plugins.py)
    assert runs.environ({}, config=None, agent_dir=tmp_path, enabled=[], resume="0")["PROJECT_CONFIG_JSON"] == ""


def test_the_environ_says_where_the_mirrors_are_whatever_the_shell_exports(tmp_path):
    """MIR-06 (#271 review 2): no setting; a shell's WORKSPACE_MIRRORS is dropped, not merged."""
    env = runs.environ({"HOME": "/h", "WORKSPACE_MIRRORS": "/elsewhere", "RESUME": "1"}, config=None, agent_dir=tmp_path,
                       enabled=[], resume="0")
    assert (env["WORKSPACE_MIRRORS"], env["RESUME"]) == ("/h/.agent-workspaces", "0")
    assert env["WORKSPACE_MIRRORS"] == runs.workspace_mirrors({"HOME": "/h"})


@pytest.fixture
def staged(sb):
    """Runs src/interfaces/driver/host/stage.sh in a mode over plugins and an agent made of the
    given files, the plugin.py ones loaded and handed it as runs.py does."""
    plugins, agent = sb.tmp / "plugins", sb.tmp / "agent"
    agent.mkdir()

    def run(mode, *args, scripts=(), enabled="", **env):
        for rel, body in scripts:
            path = sb.tmp / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            if rel.startswith("plugins/"):
                (path.parent / "plugin.json").write_text("{}")
        resolved = runs.environ(sb._env({"PLUGIN_ROOT": plugins, **env}), config={"plugins": {}}, agent_dir=agent,
                                enabled=enabled.split(), resume="0")
        loaded = {p.name: api.load(p, plugins) for p in plugin_interface.discover(plugins) if p.python}
        return stage.Stage(runs.STAGE_SH, mode, *args, env=resolved, callbacks=api.host_callbacks(loaded, plugins, resolved))
    return run


def test_a_host_stage_runs_the_agents_home_the_plugins_then_the_agents_host_sh(sb, staged):
    """PLG-18, PLG-38: a plugin's plugin.py in its turn; a host.sh beside it is never sourced."""
    log = sb.tmp / "log"
    write = f"open({str(log)!r}, 'a').write"
    s = staged("host", enabled="one two", scripts=[
        ("agent/home.sh", f'echo home >>{log}\npass_feature tun\nexport FROM_HOME=1\n'),
        ("plugins/one/plugin.py", (f"def start(run):\n    {write}(run.name + '\\n')\n    run.pass_build_arg('B', '1')\n"
                                   f"    run.on_exit(lambda: {write}('hook\\n'))\n"
                                   "def register(api):\n    api.on_start(start)\n")),
        ("plugins/two/plugin.py", (f"def start(run):\n    {write}(run.name + ' ' + ' '.join(run.agent_home_spec()) + '\\n')\n"
                                   "    run.pass_value('V', 'x y')\n"
                                   "def register(api):\n    api.on_start(start)\n")),
        ("plugins/two/host.sh", f'echo never >>{log}\n'),
        ("agent/host.sh", f'echo agent >>{log}\n')])
    assert log.read_text() == "home\none\ntwo feature:tun\nagent\n"
    assert (s.report.spec, s.report.build) == (["feature:tun", "env:V=x y"], ["--build-arg", "B=1"])
    env = s.report.env
    assert env["FROM_HOME"] == "1" and env["RUN_ID"] == "abc123"
    for context in ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "SANDBOX_STAGE_REPORT", "PLUGIN_NAME", "WORKSPACE_MIRRORS"):
        assert context not in env  # never exported by run.sh: not for docker
    assert s.finish() == 0 and log.read_text().endswith("agent\nhook\n")  # exit hooks once it is let go


def test_a_host_stage_refusing_fails_with_its_message(sb, staged, capfd):
    with pytest.raises(stage.StageFailed) as e:
        staged("host", scripts=[("agent/host.sh", "die 'no key'\n")])
    assert e.value.code == 1 and "❌ no key" in capfd.readouterr().err
    for mode in ("web", "bogus"):  # the host stage is the only one
        with pytest.raises(stage.StageFailed):
            staged(mode)
        assert f"stage.sh: unknown stage '{mode}'" in capfd.readouterr().err


def test_stage_sh_is_only_started_by_run_sh(sb):
    done = subprocess.run(["bash", runs.STAGE_SH, "host"], env=sb._env({}), capture_output=True, text=True, check=False)
    assert done.returncode and "stage.sh is started by run.sh" in done.stderr
