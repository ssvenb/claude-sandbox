"""A plugin's tools for the agent, as a stdio MCP server: what a plugin offers the agent to call,
rather than describe in its briefing. A plugin's server script imports this (with $SANDBOX_LIB on
sys.path) and hands it its tools; agent_mcp_server (agent-service.sh) gives the agent the script.

    from services.agent.container.mcp_tools import Tool, serve
    serve("dev-server", [Tool("status", "What the server is doing.", {}, lambda args: ("Running.", False))])

A tool's handler takes the call's arguments and answers (text, is_error). Only what MCP's tools
need is spoken: initialize, ping, tools/list and tools/call, one JSON-RPC message per line, and
notifications/cancelled: a tool call cancelled goes unanswered and holds up none after it. A
handler that holds something open for its call (a long poll's connection) lets go of it once
call_over() is set: the call was cancelled (or has answered).
"""
from __future__ import annotations

import json
import queue
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable, TextIO

PROTOCOL = "2025-06-18"
_running = threading.local()  # the tool call this thread runs: its `over`


def call_over() -> threading.Event | None:
    """Of the tool call this thread's handler runs, an event set once it is over: cancelled by
    the agent, or answered. None outside a call serve() runs."""
    return getattr(_running, "over", None)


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
    """Answer the agent's messages on stdin until it closes it. Tool calls run one at a time, in
    order; one the agent cancels (notifications/cancelled: it was interrupted, or gave up on it) is
    left to end on its own, unanswered, and the next one runs at once: a long poll cancelled does
    not hold up the agent's next call."""
    write = threading.Lock()
    calls = queue.Queue()  # each tool call's message, in order; None once stdin closed
    open_ = {}  # request id: [an event set once it answered or was cancelled, whether it was cancelled]

    def send(reply):
        with write:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()

    def run(message, got, over):  # its own call's, bound when it starts: one cancelled ends after the next starts
        _running.over = over
        got.append(answer(name, tools, message))
        over.set()

    def work():
        while (message := calls.get()) is not None:
            over, got = open_[message["id"]][0], []
            if not over.is_set():  # not cancelled while it queued
                threading.Thread(target=run, args=(message, got, over), daemon=True).start()
                over.wait()
            with write:
                cancelled = open_.pop(message["id"])[1]
            if not cancelled:
                send(got[0])

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}})
            continue
        if not isinstance(message, dict):
            continue
        method = message.get("method")
        if method == "notifications/cancelled":
            with write:
                call = open_.get((message.get("params") or {}).get("requestId"))
                if call is not None:
                    call[1] = True
                    call[0].set()
        elif method == "tools/call" and "id" in message:
            if message["id"] in open_:
                send({"jsonrpc": "2.0", "id": message["id"],
                      "error": {"code": -32600, "message": "that id is a call still open"}})
                continue
            open_[message["id"]] = [threading.Event(), False]
            calls.put(message)
        else:
            reply = answer(name, tools, message)
            if reply is not None:
                send(reply)
    calls.put(None)
    worker.join()
