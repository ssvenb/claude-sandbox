"""src/services/sandbox/host/stage.py: a host stage's bash process and its report, around a stand-in
for the script the driver interface names."""
import os
import sys
import time
from pathlib import Path

import pytest

from services.sandbox.host import stage

@pytest.fixture
def script(tmp_path):
    """A stage script made of a bash snippet, which reports with `report_list <file> <item>…` and
    `reported`; `script.run(*args)` starts it as a Stage."""
    path = tmp_path / "stage.sh"

    def use(body):
        path.write_text('report_list() { f=$1; shift; printf "%s\\0" "$@" >"$SANDBOX_STAGE_REPORT/$f"; }\n'
                        'reported() { echo done >&"$SANDBOX_STAGE_REPORT_FD"; }\n' + body)
    use.run = lambda *args: stage.Stage(path, *args, env={"PATH": os.environ["PATH"]})
    return use


def test_the_stages_python_is_this_one(tmp_path):
    assert stage.with_python({"PATH": "/bin", "X": "1"}) == {"PATH": f"{Path(sys.executable).parent}:/bin", "X": "1"}
    assert stage.with_python({})["PATH"] == str(Path(sys.executable).parent)


def test_a_host_stage_reports_its_spec_and_build_args_and_its_environment(script):
    script('report_list spec "env:A=a b" mount:rw:/y:/x\n: >"$SANDBOX_STAGE_REPORT/build"\n'
           'printf "K=v=w\\0_=bash\\0SHLVL=1\\0PWD=/\\0OLDPWD=/\\0noequals\\0" >"$SANDBOX_STAGE_REPORT/env"\nreported\nread -r _ || true\n')
    s = script.run("host")
    assert (s.report.spec, s.report.build, s.report.env) == (["env:A=a b", "mount:rw:/y:/x"], [], {"K": "v=w"})
    assert s.report.json("web.json") is None
    assert s.finish() == 0


def test_a_stage_reports_a_document_of_its_own_by_its_name(script):
    script('echo \'{"lists": [], "poll": 30}\' >"$SANDBOX_STAGE_REPORT/web.json"\nreported\n')
    s = script.run("web")
    assert s.report.json("web.json") == {"lists": [], "poll": 30} and (s.report.spec, s.report.build, s.report.env) == ([], [], {})
    assert s.finish() == 0


def test_the_stage_gets_its_mode_and_arguments_and_lasts_until_finish(script, tmp_path):
    seen, gone = tmp_path / "seen", tmp_path / "gone"
    script(f'echo "$*" >"{seen}"\nreported\nread -r _ || true\necho bye >"{gone}"\nexit 4\n')
    s = script.run("web-action", "p", "act", "x y")
    assert seen.read_text() == "web-action p act x y\n"
    time.sleep(0.2)
    assert not gone.exists()
    assert s.finish() == 4 and gone.exists()
    assert s.finish() == 4  # its stdin already closed


@pytest.mark.parametrize("body, code", [("echo nope >&2\nexit 3\n", 3), ("exit 0\n", 1), ('echo half >&"$SANDBOX_STAGE_REPORT_FD"\n', 1)])
def test_a_stage_that_ends_without_reporting_fails_with_its_status(script, body, code):
    script(body)
    with pytest.raises(stage.StageFailed) as e:
        script.run("host")
    assert e.value.code == code and str(e.value) == ""


def test_what_the_stage_leaves_running_does_not_hold_it_up(script):
    """A proxy or the refresher keeps the report pipe open: the report is its one line, and a stage
    that dies without it is noticed all the same."""
    script('sleep 5 &\nreported\n')
    started = time.monotonic()
    script.run("web-action").finish()
    script('sleep 5 &\nexit 2\n')
    with pytest.raises(stage.StageFailed) as e:
        script.run("host")
    assert e.value.code == 2 and time.monotonic() - started < 4
