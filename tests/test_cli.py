"""drivers/cli/main.py: the command line driver, a run in this terminal and `--list`, what is held
on this machine: its lines, and run.sh itself against a session daemon of this test's own."""
import os
import subprocess
import sys
import time

import pytest
from support.harness import REPO, load

from interfaces.driver.host import sessions

cli = load("drivers/cli/main.py")


def summary(sid, **more):
    return {"id": sid, "run_id": "0a1b2c", "meta": {"project": "app", "role": "coder"}, "started": 1_800_000_000.0,
            "exit": None, "status": "working", "title": "Fix the board", **more}


def test_no_sessions_is_said_in_a_line():
    assert cli.listing([]) == ["No sessions."]


def test_the_sessions_are_rows_under_their_columns_the_running_ones_first(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    lines = cli.listing([
        summary("ended000", exit=3, status=None, started=1_800_000_000.0, title=""),
        summary("later000", started=1_800_000_600.0, status="question", meta={"project": "a-longer-project"}, title="x " * 50),
        summary("first000", started=1_800_000_060.0),
        summary("clean000", exit=0, status=None, started=1_800_000_900.0, run_id="", meta={}),
        summary("boots000", started=1_800_000_700.0, status=None, title="two\n lines"),
    ])
    assert lines[0].split() == list(cli.COLUMNS)
    assert [line.split()[0] for line in lines[1:]] == ["first000", "later000", "boots000", "ended000", "clean000"]
    assert lines[1] == "first000  app               0a1b2c  coder  working    2027-01-15 08:01  Fix the board"
    assert lines[2].startswith("later000  a-longer-project  0a1b2c  -      question   2027-01-15 08:10  x x x") and lines[2].endswith("x …")
    assert lines[3].split()[4] == "starting" and lines[3].endswith("two lines")  # one line each, whatever its name
    assert lines[4] == "ended000  app               0a1b2c  coder  ended (3)  2027-01-15 08:00"  # nothing trails a row
    assert lines[5].split()[1:5] == ["-", "-", "-", "ended"]
    assert len({line.index("STATUS") if "STATUS" in line else lines[0].index("STATUS") for line in lines}) == 1


def test_list_asks_the_session_daemon_and_everything_else_is_a_run(monkeypatch, capsys):
    held = [summary("first000")]
    monkeypatch.setattr(sessions, "connect", lambda: type("Held", (), {"list": lambda self: held})())
    ran = []
    monkeypatch.setattr(cli.runs, "main", lambda argv, prog: ran.append((argv, prog)) or 7)
    assert cli.main(["--list"]) == 0 and ran == []
    assert capsys.readouterr().out.splitlines()[1].startswith("first000  app")
    assert cli.main(["--project", "app", "--task", "--list"], prog="claude-sandbox") == 7  # a task's text, not ours
    assert ran == [(["--project", "app", "--task", "--list"], "claude-sandbox")]


def test_a_daemon_that_cannot_be_reached_is_a_refusal(monkeypatch, capsys):
    def unreachable():
        raise sessions.Failed("the session daemon did not start: see /x/daemon.log")
    monkeypatch.setattr(sessions, "connect", lambda: type("Held", (), {"list": lambda self: unreachable()})())
    assert cli.main(["--list"]) == 1
    assert capsys.readouterr().err == "❌ the session daemon did not start: see /x/daemon.log\n"


@pytest.fixture
def state(tmp_path):
    """A state directory of this test's own, and its session daemon gone again afterwards."""
    yield tmp_path / "state"
    quiet = sessions.connect(tmp_path / "state/claude-sandbox/sessions")
    quiet.spawn = False
    for s in quiet.list() if (quiet.dir / "daemon.sock").exists() else []:
        quiet.remove(s["id"])
    quiet.shutdown()


def test_run_sh_lists_what_another_driver_started(state, tmp_path):
    """The whole of it: run.sh, the session daemon it starts or finds, a session held under it."""
    env = {**os.environ, "XDG_STATE_HOME": str(state), "SANDBOX_SESSIONS_IDLE": "30"}
    empty = subprocess.run([REPO / "run.sh", "--list"], env=env, capture_output=True, text=True, timeout=60)
    assert (empty.returncode, empty.stdout, empty.stderr) == (0, "No sessions.\n", "")
    held = sessions.connect(state / "claude-sandbox/sessions")  # the web UI's server, say
    started = held.start(argv=[sys.executable, "-c", "import time; print('booting', flush=True); time.sleep(30)"], cwd=tmp_path,
                         run_id="0a1b2c", key="app/0a1b2c", meta={"project": "app", "role": "reviewer"},
                         prompt={"text": "Review pull request #12"})["session"]
    listed = subprocess.run([REPO / "run.sh", "--list"], env=env, capture_output=True, text=True, timeout=60)
    assert listed.returncode == 0 and listed.stderr == ""
    head, row = listed.stdout.splitlines()
    assert head.split() == list(cli.COLUMNS)
    assert row.split()[:5] == [started["id"], "app", "0a1b2c", "reviewer", "starting"] and row.endswith("Review pull request #12")


def test_the_usage_names_list_too():
    asked = subprocess.run([REPO / "run.sh", "--help"], capture_output=True, text=True, timeout=60)
    usage, ours = asked.stderr.splitlines()
    assert asked.returncode == 0 and usage.startswith(f"Usage: {REPO / 'run.sh'} [--project NAME]")
    assert ours.split() == [str(REPO / "run.sh"), "--list", *"the sessions held on this machine, whoever started them".split()]
    wrong = subprocess.run([REPO / "run.sh", "--nope"], capture_output=True, text=True, timeout=60)
    assert wrong.returncode == 1 and wrong.stderr.splitlines()[0] == "Unknown argument: --nope" and "--list" in wrong.stderr.splitlines()[-1]
