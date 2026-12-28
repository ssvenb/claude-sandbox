"""src/interfaces/driver/host/plan_job.py: the job `plan` (USR-02), a run worked out from what its driver handed the sandbox service: what its session is started with and known by. What is
in its plan: test_plan.py, test_runs.py."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from common.host import Die
from interfaces.driver.host import entered, plan_job, runs, views
from support.standins import AGENTS, AN_AGENT, PLUGINS

IN_ITS_CONTAINER = ["/opt/venv/bin/python", "/opt/claude-sandbox/src/interfaces/driver/host/__main__.py"]  # a run's process there: the runs' image's (STK-07)
RUN = ["--run-id", "0a1b2c"]
ASKED = entered.of  # the product's own, before a test has a directory in the place of the services (conftest.py)


@pytest.fixture
def out(monkeypatch, tmp_path):
    """out(*args, **asked): the job's answer, runs.plan_of stood in for: `.asked` what it was asked of, `.demo` whether the runs have a demo, `.env` more of a plan's environment. The sandbox's settings
    directory is `.settings`."""
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path / "settings"))
    (tmp_path / "settings").mkdir()

    class Out:
        asked, demo, env, settings = [], False, {}, tmp_path / "settings"

        def __call__(self, *args, env=None, **asked):
            return plan_job.worked_out(list(args), {"HOME": "/h"} if env is None else env, **asked)
    out = Out()
    out.asked = []

    def plan_of(opts, *asked):
        out.asked.append((opts, *asked))
        return {"run": {"env": {"RUN_ID": opts["run_id"], "SANDBOX_ROLE": opts["role"] or "coder", "SANDBOX_DEMO": "1" if out.demo else "0", "RUN_BRANCH": opts["branch"] or f"an-agent/20261226-{opts['run_id']}",
                                "PROJECT_CONFIG_FILE": f"/projects/{opts['project']}.json" if opts["project"] else "", **out.env}}}
    monkeypatch.setattr(runs, "plan_of", plan_of)
    return out


def test_a_chats_session_is_its_runs_process_and_what_the_run_was_asked_for_with(out):
    said = out("--project", "app", "--resume", "0a1b2c", "--chat", "--role", "reviewer", "--branch", "fix/x")
    assert said == {"plan": said["plan"], "argv": [*IN_ITS_CONTAINER, "--project", "app", "--resume", "0a1b2c", "--chat", "--role", "reviewer", "--branch", "fix/x"], "ui": "chat",
                    "key": "app/0a1b2c", "meta": {"project": "app", "kind": "resume", "role": "reviewer", "branch": "fix/x"}, "locks": {}, "model": None, "effort": None}
    json.dumps(said)


def test_a_project_groups_run_is_its_groups_and_one_an_orchestrator_started_names_it(out):
    lead = out("--group", "work", *RUN, "--chat", "--role", "lead")
    assert lead["key"] == "@work/0a1b2c" and lead["meta"] == {"project": "", "kind": "run", "role": "lead", "branch": "", "group": "work"}
    on = out("--group", "work", "--project", "app", *RUN, "--chat", "--role", "lead", "--branch", "fix/x")
    assert on["key"] == "@work/0a1b2c" and (on["meta"]["project"], on["meta"]["group"], on["meta"]["branch"]) == ("app", "work", "fix/x")
    child = out("--project", "app", *RUN, "--chat", "--role", "coder", "--parent", "ffffff")
    assert child["meta"] == {"project": "app", "kind": "run", "role": "coder", "branch": "", "parent": "ffffff"}


def test_ORC_269_a_session_that_was_given_no_role_has_none_but_run_shs_which_says_the_one_it_takes(out):
    assert out("--project", "app", *RUN, "--chat")["meta"]["role"] == ""
    assert out("--project", "app", *RUN, "--chat", directory="/")["meta"]["role"] == "coder"


def test_whoever_resumes_a_run_finds_the_effort_base_and_target_it_was_started_with(out):
    """SET-76."""
    said = out("--project", "app", *RUN, "--chat", "--base", "fix/by-hand", "--target", "lead/x", effort="high")
    assert {k: said["meta"][k] for k in ("base", "target", "effort")} == {"base": "fix/by-hand", "target": "lead/x", "effort": "high"} and said["effort"] == "high"


def test_INST_01_a_run_without_a_project_is_known_by_the_directory_it_is_started_in(out, tmp_path, monkeypatch):
    monkeypatch.chdir("/")
    said = out(*RUN, directory=str(tmp_path))
    assert (said["ui"], said["key"], said["meta"]) == ("terminal", f"{tmp_path}/0a1b2c", {"project": "", "kind": "run", "role": "coder", "branch": "", "cwd": str(tmp_path)})
    assert out.asked[0][2] == str(tmp_path) and Path.cwd() == tmp_path  # where a relative path of its environment is meant from
    assert out(*RUN, directory="/nowhere")["key"] == "/nowhere/0a1b2c"  # the executor need not have it


def test_the_plan_is_of_the_starters_environment_and_the_record(out):
    record = {"agent": "an-agent"}
    out(*RUN, env={"HOME": "/h", "A": "1"}, record=record)
    [(opts, env, directory, *rest)] = out.asked
    assert (opts["run_id"], env, directory, rest) == ("0a1b2c", {"HOME": "/h", "A": "1"}, "", [record])
    with pytest.raises(Die, match="Unknown argument: --bogus"):
        out("--bogus")


def test_a_resumed_chat_is_told_the_model_and_effort_it_last_ran_with(out):
    """SET-75: the last picked in its composer, which wins over what its starter names, else the model it started on; a new run, or one in a terminal, none of it."""
    rec, resume = {"agent": "an-agent", "profile": "", "model": "large", "effort": ""}, ["--project", "app", "--resume", "0a1b2c"]
    picked = {**rec, "picked": {"model": "sonnet", "effort": "low"}}
    told = [(s["model"], s["effort"]) for s in (
        out(*resume, "--chat", record=rec), out(*resume, "--chat", record=rec, effort="high"), out(*resume, "--chat", record=picked, effort="high"), out(*resume, "--chat", record={**rec, "model": ""}),
        out(*resume, "--chat"), out(*resume, record=picked), out("--project", "app", *RUN, "--chat", record=picked, effort="high"))]
    assert told == [("large", None), ("large", "high"), ("sonnet", "low"), (None, None), (None, None), (None, None), (None, "high")]


# --- a branch's demo lock ------------------------------------------------------------------

def test_a_branchs_demo_lock_is_keyed_on_the_project_and_the_branch():
    assert plan_job.demo_locks("app", "0a1b2c", "fix/x") == {"demo app branch fix/x": "The demo of branch fix/x of app"}
    assert plan_job.demo_locks("site", "0a1b2c", "fix/x").keys() != plan_job.demo_locks("app", "0a1b2c", "fix/x").keys()


def test_DEV_82_a_per_run_branch_is_its_runs_and_one_of_its_own_not_known_yet_is_held_by_its_run():
    """A session on a branch of its own holds its run's lock; a session started on that branch,
    once it is pushed, contends for it (the branch carries the run's id)."""
    own = plan_job.demo_locks("app", "0a1b2c")
    assert own == {"demo app run 0a1b2c": ""}  # its branch is not known here: whoever holds it names it
    later = plan_job.demo_locks("app", "ffffff", "an-agent/20261209-0a1b2c")
    assert set(own) < set(later) and later["demo app run 0a1b2c"] == "The demo of branch an-agent/20261209-0a1b2c of app"
    assert set(plan_job.demo_locks("app", "ffffff", "fix/x-0a1b2c")) == {"demo app branch fix/x-0a1b2c"}  # no per-run branch


def test_DEV_81_a_session_with_a_demo_says_so_and_holds_the_lock_of_its_branch_of_its_project(out):
    branch, held = ["--branch", "fix/x"], plan_job.demo_locks("app", "0a1b2c", "fix/x")
    assert "demo" not in out("--project", "app", *RUN, *branch)["meta"] and out("--project", "app", *RUN, *branch)["locks"] == {}
    out.demo = True
    said = out("--project", "app", *RUN, *branch)
    assert said["meta"]["demo"] is True and said["locks"] == held
    assert out("--project", "app", "--resume", "0a1b2c")["locks"] == plan_job.demo_locks("app", "0a1b2c")
    assert out("--group", "work", "--role", "lead", "--project", "app", *RUN, *branch)["locks"] == held
    assert out("--group", "work", *RUN)["locks"] == {}  # of no project
    out.env = {"PROJECT_CONFIG_FILE": "/elsewhere/app.json"}
    assert out(*RUN, *branch, directory="/")["locks"] == held  # the project's file names it


def test_DEV_81_ORC_235_a_resumed_groups_run_holds_the_lock_of_the_project_and_branch_its_record_keeps(sb, tmp_path, monkeypatch):
    """Regression: the lock went by the arguments, the run by its record, so two demos ran on one branch. Worked out from settings there are, by runs.plan_of itself."""
    (tmp_path / "shipped/shows").mkdir(parents=True)
    (tmp_path / "shipped/shows/plugin.json").write_text(json.dumps({"demo": ["port"], "settings": [{"key": "port", "type": "integer"}]}))
    sb.roots(plugins_dir=tmp_path / "shipped")
    settings = tmp_path / "settings"
    for name, text in {"settings.json": {"groups": ["work"]}, "roles.json": {"lead": {"demo": True, "groupSettings": {"work": {"orchestrates": True}}}},
                       "projects/app.json": {"group": "work", "plugins": {"shows": {"enabled": True, "port": 5173}}}, "projects/other.json": {"group": "work"}, "groups/work.json": {"agent": AN_AGENT}}.items():
        (settings / name).parent.mkdir(parents=True, exist_ok=True)
        (settings / name).write_text(json.dumps(text))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(settings))
    env, own = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "ENTERED_HERE": str(settings)}, "an-agent/20261226-0a1b2c"
    ways = [["--group", "work", "--role", "lead"], [], ["--group", "work", "--role", "lead", "--project", "other", "--branch", "y"]]

    def locks(branch):
        rec = {"agent": "an-agent", "profile": "", "branch": own, "group": "work", "role": "lead", "parent": "", "on": {"project": "app", "branch": branch}}
        return [plan_job.worked_out([*way, "--resume", "0a1b2c"], env, str(tmp_path), record=rec)["locks"] for way in ways]
    assert locks("fix/x") == [plan_job.demo_locks("app", "0a1b2c", "fix/x")] * 3
    assert locks("") == [plan_job.demo_locks("app", "0a1b2c")] * 3  # on a branch of its own


# --- as a job ------------------------------------------------------------------------------------------

def test_USR_02_the_job_answers_a_run_worked_out_from_its_input_or_why_there_can_be_none(sb, tmp_path):
    settings = sb.tmp / "settings"
    settings.mkdir()
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)
    sb.config({"agentVersion": "1.2.3", "agents": {"an-agent": {}}, "plugins": {}})
    sb.own_checkout(PLUGINS, AGENTS)  # what a process of its own finds (SEC-28)
    env = {k: v for k, v in sb._env({}).items() if k != "ENTERED_HERE"}
    executors = {"HOME": env["HOME"], "PATH": env["PATH"]}  # whose environment is not the run's
    env["ENTERED_HERE"] = str(settings)  # support/entered.py

    def job(**asked):
        return subprocess.run([*views.JOB, "plan"], input=json.dumps({"args": ["--project", "project", "--run-id", "0a1b2c"], "directory": str(tmp_path), "record": None, **asked}), env=executors,
                              capture_output=True, text=True, timeout=60)
    done = job(env={**env, "OF_THE_STARTER": "1"})
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["plan"]["run"]["env"]["OF_THE_STARTER"] == "1" and said["key"] == "project/0a1b2c" and said["argv"] == [*IN_ITS_CONTAINER, "--project", "project", "--run-id", "0a1b2c"]
    done = job(env=env, args=["--run-id", "0a1b2c"])
    assert (done.returncode, done.stdout, done.stderr) == (1, "", "Name the project (--project NAME) or the project group (--group NAME) to run.\n")


def test_USR_02_the_services_are_asked_as_this_job_knows_them_not_as_the_environment_of_whoever_starts_the_run(out, services_home, stand_in, monkeypatch):
    """Regression: they were asked at the addresses, and with the token in the HOME, of the terminal that run.sh was started in, which names none: no run started."""
    monkeypatch.undo()  # the directory in their place
    stand_in("sandbox", lambda request: {"ok": {"held": {"project:p": {"group": "g"}}, "versions": {"project:p": 1}}})
    stand_in("credentials", lambda request: {"ok": {"entries": {"k": {"type": "t"}}, "files": {}, "versions": {}} if request["op"] == "entered" else {"entry": {"type": "t"}, "files": {}, "version": 2}})
    monkeypatch.setattr(entered, "_now", None)
    for name, value in services_home.env.items():
        monkeypatch.setenv(name, value)
    found = []

    def plan_of(opts, env, *_):
        now = ASKED(env)
        found.append((now.projects, now.entries, now.authentication("k")["version"]))
        return {"run": {"env": {"RUN_ID": "0a1b2c", "SANDBOX_ROLE": "", "SANDBOX_DEMO": "0", "RUN_BRANCH": "x"}}}
    monkeypatch.setattr(runs, "plan_of", plan_of)
    plan_job.worked_out(["--project", "p", *RUN], {"PATH": "/usr/bin", "HOME": "/home/of-the-user"}, directory="/")
    assert found == [(["p"], {"k": {"type": "t"}}, 2)]
