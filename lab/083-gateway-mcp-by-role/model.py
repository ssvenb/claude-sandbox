"""A stand-in of a model: asks for the tool whose end of name and arguments the prompt gives as CALL <name> <json>, where Claude Code offers it, and says what came back."""
import http.server, json, re
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_HEAD(self): self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
    do_GET = do_HEAD
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); text = json.dumps(d.get("messages", "")); names = [t["name"] for t in d.get("tools", [])]
        last = d["messages"][-1]["content"] if d.get("messages") else ""; res = [c for c in last if isinstance(c, dict) and c.get("type") == "tool_result"] if isinstance(last, list) else []
        m = re.search(r"CALL (\w+) (\{.*?\})", json.dumps(d.get("messages", "")).replace('\\"', '"')); mcp = [n for n in names if n.startswith("mcp__")]
        if res: blocks = [{"type": "text", "text": "RESULT " + json.dumps(res[-1]["content"])[:300]}]
        elif m and (t := [n for n in names if n.endswith("__" + m[1])]): blocks = [{"type": "tool_use", "id": "toolu_1", "name": t[0], "input": json.loads(m[2])}]
        else: blocks = [{"type": "text", "text": f"NO SUCH TOOL; offered: {mcp}"}]
        msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": d.get("model", "m"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        stop = "tool_use" if blocks[0]["type"] == "tool_use" else "end_turn"
        if not d.get("stream"): out, kind = json.dumps({**msg, "content": blocks, "stop_reason": stop}), "application/json"
        else:
            b = blocks[0]; start, delta = ({**b, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}) if stop == "tool_use" else ({"type": "text", "text": ""}, {"type": "text_delta", "text": b["text"]})
            ev = [("message_start", {"message": msg}), ("content_block_start", {"index": 0, "content_block": start}), ("content_block_delta", {"index": 0, "delta": delta}), ("content_block_stop", {"index": 0}), ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}), ("message_stop", {})]
            out, kind = "".join(f"event: {n}\ndata: {json.dumps({'type': n, **x})}\n\n" for n, x in ev), "text/event-stream"
        o = out.encode(); self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(o))); self.end_headers(); self.wfile.write(o)
http.server.ThreadingHTTPServer(("0.0.0.0", 8001), H).serve_forever()
