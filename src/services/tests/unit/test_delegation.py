"""src/services/delegation: the contract between an orchestrator's container and what serves it on the
host (host/contract.py), the stage helper that asks its server for a run's socket (host/serve.py) and
the container's client of it (container/delegation.py)."""
import json
import os
import socket
import subprocess
import sys
import threading

import pytest
from support.harness import REPO, load

from services.delegation.host import contract, serve
from services.sandbox.host.spec import Helpers, Refused
from services.sandbox.host.stage import Stage


def line(op, **args):
    return json.dumps({"v": 1, "op": op, "args": args}).encode()


# --- the contract ------------------------------------------------------------------------------

def test_a_request_is_checked_for_its_shape_and_comes_back_as_its_op_and_arguments():
    assert contract.request(line("group")) == ("group", {})
    assert contract.request(line("start", project="app", role="coder", task="Fix #12")) == (
        "start", {"project": "app", "role": "coder", "task": "Fix #12", "branch": None, "base": None, "target": None,
                  "effort": None})
    assert contract.request(line("start", project="app", role="coder", task="Go on", branch="fix/login"))[1]["branch"] == "fix/login"
    assert contract.request(line("start", project="app", role="coder", task="Hard", effort="xhigh"))[1]["effort"] == "xhigh"
    assert contract.request(line("read", id="s1")) == ("read", {"id": "s1", "after": None})
    assert contract.request(line("read", id="s1", after=4)) == ("read", {"id": "s1", "after": 4})
    assert contract.request(line("answer", id="s1", question="q1", answers={"Which?": "A"}))[1]["answers"] == {"Which?": "A"}
    assert set(contract.OPS) == {"group", "start", "list", "read", "send", "answer", "interrupt", "stop", "resume", "delete", "wait",
                                 "branch", "merge"}


def test_a_start_takes_a_base_and_a_target_but_not_a_branch_with_a_base():
    """ORC-82, ORC-176..ORC-178: base and target are branch names; a branch and a base are not both."""
    args = contract.request(line("start", project="app", role="coder", task="Go", base="lead/x", target="lead/x"))[1]
    assert (args["base"], args["target"]) == ("lead/x", "lead/x")
    assert contract.request(line("start", project="app", role="coder", task="Go", branch="fix/x", target="lead/x"))[1]["target"] == "lead/x"
    with pytest.raises(contract.Refused, match="not both"):
        contract.request(line("start", project="app", role="coder", task="Go", branch="fix/x", base="dev"))
    for field in ("base", "target"):
        for bad in ("", "a..b", "-x", "x.lock", "x" * 201, 5):
            with pytest.raises(contract.Refused, match=field):
                contract.request(line("start", project="app", role="coder", task="Go", **{field: bad}))


def test_a_branch_names_a_project_and_a_merge_a_project_and_a_pull_requests_number():
    """ORC-55, ORC-185: create_branch's op and merge_pull_request's; a number from 1 to 2,147,483,647."""
    assert contract.request(line("branch", project="app")) == ("branch", {"project": "app"})
    assert contract.request(line("merge", project="app", number=2_147_483_647)) == ("merge", {"project": "app", "number": 2_147_483_647})
    for bad in (0, -1, 2_147_483_648, 1.5, "5", True):
        with pytest.raises(contract.Refused, match="number"):
            contract.request(line("merge", project="app", number=bad))
    with pytest.raises(contract.Refused, match="needs number"):
        contract.request(line("merge", project="app"))
    with pytest.raises(contract.Refused, match="takes"):  # the base is the service's, never the socket's (ORC-190)
        contract.request(line("merge", project="app", number=5, base="main"))


def test_a_delete_names_a_session_and_a_wait_the_sessions_and_its_timeout_or_neither():
    """ORC-55, ORC-94, ORC-96, ORC-100: wait's ids and timeout may be left out."""
    assert contract.request(line("delete", id="s1")) == ("delete", {"id": "s1"})
    assert contract.request(line("wait")) == ("wait", {"ids": None, "timeout": None})
    assert contract.request(line("wait", ids=["s1", "abc123"], timeout=0)) == ("wait", {"ids": ["s1", "abc123"], "timeout": 0})
    assert contract.request(line("wait", timeout=600))[1]["timeout"] == contract.WAIT == 600


@pytest.mark.parametrize("raw, message", [
    (b"not json", "a request is a JSON line"),
    (b'{"op": "group"}', "a request is {\"v\": 1"),
    (line("shell"), "no op 'shell'"),
    (line("group", x=1), "group takes no arguments"),
    (line("start", project="app", role="coder"), "start needs task"),
    (line("start", project="../etc", role="coder", task="x"), "project: a name"),
    (line("start", project="app", role="co der", task="x"), "role: a name"),
    (line("start", project="app", role="coder", task="   "), "task: text"),
    (line("start", project="app", role="coder", task="x" * (contract.TEXT + 1)), "task: text"),
    (line("send", id="a/b", text="hi"), "id: an id"),
    (line("read", id="s1", after=-1), "after: a number"),
    (line("read", id="s1", after=True), "after: a number"),
    (line("answer", id="s1", question="q1", answers={}), "answers:"),
    (line("answer", id="s1", question="q1", answers={"a": 1}), "answers:"),
    (line("delete"), "delete needs id"),
    (line("delete", id="../x"), "id: an id"),
    # ORC-101: a timeout is a whole number of seconds from 0 to 600
    (line("wait", timeout=601), "timeout: a whole number of seconds from 0 to 600"),
    (line("wait", timeout=-1), "timeout: a whole number of seconds"),
    (line("wait", timeout=1.5), "timeout: a whole number of seconds"),
    (line("wait", timeout="60"), "timeout: a whole number of seconds"),
    (line("wait", timeout=True), "timeout: a whole number of seconds"),
    (line("wait", ids="s1"), "ids: a list of 1 to"),
    (line("wait", ids=[]), "ids: a list of 1 to"),
    (line("wait", ids=["s"] * (contract.IDS + 1)), "ids: a list of 1 to"),
    (line("wait", ids=["a/b"]), "ids: an id"),
    (b"x" * (contract.LINE + 1), "too long"),
])
def test_a_request_that_is_none_is_refused_saying_why(raw, message):
    with pytest.raises(contract.Refused, match=message) as e:
        contract.request(raw)
    assert e.value.kind == "invalid"


def test_an_answer_is_a_json_line_of_its_value_or_of_the_refusal():
    assert json.loads(contract.ok({"a": "é"})) == {"ok": {"a": "é"}} and contract.ok(1).endswith(b"\n")
    assert json.loads(contract.refusal(contract.Refused("no", "forbidden"))) == {"error": {"kind": "forbidden", "message": "no"}}


# --- the container's client --------------------------------------------------------------------

@pytest.fixture
def served(short_tmp, monkeypatch):
    """A socket at short_tmp/sessions.sock that answers each request with `served.answer(request)`;
    the container's client pointed at it."""
    path = short_tmp / "sessions.sock"
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen()
    served = type("Served", (), {})()
    served.asked = []
    served.answer = lambda request: {"ok": request["op"]}

    def loop():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                request = json.loads(conn.makefile("rb").readline())
                served.asked.append(request)
                answer = served.answer(request)
                if answer is not None:
                    conn.sendall(json.dumps(answer).encode() + b"\n")
    threading.Thread(target=loop, daemon=True).start()
    monkeypatch.setenv("DELEGATION_DIR", str(short_tmp))
    served.client = load("src/services/delegation/container/delegation.py")
    yield served
    server.close()


def test_the_client_asks_a_request_a_connection_and_hands_back_its_value(served):
    assert served.client.available()
    assert served.client.ask("read", id="s1", after=None) == "read"
    assert served.asked == [{"v": 1, "op": "read", "args": {"id": "s1"}}]  # what was left out is not sent


def test_the_client_waits_on_a_wait_for_as_long_as_it_may_last(served, monkeypatch):
    """ORC-102: a wait of 600 s is not cut short by the client's own timeout, which other ops keep."""
    timeouts = []
    real = socket.socket.settimeout
    monkeypatch.setattr(socket.socket, "settimeout", lambda self, t: timeouts.append(t) or real(self, t))
    served.client.ask("wait", timeout=600)
    served.client.ask("wait")
    served.client.ask("group")
    assert timeouts[0] > 600 and timeouts[1] > 600 and timeouts[2] == served.client.TIMEOUT


def test_the_client_says_a_refusal_as_the_server_did(served):
    served.answer = lambda request: {"error": {"kind": "forbidden", "message": "not one of the group's"}}
    with pytest.raises(served.client.Refused, match="not one of the group's") as e:
        served.client.ask("start", project="x", role="y", task="z")
    assert e.value.kind == "forbidden"
    served.answer = lambda request: None  # hangs up without a word
    with pytest.raises(served.client.Refused, match="hung up") as e:
        served.client.ask("group")
    assert e.value.kind == "unreachable"


def test_a_request_given_up_on_hangs_up_so_the_host_ends_what_it_does_for_it(short_tmp, monkeypatch):
    """ORC-108: once the call it asks for is over before its answer came (the agent cancelled it),
    the client hangs up: the service sees that on its socket and ends the wait unanswered. One
    answered first is left as it was."""
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(short_tmp / "sessions.sock"))
    server.listen()
    asked, heard = threading.Event(), []

    def hold():  # a wait that is never answered: what the service hears on its connection
        conn, _ = server.accept()
        with conn:
            conn.makefile("rb").readline()
            asked.set()
            heard.append(conn.recv(1))
    holding = threading.Thread(target=hold, daemon=True)
    holding.start()
    monkeypatch.setenv("DELEGATION_DIR", str(short_tmp))
    client = load("src/services/delegation/container/delegation.py")
    over, failed = threading.Event(), []
    asking = threading.Thread(target=lambda: failed.append(pytest.raises(client.Refused, client.ask, "wait", over=over, timeout=600)))
    asking.start()
    assert asked.wait(5)
    over.set()
    asking.join(5)
    holding.join(5)  # the asker gone, what the service heard is in once `hold` has recorded it
    server.close()
    assert not holding.is_alive() and heard == [b""] and not asking.is_alive() and failed[0].value.kind == "cancelled"


def test_without_the_socket_the_client_says_nothing_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("DELEGATION_DIR", str(tmp_path))
    client = load("src/services/delegation/container/delegation.py")
    assert not client.available()
    with pytest.raises(client.Refused, match="does not answer") as e:
        client.ask("group")
    assert e.value.kind == "unreachable"


# --- the service: where it is, what an open takes, how it is asked ---------------------------------

def test_the_service_lives_in_one_place_per_user_however_it_is_started_or_where_it_is_told():
    assert contract.root({"SANDBOX_DELEGATION_DIR": "/x"}) == contract.Path("/x")
    mine = contract.Path(f"/tmp/claude-sandbox-delegation-{os.getuid()}")
    # A systemd service has no $XDG_RUNTIME_DIR, a login shell has: both find the one service (ORC-59).
    assert contract.root({}) == mine and contract.root({"XDG_RUNTIME_DIR": "/run/user/7"}) == mine
    assert contract.service_socket({"XDG_RUNTIME_DIR": "/run/user/7"}) == mine / "service.sock"


@pytest.mark.parametrize("shape", ["open to others", "a link"])
def test_a_service_directory_in_tmp_that_is_not_yours_alone_is_never_asked(tmp_path, monkeypatch, shape):
    """In /tmp, anyone may make the directory first: its socket would get the run's environment (ORC-87)."""
    planted = tmp_path / "planted"
    planted.mkdir(mode=0o755)
    planted.chmod(0o755)
    root = planted
    if shape == "a link":
        planted.chmod(0o700)
        root = tmp_path / "link"
        root.symlink_to(planted)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(planted / contract.SERVICE))
    server.listen()
    monkeypatch.setattr(contract, "root", lambda env=None: root)
    try:
        with pytest.raises(contract.Refused, match="not yours alone") as e:
            contract.ask_service("hello", {}, {})
        assert e.value.kind == "unreachable"
    finally:
        server.close()


OPEN = {"run_id": "abc123", "group": "work", "role": "lead", "owner_pid": 42, "max_sessions": 2, "roles": ["coder"],
        "env": {"HOME": "/h"}}


def test_an_open_is_checked_for_its_shape():
    assert contract.opening(OPEN) == {**OPEN, "run_date": "", "agent": ""}
    assert contract.opening({**OPEN, "agent": "copilot"})["agent"] == "copilot"
    assert contract.opening({**OPEN, "role": ""})["role"] == ""


def test_an_open_takes_the_day_its_run_was_created_else_its_environments():
    """ORC-180: the run's date names its integration branches."""
    assert contract.opening({**OPEN, "run_date": "20261210"})["run_date"] == "20261210"
    assert contract.opening({**OPEN, "env": {"RUN_DATE": "20261209"}})["run_date"] == "20261209"
    assert contract.opening({**OPEN, "run_date": "20261210", "env": {"RUN_DATE": "20261209"}})["run_date"] == "20261210"


@pytest.mark.parametrize("change, message", [
    ({"run_id": "nope"}, "run_id"), ({"group": "../x"}, "group"), ({"role": "a b"}, "role"),
    ({"owner_pid": 0}, "owner_pid"), ({"owner_pid": True}, "owner_pid"), ({"max_sessions": 0}, "max_sessions"),
    ({"roles": "coder"}, "roles"), ({"roles": ["a b"]}, "roles"), ({"env": {"A": 1}}, "env"), ({"env": None}, "env"),
    ({"run_date": "2026-12-10"}, "run_date"), ({"run_date": 20261210}, "run_date"), ({"agent": "../x"}, "agent"),
])
def test_an_open_that_is_none_is_refused(change, message):
    with pytest.raises(contract.Refused, match=message):
        contract.opening({**OPEN, **change})


@pytest.fixture
def service(short_tmp):
    """A stand-in service at short_tmp/service.sock: answers each request with `service.answer(request)`,
    and keeps what it was asked in `service.asked`."""
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(short_tmp / "service.sock"))
    server.listen()
    service = type("Service", (), {})()
    service.asked, service.root = [], short_tmp

    def answer(request):
        if request["op"] != "open":
            return {"ok": {}}
        (short_tmp / request["args"]["run_id"]).mkdir(exist_ok=True)
        return {"ok": {"dir": str(short_tmp / request["args"]["run_id"])}}
    service.answer = answer

    def loop():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                request = json.loads(conn.makefile("rb").readline())
                service.asked.append(request)
                conn.sendall(json.dumps(service.answer(request)).encode() + b"\n")
    threading.Thread(target=loop, daemon=True).start()
    yield service
    server.close()


def test_the_service_is_asked_a_request_a_connection(service):
    env = {"SANDBOX_DELEGATION_DIR": str(service.root)}
    assert contract.ask_service("close", {"run_id": "abc123"}, env) == {}
    assert service.asked == [{"v": 1, "op": "close", "args": {"run_id": "abc123"}}]
    service.answer = lambda r: {"error": {"kind": "invalid", "message": "run_id: no"}}
    with pytest.raises(contract.Refused, match="run_id: no"):
        contract.ask_service("close", {"run_id": "x"}, env)


def test_a_service_that_does_not_answer_is_said_with_how_to_start_it(tmp_path):
    """What starts it is its caller's to say (ORC-63: the orchestrator plugin's); the core names no driver."""
    with pytest.raises(contract.Refused, match="does not answer at .*service.sock .*: start the delegation service$") as e:
        contract.ask_service("hello", {}, {"SANDBOX_DELEGATION_DIR": str(tmp_path)})
    assert e.value.kind == "unreachable"
    with pytest.raises(contract.Refused, match="does not answer at .*service.sock .*: start it: run serve.sh$"):
        contract.ask_service("hello", {}, {"SANDBOX_DELEGATION_DIR": str(tmp_path)}, start="start it: run serve.sh")


# --- the stage helper ------------------------------------------------------------------------------

@pytest.fixture
def starter(sb):
    path = sb.tmp / "starter.json"
    path.write_text(json.dumps({"HOME": "/h", "PATH": "/bin"}))
    return path


def serving(env, **kwargs):
    """delegation_serve in a run's stage with `env`, as a plugin's hook calls it, its exit hooks run
    after: the spec it left."""
    stage = Stage({"RUN_ID": "abc123", **env})
    try:
        with stage.spec.own("demo", "Plugin 'demo'"):
            serve.delegation_serve(Helpers(stage.spec, "Plugin 'demo'", stage.env), **kwargs)
    finally:
        stage.finish()
    return stage.spec


def test_delegation_serve_opens_the_runs_socket_with_its_starters_environment_and_closes_it_with_the_run(service, starter):
    spec = serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_ROLE": "lead",
                    "SANDBOX_STARTER_ENV": str(starter)}, max_sessions=2, roles="coder,reviewer")
    assert spec.entries == [f"mount:ro:/run/delegation:{service.root}/abc123"]
    [opened, closed] = service.asked
    assert opened["op"] == "open" and closed == {"v": 1, "op": "close", "args": {"run_id": "abc123"}}
    args = opened["args"]
    assert args == {"run_id": "abc123", "group": "work", "role": "lead", "max_sessions": 2, "roles": ["coder", "reviewer"],
                    "env": {"HOME": "/h", "PATH": "/bin"}, "owner_pid": os.getpid(),  # the run's process: its socket goes with it
                    "run_date": "", "agent": ""}
    serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter),
             "RUN_DATE": "20261210", "AGENT": "claude"})
    assert (service.asked[2]["args"]["run_date"], service.asked[2]["args"]["agent"]) == ("20261210", "claude")
    # A resumed run: the day it was created (RUN_CREATED), not today's (ORC-180).
    serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter),
             "RUN_DATE": "20261211", "RUN_CREATED": "20261210"})
    assert service.asked[4]["args"]["run_date"] == "20261210"


def test_delegation_serve_takes_its_roles_as_a_list_and_three_sessions_by_default(service, starter):
    serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter)},
            roles=["coder"])
    assert {k: service.asked[0]["args"][k] for k in ("role", "max_sessions", "roles")} == {"role": "", "max_sessions": 3, "roles": ["coder"]}


@pytest.mark.parametrize("env, kwargs, message", [
    ({"SANDBOX_GROUP": ""}, {}, "Plugin 'demo': the run has no project group to delegate in."),
    ({"SANDBOX_STARTER_ENV": None}, {}, "Plugin 'demo': the run's starter environment is not there (SANDBOX_STARTER_ENV)."),
    ({}, {"max_sessions": "many"}, "Plugin 'demo': delegation: max_sessions: a number from 1 on"),
    ({}, {"max_sessions": 0}, "Plugin 'demo': delegation: max_sessions: a number from 1 on"),
])
def test_delegation_serve_refuses_without_a_group_or_the_starters_environment(service, starter, env, kwargs, message):
    env = {"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter), **env}
    with pytest.raises(Refused) as refused:
        serving({k: v for k, v in env.items() if v is not None}, **kwargs)
    assert message in str(refused.value)
    assert service.asked == []


def test_a_run_opens_its_socket_once(service, starter):
    stage = Stage({"RUN_ID": "abc123", "SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work",
                   "SANDBOX_STARTER_ENV": str(starter)})
    h = Helpers(stage.spec, "Plugin 'demo'", stage.env)
    try:
        serve.delegation_serve(h)
        with pytest.raises(Refused, match="the run's delegation socket is open already"):
            serve.delegation_serve(h)
    finally:
        stage.finish()
    assert [a["op"] for a in service.asked] == ["open", "close"]


def test_a_starters_environment_that_cannot_be_read_refuses_the_run(service, tmp_path):
    (tmp_path / "starter.json").write_text("not json")
    with pytest.raises(Refused, match="delegation: the starter's environment .* cannot be read"):
        serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work",
                 "SANDBOX_STARTER_ENV": str(tmp_path / "starter.json")})


def test_without_the_service_the_run_is_refused_saying_how_to_start_it(starter, tmp_path):
    env = {"SANDBOX_DELEGATION_DIR": str(tmp_path), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter)}
    with pytest.raises(Refused, match="delegation: the delegation service does not answer.*: start the delegation service$"):
        serving(env)
    with pytest.raises(Refused, match="delegation: the delegation service does not answer.*: start it: run serve.sh$"):
        serving(env, how_to_start="start it: run serve.sh")


def test_what_the_service_refuses_refuses_the_run(service, starter):
    service.answer = lambda r: {"error": {"kind": "invalid", "message": "group: a name"}}
    with pytest.raises(Refused, match="delegation: group: a name"):
        serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter)})


def test_a_close_the_service_refuses_is_no_failure_of_the_run(service, starter):
    (service.root / "abc123").mkdir()
    answers = iter([{"ok": {"dir": str(service.root / "abc123")}}, {"error": {"kind": "gone", "message": "no such run"}}])
    service.answer = lambda r: next(answers)
    serving({"SANDBOX_DELEGATION_DIR": str(service.root), "SANDBOX_GROUP": "work", "SANDBOX_STARTER_ENV": str(starter)})
    assert [a["op"] for a in service.asked] == ["open", "close"]


def test_its_command_line_refuses_an_unreadable_environment(tmp_path, capsys):
    assert contract.main(["open", "--run-id", "abc123", "--group", "g", "--owner-pid", "1", "--env-file", str(tmp_path / "none")]) == 1
    assert "cannot be read" in capsys.readouterr().err
    done = subprocess.run([sys.executable, str(REPO / "src/services/delegation/host/contract.py"), "close", "--run-id", "abc123"],
                          env={"SANDBOX_DELEGATION_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert done.returncode == 1 and "does not answer" in done.stderr  # it runs on its own


def test_the_plugin_interface_brings_it_to_every_host_stage():
    from interfaces.plugin.host.api import Run
    assert callable(Run.delegation_serve)
    assert (REPO / "src/services/delegation/container/delegation.py").is_file()
