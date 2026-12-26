"""src/interfaces/driver/host/sessions.py: sessions, for a driver: a run as a chat session of the
sandbox's session daemon, and the daemon as a driver asks it."""
import os

import pytest
from support.records import keep
from support import plans
from support.harness import host_environment

from interfaces.driver.host import runs, sessions
from interfaces.service.host import sandbox as client
from services.sandbox.host import sessions as service


IN_ITS_CONTAINER = ["/opt/venv/bin/python", "/opt/claude-sandbox/src/interfaces/driver/host/__main__.py"]  # a run's process there: the host image's (STK-07)


def test_a_session_is_a_run_of_the_driver_interfaces_as_a_chat_under_its_run_id():
    run = [*runs.command(), "--project", "app"]  # a process of its own, which takes run.sh's arguments
    assert sessions.command("app", "run", "0a1b2c") == [*run, "--run-id", "0a1b2c", "--chat"]
    assert sessions.command("app", "resume", "0a1b2c") == [*run, "--resume", "0a1b2c", "--chat"]
    assert sessions.command("app", "run", "0a1b2c", "reviewer")[-3:] == ["--chat", "--role", "reviewer"]
    assert sessions.command("app", "resume", "0a1b2c", "", "fix/x")[-3:] == ["--chat", "--branch", "fix/x"]
    # A project group's run, and one another run's agent started.
    assert sessions.command("", "run", "0a1b2c", "lead", group="work") == [
        *runs.command(), "--group", "work", "--run-id", "0a1b2c", "--chat", "--role", "lead"]
    assert sessions.command("app", "run", "0a1b2c", "coder", parent="ffffff")[-2:] == ["--parent", "ffffff"]
    # GW-40: a branch of its own, cut from the base it is given.
    assert sessions.command("app", "run", "0a1b2c", base="fix/x")[-2:] == ["--base", "fix/x"]
    # SET-76: where its work lands, given.
    assert sessions.command("app", "run", "0a1b2c", base="fix/x", target="lead/x")[-4:] == ["--base", "fix/x", "--target", "lead/x"]


@pytest.fixture
def plan(monkeypatch):
    return plans.stand_in(monkeypatch)


@pytest.fixture
def asked(monkeypatch, plan):
    """The session daemon, as it is asked: what a start was given; it has the sessions `.listed`."""
    class Asked(list):
        listed = []
    asked = Asked()

    def call(self, op, **args):
        if op == "list":
            return asked.listed
        asked.append((op, args))
        return {"session": {"id": "x"}, "new": True}
    monkeypatch.setattr(client.Client, "call", call)
    return asked


def test_a_run_is_started_with_this_drivers_environment_in_its_plan_and_what_makes_it_one_run(asked, plan, monkeypatch, tmp_path):
    monkeypatch.setenv("SANDBOX_WEB_BIND", "127.0.0.1")
    held = sessions.connect({"HOME": str(tmp_path)})
    assert isinstance(held, client.Client) and held.env == {"HOME": str(tmp_path)}
    told = held.run("app", "resume", "0a1b2c", role="reviewer", branch="fix/x", info={"model": "fable"})
    assert told == {"session": {"id": "x"}, "new": True}
    [(op, args)] = asked
    assert op == "start" and args["argv"] == [
        *IN_ITS_CONTAINER, "--project", "app", "--resume", "0a1b2c", "--chat", "--role", "reviewer", "--branch", "fix/x"]
    assert (args["ui"], args["run_id"], args["key"]) == ("chat", "0a1b2c", "app/0a1b2c")
    assert args["meta"] == {"project": "app", "kind": "resume", "role": "reviewer", "branch": "fix/x"}
    assert args["info"] == {"model": "fable"} and args["prompt"] is None
    # Its own environment, not the daemon's, in the run's plan alone (USR-02), as its directory is nothing to the run.
    assert not {"env", "cwd"} & set(args) and plan[0][1] == dict(os.environ) and plan[0][1]["SANDBOX_WEB_BIND"] == "127.0.0.1"


def test_a_project_groups_run_is_its_groups_and_one_an_orchestrator_started_names_it(asked, plan, tmp_path):
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("", "run", "0a1b2c", role="lead", group="work")
    held.run("app", "run", "abcdef", role="coder", parent="0a1b2c", task="fix it", env={"HOME": "/h"})
    [(_, lead), (_, child)] = asked
    assert lead["key"] == "@work/0a1b2c" and lead["argv"] == [*IN_ITS_CONTAINER, "--group", "work", "--run-id", "0a1b2c", "--chat", "--role", "lead"]
    assert lead["meta"] == {"project": "", "kind": "run", "role": "lead", "branch": "", "group": "work"}
    assert child["key"] == "app/abcdef" and child["argv"][-2:] == ["--parent", "0a1b2c"]
    assert child["meta"] == {"project": "app", "kind": "run", "role": "coder", "branch": "", "parent": "0a1b2c"}
    assert plan[1][1] == {"HOME": "/h"}  # its starter's, given: an orchestrator's server hands its own run's less
    assert sessions.key("", "0a1b2c", "work") == "@work/0a1b2c"
    assert lead["effort"] is None and "effort" not in child["meta"]


def test_a_run_at_an_effort_is_started_at_it_and_keeps_it_in_its_meta(asked, tmp_path):
    """ORC-84, ORC-86: whoever resumes it finds the effort it was started at."""
    sessions.connect({"HOME": str(tmp_path)}).run("app", "run", "abcdef", role="coder", parent="0a1b2c", task="fix it", effort="high")
    [(_, args)] = asked
    assert args["effort"] == "high" and args["meta"]["effort"] == "high"


def test_a_run_given_a_base_is_started_with_it_and_keeps_it_in_its_meta(asked, tmp_path):
    """GW-40: a resumed run that never pushed is cut from it again."""
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "run", "abcdef", role="coder", base="fix/by-hand")
    [(_, args)] = asked
    assert args["argv"][-2:] == ["--base", "fix/by-hand"] and args["meta"]["base"] == "fix/by-hand"
    for bad in (dict(branch="fix/x", base="dev"), dict(base="a..b")):
        with pytest.raises(ValueError, match="a base is a branch's name"):
            held.run("app", "run", "abcdef", **bad)
    with pytest.raises(ValueError, match="a project group's"):
        held.run("", "run", "abcdef", group="work", base="dev")


def test_a_run_given_a_target_is_started_with_it_and_keeps_it_in_its_meta(asked, tmp_path):
    """SET-76, ORC-179: whoever resumes it gives it the target again."""
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "run", "abcdef", role="coder", branch="fix/x", target="lead/x")
    [(_, args)] = asked
    assert args["argv"][-2:] == ["--target", "lead/x"] and args["meta"]["target"] == "lead/x"
    with pytest.raises(ValueError, match="a target is a branch's name"):
        held.run("app", "run", "abcdef", target="a..b")


@pytest.mark.parametrize("project, group, branch, parent, error", [
    ("", "", "", "", "a run is a project's, or a project group's"),
    ("", "work", "fix/x", "", "a run is a project's, or a project group's"),
    ("", "../x", "", "", "a run is a project's, or a project group's"),
    ("app", "", "", "nope", "a parent is a run's id"),
])
def test_a_group_or_a_parent_that_is_none_is_refused(asked, tmp_path, project, group, branch, parent, error):
    with pytest.raises(ValueError, match=error):
        sessions.connect({"HOME": str(tmp_path)}).run(project, "run", "0a1b2c", branch=branch, group=group, parent=parent)
    assert asked == []


@pytest.mark.parametrize("project", ["", "app"])
def test_a_group_run_takes_no_base(asked, tmp_path, project):
    """ORC-239: a project group's run, on a project or not, is given no base."""
    with pytest.raises(ValueError, match="no base"):
        sessions.connect({"HOME": str(tmp_path)}).run(project, "run", "0a1b2c", group="work", base="dev")
    assert asked == []


def test_a_group_run_on_a_project_runs_with_both_and_its_branch(asked, tmp_path):
    """ORC-231, ORC-74: a project group's run on a project: run.sh's --group and --project, the branch
    picked, kept in its meta with both; still its group's run (ORC-232)."""
    sessions.connect({"HOME": str(tmp_path)}).run("app", "run", "0a1b2c", role="lead", branch="fix/x", group="work")
    [(_, args)] = asked
    assert args["argv"][2:6] == ["--group", "work", "--project", "app"]
    assert args["argv"][args["argv"].index("--branch") + 1] == "fix/x"
    assert (args["meta"]["project"], args["meta"]["group"], args["meta"]["branch"]) == ("app", "work", "fix/x")
    assert args["key"] == "@work/0a1b2c"


def test_a_new_runs_task_and_pictures_are_its_first_message(asked, tmp_path):
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "run", "0a1b2c", task="fix it")
    held.run("app", "run", "0a1b2c", images=[{"type": "image/png", "data": "aGk="}])
    assert [args["prompt"] for _, args in asked] == [{"text": "fix it", "images": None},
                                                     {"text": "", "images": [{"type": "image/png", "data": "aGk="}]}]


@pytest.mark.parametrize("kind, run_id, branch, error", [
    ("shell", "0a1b2c", "", "kind must be run or resume"), ("run", "x; rm -rf", "", "6-hex-char run_id"),
    ("run", None, "", "6-hex-char run_id"), ("run", "0a1b2c", "-rf", "a branch is a branch's name"),
    ("run", "0a1b2c", "a..b", "a branch is a branch's name"),
])
def test_a_run_that_is_none_is_refused_before_the_daemon_is_asked(asked, tmp_path, kind, run_id, branch, error):
    with pytest.raises(ValueError, match=error):
        sessions.connect({"HOME": str(tmp_path)}).run("app", kind, run_id, branch=branch)
    assert asked == []


def test_a_driver_hears_a_refusal_as_the_interfaces_own():
    """A driver uses its interface alone: what the daemon refuses with, and what checks a first message, come through it."""
    assert (sessions.NotFound, sessions.Conflict, sessions.Failed) == (service.NotFound, service.Conflict, client.Failed)
    assert sessions.pictures is service.pictures and sessions.RUN_ID is service.RUN_ID
    assert sessions.key("app", "0a1b2c") == "app/0a1b2c"


def test_a_run_in_a_terminal_is_of_the_directory_this_process_is_in_with_its_arguments_and_environment(asked, plan, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TERM", "xterm")
    held = sessions.connect({"HOME": str(tmp_path)})
    held.terminal(["--project", "app", "--task", "fix it", "--run-id", "0a1b2c"], project="app", run_id="0a1b2c", role="coder",
                  title="fix it", size=[30, 100])
    held.terminal(["--resume", "ffffff"], kind="resume", run_id="ffffff")  # no project: the directory it is run in
    [(_, first), (_, second)] = asked
    assert first["argv"] == [*IN_ITS_CONTAINER, "--project", "app", "--task", "fix it", "--run-id", "0a1b2c"]
    assert (first["ui"], first["run_id"], first["key"], first["title"], first["size"]) == ("terminal", "0a1b2c", "app/0a1b2c", "fix it", [30, 100])
    assert first["meta"] == {"project": "app", "kind": "run", "role": "coder", "branch": "", "cwd": str(tmp_path)}
    assert not {"env", "cwd"} & set(first) and plan[0][1]["TERM"] == "xterm" and first["prompt"] is None
    assert (second["key"], second["meta"]["kind"], second["meta"]["project"]) == (f"{tmp_path}/ffffff", "resume", "")
    with pytest.raises(ValueError, match="a run id is 6 hex chars"):
        held.terminal([], run_id="nope")


def test_a_run_in_a_terminal_takes_its_shells_environment_never_the_host_services_file(asked, plan, monkeypatch, tmp_path):
    """INST-92: run.sh in a terminal reads no environment file; its run has the shell's."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    host_environment(tmp_path, {"PATH": "/from/the/file", "SANDBOX_SETTINGS_DIR": "/file/settings"})
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", "/shell/settings")
    sessions.connect({"HOME": str(tmp_path)}).terminal(["--run-id", "0a1b2c"], run_id="0a1b2c")
    [(_, env)] = plan
    assert len(asked) == 1 and env == dict(os.environ) and env["SANDBOX_SETTINGS_DIR"] == "/shell/settings"
    assert os.environ["PATH"] != "/from/the/file"  # nor did asking the daemon take the file into this process


# --- a branch's demo lock (DEV-80) ------------------------------------------------------------------

def test_a_branchs_demo_lock_is_keyed_on_the_project_and_the_branch():
    assert sessions.demo_locks("app", "0a1b2c", "fix/x") == {"demo app branch fix/x": "The demo of branch fix/x of app"}
    assert sessions.demo_locks("web", "0a1b2c", "fix/x").keys() != sessions.demo_locks("app", "0a1b2c", "fix/x").keys()


def test_a_per_run_branch_is_its_runs_and_one_of_its_own_not_known_yet_is_held_by_its_run():
    """DEV-82: a session on a branch of its own holds its run's lock; a session started on that branch,
    once it is pushed, contends for it (the branch carries the run's id)."""
    own = sessions.demo_locks("app", "0a1b2c")
    assert own == {"demo app run 0a1b2c": ""}  # its branch is not known here: whoever holds it names it (DEV-84)
    later = sessions.demo_locks("app", "ffffff", "claude/20261209-0a1b2c")
    assert set(own) < set(later) and later["demo app run 0a1b2c"] == "The demo of branch claude/20261209-0a1b2c of app"
    assert set(sessions.demo_locks("app", "ffffff", "fix/x-0a1b2c")) == {"demo app branch fix/x-0a1b2c"}  # no per-run branch


def test_a_session_with_a_demo_says_so_and_holds_its_branchs_demo_lock(asked, plan, tmp_path):
    """DEV-81: a new run's branch, a resumed one's; whichever driver starts it, the daemon is asked with its locks."""
    plan.demo = True
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "run", "0a1b2c", role="coder", branch="fix/x")
    held.run("app", "resume", "ffffff", role="coder", env={"HOME": "/h"})
    plan.demo = False
    held.run("app", "run", "abcdef", role="reviewer", branch="fix/x")
    held.run("", "run", "012345", role="lead", group="work")
    [(_, first), (_, resumed), (_, plain), (_, lead)] = asked
    assert first["meta"]["demo"] is True and first["locks"] == sessions.demo_locks("app", "0a1b2c", "fix/x")
    assert resumed["locks"] == sessions.demo_locks("app", "ffffff") and (plan[1][0]["resume"], plan[1][1]) == (True, {"HOME": "/h"})
    assert "demo" not in plain["meta"] and plain["locks"] == {}  # DEV-89: none held, none asked for
    assert lead["locks"] == {}


def test_a_run_in_a_terminal_with_a_demo_holds_its_branchs_lock_under_its_projects_name(asked, plan, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    plan.demo, plan.role = True, "coder"
    held = sessions.connect({"HOME": str(tmp_path)})
    held.terminal(["--project", "app", "--branch", "fix/x", "--run-id", "0a1b2c", "--set", "A=1"], project="app", run_id="0a1b2c", branch="fix/x")
    monkeypatch.setenv("PROJECT_CONFIG_FILE", str(tmp_path / "web.json"))
    held.terminal(["--run-id", "ffffff"], run_id="ffffff", branch="fix/x")  # the project's file names it
    [(_, first), (_, second)] = asked
    assert first["locks"] == sessions.demo_locks("app", "0a1b2c", "fix/x") and first["meta"]["role"] == "coder"  # the role it takes
    assert plan[0][0]["set"] == {"A": "1"}
    assert second["locks"] == sessions.demo_locks("web", "ffffff", "fix/x")


def test_a_session_is_found_by_its_id_or_its_runs_the_live_one_first(monkeypatch, tmp_path):
    listed = [{"id": "ended000", "run_id": "0a1b2c", "exit": 0}, {"id": "live0000", "run_id": "0a1b2c", "exit": None},
              {"id": "other000", "run_id": "ffffff", "exit": None}]
    monkeypatch.setattr(client.Client, "call", lambda self, op, **args: listed)
    held = sessions.connect({"HOME": str(tmp_path)})
    assert held.find("0a1b2c")["id"] == "live0000" and held.find("ended000")["id"] == "ended000" and held.find("ffffff")["id"] == "other000"
    with pytest.raises(sessions.NotFound, match="no session 'nope'"):
        held.find("nope")
    assert (held.NotFound, held.Conflict, held.Failed) == (sessions.NotFound, sessions.Conflict, sessions.Failed)


def test_a_resumed_run_is_started_on_the_model_and_effort_last_picked_in_its_composer(asked, tmp_path):
    """SET-75, ORC-86: what its composer picked last (config.pick) reaches its agent ahead of its first
    message, the effort over the one its starter names (the later pick wins); none picked, the
    starter's effort; a new run takes none of it."""
    from interfaces.driver.host import config
    env = {"HOME": str(tmp_path)}
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "resume", "0a1b2c", env=env, effort="high")
    config.pick(env, "0a1b2c", "model", "sonnet")
    held.run("app", "resume", "0a1b2c", env=env, effort="high")
    config.pick(env, "0a1b2c", "effort", "low")
    held.run("app", "resume", "0a1b2c", env=env, effort="high")
    held.run("app", "run", "0a1b2c", env=env, effort="high")
    assert [(a["effort"], a.get("model")) for _, a in asked] == [("high", None), ("high", "sonnet"), ("low", "sonnet"), ("high", None)]
    assert all(a["meta"]["effort"] == "high" for _, a in asked)  # start_session's, kept as it was


def test_a_resumed_run_is_told_the_model_it_started_on_where_none_was_picked(asked, tmp_path):
    """SET-75, WEB-219: so its agent warns of one it no longer offers; started on its default: none."""
    env = {"HOME": str(tmp_path)}
    held = sessions.connect({"HOME": str(tmp_path)})
    keep(env, "0a1b2c", {"agent": "claude", "profile": "", "model": "claude-fable-5-2", "effort": ""})
    held.run("app", "resume", "0a1b2c", env=env)
    keep(env, "0a1b2c", {"agent": "claude", "profile": "", "model": "", "effort": ""})
    held.run("app", "resume", "0a1b2c", env=env)
    assert [a.get("model") for _, a in asked] == ["claude-fable-5-2", None]


# --- a start's plan (USR-02) --------------------------------------------------------------------------------

def test_USR_02_a_start_brings_its_runs_plan_and_there_is_none_where_it_cannot_be_worked_out(asked, plan, tmp_path, monkeypatch):
    """Worked out here, from the arguments its process is started with and the environment it is started with; refused before the daemon hears of it."""
    held = sessions.connect({"HOME": str(tmp_path)})
    held.run("app", "run", "0a1b2c", role="coder", env={"HOME": "/h"})
    [(_, start)] = asked
    [(opts, env)] = plan
    assert (opts["project"], opts["run_id"], opts["role"], opts["chat"], env) == ("app", "0a1b2c", "coder", True, {"HOME": "/h"})
    assert start["plan"]["run"]["env"]["SANDBOX_ROLE"] == "coder"
    monkeypatch.undo()
    with pytest.raises(ValueError, match="No project 'nope'"):
        sessions.planned(["--project", "nope", "--run-id", "0a1b2c"], {"HOME": str(tmp_path), "PATH": os.environ["PATH"]})
    with pytest.raises(ValueError, match="Unknown argument: --bogus"):
        sessions.planned(["--bogus"], {})


def test_a_run_that_has_a_live_session_is_handed_that_one_without_a_plan(asked, plan, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    asked.listed = [{"id": "ended", "key": "app/0a1b2c", "exit": 0}, {"id": "live", "key": "app/0a1b2c", "exit": None}]
    held = sessions.connect({"HOME": str(tmp_path)})
    for told in (held.run("app", "resume", "0a1b2c"), held.terminal(["--resume", "0a1b2c"], project="app", run_id="0a1b2c"),
                 held.chat(["--chat"], project="app", run_id="0a1b2c")):
        assert told == {"session": asked.listed[1], "new": False}
    assert asked == [] and plan == []


def test_INST_111_a_chat_of_ones_own_is_a_session_waited_for_to_its_end(asked, tmp_path, monkeypatch):
    """A daemon that goes meanwhile is asked again; the exit status as a shell has it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sessions, "AGAIN", 0.01)
    held = sessions.connect({"HOME": str(tmp_path)})
    held.chat(["--project", "app", "--run-id", "0a1b2c", "--chat"], project="app", run_id="0a1b2c")
    [(_, start)] = asked
    assert start["ui"] == "chat" and start["argv"] == [*IN_ITS_CONTAINER, "--project", "app", "--run-id", "0a1b2c", "--chat"]
    live, other = {"id": "x", "exit": None}, {"id": "y", "exit": 0}
    watched = [sessions.Failed("away"), [{"ok": [live, other]}], [{"ok": [live]}, {"session": other}, {"session": {**live, "exit": -9}}]]

    def watch(self):
        said = watched.pop(0)
        if isinstance(said, Exception):
            raise said
        return iter(said)
    monkeypatch.setattr(sessions.Sessions, "watch", watch)
    assert held.wait("x") == 137 and watched == []
    for gone in ([{"ok": [other]}], [{"ok": [live]}, {"gone": "x"}]):
        watched.append(gone)
        with pytest.raises(sessions.NotFound, match="session x was deleted"):
            held.wait("x")


# --- the sandbox service, which no driver starts ---------------------------------------------------

def test_a_driver_starts_no_session_daemon_and_hears_where_to_look_for_the_one_that_does_not_answer(services_home):
    """INST-142, SVC-08: no sandbox service answers for HOME: the driver's sessions fail naming its
    address and the two commands that say more, and no daemon is started."""
    from acceptance.services import address_of, free
    held = sessions.connect(services_home.env)
    held.service.wait = 0
    host, port = address_of(services_home.path, "sandbox")
    with pytest.raises(sessions.Failed, match=rf"{host}:{port}.*systemctl status claude-sandbox-stack\.service, sudo journalctl -t claude-sandbox-sandbox$"):
        held.list()
    assert free(port)


def test_a_runs_plugins_are_its_open_runs_under_its_id_on_the_services_else_its_run_id(monkeypatch, tmp_path):
    """WEB-305: a project's run, a project group's, each under its id on the services (service_run)."""
    from interfaces.driver.host.credentials import service_run
    kept = {service_run("0a1b2c", "app"): ["mermaid"], service_run("0a1b2c", "@work"): ["orchestrator"], "ffffff": ["vs-code"]}
    monkeypatch.setattr(client.Client, "run_plugins", lambda self, run: kept.get(run))
    held = sessions.connect({"HOME": str(tmp_path)})
    assert held.plugins_of("app", "0a1b2c") == ["mermaid"]
    assert held.plugins_of("", "0a1b2c", "work") == ["orchestrator"]
    assert held.plugins_of("app", "ffffff") == ["vs-code"]  # under its RUN_ID alone
    assert held.plugins_of("other", "0a1b2c") is None and held.plugins_of("app", "../x") is None
