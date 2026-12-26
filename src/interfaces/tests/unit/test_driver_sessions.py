"""src/interfaces/driver/host/sessions.py: sessions, for a driver: a run as a chat session of the
sandbox's session daemon, and the daemon as a driver asks it."""
import os

import pytest
from support.harness import host_environment

from interfaces.driver.host import sessions
from interfaces.service.host import client as interface
from interfaces.service.host import sandbox as client
from services.sandbox.host import sessions as service


def test_a_session_is_a_run_as_a_chat_under_its_run_id():
    assert sessions.arguments("app", "run", "0a1b2c") == ["--project", "app", "--run-id", "0a1b2c", "--chat"]
    assert sessions.arguments("app", "resume", "0a1b2c") == ["--project", "app", "--resume", "0a1b2c", "--chat"]
    assert sessions.arguments("app", "run", "0a1b2c", "reviewer")[-3:] == ["--chat", "--role", "reviewer"]
    assert sessions.arguments("app", "resume", "0a1b2c", "", "fix/x")[-3:] == ["--chat", "--branch", "fix/x"]
    # A project group's run, and one another run's agent started.
    assert sessions.arguments("", "run", "0a1b2c", "lead", group="work") == ["--group", "work", "--run-id", "0a1b2c", "--chat", "--role", "lead"]
    assert sessions.arguments("app", "run", "0a1b2c", "coder", parent="ffffff")[-2:] == ["--parent", "ffffff"]
    # GW-40: a branch of its own, cut from the base it is given.
    assert sessions.arguments("app", "run", "0a1b2c", base="fix/x")[-2:] == ["--base", "fix/x"]
    # SET-76: where its work lands, given.
    assert sessions.arguments("app", "run", "0a1b2c", base="fix/x", target="lead/x")[-4:] == ["--base", "fix/x", "--target", "lead/x"]


@pytest.fixture
def asked(monkeypatch):
    """The session daemon, as it is asked: what a start was given; it has the sessions `.listed`."""
    class Asked(list):
        listed = []
    asked = Asked()

    def call(self, op, **args):
        if op == "list":
            return asked.listed
        asked.append((op, {k: v for k, v in args.items() if v is not None}))
        return {"session": {"id": "x"}, "new": True}
    monkeypatch.setattr(interface.Client, "call", call)
    return asked


def test_USR_01_USR_02_a_driver_hands_over_a_runs_arguments_and_environment_and_nothing_it_read(asked, monkeypatch, tmp_path):
    """The settings directory its environment names is none: whether the run can be is the user's executor's to say."""
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path / "none"))
    held = sessions.connect({"HOME": str(tmp_path)})
    assert isinstance(held, client.Client) and held.env == {"HOME": str(tmp_path)}
    told = held.run("app", "resume", "0a1b2c", role="reviewer", branch="fix/x", info={"model": "fable"})
    assert told == {"session": {"id": "x"}, "new": True}
    # This driver's environment, not the daemon's; no directory, which is nothing to a project's run.
    assert asked == [("start", {"args": ["--project", "app", "--resume", "0a1b2c", "--chat", "--role", "reviewer", "--branch", "fix/x"], "env": dict(os.environ),
                                "run_id": "0a1b2c", "info": {"model": "fable"}, "title": ""})]


def test_a_run_is_started_with_the_environment_and_at_the_effort_its_starter_gives(asked, tmp_path):
    """ORC-84: an orchestrator's server hands its own run's starter's environment."""
    sessions.connect({"HOME": str(tmp_path)}).run("app", "run", "abcdef", role="coder", parent="0a1b2c", task="fix it", env={"HOME": "/h"}, effort="high")
    [(_, args)] = asked
    assert (args["env"], args["effort"], args["args"][-2:]) == ({"HOME": "/h"}, "high", ["--parent", "0a1b2c"])


def test_a_base_or_a_target_that_is_none_is_refused(asked, tmp_path):
    held = sessions.connect({"HOME": str(tmp_path)})
    for bad in (dict(branch="fix/x", base="dev"), dict(base="a..b")):
        with pytest.raises(ValueError, match="a base is a branch's name"):
            held.run("app", "run", "abcdef", **bad)
    with pytest.raises(ValueError, match="a project group's"):
        held.run("", "run", "abcdef", group="work", base="dev")
    with pytest.raises(ValueError, match="a target is a branch's name"):
        held.run("app", "run", "abcdef", target="a..b")
    assert asked == []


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
    """ORC-231, ORC-74: a project group's run on a project: run.sh's --group and --project, and the branch picked."""
    sessions.connect({"HOME": str(tmp_path)}).run("app", "run", "0a1b2c", role="lead", branch="fix/x", group="work")
    [(_, args)] = asked
    assert args["args"][:4] == ["--group", "work", "--project", "app"] and args["args"][-2:] == ["--branch", "fix/x"]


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
    assert (sessions.key("app", "0a1b2c"), sessions.key("app", "0a1b2c", "work")) == ("app/0a1b2c", "@work/0a1b2c")


@pytest.mark.parametrize("kind, heard", [("refused", ValueError), ("bad_request", ValueError), ("conflict", sessions.Conflict), ("failed", sessions.Failed)])
def test_USR_02_a_start_that_is_refused_is_a_value_error_with_what_stands_in_its_way(monkeypatch, tmp_path, kind, heard):
    def call(self, op, **_):
        if op == "list":
            return []
        raise interface.Error(kind, "No project 'nope'")
    monkeypatch.setattr(interface.Client, "call", call)
    with pytest.raises(heard, match="No project 'nope'"):
        sessions.connect({"HOME": str(tmp_path)}).run("nope", "run", "0a1b2c")


def test_a_run_in_a_terminal_is_of_the_directory_this_process_is_in_with_its_arguments_and_environment(asked, monkeypatch, tmp_path):
    """INST-01, INST-92: its shell's environment, and never the host services' file."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    host_environment(tmp_path, {"PATH": "/from/the/file", "SANDBOX_SETTINGS_DIR": "/file/settings"})
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", "/shell/settings")
    held = sessions.connect({"HOME": str(tmp_path)})
    held.terminal(["--project", "app", "--task", "fix it", "--run-id", "0a1b2c"], project="app", run_id="0a1b2c", title="fix it", size=(30, 100))
    held.chat(["--chat", "--resume", "ffffff"], run_id="ffffff")
    mine = {"env": dict(os.environ), "directory": str(tmp_path), "info": {}}
    assert mine["env"]["SANDBOX_SETTINGS_DIR"] == "/shell/settings" and mine["env"]["PATH"] != "/from/the/file"
    assert asked == [("start", {**mine, "args": ["--project", "app", "--task", "fix it", "--run-id", "0a1b2c"], "run_id": "0a1b2c", "title": "fix it", "size": [30, 100]}),
                     ("start", {**mine, "args": ["--chat", "--resume", "ffffff"], "run_id": "ffffff", "title": ""})]
    with pytest.raises(ValueError, match="a run id is 6 hex chars"):
        held.terminal([], run_id="nope")


def test_a_session_is_found_by_its_id_or_its_runs_the_live_one_first(monkeypatch, tmp_path):
    listed = [{"id": "ended000", "run_id": "0a1b2c", "exit": 0}, {"id": "live0000", "run_id": "0a1b2c", "exit": None},
              {"id": "other000", "run_id": "ffffff", "exit": None}]
    monkeypatch.setattr(client.Client, "call", lambda self, op, **args: listed)
    held = sessions.connect({"HOME": str(tmp_path)})
    assert held.find("0a1b2c")["id"] == "live0000" and held.find("ended000")["id"] == "ended000" and held.find("ffffff")["id"] == "other000"
    with pytest.raises(sessions.NotFound, match="no session 'nope'"):
        held.find("nope")
    assert (held.NotFound, held.Conflict, held.Failed) == (sessions.NotFound, sessions.Conflict, sessions.Failed)


def test_INST_116_a_run_that_has_a_live_session_is_handed_that_one_without_a_start(asked, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    asked.listed = [{"id": "ended", "key": "app/0a1b2c", "exit": 0}, {"id": "live", "key": "app/0a1b2c", "exit": None}]
    held = sessions.connect({"HOME": str(tmp_path)})
    for told in (held.run("app", "resume", "0a1b2c"), held.terminal(["--resume", "0a1b2c"], project="app", run_id="0a1b2c"),
                 held.chat(["--chat"], project="app", run_id="0a1b2c")):
        assert told == {"session": asked.listed[1], "new": False}
    assert asked == []


def test_INST_111_a_chat_of_ones_own_is_a_session_waited_for_to_its_end(asked, tmp_path, monkeypatch):
    """A daemon that goes meanwhile is asked again; the exit status as a shell has it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sessions, "AGAIN", 0.01)
    held = sessions.connect({"HOME": str(tmp_path)})
    held.chat(["--project", "app", "--run-id", "0a1b2c", "--chat"], project="app", run_id="0a1b2c")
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
