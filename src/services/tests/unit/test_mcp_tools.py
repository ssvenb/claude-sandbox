"""src/services/agent/container/mcp_tools.py: a plugin's tools for the agent, as a stdio MCP server."""
import io
import json
import subprocess
import sys

from support.harness import REPO

sys.path.insert(0, str(REPO / "src"))
from services.agent.container.mcp_tools import Tool, answer, serve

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
