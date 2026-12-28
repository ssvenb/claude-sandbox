"""Acceptance tests of who works a run's plan out (REQUIREMENTS.md › Services › A run's plan and the user's own files: USR-01, USR-02, USR-04, USR-24; SECURITY.md: SEC-129), step 5.4 of stage 5: a driver
hands the sandbox service a run's arguments and the environment it is started with; the service has the user's executor work out the plan, as the job `plan`, and starts the session with it, or refuses the start.

What the plan holds and what the run then has of it: test_run_plan.py, whose checkout, user's files and driver these tests have (`planned`). The two sides are seen apart:
- what a driver asks for, by a server of the test's in the sandbox service's place (`planned.captured()`), while the user's files are gone;
- what the service asks of the user's executor, and makes of its answer, by a job executor of the test's in that one's place (`planned.asking()`, acceptance/planning.py), which has the job
  worked out as the real one would, or answers whatever the test says.
No document says what the parts of the driver's `start` and of the job's input are called, so what is in them is looked for wherever it is (planning.py's texts)."""
import json
import secrets
import subprocess
import sys

import pytest

from support.standins import AN_AGENT

from support.harness import load
from support.records import put_beside

from acceptance.planning import Opened, texts
from acceptance.services import SANDBOX, ask, close_run, holds, open_run

of_the_plan = load("src/interfaces/driver/tests/acceptance/test_run_plan.py")
planned, pytestmark = of_the_plan.planned, of_the_plan.pytestmark
RUN_ID, AGENTS, KEY, PEM, FILE, DEEP = (getattr(of_the_plan, name) for name in ("RUN_ID", "AGENTS", "KEY", "PEM", "FILE", "DEEP"))
KINDS = ["run", "resume", "terminal"]


def sessions(planned) -> list[dict]:
    said = ask(planned.sb.home, "list", name=SANDBOX[1])
    assert "ok" in said, said
    return said["ok"]


def nothing_of_it(planned, containers: int = 0) -> None:
    """USR-02: a start that was refused left no session, ran no hook, started no container of the agent's or the run's own, and put nothing of a plan anywhere."""
    assert sessions(planned) == [], f"USR-02: there is a session of a start that was refused: {sessions(planned)}"
    assert not planned.log.exists(), "USR-02: a hook of a run that was refused ran"
    made = [c[1] for c in of_the_plan.FakeDocker(planned.sb.tmp / "fake-docker").calls() if c[0] == "create"]
    assert len(made) == containers, f"USR-02: containers of a run that was refused: {made}"


def resumable(planned) -> None:
    """A run RUN_ID that has ended, to be resumed; no session of it is left."""
    planned.run()
    for s in sessions(planned):
        ask(planned.sb.home, "remove", {"id": s["id"]}, name=SANDBOX[1])
    planned.log.unlink()


# --- the driver's side: USR-01, USR-02 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_USR_01_USR_02_a_driver_asks_for_a_run_though_none_of_the_users_files_is_there_and_hands_on_nothing_of_them(planned, kind):
    """USR-01, USR-02: the settings directory, the host files and the authentications are away as the driver asks for a run (new, resumed, in a terminal): it asks the sandbox service all the same, with run.sh's
    arguments and the environment it was started with, and no plan. The user's files are put back, and that very request is sent to the real service: its run has what the files say then."""
    marker = f"of-the-driver-{secrets.token_hex(6)}"
    planned.sb.env["READER_MARKER"] = marker
    if kind == "resume":
        resumable(planned)
    planned.gone()
    asked = planned.captured(kind)
    said = texts(asked)
    assert "plan" not in asked, f"USR-02: the driver hands over a plan: {str(asked['plan'])[:500]}"
    assert {"--project", "p", "--role", "r", "--resume" if kind == "resume" else "--run-id", RUN_ID} <= set(said), f"USR-02: the run's arguments are not in the start: {sorted(asked)}"
    assert marker in said and "READER_MARKER" in said, f"USR-02: the environment the run is started with is not in the start: {sorted(asked)}"
    planned.write(greeting="as it is now", briefing="Be on time.")
    answer = ask(planned.sb.home, "start", asked, name=SANDBOX[1])
    assert "ok" in answer, f"USR-02: the start as the driver asked for it: {answer}"
    found = planned.logged(answer["ok"]["session"]["id"])
    assert found["greeting"] == "as it is now" and found["env"].get("WIDGET_KEY") == KEY and found["env"].get("READER_MARKER") == marker, f"USR-02: the run has {found['greeting']!r}, {found['env']}"


@pytest.mark.parametrize("kind", KINDS)
def test_USR_01_USR_02_a_driver_opens_none_of_the_users_files_for_a_run_and_hands_on_nothing_of_them(planned, kind):
    """USR-01, USR-02: with the user's files in place, the driver's process that asks for a run opens or lists nothing in the settings directory, and neither the host file nor the host directory, and what it hands the
    sandbox service holds no secret of theirs, nor what the project's file and the role say."""
    greeting, briefing = f"greeting-{secrets.token_hex(6)}", f"briefing-{secrets.token_hex(6)}"
    if kind == "resume":
        resumable(planned)
    planned.write(greeting=greeting, briefing=briefing)
    opened = Opened(planned.sb.tmp / "heard")
    planned.sb.env.update(opened.env)
    asked = json.dumps(planned.captured(kind))
    found = [path for path in opened.below(planned.dir, planned.one.parent, planned.folder) if path != str(planned.dir / "environment")]
    assert not found, f"USR-01: the driver opened the user's own files: {found}"
    for secret, what in ((KEY, "an entry's key"), (PEM, "an entry's file"), (AGENTS, "the agent's token"), (FILE, "the host file"), (DEEP, "what the host directory holds"), (greeting, "the project's file"), (briefing, "the role")):
        assert not holds(asked, secret), f"USR-02: the driver's start carries {what}"


# --- the service's side: USR-02, USR-04 --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_USR_02_USR_04_SVC_41_the_service_has_the_users_executor_work_the_plan_out_from_what_the_driver_handed_it(planned, kind):
    """USR-02, USR-04, SVC-41 (ARCHITECTURE.md's table of jobs): the job `plan`, without arguments, with a time limit, and as nobody: it is handed no token and no run's environment; its input is JSON that has the run's arguments, the environment the run is started with,
    of a run that is resumed its record, and the project's file that another run's record names (INST-138). While it is worked out there is no session of the run."""
    marker, own, elsewhere = f"of-the-driver-{secrets.token_hex(6)}", f"an-agent/20261226-{RUN_ID}-{secrets.token_hex(4)}", f"/nowhere/{secrets.token_hex(6)}.json"
    put_beside(planned.sb.home, "0d0d0d", {"agent": AN_AGENT, "profile": "p", "created": "20261220", "branch": "an-agent/20261220-0d0d0d", "file": elsewhere})
    if kind == "resume":
        put_beside(planned.sb.home, RUN_ID, {"agent": AN_AGENT, "profile": "p", "created": "20261220", "branch": own, "project": "p", "role": "r", "works_on": own, "parent": ""})
    with planned.asking(kind, READER_MARKER=marker) as asked:
        job = asked.planning()
        assert job["args"] == [] and not job["tokens"] and not job.get("env"), f"SVC-41, SVC-44, SVC-45: the job `plan` is handed {({k: job.get(k) for k in ('args', 'tokens', 'env')})}"
        assert isinstance(job.get("timeout"), (int, float)) and job["timeout"] > 0, f"SVC-41: the job has no time limit: {sorted(job)}"
        said = texts(json.loads(job["input"]))
        assert {"--project", "p", "--role", "r", RUN_ID} <= set(said), f"USR-02: the run's arguments are not in the job's input: {job['input'][:1500]}"
        assert marker in said, "USR-02: the environment the run is started with is not in the job's input"
        assert (own in said) == (kind == "resume"), "USR-02: the run's record is not in the job's input"
        assert elsewhere in said, "USR-02, INST-138: the project's file that a run's record names is not in the job's input"
        assert sessions(planned) == [], "USR-02: there is a session before there is a plan"
        asked.tell(job, 1, err="that will do")
        assert asked.over()[0] != 0


def test_USR_02_the_session_is_started_with_the_plan_that_the_users_executor_answered(planned):
    """USR-02: what the run has is what the user's executor worked out, whatever anybody else might read: with another greeting in what the job answered than in the project's file, the run's hook finds the answered one."""
    greeting, answered = (f"greeting-{secrets.token_hex(6)}" for _ in range(2))
    planned.write(greeting=greeting)
    with planned.as_executor() as asked:
        job = asked.planning()
        status, printed, complaint = asked.work(job)
        assert status == 0 and greeting in printed, f"USR-02: the job ended with {status}:\n{complaint[-2000:]}"
        asked.tell(job, 0, printed.replace(greeting, answered))
        status, said = asked.over()
    assert status == 0, f"USR-02: the driver could not start the run:\n{said[-2000:]}"
    assert planned.logged(json.loads(said.splitlines()[-1])["id"])["greeting"] == answered, "USR-02: the run does not go by the plan the user's executor answered"


def test_USR_02_the_plans_environment_is_the_runs_starters_and_nothing_of_the_executors_own(planned):
    """USR-02, SVC-44: the plan's environment is that which the run was started with: a variable of the user's executor's own is not in it, and one that both have is the starter's."""
    planned.service.restart(READER_OF_BOTH="the-executors", READER_OF_THE_EXECUTOR="the-executors")
    env = planned.run(READER_OF_BOTH="the-starters", READER_OF_THE_STARTER="the-starters")["env"]
    assert env.get("READER_OF_BOTH") == env.get("READER_OF_THE_STARTER") == "the-starters", f"USR-02: the run's hook has {env}"
    assert "READER_OF_THE_EXECUTOR" not in env, "SVC-44: the run has a variable of the user's executor's"


def test_INST_138_USR_02_the_plan_says_of_a_project_whose_file_is_elsewhere_whether_it_is_there(planned):
    """INST-138, USR-02: of the projects' files that the runs' records name, the plan says which are there (`known`), by which the service tells old images: the user's executor looks, no driver."""
    there, gone = planned.file(planned.sb.tmp / "elsewhere/there.json", "{}"), planned.sb.tmp / "elsewhere/gone.json"
    for run_id, file in (("0d0d0d", there), ("0e0e0e", gone)):
        put_beside(planned.sb.home, run_id, {"agent": AN_AGENT, "profile": "p", "created": "20261220", "branch": f"an-agent/20261220-{run_id}", "file": str(file)})
    known = planned.plan()["run"]["known"]
    assert known["files"] == {str(there): True, str(gone): False} and known["projects"] == ["p"] and known["groups"] == ["g"], f"INST-138: {known}"


def test_DEV_80_DEV_83_USR_02_a_run_whose_plan_has_a_demo_holds_its_branch_against_another(planned):
    """DEV-80, DEV-83, DEV-84, USR-02: that a run has a demo, which its role and its project's settings say, is known by its plan: while the session of one on fix/x runs, another run on fix/x is refused, naming the
    branch and the first run, and there is no session of it; the first one's session says that it has a demo."""
    planned.copy.plugin("waits", {"title": "waits", "priority": 1, "scope": "project", "settings": []}, of_the_plan.WAITS)
    planned.sb.env["CHANGED"] = str(planned.sb.tmp / "changed")
    more = planned.more

    planned.copy.plugin("has-a-demo", {"title": "has-a-demo", "priority": 60, "scope": "project", "demo": ["command"], "settings": [{"key": "command", "type": "string", "label": "Command"}]},
                        "def register(api):\n    pass\n")

    def with_a_demo():
        more()
        planned.configured.projects["p"]["plugins"].update({"waits": {"enabled": True}, "has-a-demo": {"enabled": True, "command": "serve"}})
        planned.configured.roles["r"]["demo"] = True
    planned.more = with_a_demo
    planned.write()

    def drive(run_id: str):
        script = f"""import json, sys
sys.path.insert(0, {str(planned.copy.root / 'src')!r})
from interfaces.driver.host import sessions
print(json.dumps(sessions.connect().run("p", "run", {run_id!r}, role="r", branch="fix/x")["session"]))"""
        return subprocess.run([sys.executable, "-c", script], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=90)
    first = drive(RUN_ID)
    try:
        assert first.returncode == 0, first.stderr[-2000:]
        assert [s["meta"].get("demo") for s in sessions(planned)] == [True], f"DEV-80: {sessions(planned)}"
        second = drive("0d0d0d")
        said = second.stdout + second.stderr
        assert second.returncode != 0 and "fix/x" in said and RUN_ID in said, f"DEV-83, DEV-84: the second run on the branch: exit {second.returncode}\n{said[-2000:]}"
        assert [s["run_id"] for s in sessions(planned)] == [RUN_ID], f"DEV-83: {sessions(planned)}"
    finally:
        for s in sessions(planned):  # its demo's container is the stand-in docker's: nothing is to be waited for
            ask(planned.sb.home, "remove", {"id": s["id"]}, name=SANDBOX[1])
        (planned.sb.tmp / "changed").touch()


def test_DEV_81_DEV_83_ORC_235_a_resumed_groups_run_holds_the_branch_that_its_record_keeps(planned):
    """DEV-81, DEV-83, ORC-235, USR-02: a project group's run with a demo was started on project p's branch fix/x, which its record keeps: resumed with neither named, it is refused while the session of a run of p on fix/x runs that has a demo, naming the
    branch and that run, and there is no session of it. Once that one is gone it is resumed."""
    planned.copy.plugin("waits", {"title": "waits", "priority": 1, "scope": "project", "settings": []}, of_the_plan.WAITS)
    planned.sb.env["CHANGED"] = str(planned.sb.tmp / "changed")
    more = planned.more

    planned.copy.plugin("has-a-demo", {"title": "has-a-demo", "priority": 60, "scope": "project", "demo": ["command"], "settings": [{"key": "command", "type": "string", "label": "Command"}]},
                        "def register(api):\n    pass\n")

    def with_a_demo():
        more()
        c = planned.configured
        c.projects["p"]["repo"] = "https://github.com/o/p.git"
        c.projects["p"]["plugins"].update({"waits": {"enabled": True}, "has-a-demo": {"enabled": True, "command": "serve"}})
        c.roles["r"]["demo"] = True
        c.roles["lead"] = {"demo": True, "groupSettings": {"g": {"orchestrates": True}}}
    planned.more = with_a_demo
    planned.write()
    put_beside(planned.sb.home, "0d0d0d", {"agent": AN_AGENT, "profile": "p", "created": "20261220", "branch": "an-agent/20261220-0d0d0d", "project": "p", "group": "g", "role": "lead", "works_on": "fix/x", "parent": "",
                                           "on": {"project": "p", "branch": "fix/x"}})

    def drive(asks: str):
        script = f"import json, sys\nsys.path.insert(0, {str(planned.copy.root / 'src')!r})\nfrom interfaces.driver.host import sessions\nprint(json.dumps(sessions.connect().run({asks})[\"session\"]))"
        return subprocess.run([sys.executable, "-c", script], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=90)
    resume = '"", "resume", "0d0d0d", group="g"'
    try:
        first = drive(f'"p", "run", {RUN_ID!r}, role="r", branch="fix/x"')
        assert first.returncode == 0, first.stderr[-2000:]
        refused = drive(resume)
        said = refused.stdout + refused.stderr
        assert refused.returncode != 0 and "fix/x" in said and RUN_ID in said, f"DEV-81, DEV-83: the group's run on the branch: exit {refused.returncode}\n{said[-2000:]}"
        assert [s["run_id"] for s in sessions(planned)] == [RUN_ID], f"DEV-83: {sessions(planned)}"
        ask(planned.sb.home, "remove", {"id": json.loads(first.stdout.splitlines()[-1])["id"]}, name=SANDBOX[1])
        again = drive(resume)
        assert again.returncode == 0, f"the check itself: nothing else stands in its way: {again.stderr[-2000:]}"
    finally:
        for s in sessions(planned):
            ask(planned.sb.home, "remove", {"id": s["id"]}, name=SANDBOX[1])
        (planned.sb.tmp / "changed").touch()


@pytest.mark.parametrize("picked, asked, wanted", [({}, "low", ("of-the-start", "low")), ({"model": "of-the-pick"}, "low", ("of-the-pick", "low")), ({"model": "of-the-pick", "effort": "high"}, "low", ("of-the-pick", "high"))],
                         ids=["nothing-picked", "a-model-picked", "both-picked"])
def test_SET_75_ORC_86_USR_02_a_resumed_run_goes_on_with_the_model_and_effort_its_record_has(planned, picked, asked, wanted):
    """SET-75, ORC-86, USR-02: the run's record says on which model it was started and what was picked in its composer since: its resumed session has the model last picked, else the one it was started on, and the effort last picked, else the one that
    the resume asks for. The driver hands over none of it but that effort: the record is the service's, and goes to the user's executor with the job."""
    put_beside(planned.sb.home, RUN_ID, {"agent": AN_AGENT, "profile": "p", "created": "20261220", "branch": f"an-agent/20261220-{RUN_ID}", "project": "p", "role": "r", "works_on": f"an-agent/20261220-{RUN_ID}",
                                         "parent": "", "model": "of-the-start", **({"picked": picked} if picked else {})})
    script = of_the_plan.DRIVE.format(src=str(planned.copy.root / "src")).replace('held.run("p", kind, run_id, role="r")', f'held.run("p", kind, run_id, role="r", effort={asked!r})')
    done = subprocess.run([sys.executable, "-c", script, "resume", RUN_ID], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stderr[-2000:]
    info = json.loads(done.stdout.splitlines()[-1])["info"]
    assert (info.get("model"), info.get("effort")) == wanted, f"SET-75, ORC-86: the resumed session has {info}"


# --- a start that comes to nothing: USR-02 ------------------------------------------------------------------------------------------------

def test_USR_02_where_there_can_be_no_plan_the_start_is_refused_with_why_and_there_is_no_session(planned):
    """USR-02 (ARCHITECTURE.md, A run's plan): the job `plan` fails, saying why: the service answers the driver's `start` with the kind `refused` and that message, the driver says it, and nothing of the run is there."""
    why = f"there is no such thing as {secrets.token_hex(6)}"
    start = planned.captured()
    with planned.asking() as asked:
        asked.tell(asked.planning(), 1, err=why)
        status, said = asked.over()
        assert status != 0 and why in said, f"USR-02: the driver, exit status {status}, does not say why:\n{said[-2000:]}"
        nothing_of_it(planned)
        with asked.beside(lambda: ask(planned.sb.home, "start", start, name=SANDBOX[1])) as answer:
            asked.tell(asked.planning(), 1, err=why)
        error = answer().get("error") or {}
        assert error.get("kind") == "refused" and why in error.get("message", ""), f"USR-02: the start is answered {answer()}"
        nothing_of_it(planned)


@pytest.mark.parametrize("wrong, named", [("no-such-role", "nobodys-role"), ("no-such-project", "nobodys-project"), ("a-project-file-that-is-no-json", "p.json")])
def test_USR_02_a_start_the_settings_stand_in_the_way_of_is_refused_naming_what(planned, wrong, named):
    """USR-02: the real user's executor finds that the run's role or project is none, or that the project's file cannot be read: the driver says so, naming it, and there is no session."""
    if wrong == "a-project-file-that-is-no-json":
        (planned.dir / "projects/p.json").write_text("{")
    project, role = named if wrong == "no-such-project" else "p", named if wrong == "no-such-role" else "r"
    script = of_the_plan.DRIVE.format(src=str(planned.copy.root / "src")).replace('held.run("p", kind, run_id, role="r")', f'held.run({project!r}, kind, run_id, role={role!r})')
    done = subprocess.run([sys.executable, "-c", script, "run", RUN_ID], cwd=planned.sb.cwd, env=planned.sb._env({}), capture_output=True, text=True, timeout=90)
    said = done.stdout + done.stderr
    assert done.returncode != 0 and named in said, f"USR-02: exit status {done.returncode}:\n{said[-2000:]}"
    nothing_of_it(planned)


def test_JOB_06_USR_02_without_the_users_executor_no_run_is_started_and_the_driver_names_it(planned):
    """JOB-06, USR-02: no user's executor is connected to the sandbox service: the start fails with a message that names it, and there is no session."""
    planned.service.executor.stop()
    try:
        done = planned.drive()
        said = done.stdout + done.stderr
        assert done.returncode != 0, f"USR-02: a run was started that nobody worked a plan out for: {done.stdout}"
        assert "executor" in said, f"JOB-06: the user's executor is not named:\n{said[-2000:]}"
        nothing_of_it(planned)
    finally:
        planned.service.executor.start()


def test_JOB_07_USR_02_an_executor_that_goes_as_it_works_the_plan_out_leaves_no_session(planned):
    """JOB-07, USR-02: the user's executor's connection ends before it has answered: the start fails, and there is no session; once one is connected again a run is started as ever."""
    with planned.asking() as asked:
        asked.planning()
        asked.executor.close()
        status, said = asked.over()
        assert status != 0, f"JOB-07: the driver started a run without a plan: {said[-1000:]}"
        nothing_of_it(planned)
    assert planned.run()["greeting"] == "hello"


# --- the run that is there already: INST-116 ----------------------------------------------------------------------------------------------

def test_INST_116_USR_02_a_run_that_runs_already_is_handed_back_whatever_became_of_its_settings(planned):
    """INST-116, USR-02: a start of a run whose session runs starts no second one, also where no plan could be worked out for it any more: the project's file and the rest of the settings are gone."""
    planned.copy.plugin("waits", {"title": "waits", "priority": 1, "scope": "project", "settings": []}, of_the_plan.WAITS)
    of_the_plan.with_plugin(planned, "waits")
    planned.sb.env["CHANGED"] = str(planned.sb.tmp / "changed")
    first = planned.drive()
    try:
        assert first.returncode == 0, first.stderr[-2000:]
        planned.gone()
        again = planned.drive("resume")
        assert again.returncode == 0, f"INST-116: the run that runs is not handed back:\n{again.stderr[-2000:]}"
        ids = [json.loads(done.stdout.splitlines()[-1])["id"] for done in (first, again)]
        assert ids[0] == ids[1] and [s["id"] for s in sessions(planned)] == ids[:1], f"INST-116: {ids}, {sessions(planned)}"
    finally:
        (planned.sb.tmp / "changed").touch()
    planned.logged(ids[0])


def test_INST_116_USR_02_two_starts_of_one_run_at_once_give_one_session(planned):
    """INST-116, USR-02: two drivers ask for the same run at once, while no plan of it is worked out yet: both are handed the same session, and there is one."""
    planned.copy.plugin("waits", {"title": "waits", "priority": 1, "scope": "project", "settings": []}, of_the_plan.WAITS)
    of_the_plan.with_plugin(planned, "waits")
    planned.sb.env["CHANGED"] = str(planned.sb.tmp / "changed")
    drivers = [subprocess.Popen(planned.driver(), cwd=planned.sb.cwd, env=planned.sb._env({}), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    try:
        said = [driver.communicate(timeout=120) for driver in drivers]
        assert [driver.returncode for driver in drivers] == [0, 0], f"INST-116: {[err[-1000:] for _, err in said]}"
        ids = {json.loads(out.splitlines()[-1])["id"] for out, _ in said}
        assert len(ids) == 1 and [s["id"] for s in sessions(planned)] == list(ids), f"INST-116: {ids}, {sessions(planned)}"
    finally:
        (planned.sb.tmp / "changed").touch()
        for driver in drivers:
            if driver.poll() is None:
                driver.kill()
                driver.communicate()
    planned.logged(ids.pop())


# --- SEC-129 -------------------------------------------------------------------------------------------------------------------------------

def test_SEC_129_SVC_27_nobody_but_the_driver_has_the_users_executor_work_a_plan_out(planned):
    """SEC-129, SVC-27: the driver's own `start`, sent by a plugin or the agent of a run that is open, by a polling job, that run's agent's container, an executor or a session's holder, each with a sound token: refused, naming the caller and the op, and
    the user's executor is asked nothing for it: the first job it is sent is that of the driver's own start after them all."""
    start, other = planned.captured(), "0d0d0d-aaaaaaaa"
    with planned.asking(READER_MARKER="the-drivers-own") as asked:
        opened = open_run(planned.sb.home, other, {"RUN_ID": "0d0d0d", "AGENT": AN_AGENT, "ENABLED_PLUGINS": "reader"}, SANDBOX[1])
        assert "ok" in opened, opened
        for identity in (f"plugin:reader@{other}", f"agent:{AN_AGENT}@{other}", "plugin:reader", f"agent:{AN_AGENT}", f"container@{other}", f"executor@{other}", "executor", "holder@0a1b2c3d"):
            said = ask(planned.sb.home, "start", start, identity, name=SANDBOX[1])
            error = said.get("error") or {}
            assert error.get("kind") == "refused" and identity.split("@")[0] in error.get("message", "") and "start" in error["message"], f"SVC-27: {identity}'s start is answered {said}"
        close_run(planned.sb.home, other, SANDBOX[1])
        job = asked.planning()
        assert "the-drivers-own" in texts(json.loads(job["input"])), "SEC-129: the user's executor was asked for a plan that no driver asked for"
        asked.tell(job, 1, err="that will do")
        asked.over()
