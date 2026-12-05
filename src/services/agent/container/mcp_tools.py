"""A plugin's tools for the agent, as a stdio MCP server: what a plugin offers the agent to call,
rather than describe in its briefing. A plugin's server script imports this (with $SANDBOX_LIB on
sys.path) and hands it its tools; agent_mcp_server (agent-service.sh) gives the agent the script.

    from services.agent.container.mcp_tools import Tool, serve
    serve("dev-server", [Tool("status", "What the server is doing.", {}, lambda args: ("Running.", False))])

A tool's handler takes the call's arguments and answers (text, is_error). Only what MCP's tools
need is spoken: initialize, ping, tools/list and tools/call, one JSON-RPC message per line.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Callable, TextIO

PROTOCOL = "2025-06-18"


@dataclass
class Tool:
    name: str
    description: str
    properties: dict = field(default_factory=dict)  # its arguments: JSON Schema, by name
    handler: Callable[[dict], tuple[str, bool]] = lambda args: ("", False)
    required: list[str] = field(default_factory=list)

    def listing(self) -> dict:
        return {"name": self.name, "description": self.description,
                "inputSchema": {"type": "object", "properties": self.properties, "required": self.required}}


def answer(name: str, tools: list[Tool], message: dict) -> dict | None:
    """The response to one message, None for a notification (which has none)."""
    if "id" not in message:
        return None
    method, params = message.get("method"), message.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}

    def error(code, text):
        return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion") or PROTOCOL,
                   "capabilities": {"tools": {}}, "serverInfo": {"name": name, "version": "1"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [t.listing() for t in tools]})
    if method == "tools/call":
        tool = next((t for t in tools if t.name == params.get("name")), None)
        if tool is None:
            return error(-32602, f"no tool {params.get('name')!r}")
        try:
            text, failed = tool.handler(params.get("arguments") or {})
        except Exception as e:  # a tool that breaks says so to the agent, and the server lives on
            text, failed = f"{type(e).__name__}: {e}", True
        return ok({"content": [{"type": "text", "text": text}], "isError": failed})
    return error(-32601, f"no method {method!r}")


def serve(name: str, tools: list[Tool], stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    """Answer the agent's messages on stdin until it closes it."""
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}}
        else:
            reply = answer(name, tools, message) if isinstance(message, dict) else None
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
