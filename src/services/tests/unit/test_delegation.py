"""src/services/delegation: the contract between an orchestrator's container and what serves it on the
host (host/contract.py), and the service client's side of it (src/interfaces/service): the stage helper
that has a run's requests taken (host/delegation.py) and the container's client (container/delegation.py)."""
import functools
import json
import threading

import pytest
from support.harness import REPO, load
from support.poll import until

from acceptance.services import StandIn, token
from interfaces.service.host import delegation as client
from services.delegation.host import contract
from interfaces.service.host import client as interface
from interfaces.service.host.client import TOKEN_VARIABLE
from interfaces.service.host.helpers import Helpers, Refused
from interfaces.driver.host.stage import Stage


def line(op, **args):
    return json.dumps({"v": 2, "op": op, "args": args}).encode()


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
    with pytest.raises(contract.Refused, match="takes"):  # the base is the service's, never the request's (ORC-190)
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
def served(home, env, tmp_path, monkeypatch):
    """The delegation service, stood in for at its address, answers each request with `served.answer(request)`; the container's client,
    `served.client`, with a container's token where SANDBOX_HANDED says, as the run's (`served.who`)."""
    who = "container@abc123"
    (tmp_path / "token").write_text(token(home, who))
    monkeypatch.setenv("SANDBOX_HANDED", str(tmp_path))
    monkeypatch.setenv("CLAUDE_SANDBOX_SERVICES", env["CLAUDE_SANDBOX_SERVICES"])
    with StandIn(home, "delegation", {"group": {"args": {}, "stream": False, "callers": ["container"]}}, answer=lambda r: served.answer(r)) as served:
        served.who, served.answer = who, lambda request: {"ok": request["op"]}
        served.client = load("src/interfaces/service/container/delegation.py")
        yield served


def test_the_client_asks_a_request_a_connection_with_the_containers_key_and_hands_back_its_value(served):
    """ORC-56, ORC-216, SBX-36: hello first, the tool its op."""
    assert served.client.available()
    assert served.client.ask("read_session", id="s1", after=None) == "read_session"
    assert served.heard == [{"v": 2, "op": "hello", "args": {}}, {"v": 2, "op": "read_session", "args": {"id": "s1"}}]  # what was left out is not sent
    assert served.callers == [served.who]


def test_the_client_waits_on_a_wait_for_as_long_as_it_may_last(served, monkeypatch):
    """ORC-102: a wait of 600 s is not cut short by the client's own timeout, which other ops keep."""
    timeouts = []
    real = served.client.greet
    monkeypatch.setattr(served.client, "greet", lambda *a, timeout: timeouts.append(timeout) or real(*a, timeout=timeout))
    served.client.ask("wait_sessions", timeout=600)
    served.client.ask("wait_sessions")
    served.client.ask("group")
    assert timeouts[0] > 600 and timeouts[1] > 600 and timeouts[2] == served.client.TIMEOUT


def test_the_client_says_a_refusal_as_the_server_did(served):
    served.answer = lambda request: {"error": {"kind": "refused", "message": "not one of the group's"}}
    with pytest.raises(served.client.Refused, match="^not one of the group's$") as e:
        served.client.ask("start_session", project="x", role="y", task="z")
    assert e.value.kind == "refused"
    served.answer = lambda request: None  # hangs up without a word
    with pytest.raises(served.client.Refused, match="may have been carried out") as e:
        served.client.ask("group")
    assert e.value.kind == "failed"


def test_a_request_given_up_on_hangs_up_so_the_host_ends_what_it_does_for_it(served):
    """ORC-108: once the call it asks for is over before its answer came (the agent cancelled it), the client hangs up: the service sees
    that on its connection and ends the wait unanswered."""
    asked, over, failed = threading.Event(), threading.Event(), []

    def held(request):  # a wait that is never answered: the stand-in goes on once its connection has ended
        asked.set()
        return iter(threading.Event().wait, True)
    served.answer = held
    asking = threading.Thread(target=lambda: failed.append(pytest.raises(served.client.Refused, served.client.ask, "wait_sessions", over=over, timeout=600)), daemon=True)
    asking.start()
    assert asked.wait(10)
    over.set()
    asking.join(10)
    assert not asking.is_alive() and failed[0].value.kind == "cancelled"


def test_a_container_that_was_handed_no_address_has_no_service(monkeypatch):
    """ORC-02: the credential proxy's address alone, or none at all."""
    client = load("src/interfaces/service/container/delegation.py")
    for where in ("credproxy=credproxy:17814", ""):
        monkeypatch.setenv("CLAUDE_SANDBOX_SERVICES", where)
        assert not client.available()
        with pytest.raises(client.Refused, match="no delegation service"):
            client.ask("group")


def test_a_service_that_is_away_is_named_with_where_to_look(home, env, tmp_path, monkeypatch):
    """SVC-08."""
    client = load("src/interfaces/service/container/delegation.py")
    (tmp_path / "token").write_text(token(home, "container@abc123"))
    monkeypatch.setenv("SANDBOX_HANDED", str(tmp_path))
    monkeypatch.setenv("CLAUDE_SANDBOX_SERVICES", env["CLAUDE_SANDBOX_SERVICES"])
    monkeypatch.setattr(client, "greet", functools.partial(client.greet, wait=0))
    with pytest.raises(client.Refused, match="the delegation service does not answer at .*sudo journalctl -t claude-sandbox-delegation"):
        client.ask("group")


# --- the stage helper ------------------------------------------------------------------------------

class Service:
    """The delegation service as the stage helper reaches it (client.Delegation), stood in for: what it
    was asked and as whom; `answer(args)` its answer."""

    def __init__(self, root):
        self.asked, self.root = [], root
        self.answer = lambda args: None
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
    monkeypatch.setattr(client, "token_of", lambda identity, env=None: f"{identity}.sig")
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


def test_delegation_serve_has_the_runs_requests_taken_as_the_plugin_and_no_longer_once_it_is_over(service, tmp_path):
    """ORC-61, ORC-62, ORC-216: as plugin:<name>@<run>, with its limits; no longer (close: true) by an
    exit hook; nothing of it is mounted (SVC-13)."""
    spec = serving({"HOME": str(tmp_path)}, max_sessions=2, roles="coder,reviewer")
    assert spec.entries == []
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


def test_a_run_has_its_requests_taken_once(service, tmp_path):
    stage = Stage({"RUN_ID": "abc123", "SANDBOX_GROUP": "work", "HOME": str(tmp_path)})
    h = Hooks(stage.spec, "Plugin 'demo'", stage.env)
    try:
        client.delegation_serve(h)
        with pytest.raises(Refused, match="takes the run's requests already"):
            client.delegation_serve(h)
    finally:
        stage.finish()
    assert [a for _, a in service.asked] == [{"max_sessions": 3, "roles": []}, {"close": True}]


def test_ORC_63_without_the_service_the_run_is_refused_with_what_the_client_half_says_of_it(service, tmp_path):
    """ORC-63: it does not answer (SVC-08), or the run was not opened on it (it did not answer then)."""
    service.answer = lambda args: interface.Unreachable("failed", "the delegation service does not answer at 127.0.0.1:1: see there")
    with pytest.raises(Refused, match="does not answer at 127.0.0.1:1: see there$"):
        serving({"HOME": str(tmp_path)})
    service.answer = lambda args: client.Error("refused", "plugin:x@abc123 may not call delegation_serve: its run is not "
                                                          "open on the delegation service")
    with pytest.raises(Refused, match="did not answer when the run started: see .*sudo journalctl -t claude-sandbox-delegation$"):
        serving({"HOME": str(tmp_path)})


@pytest.mark.parametrize("holds", ["none", "wrong", "another"])
def test_ORC_87_what_does_not_prove_that_it_is_the_users_service_stops_the_run_told_nothing(home, env, monkeypatch, holds):
    """SEC-98: nothing of a request sent it."""
    monkeypatch.setattr(client, "Delegation", functools.partial(client.Delegation, wait=0))
    who = "plugin:orchestrator@abc123"
    with StandIn(home, "delegation", {"delegation_serve": {"args": {}, "stream": False, "callers": ["plugin"]}}, holds=holds) as other:
        with pytest.raises(Refused, match="is not the user's delegation service: it does not do the handshake"):
            serving({**env, TOKEN_VARIABLE: token(home, who)})
        until(lambda: other.tries)
    assert other.heard == []


def test_what_the_service_refuses_refuses_the_run(service, tmp_path):
    service.answer = lambda args: client.Error("bad_request", "run abc123 has no project group")
    with pytest.raises(Refused, match="delegation: run abc123 has no project group"):
        serving({"HOME": str(tmp_path)})


def test_a_close_the_service_refuses_is_no_failure_of_the_run(service, tmp_path):
    answers = iter([None, client.Error("not_found", "no such run")])
    service.answer = lambda args: next(answers)
    serving({"HOME": str(tmp_path)})
    assert [a for _, a in service.asked] == [{"max_sessions": 3, "roles": []}, {"close": True}]


def test_the_plugin_interface_brings_it_to_every_host_stage():
    from interfaces.plugin.host.api import Run
    assert callable(Run.delegation_serve) and callable(Run.identity)
    assert (REPO / "src/interfaces/service/container/delegation.py").is_file()
