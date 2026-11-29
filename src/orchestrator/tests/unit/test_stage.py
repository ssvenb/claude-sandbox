"""src/orchestrator/stage.py and src/contract/host/stage.sh: the stages' bash process and its report."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from orchestrator import stage

# --- stage.py, around a stand-in for stage.sh ----------------------------------------------

@pytest.fixture
def script(tmp_path, monkeypatch):
    """stage.sh replaced by a bash snippet, which reports with `report_list <file> <item>…` and `reported`."""
    def use(body):
        path = tmp_path / "stage.sh"
        path.write_text('report_list() { f=$1; shift; printf "%s\\0" "$@" >"$SANDBOX_STAGE_REPORT/$f"; }\n'
                        'reported() { echo done >&"$SANDBOX_STAGE_REPORT_FD"; }\n' + body)
        monkeypatch.setattr(stage, "SCRIPT", path)
    return use


def test_the_environ_is_everything_resolved_with_this_python_first_on_path(tmp_path):
    env = stage.environ({"PATH": "/bin", "X": "1"}, config={"plugins": {"a": {}}}, agent_dir=tmp_path,
                        enabled=["a", "b"], resume="1")
    assert env == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1", "PROJECT_CONFIG_JSON": '{"plugins":{"a":{}}}',
                   "AGENT_DIR": str(tmp_path), "ENABLED_PLUGINS": "a b", "RESUME": "1"}
    assert stage.environ({}, config=None, agent_dir=tmp_path, enabled=[], resume="0")["PROJECT_CONFIG_JSON"] == ""


def test_a_host_stage_reports_its_spec_and_build_args_and_its_environment(script):
    script('report_list spec "env:A=a b" mount:rw:/y:/x\n: >"$SANDBOX_STAGE_REPORT/build"\n'
           'printf "K=v=w\\0_=bash\\0SHLVL=1\\0PWD=/\\0OLDPWD=/\\0noequals\\0" >"$SANDBOX_STAGE_REPORT/env"\nreported\nread -r _ || true\n')
    s = stage.Stage("host", {"PATH": os.environ["PATH"]})
    assert (s.report.spec, s.report.build, s.report.env, s.report.web) == (["env:A=a b", "mount:rw:/y:/x"], [], {"K": "v=w"}, None)
    assert s.finish() == 0


def test_a_web_stage_reports_its_json(script):
    script('echo \'{"lists": [], "poll": 30}\' >"$SANDBOX_STAGE_REPORT/web.json"\nreported\n')
    s = stage.Stage("web", {"PATH": os.environ["PATH"]})
    assert s.report.web == {"lists": [], "poll": 30} and s.report.spec == []
    assert s.finish() == 0


def test_the_stage_gets_its_mode_and_arguments_and_lasts_until_finish(script, tmp_path):
    seen, gone = tmp_path / "seen", tmp_path / "gone"
    script(f'echo "$*" >"{seen}"\nreported\nread -r _ || true\necho bye >"{gone}"\nexit 4\n')
    s = stage.Stage("web-action", {"PATH": os.environ["PATH"]}, "p", "act", "x y")
    assert seen.read_text() == "web-action p act x y\n"
    time.sleep(0.2)
    assert not gone.exists()
    assert s.finish() == 4 and gone.exists()
    assert s.finish() == 4  # its stdin already closed


@pytest.mark.parametrize("body, code", [("echo nope >&2\nexit 3\n", 3), ("exit 0\n", 1), ('echo half >&"$SANDBOX_STAGE_REPORT_FD"\n', 1)])
def test_a_stage_that_ends_without_reporting_fails_with_its_status(script, body, code):
    script(body)
    with pytest.raises(stage.StageFailed) as e:
        stage.Stage("host", {"PATH": os.environ["PATH"]})
    assert e.value.code == code and str(e.value) == ""


def test_what_the_stage_leaves_running_does_not_hold_it_up(script):
    """A proxy or the refresher keeps the report pipe open: the report is its one line, and a stage
    that dies without it is noticed all the same."""
    script('sleep 5 &\nreported\n')
    started = time.monotonic()
    stage.Stage("web-action", {"PATH": os.environ["PATH"]}).finish()
    script('sleep 5 &\nexit 2\n')
    with pytest.raises(stage.StageFailed) as e:
        stage.Stage("host", {"PATH": os.environ["PATH"]})
    assert e.value.code == 2 and time.monotonic() - started < 4


# --- stage.sh, the real one, with stand-in plugins and agent ------------------------------

@pytest.fixture
def staged(sb):
    """Runs src/contract/host/stage.sh in a mode over plugins and an agent made of the given scripts."""
    plugins, agent = sb.tmp / "plugins", sb.tmp / "agent"
    agent.mkdir()

    def run(mode, *args, scripts=(), enabled="", **env):
        for rel, body in scripts:
            path = sb.tmp / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        resolved = stage.environ(sb._env({"PLUGIN_ROOT": plugins, **env}), config={"plugins": {}}, agent_dir=agent,
                                 enabled=enabled.split(), resume="0")
        return stage.Stage(mode, resolved, *args)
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
    for context in ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "SANDBOX_STAGE_REPORT", "PLUGIN_NAME"):
        assert context not in env  # never exported by run.sh: not for docker
    assert s.finish() == 0 and log.read_text().endswith("agent\nhook\n")  # exit hooks once it is let go


def test_a_host_stage_refusing_fails_with_its_message(sb, staged, capfd):
    with pytest.raises(stage.StageFailed) as e:
        staged("host", enabled="one", scripts=[("plugins/one/host.sh", "die 'no key'\n")])
    assert e.value.code == 1 and "❌ no key" in capfd.readouterr().err


def test_a_web_stage_sources_the_plugins_web_sh(sb, staged):
    s = staged("web", enabled="one two", scripts=[("plugins/one/web.sh", 'web_note "from $PLUGIN_NAME"\n'),
                                                  ("plugins/two/host.sh", "die never\n")])
    assert s.report.web["notes"] == ["from one"]
    s.finish()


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
    done = subprocess.run(["bash", stage.SCRIPT, "host"], env=sb._env({}), capture_output=True, text=True, check=False)
    assert done.returncode and "stage.sh is started by run.sh" in done.stderr
