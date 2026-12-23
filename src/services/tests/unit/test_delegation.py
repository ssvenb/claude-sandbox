"""src/services/delegation: the contract between an orchestrator's container and what serves it on the
host (host/contract.py), and the service client's side of it (src/interfaces/service): the stage helper
that asks for a run's socket (host/delegation.py) and the container's client (container/delegation.py)."""
import json
import socket
import threading

import pytest
from support.harness import REPO, load

from interfaces.service.host import delegation as client
from services.delegation.host import contract
from interfaces.service.host.helpers import Helpers, Refused
from interfaces.driver.host.stage import Stage


def line(op, **args):
    return json.dumps({"v": 1, "op": op, "args": args}).encode()


# --- the contract ------------------------------------------------------------------------------

def test_a_request_is_checked_for_its_shape_and_comes_back_as_its_arguments():
    """ORC-55, ORC-216: the tools by their names, those left out that may be: None."""
    assert contract.check("group", {}) == {}
    assert contract.check("start_session", {"project": "app", "role": "coder", "task": "Fix #12"}) == {
        "project": "app", "role": "coder", "task": "Fix #12", "branch": None, "base": None, "target": None, "effort": None}
    assert contract.check("start_session", {"project": "app", "role": "coder", "task": "Go on", "branch": "fix/login"})["branch"] == "fix/login"
    assert contract.check("start_session", {"project": "app", "role": "coder", "task": "Hard", "effort": "xhigh"})["effort"] == "xhigh"
    assert contract.check("read_session", {"id": "s1"}) == {"id": "s1", "after": None}
    assert contract.check("read_session", {"id": "s1", "after": 4}) == {"id": "s1", "after": 4}
    assert contract.check("answer_question", {"id": "s1", "question": "q1", "answers": {"Which?": "A"}})["answers"] == {"Which?": "A"}
    assert set(contract.OPS) == {"group", "start_session", "list_sessions", "read_session", "send_message", "answer_question",
                                 "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions",
                                 "create_branch", "merge_pull_request"}


def test_each_tools_args_are_declared_with_their_json_types():
    """SVC-15: what hello says of each tool's args."""
    assert contract.declared("merge_pull_request") == {"project": "string", "number": "integer"}
    assert contract.declared("wait_sessions") == {"ids": ("array", False), "timeout": ("integer", False)}
    assert contract.declared("answer_question")["answers"] == "object"


def test_a_start_takes_a_base_and_a_target_but_not_a_branch_with_a_base():
    """ORC-82, ORC-176..ORC-178: base and target are branch names; a branch and a base are not both."""
    args = contract.check("start_session", {"project": "app", "role": "coder", "task": "Go", "base": "lead/x", "target": "lead/x"})
    assert (args["base"], args["target"]) == ("lead/x", "lead/x")
    assert contract.check("start_session", {"project": "app", "role": "coder", "task": "Go", "branch": "fix/x",
                                            "target": "lead/x"})["target"] == "lead/x"
    with pytest.raises(contract.Refused, match="not both") as e:
        contract.check("start_session", {"project": "app", "role": "coder", "task": "Go", "branch": "fix/x", "base": "dev"})
    assert e.value.kind == "bad_request"
    for field in ("base", "target"):
        for bad in ("", "a..b", "-x", "x.lock", "x" * 201, 5):
            with pytest.raises(contract.Refused, match=field):
                contract.check("start_session", {"project": "app", "role": "coder", "task": "Go", field: bad})


def test_a_branch_names_a_project_and_a_merge_a_project_and_a_pull_requests_number():
    """ORC-55, ORC-185: a number from 1 to 2,147,483,647."""
    assert contract.check("create_branch", {"project": "app"}) == {"project": "app"}
    assert contract.check("merge_pull_request", {"project": "app", "number": 2_147_483_647}) == {"project": "app", "number": 2_147_483_647}
    for bad in (0, -1, 2_147_483_648, 1.5, "5", True):
        with pytest.raises(contract.Refused, match="number"):
            contract.check("merge_pull_request", {"project": "app", "number": bad})
    with pytest.raises(contract.Refused, match="needs number"):
        contract.check("merge_pull_request", {"project": "app"})
    with pytest.raises(contract.Refused, match="takes"):  # the base is the service's, never the socket's (ORC-190)
        contract.check("merge_pull_request", {"project": "app", "number": 5, "base": "main"})


def test_a_delete_names_a_session_and_a_wait_the_sessions_and_its_timeout_or_neither():
    """ORC-55, ORC-94, ORC-96, ORC-100: wait's ids and timeout may be left out."""
    assert contract.check("delete_session", {"id": "s1"}) == {"id": "s1"}
    assert contract.check("wait_sessions", {}) == {"ids": None, "timeout": None}
    assert contract.check("wait_sessions", {"ids": ["s1", "abc123"], "timeout": 0}) == {"ids": ["s1", "abc123"], "timeout": 0}
    assert contract.check("wait_sessions", {"timeout": 600})["timeout"] == contract.WAIT == 600


@pytest.mark.parametrize("op, args, message", [
    ("group", {"x": 1}, "group takes no arguments"),
    ("start_session", {"project": "app", "role": "coder"}, "start_session needs task"),
    ("start_session", {"project": "../etc", "role": "coder", "task": "x"}, "project: a name"),
    ("start_session", {"project": "app", "role": "co der", "task": "x"}, "role: a name"),
    ("start_session", {"project": "app", "role": "coder", "task": "   "}, "task: text"),
    ("start_session", {"project": "app", "role": "coder", "task": "x" * (contract.TEXT + 1)}, "task: text"),
    ("start_session", {"project": "app", "role": "coder", "task": "x", "effort": "huge"}, "effort: one of"),
    ("send_message", {"id": "a/b", "text": "hi"}, "id: an id"),
    ("read_session", {"id": "s1", "after": -1}, "after: a number"),
    ("read_session", {"id": "s1", "after": True}, "after: a number"),
    ("answer_question", {"id": "s1", "question": "q1", "answers": {}}, "answers:"),
    ("answer_question", {"id": "s1", "question": "q1", "answers": {"a": 1}}, "answers:"),
    ("delete_session", {}, "delete_session needs id"),
    ("delete_session", {"id": "../x"}, "id: an id"),
    # ORC-101: a timeout is a whole number of seconds from 0 to 600
    ("wait_sessions", {"timeout": 601}, "timeout: a whole number of seconds from 0 to 600"),
    ("wait_sessions", {"timeout": -1}, "timeout: a whole number of seconds"),
    ("wait_sessions", {"timeout": 1.5}, "timeout: a whole number of seconds"),
    ("wait_sessions", {"timeout": "60"}, "timeout: a whole number of seconds"),
    ("wait_sessions", {"timeout": True}, "timeout: a whole number of seconds"),
    ("wait_sessions", {"ids": "s1"}, "ids: a list of 1 to"),
    ("wait_sessions", {"ids": []}, "ids: a list of 1 to"),
    ("wait_sessions", {"ids": ["s"] * (contract.IDS + 1)}, "ids: a list of 1 to"),
    ("wait_sessions", {"ids": ["a/b"]}, "ids: an id"),
])
def test_a_request_of_another_shape_is_a_bad_request_saying_why(op, args, message):
    """ORC-159, ORC-216: the kind bad_request."""
    with pytest.raises(contract.Refused, match=message) as e:
        contract.check(op, args)
    assert e.value.kind == "bad_request"


@pytest.mark.parametrize("op", ["shell", "start", "wait"])
def test_a_request_naming_no_tool_is_an_unknown_op(op):
    """ORC-216, SVC-20: an old op's name too."""
    with pytest.raises(contract.Refused, match=f"no tool '{op}'") as e:
        contract.check(op, {})
    assert e.value.kind == "unknown_op"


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
    served.asked, served.hellos = [], []
    served.answer = lambda request: {"ok": request["op"]}

    def loop():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn, conn.makefile("rb") as f:
                hello = json.loads(f.readline())
                served.hellos.append(hello)
                conn.sendall(json.dumps({"ok": {"service": "delegation"}}).encode() + b"\n")
                request = json.loads(f.readline())
                served.asked.append(request)
                answer = served.answer(request)
                if answer is not None:
                    conn.sendall(json.dumps(answer).encode() + b"\n")
    threading.Thread(target=loop, daemon=True).start()
    monkeypatch.setenv("DELEGATION_DIR", str(short_tmp))
    served.client = load("src/interfaces/service/container/delegation.py")
    yield served
    server.close()


def test_the_client_asks_a_request_a_connection_hello_first_and_hands_back_its_value(served):
    """ORC-216, SVC-15: the service interface's wire, the tool its op."""
    assert served.client.available()
    assert served.client.ask("read_session", id="s1", after=None) == "read_session"
    assert served.hellos == [{"v": 1, "op": "hello", "args": {}}]
    assert served.asked == [{"v": 1, "op": "read_session", "args": {"id": "s1"}}]  # what was left out is not sent


def test_the_client_waits_on_a_wait_for_as_long_as_it_may_last(served, monkeypatch):
    """ORC-102: a wait of 600 s is not cut short by the client's own timeout, which other ops keep."""
    timeouts = []
    real = socket.socket.settimeout
    monkeypatch.setattr(socket.socket, "settimeout", lambda self, t: timeouts.append(t) or real(self, t))
    served.client.ask("wait_sessions", timeout=600)
    served.client.ask("wait_sessions")
    served.client.ask("group")
    assert timeouts[0] > 600 and timeouts[1] > 600 and timeouts[2] == served.client.TIMEOUT


def test_the_client_says_a_refusal_as_the_server_did(served):
    served.answer = lambda request: {"error": {"kind": "refused", "message": "not one of the group's"}}
    with pytest.raises(served.client.Refused, match="not one of the group's") as e:
        served.client.ask("start_session", project="x", role="y", task="z")
    assert e.value.kind == "refused"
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
        with conn, conn.makefile("rb") as f:
            f.readline()
            conn.sendall(b'{"ok":{}}\n')  # hello
            f.readline()
            asked.set()
            heard.append(conn.recv(1))
    holding = threading.Thread(target=hold, daemon=True)
    holding.start()
    monkeypatch.setenv("DELEGATION_DIR", str(short_tmp))
    client = load("src/interfaces/service/container/delegation.py")
    over, failed = threading.Event(), []
    asking = threading.Thread(target=lambda: failed.append(pytest.raises(client.Refused, client.ask, "wait_sessions", over=over, timeout=600)))
    asking.start()
    assert asked.wait(5)
    over.set()
    asking.join(5)
    holding.join(5)  # the asker gone, what the service heard is in once `hold` has recorded it
    server.close()
    assert not holding.is_alive() and heard == [b""] and not asking.is_alive() and failed[0].value.kind == "cancelled"


def test_without_the_socket_the_client_says_nothing_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("DELEGATION_DIR", str(tmp_path))
    client = load("src/interfaces/service/container/delegation.py")
    assert not client.available()
    with pytest.raises(client.Refused, match="does not answer") as e:
        client.ask("group")
    assert e.value.kind == "unreachable"


# --- where the service is, and whether its directory may be connected to (ORC-59, ORC-87) --------------

def test_the_service_is_in_homes_directory_whatever_else_the_environment_names(tmp_path):
    env = {"HOME": str(tmp_path), "XDG_STATE_HOME": "/x", "SANDBOX_DELEGATION_DIR": "/y", "TMPDIR": "/z"}
    assert client.directory(env) == tmp_path / ".local/state/claude-sandbox/delegation"


@pytest.mark.parametrize("shape, said", [("missing", None), ("yours alone", None), ("open to others", "is open to other users"),
                                         ("a link", "is a link"), ("a file", "is not a directory")])
def test_a_directory_that_is_a_link_or_open_to_others_is_unsafe(tmp_path, shape, said):
    """ORC-87: named, with what is wrong with it."""
    folder = tmp_path / ".local/state/claude-sandbox/delegation"
    folder.parent.mkdir(parents=True)
    if shape == "yours alone":
        folder.mkdir(mode=0o700)
    elif shape == "open to others":
        folder.mkdir()
        folder.chmod(0o777)
    elif shape == "a link":
        (tmp_path / "real").mkdir(mode=0o700)
        folder.symlink_to(tmp_path / "real")
    elif shape == "a file":
        folder.write_text("")
    why = client.unsafe({"HOME": str(tmp_path)})
    assert (why is None) if said is None else (said in why and str(folder) in why)


# --- the stage helper ------------------------------------------------------------------------------

class Service:
    """The delegation service as the stage helper reaches it (client.Delegation), stood in for: what it
    was asked and as whom; `answer(args)` its answer."""

    def __init__(self, root):
        self.asked, self.root = [], root
        (root / "run-abc123").mkdir()
        self.answer = lambda args: {} if args.get("close") else {"dir": str(root / "run-abc123")}
        service = self

        class Delegation:
            def __init__(self, token=None, env=None, wait=None):
                self.token = token

            def delegation_serve(self, **args):
                service.asked.append((self.token, {k: v for k, v in args.items() if v is not None}))
                found = service.answer(args)
                if isinstance(found, Exception):
                    raise found
                return found
        self.Delegation = Delegation


@pytest.fixture
def service(tmp_path, monkeypatch):
    found = Service(tmp_path)
    monkeypatch.setattr(client, "Delegation", found.Delegation)
    monkeypatch.setattr(client, "sign", lambda identity, env=None: f"{identity}.sig")
    return found


class Hooks(Helpers):
    """A plugin's hook's helpers, as the run's job hands them (api.Run: its identity on the services)."""

    def identity(self):
        return f"plugin:orchestrator@{self.env['RUN_ID']}"


def serving(env, **kwargs):
    """delegation_serve in a run's stage with `env` (HOME a temporary one's), as a plugin's hook calls
    it, its exit hooks run after: the spec it left."""
    stage = Stage({"RUN_ID": "abc123", "SANDBOX_GROUP": "work", **env})
    try:
        with stage.spec.own("demo", "Plugin 'demo'"):
            client.delegation_serve(Hooks(stage.spec, "Plugin 'demo'", stage.env), **kwargs)
    finally:
        stage.finish()
    return stage.spec


def test_delegation_serve_asks_for_the_runs_socket_as_the_plugin_mounts_it_and_closes_it_with_the_run(service, tmp_path):
    """ORC-61, ORC-62, ORC-216: as plugin:<name>@<run>, with its limits; the directory answered mounted
    read-only at /run/delegation; closed (close: true) by an exit hook."""
    spec = serving({"HOME": str(tmp_path)}, max_sessions=2, roles="coder,reviewer")
    assert spec.entries == [f"mount:ro:/run/delegation:{tmp_path}/run-abc123"]
    assert service.asked == [("plugin:orchestrator@abc123.sig", {"max_sessions": 2, "roles": ["coder", "reviewer"]}),
                             ("plugin:orchestrator@abc123.sig", {"close": True})]


def test_delegation_serve_takes_its_roles_as_a_list_and_three_sessions_by_default(service, tmp_path):
    serving({"HOME": str(tmp_path)}, roles=["coder"])
    assert service.asked[0][1] == {"max_sessions": 3, "roles": ["coder"]}


@pytest.mark.parametrize("env, kwargs, message", [
    ({"SANDBOX_GROUP": ""}, {}, "Plugin 'demo': the run has no project group to delegate in."),
    ({}, {"max_sessions": "many"}, "Plugin 'demo': delegation: max_sessions: a number from 1 on"),
    ({}, {"max_sessions": 0}, "Plugin 'demo': delegation: max_sessions: a number from 1 on"),
    ({}, {"roles": ["-x"]}, "Plugin 'demo': delegation: roles: a list of role names"),
])
def test_delegation_serve_refuses_without_a_group_or_with_limits_that_are_none(service, tmp_path, env, kwargs, message):
    with pytest.raises(Refused) as refused:
        serving({"HOME": str(tmp_path), **env}, **kwargs)
    assert message in str(refused.value)
    assert service.asked == []


@pytest.mark.parametrize("shape", ["a link", "open to others"])
def test_an_unsafe_directory_refuses_the_run_without_asking_the_service(service, tmp_path, shape):
    """ORC-87: named; nothing asked."""
    folder = tmp_path / ".local/state/claude-sandbox/delegation"
    folder.parent.mkdir(parents=True)
    if shape == "a link":
        (tmp_path / "real").mkdir(mode=0o700)
        folder.symlink_to(tmp_path / "real")
    else:
        folder.mkdir()
        folder.chmod(0o777)
    with pytest.raises(Refused, match=f"delegation: the delegation service's directory {folder}"):
        serving({"HOME": str(tmp_path)})
    assert service.asked == []


def test_a_run_opens_its_socket_once(service, tmp_path):
    stage = Stage({"RUN_ID": "abc123", "SANDBOX_GROUP": "work", "HOME": str(tmp_path)})
    h = Hooks(stage.spec, "Plugin 'demo'", stage.env)
    try:
        client.delegation_serve(h)
        with pytest.raises(Refused, match="the run's delegation socket is open already"):
            client.delegation_serve(h)
    finally:
        stage.finish()
    assert [a for _, a in service.asked] == [{"max_sessions": 3, "roles": []}, {"close": True}]


def test_without_the_service_the_run_is_refused_naming_its_unit_and_install_sh(service, tmp_path):
    """ORC-63: it does not answer (SVC-08), or the run was not opened on it (it did not answer then)."""
    service.answer = lambda args: client.Unreachable("failed", "the delegation service does not answer")
    with pytest.raises(Refused, match="does not answer at .*daemon.sock: start the delegation service's systemd user unit, "
                                      "which ./install.sh registers$"):
        serving({"HOME": str(tmp_path)})
    with pytest.raises(Refused, match="does not answer at .*: start it: run serve.sh$"):
        serving({"HOME": str(tmp_path)}, how_to_start="start it: run serve.sh")
    service.answer = lambda args: client.Error("refused", "plugin:x@abc123 may not call delegation_serve: its run is not "
                                                          "open on the delegation service")
    with pytest.raises(Refused, match="did not answer when the run started: start the delegation service's systemd user unit"):
        serving({"HOME": str(tmp_path)})


def test_what_the_service_refuses_refuses_the_run(service, tmp_path):
    service.answer = lambda args: client.Error("bad_request", "run abc123 has no project group")
    with pytest.raises(Refused, match="delegation: run abc123 has no project group"):
        serving({"HOME": str(tmp_path)})


def test_a_close_the_service_refuses_is_no_failure_of_the_run(service, tmp_path):
    answers = iter([{"dir": str(tmp_path / "run-abc123")}, client.Error("not_found", "no such run")])
    service.answer = lambda args: next(answers)
    serving({"HOME": str(tmp_path)})
    assert [a for _, a in service.asked] == [{"max_sessions": 3, "roles": []}, {"close": True}]


def test_the_plugin_interface_brings_it_to_every_host_stage():
    from interfaces.plugin.host.api import Run
    assert callable(Run.delegation_serve) and callable(Run.identity)
    assert (REPO / "src/interfaces/service/container/delegation.py").is_file()
