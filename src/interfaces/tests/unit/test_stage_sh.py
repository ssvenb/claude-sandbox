"""src/interfaces/driver/host/stage.sh: the host stages of a run, the real ones, over stand-in
plugins and a stand-in agent; and the environment runs.py starts them in."""
import subprocess
import sys
from pathlib import Path

import pytest

from interfaces.driver.host import runs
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
    """Runs src/interfaces/driver/host/stage.sh in a mode over plugins and an agent made of the given scripts."""
    plugins, agent = sb.tmp / "plugins", sb.tmp / "agent"
    agent.mkdir()

    def run(mode, *args, scripts=(), enabled="", **env):
        for rel, body in scripts:
            path = sb.tmp / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        resolved = runs.environ(sb._env({"PLUGIN_ROOT": plugins, **env}), config={"plugins": {}}, agent_dir=agent,
                                enabled=enabled.split(), resume="0")
        return stage.Stage(runs.STAGE_SH, mode, *args, env=resolved)
    return run


def test_a_host_stage_sources_the_agents_home_the_plugins_then_the_agents_host_sh(sb, staged):
    log = sb.tmp / "log"
    s = staged("host", enabled="one two", scripts=[
        ("agent/home.sh", f'echo home >>{log}\npass_feature tun\n'),
        ("plugins/one/host.sh", (f'echo "$PLUGIN_NAME" >>{log}\npass_build_arg B 1\nexport FROM_ONE=1\n'
                                 f'on_exit "echo hook >>{log}"\n')),
        ("plugins/two/host.sh", f'echo "$PLUGIN_NAME ${{AGENT_HOME_SPEC[*]}}" >>{log}\npass_value V "x y"\n'),
        ("agent/host.sh", f'echo agent >>{log}\n')])
    assert log.read_text() == "home\none\ntwo feature:tun\nagent\n"
    assert (s.report.spec, s.report.build) == (["feature:tun", "env:V=x y"], ["--build-arg", "B=1"])
    env = s.report.env
    assert env["FROM_ONE"] == "1" and env["RUN_ID"] == "abc123"
    for context in ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "SANDBOX_STAGE_REPORT", "PLUGIN_NAME", "WORKSPACE_MIRRORS"):
        assert context not in env  # never exported by run.sh: not for docker
    assert s.finish() == 0 and log.read_text().endswith("agent\nhook\n")  # exit hooks once it is let go


def test_a_host_stage_refusing_fails_with_its_message(sb, staged, capfd):
    with pytest.raises(stage.StageFailed) as e:
        staged("host", enabled="one", scripts=[("plugins/one/host.sh", "die 'no key'\n")])
    assert e.value.code == 1 and "❌ no key" in capfd.readouterr().err


def test_a_web_stage_sources_that_plugins_web_sh_alone(sb, staged, capfd):
    scripts = [("plugins/one/web.sh", 'web_note "from $PLUGIN_NAME"\nweb_tie_items .x\n'),
               ("plugins/two/web.sh", 'web_note "from $PLUGIN_NAME"\n'), ("plugins/two/host.sh", "die never\n")]
    s = staged("web", "two", enabled="one two", scripts=scripts)
    assert s.report.json("web.json")["notes"] == ["from two"] and s.report.json("web.json")["filters"] == []
    s.finish()
    with pytest.raises(stage.StageFailed):
        staged("web", enabled="one")
    assert "web needs a plugin." in capfd.readouterr().err


def test_a_web_action_runs_in_its_plugin(sb, staged, capfd):
    done = sb.tmp / "done"
    web = f'[ -z "${{WEB_ACTION:-}}" ] || {{ echo "$WEB_ACTION $WEB_ACTION_ARG" >{done}; web_action_done; }}\n'
    assert staged("web-action", "one", "close", "3", enabled="one", scripts=[("plugins/one/web.sh", web)]).finish() == 0
    assert done.read_text() == "close 3\n"
    for args, message in ((("web-action", "one", "close"), "web-action needs a plugin, an action and its argument."),
                          (("bogus",), "stage.sh: unknown stage 'bogus'")):
        with pytest.raises(stage.StageFailed):
            staged(*args, enabled="one")
        assert message in capfd.readouterr().err


def test_stage_sh_is_only_started_by_run_sh(sb):
    done = subprocess.run(["bash", runs.STAGE_SH, "host"], env=sb._env({}), capture_output=True, text=True, check=False)
    assert done.returncode and "stage.sh is started by run.sh" in done.stderr


@pytest.mark.parametrize("web, note", [
    ("die 'no token'\n", "Plugin 'one': its web.sh failed: no token"),
    ("echo 'Nope.' >&2\nexit 4\n", "Plugin 'one': its web.sh failed: Nope."),
    ("exit 3\n", "Plugin 'one': its web.sh failed: exit status 3"),
])
def test_a_failing_web_sh_is_a_note_saying_why_and_on_stderr_too(sb, capfd, web, note):
    """POLL-12 (#271 review): why, as its die said it, in the note the page shows."""
    root = sb.tmp / "plugins"
    (root / "one").mkdir(parents=True)
    (root / "one/web.sh").write_text(web)
    env = runs.environ(sb._env({"PLUGIN_ROOT": root}), config={"plugins": {}}, agent_dir=sb.tmp, enabled=["one"], resume="0")
    assert runs.web_source("one", env) == {"notes": [note]}
    assert note.rsplit(": ", 1)[1] in capfd.readouterr().err or web.startswith("exit 3")


def test_a_web_sh_s_part_is_what_it_reported(sb):
    root = sb.tmp / "plugins"
    (root / "one").mkdir(parents=True)
    (root / "one/web.sh").write_text('web_note hi\nweb_map_items .\n')
    env = runs.environ(sb._env({"PLUGIN_ROOT": root}), config={"plugins": {}}, agent_dir=sb.tmp, enabled=["one"], resume="0")
    part = runs.web_source("one", env)
    assert (part["notes"], part["filters"]) == (["hi"], [["map", "."]])
