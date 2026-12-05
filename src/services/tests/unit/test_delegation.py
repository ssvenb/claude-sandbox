"""src/services/delegation: the contract between an orchestrator's container and what serves it on the
host (host/contract.py), the stage helper that starts its server for a run (host/delegation.sh) and
the container's client of it (container/delegation.py)."""
import json
import os
import socket
import sys
import threading

import pytest
from support.harness import REPO, load

from services.delegation.host import contract

DELEGATION = ". src/services/delegation/host/delegation.sh\n"


def line(op, **args):
    return json.dumps({"v": 1, "op": op, "args": args}).encode()


# --- the contract ------------------------------------------------------------------------------

def test_a_request_is_checked_for_its_shape_and_comes_back_as_its_op_and_arguments():
    assert contract.request(line("group")) == ("group", {})
    assert contract.request(line("start", project="app", role="coder", task="Fix #12")) == (
        "start", {"project": "app", "role": "coder", "task": "Fix #12"})
    assert contract.request(line("read", id="s1")) == ("read", {"id": "s1", "after": None})
    assert contract.request(line("read", id="s1", after=4)) == ("read", {"id": "s1", "after": 4})
    assert contract.request(line("answer", id="s1", question="q1", answers={"Which?": "A"}))[1]["answers"] == {"Which?": "A"}
    assert set(contract.OPS) == {"group", "start", "list", "read", "send", "answer", "interrupt", "stop", "resume"}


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


def test_the_client_says_a_refusal_as_the_server_did(served):
    served.answer = lambda request: {"error": {"kind": "forbidden", "message": "not one of the group's"}}
    with pytest.raises(served.client.Refused, match="not one of the group's") as e:
        served.client.ask("start", project="x", role="y", task="z")
    assert e.value.kind == "forbidden"
    served.answer = lambda request: None  # hangs up without a word
    with pytest.raises(served.client.Refused, match="hung up") as e:
        served.client.ask("group")
    assert e.value.kind == "unreachable"


def test_without_the_socket_the_client_says_nothing_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("DELEGATION_DIR", str(tmp_path))
    client = load("src/services/delegation/container/delegation.py")
    assert not client.available()
    with pytest.raises(client.Refused, match="does not answer") as e:
        client.ask("group")
    assert e.value.kind == "unreachable"


# --- the stage helper ------------------------------------------------------------------------------

@pytest.fixture
def server_cmd(sb):
    """A stand-in for what serves the contract: logs its argv, binds the socket, waits until killed."""
    script = sb.tmp / "serve.py"
    script.write_text(f"""import json, socket, sys, time
argv = sys.argv[1:]
open({str(sb.tmp / 'argv')!r}, 'w').write(json.dumps(argv))
s = socket.socket(socket.AF_UNIX); s.bind(argv[argv.index('--socket') + 1]); s.listen()
time.sleep(60)
""")
    return json.dumps([sys.executable, str(script)])


def test_delegation_serve_starts_the_runs_server_mounts_its_socket_read_only_and_stops_it_with_the_run(sb, server_cmd, short_tmp):
    run = sb.bash(DELEGATION + 'delegation_serve --max-sessions 2\necho "pid=$DELEGATION_PID dir=$DELEGATION_DIR"\n'
                  'stage_run_exit_hooks\nkill -0 "$DELEGATION_PID" 2>/dev/null && echo alive || echo gone\n'
                  '[ -e "$DELEGATION_DIR" ] && echo kept || echo removed',
                  SANDBOX_DELEGATION_SERVER=server_cmd, SANDBOX_GROUP="work", SANDBOX_ROLE="lead", TMPDIR=str(short_tmp)).ok()
    root = short_tmp / f"delegation-{os.getuid()}/abc123"
    assert run.mounts == [f"{root}/sandbox:/run/delegation:ro"]
    argv = json.loads((sb.tmp / "argv").read_text())
    assert argv[:8] == ["--socket", f"{root}/sandbox/sessions.sock", "--run-id", "abc123", "--group", "work", "--role", "lead"]
    assert argv[8] == "--owner-pid" and argv[10:] == ["--max-sessions", "2"]
    assert run.out.splitlines()[-2:] == ["gone", "removed"]


@pytest.mark.parametrize("env, message", [
    ({"SANDBOX_DELEGATION_SERVER": None, "SANDBOX_GROUP": "work"}, "nothing on this machine serves the delegation contract"),
    ({"SANDBOX_GROUP": ""}, "the run has no project group"),
])
def test_delegation_serve_refuses_without_a_server_or_a_group(sb, server_cmd, short_tmp, env, message):
    env = {"SANDBOX_DELEGATION_SERVER": server_cmd, "TMPDIR": str(short_tmp), **env}
    sb.bash(DELEGATION + "spec_owner demo \"Plugin 'demo'\"\ndelegation_serve", **env).dies(message)


def test_a_server_that_does_not_start_is_a_refusal_with_its_log(sb, short_tmp):
    failing = json.dumps([sys.executable, "-c", "import sys; print('cannot bind'); sys.exit(3)"])
    sb.bash(DELEGATION + "delegation_serve", SANDBOX_DELEGATION_SERVER=failing, SANDBOX_GROUP="work",
            TMPDIR=str(short_tmp)).dies("the server exited as it started.\ncannot bind")


def test_the_plugin_interface_brings_it_to_every_host_stage(sb):
    assert sb.bash("declare -F delegation_serve").ok().out.strip() == "delegation_serve"
    assert (REPO / "src/services/delegation/container/delegation.py").is_file()
