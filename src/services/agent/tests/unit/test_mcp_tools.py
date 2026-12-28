"""src/services/agent/container/mcp_tools.py: a plugin's tools for the agent, as a stdio MCP server."""
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time

from support.harness import REPO

sys.path.insert(0, str(REPO / "src"))
from services.agent.container.mcp_tools import Tool, answer, call_over, serve

ECHO = Tool("echo", "Says it back.", {"text": {"type": "string"}}, lambda a: (a.get("text", ""), False), ["text"])
BROKEN = Tool("broken", "Fails.", handler=lambda a: 1 / 0)


def call(message, tools=(ECHO, BROKEN)):
    return answer("test", list(tools), {"jsonrpc": "2.0", "id": 1, **message})


def test_initialize_speaks_the_clients_protocol_version_and_offers_tools():
    result = call({"method": "initialize", "params": {"protocolVersion": "2024-11-05"}})["result"]
    assert result == {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "test", "version": "1"}}


def test_tools_are_listed_with_their_arguments_schema():
    tools = call({"method": "tools/list"})["result"]["tools"]
    assert tools[0] == {"name": "echo", "description": "Says it back.", "inputSchema": {
        "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}
    assert tools[1]["inputSchema"] == {"type": "object", "properties": {}, "required": []}


def test_a_call_answers_the_tools_text_and_whether_it_failed():
    assert call({"method": "tools/call", "params": {"name": "echo", "arguments": {"text": "hi"}}})["result"] == {
        "content": [{"type": "text", "text": "hi"}], "isError": False}


def test_a_tool_that_breaks_says_so_as_a_failed_call():
    result = call({"method": "tools/call", "params": {"name": "broken"}})["result"]
    assert result == {"content": [{"type": "text", "text": "ZeroDivisionError: division by zero"}], "isError": True}


def test_unknown_tools_and_methods_are_errors_and_notifications_get_no_answer():
    assert call({"method": "tools/call", "params": {"name": "nope"}})["error"]["code"] == -32602
    assert call({"method": "resources/list"})["error"]["code"] == -32601
    assert call({"method": "ping"})["result"] == {}
    assert answer("test", [ECHO], {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_serve_answers_one_line_per_request_until_stdin_closes():
    out = io.StringIO()
    serve("test", [ECHO], io.StringIO('{"jsonrpc":"2.0","method":"notifications/initialized"}\n\nnot json\n'
                                      '{"jsonrpc":"2.0","id":7,"method":"ping"}\n'), out)
    assert [json.loads(line) for line in out.getvalue().splitlines()] == [
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}},
        {"jsonrpc": "2.0", "id": 7, "result": {}}]


def test_a_plugins_server_finds_it_through_sandbox_lib(tmp_path):
    """As a plugin's bin/mcp-server imports it in the image: $SANDBOX_LIB on sys.path, isolated."""
    script = tmp_path / "server"
    script.write_text("import os, sys\nsys.path.insert(0, os.environ['SANDBOX_LIB'])\n"
                      "from services.agent.container.mcp_tools import Tool, serve\n"
                      "serve('p', [Tool('t', 'T.', handler=lambda a: ('ok', False))])\n")
    done = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True, timeout=10,
                          input='{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"t"}}\n',
                          env={"SANDBOX_LIB": str(REPO / "src")})
    assert json.loads(done.stdout)["result"]["content"][0]["text"] == "ok", done.stderr



class Served:
    """serve() over pipes in a thread: what the agent sends it, and reads back."""

    def __init__(self, tools):
        r_in, w_in = os.pipe()
        r_out, w_out = os.pipe()
        self.to, self.back = os.fdopen(w_in, "w"), os.fdopen(r_out, "r")
        self.thread = threading.Thread(target=serve, args=("t", tools, os.fdopen(r_in, "r"), os.fdopen(w_out, "w")),
                                       daemon=True)
        self.thread.start()
        self.lines = queue.Queue()
        threading.Thread(target=lambda: [self.lines.put(json.loads(line)) for line in self.back], daemon=True).start()

    def send(self, *messages):
        for m in messages:
            self.to.write(json.dumps(m) + "\n")
        self.to.flush()

    def read(self, within=2):
        try:
            return self.lines.get(timeout=within)
        except queue.Empty:
            return None


def tool_call(id, name):
    return {"jsonrpc": "2.0", "id": id, "method": "tools/call", "params": {"name": name}}


def cancel(id):
    return {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": id}}


def blocking(release, ran=None):
    def handler(args):
        if ran is not None:
            ran.append(True)
        release.wait(10)
        return "late", False
    return Tool("block", "Blocks.", {}, handler)


NOW = Tool("now", "Answers at once.", {}, lambda args: ("now", False))


def test_a_call_the_agent_cancelled_does_not_hold_up_its_next_call():
    """A tool call that blocks (the orchestrator's wait_sessions, a long poll) and is then cancelled
    (notifications/cancelled: the user interrupted, or the agent's tool timeout ran out) must not
    keep the server from answering the agent's next call (ORC-109)."""
    release = threading.Event()
    served = Served([blocking(release), NOW])
    served.send(tool_call(1, "block"), cancel(1), tool_call(2, "now"))
    try:
        got = served.read()
        assert got and got["id"] == 2, f"the next call waited for the cancelled one: {got}"
    finally:
        release.set()
    assert served.read(0.5) is None  # the cancelled call, ended since, goes unanswered
    served.to.close()
    served.thread.join(2)
    assert not served.thread.is_alive()


def test_calls_not_cancelled_still_run_one_at_a_time_in_order():
    """A plugin's tools (dev-server's start and stop) are not run side by side."""
    release = threading.Event()
    served = Served([blocking(release), NOW])
    served.send(tool_call(1, "block"), tool_call(2, "now"))
    assert served.read(0.3) is None
    release.set()
    assert [served.read()["id"], served.read()["id"]] == [1, 2]


def test_a_call_cancelled_before_its_turn_never_runs():
    release, ran = threading.Event(), []
    served = Served([blocking(release), Tool("later", "Records.", {}, lambda a: (ran.append(True), ("x", False))[1]), NOW])
    served.send(tool_call(1, "block"), tool_call(2, "later"), cancel(2), {"jsonrpc": "2.0", "id": 9, "method": "ping"})
    assert served.read(10)["id"] == 9  # it reads line by line: the cancel is behind it
    release.set()
    served.send(tool_call(3, "now"))
    assert [served.read(10)["id"], served.read(10)["id"]] == [1, 3]
    assert ran == []


def test_a_call_on_an_id_still_open_is_an_error_and_the_open_one_goes_on():
    release = threading.Event()
    served = Served([blocking(release)])
    served.send(tool_call(1, "block"), tool_call(1, "block"))
    assert served.read()["error"]["code"] == -32600
    release.set()
    assert served.read()["result"]["content"][0]["text"] == "late"


def ending_waits(started):
    """A wait tool as the orchestrator's wait_sessions: a new wait ends the one still open."""
    lock, open_ = threading.Lock(), []

    def wait(args):
        ended = threading.Event()
        with lock:
            for earlier in open_:
                earlier.set()
            open_[:] = [ended]
        started.set()
        ended.wait(args["for"])
        return f"wait {args['n']}", False
    return Tool("wait", "Waits.", {"n": {"type": "integer"}, "for": {"type": "number"}}, wait)


def test_the_calls_after_a_cancelled_one_each_get_their_own_answer():
    """A cancelled call's handler, ended later by the next call, must not answer for it or stop the
    server: every call after it gets one answer, its own (ORC-109, #263)."""
    def wait(id, seconds):
        return {"jsonrpc": "2.0", "id": id, "method": "tools/call",
                "params": {"name": "wait", "arguments": {"n": id, "for": seconds}}}
    started = threading.Event()
    served = Served([ending_waits(started), Tool("read", "Reads.", {}, lambda a: ("read", False))])
    served.send(wait(1, 10))
    assert started.wait(2)  # cancelled while it runs, not before its turn
    served.send(cancel(1), tool_call(2, "read"), wait(3, 0.3), wait(4, 0.3))
    got = [served.read() for _ in range(3)]
    assert [(m and m["id"], m and m["result"]["content"][0]["text"]) for m in got] == \
        [(2, "read"), (3, "wait 3"), (4, "wait 4")]
    assert served.read(0.5) is None  # the cancelled call goes unanswered


def test_a_call_the_agent_cancelled_is_told_so_while_it_runs():
    """ORC-108: a cancelled call's handler learns of it (call_over() is set), so one that holds the
    host's long poll open lets go of it rather than have it answer a change to nobody. A call not
    cancelled is over once it has answered; outside a call there is none."""
    started, seen = threading.Event(), []

    def handler(args):
        over = call_over()
        started.set()
        seen.append(over.wait(5))
        return "late", False
    served = Served([Tool("block", "Blocks.", {}, handler), NOW])
    served.send(tool_call(1, "block"))
    assert started.wait(2)
    served.send(cancel(1), tool_call(2, "now"))
    assert served.read()["id"] == 2
    for _ in range(100):
        if seen:
            break
        time.sleep(0.02)
    assert seen == [True]
    kept = []
    served = Served([Tool("keep", "Keeps its call.", {}, lambda a: (kept.append(call_over()), ("x", False))[1])])
    served.send(tool_call(1, "keep"))
    assert served.read()["id"] == 1 and kept[0].wait(2)
    assert call_over() is None
