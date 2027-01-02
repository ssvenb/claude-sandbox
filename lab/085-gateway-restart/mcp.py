"""A stand-in of the orchestrator's MCP server over streamable HTTP: three tools, each answers with its name and arguments. Logs method, tool, arguments and who the gateway says calls."""
import http.server, json
S = {"type": "string"}
TOOLS = [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": {k: S for k in p}, "required": p}} for n, d, p in
         [("start_session", "Start a session in a role", ["role", "prompt"]), ("read_session", "Read a session", ["id"]), ("merge_pull_request", "Merge a pull request", ["number"])]]
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def out(self, code, d=None):
        b = json.dumps(d).encode() if d is not None else b""; self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out(405)
    do_DELETE = do_GET
    def do_POST(self):
        r = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); m, p = r["method"], r.get("params", {}); print(self.headers.get("x-caller", "-"), m, p.get("name", ""), json.dumps(p.get("arguments", "")), flush=True)
        if "id" not in r: return self.out(202)
        res = {"protocolVersion": p.get("protocolVersion"), "capabilities": {"tools": {}}, "serverInfo": {"name": "orchestrator", "version": "1"}} if m == "initialize" else \
            {"tools": TOOLS} if m == "tools/list" else {"content": [{"type": "text", "text": f"done: {p['name']} {json.dumps(p.get('arguments'))}"}]} if m == "tools/call" else {}
        self.out(200, {"jsonrpc": "2.0", "id": r["id"], "result": res})
http.server.ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
